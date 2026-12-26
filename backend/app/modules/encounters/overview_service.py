"""The visit page's patient overview (getPatientOverview, patients.yaml; #635 Stage 2): the left
column in one call, for a patient opened from anywhere, with or without a visit.

Rules:
- The chart check comes first (404 unknown patient, 403 ``break-glass-required`` for a
  restricted chart, D37); core audits the read against the path's patient (x-audit).
- **Each part keeps its own read rule**, the permission of its own endpoint, and is read
  through its own module's service, so the module's facility scope and record rules apply
  (entered-in-error never shown, D24). A part the role may not read is left out and named in
  ``unavailable``; the call never fails for a side permission (as getVisitWorkspace).
- **A part built from other parts needs every rule it reads:** care gaps follow listCareGaps
  (``problems:read``, and each rule only when the caller may read its inputs, else
  ``careGapsPartial``); the stroke flowsheet part needs ``problems:read`` and ``vitals:read``,
  because whether it applies comes from problems and flowsheet entries.
- Trends always come in the contract's order; a readable series with no values is present with
  no points, so the layout stays stable.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.db.timeline import LabPoint

from ..ai.rule_lines import CareGapList
from ..history import schemas as history_schemas
from ..medications import schemas as medication_schemas
from . import overview_schemas as ov
from .schemas import EncounterSummary, Vital

#: The most points per trend (patients.yaml OverviewTrend.points, maxItems 12): the newest.
TREND_POINTS = 12
VISITS = 20
RESULTS = 10
PAST_MEDICATIONS = 20
ACTIVE_LIMIT = 100
#: A flowsheet entry this recent makes the stroke flowsheet relevant (provisional, Vimal to
#: confirm), as does an active cerebrovascular problem.
FLOWSHEET_RECENT = timedelta(days=30)
_STROKE_ICD10 = re.compile(r"^(I6\d|G45)")
_ICD10 = "http://hl7.org/fhir/sid/icd-10-cm"

#: kind, the vitals list's type, LOINC code, display, unit when there are no values.
VITAL_TRENDS: tuple[tuple[ov.TrendKind, str, str, str, str], ...] = (
    ("blood-pressure", "blood-pressure", "85354-9", "Blood pressure", "mm[Hg]"),
    ("weight", "body-weight", "29463-7", "Body weight", "[lb_av]"),
    ("bmi", "bmi", "39156-5", "Body mass index", "kg/m2"),
)
#: kind, the LOINC codes read (db.timeline adds HbA1c's aliases), code, display, unit.
LAB_TRENDS: tuple[tuple[ov.TrendKind, tuple[str, ...], str, str, str], ...] = (
    ("a1c", ("4548-4",), "4548-4", "Hemoglobin A1c", "%"),
    ("ldl", ("13457-7", "18262-6", "2089-1"), "13457-7", "LDL cholesterol", "mg/dL"),
    ("egfr", ("98979-8", "62238-1", "33914-3", "48642-3", "48643-1"), "98979-8", "eGFR",
     "mL/min/{1.73_m2}"),
)

OpenChart = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[None]]


@dataclass(frozen=True)
class Parts:
    """Each part's reader, through its own module (overview_api.py builds the real ones)."""
    open_chart: OpenChart
    insurance: Callable[[AsyncSession, CurrentUser, UUID, date], Awaitable[ov.OverviewInsurance]]
    allergies: Callable[[AsyncSession, UUID], Awaitable[list[history_schemas.Allergy]]]
    problems: Callable[[AsyncSession, UUID], Awaitable[list[history_schemas.Problem]]]
    #: One status (active, completed or stopped), newest first, at most ``limit``.
    medications: Callable[[AsyncSession, CurrentUser, UUID, str, int],
                          Awaitable[list[medication_schemas.Medication]]]
    #: One vitals type, newest first, at most ``limit``.
    vitals: Callable[[AsyncSession, CurrentUser, UUID, str, int], Awaitable[list[Vital]]]
    #: One analyte's final results, oldest first.
    labs: Callable[[AsyncSession, CurrentUser, UUID, str], Awaitable[Sequence[LabPoint]]]
    #: The newest visits and whether there are more.
    visits: Callable[[AsyncSession, CurrentUser, UUID, int],
                     Awaitable[tuple[list[EncounterSummary], bool]]]
    results: Callable[[AsyncSession, CurrentUser, UUID, int], Awaitable[list[ov.OverviewResult]]]
    care_gaps: Callable[[AsyncSession, CurrentUser, UUID], Awaitable[CareGapList]]
    #: The newest flowsheet entry at the user's facilities: when, and its visit.
    last_flowsheet: Callable[[AsyncSession, CurrentUser, UUID],
                             Awaitable[tuple[datetime, UUID] | None]]


def _number(value: float | Decimal) -> str:
    return f"{Decimal(str(value)).normalize():f}"[:17]


