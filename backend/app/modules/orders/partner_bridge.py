"""Orders' side of the lab connection (D25), registered with core's partner registries
(app/integration/outbound.py), run by the outbox worker as ``shri_integration``:

- **LabOrder builder** (``@builds("lab", "ORM^O01")``): the outbox row holds the order's ID and
  its order control only (partner.outbox_payload); the message is built at send time from the
  records, in the shape of contracts/partners/lab/lab-order.schema.json. A new order (``NW``)
  needs the order active and signed: a revoked one is never sent (``order-cancelled``), so a
  cancel made while it waited in the outbox stops it. A cancel (``CA``) needs it revoked. One
  that can never be built is a permanent ``DeliveryError`` with a short code: dead-lettered at
  once, not retried.
- **Sent** (``@on_sent``): a new order the lab took is ``sent`` (a ``transmitted`` status
  event) and ``order.status-changed`` is published; nothing moves once the lab has answered
  (``received`` or later) or the order is no longer active. A cancel's delivery changes
  nothing: the order is already ``cancelled``.
- **Dead-letter** (``@on_dead_letter``): a new order given up on is ``error`` (an ``error``
  status event); an operator's replay sends it again.
- **The lab's answers** (``@handles("lab", "LabOrderStatus")`` and ``("lab", "LabResult")``,
  the API's ``/hooks/lab``, as ``shri_app`` in the clinic's system session): core has matched
  the answer to our LabOrder and passes that outbox payload as ``request``; the answer must name
  that order. Filed by lab_inbound.py; the result names the patient for core's audit.

The diagnosis codes (DG1) are left out: they need the visit's diagnoses, which the worker's
role can't read yet (D23, Anand). Nothing here logs or keeps a message: codes and IDs only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.models import systems
from app.integration.inbound import handles
from app.integration.outbound import builds, on_dead_letter, on_sent
from app.integration.worker import DeliveryError

from . import lab_inbound
from . import order_repository as orders
from .partner import MESSAGE_TYPE, PARTNER, announce

INVALID_PAYLOAD = "invalid-payload"
SCHEMA_VERSION = "1.0"
LOINC = re.compile(r"^[0-9]{1,7}-[0-9]$")
PARTNER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,60}$")
NPI = re.compile(r"^[0-9]{10}$")
SEXES = frozenset({"female", "male", "other", "unknown"})
#: The tracking statuses a new order's delivery may move on from (to ``sent``).
NOT_YET_SENT = frozenset({"ordered", "error"})


class MessageNotBuildable(Exception):
    """No LabOrder can be built. ``code`` is short and holds no patient data."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def request_of(payload: dict[str, Any]) -> tuple[UUID, str]:
    """The order and its control the outbox payload names; ValueError when it names none."""
    try:
        order_id = UUID(str(payload["orderId"]))
    except (KeyError, TypeError, ValueError):
        raise ValueError(INVALID_PAYLOAD) from None
    control = payload.get("orderControl", "NW")
    if control not in ("NW", "CA"):
        raise ValueError(INVALID_PAYLOAD)
    return order_id, str(control)


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


def _name(family: str | None, given: tuple[str, ...], code: str) -> dict[str, Any]:
    if not family:
        raise MessageNotBuildable(code)
    name: dict[str, Any] = {"family": family[:100]}
    parts = [g[:100] for g in given if g][:5]
    if parts:
        name["given"] = parts
    return name


def new_order(data: orders.LabOrderData, now: datetime) -> dict[str, Any]:
    """The LabOrder (NW) from what the order names (pure; see build_lab_order)."""
    if data.status == "revoked":
        raise MessageNotBuildable("order-cancelled")
    if data.intent != "order" or data.status != "active" or data.signed_at is None:
        raise MessageNotBuildable("order-not-signed")
    code = data.code
    if code is None or code.system != systems.LOINC or not LOINC.fullmatch(code.code):
        raise MessageNotBuildable("loinc-missing")
    name = (data.code_text or code.display or "").strip()[:200]
    if not name:
        raise MessageNotBuildable("test-name-missing")
    if not (data.performer_code and PARTNER_ID.fullmatch(data.performer_code)
            and data.performer_name and data.performer_test_code
            and PARTNER_ID.fullmatch(data.performer_test_code)):
        raise MessageNotBuildable("performer-missing")
    if not (data.orderer_npi and NPI.fullmatch(data.orderer_npi)):
        raise MessageNotBuildable("orderer-npi-missing")
    if data.patient_birth_date is None:
        raise MessageNotBuildable("birth-date-missing")
    message: dict[str, Any] = {
        "messageType": "LabOrder", "schemaVersion": SCHEMA_VERSION, "orderControl": "NW",
        "correlationId": str(data.id), "createdAt": _utc(now),
        "signedAt": _utc(data.signed_at),
        "orderingProvider": {"npi": data.orderer_npi,
                             "name": _name(data.orderer_family, data.orderer_given,
                                           "orderer-name-missing")},
        "patient": {"name": _name(data.patient_family, data.patient_given, "name-missing"),
                    "birthDate": data.patient_birth_date.isoformat(),
                    "sex": data.patient_gender if data.patient_gender in SEXES else "unknown"},
        "performer": {"code": data.performer_code, "name": data.performer_name[:200]},
        "category": data.category,
        "test": {"loinc": code.code, "name": name,
                 "performerTestCode": data.performer_test_code},
        "priority": data.priority or "routine",
    }
    note = (data.note_to_performer or "").strip()
    if note:
        message["noteToPerformer"] = note[:500]
    return message


