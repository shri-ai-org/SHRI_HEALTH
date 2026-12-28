"""Video visit routes (D134; #635 W1; contracts: scheduling.yaml and portal.yaml, x-owner
thulasi). Thin: the rules are in ``service``; the transaction is committed here.

- ``startVideoVisit``: checks in (virtual, class VR) and starts the consultation through Vimal's
  services without committing (#722, #719), creates the visit, then one commit.
- ``getVideoVisit``: a read, from any facility of the clinic (D138 (2)).
- ``joinVideoVisit`` / ``joinMyVideoVisit``: a two-minute token for one room; never logged,
  never in an event or audit row; ``Cache-Control: no-store``; at most 10 a minute.
- ``endVideoVisit``: If-Match; closes the room; the encounter goes on.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import video
from app.core.config import Settings
from app.core.deps import CurrentUser, PortalPatient, portal_db, require, require_patient
from app.core.errors import ServiceUnavailable
from app.core.shared_limits import STATE as LIMIT_STATE
from app.core.shared_limits import LimitStore

from ..encounters import workspace_schemas as ws
from ..encounters import workspace_service as wservice
from ..encounters.api import Check, Rooms
from ..encounters.workspace_api import Parts
from ..orders.api import DB, Audit
from ..scheduling import service as scheduling
from . import schemas, service
from .repository import (
    SqlPortalVideoVisitRepository,
    SqlVideoVisitRepository,
    VideoVisitRepository,
    VideoVisitRow,
)

router = APIRouter(tags=["scheduling"])
portal_router = APIRouter(tags=["portal"])

APPOINTMENT_VIDEO = "/appointments/{appointmentId}/video-visit"
VIDEO_VISIT = "/video-visits/{videoVisitId}"
NO_STORE = "no-store"


def repository() -> VideoVisitRepository:
    return SqlVideoVisitRepository()


def portal_repository() -> VideoVisitRepository:
    return SqlPortalVideoVisitRepository()


def settings(request: Request) -> Settings:
    found: Settings = request.app.state.settings
    return found


def limits(request: Request) -> LimitStore:
    store: LimitStore = getattr(request.app.state, LIMIT_STATE)
    return store


Repo = Annotated[VideoVisitRepository, Depends(repository)]
PortalRepo = Annotated[VideoVisitRepository, Depends(portal_repository)]
PortalDB = Annotated[AsyncSession, Depends(portal_db)]
Config = Annotated[Settings, Depends(settings)]
Limits = Annotated[LimitStore, Depends(limits)]
AppointmentId = Annotated[UUID, Path(alias="appointmentId")]
VideoVisitId = Annotated[UUID, Path(alias="videoVisitId")]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _staff(user_id: UUID | None, name: str | None) -> schemas.StaffRef | None:
    return schemas.StaffRef(id=user_id, display_name=name or "") if user_id else None


def to_video_visit(row: VideoVisitRow) -> schemas.VideoVisit:
    """The visit as the contract shows it: never the room name (only a join answer has it)."""
    return schemas.VideoVisit(
        id=row.id, appointment_id=row.appointment_id, encounter_id=row.encounter_id,
        status=row.status,
        started_at=row.started_at,
        started_by=schemas.StaffRef(id=row.started_by, display_name=row.started_by_name),
        patient_joined_at=row.patient_joined_at, ended_at=row.ended_at,
        ended_by=_staff(row.ended_by, row.ended_by_name))


def _visit(response: Response, row: VideoVisitRow) -> schemas.VideoVisit:
    response.headers["ETag"] = service.etag(row.version)
    response.headers["Cache-Control"] = NO_STORE
    return to_video_visit(row)


def _join(response: Response, answer: video.Join) -> schemas.VideoVisitJoin:
    response.headers["Cache-Control"] = NO_STORE
    return schemas.VideoVisitJoin(domain=answer.domain, room_name=answer.room_name,
                                  token=answer.token, expires_at=answer.expires_at,
                                  role=answer.role)


@router.post(APPOINTMENT_VIDEO, operation_id="startVideoVisit",
             response_model=schemas.VideoVisit, response_model_exclude_none=True)
async def start_video_visit(
    user: Annotated[CurrentUser, Depends(require("video-visits:start"))],
    appointment_id: AppointmentId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, parts: Parts, rooms: Rooms, audit: Audit, config: Config,
) -> schemas.VideoVisit:
    if not video.configured(config):
        raise ServiceUnavailable("Video visits aren't configured on this server")

    async def check_in(db: AsyncSession, user: CurrentUser, appointment_id: UUID) -> UUID:
        encounter_id, _ = await scheduling.check_in(db, user, appointment_id, False,
                                                    datetime.now(UTC), virtual=True)
        return encounter_id

    async def start_consultation(db: AsyncSession, user: CurrentUser, encounter_id: UUID
                                 ) -> None:
        await wservice.start(db, parts, check, rooms, user, encounter_id,
                             ws.ConsultationStart(), lambda _patient: None, commit=False)

    row = await service.start(db, repo, check, user, appointment_id, check_in=check_in,
                              start_consultation=start_consultation)
    audit(request, [row.patient_id])
    await db.commit()  # check-in, consultation and video visit: together or not at all (D134)
    return _visit(response, row)


@router.get(APPOINTMENT_VIDEO, operation_id="getVideoVisit",
            response_model=schemas.VideoVisit, response_model_exclude_none=True)
async def get_video_visit(
    user: Annotated[CurrentUser, Depends(require("appointments:read"))],
    appointment_id: AppointmentId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit,
) -> schemas.VideoVisit:
    row = await service.read(db, repo, check, user, appointment_id)
    audit(request, [row.patient_id])
    return _visit(response, row)


@router.post(VIDEO_VISIT + "/join", operation_id="joinVideoVisit",
             response_model=schemas.VideoVisitJoin)
async def join_video_visit(
    user: Annotated[CurrentUser, Depends(require("video-visits:join"))],
    video_visit_id: VideoVisitId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit, config: Config, store: Limits,
) -> schemas.VideoVisitJoin:
    await video.limit_joins(store, user.id)
    row, answer = await service.join_as_staff(db, repo, check, config, user, video_visit_id)
    audit(request, [row.patient_id])
    return _join(response, answer)


@router.post(VIDEO_VISIT + "/end", operation_id="endVideoVisit",
             response_model=schemas.VideoVisit, response_model_exclude_none=True)
async def end_video_visit(
    user: Annotated[CurrentUser, Depends(require("video-visits:start"))],
    video_visit_id: VideoVisitId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit, if_match: IfMatch = None,
) -> schemas.VideoVisit:
    row = await service.end(db, repo, check, user, video_visit_id, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _visit(response, row)


@portal_router.post("/portal/me/appointments/{appointmentId}/video-visit/join",
                    operation_id="joinMyVideoVisit", response_model=schemas.VideoVisitJoin)
async def join_my_video_visit(
    patient: Annotated[PortalPatient, Depends(require_patient("portal-video-visits:join"))],
    appointment_id: AppointmentId, response: Response, db: PortalDB, repo: PortalRepo,
    config: Config, store: Limits,
) -> schemas.VideoVisitJoin:
    await video.limit_joins(store, patient.patient_id)
    _, answer = await service.join_as_patient(db, repo, config, patient.patient_id,
                                              appointment_id)
    await db.commit()  # the first join is recorded (patient_joined_at)
    return _join(response, answer)


router.include_router(portal_router)
