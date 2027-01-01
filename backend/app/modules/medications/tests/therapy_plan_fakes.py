"""An in-memory therapy-plan store for the route tests (therapy_plan_repository's protocol).
Synthetic data only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.modules.medications.therapy_plan_repository import (
    ActivityRow,
    PlanChanges,
    PlanIn,
    PlanMerged,
    PlanRow,
    PrescriptionRef,
    StalePlan,
    VisitRef,
    _Unset,
)

from .fakes import World

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


@dataclass
class Plans:
    world: World
    rows: dict[UUID, PlanRow] = field(default_factory=dict)
    visits: dict[UUID, VisitRef] = field(default_factory=dict)
    prescriptions: dict[UUID, PrescriptionRef] = field(default_factory=dict)
    statuses: list[tuple[UUID, str, str | None]] = field(default_factory=list)


def _rows(activities: Any) -> tuple[ActivityRow, ...]:
    return tuple(ActivityRow(**{**a.__dict__, "id": uuid4()}) for a in activities)


class FakeTherapyPlans:
    def __init__(self, plans: Plans) -> None:
        self.p = plans

    def _clinic(self, db: Any, row: PlanRow | None) -> PlanRow | None:
        if row is None or self.p.world.patients.get(row.patient_id) != db.tenant_id:
            return None
        return row

    async def plan(self, db: Any, plan_id: UUID) -> PlanRow | None:
        return self._clinic(db, self.p.rows.get(plan_id))

    async def plans(self, db: Any, patient_id: UUID, *, status: str | None, limit: int,
                    offset: int) -> list[PlanRow]:
        found = [r for r in self.p.rows.values() if r.patient_id == patient_id
                 and (r.status == status if status else r.status != "entered-in-error")]
        found.sort(key=lambda r: r.created_at, reverse=True)
        return found[offset:offset + limit]

    async def visit(self, db: Any, encounter_id: UUID) -> VisitRef | None:
        return self.p.visits.get(encounter_id)

    async def prescription(self, db: Any, prescription_id: UUID) -> PrescriptionRef | None:
        return self.p.prescriptions.get(prescription_id)

    async def create(self, db: Any, data: PlanIn) -> PlanRow:
        if data.patient_id in self.p.world.merged:
            raise PlanMerged()
        visit = self.p.visits.get(data.encounter_id) if data.encounter_id else None
        row = PlanRow(
            id=uuid4(), patient_id=data.patient_id, encounter_id=data.encounter_id,
            facility_id=visit.facility_id if visit else None, title=data.title, status="draft",
            status_reason=None, start=data.start, end=data.end, note=data.note,
            activities=_rows(data.activities), created_by=db.user_id, created_at=NOW,
            updated_at=NOW, version=1)
        self.p.rows[row.id] = row
        return row

    async def update(self, db: Any, plan_id: UUID, changes: PlanChanges, *,
                     if_version: int) -> PlanRow:
        row = self.p.rows[plan_id]
        if row.version != if_version:
            raise StalePlan(row.version)
        given = {k: v for k, v in changes.__dict__.items() if not isinstance(v, _Unset)}
        if "activities" in given:
            given["activities"] = _rows(given["activities"])
        row = replace(row, **given, version=row.version + 1)
        self.p.rows[plan_id] = row
        return row

    async def set_status(self, db: Any, plan_id: UUID, status: str, reason: str | None, *,
                         if_version: int) -> PlanRow:
        row = self.p.rows[plan_id]
        if row.version != if_version:
            raise StalePlan(row.version)
        row = replace(row, status=status, status_reason=reason, version=row.version + 1)
        self.p.rows[plan_id] = row
        self.p.statuses.append((plan_id, status, reason))
        return row
