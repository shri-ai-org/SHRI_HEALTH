"""The visit workspace's own reads (#635 W17): where the visit stands (the visit steps, the room,
telehealth), the side panels' counts, the consents and the clinician's next waiting patient.
Everything else comes from the modules that own it. Reads only; row-level security keeps them to
the clinic."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class VisitSteps:
    """The visit's steps since its last undone check-in (D55)."""
    waiting_since: datetime | None = None
    started_at: datetime | None = None  # the first with-provider: Start consultation
    room_id: UUID | None = None
    room_name: str | None = None
    telehealth: bool = False


@dataclass(frozen=True)
class Draft:
    """A draft order or prescription of the visit."""
    id: UUID
    name: str | None


class WorkspaceRepository(Protocol):
    async def steps(self, db: AsyncSession, appointment_id: UUID) -> VisitSteps: ...

    async def attending(self, db: AsyncSession, encounter_id: UUID) -> UUID | None: ...

    async def results_to_review(self, db: AsyncSession, patient_id: UUID) -> int: ...

    async def draft_orders(self, db: AsyncSession, encounter_id: UUID) -> list[Draft]: ...

    async def draft_prescriptions(self, db: AsyncSession, encounter_id: UUID) -> list[Draft]: ...

    async def open_drafts(self, db: AsyncSession, encounter_id: UUID
                          ) -> list[tuple[UUID, UUID | None]]: ...

    async def has_consent(self, db: AsyncSession, patient_id: UUID, kind: str) -> bool: ...

    async def missing_consents(self, db: AsyncSession, patient_id: UUID) -> list[str]: ...

    async def appointment_type(self, db: AsyncSession, appointment_id: UUID) -> UUID | None: ...

    async def visit_day(self, db: AsyncSession, encounter_id: UUID, moment: datetime
                        ) -> tuple[date, date]: ...

    async def next_waiting(self, db: AsyncSession, practitioner_id: UUID,
                           facilities: Iterable[UUID], moment: datetime
                           ) -> tuple[UUID, UUID] | None: ...


# Visit steps recorded after the last undone check-in (as scheduling's board reads them).
_STEPS = text("""
WITH undone AS (
  SELECT coalesce(max(pv.recorded), '-infinity'::timestamptz) AS at
    FROM clinical.provenance pv
    JOIN clinical.encounter e ON pv.target_resource_type = 'Encounter' AND pv.target_id = e.id
   WHERE e.appointment_id = :appointment AND e.status = 'entered-in-error'
     AND pv.activity_code = 'NULLIFY'),
live AS (
  SELECT v.* FROM admin.visit_flow_event v, undone
   WHERE v.appointment_id = :appointment AND v.created_at > undone.at)
SELECT (SELECT max(occurred_at) FROM live WHERE step IN ('checked-in', 'roomed')) AS waiting,
       (SELECT min(occurred_at) FROM live WHERE step = 'with-provider') AS started,
       room.location_id, loc.name AS room_name,
       coalesce((SELECT t.is_telehealth FROM clinical.appointment a
                   JOIN admin.appointment_type t ON t.id = a.ext_appointment_type_id
                  WHERE a.id = :appointment), false) AS telehealth
  FROM (SELECT (SELECT location_id FROM live WHERE step = 'roomed'
                 ORDER BY occurred_at DESC, created_at DESC LIMIT 1) AS location_id) room
  LEFT JOIN clinical.location loc ON loc.id = room.location_id
""")
# The visit's clinician: the attending participant when one is named, else the primary performer
# (check-in names the appointment's provider as that).
_ATTENDING = text("""
SELECT p.individual_practitioner_id FROM clinical.encounter_participant p
WHERE p.encounter_id = :encounter AND p.individual_practitioner_id IS NOT NULL
  AND p.type_code IN ('ATND', 'PPRF')
ORDER BY (p.type_code = 'ATND') DESC, p.created_at, p.id LIMIT 1
""")
# Results waiting for a review: the inbox's items (D77), one per report.
_RESULTS = text("""
SELECT count(DISTINCT w.diagnostic_report_id) FROM admin.work_item w
WHERE w.patient_id = :patient AND w.item_type = 'result-review'
  AND w.status IN ('open', 'in-progress', 'on-hold') AND w.diagnostic_report_id IS NOT NULL
""")
_ORDERS = text("""
SELECT s.id, coalesce(s.code_text, s.code_display) AS name FROM clinical.service_request s
WHERE s.encounter_id = :encounter AND s.status = 'draft' ORDER BY s.created_at, s.id
""")
_PRESCRIPTIONS = text("""
SELECT m.id, coalesce(m.medication_codeable_concept_text,
                      m.medication_codeable_concept_display) AS name
FROM clinical.medication_request m
WHERE m.encounter_id = :encounter AND m.status = 'draft' AND m.intent = 'order'
  AND m.reported_boolean IS NOT TRUE
ORDER BY m.created_at, m.id
""")
_DRAFT_NOTES = text("""
SELECT c.id, (SELECT x.practitioner_id FROM clinical.composition_author x
               WHERE x.composition_id = c.id AND x.practitioner_id IS NOT NULL
               ORDER BY x.created_at LIMIT 1) AS author
FROM clinical.composition c
WHERE c.encounter_id = :encounter AND c.status = 'preliminary'
ORDER BY c.meta_last_updated DESC, c.id
""")
_CONSENT = text("""
SELECT EXISTS (SELECT 1 FROM clinical.consent c
  WHERE c.patient_id = :patient AND c.ext_kind = :kind AND c.status = 'active'
    AND coalesce(c.provision_type, 'permit') = 'permit'
    AND (c.provision_period_start IS NULL OR c.provision_period_start <= now())
    AND (c.provision_period_end IS NULL OR c.provision_period_end > now()))
""")
_MISSING_CONSENTS = text("""
SELECT DISTINCT r.kind FROM admin.consent_requirement r
WHERE r.is_active AND r.is_required AND r.effective_date <= current_date
  AND NOT EXISTS (SELECT 1 FROM clinical.consent c
    WHERE c.patient_id = :patient AND c.ext_kind = r.kind AND c.status = 'active'
      AND (c.provision_period_end IS NULL OR c.provision_period_end > now()))
ORDER BY r.kind
""")
_TYPE = text("SELECT ext_appointment_type_id FROM clinical.appointment WHERE id = :appointment")
_VISIT_DAY = text("""
SELECT (coalesce(e.period_start, e.created_at) AT TIME ZONE coalesce(f.timezone, 'UTC'))::date
         AS visit,
       (CAST(:moment AS timestamptz) AT TIME ZONE coalesce(f.timezone, 'UTC'))::date AS other
FROM clinical.encounter e LEFT JOIN admin.facility f ON f.id = e.ext_facility_id
WHERE e.id = :encounter
""")
# The clinician's other patients of today (the facility's day) who are checked in and not yet
# with them, the longest booked first: the waiting list's order.
_NEXT = text("""
SELECT a.id, a.subject_patient_id FROM clinical.appointment a
JOIN admin.facility f ON f.id = a.ext_facility_id
JOIN clinical.encounter e ON e.appointment_id = a.id AND e.status IN ('arrived', 'triaged')
WHERE a.status = 'checked-in' AND a.ext_facility_id = ANY(CAST(:facilities AS uuid[]))
  AND (a.start AT TIME ZONE f.timezone)::date
      = (CAST(:moment AS timestamptz) AT TIME ZONE f.timezone)::date
  AND EXISTS (SELECT 1 FROM clinical.encounter_participant p
               WHERE p.encounter_id = e.id AND p.individual_practitioner_id = :practitioner
                 AND p.type_code IN ('ATND', 'PPRF'))
ORDER BY a.start, a.id LIMIT 1
""")


