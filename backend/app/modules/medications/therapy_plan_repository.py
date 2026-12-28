"""Therapy plans (#635 W10): what the service reads and writes, as plain rows.

The storage is Anand's (`clinical.care_plan` and its activities, migration 0056, #865); the writes
go through his helpers in ``app.db.care_plans``, which write each Provenance. Every write goes
through the request's session and never commits; the route's transaction holds the whole request.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import care_plans
from app.db import fhir_store as fs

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


_PLAN = """
SELECT p.id, p.subject_patient_id, p.encounter_id, e.ext_facility_id AS facility_id, p.title,
       p.status, p.ext_status_reason, p.period_start, p.period_end, p.description,
       p.created_by_user_id, p.created_at, p.updated_at, p.meta_version_id
  FROM clinical.care_plan p
  LEFT JOIN clinical.encounter e ON e.id = p.encounter_id
"""
_ONE = text(_PLAN + " WHERE p.id = :id")
_LIST = text(_PLAN + """ WHERE p.subject_patient_id = :patient
   AND (CAST(:status AS varchar) IS NULL AND p.status <> 'entered-in-error'
        OR p.status = CAST(:status AS varchar))
 ORDER BY p.period_start DESC, p.created_at DESC, p.id
 LIMIT :limit OFFSET :offset""")
_ACTIVITIES = text("""
SELECT id, care_plan_id, detail_kind, detail_product_code_system, detail_product_code_code,
       detail_product_code_display, detail_product_code_text, ext_dose, ext_route,
       ext_frequency, medication_request_id, detail_description, detail_scheduled_count,
       detail_scheduled_period, detail_scheduled_period_unit
  FROM clinical.care_plan_activity WHERE care_plan_id = ANY(:ids) ORDER BY sequence""")
_VISIT = text("SELECT subject_patient_id, ext_facility_id FROM clinical.encounter WHERE id = :id")
_PRESCRIPTION = text(
    "SELECT subject_patient_id, encounter_id, intent FROM clinical.medication_request "
    "WHERE id = :id")
_UNITS = {"d": "day", "wk": "week"}


def _activity(r: Any) -> ActivityRow:
    if r.detail_kind == "MedicationRequest":
        return ActivityRow(
            id=r.id, kind="medication",
            medication=Drug(r.detail_product_code_system, r.detail_product_code_code,
                            r.detail_product_code_display, r.detail_product_code_text),
            dose=r.ext_dose, route=r.ext_route, frequency=r.ext_frequency,
            prescription_id=r.medication_request_id)
    return ActivityRow(
        id=r.id, kind="session", description=r.detail_description,
        session_count=r.detail_scheduled_count, repeat_value=r.detail_scheduled_period,
        repeat_unit=_UNITS.get(r.detail_scheduled_period_unit or ""))


def _activity_in(a: ActivityIn) -> care_plans.CarePlanActivityIn:
    medication = (fs.Coded(a.medication.system, a.medication.code, a.medication.display,
                           a.medication.text) if a.medication is not None else None)
    return care_plans.CarePlanActivityIn(
        kind=cast(care_plans.ActivityKind, a.kind), medication=medication, dose=a.dose,
        route=a.route, frequency=a.frequency, prescription_id=a.prescription_id,
        description=a.description, session_count=a.session_count,
        repeat_value=a.repeat_value,
        repeat_unit=cast(care_plans.RepeatUnit | None, a.repeat_unit))


class SqlTherapyPlanStore:
    """The care-plan storage (``app.db.care_plans``, migration 0056): writes through Anand's
    helpers, reads as shri_app under the clinic's row-level security."""

    async def _rows(self, db: AsyncSession, plans: Sequence[Any]) -> list[PlanRow]:
        ids = [r.id for r in plans]
        if not ids:
            return []
        acts: dict[UUID, list[ActivityRow]] = {i: [] for i in ids}
        for a in (await db.execute(_ACTIVITIES, {"ids": ids})).all():
            acts[a.care_plan_id].append(_activity(a))
        labels = await care_plans.care_plan_labels(db, ids)
        return [PlanRow(
            id=r.id, patient_id=r.subject_patient_id, encounter_id=r.encounter_id,
            facility_id=r.facility_id, title=r.title, status=r.status,
            status_reason=r.ext_status_reason, start=r.period_start, end=r.period_end,
            note=r.description, activities=tuple(acts[r.id]), created_by=r.created_by_user_id,
            created_at=r.created_at, updated_at=r.updated_at, version=r.meta_version_id,
            labels=labels.get(r.id, frozenset())) for r in plans]

    async def plan(self, db: AsyncSession, plan_id: UUID) -> PlanRow | None:
        row = (await db.execute(_ONE, {"id": plan_id})).one_or_none()
        return (await self._rows(db, [row]))[0] if row is not None else None

    async def plans(self, db: AsyncSession, patient_id: UUID, *, status: str | None,
                    limit: int, offset: int) -> list[PlanRow]:
        rows = (await db.execute(_LIST, {"patient": patient_id, "status": status,
                                         "limit": limit, "offset": offset})).all()
        return await self._rows(db, rows)

    async def visit(self, db: AsyncSession, encounter_id: UUID) -> VisitRef | None:
        r = (await db.execute(_VISIT, {"id": encounter_id})).one_or_none()
        return VisitRef(r.subject_patient_id, r.ext_facility_id) if r is not None else None

    async def prescription(self, db: AsyncSession, prescription_id: UUID
                           ) -> PrescriptionRef | None:
        r = (await db.execute(_PRESCRIPTION, {"id": prescription_id})).one_or_none()
        return (PrescriptionRef(r.subject_patient_id, r.encounter_id, r.intent)
                if r is not None else None)

    async def _reread(self, db: AsyncSession, plan_id: UUID) -> PlanRow:
        row = await self.plan(db, plan_id)
        if row is None:  # never: the plan was written in this transaction
            raise LookupError("therapy plan vanished")
        return row

    async def create(self, db: AsyncSession, data: PlanIn) -> PlanRow:
        try:
            written = await care_plans.create_care_plan(db, care_plans.CarePlanIn(
                patient_id=data.patient_id, encounter_id=data.encounter_id, title=data.title,
                start=data.start, end=data.end, note=data.note,
                activities=[_activity_in(a) for a in data.activities]))
        except fs.PatientMerged:
            raise PlanMerged() from None
        return await self._reread(db, written.id)

    async def update(self, db: AsyncSession, plan_id: UUID, changes: PlanChanges, *,
                     if_version: int) -> PlanRow:
        def given[T](value: T | _Unset) -> T | fs._Unset:
            return fs.UNSET if isinstance(value, _Unset) else value
        activities = (UNSET if isinstance(changes.activities, _Unset)
                      else [_activity_in(a) for a in changes.activities])
        try:
            await care_plans.update_care_plan(
                db, plan_id, title=given(changes.title), start=given(changes.start),
                end=given(changes.end), note=given(changes.note), activities=given(activities),
                if_version=if_version)
        except fs.StaleVersion as stale:
            raise StalePlan(stale.current_version) from None
        except fs.PatientMerged:
            raise PlanMerged() from None
        return await self._reread(db, plan_id)

    async def set_status(self, db: AsyncSession, plan_id: UUID, status: str,
                         reason: str | None, *, if_version: int) -> PlanRow:
        why = fs.Reason(text=reason) if reason else None
        try:
            if status == "entered-in-error":
                if why is None:  # never: the service's rules require it
                    raise ValueError("entered-in-error needs a reason")
                await care_plans.care_plan_entered_in_error(db, plan_id, why,
                                                            if_version=if_version)
            else:
                await care_plans.change_care_plan_status(
                    db, plan_id, cast(care_plans.Action, status), why, if_version=if_version)
        except fs.StaleVersion as stale:
            raise StalePlan(stale.current_version) from None
        return await self._reread(db, plan_id)
