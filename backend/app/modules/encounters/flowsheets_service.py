"""The stroke flowsheet (#635 W8): NIHSS and GCS entries, who stands behind them, the neuro-check
timer and the deterioration warnings. The scales and the rules are ``flowsheets_rules``; the
clinicians enter the scores and nothing here interprets them further.

- **Pending and verified.** An MA's entry is pending until an RN, MD or APP verifies it; theirs are
  verified when saved. The rule is the user's role at the time, never a field of the request.
- **Corrections** never overwrite: the right entry is new and the wrong one stays, entered in error,
  with its reason (D14). An MA corrects their own entry while it's pending, an RN only their own,
  MD and APP anyone's (Vimal, 16 Dec).
- **Warnings** are worked out again from the whole visit after every change, in its transaction.
  A pending entry raises one at once: a warning can't wait. **It stays while it rests on an
  unverified correction**: when an MA's own correction means the rule no longer holds, the warning
  is withdrawn only once an RN, MD or APP verifies that correction, so nobody can silence a
  warning that no clinician has looked at.
- Every change takes the visit's row lock first, so two people saving at once are in order.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import Forbidden, NotFound, PreconditionFailed, ValidationFailed, field_error
from app.core.events import SOURCES, publish
from app.db.fhir_store import (
    InvalidInput,
    InvalidTransition,
    Reason,
    ResourceNotFound,
    StaleVersion,
    Written,
)

from . import flowsheets_schemas as fs
from .flowsheets_repository import (
    DueOrder,
    EntryHead,
    FlowsheetRepository,
    StoredWarning,
    WorklistVisit,
)
from .flowsheets_rules import (
    OVERDUE_AFTER,
    Deterioration,
    Kind,
    Limits,
    Scored,
    check_status,
    deteriorations,
    problems,
)
from .repository import EncounterHead, EncounterRepository
from .service import (
    RECORDING,
    ChartCheck,
    ChartOpen,
    NamePatient,
    _state,
    business_rule,
    decode_cursor,
    if_match_version,
    page,
    readable,
)

#: Whose own entries are verified when saved, and who may verify an MA's (``flowsheets:verify``).
VERIFIERS = frozenset({"RN", "MD", "APP"})
#: Who may correct anyone's entry, set the interval and acknowledge a warning.
DOCTORS = frozenset({"MD", "APP"})

Change = Literal["new", "corrected", "entered-in-error"]


class FlowsheetStore(Protocol):
    """The writes, which are the database package's (Anand's). None commits."""

    async def record(self, db: AsyncSession, head: EncounterHead, kind: Kind, total: int,
                     items: Sequence[Scored], *, effective_at: datetime, verified: bool
                     ) -> Written: ...

    async def correct(self, db: AsyncSession, entry_id: UUID, reason: Reason, kind: Kind,
                      total: int, items: Sequence[Scored], *, effective_at: datetime,
                      verified: bool, if_version: int) -> Written: ...

    async def verify(self, db: AsyncSession, entry_id: UUID, *, if_version: int) -> Written: ...

    async def enter_in_error(self, db: AsyncSession, entry_id: UUID, reason: Reason, *,
                             if_version: int) -> Written: ...

    async def set_interval(self, db: AsyncSession, encounter_id: UUID, minutes: int) -> bool: ...

    async def stop_checks(self, db: AsyncSession, encounter_id: UUID, reason: Reason) -> None: ...

    async def raise_warning(self, db: AsyncSession, head: EncounterHead, warning: Deterioration
                            ) -> UUID: ...

    async def withdraw_warning(self, db: AsyncSession, warning_id: UUID) -> None: ...

    async def acknowledge_warning(self, db: AsyncSession, warning_id: UUID) -> None: ...


def verifies(user: CurrentUser) -> bool:
    return bool(user.roles & VERIFIERS)


def _doctor(user: CurrentUser) -> bool:
    return bool(user.roles & DOCTORS)


def _scored(kind: Kind, total: int, items: Sequence[fs.FlowsheetItemIn]) -> list[Scored]:
    """The items as the rules take them, or 422 naming each problem."""
    found = [Scored(i.code, i.value, i.not_testable) for i in items]
    if errors := problems(kind, total, found):
        raise business_rule(errors)
    return found


async def _within(db: AsyncSession, frepo: FlowsheetRepository, encounter_id: UUID,
                  effective_at: datetime, now: datetime) -> None:
    """422 unless the time is within the visit. To the minute: a screen's time has no seconds,
    and the visit may have started in that minute."""
    started, ended = await frepo.period(db, encounter_id)
    if not started.replace(second=0, microsecond=0) <= effective_at <= min(ended or now, now):
        raise _outside()


def _outside() -> ValidationFailed:
    return business_rule([field_error("body", "/effectiveAt", "out-of-range")])


async def _announce(db: AsyncSession, event: str, visit: EncounterHead,
                    data: dict[str, str | bool]) -> None:
    """One event about the visit's flowsheet, sent once the change commits. Waiting for core:
    ``publish()`` refuses an event family it doesn't know, so until core has ``flowsheet`` nothing
    is sent and the screens' 15-second check finds the change."""
    if "flowsheet" in SOURCES:
        await publish(db, event, f"flowsheet/{visit.id}", data, facility_id=visit.facility_id,
                      patient_id=visit.patient_id)


