"""The two core pieces orders use, behind one interface the tests can replace:

- core's outbox ``enqueue(db, "lab", "ORM^O01", {"orderId": …, "orderControl": "NW" | "CA"})``
  (T29, D25): IDs and codes only, keyed by the order and its control, so a retry of the same
  signature or cancel never sends twice, and ordered per order, so a cancel (CA) never
  overtakes its new order (NW). The lab message is built at send time (partner_bridge.py), so
  patient data never sits in the outbox row;
- core's ``events.publish()``: ``order.status-changed`` with the tracking status (EVENTS.md §4),
  thin (IDs and statuses only).

Both write in the caller's transaction and never commit.
"""

from __future__ import annotations

from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import publish
from app.integration.api import enqueue

from .order_repository import NW_PREFIX

PARTNER = "lab"  # app.integration.api.Partner
MESSAGE_TYPE = "ORM^O01"
STATUS_CHANGED = "order.status-changed"
Control = Literal["NW", "CA"]


def outbox_payload(order_id: UUID, control: Control) -> dict[str, str]:
    return {"orderId": str(order_id), "orderControl": control}


def idempotency_key(order_id: UUID, control: Control) -> str:
    return f"{NW_PREFIX}{order_id}" if control == "NW" else f"orm:ca:{order_id}"


async def announce(db: AsyncSession, order_id: UUID, tracking: str, *, patient_id: UUID | None,
                   facility_id: UUID | None) -> None:
    await publish(db, STATUS_CHANGED, f"order/{order_id}", {"trackingStatus": tracking},
                  facility_id=facility_id, patient_id=patient_id)


class Partner(Protocol):
    async def queue(self, db: AsyncSession, order_id: UUID, control: Control) -> UUID:
        """Queues the lab message; returns the outbox message's ID (no commit)."""
        ...

    async def announce(self, db: AsyncSession, order_id: UUID, tracking: str, *,
                       patient_id: UUID | None, facility_id: UUID | None) -> None:
        """Publishes ``order.status-changed`` in the caller's transaction (no commit)."""
        ...


class CorePartner:
    async def queue(self, db: AsyncSession, order_id: UUID, control: Control) -> UUID:
        return await enqueue(db, PARTNER, MESSAGE_TYPE, outbox_payload(order_id, control),
                             idempotency_key=idempotency_key(order_id, control),
                             ordering_key=f"order:{order_id}")

    async def announce(self, db: AsyncSession, order_id: UUID, tracking: str, *,
                       patient_id: UUID | None, facility_id: UUID | None) -> None:
        await announce(db, order_id, tracking, patient_id=patient_id, facility_id=facility_id)


def partner() -> Partner:
    """FastAPI dependency: core's outbox and events."""
    return CorePartner()
