"""Flowsheet reads (#635 W8). The writes are the database package's, through
``flowsheets_store``."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.fhir_store import OBSERVATION_REPLACES
from app.db.models import systems
from app.db.neuro_warnings import RULE_CODES, neuro_warnings

from ..patients.schemas import StaffRef
from . import flowsheets_schemas as fs
from .flowsheets_rules import SCALES, Kind, Reading, Rule, not_comparable, unsettled
from .repository import EncounterHead


@dataclass(frozen=True)
class EntryHead:
    """What a change to an entry checks first: whose, where, who recorded it and its state."""
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    facility_id: UUID | None
    kind: Kind
    status: str
    pending: bool
    version: int
    created_by_user_id: UUID | None


@dataclass(frozen=True)
class DueOrder:
    """One neuro-check order; ``ended_at`` is None for the current one."""
    id: UUID
    minutes: fs.Interval
    ordered_by: StaffRef
    ordered_at: datetime
    ended_at: datetime | None = None
    ended_by: StaffRef | None = None
    end_reason: str | None = None

    @property
    def every(self) -> timedelta:
        return timedelta(minutes=self.minutes)


@dataclass(frozen=True)
class Activity:
    """The visit's latest check, when an entry of it last changed in any way, and the database's
    time: what's due is compared with the clock that stamped the orders and the entries."""
    last_check_at: datetime | None
    changed_at: datetime | None
    now: datetime


@dataclass(frozen=True)
class WarnedReading:
    entry_id: UUID
    total: int
    effective_at: datetime
    pending: bool


@dataclass(frozen=True)
class StoredWarning:
    id: UUID
    rule: Rule
    best: WarnedReading
    latest: WarnedReading
    raised_at: datetime
    acknowledged_by: StaffRef | None = None
    acknowledged_at: datetime | None = None
    withdrawn_by: StaffRef | None = None
    withdrawn_at: datetime | None = None

    @property
    def key(self) -> tuple[Rule, UUID, UUID]:
        return self.rule, self.best.entry_id, self.latest.entry_id


#: The most visits the worklist reads at once; a clinic day has far fewer open stroke visits.
WORKLIST_CAP = 500


@dataclass(frozen=True)
class WorklistVisit:
    """An open visit for the neuro checks worklist, with what one query can say about it."""
    head: EncounterHead
    patient_name: str
    room_name: str | None
    nihss: fs.FlowsheetReading | None
    gcs: fs.FlowsheetReading | None
    pending: int


class FlowsheetRepository(Protocol):
    async def period(self, db: AsyncSession, encounter_id: UUID
                     ) -> tuple[datetime, datetime | None]:
        """When the visit started, and when it ended if it has."""
        ...

    async def head(self, db: AsyncSession, entry_id: UUID) -> EntryHead | None: ...

    async def worklist(self, db: AsyncSession, facility_ids: Sequence[UUID], since: datetime
                       ) -> list[WorklistVisit]:
        """The open visits at these facilities (D140: not checked out or closed) with neuro checks
        ordered, or a NIHSS or GCS entry at or after ``since``; at most WORKLIST_CAP."""
        ...

    async def checked_out(self, db: AsyncSession, encounter_id: UUID) -> bool:
        """Whether the visit's appointment is checked out (``fulfilled``). A visit without an
        appointment (under observation) never is; it ends when the encounter closes."""
        ...

    async def entries(self, db: AsyncSession, patient_id: UUID, *, kind: Kind | None = None,
                      encounter_id: UUID | None = None, since: datetime | None = None,
                      entry_id: UUID | None = None, facility_ids: Sequence[UUID] | None = None,
                      include_entered_in_error: bool = False, limit: int, offset: int = 0
                      ) -> list[fs.FlowsheetEntry]: ...

    async def readings(self, db: AsyncSession, encounter_id: UUID) -> list[Reading]:
        """The visit's current entries, pending ones too, without those entered in error."""
        ...

    async def activity(self, db: AsyncSession, encounter_id: UUID) -> Activity: ...

    async def orders(self, db: AsyncSession, encounter_id: UUID) -> list[DueOrder]:
        """The visit's neuro-check orders, newest first."""
        ...

    async def stored_warnings(self, db: AsyncSession, encounter_id: UUID) -> list[StoredWarning]:
        """The visit's warnings, newest first, acknowledged and withdrawn ones too."""
        ...

    async def unsettled(self, db: AsyncSession, encounter_id: UUID) -> set[UUID]:
        """The visit's corrected entries whose newest correction is still pending."""
        ...

    async def warning_visit(self, db: AsyncSession, warning_id: UUID) -> UUID | None: ...