def cancel_order(state: orders.OrderState, now: datetime) -> dict[str, Any]:
    """The cancel (CA) of a revoked order (pure; see build_lab_order)."""
    if state.status != "revoked" or not state.cancel_reason:
        raise MessageNotBuildable("order-not-cancelled")
    message: dict[str, Any] = {
        "messageType": "LabOrder", "schemaVersion": SCHEMA_VERSION, "orderControl": "CA",
        "correlationId": str(state.id), "createdAt": _utc(now),
        "cancelReason": state.cancel_reason[:500]}
    if state.filler_order_number and PARTNER_ID.fullmatch(state.filler_order_number):
        message["fillerOrderNumber"] = state.filler_order_number
    return message


async def build(db: AsyncSession, order_id: UUID, control: str, *, now: datetime
                ) -> dict[str, Any]:
    """The LabOrder for the order, read in its clinic. Never log it."""
    if control == "CA":
        state = await orders.order_state(db, order_id)
        if state is None:
            raise MessageNotBuildable("order-not-found")
        return cancel_order(state, now)
    data = await orders.lab_order_data(db, order_id)
    if data is None:
        raise MessageNotBuildable("order-not-found")
    return new_order(data, now)


@builds(PARTNER, MESSAGE_TYPE)
async def build_lab_order(db: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    """The worker's builder: the LabOrder for the outbox row's order and control."""
    try:
        order_id, control = request_of(payload)
    except ValueError:
        raise DeliveryError(INVALID_PAYLOAD, permanent=True) from None
    try:
        return await build(db, order_id, control, now=datetime.now(UTC))
    except MessageNotBuildable as refused:
        raise DeliveryError(refused.code, permanent=True) from None


async def _move(db: AsyncSession, payload: dict[str, Any], fulfillment: str, tracking: str,
                note: str | None = None) -> bool:
    """A new order's delivery outcome as a status event and ``order.status-changed``, while
    the order is active and not yet at the lab. True when it moved."""
    order_id, control = request_of(payload)
    if control != "NW":
        return False
    state = await orders.order_state(db, order_id)
    if state is None or state.status != "active" or state.tracking not in NOT_YET_SENT \
            or state.tracking == tracking:
        return False
    await orders.add_status_event(db, order_id, fulfillment, note=note)
    await announce(db, order_id, tracking, patient_id=state.patient_id,
                   facility_id=state.facility_id)
    return True


@on_sent(PARTNER, MESSAGE_TYPE)
async def sent_lab_order(db: AsyncSession, payload: dict[str, Any], control_id: str) -> object:
    """The lab took the new order: ``sent``. The control ID is the lab's, not kept here (its
    acknowledgement carries the filler order number)."""
    return await _move(db, payload, "transmitted", "sent")


@on_dead_letter(PARTNER, MESSAGE_TYPE)
async def dead_lab_order(db: AsyncSession, payload: dict[str, Any], error_code: str) -> object:
    """The new order was given up on: ``error`` (the adapter's code is not shown)."""
    return await _move(db, payload, "error", "error",
                       note="The order could not be delivered to the lab.")


def _answered_order(request: dict[str, Any]) -> UUID:
    """The order of our LabOrder (NW or CA) that core matched the answer to."""
    try:
        order_id, _ = request_of(request)
    except ValueError:
        raise NotFound() from None
    return order_id


@handles(PARTNER, "LabOrderStatus")
async def file_lab_status(db: AsyncSession, message: dict[str, Any],
                          request: dict[str, Any]) -> lab_inbound.Filed:
    """The lab's acknowledgement (received, rejected or cancelled)."""
    return await lab_inbound.file_status(db, message, _answered_order(request))


@handles(PARTNER, "LabResult")
async def file_lab_result(db: AsyncSession, message: dict[str, Any],
                          request: dict[str, Any]) -> lab_inbound.Filed:
    """The lab's report for the order."""
    return await lab_inbound.file_result(db, message, _answered_order(request))
