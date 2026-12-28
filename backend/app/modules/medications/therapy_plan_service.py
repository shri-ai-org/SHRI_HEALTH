"""Therapy plans (#635 W10, D142): the rules behind the nine operations.

- **Chart rules** (D37, D138): every read and write opens the chart through core's check first
  (``404`` another clinic's or unknown patient, ``403 break-glass-required`` for a restricted
  chart without a grant or care-team place). Writes to a plan made in a visit stay with the
  user's own facilities (D138 (2a)); reads don't.
- **Sensitivity labels** (D142, D141): a plan carrying a sensitivity label, itself or through its
  visit, is shown only when ``labels`` (core's ``sees_labelled_records``) says so for every such
  label; otherwise it is left out of the list and is ``404`` on its own, as if it didn't exist,
  so nothing reveals that a chart has labelled records. PSY, SUD and ETH are never opened this
  way.
- **Writes:** a draft is created with its activities; only a draft changes through PATCH
  (``If-Match``); status moves follow ``therapy_plan_rules.MOVES`` (``If-Match``). A visit named
  on create must be the patient's; a linked prescription must be the patient's signed or draft
  order (never a reported medication), and the plan's visit's when the plan has one. Nothing
  here orders, stops or sends a medicine (D97, D99). The caller commits.

Nothing here logs a title, note, reason, activity or drug.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import Conflict, NotFound

from . import service
from . import therapy_plan_rules as rules
from . import therapy_plan_schemas as ts
from .repository import Drug
from .therapy_plan_repository import (
    UNSET,
    ActivityIn,
    PlanChanges,
    PlanIn,
    PlanMerged,
    PlanRow,
    StalePlan,
    TherapyPlanStore,
)

PAGE_MAX = 100
#: Sensitivity labels (v3 ActCode) that limit who sees a record on an ordinary chart (D141).
#: Moves to core's shared list (``app.core.sensitivity``) once #835 is on main.
SENSITIVITY = frozenset({"PSY", "SUD", "ETH", "HIV", "SEX", "SOC", "CEL"})
NEVER_OPENED = frozenset({"PSY", "SUD", "ETH"})

#: core.access.sees_labelled_records(db, user, patient_id, label).
LabelCheck = Callable[[AsyncSession, CurrentUser, UUID, str], Awaitable[bool]]


# ------------------------------------------------------------------------------ read model
def to_plan(row: PlanRow) -> ts.TherapyPlan:
    return ts.TherapyPlan(
        id=row.id, patient_id=row.patient_id, encounter_id=row.encounter_id, title=row.title,
        status=cast(ts.TherapyPlanStatus, row.status), status_reason=row.status_reason,
        start=row.start, end=row.end, note=row.note,
        activities=[ts.TherapyPlanActivity(
            id=a.id, kind=cast(ts.ActivityKind, a.kind),
            medication=service.drug_out(a.medication) if a.medication is not None else None,
            dose=a.dose, route=a.route, frequency=a.frequency,
            prescription_id=a.prescription_id, description=a.description,
            session_count=a.session_count,
            repeat_every=(ts.TherapyPlanRepeatOut(value=a.repeat_value,
                                                  unit=cast(ts.RepeatUnit, a.repeat_unit))
                          if a.repeat_value is not None and a.repeat_unit is not None
                          else None))
            for a in row.activities],
        created_by=row.created_by, created_at=row.created_at, updated_at=row.updated_at)


# ------------------------------------------------------------------------------ access
async def visible(db: AsyncSession, labels: LabelCheck, user: CurrentUser, row: PlanRow
                  ) -> bool:
    for label in sorted(row.labels & SENSITIVITY):
        if label in NEVER_OPENED or not await labels(db, user, row.patient_id, label):
            return False
    return True


async def readable(db: AsyncSession, store: TherapyPlanStore, check: service.ChartCheck,
                   labels: LabelCheck, user: CurrentUser, plan_id: UUID) -> PlanRow:
    row = await store.plan(db, plan_id)
    if row is None or row.status == "entered-in-error":
        raise NotFound()
    await check(db, user, row.patient_id)
    if not await visible(db, labels, user, row):
        raise NotFound()
    return row


async def writable(db: AsyncSession, store: TherapyPlanStore, check: service.ChartCheck,
                   labels: LabelCheck, user: CurrentUser, plan_id: UUID) -> PlanRow:
    row = await store.plan(db, plan_id)
    if row is None:
        raise NotFound()
    if row.facility_id is not None:
        require_facility(user, row.facility_id)
    await check(db, user, row.patient_id)
    if not await visible(db, labels, user, row):
        raise NotFound()
    return row


# ------------------------------------------------------------------------------ reads
async def list_plans(db: AsyncSession, store: TherapyPlanStore, check: service.ChartCheck,
                     labels: LabelCheck, user: CurrentUser, patient_id: UUID, *,
                     status: str | None, limit: int, cursor: str | None) -> ts.TherapyPlanList:
    await check(db, user, patient_id)
    offset = service.decode_cursor(cursor)
    size = min(limit, PAGE_MAX)
    # A plan the user may not see leaves no trace (D142): read on past hidden plans until the
    # page is full, and give a cursor only when another visible plan exists. The cursor is that
    # plan's position, so the next page starts with it.
    batch = max(size + 1, 20)
    shown: list[PlanRow] = []
    position, following = offset, None
    while following is None:
        rows = await store.plans(db, patient_id, status=status, limit=batch, offset=position)
        for i, r in enumerate(rows):
            if r.status == "entered-in-error" or not await visible(db, labels, user, r):
                continue
            if len(shown) < size:
                shown.append(r)
            else:
                following = position + i
                break
        if len(rows) < batch:
            break
        position += len(rows)
    return ts.TherapyPlanList(
        items=[to_plan(r) for r in shown],
        next_cursor=service.encode_cursor(following) if following is not None else None)


# ------------------------------------------------------------------------------ writes
def _activities(body: Sequence[ts.TherapyPlanActivityIn]) -> tuple[ActivityIn, ...]:
    rules.check_activities(body)
    found = []
    for i, a in enumerate(body):
        drug = None
        if a.medication is not None:
            coded = service.drug_in(a.medication, f"/activities/{i}/medication")
            drug = Drug(system=coded.system, code=coded.code, display=coded.display,
                        text=coded.text)
        found.append(ActivityIn(
            kind=a.kind, medication=drug, dose=a.dose, route=a.route, frequency=a.frequency,
            prescription_id=a.prescription_id, description=a.description,
            session_count=a.session_count,
            repeat_value=a.repeat_every.value if a.repeat_every else None,
            repeat_unit=a.repeat_every.unit if a.repeat_every else None))
    return tuple(found)


async def _links(db: AsyncSession, store: TherapyPlanStore, patient_id: UUID,
                 encounter_id: UUID | None, activities: Sequence[ActivityIn]) -> None:
    """Each linked prescription is this patient's order, and the plan's visit's if it has one."""
    for i, a in enumerate(activities):
        if a.prescription_id is None:
            continue
        ref = await store.prescription(db, a.prescription_id)
        if (ref is None or ref.patient_id != patient_id or ref.intent != "order"
                or (encounter_id is not None and ref.encounter_id != encounter_id)):
            raise service.invalid(f"/activities/{i}/prescriptionId", "invalid-reference")


