"""Order sets (D135; #635 W2): the practice's and the user's own active sets, for listOrderSets
and getOrderSet. Reference data: no patient, not audited, the query text never logged."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import NotFound

from ..history.service import decode_cursor, encode_cursor
from . import schemas
from .order_set_repository import OrderSetItemRow, OrderSetRepository, OrderSetRow


def to_summary(row: OrderSetRow) -> schemas.OrderSetSummary:
    return schemas.OrderSetSummary(id=row.id, name=row.name[:200],
                                   description=row.description, specialty=row.specialty,
                                   item_count=row.item_count, active=row.active)


def to_item(row: OrderSetItemRow) -> schemas.OrderSetItem:
    return schemas.OrderSetItem(
        id=row.id, kind=row.kind,
        test_id=row.test_id, specialty=row.specialty,
        instruction=row.instruction, display=row.display,
        default_priority=row.default_priority,
        default_reason=row.default_reason, selected_by_default=row.selected_by_default)


async def list_sets(db: AsyncSession, repo: OrderSetRepository, user: CurrentUser, *,
                    query: str | None, limit: int, cursor: str | None) -> schemas.OrderSetList:
    offset = decode_cursor(cursor)
    found = await repo.sets(db, user.id, query=query, limit=limit + 1, offset=offset)
    return schemas.OrderSetList(
        items=[to_summary(r) for r in found[:limit]],
        next_cursor=encode_cursor(offset + limit) if len(found) > limit else None)


async def get_set(db: AsyncSession, repo: OrderSetRepository, user: CurrentUser,
                  order_set_id: UUID) -> schemas.OrderSet:
    """404 for an unknown, inactive, another user's or another clinic's set."""
    row = await repo.order_set(db, user.id, order_set_id)
    if row is None:
        raise NotFound()
    items = [to_item(i) for i in await repo.items(db, row.id)]
    return schemas.OrderSet(**to_summary(row).model_dump(), items=items)