async def _refusals[T](write: Awaitable[T]) -> T:
    """The store's refusals as the contract's problems."""
    try:
        return await write
    except ResourceNotFound as gone:
        raise NotFound() from gone
    except StaleVersion as stale:
        raise PreconditionFailed() from stale
    except InvalidTransition as done:
        raise _state(done.current_state) from done
    except InvalidInput as refused:  # the database's clock is the last word on "the future"
        raise _outside() from refused


# ------------------------------------------------------------------------------------- entries
async def _recording(db: AsyncSession, frepo: FlowsheetRepository, visit: EncounterHead) -> bool:
    """Entries and checks run while the visit is open, at any step (checked in, roomed, with the
    provider, or under observation without an appointment) and as often as needed, until it is
    checked out or closed (Vimal, 22 Dec, #635)."""
    return visit.status in RECORDING and not await frepo.checked_out(db, visit.id)


async def _open_or_refuse(db: AsyncSession, frepo: FlowsheetRepository, visit: EncounterHead
                          ) -> None:
    if visit.status not in RECORDING:
        raise _state(visit.status)
    if await frepo.checked_out(db, visit.id):
        raise _state("checked-out")


async def record(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                 store: FlowsheetStore, check: ChartCheck, user: CurrentUser, encounter_id: UUID,
                 body: fs.FlowsheetEntryCreate, now: datetime, limits: Limits,
                 name_patient: NamePatient) -> fs.FlowsheetEntry:
    """recordFlowsheetEntry: one whole assessment, while the visit is open, at a time within it."""
    head = await readable(db, repo, check, user, encounter_id)
    items = _scored(body.flowsheet, body.total, body.items)
    locked = await repo.head(db, encounter_id, lock=True)  # no status change meanwhile
    await _open_or_refuse(db, frepo, locked)
    await _within(db, frepo, encounter_id, body.effective_at, now)
    written = await _refusals(store.record(db, head, body.flowsheet, body.total, items,
                                           effective_at=body.effective_at,
                                           verified=verifies(user)))
    return await _saved(db, frepo, store, head, written.id, body.flowsheet, "new", limits,
                        name_patient)


async def _saved(db: AsyncSession, frepo: FlowsheetRepository, store: FlowsheetStore,
                 head: EncounterHead, entry_id: UUID, kind: Kind, change: Change, limits: Limits,
                 name_patient: NamePatient) -> fs.FlowsheetEntry:
    """What follows every saved change, in its transaction: the warnings, the event, the audit."""
    open_warning = await _rework_warnings(db, frepo, store, head, limits)
    entry = await _one(db, frepo, head.patient_id, entry_id)
    await _announce(db, "flowsheet.entry-saved", head,
                    {"entryId": str(entry_id), "flowsheet": kind, "change": change,
                     "verification": entry.verification, "warning": open_warning})
    name_patient(head.patient_id)
    await db.commit()
    return entry