async def create(db: AsyncSession, store: TherapyPlanStore, check: service.ChartCheck,
                 user: CurrentUser, patient_id: UUID, body: ts.TherapyPlanCreate
                 ) -> PlanRow:
    await check(db, user, patient_id)
    rules.check_dates(body.start, body.end)
    activities = _activities(body.activities)
    if body.encounter_id is not None:
        visit = await store.visit(db, body.encounter_id)
        if visit is None or visit.patient_id != patient_id:
            raise service.invalid("/encounterId", "invalid-reference")
        if visit.facility_id is not None:
            require_facility(user, visit.facility_id)
    await _links(db, store, patient_id, body.encounter_id, activities)
    try:
        return await store.create(db, PlanIn(
            patient_id=patient_id, encounter_id=body.encounter_id, title=body.title.strip(),
            start=body.start, end=body.end, note=body.note, activities=activities))
    except PlanMerged:
        raise Conflict(code="patient-merged") from None


async def update(db: AsyncSession, store: TherapyPlanStore, current: PlanRow,
                 body: ts.TherapyPlanPatch, if_match: str | None) -> PlanRow:
    version = service.if_match_version(if_match)
    given = body.model_fields_set
    for name in ("title", "start", "activities"):
        if name in given and getattr(body, name) is None:
            raise service.invalid(f"/{name}", "required")  # not nullable in the contract
    rules.editable(current.status)
    if version != current.version:
        raise service.stale(current.version)
    start = body.start if body.start is not None else current.start
    end = body.end if "end" in given else current.end
    rules.check_dates(start, end)
    activities = _activities(body.activities) if body.activities is not None else None
    if activities is not None:
        await _links(db, store, current.patient_id, current.encounter_id, activities)
    changes = PlanChanges(
        title=body.title.strip() if body.title is not None else UNSET,
        start=body.start if body.start is not None else UNSET,
        end=body.end if "end" in given else UNSET,
        note=body.note if "note" in given else UNSET,
        activities=activities if activities is not None else UNSET)
    try:
        return await store.update(db, current.id, changes, if_version=version)
    except StalePlan as stale:
        raise service.stale(stale.current_version) from None


async def change_status(db: AsyncSession, store: TherapyPlanStore, current: PlanRow,
                        action: str, reason: str | None, if_match: str | None) -> PlanRow:
    version = service.if_match_version(if_match)
    move = rules.move(action, current.status, reason)
    if version != current.version:
        raise service.stale(current.version)
    try:
        return await store.set_status(db, current.id, move.to,
                                      reason.strip() if reason else None, if_version=version)
    except StalePlan as stale:
        raise service.stale(stale.current_version) from None

