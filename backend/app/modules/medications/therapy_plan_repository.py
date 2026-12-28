"""Therapy plans (#635 W10): what the service reads and writes, as plain rows.

The storage is Anand's (`clinical.care_plan` and its activities, asked on #85, 28 Dec). Until it
lands, ``SqlTherapyPlanStore`` is a stand-in with the final signatures that refuses every call,
so this PR stays a draft and nothing is served without it. Every write goes through the
request's session and never commits; the route's transaction holds the whole request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from .repository import Drug


class _Unset:
    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "UNSET"


UNSET = _Unset()


@dataclass(frozen=True)
class ActivityIn:
    kind: str
    medication: Drug | None = None
    dose: str | None = None
    route: str | None = None
    frequency: str | None = None
    prescription_id: UUID | None = None
    description: str | None = None
    session_count: int | None = None
    repeat_value: int | None = None
    repeat_unit: str | None = None


@dataclass(frozen=True)
class ActivityRow(ActivityIn):
    id: UUID = field(default=UUID(int=0))


@dataclass(frozen=True)
class PlanIn:
    patient_id: UUID
    encounter_id: UUID | None
    title: str
    start: date
    end: date | None
    note: str | None
    activities: tuple[ActivityIn, ...]


@dataclass(frozen=True)
class PlanChanges:
    """A field left ``UNSET`` stays; ``None`` clears ``end`` or ``note``."""

    title: str | _Unset = UNSET
    start: date | _Unset = UNSET
    end: date | None | _Unset = UNSET
    note: str | None | _Unset = UNSET
    activities: tuple[ActivityIn, ...] | _Unset = UNSET


@dataclass(frozen=True)
class PlanRow:
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None
    facility_id: UUID | None  # the visit's facility, for writes (D138 (2a))
    title: str
    status: str
    status_reason: str | None
    start: date
    end: date | None
    note: str | None
    activities: tuple[ActivityRow, ...]
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    version: int
    labels: frozenset[str] = frozenset()  # the plan's own and its visit's (D142)


@dataclass(frozen=True)
class VisitRef:
    patient_id: UUID
    facility_id: UUID | None


@dataclass(frozen=True)
class PrescriptionRef:
    patient_id: UUID
    encounter_id: UUID | None
    intent: str  # "order" is a prescription; "plan" a reported medication


class StalePlan(Exception):
    def __init__(self, current_version: int) -> None:
        super().__init__("stale")
        self.current_version = current_version


class PlanMerged(Exception):
    """The patient was merged into another (D103)."""


class TherapyPlanStore(Protocol):
    async def plan(self, db: AsyncSession, plan_id: UUID) -> PlanRow | None: ...

    async def plans(self, db: AsyncSession, patient_id: UUID, *, status: str | None,
                    limit: int, offset: int) -> list[PlanRow]:
        """Newest first, never entered-in-error ones unless asked by status."""
        ...

    async def visit(self, db: AsyncSession, encounter_id: UUID) -> VisitRef | None: ...

    async def prescription(self, db: AsyncSession, prescription_id: UUID
                           ) -> PrescriptionRef | None: ...

    async def create(self, db: AsyncSession, data: PlanIn) -> PlanRow:
        """A draft, with a CREATE Provenance; raises ``PlanMerged``."""
        ...

    async def update(self, db: AsyncSession, plan_id: UUID, changes: PlanChanges, *,
                     if_version: int) -> PlanRow:
        """A draft only; raises ``StalePlan``."""
        ...

    async def set_status(self, db: AsyncSession, plan_id: UUID, status: str,
                         reason: str | None, *, if_version: int) -> PlanRow:
        """Every change is a version with who and when; entered-in-error writes its
        Provenance. Raises ``StalePlan``."""
        ...


class SqlTherapyPlanStore:
    """Stand-in until the care-plan storage lands: same signatures, refuses every call."""

    def _waiting(self) -> NotImplementedError:
        return NotImplementedError("therapy-plan storage is not on main yet (#635 W10)")

    async def plan(self, db: AsyncSession, plan_id: UUID) -> PlanRow | None:
        raise self._waiting()

    async def plans(self, db: AsyncSession, patient_id: UUID, *, status: str | None,
                    limit: int, offset: int) -> list[PlanRow]:
        raise self._waiting()

    async def visit(self, db: AsyncSession, encounter_id: UUID) -> VisitRef | None:
        raise self._waiting()

    async def prescription(self, db: AsyncSession, prescription_id: UUID
                           ) -> PrescriptionRef | None:
        raise self._waiting()

    async def create(self, db: AsyncSession, data: PlanIn) -> PlanRow:
        raise self._waiting()

    async def update(self, db: AsyncSession, plan_id: UUID, changes: PlanChanges, *,
                     if_version: int) -> PlanRow:
        raise self._waiting()

    async def set_status(self, db: AsyncSession, plan_id: UUID, status: str,
                         reason: str | None, *, if_version: int) -> PlanRow:
        raise self._waiting()