async def _rework_warnings(db: AsyncSession, frepo: FlowsheetRepository, store: FlowsheetStore,
                           head: EncounterHead, limits: Limits) -> bool:
    """Raises the warnings the visit's entries now call for, and withdraws those they no longer do
    unless one of its two scores has a correction that is still pending. Returns whether one is
    open (neither acknowledged nor withdrawn)."""
    wanted = {(d.rule, d.best.entry_id, d.latest.entry_id): d
              for d in deteriorations(await frepo.readings(db, head.id), limits)}
    standing = {w.key: w for w in await frepo.stored_warnings(db, head.id)
                if w.withdrawn_at is None}
    kept = await frepo.unsettled(db, head.id) if standing.keys() - wanted.keys() else set()
    over = [w for key, w in standing.items()
            if key not in wanted and not kept & {w.best.entry_id, w.latest.entry_id}]
    for warning in over:
        await store.withdraw_warning(db, warning.id)
    for key, found in wanted.items():
        if key not in standing:
            await store.raise_warning(db, head, found)
    return bool(wanted.keys() - standing.keys()) or any(
        w.acknowledged_at is None for w in standing.values() if w not in over)


async def _one(db: AsyncSession, frepo: FlowsheetRepository, patient_id: UUID, entry_id: UUID
               ) -> fs.FlowsheetEntry:
    found = await frepo.entries(db, patient_id, entry_id=entry_id,
                                include_entered_in_error=True, limit=1)
    if not found:
        raise NotFound()
    return found[0]


async def list_entries(db: AsyncSession, frepo: FlowsheetRepository, check: ChartCheck,
                       user: CurrentUser, patient_id: UUID, *, kind: fs.FlowsheetKind,
                       encounter_id: UUID | None, since: datetime | None,
                       include_entered_in_error: bool, limit: int, cursor: str | None
                       ) -> tuple[list[fs.FlowsheetEntry], str | None]:
    """listFlowsheetEntries: newest first, at the user's facilities only, as for vital signs."""
    offset = decode_cursor(cursor)
    await check(db, user, patient_id)  # 404 for an unknown patient, 403 for a restricted one
    found = await frepo.entries(db, patient_id, kind=kind, encounter_id=encounter_id, since=since,
                                facility_ids=sorted(user.facility_ids),
                                include_entered_in_error=include_entered_in_error,
                                limit=limit + 1, offset=offset)
    return page(found, limit, offset)


async def verified_totals(db: AsyncSession, frepo: FlowsheetRepository, patient_id: UUID,
                          encounter_id: UUID, limit: int) -> list[fs.FlowsheetEntry]:
    """The visit's newest verified entries whose total is whole, oldest first, for the AI trend
    summary (ai/flowsheet_summaries.py). The caller has checked the visit and the chart."""
    found = await frepo.entries(db, patient_id, encounter_id=encounter_id, limit=limit)
    return [e for e in reversed(found) if e.verification == "verified" and e.total_complete]


async def _entry(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                 check: ChartCheck, user: CurrentUser, entry_id: UUID, if_match: str | None
                 ) -> tuple[EntryHead, EncounterHead, int]:
    """An entry about to change: 404 outside the clinic or the user's facilities, 403 for a
    restricted chart (D37), 428 without If-Match. The visit is locked, then the entry is read
    again, so its state is the one the change is made on."""
    found = await frepo.head(db, entry_id)
    if found is None:
        raise NotFound()
    require_facility(user, found.facility_id)
    await check(db, user, found.patient_id)
    version = if_match_version(if_match)
    visit = await repo.head(db, found.encounter_id, lock=True)
    current = await frepo.head(db, entry_id)
    if current is None:
        raise NotFound()
    return current, visit, version


def _reason(text: str) -> Reason:
    trimmed = text.strip()
    if len(trimmed) < 3:
        raise ValidationFailed(errors=[field_error("body", "/reason", "too-short")])
    return Reason(text=trimmed)


def _forbid(detail: str) -> Forbidden:
    return Forbidden(detail, code="permission-denied")


