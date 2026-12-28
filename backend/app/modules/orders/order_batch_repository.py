"""Order batches' storage (D135; #635 W2): ``admin.order_batch`` (one application of an order
set to a patient's visit, draft then signed once) and ``admin.order_batch_order`` (its orders,
insert-only), through the caller's tenant session (RLS forced). Migration 0044's guards keep a
batch's set, patient and visit fixed, let an order join only a draft batch of its own patient
and visit from an item of the batch's set, and freeze a signed batch."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .order_repository import StaleVersion, WrongState


@dataclass(frozen=True)
class BatchRow:
    id: UUID
    order_set_id: UUID
    patient_id: UUID
    encounter_id: UUID
    facility_id: UUID | None
    status: str
    version: int
    created_at: datetime
    created_by: UUID | None
    created_by_name: str
    signed_at: datetime | None
    signed_by: UUID | None
    signed_by_name: str | None
    order_ids: tuple[UUID, ...]


class BatchRepository(Protocol):
    async def create(self, db: AsyncSession, *, order_set_id: UUID, patient_id: UUID,
                     encounter_id: UUID, user_id: UUID) -> UUID: ...
    async def add_order(self, db: AsyncSession, batch_id: UUID, order_id: UUID, item_id: UUID,
                        user_id: UUID) -> None: ...
    async def batch(self, db: AsyncSession, batch_id: UUID, *, lock: bool = False
                    ) -> BatchRow | None: ...
    async def sign(self, db: AsyncSession, batch_id: UUID, *, if_version: int,
                   user_id: UUID) -> None: ...


_CREATE = text("""
INSERT INTO admin.order_batch (id, tenant_id, order_set_id, patient_id, encounter_id, status,
                               created_by_user_id, updated_by_user_id)
VALUES (gen_random_uuid(), CAST(current_setting('app.current_tenant_id') AS uuid), :set,
        :patient, :visit, 'draft', :user, :user)
RETURNING id
""")
_ADD = text("""
INSERT INTO admin.order_batch_order (id, tenant_id, order_batch_id, service_request_id,
                                     order_set_item_id, created_by_user_id, updated_by_user_id)
VALUES (gen_random_uuid(), CAST(current_setting('app.current_tenant_id') AS uuid), :batch,
        :order, :item, :user, :user)
""")
_BATCH = """
SELECT b.id, b.order_set_id, b.patient_id, b.encounter_id, b.status, b.version, b.created_at,
       b.created_by_user_id, b.signed_at, b.signed_by_user_id,
       (SELECT e.ext_facility_id FROM clinical.encounter e
         WHERE e.id = b.encounter_id) AS facility_id,
       coalesce((SELECT u.display_name FROM admin.app_user u WHERE u.id = b.created_by_user_id),
                '') AS created_by_name,
       (SELECT u.display_name FROM admin.app_user u WHERE u.id = b.signed_by_user_id)
         AS signed_by_name
FROM admin.order_batch b
WHERE b.id = :id
"""
# In the set's order (one transaction gives every row the same created_at).
_ORDERS = text("""
SELECT o.service_request_id FROM admin.order_batch_order o
JOIN admin.order_set_item i ON i.id = o.order_set_item_id
WHERE o.order_batch_id = :id ORDER BY i.sequence, i.id
""")
_SIGN = text("""
UPDATE admin.order_batch
SET status = 'signed', signed_at = now(), signed_by_user_id = :user, updated_by_user_id = :user
WHERE id = :id AND status = 'draft' AND version = :version
RETURNING id
""")
_STATE = text("SELECT status, version FROM admin.order_batch WHERE id = :id")


class SqlBatchRepository:
    async def create(self, db: AsyncSession, *, order_set_id: UUID, patient_id: UUID,
                     encounter_id: UUID, user_id: UUID) -> UUID:
        created: UUID = (await db.execute(_CREATE, {
            "set": order_set_id, "patient": patient_id, "visit": encounter_id,
            "user": user_id})).scalar_one()
        return created

    async def add_order(self, db: AsyncSession, batch_id: UUID, order_id: UUID, item_id: UUID,
                        user_id: UUID) -> None:
        await db.execute(_ADD, {"batch": batch_id, "order": order_id, "item": item_id,
                                "user": user_id})

    async def batch(self, db: AsyncSession, batch_id: UUID, *, lock: bool = False
                    ) -> BatchRow | None:
        sql = _BATCH + (" FOR UPDATE OF b" if lock else "")
        r = (await db.execute(text(sql), {"id": batch_id})).one_or_none()
        if r is None:
            return None
        orders = tuple((await db.execute(_ORDERS, {"id": batch_id})).scalars().all())
        return BatchRow(id=r.id, order_set_id=r.order_set_id, patient_id=r.patient_id,
                        encounter_id=r.encounter_id, facility_id=r.facility_id,
                        status=r.status, version=r.version, created_at=r.created_at,
                        created_by=r.created_by_user_id, created_by_name=r.created_by_name,
                        signed_at=r.signed_at, signed_by=r.signed_by_user_id,
                        signed_by_name=r.signed_by_name, order_ids=orders)

    async def sign(self, db: AsyncSession, batch_id: UUID, *, if_version: int,
                   user_id: UUID) -> None:
        done = (await db.execute(_SIGN, {"id": batch_id, "version": if_version,
                                         "user": user_id})).one_or_none()
        if done is not None:
            return
        state = (await db.execute(_STATE, {"id": batch_id})).one_or_none()
        if state is None:
            raise LookupError(batch_id)
        if state.status != "draft":
            raise WrongState(state.status)
        raise StaleVersion(state.version)
