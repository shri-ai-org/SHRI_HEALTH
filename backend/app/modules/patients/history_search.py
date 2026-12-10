"""Search by history, the rules (D125; contracts/openapi/modules/patients.yaml
searchPatientsByHistory). The route (history_search_api.py) has already run the permission, the
per-role switch and the hourly limit (core); this checks the clinic's switch (409), the filter's
rules the schema can't say (422), that every code is in our code tables (422), then runs the
database search (Anand's helper, history_search_repository.py) and turns the page's patient IDs
into the minimum-necessary summaries.

**Nothing of the filter is logged.** The coded criteria go to the audit row only (``phi-read``,
with the patients returned), through core's audit hooks.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import ValidationFailed, field_error

from . import schemas, service
from .history_search_repository import HistorySearchBackend, InvalidFilter
from .repository import PatientRepository

#: The audit row's reason holds at most 500 characters (core/audit.py).
AUDIT_REASON = 500
_POINTER = {"condition": "conditions", "medication": "medications", "lab": "labs"}

#: The clinic's AI and ``history-search`` switches; raises 409 ``feature-disabled``.
ClinicSwitch = Callable[[AsyncSession], Awaitable[None]]


@dataclass(frozen=True)
class Searched:
    result: schemas.HistorySearchResult
    patient_ids: list[UUID]
    audit_reason: str


def _rule(errors: list[dict[str, str]]) -> ValidationFailed:
    return ValidationFailed(code="business-rule-violation", errors=errors)


def check_filter(f: schemas.HistorySearchFilter) -> None:
    """What the schema can't say: at least one item (age and legal sex only narrow, #577); a
    comparison has its value and unit (the database search compares quantities in one unit);
    windows and the age range end after they start."""
    if not (f.conditions or f.medications or f.labs or f.visit_reasons):
        raise _rule([field_error("body", "/filter", "required")])
    errors = []
    for i, lab in enumerate(f.labs):
        where = f"/filter/labs/{i}"
        if (lab.comparator is None) != (lab.value is None):
            errors.append(field_error("body", f"{where}/value", "conflicting-fields"))
        elif lab.value is not None and lab.unit is None:
            errors.append(field_error("body", f"{where}/unit", "required"))
        if lab.date_from and lab.date_to and lab.date_from > lab.date_to:
            errors.append(field_error("body", f"{where}/to", "conflicting-fields"))
    if f.visit_reasons_from and f.visit_reasons_to and f.visit_reasons_from > f.visit_reasons_to:
        errors.append(field_error("body", "/filter/visitReasonsTo", "conflicting-fields"))
    if f.age_from is not None and f.age_to is not None and f.age_from > f.age_to:
        errors.append(field_error("body", "/filter/ageTo", "conflicting-fields"))
    if any(not word.strip() for word in f.visit_reasons):
        errors.append(field_error("body", "/filter/visitReasons", "too-short"))
    if errors:
        raise _rule(errors)


def _code_pointer(f: schemas.HistorySearchFilter, kind: str, code: str) -> str:
    items = getattr(f, _POINTER[kind])
    index = next((i for i, item in enumerate(items) if item.code == code), 0)
    return f"/filter/{_POINTER[kind]}/{index}/code"


def audit_reason(criteria: dict[str, Any]) -> str:
    """The coded criteria for the audit row, compact; cut at the row's limit, marked as cut."""
    kept = {k: v for k, v in criteria.items() if v not in (None, [], {})}
    text = json.dumps(kept, separators=(",", ":"), sort_keys=True)
    if len(text) <= AUDIT_REASON:
        return text
    return text[:AUDIT_REASON - 12] + "…[truncated]"


async def search(db: AsyncSession, backend: HistorySearchBackend, repo: PatientRepository,
                 switch: ClinicSwitch, user: CurrentUser,
                 body: schemas.HistorySearchRequest) -> Searched:
    """searchPatientsByHistory after core's gates: 409, 422s, 400 for a bad cursor, then one
    page (at most 50) with the count. No export: one page per request."""
    await switch(db)
    check_filter(body.filter)
    offset = service.decode_cursor(body.cursor)
    unknown = await backend.unknown_codes(db, body.filter)
    if unknown:
        raise _rule([field_error("body", _code_pointer(body.filter, u.kind, u.code),
                                 "invalid-reference") for u in unknown])
    try:
        found = await backend.search(db, body.filter, user=user, limit=body.limit,
                                     offset=offset)
    except InvalidFilter:
        raise _rule([field_error("body", "/filter", "conflicting-fields")]) from None
    items = await service.summaries(db, repo, list(found.patient_ids))
    following = offset + body.limit
    return Searched(
        result=schemas.HistorySearchResult(
            items=items, count=found.count,
            next_cursor=service.encode_cursor(following) if following < found.count else None),
        patient_ids=[i.id for i in items], audit_reason=audit_reason(found.audit_criteria))