async def correct(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                  store: FlowsheetStore, check: ChartCheck, user: CurrentUser, entry_id: UUID,
                  if_match: str | None, body: fs.FlowsheetEntryCorrection, now: datetime,
                  limits: Limits, name_patient: NamePatient) -> fs.FlowsheetEntry:
    """correctFlowsheetEntry: the right entry in place of a wrong one, after the visit too."""
    entry, visit, version = await _entry(db, repo, frepo, check, user, entry_id, if_match)
    if not _doctor(user):
        own = entry.created_by_user_id == user.id
        if "RN" in user.roles:
            if not own:
                raise _forbid("A nurse corrects only their own entries")
        elif not own or not entry.pending:
            raise _forbid("A medical assistant corrects only their own pending entries")
    reason = _reason(body.reason)
    if entry.status == "entered-in-error":
        raise _state(entry.status)
    items = _scored(entry.kind, body.total, body.items)
    await _within(db, frepo, visit.id, body.effective_at, now)
    written = await _refusals(store.correct(
        db, entry_id, reason, entry.kind, body.total, items, effective_at=body.effective_at,
        verified=verifies(user), if_version=version))
    return await _saved(db, frepo, store, visit, written.id, entry.kind, "corrected", limits,
                        name_patient)


async def mark_entered_in_error(db: AsyncSession, repo: EncounterRepository,
                                frepo: FlowsheetRepository, store: FlowsheetStore,
                                check: ChartCheck, user: CurrentUser, entry_id: UUID,
                                if_match: str | None, reason: str, limits: Limits,
                                name_patient: NamePatient) -> fs.FlowsheetEntry:
    """markFlowsheetEntryEnteredInError (D14): an entry that shouldn't exist. It is kept, with its
    Provenance, and left out of the chart."""
    entry, visit, version = await _entry(db, repo, frepo, check, user, entry_id, if_match)
    if not _doctor(user) and entry.created_by_user_id != user.id:
        raise _forbid("A nurse marks only their own entries entered in error")
    why = _reason(reason)
    if entry.status == "entered-in-error":
        raise _state(entry.status)
    await _refusals(store.enter_in_error(db, entry_id, why, if_version=version))
    return await _saved(db, frepo, store, visit, entry_id, entry.kind, "entered-in-error", limits,
                        name_patient)


async def verify(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                 store: FlowsheetStore, check: ChartCheck, user: CurrentUser, entry_id: UUID,
                 if_match: str | None, limits: Limits, name_patient: NamePatient
                 ) -> fs.FlowsheetEntry:
    """verifyFlowsheetEntry: an RN, MD or APP stands behind a pending entry. The scores stay as
    they are; a warning that an MA's correction had overturned is withdrawn now."""
    entry, visit, version = await _entry(db, repo, frepo, check, user, entry_id, if_match)
    if not verifies(user):  # core's permission says so first; this holds whatever the map says
        raise _forbid("Only a nurse or a doctor verifies an entry")
    if not entry.pending:
        raise _state("entered-in-error" if entry.status == "entered-in-error" else "verified")
    await _refusals(store.verify(db, entry_id, if_version=version))
    await _rework_warnings(db, frepo, store, visit, limits)
    done = await _one(db, frepo, entry.patient_id, entry_id)
    await _announce(db, "flowsheet.entry-verified", visit,
                    {"entryId": str(entry_id), "flowsheet": entry.kind})
    name_patient(entry.patient_id)
    await db.commit()
    return done


# ------------------------------------------------------------------- neuro checks and warnings
def _reading(w: StoredWarning, which: Literal["best", "latest"]) -> fs.FlowsheetReading:
    r = w.best if which == "best" else w.latest
    return fs.FlowsheetReading(entry_id=r.entry_id, total=r.total, effective_at=r.effective_at,
                               verification="pending" if r.pending else "verified")


def warning_out(w: StoredWarning, limits: Limits) -> fs.FlowsheetWarning:
    nihss = w.rule == "nihss-rise"
    return fs.FlowsheetWarning(
        id=w.id, flowsheet="nihss" if nihss else "gcs", rule=w.rule, best=_reading(w, "best"),
        latest=_reading(w, "latest"), change=abs(w.latest.total - w.best.total),
        threshold=limits.nihss_rise if nihss else limits.gcs_fall, raised_at=w.raised_at,
        acknowledged_by=w.acknowledged_by, acknowledged_at=w.acknowledged_at,
        withdrawn_by=w.withdrawn_by, withdrawn_at=w.withdrawn_at)


