"""Flowsheet reads (#635 W8). The writes are the database package's, through
``flowsheets_store``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..patients.schemas import StaffRef
from . import flowsheets_schemas as fs
from .flowsheets_rules import Kind, Reading, Rule


@dataclass(frozen=True)
class EntryHead:
    """What a change to an entry checks first: whose, where, who recorded it and its state."""
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    facility_id: UUID | None
    kind: Kind
    status: str
    pending: bool
    version: int
    created_by_user_id: UUID | None


@dataclass(frozen=True)
class DueOrder:
    """One neuro-check order; ``ended_at`` is None for the current one."""
    id: UUID
    minutes: fs.Interval
    ordered_by: StaffRef
    ordered_at: datetime
    ended_at: datetime | None = None
    ended_by: StaffRef | None = None
    end_reason: str | None = None

    @property
    def every(self) -> timedelta:
        return timedelta(minutes=self.minutes)


@dataclass(frozen=True)
class Activity:
    """The visit's latest check, and when an entry of it last changed in any way."""
    last_check_at: datetime | None
    changed_at: datetime | None


@dataclass(frozen=True)
class WarnedReading:
    entry_id: UUID
    total: int
    effective_at: datetime
    pending: bool


@dataclass(frozen=True)
class StoredWarning:
    id: UUID
    rule: Rule
    best: WarnedReading
    latest: WarnedReading
    raised_at: datetime
    acknowledged_by: StaffRef | None = None
    acknowledged_at: datetime | None = None
    withdrawn_by: StaffRef | None = None
    withdrawn_at: datetime | None = None

    @property
    def key(self) -> tuple[Rule, UUID, UUID]:
        return self.rule, self.best.entry_id, self.latest.entry_id


class FlowsheetRepository(Protocol):
    async def period(self, db: AsyncSession, encounter_id: UUID
                     ) -> tuple[datetime, datetime | None]:
        """When the visit started, and when it ended if it has."""
        ...

    async def head(self, db: AsyncSession, entry_id: UUID) -> EntryHead | None: ...

    async def entries(self, db: AsyncSession, patient_id: UUID, *, kind: Kind | None = None,
                      encounter_id: UUID | None = None, since: datetime | None = None,
                      entry_id: UUID | None = None, facility_ids: Sequence[UUID] | None = None,
                      include_entered_in_error: bool = False, limit: int, offset: int = 0
                      ) -> list[fs.FlowsheetEntry]: ...

    async def readings(self, db: AsyncSession, encounter_id: UUID) -> list[Reading]:
        """The visit's current entries, pending ones too, without those entered in error."""
        ...

    async def activity(self, db: AsyncSession, encounter_id: UUID) -> Activity: ...

    async def orders(self, db: AsyncSession, encounter_id: UUID) -> list[DueOrder]:
        """The visit's neuro-check orders, newest first."""
        ...

    async def stored_warnings(self, db: AsyncSession, encounter_id: UUID) -> list[StoredWarning]:
        """The visit's warnings, newest first, acknowledged and withdrawn ones too."""
        ...

    async def warning_visit(self, db: AsyncSession, warning_id: UUID) -> UUID | None: ...


class SqlFlowsheetRepository:  # the reads follow Anand's storage; written once his PR is up
    pass