# ----------------------------------------------------------------------------------------- SQL
#: The assessments: one ``survey`` Observation each, the total as its value (fhir_store's
#: record_assessment). ``preliminary`` while an MA's entry is pending, ``final`` once verified.
_KINDS: dict[str, Kind] = {"72089-6": "nihss", "9269-2": "gcs"}
_ASSESSMENT = """
  AND o.code_system = :loinc AND o.code_code = ANY(:codes)
  AND EXISTS (SELECT 1 FROM clinical.observation_category k
               WHERE k.observation_id = o.id AND k.category_code = 'survey')
"""
_REPLACED = """(SELECT substring(x -> 'valueReference' ->> 'reference' FROM 'Observation/(.+)$')
   FROM jsonb_array_elements({alias}.extension) x WHERE x ->> 'url' = :replaces LIMIT 1)"""
_PERIOD = text("SELECT coalesce(period_start, created_at), period_end FROM clinical.encounter "
               "WHERE id = :e")
_CHECKED_OUT = text("SELECT EXISTS (SELECT 1 FROM clinical.encounter e JOIN clinical.appointment a "
                    "ON a.id = e.appointment_id WHERE e.id = :e AND a.status = 'fulfilled')")
_HEAD = text("""
SELECT o.id, o.subject_patient_id, o.encounter_id, e.ext_facility_id, o.code_code, o.status,
       o.status = 'preliminary' AS pending, o.meta_version_id, o.created_by_user_id
FROM clinical.observation o JOIN clinical.encounter e ON e.id = o.encounter_id
WHERE o.id = :id
""" + _ASSESSMENT)
_ENTRIES = text(f"""
SELECT o.id, o.subject_patient_id, o.encounter_id, o.code_code, o.effective_date_time, o.status,
       o.value_quantity_value AS total, o.meta_version_id, o.created_by_user_id, o.created_at,
       o.verified_by_user_id, o.verified_at, {_REPLACED.format(alias="o")} AS corrects,
       (SELECT n.id FROM clinical.observation n
         WHERE n.encounter_id = o.encounter_id AND o.status = 'entered-in-error'
           AND {_REPLACED.format(alias="n")} = o.id::text LIMIT 1) AS corrected_by,
       v.reason_text, v.recorded, v.created_by_user_id AS changed_by,
       (SELECT jsonb_agg(jsonb_build_object(
                 'code', c.code_code, 'display', c.code_display,
                 'value', c.value_quantity_value::int, 'notTestable', c.data_absent_reason_text)
                 ORDER BY c.sequence)
          FROM clinical.observation_component c WHERE c.observation_id = o.id) AS items
FROM clinical.observation o
JOIN clinical.encounter e ON e.id = o.encounter_id
LEFT JOIN LATERAL (SELECT p.reason_text, p.recorded, p.created_by_user_id
                     FROM clinical.provenance p
                    WHERE p.target_resource_type = 'Observation' AND p.target_id = o.id
                      AND p.activity_code = 'NULLIFY' AND o.status = 'entered-in-error'
                    ORDER BY p.recorded DESC LIMIT 1) v ON true
WHERE o.subject_patient_id = :patient
  AND (CAST(:encounter AS uuid) IS NULL OR o.encounter_id = CAST(:encounter AS uuid))
  AND (CAST(:facilities AS uuid[]) IS NULL
       OR e.ext_facility_id = ANY(CAST(:facilities AS uuid[])))
  AND (CAST(:id AS uuid) IS NULL OR o.id = CAST(:id AS uuid))
  AND (CAST(:since AS timestamptz) IS NULL
       OR o.effective_date_time >= CAST(:since AS timestamptz))
  AND (:include_eie OR o.status <> 'entered-in-error')
{_ASSESSMENT}
ORDER BY o.effective_date_time DESC, o.created_at DESC, o.id
LIMIT :limit OFFSET :offset
""")  # noqa: S608 (fixed text only)
_READINGS = text("""
SELECT o.id, o.encounter_id, o.code_code, o.value_quantity_value AS total, o.effective_date_time,
       o.created_at,
       ARRAY(SELECT c.code_code FROM clinical.observation_component c
              WHERE c.observation_id = o.id AND c.value_quantity_value IS NOT NULL) AS scored
FROM clinical.observation o
WHERE o.encounter_id = ANY(:encounters) AND o.status <> 'entered-in-error'
""" + _ASSESSMENT)  # noqa: S608 (fixed text only)
_ACTIVITY = text("""
SELECT max(o.effective_date_time) FILTER (WHERE o.status <> 'entered-in-error') AS last_check,
       max(o.meta_last_updated) AS changed, now() AS now
FROM clinical.observation o WHERE o.encounter_id = :encounter
""" + _ASSESSMENT)
_ORDERS = text("""
SELECT s.id, s.ext_repeat_minutes, s.ext_signed_by_user_id, s.ext_signed_at, s.status,
       s.ext_cancel_reason, p.recorded, p.created_by_user_id AS ended_by
FROM clinical.service_request s
LEFT JOIN LATERAL (SELECT x.recorded, x.created_by_user_id FROM clinical.provenance x
                    WHERE x.target_resource_type = 'ServiceRequest' AND x.target_id = s.id
                      AND x.activity_code = 'ABORT' ORDER BY x.recorded DESC LIMIT 1) p ON true
WHERE s.encounter_id = :encounter AND s.ext_repeat_minutes IS NOT NULL
  AND s.ext_signed_at IS NOT NULL
ORDER BY s.ext_signed_at DESC, s.status = 'active' DESC, s.id LIMIT 100
""")
_CORRECTIONS = text(f"""
SELECT o.id, o.status, {_REPLACED.format(alias="o")} AS corrects
FROM clinical.observation o WHERE o.encounter_id = :encounter
{_ASSESSMENT}""")  # noqa: S608 (fixed text only)
_LATEST = """(SELECT o.id, o.value_quantity_value AS total, o.effective_date_time,
          o.status = 'preliminary' AS pending
   FROM clinical.observation o
   WHERE o.encounter_id = v.id AND o.status <> 'entered-in-error'
     AND o.code_system = :loinc AND o.code_code = '{code}'
     AND EXISTS (SELECT 1 FROM clinical.observation_category k
                  WHERE k.observation_id = o.id AND k.category_code = 'survey')
   ORDER BY o.effective_date_time DESC, o.created_at DESC LIMIT 1)"""
