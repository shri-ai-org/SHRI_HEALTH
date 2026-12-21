"""Video visits' storage (D134; #635 W1): the Protocol the service uses.

The table (``clinical.video_visit``) is Anand's migration 0048 (asked on #85, 7884654718); the
SQL repository below follows its agreed columns. Rows carry only opaque IDs, the random room
name, states and times; no patient data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import RowMapping, TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Appointment:
    id: UUID
    patient_id: UUID
    facility_id: UUID
    status: str  # booked, arrived, checked-in, …, cancelled, checked-out
    telehealth: bool
    encounter_id: UUID | None


@dataclass(frozen=True)
class VideoVisitRow:
    id: UUID
    appointment_id: UUID
    encounter_id: UUID
    patient_id: UUID
    facility_id: UUID
    room_name: str  # never returned except in a join answer
    status: str  # waiting, in-progress, ended
    started_at: datetime
    started_by: UUID
    started_by_name: str
    patient_joined_at: datetime | None = None
    ended_at: datetime | None = None
    ended_by: UUID | None = None
    ended_by_name: str | None = None
    version: int = 1


class VideoVisitRepository(Protocol):
    async def appointment(self, db: AsyncSession, appointment_id: UUID) -> Appointment | None:
        """The appointment as the clinic sees it (RLS), with whether its type is telehealth."""
    async def by_appointment(self, db: AsyncSession, appointment_id: UUID, *,
                             lock: bool = False) -> VideoVisitRow | None: ...
    async def get(self, db: AsyncSession, video_visit_id: UUID, *,
                  lock: bool = False) -> VideoVisitRow | None: ...
    async def create(self, db: AsyncSession, appointment: Appointment, encounter_id: UUID,
                     room_name: str, user_id: UUID) -> VideoVisitRow: ...
    async def patient_joined(self, db: AsyncSession, video_visit_id: UUID) -> VideoVisitRow:
        """``in-progress``, and ``patient_joined_at`` the first time."""
    async def end(self, db: AsyncSession, video_visit_id: UUID, user_id: UUID
                  ) -> VideoVisitRow: ...


# ------------------------------------------------------------------- SQL (clinical.video_visit)
# Columns as agreed for migration 0048 (#85, 7884654718; Anand, 7902634014). The API role
# (shri_app) selects, inserts and updates; never deletes. RLS keeps every row in the clinic.
_APPOINTMENT = text("""
SELECT a.id, a.subject_patient_id AS patient_id, a.ext_facility_id AS facility_id, a.status,
       t.is_telehealth AS telehealth,
       (SELECT e.id FROM clinical.encounter e
         WHERE e.appointment_id = a.id AND e.status <> 'entered-in-error'
         ORDER BY e.created_at DESC, e.id LIMIT 1) AS encounter_id
