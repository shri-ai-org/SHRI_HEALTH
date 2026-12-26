"""In-memory stand-ins for the flowsheet's storage (#635 W8), for the API tests: entries, neuro-
check orders and warnings, with versions and the same refusals as the real ones. The live tests
cover the real storage. Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.deps import CurrentUser
from app.db.fhir_store import InvalidTransition, Reason, StaleVersion, Written
from app.modules.patients.schemas import StaffRef

from .. import flowsheets_schemas as fs
from ..flowsheets_repository import (
    Activity,
    DueOrder,
    EntryHead,
    StoredWarning,
    WarnedReading,
    WorklistVisit,
)
from ..flowsheets_rules import (
    SCALES,
    Deterioration,
    Kind,
    Reading,
    Scored,
    not_comparable,
    unsettled,
)
from ..repository import EncounterHead


@dataclass(frozen=True)
class Entry:
    id: UUID
    visit: EncounterHead
    kind: Kind
    total: int
    items: tuple[Scored, ...]
    effective_at: datetime
    recorded_at: datetime
    by: UUID
    verified_by: UUID | None
    verified_at: datetime | None
    version: int = 1
    status: str = "final"
    corrects: UUID | None = None
    corrected_by: UUID | None = None
    reason: str | None = None
    changed_at: datetime | None = None
    changed_by: UUID | None = None


@dataclass
class Sheet:
    """The storage, and the clock and user the database would know."""
    started: datetime
    now: datetime
    user: CurrentUser | None = None
    ended: datetime | None = None
    entries: dict[UUID, Entry] = field(default_factory=dict)
    worklist: list[WorklistVisit] = field(default_factory=list)  # what the worklist query finds
    visit_orders: dict[UUID, list[DueOrder]] = field(default_factory=dict)  # per visit, if set
    checked_out: set[UUID] = field(default_factory=set)  # visits whose appointment is checked out
    orders: list[DueOrder] = field(default_factory=list)
    warnings: list[StoredWarning] = field(default_factory=list)
    warning_visits: dict[UUID, UUID] = field(default_factory=dict)
    events: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    @property
    def me(self) -> UUID:
        assert self.user is not None
        return self.user.id

    def ref(self, user_id: UUID | None) -> StaffRef | None:
        return StaffRef(id=user_id, display_name=f"User {user_id}") if user_id else None


class FakeFlowsheets:
    """Both the repository and the store, over one ``Sheet``."""

    def __init__(self, sheet: Sheet) -> None:
        self.sheet = sheet

    # ---------------------------------------------------------------------------------- reads
    async def period(self, db: Any, encounter_id: UUID) -> tuple[datetime, datetime | None]:
        return self.sheet.started, self.sheet.ended

    async def checked_out(self, db: Any, encounter_id: UUID) -> bool:
        return encounter_id in self.sheet.checked_out

    async def head(self, db: Any, entry_id: UUID) -> EntryHead | None:
        e = self.sheet.entries.get(entry_id)
        if e is None:
            return None
        return EntryHead(e.id, e.visit.patient_id, e.visit.id, e.visit.facility_id, e.kind,
                         e.status, e.status == "final" and e.verified_at is None, e.version,
                         e.by)

    async def entries(self, db: Any, patient_id: UUID, *, kind: Kind | None = None,
                      encounter_id: UUID | None = None, since: datetime | None = None,
                      entry_id: UUID | None = None, facility_ids: Sequence[UUID] | None = None,
                      include_entered_in_error: bool = False, limit: int, offset: int = 0
                      ) -> list[fs.FlowsheetEntry]:
        found = [e for e in self.sheet.entries.values() if e.visit.patient_id == patient_id
                 and kind in (None, e.kind) and encounter_id in (None, e.visit.id)
                 and entry_id in (None, e.id) and (since is None or e.effective_at >= since)
                 and (facility_ids is None or e.visit.facility_id in facility_ids)
                 and (include_entered_in_error or e.status == "final")]
        found.sort(key=lambda e: (e.effective_at, e.recorded_at), reverse=True)
        apart: set[UUID] = set()
        for visit in {e.visit.id for e in found}:
            apart |= not_comparable(await self.readings(db, visit))
        return [self._out(e, e.id not in apart) for e in found[offset:offset + limit]]

    def _out(self, e: Entry, comparable: bool) -> fs.FlowsheetEntry:
        by = self.sheet.ref(e.by)
        assert by is not None
        return fs.FlowsheetEntry(
            id=e.id, patient_id=e.visit.patient_id, encounter_id=e.visit.id, flowsheet=e.kind,
            effective_at=e.effective_at, total=e.total,
            total_complete=all(i.value is not None for i in e.items),
            items=[fs.FlowsheetItem(code=i.code, display=SCALES[e.kind].items[i.code].display,
                                    value=i.value, not_testable=i.not_testable)
                   for i in e.items],
            recorded_by=by, verification="pending" if e.verified_at is None else "verified",
            verified_by=self.sheet.ref(e.verified_by), verified_at=e.verified_at,
            status="final" if e.status == "final" else "entered-in-error",
            comparable=comparable if e.status == "final" else None,
            corrects_entry_id=e.corrects, corrected_by_entry_id=e.corrected_by,
            status_reason=e.reason, status_changed_at=e.changed_at,
            status_changed_by=self.sheet.ref(e.changed_by), version=f'"{e.version}"')

    async def readings(self, db: Any, encounter_id: UUID) -> list[Reading]:
        return [Reading(e.id, e.kind, e.total, e.effective_at, e.recorded_at,
                        frozenset(i.code for i in e.items if i.value is not None))
                for e in self.sheet.entries.values()
                if e.visit.id == encounter_id and e.status == "final"]

    async def activity(self, db: Any, encounter_id: UUID) -> Activity:
        mine = [e for e in self.sheet.entries.values() if e.visit.id == encounter_id]
        return Activity(max((e.effective_at for e in mine if e.status == "final"), default=None),
                        max((e.changed_at or e.verified_at or e.recorded_at for e in mine),
                            default=None), self.sheet.now)

    async def orders(self, db: Any, encounter_id: UUID) -> list[DueOrder]:
        if encounter_id in self.sheet.visit_orders:
            return list(reversed(self.sheet.visit_orders[encounter_id]))
        return list(reversed(self.sheet.orders))

    async def worklist(self, db: Any, facility_ids: Sequence[UUID], since: datetime
                       ) -> list[WorklistVisit]:
        return [v for v in self.sheet.worklist if v.head.facility_id in facility_ids]

    async def stored_warnings(self, db: Any, encounter_id: UUID) -> list[StoredWarning]:
        def fresh(r: WarnedReading) -> WarnedReading:
            return replace(r, pending=self.sheet.entries[r.entry_id].verified_at is None)

        return [replace(w, best=fresh(w.best), latest=fresh(w.latest))
                for w in reversed(self.sheet.warnings)
                if self.sheet.warning_visits[w.id] == encounter_id]

    async def unsettled(self, db: Any, encounter_id: UUID) -> set[UUID]:
        mine = [e for e in self.sheet.entries.values() if e.visit.id == encounter_id]
        return unsettled({e.id: e.corrects for e in mine if e.corrects},
                         {e.id for e in mine if e.status == "final" and e.verified_at is None})

    async def warning_visit(self, db: Any, warning_id: UUID) -> UUID | None:
        return self.sheet.warning_visits.get(warning_id)

    # --------------------------------------------------------------------------------- writes
    def _add(self, visit: EncounterHead, kind: Kind, total: int, items: Sequence[Scored],
             effective_at: datetime, verified: bool, corrects: UUID | None = None) -> Written:
        e = Entry(uuid.uuid4(), visit, kind, total, tuple(items), effective_at, self.sheet.now,
                  self.sheet.me, self.sheet.me if verified else None,
                  self.sheet.now if verified else None, corrects=corrects)
        self.sheet.entries[e.id] = e
        return Written(e.id, 1, self.sheet.now)

    def _locked(self, entry_id: UUID, if_version: int) -> Entry:
        e = self.sheet.entries[entry_id]
        if e.version != if_version:
            raise StaleVersion(e.version)
        if e.status != "final":
            raise InvalidTransition(e.status)
        return e

    def _change(self, e: Entry, **changes: Any) -> Written:
        self.sheet.entries[e.id] = replace(e, version=e.version + 1, **changes)
        return Written(e.id, e.version + 1, self.sheet.now)

    async def record(self, db: Any, head: EncounterHead, kind: Kind, total: int,
                     items: Sequence[Scored], *, effective_at: datetime, verified: bool
                     ) -> Written:
        return self._add(head, kind, total, items, effective_at, verified)

    async def correct(self, db: Any, entry_id: UUID, reason: Reason, kind: Kind, total: int,
                      items: Sequence[Scored], *, effective_at: datetime, verified: bool,
                      if_version: int) -> Written:
        old = self._locked(entry_id, if_version)
        new = self._add(old.visit, kind, total, items, effective_at, verified, corrects=entry_id)
        self._change(old, status="entered-in-error", reason=reason.text, corrected_by=new.id,
                     changed_at=self.sheet.now, changed_by=self.sheet.me)
        return new

    async def verify(self, db: Any, entry_id: UUID, *, if_version: int) -> Written:
        return self._change(self._locked(entry_id, if_version), verified_by=self.sheet.me,
                            verified_at=self.sheet.now)

    async def enter_in_error(self, db: Any, entry_id: UUID, reason: Reason, *, if_version: int
                             ) -> Written:
        return self._change(self._locked(entry_id, if_version), status="entered-in-error",
                            reason=reason.text, changed_at=self.sheet.now,
                            changed_by=self.sheet.me)

    def _end_order(self, reason: str) -> bool:
        if not self.sheet.orders or self.sheet.orders[-1].ended_at is not None:
            return False
        self.sheet.orders[-1] = replace(self.sheet.orders[-1], ended_at=self.sheet.now,
                                        ended_by=self.sheet.ref(self.sheet.me), end_reason=reason)
        return True

    async def set_interval(self, db: Any, encounter_id: UUID, minutes: int) -> bool:
        last = self.sheet.orders[-1] if self.sheet.orders else None
        if last is not None and last.ended_at is None:
            if last.minutes == minutes:
                return False
            self._end_order(f"Interval changed from {last.minutes} to {minutes} minutes.")
        by = self.sheet.ref(self.sheet.me)
        assert by is not None and minutes in (15, 20, 30, 60)
        self.sheet.orders.append(DueOrder(uuid.uuid4(), minutes,  # type: ignore[arg-type]
                                          by, self.sheet.now))
        return True

    async def stop_checks(self, db: Any, encounter_id: UUID, reason: Reason) -> None:
        if not self._end_order(reason.text):
            raise InvalidTransition("not-ordered")

    async def raise_warning(self, db: Any, head: EncounterHead, warning: Deterioration) -> UUID:
        def stored(r: Reading) -> WarnedReading:
            return WarnedReading(r.entry_id, r.total, r.effective_at, pending=False)

        w = StoredWarning(uuid.uuid4(), warning.rule, stored(warning.best),
                          stored(warning.latest), self.sheet.now)
        self.sheet.warnings.append(w)
        self.sheet.warning_visits[w.id] = head.id
        return w.id

    def _warning(self, warning_id: UUID, **changes: Any) -> None:
        self.sheet.warnings = [replace(w, **changes) if w.id == warning_id else w
                               for w in self.sheet.warnings]

    async def withdraw_warning(self, db: Any, warning_id: UUID) -> None:
        self._warning(warning_id, withdrawn_at=self.sheet.now,
                      withdrawn_by=self.sheet.ref(self.sheet.me))

    async def acknowledge_warning(self, db: Any, warning_id: UUID) -> None:
        self._warning(warning_id, acknowledged_at=self.sheet.now,
                      acknowledged_by=self.sheet.ref(self.sheet.me))


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)