_WORKLIST = text(f"""
WITH v AS (
  SELECT e.id, e.subject_patient_id, e.ext_facility_id, e.status, e.meta_version_id,
         e.appointment_id
  FROM clinical.encounter e
  LEFT JOIN clinical.appointment a ON a.id = e.appointment_id
  WHERE e.status IN ('arrived', 'triaged', 'in-progress')
    AND e.ext_facility_id = ANY(:facilities)
    AND (a.id IS NULL OR a.status <> 'fulfilled')
    AND (EXISTS (SELECT 1 FROM clinical.service_request s
                  WHERE s.encounter_id = e.id AND s.status = 'active'
                    AND s.ext_repeat_minutes IS NOT NULL AND s.ext_signed_at IS NOT NULL)
         OR EXISTS (SELECT 1 FROM clinical.observation o
                     WHERE o.encounter_id = e.id AND o.status <> 'entered-in-error'
                       AND o.effective_date_time >= :since {_ASSESSMENT}))
  ORDER BY e.id LIMIT {WORKLIST_CAP}
)
SELECT v.*, n.given, n.family,
       (SELECT l.name FROM clinical.encounter_location x
          JOIN clinical.location l ON l.id = x.location_id
         WHERE x.encounter_id = v.id AND x.status = 'active'
         ORDER BY x.period_start DESC NULLS LAST LIMIT 1) AS room_name,
       nihss.id AS nihss_id, nihss.total AS nihss_total, nihss.effective_date_time AS nihss_at,
       nihss.pending AS nihss_pending,
       gcs.id AS gcs_id, gcs.total AS gcs_total, gcs.effective_date_time AS gcs_at,
       gcs.pending AS gcs_pending,
       (SELECT count(*) FROM clinical.observation o
         WHERE o.encounter_id = v.id AND o.status = 'preliminary' {_ASSESSMENT}) AS pending
FROM v
LEFT JOIN LATERAL (SELECT x.given, x.family FROM clinical.human_name x
                    WHERE x.patient_id = v.subject_patient_id
                    ORDER BY (x.use = 'official') DESC, x.created_at LIMIT 1) n ON true
LEFT JOIN LATERAL {_LATEST.format(code="72089-6")} nihss ON true
LEFT JOIN LATERAL {_LATEST.format(code="9269-2")} gcs ON true
""")  # noqa: S608 (fixed text only)
_WARNED = text("SELECT id, value_quantity_value AS total, effective_date_time, verified_at "
               "FROM clinical.observation WHERE id = ANY(:ids)")
