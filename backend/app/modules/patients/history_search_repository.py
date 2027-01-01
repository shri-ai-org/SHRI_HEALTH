"""The database side of search by history (D125): Anand's ``app.db.history_search`` (#512, #529),
behind ``HistorySearchBackend`` so the route and its rules don't depend on how it is reached.

**Until #512/#529 merge** the helper is not on main, so ``HelperBackend`` imports it when first
used (``HELPER``); once it is on main this becomes a plain import (one line). Nothing here
validates, audits or logs: the helper reads only, as the caller's ``tenant_db`` session.
"""

from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser

from . import schemas

#: Anand's module (#512, #529); a direct import once it is on main.
HELPER = "app.db.history_search"


class InvalidFilter(ValueError):
    """The helper refused the filter (its ``InvalidHistoryFilter``): a rule the request schema
    can't express, such as a comparison without its unit."""


@dataclass(frozen=True)
class HistoryFound:
    """One page: the count of every match (restricted charts left out), the page's patient IDs
    in the helper's order, and the coded criteria for the audit row."""
    count: int
    patient_ids: tuple[UUID, ...]
    audit_criteria: dict[str, Any]


@dataclass(frozen=True)
class UnknownCode:
    kind: str                     # condition | medication | lab
    code: str


class HistorySearchBackend(Protocol):
    async def unknown_codes(self, db: AsyncSession, f: schemas.HistorySearchFilter
                            ) -> list[UnknownCode]: ...

    async def search(self, db: AsyncSession, f: schemas.HistorySearchFilter, *,
                     user: CurrentUser, limit: int, offset: int) -> HistoryFound: ...


def helper_available() -> bool:
    return importlib.util.find_spec(HELPER) is not None


class HelperBackend:
    """``HistorySearchBackend`` on Anand's helper, with its exact signatures (#529's head)."""

    @staticmethod
    def _helper() -> Any:
        return importlib.import_module(HELPER)

    def _filter(self, f: schemas.HistorySearchFilter) -> Any:
        h = self._helper()
        return h.HistoryFilter(
            conditions=tuple(h.ConditionCriterion(
                c.code, c.include_descendants, c.other_codes()) for c in f.conditions),
            medications=tuple(h.MedicationCriterion(m.code, m.active_only)
                              for m in f.medications),
            labs=tuple(h.LabCriterion(
                x.code, x.comparator, None if x.value is None else Decimal(x.value), x.unit,
                x.date_from, x.date_to, x.latest_only) for x in f.labs),
            visit_reasons=tuple(f.visit_reasons), visit_reasons_from=f.visit_reasons_from,
            visit_reasons_to=f.visit_reasons_to, age_from=f.age_from, age_to=f.age_to,
            gender=f.gender)

    async def unknown_codes(self, db: AsyncSession, f: schemas.HistorySearchFilter
                            ) -> list[UnknownCode]:
        found = await self._helper().unknown_codes(db, self._filter(f))
        return [UnknownCode(u.kind, u.code) for u in found]

    async def search(self, db: AsyncSession, f: schemas.HistorySearchFilter, *,
                     user: CurrentUser, limit: int, offset: int) -> HistoryFound:
        h = self._helper()
        try:
            page = await h.search_by_history(db, self._filter(f), user=user, limit=limit,
                                             offset=offset)
        except h.InvalidHistoryFilter as refused:
            raise InvalidFilter(str(refused)) from None
        return HistoryFound(page.count, tuple(page.patient_ids), dict(page.audit_criteria))
