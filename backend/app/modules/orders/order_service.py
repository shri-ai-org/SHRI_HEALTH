"""Lab and imaging orders (#132-139, #228; contract of #400): the rules behind the API.

- **The compendium** (``list_tests``): reference data, by name; no chart, nothing audited.
- **Reading** (``readable``, ``list_orders``): 404 for another clinic's order or one written in
  a visit at a facility not the user's; then the restricted-chart check (D37: 404 for a patient
  the clinic can't see, 403 break-glass-required).
- **Drafts** (``create_order``): a ServiceRequest, intent ``order``, in the visit, by the
  current user's practitioner. The same test already active for the patient from the last 7
  days is ``409 duplicate-order`` at ``/testId``, unless ``duplicateOverrideReason`` is given;
  the reason is kept on the order and the override audited.
- **Signing and sending** (``sign_and_send``): exactly the version read (``If-Match``); in the
  caller's one transaction the LabOrder (NW) is queued through the outbox, the order becomes
  ``active`` with its signer, time and Provenance, and ``order.status-changed`` says
  ``ordered`` (D8, D25). The worker sends it, and its hooks move it to ``sent`` (or ``error``).
- **Cancelling** (``cancel``): a signed order, while ``ordered``, ``sent`` or ``received``
  (refused once resulted or cancelled): ``revoked`` with the reason, its Provenance and status
  event; an order the lab already has (or that is being sent) also queues a cancel (CA). An
  order still waiting in the outbox is never sent: its builder refuses a revoked order.
- **Entered-in-error** (``enter_in_error``): drafts only, with the reason and its Provenance;
  a signed order is cancelled instead (D14).

Errors are core's (app/core/errors.py). Nothing here logs an order: it holds clinical data.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import (
    AppError,
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
    ValidationFailed,
    field_error,
)

from ..encounters.schemas import ClinicianRef, CodeableConcept, Coding
from ..history.service import decode_cursor, encode_cursor
from . import schemas
from .order_repository import (
    DraftIn,
    OrderRepository,
    OrderRow,
    StaleVersion,
    TestRow,
    WrongState,
)
from .partner import Partner

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Any]
#: Visits an order can't be written in: closed, or never real.
CLOSED_VISITS = frozenset({"finished", "cancelled", "entered-in-error"})
#: The tracking statuses a signed order may be cancelled in (refused once resulted, #400).
CANCELLABLE = frozenset({"ordered", "sent", "received", "error"})
#: The lab has the order, or is being given it: a cancel goes to the lab too.
AT_THE_LAB = frozenset({"sent", "received"})
SENDING = frozenset({"sending", "sent"})


# ------------------------------------------------------------------------------ helpers
def business_rule(pointer: str, code: str) -> ValidationFailed:
    return ValidationFailed(code="business-rule-violation",
                            errors=[field_error("body", pointer, code)])


def etag(version: int) -> str:
    """A strong ETag from the order's version (API_STANDARDS §11)."""
    return f'"{version}"'


def if_match_version(header: str | None) -> int:
    if header is None:
        raise PreconditionRequired()
    value = header.strip()
    if value.startswith('"') and value.endswith('"') and value[1:-1].isdigit():
        return int(value[1:-1])
    raise PreconditionFailed()  # a weak or malformed tag never matches a strong one


def stale(version: int, record_id: UUID | None = None) -> PreconditionFailed:
    """412 with the current ETag; ``recordId`` names the record when one request holds several
    (Sign & finish)."""
    if record_id is None:
        return PreconditionFailed(headers={"ETag": etag(version)})
    return PreconditionFailed(headers={"ETag": etag(version)}, recordId=str(record_id))


def _codings(row: TestRow) -> CodeableConcept:
    return CodeableConcept(codings=[Coding(system=c.system, code=c.code, display=c.display)
                                    for c in row.loinc[:10]])


def to_test(row: TestRow) -> schemas.OrderableTest:
    return schemas.OrderableTest(
        id=row.id, code=_codings(row), name=row.name[:200], category=row.category,
        provider_name=row.provider_name[:200],
        specimen_type=row.specimen_type[:100] if row.specimen_type else None,
        requires_fasting=row.requires_fasting)


def to_order(row: OrderRow) -> schemas.Order:
    code = row.code
    codings = [Coding(system=code.system, code=code.code, display=code.display)] if code else []
    display = row.code_text or (code.display if code else None) or (code.code if code else "")
    ordered_by = (ClinicianRef(id=row.signer_practitioner_id,
                               display_name=row.signer_name[:200])
                  if row.signer_practitioner_id is not None and row.signer_name else None)
    if row.encounter_id is None:  # pragma: no cover - every order is written in a visit
        raise NotFound()
    return schemas.Order(
        id=row.id, patient_id=row.patient_id, encounter_id=row.encounter_id,
        category=row.category, code=CodeableConcept(codings=codings), display=display[:200],
        priority=row.priority or "routine", status=row.status, tracking_status=row.tracking,
        ordered_at=row.signed_at, ordered_by=ordered_by,
        performer_name=row.performer_name[:200] if row.performer_name else None,
        reason=row.reason, result_id=row.result_id, tracking_updated_at=row.tracking_at,
        cancel_reason=row.cancel_reason)


