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

import itertools
import json
import math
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

#: A medicine class (``anyOf``, #635 Plan v2 0.1) runs one database search per ingredient and
#: joins the results: at most this many searches per request, each read to at most
#: ``UNION_PAGES`` pages of ``UNION_PAGE`` patients.
MAX_ALTERNATIVES = 24
UNION_PAGE = 50
UNION_PAGES = 20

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
    index = next((i for i, item in enumerate(items)
                  if item.code == code or any(a.code == code for a in
                                              (getattr(item, "any_of", None) or ()))), 0)
    return f"/filter/{_POINTER[kind]}/{index}/code"


def audit_reason(criteria: dict[str, Any]) -> str:
    """The coded criteria for the audit row, compact; cut at the row's limit, marked as cut."""
    kept = {k: v for k, v in criteria.items() if v not in (None, [], {})}
    text = json.dumps(kept, separators=(",", ":"), sort_keys=True)
    if len(text) <= AUDIT_REASON:
        return text
    return text[:AUDIT_REASON - 12] + "…[truncated]"


def _choices(items: list[Any]) -> list[list[Any]]:
    """Each item as its choices: itself, or one per code of its ``anyOf``."""
    out = []
    for item in items:
        if not item.any_of:
            out.append([item])
            continue
        out.append([item.model_copy(update={"code": a.code, "display": a.display,
                                            "any_of": None}) for a in item.any_of])
    return out


def alternatives(f: schemas.HistorySearchFilter) -> list[schemas.HistorySearchFilter]:
    """The filter, then each alternative of its own ``anyOf`` (with its age and legal sex), each
    once per choice of code in its diagnosis groups and ingredient in its medicine classes
    (``anyOf``); the filter itself when it has none. 422 past ``MAX_ALTERNATIVES``."""
    bases = [f.model_copy(update={"any_of": None})]
    bases += [schemas.HistorySearchFilter(
        conditions=list(alt.conditions), labs=list(alt.labs or ()), age_from=f.age_from,
        age_to=f.age_to, gender=f.gender) for alt in f.any_of or ()]
    sets = [(_choices(base.conditions), _choices(base.medications), base) for base in bases]
    total = sum(math.prod(len(c) for c in conds + meds) for conds, meds, _ in sets)
    if total > MAX_ALTERNATIVES:
        where = ("anyOf" if f.any_of else
                 "medications" if any(m.any_of for m in f.medications) else "conditions")
        raise _rule([field_error("body", f"/filter/{where}", "out-of-range")])
    return [base.model_copy(update={"conditions": list(c), "medications": list(m)})
            for conds, meds, base in sets
            for c in itertools.product(*conds) for m in itertools.product(*meds)]


def _by_name(s: schemas.PatientSummary) -> tuple[str, str, str]:
    """The database search's order: family name, then given name, then ID."""
    return (s.name.family.casefold(), " ".join(s.name.given).casefold(), str(s.id))


def _reading(lab: schemas.HistorySearchLab) -> str:
    """A lab item, compact, for the audit row, its window included."""
    return " ".join(str(p) for p in (
        lab.code, lab.comparator, lab.value, lab.unit, "latest" if lab.latest_only else None,
        f"from {lab.date_from.isoformat()}" if lab.date_from else None,
        f"to {lab.date_to.isoformat()}" if lab.date_to else None) if p is not None)


async def _union(db: AsyncSession, backend: HistorySearchBackend, repo: PatientRepository,
                 user: CurrentUser, alts: list[schemas.HistorySearchFilter], *, limit: int,
                 offset: int) -> tuple[int, list[schemas.PatientSummary], dict[str, Any]]:
    """Every alternative's matches, joined, in the database search's order; one page of them."""
    ids: dict[UUID, None] = {}
    audit: dict[str, Any] = {}
    for alt in alts:
        start = 0
        for _ in range(UNION_PAGES):
            found = await backend.search(db, alt, user=user, limit=UNION_PAGE, offset=start)
            audit = audit or dict(found.audit_criteria)
            ids.update(dict.fromkeys(found.patient_ids))
            start += UNION_PAGE
            if start >= found.count:
                break
    every = sorted(await service.summaries(db, repo, list(ids)), key=_by_name)
    meds = sorted({m.code for a in alts for m in a.medications})
    if len(meds) > 1:
        audit["medicationAnyOf"] = meds
    either = sorted({c.code for a in alts for c in a.conditions} - {
        c.code for c in alts[0].conditions})
    if either:
        audit["conditionsAnyOf"] = either
    # An alternative's own readings (#694): "8462-4 ge 90 mm[Hg] latest", recorded even when
    # its diagnoses are the filter's, so the audit row names every criterion searched.
    readings = sorted({_reading(lab) for a in alts[1:] for lab in a.labs}
                      - {_reading(lab) for lab in alts[0].labs})
    if readings:
        audit["labsAnyOf"] = readings
    return len(every), every[offset:offset + limit], audit


async def search(db: AsyncSession, backend: HistorySearchBackend, repo: PatientRepository,
                 switch: ClinicSwitch, user: CurrentUser,
                 body: schemas.HistorySearchRequest) -> Searched:
    """searchPatientsByHistory after core's gates: 409, 422s, 400 for a bad cursor, then one
    page (at most 50) with the count. No export: one page per request."""
    await switch(db)
    check_filter(body.filter)
    offset = service.decode_cursor(body.cursor)
    alts = alternatives(body.filter)
    unknown = {(u.kind, u.code): u for alt in alts
               for u in await backend.unknown_codes(db, alt)}
    if unknown:
        raise _rule([field_error("body", _code_pointer(body.filter, u.kind, u.code),
                                 "invalid-reference") for u in unknown.values()])
    try:
        if len(alts) == 1:
            found = await backend.search(db, alts[0], user=user, limit=body.limit,
                                         offset=offset)
            count, criteria = found.count, found.audit_criteria
            items = await service.summaries(db, repo, list(found.patient_ids))
        else:
            count, items, criteria = await _union(db, backend, repo, user, alts,
                                                  limit=body.limit, offset=offset)
    except InvalidFilter:
        raise _rule([field_error("body", "/filter", "conflicting-fields")]) from None
    following = offset + body.limit
    return Searched(
        result=schemas.HistorySearchResult(
            items=items, count=count,
            next_cursor=service.encode_cursor(following) if following < count else None),
        patient_ids=[i.id for i in items], audit_reason=audit_reason(criteria))
