"""Nurse communications (D135; #635 W3): an instruction to the nurse or MA, ordered and signed
in one step with its inbox item (D77), then completed by its assignee, cancelled by the
ordering clinician, or marked entered-in-error by the ordering clinician (D14).

Rules, besides each route's permission:
- create: core's chart check (D37, D138); a visit of this patient at one of the user's
  facilities (D138 (2a)) that isn't closed; the assignee an RN or MA role, or one user who may
  complete it at the visit's facility (``422 business-rule-violation``, ``invalid-reference``);
  an assignee user of another clinic is ``404``.
- complete: only its assignee: the assigned user, or a user holding the assigned role at the
  item's facility (otherwise ``403``).
- cancel, entered-in-error: only the ordering clinician (otherwise ``403``).
The instruction is never logged."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import Conflict, Forbidden, NotFound

from ..history.service import decode_cursor, encode_cursor
from . import schemas
from .nurse_comm_repository import (
    ASSIGNABLE_ROLES,
    COMPLETING_ROLES,
    NurseCommIn,
    NurseCommRepository,
    NurseCommRow,
)
from .order_repository import OrderRepository, StaleVersion, WrongState
from .order_service import CLOSED_VISITS, business_rule, if_match_version, stale

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Any]


def _staff(user_id: UUID | None, name: str | None) -> schemas.StaffRef | None:
    return schemas.StaffRef(id=user_id, display_name=(name or "")[:200]) \
        if user_id is not None else None


def to_comm(row: NurseCommRow) -> schemas.NurseCommunication:
    return schemas.NurseCommunication(
        id=row.id, patient_id=row.patient_id, encounter_id=row.encounter_id,
        instruction=row.instruction[:1000], priority=row.priority,
        assignee=schemas.NurseCommunicationAssignee(
            type=row.assignee_type, id=row.assignee_id,
            code=row.assignee_code if row.assignee_code in ASSIGNABLE_ROLES else None),
        due_at=row.due_at, status=row.status,
        ordered_at=row.ordered_at,
        ordered_by=_staff(row.ordered_by, row.ordered_by_name)
        or schemas.StaffRef(id=row.id, display_name=""),
        completed_at=row.completed_at, completed_by=_staff(row.completed_by,
                                                           row.completed_by_name),
        completion_note=row.completion_note, cancelled_at=row.cancelled_at,
        cancelled_by=_staff(row.cancelled_by, row.cancelled_by_name),
        cancel_reason=row.cancel_reason, inbox_item_id=row.inbox_item_id)


async def create(db: AsyncSession, orders: OrderRepository, comms: NurseCommRepository,
                 check: ChartCheck, user: CurrentUser,
                 body: schemas.NurseCommunicationCreate) -> NurseCommRow:
    """Signed with its inbox item, in the caller's transaction (no commit)."""
    await check(db, user, body.patient_id)
    patient = await orders.patient(db, body.patient_id)
    if patient is None:
        raise NotFound()
    visit = await orders.encounter(db, body.encounter_id)
    if visit is None or visit.patient_id != body.patient_id:
        raise NotFound()
    require_facility(user, visit.facility_id)
    if patient.merged:
        raise Conflict(code="patient-merged")
    if visit.status in CLOSED_VISITS:
        raise Conflict(code="invalid-state-transition", currentState=visit.status)
    assignee = body.assignee
    assignee_id: UUID | None = assignee.id
    if assignee.type == "role":
        if assignee.code is not None:  # by code (#848): the clinic's role, else the platform's
            assignee_id = await comms.role_id(db, assignee.code)
            if assignee_id is None:
                raise business_rule("/assignee/code", "invalid-reference")
        elif assignee_id is None or await comms.role_code(db, assignee_id) not in ASSIGNABLE_ROLES:
            raise business_rule("/assignee/id", "invalid-reference")
    else:
        if assignee_id is None or not await comms.active_user(db, assignee_id):
            raise NotFound()  # another clinic's (RLS) or none
        if not await comms.roles_at(db, assignee_id, visit.facility_id) & COMPLETING_ROLES:
            raise business_rule("/assignee/id", "invalid-reference")
    practitioner = await orders.practitioner_of_user(db, user.id)
    if practitioner is None:
        raise Forbidden("Your account is not linked to a practitioner")
    comm_id = await comms.create(db, NurseCommIn(
        patient_id=body.patient_id, encounter_id=body.encounter_id,
        facility_id=visit.facility_id, instruction=body.instruction.strip(),
        priority=body.priority, assignee_type=assignee.type, assignee_id=assignee_id,
        due_at=body.due_at, practitioner_id=practitioner), user.id)
    return await _found(db, comms, comm_id)