async def _found(repo: OrderRepository, db: AsyncSession, order_id: UUID) -> OrderRow:
    row = await repo.order(db, order_id)
    if row is None:  # pragma: no cover - written or read in this transaction
        raise NotFound()
    return row


# ---------------------------------------------------------------------------- the compendium
async def list_tests(db: AsyncSession, repo: OrderRepository, *, query: str | None,
                     category: str | None, limit: int, cursor: str | None
                     ) -> schemas.OrderableTestList:
    offset = decode_cursor(cursor)
    found = await repo.tests(db, query=query, category=category, limit=limit + 1,
                             offset=offset)
    items = [to_test(r) for r in found[:limit]]
    return schemas.OrderableTestList(
        items=items, next_cursor=encode_cursor(offset + limit) if len(found) > limit else None)


# ------------------------------------------------------------------------------- reading
async def readable(db: AsyncSession, repo: OrderRepository, check: ChartCheck,
                   user: CurrentUser, order_id: UUID) -> OrderRow:
    """For reads: 404 for another clinic's order; 403 for a chart the user may not open (core's
    check: D37, D138). Written at any facility of the clinic, it is shown (D138 (2))."""
    row = await repo.order(db, order_id)
    if row is None:
        raise NotFound()
    await check(db, user, row.patient_id)
    return row


async def writable(db: AsyncSession, repo: OrderRepository, check: ChartCheck,
                   user: CurrentUser, order_id: UUID) -> OrderRow:
    """For changes: as ``readable``, and 404 for one written in a visit at a facility not the
    user's, since writes stay with the user's own facilities (D138 (2a))."""
    row = await repo.order(db, order_id)
    if row is None:
        raise NotFound()
    require_facility(user, row.facility_id)
    await check(db, user, row.patient_id)
    return row


async def list_orders(db: AsyncSession, repo: OrderRepository, check: ChartCheck,
                      user: CurrentUser, patient_id: UUID, *, encounter_id: UUID | None,
                      tracking: str | None, limit: int, cursor: str | None
                      ) -> schemas.OrderList:
    offset = decode_cursor(cursor)
    await check(db, user, patient_id)
    if encounter_id is not None:  # a read: a visit at any facility of the clinic (D138 (2))
        visit = await repo.encounter(db, encounter_id)
        if visit is None:
            raise NotFound()
    found = await repo.orders(db, patient_id, encounter_id=encounter_id, tracking=tracking,
                              limit=limit + 1, offset=offset)
    return schemas.OrderList(
        items=[to_order(r) for r in found[:limit]],
        next_cursor=encode_cursor(offset + limit) if len(found) > limit else None)


# -------------------------------------------------------------------------------- drafts
async def create_order(db: AsyncSession, repo: OrderRepository, check: ChartCheck,
                       user: CurrentUser, body: schemas.OrderCreate) -> OrderRow:
    """A draft, in the caller's transaction (no commit)."""
    await check(db, user, body.patient_id)
    patient = await repo.patient(db, body.patient_id)
    if patient is None:
        raise NotFound()
    visit = await repo.encounter(db, body.encounter_id)
    if visit is None:
        raise NotFound()
    require_facility(user, visit.facility_id)
    if visit.patient_id != body.patient_id:
        raise business_rule("/encounterId", "invalid-reference")
    if visit.status in CLOSED_VISITS:
        raise business_rule("/encounterId", "not-allowed-value")
    if patient.merged:
        raise Conflict(code="patient-merged")
    tests = await repo.tests(db, query=None, category=None, limit=1, offset=0,
                             test_id=body.test_id)
    if not tests:
        raise NotFound()
    test = tests[0]
    practitioner = await repo.practitioner_of_user(db, user.id)
    if practitioner is None:
        raise Forbidden("Your account is not linked to a practitioner")
    if body.duplicate_override_reason is None and \
            await repo.has_recent_active(db, body.patient_id, test.loinc[0]):
        raise Conflict("The same test is already active for this patient from the last 7 days",
                       code="duplicate-order",
                       errors=[field_error("body", "/testId", "duplicate-order")])
    order_id = await repo.create_draft(db, DraftIn(
        patient_id=body.patient_id, encounter_id=body.encounter_id, test=test,
        priority=body.priority, requester_practitioner_id=practitioner,
        reason=_trimmed(body.reason), note_to_performer=_trimmed(body.note_to_performer),
        duplicate_override_reason=_trimmed(body.duplicate_override_reason)), user.id)
    return await _found(repo, db, order_id)


