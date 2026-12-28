"""searchOrderables (#635 W2; contract #733): one search across lab and imaging tests, referral
specialties, nurse-communication templates and order sets, ordered by kind, then name. `q`
matches a word start or a code prefix, ignoring case. Reference data: not audited, and the
query text is never logged. Order sets and their templates are shown only to a user who may
read order sets (``order-sets:read``); a referral has no ``id`` and is named by its NUCC code."""

from __future__ import annotations

import re
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser

from ..history.service import decode_cursor, encode_cursor
from . import schemas
from .order_repository import OrderRepository
from .order_set_repository import OrderSetRepository, TemplateRow
from .referral_service import SPECIALTIES

KINDS: tuple[str, ...] = ("laboratory", "imaging", "referral", "nurse-communication",
                          "order-set")
MAX_SCAN = 500  # at most this many matches of one kind are paged through


class TemplateReads(Protocol):
    async def templates(self, db: AsyncSession, user_id: UUID, *, query: str, limit: int
                        ) -> list[TemplateRow]: ...


def _word_start(query: str, *texts: str) -> bool:
    pattern = re.compile(r"(^|[^0-9A-Za-z])" + re.escape(query), re.IGNORECASE)
    return any(pattern.search(t) for t in texts)


def referrals(query: str) -> list[schemas.Orderable]:
    """The fixed specialties whose name or screen text has a word starting with ``query``, or
    whose NUCC code starts with it."""
    found = [s for s in SPECIALTIES.values()
             if _word_start(query, s.display, s.text) or s.code.lower().startswith(query.lower())]
    return [schemas.Orderable(kind="referral", display=s.text, code=s.code)
            for s in sorted(found, key=lambda s: (s.text.lower(), s.code))]


async def _of_kind(db: AsyncSession, orders: OrderRepository, sets: OrderSetRepository,
                   templates: TemplateReads, user: CurrentUser, kind: str, query: str,
                   limit: int) -> list[schemas.Orderable]:
    if kind in ("laboratory", "imaging"):
        tests = await orders.tests(db, query=query, category=kind, limit=limit, offset=0)
        return [schemas.Orderable(kind=kind, id=t.id, display=t.name[:200],
                                  code=t.loinc[0].code if t.loinc else None) for t in tests]
    if kind == "referral":
        return referrals(query)[:limit]
    if not user.can("order-sets:read"):
        return []
    if kind == "nurse-communication":
        return [schemas.Orderable(kind="nurse-communication", id=t.id, display=t.display)
                for t in await templates.templates(db, user.id, query=query, limit=limit)]
    found = await sets.sets(db, user.id, query=query, limit=limit, offset=0)
    return [schemas.Orderable(kind="order-set", id=s.id, display=s.name[:200],
                              category=s.specialty) for s in found]


async def search(db: AsyncSession, orders: OrderRepository, sets: OrderSetRepository,
                 templates: TemplateReads, user: CurrentUser, *, query: str, kind: str | None,
                 limit: int, cursor: str | None) -> schemas.OrderableList:
    offset = decode_cursor(cursor)
    wanted = min(offset + limit + 1, MAX_SCAN)
    found: list[schemas.Orderable] = []
    for each in (kind,) if kind else KINDS:
        if len(found) >= wanted:
            break
        found += await _of_kind(db, orders, sets, templates, user, each, query,
                                wanted - len(found))
    page = found[offset:offset + limit]
    more = len(found) > offset + limit
    return schemas.OrderableList(items=page,
                                 next_cursor=encode_cursor(offset + limit) if more else None)
