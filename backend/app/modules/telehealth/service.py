"""Video visits (D134; #635 W1): start from a telehealth appointment, join, read and end.

Starting checks the patient in (if not yet) and starts the consultation through Vimal's
services, then creates the video visit, all in the caller's one transaction (no commit here).
Joining answers with a two-minute token for one room from core (``app.core.video``); the token
is never logged, and never in an event or an audit row. Rules here are plain code with tests.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import video
from app.core.access import require_facility
from app.core.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import Conflict, NotFound, PreconditionFailed, PreconditionRequired

from .repository import Appointment, VideoVisitRepository, VideoVisitRow

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[Any]]
CheckIn = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[UUID]]
"""Virtual check-in (D16, class VR) in the caller's transaction; returns the encounter."""
StartConsultation = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[None]]
"""``startConsultation`` without committing (#719), which also requires the telehealth consent."""

# A checked-out appointment is stored with the FHIR status ``fulfilled`` (Vimal, #743).
NOT_STARTABLE = frozenset({"cancelled", "fulfilled", "checked-out", "noshow", "entered-in-error"})


def etag(version: int) -> str:
    """A strong ETag from the video visit's version (API_STANDARDS §11)."""
    return f'"{version}"'


def check_version(row: VideoVisitRow, header: str | None) -> None:
    """If-Match (endVideoVisit, x-concurrency if-match-required): 428 without it; 412 with the
    current ETag when it is stale, weak or malformed."""
    if header is None:
        raise PreconditionRequired()
    if header.strip() != etag(row.version):
        raise PreconditionFailed(headers={"ETag": etag(row.version)})


def _ended(row: VideoVisitRow) -> None:
    if row.status == "ended":
        raise Conflict(code="invalid-state-transition", currentState="ended")


async def _appointment(db: AsyncSession, repo: VideoVisitRepository, appointment_id: UUID
                       ) -> Appointment:
    found = await repo.appointment(db, appointment_id)
    if found is None:
        raise NotFound()
    return found


async def start(db: AsyncSession, repo: VideoVisitRepository, check: ChartCheck,
                user: CurrentUser, appointment_id: UUID, *, check_in: CheckIn,
                start_consultation: StartConsultation) -> VideoVisitRow:
    """startVideoVisit: 404 for an appointment the clinic can't see or at a facility not the
    user's (a write, D138 (2a)); the chart check (D37, D138); 409 for a type that isn't
    telehealth, a closed appointment or an ended visit. Started again, the same visit."""
    appointment = await _appointment(db, repo, appointment_id)
    require_facility(user, appointment.facility_id)
    await check(db, user, appointment.patient_id)
    if not appointment.telehealth:
        raise Conflict("Not a telehealth appointment", code="invalid-state-transition",
                       currentState=appointment.status)
    if appointment.status in NOT_STARTABLE:
        raise Conflict(code="invalid-state-transition", currentState=appointment.status)
    existing = await repo.by_appointment(db, appointment_id, lock=True)
    if existing is not None:
        _ended(existing)
        return existing
    encounter_id = appointment.encounter_id
    if appointment.status != "checked-in" or encounter_id is None:
        encounter_id = await check_in(db, user, appointment_id)
    await start_consultation(db, user, encounter_id)
    return await repo.create(db, appointment, encounter_id, video.new_room(), user.id)


async def read(db: AsyncSession, repo: VideoVisitRepository, check: ChartCheck,
               user: CurrentUser, appointment_id: UUID) -> VideoVisitRow:
    """getVideoVisit: a read, so from any facility of the clinic (D138 (2)); 404 when none."""
    appointment = await _appointment(db, repo, appointment_id)
    await check(db, user, appointment.patient_id)
    found = await repo.by_appointment(db, appointment_id)
    if found is None:
        raise NotFound()
    return found


async def _staff_visit(db: AsyncSession, repo: VideoVisitRepository, check: ChartCheck,
                       user: CurrentUser, video_visit_id: UUID, *, lock: bool) -> VideoVisitRow:
    found = await repo.get(db, video_visit_id, lock=lock)
    if found is None:
        raise NotFound()
    require_facility(user, found.facility_id)  # taking part is not a read (D138 (2a))
    await check(db, user, found.patient_id)
    _ended(found)
    return found


async def join_as_staff(db: AsyncSession, repo: VideoVisitRepository, check: ChartCheck,
                        settings: Settings, user: CurrentUser, video_visit_id: UUID
                        ) -> tuple[VideoVisitRow, video.Join]:
    """joinVideoVisit: the clinician who started it is the moderator, other staff take part."""
    found = await _staff_visit(db, repo, check, user, video_visit_id, lock=False)
    role: video.Role = "moderator" if found.started_by == user.id else "participant"
    return found, video.join(settings, found.room_name, display_name=user.display_name or None,
                             role=role)


async def join_as_patient(db: AsyncSession, repo: VideoVisitRepository, settings: Settings,
                          patient_id: UUID, appointment_id: UUID
                          ) -> tuple[VideoVisitRow, video.Join]:
    """joinMyVideoVisit (D84): the session patient's own telehealth appointment only, else 404;
    409 until the clinician has started it, or once it ended. Shown only as "Patient"."""
    appointment = await repo.appointment(db, appointment_id)
    if appointment is None or appointment.patient_id != patient_id or not appointment.telehealth:
        raise NotFound()
    found = await repo.by_appointment(db, appointment_id, lock=True)
    if found is None:
        raise Conflict("Your clinician hasn't started the visit yet",
                       code="invalid-state-transition", currentState="not-started")
    _ended(found)
    joined = await repo.patient_joined(db, found.id)
    return joined, video.join(settings, joined.room_name, display_name=None, role="participant")


async def end(db: AsyncSession, repo: VideoVisitRepository, check: ChartCheck,
              user: CurrentUser, video_visit_id: UUID, if_match: str | None) -> VideoVisitRow:
    """endVideoVisit: closes the room for everyone; the encounter goes on (Sign & finish)."""
    found = await _staff_visit(db, repo, check, user, video_visit_id, lock=True)
    check_version(found, if_match)
    return await repo.end(db, found.id, user.id)