async def checks_of(db: AsyncSession, frepo: FlowsheetRepository, visit: EncounterHead,
                    limits: Limits) -> fs.NeuroChecks:
    orders = await frepo.orders(db, visit.id)
    activity = await frepo.activity(db, visit.id)
    out = fs.NeuroChecks(
        encounter_id=visit.id, status="stopped" if orders else "not-ordered",
        server_time=activity.now,
        last_check_at=activity.last_check_at, entries_changed_at=activity.changed_at,
        orders=[_order(o) for o in orders],
        warnings=[warning_out(w, limits) for w in await frepo.stored_warnings(db, visit.id)])
    current = next((o for o in orders if o.ended_at is None), None)
    if current is not None and await _recording(db, frepo, visit):
        out.interval_minutes = current.minutes
        out.next_due_at = due_at(current, activity.last_check_at)
        out.overdue_at = out.next_due_at + OVERDUE_AFTER
        out.status = check_status(out.next_due_at, activity.now)
    return out


def due_at(order: DueOrder, last_check_at: datetime | None) -> datetime:
    """The last check plus the interval; at once with none yet; never before the order."""
    if last_check_at is None:
        return order.ordered_at
    return max(order.ordered_at, last_check_at + order.every)


def _order(o: DueOrder) -> fs.NeuroCheckOrder:
    return fs.NeuroCheckOrder(id=o.id, interval_minutes=o.minutes, ordered_by=o.ordered_by,
                              ordered_at=o.ordered_at, ended_at=o.ended_at, ended_by=o.ended_by,
                              end_reason=o.end_reason)


async def neuro_checks(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                       check: ChartCheck, user: CurrentUser, encounter_id: UUID, limits: Limits,
                       name_patient: NamePatient) -> fs.NeuroChecks:
    visit = await readable(db, repo, check, user, encounter_id)
    name_patient(visit.patient_id)
    return await checks_of(db, frepo, visit, limits)


# ------------------------------------------------------------------------- the worklist (B3)
#: How far back an entry puts a visit with no checks ordered on the worklist (provisional,
#: Vimal to confirm; #758).
WORKLIST_SINCE = timedelta(hours=12)
_RANK = {"overdue": 0, "late": 1, "waiting": 2, "not-ordered": 3, "stopped": 4}
NamePatients = Callable[[list[UUID]], None]


def visit_step(head: EncounterHead) -> fs.VisitStep:
    """Where an open visit is: arrived is checked in, triaged is roomed, and in-progress is with
    the provider, or under observation when the visit has no appointment (Gerald's shape)."""
    if head.status == "arrived":
        return "checked-in"
    if head.status == "triaged":
        return "roomed"
    return "with-provider" if head.appointment_id is not None else "under-observation"


async def _worklist_item(db: AsyncSession, frepo: FlowsheetRepository, row: WorklistVisit,
                         limits: Limits) -> fs.NeuroCheckWorklistItem:
    checks = await checks_of(db, frepo, row.head, limits)
    return fs.NeuroCheckWorklistItem(
        encounter_id=row.head.id, patient_id=row.head.patient_id, patient_name=row.patient_name,
        facility_id=row.head.facility_id, room_name=row.room_name, visit_step=visit_step(row.head),
        status=checks.status, interval_minutes=checks.interval_minutes,
        last_check_at=checks.last_check_at, next_due_at=checks.next_due_at,
        overdue_at=checks.overdue_at, last_nihss=row.nihss, last_gcs=row.gcs,
        pending_verification=row.pending,
        open_warnings=sum(1 for w in checks.warnings
                          if w.acknowledged_at is None and w.withdrawn_at is None))


