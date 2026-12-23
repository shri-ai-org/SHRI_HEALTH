"""Flowsheet bodies (#635 W8; contracts/openapi/modules/encounters.yaml): NIHSS and GCS entries,
the neuro-check timer and the deterioration warnings."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from ..patients.schemas import StaffRef
from .flowsheets_rules import NotTestable, Rule
from .schemas import Closed, Out

FlowsheetKind = Literal["nihss", "gcs"]
Verification = Literal["pending", "verified"]
Interval = Literal[15, 20, 30, 60]
NeuroCheckStatus = Literal["not-ordered", "waiting", "late", "overdue", "stopped"]
Reason = Annotated[str, StringConstraints(min_length=3, max_length=500)]
Total = Annotated[int, Field(ge=0, le=42, strict=True)]


# ------------------------------------------------------------------------------------ requests
class FlowsheetItemIn(Closed):
    code: Annotated[str, StringConstraints(min_length=1, max_length=20)]
    display: Annotated[str, StringConstraints(max_length=120)] | None = None  # ignored
    value: Annotated[int, Field(ge=0, le=6, strict=True)] | None = None
    not_testable: NotTestable | None = None


Items = Annotated[list[FlowsheetItemIn], Field(min_length=3, max_length=15)]


class FlowsheetEntryCreate(Closed):
    flowsheet: FlowsheetKind
    effective_at: AwareDatetime
    total: Total
    items: Items


class FlowsheetEntryCorrection(Closed):
    effective_at: AwareDatetime
    total: Total
    items: Items
    reason: Reason


class FlowsheetEntryEnteredInError(Closed):
    reason: Reason


class NeuroChecksSet(Closed):
    interval_minutes: Interval = 30


class NeuroChecksStop(Closed):
    reason: Reason


# ------------------------------------------------------------------------------------- answers
class FlowsheetItem(Out):
    code: str
    display: str | None = None
    value: int | None = None
    not_testable: NotTestable | None = None


class FlowsheetEntry(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    flowsheet: FlowsheetKind
    effective_at: datetime
    total: int
    total_complete: bool
    items: list[FlowsheetItem]
    recorded_by: StaffRef
    verification: Verification
    verified_by: StaffRef | None = None
    verified_at: datetime | None = None
    status: Literal["final", "entered-in-error"]
    comparable: bool | None = None  # current entries only
    corrects_entry_id: UUID | None = None
    corrected_by_entry_id: UUID | None = None
    status_reason: str | None = None
    status_changed_at: datetime | None = None
    status_changed_by: StaffRef | None = None
    version: str


class FlowsheetEntryList(Out):
    items: list[FlowsheetEntry]
    next_cursor: str | None = None


class FlowsheetReading(Out):
    entry_id: UUID
    total: int
    effective_at: datetime
    verification: Verification


class FlowsheetWarning(Out):
    id: UUID
    flowsheet: FlowsheetKind
    rule: Rule
    best: FlowsheetReading
    latest: FlowsheetReading
    change: int
    threshold: int
    raised_at: datetime
    acknowledged_by: StaffRef | None = None
    acknowledged_at: datetime | None = None
    withdrawn_by: StaffRef | None = None
    withdrawn_at: datetime | None = None


class NeuroCheckOrder(Out):
    id: UUID
    interval_minutes: Interval
    ordered_by: StaffRef
    ordered_at: datetime
    ended_at: datetime | None = None
    ended_by: StaffRef | None = None
    end_reason: str | None = None


VisitStep = Literal["checked-in", "roomed", "with-provider", "under-observation"]


class NeuroCheckWorklistItem(Out):
    """One open visit on the neuro checks worklist (#635 section B item 3, D140)."""
    encounter_id: UUID
    patient_id: UUID
    patient_name: str
    facility_id: UUID
    room_name: str | None = None
    visit_step: VisitStep
    status: NeuroCheckStatus
    interval_minutes: Interval | None = None
    last_check_at: datetime | None = None
    next_due_at: datetime | None = None
    overdue_at: datetime | None = None
    last_nihss: FlowsheetReading | None = None
    last_gcs: FlowsheetReading | None = None
    pending_verification: int
    open_warnings: int


class NeuroCheckWorklist(Out):
    items: list[NeuroCheckWorklistItem]
    next_cursor: str | None = None
    server_time: datetime


class NeuroChecks(Out):
    encounter_id: UUID
    status: NeuroCheckStatus
    interval_minutes: Interval | None = None
    last_check_at: datetime | None = None
    next_due_at: datetime | None = None
    overdue_at: datetime | None = None
    entries_changed_at: datetime | None = None
    server_time: datetime
    orders: list[NeuroCheckOrder]
    warnings: list[FlowsheetWarning]
