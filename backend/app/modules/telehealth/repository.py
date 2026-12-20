"""Video visits' storage (D134; #635 W1): the Protocol the service uses.

The table (``clinical.video_visit``) is Anand's migration (asked on #85, 7884654718); the SQL
repository arrives with it, and until then the routes stay unmounted. Rows carry only opaque
IDs, the random room name, states and times; no patient data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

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
