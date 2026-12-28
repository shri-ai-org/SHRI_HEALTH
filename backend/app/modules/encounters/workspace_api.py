"""The clinician visit workspace's routes (#635 W17; inventory #354-358;
contracts/openapi/modules/encounters.yaml). Each route's operation_id is the contract's
operationId; the permission (`require`) is the first dependency. Every route checks the facility
and the restricted chart first (D37) and names the patient for core's audit.

**Waiting for core:** ``follow-ups:book`` (D136) isn't in core's permission catalogue yet, and
``require()`` refuses an unknown name at import, so ``bookFollowUp`` and ``listFollowUpSlots``
are mounted only once core knows it (as api.py does for T50's), and Sign & finish refuses a
``followUp`` until then.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require
from app.core.permissions import is_known_permission

from ..ai import ambient, care_gap_reader
from ..ai.ambient_repository import AmbientRepository
from ..ai.schemas import RecordingConsent
from ..history import schemas as history_schemas
from ..history.repository import SqlAllergyRepository, SqlHistoryRepository
from ..medications import partner as medication_partner
from ..medications import service as medication_service
from ..medications.repository import SqlMedicationRepository
from ..orders import order_service
from ..orders import partner as order_partner
from ..orders.order_repository import SqlOrderRepository
from ..patients import schemas as patient_schemas
from ..patients import service as patients
from ..patients.repository import SqlPatientRepository
from ..scheduling.reference import PracticeSetupReads, reference
from . import service
from . import workspace_schemas as ws
from . import workspace_service as wservice
from .api import (
    DB,
    ENCOUNTER,
    Audit,
    Check,
    Cursor,
    EncounterId,
    IfMatch,
    Limit,
    Repo,
    Rooms,
    Store,
)
from .diagnoses_api import DRepo
from .notes_api import NRepo, _named
from .workspace_repository import SqlWorkspaceRepository, WorkspaceRepository

router: APIRouter = APIRouter(tags=["encounters"])


def visit_repository() -> WorkspaceRepository:
    return SqlWorkspaceRepository()


async def _summary(db: AsyncSession, patient_id: UUID) -> patient_schemas.PatientSummary | None:
    found = await patients.summaries(db, SqlPatientRepository(), [patient_id])
    return found[0] if found else None


async def _allergies(db: AsyncSession, patient_id: UUID) -> list[history_schemas.Allergy]:
    found = await SqlAllergyRepository().list(
        db, patient_id, include_entered_in_error=False, limit=wservice.MAX_LISTED, offset=0)
    return [a for a in found if a.clinical_status not in ("inactive", "resolved")]


async def _problems(db: AsyncSession, patient_id: UUID) -> list[history_schemas.Problem]:
    found = await SqlHistoryRepository().problems(
        db, patient_id, include_entered_in_error=False, limit=wservice.MAX_LISTED, offset=0)
    return [p for p in found if p.clinical_status in ("active", "recurrence", "relapse")]


async def _care_gaps(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> int | None:
    """Open (due or overdue) care gaps, from care_gap_reader's one list (the rules whose records
    the user may read, over the whole chart, D138); None when the role reads none of them."""
    if not user.can("problems:read") or not any(
            care_gap_reader.readable(user, code) for code in care_gap_reader.RULE_KINDS):
        return None
    return await care_gap_reader.open_gap_count(db, user, patient_id)


async def _recording_consent(db: AsyncSession, encounter_id: UUID
                             ) -> RecordingConsent | None:
    return await ambient.visit_consent(db, AmbientRepository(), encounter_id)


def workspace_parts(repo: Repo, nrepo: NRepo, drepo: DRepo,
                    visits: Annotated[WorkspaceRepository, Depends(visit_repository)]
                    ) -> wservice.Parts:
    return wservice.Parts(encounters=repo, notes=nrepo, diagnoses=drepo, visits=visits,
                          summary=_summary, allergies=_allergies, problems=_problems,
                          care_gaps=_care_gaps, recording_consent=_recording_consent)


Parts = Annotated[wservice.Parts, Depends(workspace_parts)]
Ref = Annotated[PracticeSetupReads, Depends(reference)]


def visit_signers() -> wservice.Signers:
    """Sign & finish's drafts: the medications and orders services' ``sign_and_send_for_visit``
    (#714), each with its own repository and partner (the outbox and events, D25)."""
    meds, rx_partner = SqlMedicationRepository(), medication_partner.partner()
    orders, lab_partner = SqlOrderRepository(), order_partner.partner()

    async def prescriptions(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                            patient_id: UUID, items: Sequence[ws.SignAndFinishItem]
                            ) -> list[Any]:
        rows = await medication_service.sign_and_send_for_visit(
            db, meds, rx_partner, user, encounter_id, patient_id,
            [medication_service.VisitItem(i.id, i.version) for i in items])
        return [medication_service.to_prescription(r) for r in rows]

    async def lab_orders(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                         patient_id: UUID, items: Sequence[ws.SignAndFinishItem]) -> list[Any]:
        rows = await order_service.sign_and_send_for_visit(
            db, orders, lab_partner, user, encounter_id, patient_id,
            [order_service.VisitItem(i.id, i.version) for i in items])
        return [order_service.to_order(r) for r in rows]

    return wservice.Signers(prescriptions=prescriptions, orders=lab_orders)


Signers = Annotated[wservice.Signers, Depends(visit_signers)]


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(ENCOUNTER + "/workspace", operation_id="getVisitWorkspace",
            response_model=ws.VisitWorkspace, response_model_exclude_none=True)
async def get_visit_workspace(
    user: Annotated[CurrentUser, Depends(require("encounters:read"))],
    encounter_id: EncounterId, request: Request, response: Response, db: DB, parts: Parts,
    check: Check, audit: Audit,
) -> ws.VisitWorkspace:
    found = await wservice.get(db, parts, check, user, encounter_id)
    audit(request, [found.value.encounter.patient_id])
    response.headers["ETag"] = service.etag(found.version)
    return found.value


@router.post(ENCOUNTER + "/start-consultation", operation_id="startConsultation",
             response_model=ws.VisitWorkspace, response_model_exclude_none=True)
async def start_consultation(
    user: Annotated[CurrentUser, Depends(require("appointments:status"))],
    encounter_id: EncounterId, body: ws.ConsultationStart, request: Request,
    response: Response, db: DB, parts: Parts, check: Check, rooms: Rooms, audit: Audit,
) -> ws.VisitWorkspace:
    started = await wservice.start(db, parts, check, rooms, user, encounter_id, body,
                                   _named(request, audit))
    response.headers["ETag"] = service.etag(started.version)
    return started.value


@router.post(ENCOUNTER + "/wrap-up", operation_id="wrapUpEncounter",
             response_model=ws.WrapUpChecklist, response_model_exclude_none=True)
async def wrap_up_encounter(
    user: Annotated[CurrentUser, Depends(require("encounters:update"))],
    encounter_id: EncounterId, request: Request, db: DB, parts: Parts, check: Check,
    audit: Audit,
) -> ws.WrapUpChecklist:
    return await wservice.wrap_up(db, parts, check, user, encounter_id, _named(request, audit))


@router.post(ENCOUNTER + "/sign-and-finish", operation_id="signAndFinishEncounter",
             response_model=ws.SignAndFinishResult, response_model_exclude_none=True)
async def sign_and_finish_encounter(
    user: Annotated[CurrentUser, Depends(require("notes:sign"))],
    encounter_id: EncounterId, body: ws.SignAndFinish, request: Request, response: Response,
    db: DB, parts: Parts, check: Check, store: Store, ref: Ref, audit: Audit, signers: Signers,
    if_match: IfMatch = None,
) -> ws.SignAndFinishResult:
    done = await wservice.sign_and_finish(db, parts, check, store, ref, user, encounter_id, body,
                                          if_match, _now(), _named(request, audit),
                                          signers=signers)
    response.headers["ETag"] = service.etag(done.version)
    return done.value


PENDING_PERMISSIONS = {"bookFollowUp": wservice.BOOK_FOLLOW_UP,
                       "listFollowUpSlots": wservice.BOOK_FOLLOW_UP}


def mount_pending_routes(target: APIRouter, exclude: frozenset[str] = frozenset()
                         ) -> frozenset[str]:
    """Adds ``bookFollowUp`` and ``listFollowUpSlots`` once core knows their permission; returns
    what was mounted."""
    mounted = frozenset(operation for operation, permission in PENDING_PERMISSIONS.items()
                        if operation not in exclude and is_known_permission(permission))

    if "bookFollowUp" in mounted:
        @target.post(ENCOUNTER + "/follow-up/book", operation_id="bookFollowUp",
                     status_code=status.HTTP_201_CREATED, response_model=ws.FollowUpBooked,
                     response_model_exclude_none=True)
        async def book_follow_up(
            user: Annotated[CurrentUser, Depends(require(wservice.BOOK_FOLLOW_UP))],
            encounter_id: EncounterId, body: ws.FollowUpBooking, request: Request, db: DB,
            parts: Parts, check: Check, ref: Ref, audit: Audit,
        ) -> ws.FollowUpBooked:
            return await wservice.book_follow_up(db, parts, check, ref, user, encounter_id,
                                                 body, _now(), _named(request, audit))

    if "listFollowUpSlots" in mounted:
        @target.get(ENCOUNTER + "/follow-up/slots", operation_id="listFollowUpSlots",
                    response_model=ws.FollowUpSlotList, response_model_exclude_none=True)
        async def list_follow_up_slots(
            user: Annotated[CurrentUser, Depends(require(wservice.BOOK_FOLLOW_UP))],
            encounter_id: EncounterId, db: DB, parts: Parts, check: Check, ref: Ref,
            interval_value: Annotated[int, Query(alias="intervalValue", ge=1, le=365)],
            interval_unit: Annotated[ws.IntervalUnit, Query(alias="intervalUnit")],
            appointment_type_id: Annotated[UUID | None, Query(alias="appointmentTypeId")] = None,
            limit: Limit = 25, cursor: Cursor = None,
        ) -> ws.FollowUpSlotList:
            return await wservice.follow_up_slots(
                db, parts, check, ref, user, encounter_id, interval_value=interval_value,
                interval_unit=interval_unit, appointment_type_id=appointment_type_id,
                limit=limit, cursor=cursor, now=_now())

    return mounted


#: Mounted at import once core has ``follow-ups:book``.
MOUNTED_PENDING = mount_pending_routes(router)