_WARNING_VISIT = text("""
SELECT o.encounter_id FROM clinical.detected_issue d
JOIN admin.cds_rule r ON r.id = d.ext_cds_rule_id AND r.code = ANY(:rules)
JOIN clinical.detected_issue_implicated i ON i.detected_issue_id = d.id
JOIN clinical.observation o ON o.id = i.observation_id
WHERE d.id = :id LIMIT 1
""")
#: Who someone is on screen: their practitioner's official name, else their account's name.
_STAFF = text("""
SELECT u.id, coalesce(nullif(n.name, ''), u.display_name) AS name FROM admin.app_user u
LEFT JOIN LATERAL (SELECT concat_ws(' ', nullif(array_to_string(h.prefix, ' '), ''),
                                    nullif(array_to_string(h.given, ' '), ''), h.family,
                                    nullif(array_to_string(h.suffix, ' '), '')) AS name
                     FROM clinical.human_name h WHERE h.practitioner_id = u.practitioner_id
                    ORDER BY (h.use = 'official') DESC, h.created_at LIMIT 1) n ON true
WHERE u.id = ANY(:ids)
""")


async def staff(db: AsyncSession, ids: Iterable[UUID | None]) -> dict[UUID, StaffRef]:
    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    rows = (await db.execute(_STAFF, {"ids": wanted})).all()
    return {r.id: StaffRef(id=r.id, display_name=" ".join(r.name.split())) for r in rows}


def _entry(r: Any, who: Mapping[UUID, StaffRef], apart: Collection[UUID]) -> fs.FlowsheetEntry:
    kind = _KINDS[r["code_code"]]
    items = [fs.FlowsheetItem(code=i["code"], value=i["value"], not_testable=i["notTestable"],
                              display=SCALES[kind].items[i["code"]].display)
             for i in r["items"] or []]
    return fs.FlowsheetEntry(
        id=r["id"], patient_id=r["subject_patient_id"], encounter_id=r["encounter_id"],
        flowsheet=kind, effective_at=r["effective_date_time"], total=int(r["total"]),
        total_complete=bool(items) and all(i.value is not None for i in items), items=items,
        recorded_by=who[r["created_by_user_id"]],
        verification="verified" if r["verified_at"] is not None else "pending",
        verified_by=who.get(r["verified_by_user_id"]), verified_at=r["verified_at"],
        status="entered-in-error" if r["status"] == "entered-in-error" else "final",
        comparable=None if r["status"] == "entered-in-error" else r["id"] not in apart,
        corrects_entry_id=r["corrects"], corrected_by_entry_id=r["corrected_by"],
        status_reason=r["reason_text"], status_changed_at=r["recorded"],
        status_changed_by=who.get(r["changed_by"]), version=f'"{r["meta_version_id"]}"')