def vital_trend(kind: ov.TrendKind, code: str, display: str, unit: str,
                found: Sequence[Vital]) -> ov.OverviewTrend:
    points: list[ov.OverviewTrendPoint] = []
    for v in sorted(found, key=lambda v: v.effective_at)[-TREND_POINTS:]:
        if v.blood_pressure is not None:
            points.append(ov.OverviewTrendPoint(
                effective_at=v.effective_at, value=_number(v.blood_pressure.systolic.value),
                second_value=_number(v.blood_pressure.diastolic.value),
                unit=v.blood_pressure.systolic.unit, interpretation=v.interpretation,
                source="vital", record_id=v.id))
        elif v.value is not None:
            points.append(ov.OverviewTrendPoint(
                effective_at=v.effective_at, value=_number(v.value.value), unit=v.value.unit,
                interpretation=v.interpretation, source="vital", record_id=v.id))
    return ov.OverviewTrend(kind=kind, code=code, display=display,
                            unit=points[-1].unit if points else unit, points=points)


def lab_trend(kind: ov.TrendKind, code: str, display: str, unit: str,
              found: Sequence[LabPoint]) -> ov.OverviewTrend:
    """Numeric results only (a text result can't be drawn), the newest ``TREND_POINTS``."""
    numeric = sorted((p for p in found if p.value is not None), key=lambda p: p.date)
    points = [ov.OverviewTrendPoint(
        effective_at=p.date, value=_number(p.value), unit=(p.unit or unit)[:32],
        interpretation=p.flag[:4] if p.flag else None, source="lab-result",
        record_id=p.observation_id) for p in numeric[-TREND_POINTS:] if p.value is not None]
    return ov.OverviewTrend(kind=kind, code=code, display=display,
                            unit=points[-1].unit if points else unit, points=points)


def stroke_problem(problem: history_schemas.Problem) -> bool:
    """An active cerebrovascular problem: ICD-10-CM I60–I69 or G45."""
    return problem.clinical_status in ("active", "recurrence", "relapse") and any(
        c.system == _ICD10 and _STROKE_ICD10.match(c.code) for c in problem.code.codings)


async def _medications(db: AsyncSession, parts: Parts, user: CurrentUser, patient_id: UUID
                       ) -> ov.OverviewMedications:
    active = await parts.medications(db, user, patient_id, "active", ACTIVE_LIMIT)
    ended = [m for status in ("completed", "stopped")
             for m in await parts.medications(db, user, patient_id, status, PAST_MEDICATIONS + 1)]
    ended.sort(key=lambda m: (m.recorded_at, str(m.id)), reverse=True)
    return ov.OverviewMedications(active=active, past=ended[:PAST_MEDICATIONS],
                                  has_more_past=len(ended) > PAST_MEDICATIONS)


async def overview(db: AsyncSession, parts: Parts, user: CurrentUser, patient_id: UUID,
                   now: datetime) -> ov.PatientOverview:
    await parts.open_chart(db, user, patient_id)
    unavailable: list[ov.OverviewPart] = []
    out = ov.PatientOverview(patient_id=patient_id, generated_at=now, trends=[],
                             unavailable=unavailable)
    if user.can("coverages:read"):
        out.insurance = await parts.insurance(db, user, patient_id, now.date())
    else:
        unavailable.append("insurance")
    if user.can("allergies:read"):
        out.allergies = await parts.allergies(db, patient_id)
    else:
        unavailable.append("allergies")
    problems: list[history_schemas.Problem] | None = None
    if user.can("problems:read"):
        problems = out.problems = await parts.problems(db, patient_id)
    else:
        unavailable.append("problems")
    if user.can("medications:read"):
        out.medications = await _medications(db, parts, user, patient_id)
    else:
        unavailable.append("medications")
    if user.can("vitals:read"):
        for kind, vital_type, code, display, unit in VITAL_TRENDS:
            found = await parts.vitals(db, user, patient_id, vital_type, TREND_POINTS)
            out.trends.append(vital_trend(kind, code, display, unit, found))
    else:
        unavailable.append("trends-vitals")
    if user.can("results:read"):
        for kind, codes, code, display, unit in LAB_TRENDS:
            series = [p for c in codes for p in await parts.labs(db, user, patient_id, c)]
            out.trends.append(lab_trend(kind, code, display, unit, series))
    else:
        unavailable.append("trends-labs")
    if user.can("encounters:read"):
        out.visits, out.visits_has_more = await parts.visits(db, user, patient_id, VISITS)
    else:
        unavailable.append("visits")
    if user.can("results:read"):
        out.results = await parts.results(db, user, patient_id, RESULTS)
    else:
        unavailable.append("results")
    if user.can("problems:read"):
        gaps = await parts.care_gaps(db, user, patient_id)
        out.care_gaps = [g for g in gaps.gaps if g.status in ("due", "overdue")]
        out.care_gaps_partial = gaps.partial
    else:
        unavailable.append("care-gaps")
    if problems is not None and user.can("vitals:read"):
        last = await parts.last_flowsheet(db, user, patient_id)
        recent = last is not None and last[0] >= now - FLOWSHEET_RECENT
        out.stroke_flowsheet = ov.OverviewFlowsheet(
            relevant=recent or any(stroke_problem(p) for p in problems),
            last_entry_at=last[0] if last else None, encounter_id=last[1] if last else None)
    else:
        unavailable.append("stroke-flowsheet")
    out.unavailable = unavailable  # the model holds its own copy of the list
    return out
