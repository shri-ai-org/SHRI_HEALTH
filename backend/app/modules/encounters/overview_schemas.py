"""The patient overview's shapes (getPatientOverview; patients.yaml PatientOverview, #635
Stage 2). Each part reuses its own module's schema (Allergy, Problem, Medication,
EncounterSummary, CareGap)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from ..ai.rule_lines import CareGap
from ..history import schemas as history_schemas
from ..medications import schemas as medication_schemas
from .schemas import EncounterSummary, Out

TrendKind = Literal["blood-pressure", "weight", "bmi", "a1c", "ldl", "egfr"]
OverviewPart = Literal["insurance", "allergies", "problems", "medications", "trends-vitals",
                       "trends-labs", "visits", "results", "care-gaps", "stroke-flowsheet"]


class OverviewInsurance(Out):
    status: Literal["active", "inactive", "not-checked", "none"]
    payer_name: str | None = Field(default=None, max_length=200)
    checked_at: datetime | None = None
    coverage_id: UUID | None = None


class OverviewMedications(Out):
    active: Annotated[list[medication_schemas.Medication], Field(max_length=100)]
    past: Annotated[list[medication_schemas.Medication], Field(max_length=20)]
    has_more_past: bool


class OverviewTrendPoint(Out):
    effective_at: datetime
    value: str = Field(max_length=17)
    second_value: str | None = Field(default=None, max_length=17)
    unit: str = Field(max_length=32)
    interpretation: str | None = Field(default=None, max_length=4)
    source: Literal["vital", "lab-result"]
    record_id: UUID


class OverviewTrend(Out):
    kind: TrendKind
    code: str = Field(max_length=16)
    display: str = Field(max_length=200)
    unit: str = Field(max_length=32)
    points: Annotated[list[OverviewTrendPoint], Field(max_length=12)]


class OverviewResult(Out):
    type: Literal["lab-report", "imaging-report", "imaging-study"]
    id: UUID
    title: str = Field(max_length=200)
    effective_at: datetime
    status: str = Field(max_length=32)
    abnormal: bool
    critical: bool
    acknowledged: bool | None = None


class OverviewFlowsheet(Out):
    relevant: bool
    last_entry_at: datetime | None = None
    encounter_id: UUID | None = None


class PatientOverview(Out):
    patient_id: UUID
    generated_at: datetime
    insurance: OverviewInsurance | None = None
    allergies: Annotated[list[history_schemas.Allergy], Field(max_length=100)] | None = None
    problems: Annotated[list[history_schemas.Problem], Field(max_length=100)] | None = None
    medications: OverviewMedications | None = None
    trends: Annotated[list[OverviewTrend], Field(max_length=6)]
    visits: Annotated[list[EncounterSummary], Field(max_length=20)] | None = None
    visits_has_more: bool | None = None
    results: Annotated[list[OverviewResult], Field(max_length=10)] | None = None
    care_gaps: Annotated[list[CareGap], Field(max_length=50)] | None = None
    care_gaps_partial: bool | None = None
    stroke_flowsheet: OverviewFlowsheet | None = None
    unavailable: list[OverviewPart]