class SqlWorkspaceRepository:
    async def steps(self, db: AsyncSession, appointment_id: UUID) -> VisitSteps:
        r = (await db.execute(_STEPS, {"appointment": appointment_id})).mappings().one()
        return VisitSteps(waiting_since=r["waiting"], started_at=r["started"],
                          room_id=r["location_id"], room_name=r["room_name"],
                          telehealth=r["telehealth"])

    async def attending(self, db: AsyncSession, encounter_id: UUID) -> UUID | None:
        found: UUID | None = (await db.execute(_ATTENDING, {"encounter": encounter_id})
                              ).scalar_one_or_none()
        return found

    async def results_to_review(self, db: AsyncSession, patient_id: UUID) -> int:
        return int((await db.execute(_RESULTS, {"patient": patient_id})).scalar_one())

    async def draft_orders(self, db: AsyncSession, encounter_id: UUID) -> list[Draft]:
        rows = (await db.execute(_ORDERS, {"encounter": encounter_id})).mappings()
        return [Draft(r["id"], r["name"]) for r in rows]

    async def draft_prescriptions(self, db: AsyncSession, encounter_id: UUID) -> list[Draft]:
        rows = (await db.execute(_PRESCRIPTIONS, {"encounter": encounter_id})).mappings()
        return [Draft(r["id"], r["name"]) for r in rows]

    async def open_drafts(self, db: AsyncSession, encounter_id: UUID
                          ) -> list[tuple[UUID, UUID | None]]:
        """Each open draft note with its author's practitioner, the newest first."""
        rows = (await db.execute(_DRAFT_NOTES, {"encounter": encounter_id})).mappings()
        return [(r["id"], r["author"]) for r in rows]

    async def has_consent(self, db: AsyncSession, patient_id: UUID, kind: str) -> bool:
        found: bool = (await db.execute(_CONSENT, {"patient": patient_id, "kind": kind})
                       ).scalar_one()
        return found

    async def missing_consents(self, db: AsyncSession, patient_id: UUID) -> list[str]:
        return [str(k) for k in (await db.execute(_MISSING_CONSENTS, {"patient": patient_id})
                                 ).scalars()]

    async def appointment_type(self, db: AsyncSession, appointment_id: UUID) -> UUID | None:
        found: UUID | None = (await db.execute(_TYPE, {"appointment": appointment_id})
                              ).scalar_one_or_none()
        return found

    async def visit_day(self, db: AsyncSession, encounter_id: UUID, moment: datetime
                        ) -> tuple[date, date]:
        """The visit's day and ``moment``'s, both in the facility's time zone (D40)."""
        r = (await db.execute(_VISIT_DAY, {"encounter": encounter_id, "moment": moment})
             ).mappings().one()
        return r["visit"], r["other"]

    async def next_waiting(self, db: AsyncSession, practitioner_id: UUID,
                           facilities: Iterable[UUID], moment: datetime
                           ) -> tuple[UUID, UUID] | None:
        r = (await db.execute(_NEXT, {"practitioner": practitioner_id, "moment": moment,
                                      "facilities": list(facilities)})).first()
        return None if r is None else (r[0], r[1])
