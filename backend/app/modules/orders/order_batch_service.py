"""Order sets applied and signed once (D135; #635 W2): ``applyOrderSet``, ``getOrderBatch`` and
``signAndSendOrderBatch``.

Applying a set makes each chosen item an ordinary draft order under ``createOrder``'s rules (the
chart check, D37 and D138; a visit at one of the user's facilities, D138 (2a); the 7-day
duplicate check with its override reason) and records the batch, all in the caller's one
transaction. The items left out are simply not ordered. Signing signs and sends every draft of
the batch under ``signAndSendOrder``'s rules (its own Provenance, its LabOrder in the outbox),
then marks the batch signed, again in one transaction: all or none.

Items made here: laboratory and imaging items with a compendium test. A referral item, a nurse
communication (W3, the next PR) or a coded item without a compendium test is refused as
``422 not-allowed-value`` on its ``itemId``, and nothing is written."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed, field_error

from . import schemas
from .order_batch_repository import BatchRepository, BatchRow
from .order_repository import DraftIn, OrderRepository, StaleVersion, WrongState
from .order_service import CLOSED_VISITS, etag, if_match_version, sign_and_send, stale, to_order
from .order_set_repository import OrderSetRepository
from .partner import Partner

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Any]
#: Item kinds this module turns into draft orders (the others: module docstring).
ORDERABLE_KINDS = frozenset({"laboratory", "imaging"})


def _item_error(n: int, code: str) -> list[dict[str, Any]]:
    return [field_error("body", f"/items/{n}/itemId", code)]


def _trimmed(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


async def to_batch(db: AsyncSession, orders: OrderRepository, row: BatchRow
                   ) -> schemas.OrderBatch:
    found = [await orders.order(db, order_id) for order_id in row.order_ids]
    return schemas.OrderBatch(
        id=row.id, order_set_id=row.order_set_id, patient_id=row.patient_id,
        encounter_id=row.encounter_id, status=row.status,
        orders=[to_order(o) for o in found if o is not None],
        created_at=row.created_at,
        created_by=schemas.StaffRef(id=row.created_by or row.id,
                                    display_name=row.created_by_name[:200]),
        signed_at=row.signed_at,
        signed_by=schemas.StaffRef(id=row.signed_by, display_name=(row.signed_by_name or "")[:200])
        if row.signed_by is not None else None)


async def apply(db: AsyncSession, orders: OrderRepository, sets: OrderSetRepository,
                batches: BatchRepository, check: ChartCheck, user: CurrentUser,
                order_set_id: UUID, body: schemas.OrderSetApply) -> BatchRow:
    """The batch of drafts, in the caller's transaction (no commit)."""
    order_set = await sets.order_set(db, user.id, order_set_id)
    if order_set is None:
        raise NotFound()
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

    items = {i.id: i for i in await sets.items(db, order_set_id)}
    chosen = [c.item_id for c in body.items]
    problems = [field_error("body", f"/items/{n}/itemId",
                            "invalid-reference" if i not in items else "conflicting-fields")
                for n, i in enumerate(chosen) if i not in items or i in chosen[:n]]
    if problems:
        raise ValidationFailed(errors=problems)
    unsupported = [n for n, c in enumerate(body.items)
                   if items[c.item_id].kind not in ORDERABLE_KINDS
                   or items[c.item_id].test_id is None]
    if unsupported:
        raise ValidationFailed(errors=[e for n in unsupported
                                       for e in _item_error(n, "not-allowed-value")])

    practitioner = await orders.practitioner_of_user(db, user.id)
    if practitioner is None:
        raise Forbidden("Your account is not linked to a practitioner")
    drafts: list[tuple[UUID, DraftIn]] = []
    duplicates: list[int] = []
    chosen_codes: set[Any] = set()  # an item repeating an earlier item of this apply
    for n, choice in enumerate(body.items):
        item = items[choice.item_id]
        tests = await orders.tests(db, query=None, category=None, limit=1, offset=0,
                                   test_id=item.test_id)
        if not tests:
            raise ValidationFailed(errors=_item_error(n, "invalid-reference"))
        test = tests[0]
        override = _trimmed(choice.duplicate_override_reason)
        repeated = test.loinc[0] in chosen_codes
        chosen_codes.add(test.loinc[0])
        if override is None and (repeated or await orders.has_recent_active(
                db, body.patient_id, test.loinc[0])):
            duplicates.append(n)
            continue
        reason = choice.reason if choice.reason is not None else item.default_reason
        drafts.append((item.id, DraftIn(
            patient_id=body.patient_id, encounter_id=body.encounter_id, test=test,
            priority=choice.priority or item.default_priority,
            requester_practitioner_id=practitioner, reason=_trimmed(reason),
            note_to_performer=None, duplicate_override_reason=override)))
    if duplicates:
        raise Conflict("An item repeats an active order of the last 7 days",
                       code="duplicate-order",
                       errors=[e for n in duplicates for e in _item_error(n, "duplicate-order")])

    batch_id = await batches.create(db, order_set_id=order_set_id, patient_id=body.patient_id,
                                    encounter_id=body.encounter_id, user_id=user.id)
    for item_id, draft in drafts:
        order_id = await orders.create_draft(db, draft, user.id)
        await batches.add_order(db, batch_id, order_id, item_id, user.id)
    return await _found(db, batches, batch_id)


async def _found(db: AsyncSession, batches: BatchRepository, batch_id: UUID,
                 *, lock: bool = False) -> BatchRow:
    row = await batches.batch(db, batch_id, lock=lock)
    if row is None:
        raise NotFound()
    return row


async def readable(db: AsyncSession, batches: BatchRepository, check: ChartCheck,
                   user: CurrentUser, batch_id: UUID) -> BatchRow:
    """404 for another clinic's batch; 403 for a chart the user may not open (D37, D138)."""
    row = await _found(db, batches, batch_id)
    await check(db, user, row.patient_id)
    return row


async def sign(db: AsyncSession, orders: OrderRepository, batches: BatchRepository,
               partner: Partner, check: ChartCheck, user: CurrentUser, batch_id: UUID,
               if_match: str | None) -> BatchRow:
    """Signs and sends every draft of the batch, then the batch, in the caller's one transaction
    (no commit). Locks the batch, then its orders in ID order. A refusal names its order
    (``recordId``); the caller rolls back, so nothing is kept."""
    version = if_match_version(if_match)
    current = await _found(db, batches, batch_id, lock=True)
    require_facility(user, current.facility_id)
    await check(db, user, current.patient_id)
    if current.status != "draft":
        raise Conflict(code="invalid-state-transition", currentState=current.status)
    if version != current.version:
        raise stale(current.version)
    await orders.lock_orders(db, list(current.order_ids))
    for order_id in current.order_ids:
        row = await orders.order(db, order_id)
        if row is None:
            raise NotFound()
        if row.status != "draft":  # cancelled or entered in error on its own: not signed
            continue
        try:
            await sign_and_send(db, orders, partner, user, row, etag(row.version))
        except AppError as error:
            error.extensions["recordId"] = str(order_id)
            raise
    try:
        await batches.sign(db, batch_id, if_version=version, user_id=user.id)
    except StaleVersion as changed:
        raise stale(changed.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None
    return await _found(db, batches, batch_id)
