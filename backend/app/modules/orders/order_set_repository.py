"""Order sets' storage (D135; #635 W2): ``admin.order_set`` and ``admin.order_set_item``,
reference data with no patient, read through the caller's tenant session (RLS forced). A set
belongs to the practice (no owner) or to one user (owner_user_id); a user sees the practice's
and their own. Medications are never order-set items (D97, D110)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .order_repository import escape_regex


@dataclass(frozen=True)
class OrderSetRow:
    id: UUID
    name: str
    description: str | None
    specialty: str | None
    item_count: int
    active: bool


@dataclass(frozen=True)
class OrderSetItemRow:
    id: UUID
    kind: str
    test_id: UUID | None
    specialty: str | None
    instruction: str | None
    display: str
    default_priority: str
    default_reason: str | None
    selected_by_default: bool


class OrderSetRepository(Protocol):
    async def sets(self, db: AsyncSession, user_id: UUID, *, query: str | None, limit: int,
                   offset: int) -> list[OrderSetRow]: ...
    async def order_set(self, db: AsyncSession, user_id: UUID, order_set_id: UUID
                        ) -> OrderSetRow | None: ...
    async def items(self, db: AsyncSession, order_set_id: UUID) -> list[OrderSetItemRow]: ...


_VISIBLE = """s.is_active AND (s.owner_user_id IS NULL OR s.owner_user_id = :user)"""
_SETS = text(f"""
SELECT s.id, s.name, s.description, s.specialty, s.is_active,
       (SELECT count(*) FROM admin.order_set_item i WHERE i.order_set_id = s.id) AS item_count
FROM admin.order_set s
WHERE {_VISIBLE}
  AND (CAST(:id AS uuid) IS NULL OR s.id = CAST(:id AS uuid))
  AND (CAST(:word AS text) IS NULL OR s.name ~* ('(^|[^[:alnum:]])' || CAST(:word AS text)))
ORDER BY s.name, s.id
LIMIT :limit OFFSET :offset
""")  # noqa: S608 (a constant of this module; the values are bound)
# An item's display: its own text, else its compendium test's name, else its code.
_ITEMS = text("""
SELECT i.id, i.kind, i.compendium_test_id, i.referral_specialty, i.instruction,
       coalesce(nullif(i.display, ''), t.test_name, i.instruction, i.code, '') AS display,
       i.default_priority, i.default_reason, i.selected_by_default
FROM admin.order_set_item i
LEFT JOIN admin.compendium_test t ON t.id = i.compendium_test_id
WHERE i.order_set_id = :id
ORDER BY i.sequence, i.id
LIMIT 50
""")


class SqlOrderSetRepository:
    async def sets(self, db: AsyncSession, user_id: UUID, *, query: str | None, limit: int,
                   offset: int, order_set_id: UUID | None = None) -> list[OrderSetRow]:
        rows = (await db.execute(_SETS, {
            "user": user_id, "id": order_set_id, "limit": limit, "offset": offset,
            "word": escape_regex(query) if query else None})).all()
        return [OrderSetRow(id=r.id, name=r.name, description=r.description,
                            specialty=r.specialty, item_count=min(int(r.item_count), 50),
                            active=bool(r.is_active)) for r in rows]

    async def order_set(self, db: AsyncSession, user_id: UUID, order_set_id: UUID
                        ) -> OrderSetRow | None:
        found = await self.sets(db, user_id, query=None, limit=1, offset=0,
                                order_set_id=order_set_id)
        return found[0] if found else None

    async def items(self, db: AsyncSession, order_set_id: UUID) -> list[OrderSetItemRow]:
        rows = (await db.execute(_ITEMS, {"id": order_set_id})).all()
        return [OrderSetItemRow(
            id=r.id, kind=r.kind, test_id=r.compendium_test_id, specialty=r.referral_specialty,
            instruction=r.instruction, display=str(r.display)[:200],
            default_priority=r.default_priority, default_reason=r.default_reason,
            selected_by_default=bool(r.selected_by_default)) for r in rows]


@dataclass(frozen=True)
class TemplateRow:
    """A nurse-communication template: an item of a visible order set (#733)."""
    id: UUID
    display: str


# One row per distinct instruction: the first item by set name, then sequence.
_TEMPLATES = text(f"""
SELECT DISTINCT ON (lower(i.instruction)) i.id,
       coalesce(nullif(i.display, ''), i.instruction) AS display
FROM admin.order_set_item i JOIN admin.order_set s ON s.id = i.order_set_id
WHERE {_VISIBLE} AND i.kind = 'nurse-communication' AND i.instruction IS NOT NULL
  AND (coalesce(i.display, '') ~* ('(^|[^[:alnum:]])' || CAST(:word AS text))
       OR i.instruction ~* ('(^|[^[:alnum:]])' || CAST(:word AS text)))
ORDER BY lower(i.instruction), s.name, i.sequence, i.id
LIMIT :limit
""")  # noqa: S608 (a constant of this module; the values are bound)


class SqlTemplateReads:
    async def templates(self, db: AsyncSession, user_id: UUID, *, query: str, limit: int
                        ) -> list[TemplateRow]:
        rows = (await db.execute(_TEMPLATES, {"user": user_id, "word": escape_regex(query),
                                              "limit": limit})).all()
        return [TemplateRow(id=r.id, display=str(r.display)[:200]) for r in rows]