def _trimmed(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


# ------------------------------------------------------------------------ sign and send
async def sign_and_send(db: AsyncSession, repo: OrderRepository, partner: Partner,
                        user: CurrentUser, current: OrderRow, if_match: str | None) -> OrderRow:
    """Signs exactly the version read and queues the LabOrder (NW), in the caller's one
    transaction (no commit)."""
    version = if_match_version(if_match)
    if current.status != "draft":
        raise Conflict(code="invalid-state-transition", currentState=current.status)
    if version != current.version:
        raise stale(current.version)
    practitioner = await repo.practitioner_of_user(db, user.id)
    if practitioner is None:
        raise Forbidden("Your account is not linked to a practitioner")
    await partner.queue(db, current.id, "NW")
    try:
        await repo.sign(db, current.id, if_version=version, user_id=user.id,
                        practitioner_id=practitioner)
    except StaleVersion as changed:
        raise stale(changed.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None
    await partner.announce(db, current.id, "ordered", patient_id=current.patient_id,
                           facility_id=current.facility_id)
    return await _found(repo, db, current.id)


# ------------------------------------------------------------- Sign & finish (#635 Stage 2)
@dataclass(frozen=True)
class VisitItem:
    """One draft listed in Sign & finish: its ID and the ETag the clinician last read."""
    id: UUID
    version: str


def _for_item(error: AppError, record_id: UUID, pointer: str) -> AppError:
    """The refusal names its item: ``recordId``, and body pointers under the item's own."""
    errors = error.extensions.get("errors")
    if isinstance(errors, list):
        error.extensions["errors"] = [
            {**e, "pointer": pointer + e["pointer"]} if e.get("in") == "body" else e
            for e in errors]
    error.extensions["recordId"] = str(record_id)
    return error


async def sign_and_send_for_visit(db: AsyncSession, repo: OrderRepository, partner: Partner,
                                  user: CurrentUser, encounter_id: UUID, patient_id: UUID,
                                  items: Sequence[VisitItem], *, pointer: str = "/orders"
                                  ) -> list[OrderRow]:
    """``signAndFinishEncounter`` (#706): signs and sends each listed draft of this visit under
    the usual ``sign_and_send`` rules, in the caller's one transaction (no commit). The caller
    has opened the chart, checked that the visit is at one of the user's facilities (D138 (2a))
    and holds the encounter's lock; the drafts are locked here, in ID order, so the lock order
    is always encounter, then drafts. A draft of another visit or patient (or one the clinic
    can't see) is ``422 invalid-reference``. Every refusal names its item (``recordId``, and
    body pointers under ``/orders/{i}``); the caller rolls back, so nothing is kept."""
    if not items:
        return []
    ids = [item.id for item in items]
    repeated = [n for n, i in enumerate(ids) if i in ids[:n]]
    if repeated:
        raise ValidationFailed(errors=[field_error("body", f"{pointer}/{n}/id",
                                                   "conflicting-fields") for n in repeated])
    await repo.lock_orders(db, ids)
    signed = []
    for n, item in enumerate(items):
        row = await repo.order(db, item.id)
        if row is None or row.encounter_id != encounter_id or row.patient_id != patient_id:
            raise _for_item(business_rule("/id", "invalid-reference"), item.id, f"{pointer}/{n}")
        try:
            signed.append(await sign_and_send(db, repo, partner, user, row, item.version))
        except AppError as error:
            raise _for_item(error, item.id, f"{pointer}/{n}") from None
    return signed


# ---------------------------------------------------------------------- cancel, mistakes
async def cancel(db: AsyncSession, repo: OrderRepository, partner: Partner, user: CurrentUser,
                 current: OrderRow, reason: str, if_match: str | None) -> OrderRow:
    """A signed order, with a reason; a cancel to the lab when it has the order (no
    commit). A draft, a cancelled or a resulted order is ``409`` with ``currentState``."""
    version = if_match_version(if_match)
    if current.status != "active":
        raise Conflict(code="invalid-state-transition", currentState=current.status)
    if current.tracking not in CANCELLABLE:
        raise Conflict(code="invalid-state-transition", currentState=current.tracking)
    if version != current.version:
        raise stale(current.version)
    text = reason.strip()
    if len(text) < 3:
        raise ValidationFailed(errors=[field_error("body", "/reason", "too-short")])
    message_id = None
    if current.tracking in AT_THE_LAB or current.request_message_status in SENDING:
        message_id = await partner.queue(db, current.id, "CA")
    try:
        await repo.cancel(db, current.id, text, if_version=version, user_id=user.id,
                          message_id=message_id)
    except StaleVersion as changed:
        raise stale(changed.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None
    await partner.announce(db, current.id, "cancelled", patient_id=current.patient_id,
                           facility_id=current.facility_id)
    return await _found(repo, db, current.id)


async def enter_in_error(db: AsyncSession, repo: OrderRepository, user: CurrentUser,
                         current: OrderRow, reason: str, if_match: str | None) -> OrderRow:
    """A draft written by mistake: entered-in-error with the reason and its Provenance (no
    commit). Anything else is ``409`` with ``currentState``."""
    version = if_match_version(if_match)
    if current.status != "draft":
        raise Conflict(code="invalid-state-transition", currentState=current.status)
    if version != current.version:
        raise stale(current.version)
    text = reason.strip()
    if not text:
        raise ValidationFailed(errors=[field_error("body", "/reason", "too-short")])
    try:
        await repo.enter_in_error(db, current.id, text, if_version=version, user_id=user.id)
    except StaleVersion as changed:
        raise stale(changed.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None
    return await _found(repo, db, current.id)