FROM clinical.appointment a
JOIN admin.appointment_type t ON t.id = a.ext_appointment_type_id
WHERE a.id = :id
""")

_COLUMNS = """
v.id, v.appointment_id, v.encounter_id, v.patient_id, a.ext_facility_id AS facility_id,
v.room_name, v.status, v.started_at, v.started_by, su.display_name AS started_by_name,
v.patient_joined_at, v.ended_at, v.ended_by, eu.display_name AS ended_by_name, v.version
"""
_FROM = """
FROM clinical.video_visit v
JOIN clinical.appointment a ON a.id = v.appointment_id
JOIN admin.app_user su ON su.id = v.started_by
LEFT JOIN admin.app_user eu ON eu.id = v.ended_by
"""


# The portal's role (shri_portal, D93) never reads admin.app_user: no staff names there.
_PORTAL_COLUMNS = _COLUMNS.replace("su.display_name", "NULL").replace("eu.display_name", "NULL")
_PORTAL_FROM = """
FROM clinical.video_visit v
JOIN clinical.appointment a ON a.id = v.appointment_id
"""


def _select(where: str, lock: bool, *, staff: bool = True) -> TextClause:
    # FOR UPDATE OF v: only the video visit row is locked, never the appointment or users.
    columns, source = (_COLUMNS, _FROM) if staff else (_PORTAL_COLUMNS, _PORTAL_FROM)
    return text(f"SELECT {columns} {source} WHERE {where}"  # noqa: S608 (constants only)
                + (" FOR UPDATE OF v" if lock else ""))


def _row(r: RowMapping) -> VideoVisitRow:
    return VideoVisitRow(
        id=r["id"], appointment_id=r["appointment_id"], encounter_id=r["encounter_id"],
        patient_id=r["patient_id"], facility_id=r["facility_id"], room_name=r["room_name"],
        status=r["status"], started_at=r["started_at"], started_by=r["started_by"],
        started_by_name=r["started_by_name"] or "", patient_joined_at=r["patient_joined_at"],
        ended_at=r["ended_at"], ended_by=r["ended_by"], ended_by_name=r["ended_by_name"],
        version=int(r["version"]))


class SqlVideoVisitRepository:
    """``clinical.video_visit`` through the caller's tenant session (RLS forced)."""

    staff = True

    async def appointment(self, db: AsyncSession, appointment_id: UUID) -> Appointment | None:
        r = (await db.execute(_APPOINTMENT, {"id": appointment_id})).mappings().one_or_none()
        if r is None:
            return None
        return Appointment(id=r["id"], patient_id=r["patient_id"], facility_id=r["facility_id"],
                           status=r["status"], telehealth=bool(r["telehealth"]),
                           encounter_id=r["encounter_id"])

    async def by_appointment(self, db: AsyncSession, appointment_id: UUID, *,
                             lock: bool = False) -> VideoVisitRow | None:
        r = (await db.execute(_select("v.appointment_id = :id", lock, staff=self.staff),
                              {"id": appointment_id})).mappings().one_or_none()
        return _row(r) if r is not None else None

    async def get(self, db: AsyncSession, video_visit_id: UUID, *,
                  lock: bool = False) -> VideoVisitRow | None:
        r = (await db.execute(_select("v.id = :id", lock, staff=self.staff),
                              {"id": video_visit_id})).mappings().one_or_none()
        return _row(r) if r is not None else None

    async def create(self, db: AsyncSession, appointment: Appointment, encounter_id: UUID,
                     room_name: str, user_id: UUID) -> VideoVisitRow:
        new_id = uuid4()
        await db.execute(text("""
            INSERT INTO clinical.video_visit
                (id, tenant_id, appointment_id, encounter_id, patient_id, room_name, status,
                 started_at, started_by, version)
            VALUES (:id, NULLIF(current_setting('app.current_tenant_id', true), '')::uuid,
                    :appointment, :encounter, :patient, :room, 'waiting', now(), :user, 1)
        """), {"id": new_id, "appointment": appointment.id, "encounter": encounter_id,
               "patient": appointment.patient_id, "room": room_name, "user": user_id})
        return await self._must(db, new_id)

    async def patient_joined(self, db: AsyncSession, video_visit_id: UUID) -> VideoVisitRow:
        await db.execute(text("""
            UPDATE clinical.video_visit
               SET status = 'in-progress',
                   patient_joined_at = coalesce(patient_joined_at, now()),
                   version = version + CASE WHEN patient_joined_at IS NULL THEN 1 ELSE 0 END
             WHERE id = :id AND status <> 'ended'
        """), {"id": video_visit_id})
        return await self._must(db, video_visit_id)

    async def end(self, db: AsyncSession, video_visit_id: UUID, user_id: UUID
                  ) -> VideoVisitRow:
        await db.execute(text("""
            UPDATE clinical.video_visit
               SET status = 'ended', ended_at = now(), ended_by = :user, version = version + 1
             WHERE id = :id AND status <> 'ended'
        """), {"id": video_visit_id, "user": user_id})
        return await self._must(db, video_visit_id)

    async def _must(self, db: AsyncSession, video_visit_id: UUID) -> VideoVisitRow:
        found = await self.get(db, video_visit_id)
        if found is None:  # RLS hid a row this transaction just wrote: never expected
            raise RuntimeError("video visit not readable after write")
        return found


class SqlPortalVideoVisitRepository(SqlVideoVisitRepository):
    """The patient's own path (portal_db, shri_portal): no staff names are read."""

    staff = False