async def _found(db: AsyncSession, comms: NurseCommRepository, comm_id: UUID) -> NurseCommRow:
    row = await comms.nurse_comm(db, comm_id)
    if row is None:
        raise NotFound()
    return row


async def readable(db: AsyncSession, comms: NurseCommRepository, check: ChartCheck,
                   user: CurrentUser, comm_id: UUID) -> NurseCommRow:
    """404 for another clinic's; 403 for a chart the user may not open (D37, D138)."""
    row = await _found(db, comms, comm_id)
    await check(db, user, row.patient_id)
    return row


async def for_patient(db: AsyncSession, comms: NurseCommRepository, check: ChartCheck,
                      user: CurrentUser, patient_id: UUID, *, status: str | None, limit: int,
                      cursor: str | None) -> schemas.NurseCommunicationList:
    offset = decode_cursor(cursor)
    await check(db, user, patient_id)
    found = await comms.for_patient(db, patient_id, status=status, limit=limit + 1,
                                    offset=offset)
    return schemas.NurseCommunicationList(
        items=[to_comm(r) for r in found[:limit]],
        next_cursor=encode_cursor(offset + limit) if len(found) > limit else None)


async def _writable(db: AsyncSession, comms: NurseCommRepository, check: ChartCheck,
                    user: CurrentUser, comm_id: UUID) -> NurseCommRow:
    row = await _found(db, comms, comm_id)
    require_facility(user, row.facility_id)
    await check(db, user, row.patient_id)
    return row


async def _is_assignee(db: AsyncSession, comms: NurseCommRepository, user: CurrentUser,
                       row: NurseCommRow) -> bool:
    if row.assignee_type == "user":
        return row.assignee_id == user.id
    code = await comms.role_code(db, row.assignee_id)
    return code is not None and code in await comms.roles_at(db, user.id, row.facility_id)


async def _changed(change: Any) -> None:
    try:
        await change
    except StaleVersion as moved:
        raise stale(moved.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None


async def complete(db: AsyncSession, orders: OrderRepository, comms: NurseCommRepository,
                   check: ChartCheck, user: CurrentUser, comm_id: UUID, note: str | None,
                   if_match: str | None) -> NurseCommRow:
    version = if_match_version(if_match)
    row = await _writable(db, comms, check, user, comm_id)
    if not await _is_assignee(db, comms, user, row):
        raise Forbidden("Only its assignee may complete it")
    practitioner = await orders.practitioner_of_user(db, user.id)
    await _changed(comms.complete(db, comm_id, (note or "").strip() or None,
                                  if_version=version, user_id=user.id,
                                  practitioner_id=practitioner))
    return await _found(db, comms, comm_id)


async def cancel(db: AsyncSession, orders: OrderRepository, comms: NurseCommRepository,
                 check: ChartCheck, user: CurrentUser, comm_id: UUID, reason: str,
                 if_match: str | None) -> NurseCommRow:
    version = if_match_version(if_match)
    row = await _writable(db, comms, check, user, comm_id)
    if row.ordered_by != user.id:
        raise Forbidden("Only the ordering clinician may cancel it")
    practitioner = await orders.practitioner_of_user(db, user.id)
    await _changed(comms.cancel(db, comm_id, reason.strip(), if_version=version,
                                user_id=user.id, practitioner_id=practitioner))
    return await _found(db, comms, comm_id)


async def enter_in_error(db: AsyncSession, orders: OrderRepository,
                         comms: NurseCommRepository, check: ChartCheck, user: CurrentUser,
                         comm_id: UUID, reason: str, if_match: str | None) -> NurseCommRow:
    version = if_match_version(if_match)
    row = await _writable(db, comms, check, user, comm_id)
    if row.ordered_by != user.id:
        raise Forbidden("Only the ordering clinician may mark it entered in error")
    practitioner = await orders.practitioner_of_user(db, user.id)
    await _changed(comms.enter_in_error(db, comm_id, reason.strip(), if_version=version,
                                        user_id=user.id, practitioner_id=practitioner))
    return await _found(db, comms, comm_id)