def _reading(r: RowMapping, kind: str) -> fs.FlowsheetReading | None:
    if r[f"{kind}_id"] is None:
        return None
    return fs.FlowsheetReading(entry_id=r[f"{kind}_id"], total=int(r[f"{kind}_total"]),
                               effective_at=r[f"{kind}_at"],
                               verification="pending" if r[f"{kind}_pending"] else "verified")


def _worklist_visit(r: RowMapping) -> WorklistVisit:
    given = " ".join(r["given"] or [])
    name = " ".join(f"{given} {r['family'] or ''}".split()) or "Unnamed"
    return WorklistVisit(
        head=EncounterHead(id=r["id"], patient_id=r["subject_patient_id"],
                           facility_id=r["ext_facility_id"], status=r["status"],
                           version=r["meta_version_id"], appointment_id=r["appointment_id"]),
        patient_name=name, room_name=r["room_name"], nihss=_reading(r, "nihss"),
        gcs=_reading(r, "gcs"), pending=int(r["pending"]))


class SqlFlowsheetRepository:
    async def period(self, db: AsyncSession, encounter_id: UUID
                     ) -> tuple[datetime, datetime | None]:
        r = (await db.execute(_PERIOD, {"e": encounter_id})).one()
        return r[0], r[1]

    async def worklist(self, db: AsyncSession, facility_ids: Sequence[UUID], since: datetime
                       ) -> list[WorklistVisit]:
        rows = (await db.execute(_WORKLIST, {
            "facilities": list(facility_ids), "since": since, "loinc": systems.LOINC,
            "codes": list(_KINDS)})).mappings()
        return [_worklist_visit(r) for r in rows]

    async def checked_out(self, db: AsyncSession, encounter_id: UUID) -> bool:
        return bool((await db.execute(_CHECKED_OUT, {"e": encounter_id})).scalar_one())

    async def head(self, db: AsyncSession, entry_id: UUID) -> EntryHead | None:
        r = (await db.execute(_HEAD, {"id": entry_id, "loinc": systems.LOINC,
                                      "codes": list(_KINDS)})).one_or_none()
        if r is None:
            return None
        return EntryHead(id=r.id, patient_id=r.subject_patient_id, encounter_id=r.encounter_id,
                         facility_id=r.ext_facility_id, kind=_KINDS[r.code_code], status=r.status,
                         pending=r.pending, version=r.meta_version_id,
                         created_by_user_id=r.created_by_user_id)

    async def entries(self, db: AsyncSession, patient_id: UUID, *, kind: Kind | None = None,
                      encounter_id: UUID | None = None, since: datetime | None = None,
                      entry_id: UUID | None = None, facility_ids: Sequence[UUID] | None = None,
                      include_entered_in_error: bool = False, limit: int, offset: int = 0
                      ) -> list[fs.FlowsheetEntry]:
        rows = (await db.execute(_ENTRIES, {
            "patient": patient_id, "loinc": systems.LOINC, "replaces": OBSERVATION_REPLACES,
            "codes": [SCALES[kind].code] if kind else list(_KINDS), "encounter": encounter_id,
            "since": since, "id": entry_id,
            "facilities": None if facility_ids is None else list(facility_ids),
            "include_eie": include_entered_in_error, "limit": limit, "offset": offset,
        })).mappings().all()
        who = await staff(db, (r[c] for r in rows for c in (
            "created_by_user_id", "verified_by_user_id", "changed_by")))
        by_visit = await self._readings(db, {r["encounter_id"] for r in rows})
        apart = set().union(*(not_comparable(visit) for visit in by_visit.values()))
        return [_entry(r, who, apart) for r in rows]

    async def readings(self, db: AsyncSession, encounter_id: UUID) -> list[Reading]:
        return (await self._readings(db, {encounter_id})).get(encounter_id, [])

    async def _readings(self, db: AsyncSession, encounter_ids: Collection[UUID]
                        ) -> dict[UUID, list[Reading]]:
        if not encounter_ids:
            return {}
        rows = (await db.execute(_READINGS, {"encounters": list(encounter_ids),
                                             "loinc": systems.LOINC,
                                             "codes": list(_KINDS)})).all()
        found: dict[UUID, list[Reading]] = {}
        for r in rows:
            found.setdefault(r.encounter_id, []).append(
                Reading(r.id, _KINDS[r.code_code], int(r.total), r.effective_date_time,
                        r.created_at, frozenset(r.scored)))
        return found

    async def activity(self, db: AsyncSession, encounter_id: UUID) -> Activity:
        r = (await db.execute(_ACTIVITY, {"encounter": encounter_id, "loinc": systems.LOINC,
                                          "codes": list(_KINDS)})).one()
        return Activity(last_check_at=r.last_check, changed_at=r.changed, now=r.now)

    async def orders(self, db: AsyncSession, encounter_id: UUID) -> list[DueOrder]:
        rows = (await db.execute(_ORDERS, {"encounter": encounter_id})).all()
        who = await staff(db, (i for r in rows for i in (r.ext_signed_by_user_id, r.ended_by)))
        return [DueOrder(id=r.id, minutes=r.ext_repeat_minutes,
                         ordered_by=who[r.ext_signed_by_user_id], ordered_at=r.ext_signed_at,
                         **({} if r.status == "active" else {
                             "ended_at": r.recorded, "ended_by": who.get(r.ended_by),
                             "end_reason": r.ext_cancel_reason})) for r in rows]

    async def stored_warnings(self, db: AsyncSession, encounter_id: UUID) -> list[StoredWarning]:
        found = await neuro_warnings(db, encounter_id)
        if not found:
            return []
        ids = {i for w in found for i in (w.best_id, w.latest_id)}
        rows = (await db.execute(_WARNED, {"ids": list(ids)})).all()
        seen = {r.id: WarnedReading(r.id, int(r.total), r.effective_date_time,
                                    pending=r.verified_at is None) for r in rows}
        who = await staff(db, (i for w in found for i in (w.acknowledged_by_user_id,
                                                          w.withdrawn_by_user_id)))
        return [StoredWarning(
            id=w.id, rule="nihss-rise" if w.rule == "nihss-rise" else "gcs-fall",
            best=seen[w.best_id], latest=seen[w.latest_id], raised_at=w.raised_at,
            acknowledged_by=who.get(w.acknowledged_by_user_id) if w.acknowledged_by_user_id
            else None, acknowledged_at=w.acknowledged_at,
            withdrawn_by=who.get(w.withdrawn_by_user_id) if w.withdrawn_by_user_id else None,
            withdrawn_at=w.withdrawn_at) for w in found]

    async def unsettled(self, db: AsyncSession, encounter_id: UUID) -> set[UUID]:
        rows = (await db.execute(_CORRECTIONS, {
            "encounter": encounter_id, "replaces": OBSERVATION_REPLACES, "loinc": systems.LOINC,
            "codes": list(_KINDS)})).all()
        return unsettled({r.id: UUID(r.corrects) for r in rows if r.corrects},
                         {r.id for r in rows if r.status == "preliminary"})

    async def warning_visit(self, db: AsyncSession, warning_id: UUID) -> UUID | None:
        found: UUID | None = (await db.execute(_WARNING_VISIT, {
            "id": warning_id, "rules": list(RULE_CODES)})).scalar_one_or_none()
        return found