async def worklist(db: AsyncSession, frepo: FlowsheetRepository, openable: ChartOpen,
                   user: CurrentUser, facility_id: UUID | None, limit: int, cursor: str | None,
                   limits: Limits, now: datetime, name_patients: NamePatients
                   ) -> fs.NeuroCheckWorklist:
    """listNeuroCheckWorklist: the user's facilities' open visits with neuro checks, overdue first.
    A patient the user may not open is left out, from the count too (D138 (4))."""
    offset = decode_cursor(cursor)
    if facility_id is not None and facility_id not in user.facility_ids:
        raise NotFound()
    facilities = [facility_id] if facility_id is not None else sorted(user.facility_ids)
    rows = await frepo.worklist(db, facilities, now - WORKLIST_SINCE) if facilities else []
    items = [await _worklist_item(db, frepo, r, limits) for r in rows
             if await openable(db, user, r.head.patient_id)]
    far = datetime.max.replace(tzinfo=now.tzinfo)
    items.sort(key=lambda i: (_RANK[i.status], i.next_due_at or far, i.patient_name,
                              str(i.encounter_id)))
    shown, next_cursor = page(items[offset:offset + limit + 1], limit, offset)
    name_patients([i.patient_id for i in shown])
    return fs.NeuroCheckWorklist(items=shown, next_cursor=next_cursor, server_time=now)


async def _change_checks(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                         check: ChartCheck, user: CurrentUser, encounter_id: UUID, limits: Limits,
                         name_patient: NamePatient,
                         write: Callable[[EncounterHead], Awaitable[bool]]) -> fs.NeuroChecks:
    visit = await readable(db, repo, check, user, encounter_id)
    if not _doctor(user):
        raise _forbid("Only a doctor sets how often neuro checks are done")
    visit = await repo.head(db, encounter_id, lock=True)
    changed = await _refusals(write(visit))
    out = await checks_of(db, frepo, visit, limits)
    if changed:
        await _announce(db, "flowsheet.updated", visit, {"change": "interval"})
    name_patient(visit.patient_id)
    await db.commit()
    return out


async def set_checks(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                     store: FlowsheetStore, check: ChartCheck, user: CurrentUser,
                     encounter_id: UUID, minutes: int, limits: Limits,
                     name_patient: NamePatient) -> fs.NeuroChecks:
    """setNeuroChecks: orders the checks or changes how often. The same interval changes nothing."""
    async def write(visit: EncounterHead) -> bool:
        await _open_or_refuse(db, frepo, visit)
        return await store.set_interval(db, visit.id, minutes)

    return await _change_checks(db, repo, frepo, check, user, encounter_id, limits,
                                name_patient, write)


async def stop_checks(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                      store: FlowsheetStore, check: ChartCheck, user: CurrentUser,
                      encounter_id: UUID, reason: str, limits: Limits,
                      name_patient: NamePatient) -> fs.NeuroChecks:
    why = _reason(reason)

    async def write(visit: EncounterHead) -> bool:
        await store.stop_checks(db, visit.id, why)
        return True

    return await _change_checks(db, repo, frepo, check, user, encounter_id, limits,
                                name_patient, write)


async def acknowledge(db: AsyncSession, repo: EncounterRepository, frepo: FlowsheetRepository,
                      store: FlowsheetStore, check: ChartCheck, user: CurrentUser,
                      warning_id: UUID, limits: Limits, name_patient: NamePatient
                      ) -> fs.FlowsheetWarning:
    """acknowledgeFlowsheetWarning: the doctor has seen it. The scores don't change."""
    encounter_id = await frepo.warning_visit(db, warning_id)
    if encounter_id is None:
        raise NotFound()
    await readable(db, repo, check, user, encounter_id)
    if not _doctor(user):
        raise _forbid("Only a doctor acknowledges a warning")
    visit = await repo.head(db, encounter_id, lock=True)

    async def current() -> StoredWarning:
        found = [w for w in await frepo.stored_warnings(db, visit.id) if w.id == warning_id]
        if not found:
            raise NotFound()
        return found[0]

    before = await current()
    if before.withdrawn_at is not None or before.acknowledged_at is not None:
        raise _state("withdrawn" if before.withdrawn_at is not None else "acknowledged")
    await _refusals(store.acknowledge_warning(db, warning_id))
    after = await current()
    await _announce(db, "flowsheet.updated", visit, {"change": "warning-acknowledged"})
    name_patient(visit.patient_id)
    await db.commit()
    return warning_out(after, limits)
