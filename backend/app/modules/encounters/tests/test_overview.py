"""getPatientOverview (#635 Stage 2): each part under its own read rule, trends in the contract's
order, the stroke flowsheet only with both of its permissions. In-memory readers; synthetic data."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Forbidden
from app.db.timeline import LabPoint

from ...ai import care_gap_reader
from ...ai.rule_lines import CareGap, CareGapList, GuidanceSource
from ...history import schemas as history_schemas
from ...medications import schemas as medication_schemas
from .. import overview_api, overview_service
from .. import overview_schemas as ov
from ..schemas import BloodPressure, Quantity, Vital

NOW = datetime(2026, 12, 21, 17, 0, tzinfo=UTC)
PATIENT = uuid.uuid4()
ICD10 = "http://hl7.org/fhir/sid/icd-10-cm"
EVERYTHING = frozenset({"coverages:read", "allergies:read", "problems:read", "medications:read",
                        "vitals:read", "results:read", "encounters:read",
                        "imaging-studies:read"})


@dataclass(frozen=True)
class Asker(CurrentUser):
    allowed: frozenset[str] = frozenset()

    def can(self, permission: str) -> bool:
        return permission in self.allowed


def asker(*allowed: str) -> Asker:
    return Asker(id=uuid.uuid4(), organization_id=uuid.uuid4(), roles=frozenset(),
                 allowed=frozenset(allowed))


def problem(code: str, status: str = "active") -> history_schemas.Problem:
    return history_schemas.Problem.model_validate({
        "id": str(uuid.uuid4()), "patientId": str(PATIENT), "clinicalStatus": status,
        "verificationStatus": "confirmed",
        "code": {"codings": [{"system": ICD10, "code": code}], "text": code},
        "entrySource": "clinician", "recordedAt": NOW.isoformat()})


def medication(status: str, days_ago: int) -> medication_schemas.Medication:
    return medication_schemas.Medication(
        id=uuid.uuid4(), patient_id=PATIENT, status=status, source="reported",
        medication=medication_schemas.CodeableConcept(text=f"drug {days_ago}"),
        recorded_at=NOW - timedelta(days=days_ago))


def vital(kind: str, days_ago: int, value: float, second: float | None = None) -> Vital:
    q = Quantity(value=value, unit="mm[Hg]" if second is not None else "[lb_av]")
    return Vital(
        id=uuid.uuid4(), patient_id=PATIENT, type=kind,
        value=None if second is not None else q,
        blood_pressure=BloodPressure(systolic=q, diastolic=Quantity(value=second, unit="mm[Hg]"))
        if second is not None else None,
        effective_at=NOW - timedelta(days=days_ago), status="final", entry_source="clinician",
        recorded_at=NOW - timedelta(days=days_ago))


def lab(code: str, days_ago: int, value: str | None) -> LabPoint:
    return LabPoint(uuid.uuid4(), None, NOW - timedelta(days=days_ago), code,
                    Decimal(value) if value else None, None if value else "see note", "mg/dL",
                    None, None, None, "H" if value else None, "final")


def gap(rule: str, status: str) -> CareGap:
    return CareGap(rule_id=rule, title=rule, status=status, status_reason="because",
                   evidence=(), population_evidence=(),
                   source=GuidanceSource(text="USPSTF 2021", citation="x"),
                   review_status="to-be-reviewed-by-a-clinician")


@dataclass
class Chart:
    problems: list[history_schemas.Problem] = field(default_factory=list)
    medications: list[medication_schemas.Medication] = field(default_factory=list)
    vitals: list[Vital] = field(default_factory=list)
    labs: list[LabPoint] = field(default_factory=list)
    gaps: tuple[CareGap, ...] = ()
    partial: bool = False
    flowsheet: tuple[datetime, UUID] | None = None
    refuse: Exception | None = None
    calls: list[str] = field(default_factory=list)

    def parts(self) -> overview_service.Parts:
        async def open_chart(db: Any, user: CurrentUser, patient_id: UUID) -> None:
            self.calls.append("open")
            if self.refuse:
                raise self.refuse

        async def insurance(db: Any, user: CurrentUser, patient_id: UUID, today: date
                            ) -> ov.OverviewInsurance:
            self.calls.append("insurance")
            return ov.OverviewInsurance(status="active", payer_name="Payer One")

        async def allergies(db: Any, patient_id: UUID) -> list[history_schemas.Allergy]:
            self.calls.append("allergies")
            return []

        async def problems(db: Any, patient_id: UUID) -> list[history_schemas.Problem]:
            self.calls.append("problems")
            return self.problems

        async def medications(db: Any, user: CurrentUser, patient_id: UUID, status: str,
                              limit: int) -> list[medication_schemas.Medication]:
            self.calls.append(f"medications:{status}")
            found = sorted((m for m in self.medications if m.status == status),
                           key=lambda m: m.recorded_at, reverse=True)
            return found[:limit]

        async def vitals(db: Any, user: CurrentUser, patient_id: UUID, vital_type: str,
                         limit: int) -> list[Vital]:
            self.calls.append(f"vitals:{vital_type}")
            found = sorted((v for v in self.vitals if v.type == vital_type),
                           key=lambda v: v.effective_at, reverse=True)
            return found[:limit]

        async def labs(db: Any, user: CurrentUser, patient_id: UUID, code: str
                       ) -> Sequence[LabPoint]:
            self.calls.append(f"labs:{code}")
            return sorted((p for p in self.labs if p.code == code), key=lambda p: p.date)

        async def visits(db: Any, user: CurrentUser, patient_id: UUID, limit: int
                         ) -> tuple[list[Any], bool]:
            self.calls.append("visits")
            return [], False

        async def results(db: Any, user: CurrentUser, patient_id: UUID, limit: int
                          ) -> list[ov.OverviewResult]:
            self.calls.append("results")
            return []

        async def care_gaps(db: Any, user: CurrentUser, patient_id: UUID) -> CareGapList:
            self.calls.append("care-gaps")
            return CareGapList(patient_id=patient_id, evaluated_at=NOW, gaps=self.gaps,
                               partial=self.partial)

        async def last_flowsheet(db: Any, user: CurrentUser, patient_id: UUID
                                 ) -> tuple[datetime, UUID] | None:
            self.calls.append("flowsheet")
            return self.flowsheet

        return overview_service.Parts(
            open_chart=open_chart, insurance=insurance, allergies=allergies, problems=problems,
            medications=medications, vitals=vitals, labs=labs, visits=visits, results=results,
            care_gaps=care_gaps, last_flowsheet=last_flowsheet)


async def read(chart: Chart, user: CurrentUser) -> ov.PatientOverview:
    return await overview_service.overview(cast(AsyncSession, None), chart.parts(), user,
                                           PATIENT, NOW)


async def test_every_part_with_every_permission_and_trends_in_order() -> None:
    chart = Chart(vitals=[vital("blood-pressure", d, 130 + d, 80 + d) for d in range(15)]
                  + [vital("body-weight", 3, 180.5)],
                  labs=[lab("13457-7", 40, "130"), lab("18262-6", 10, "110"),
                        lab("4548-4", 5, "8.10"), lab("98979-8", 2, None)])
    found = await read(chart, asker(*EVERYTHING))
    assert found.unavailable == []
    assert [t.kind for t in found.trends] == ["blood-pressure", "weight", "bmi", "a1c", "ldl",
                                              "egfr"]
    bp = found.trends[0]
    assert len(bp.points) == 12
    assert bp.points[-1].value == "130" and bp.points[-1].second_value == "80"
    assert bp.points[0].effective_at < bp.points[-1].effective_at  # oldest first, the newest 12
    assert [p.value for p in found.trends[1].points] == ["180.5"]
    assert found.trends[2].points == [] and found.trends[2].unit == "kg/m2"  # present, no values
    assert [p.value for p in found.trends[3].points] == ["8.1"]
    assert [p.value for p in found.trends[4].points] == ["130", "110"]  # LDL's codes merged
    assert found.trends[5].points == []  # a text result can't be drawn
    assert found.insurance is not None and found.stroke_flowsheet is not None
    assert found.care_gaps == [] and found.care_gaps_partial is False


async def test_a_part_the_role_may_not_read_is_named_and_never_read() -> None:
    chart = Chart()
    found = await read(chart, asker("coverages:read"))
    assert found.insurance is not None and found.trends == []
    assert found.unavailable == ["allergies", "problems", "medications", "trends-vitals",
                                 "trends-labs", "visits", "results", "care-gaps",
                                 "stroke-flowsheet"]
    assert chart.calls == ["open", "insurance"]


async def test_the_stroke_flowsheet_needs_both_problems_and_vitals() -> None:
    chart = Chart(problems=[problem("I63.9")], flowsheet=(NOW - timedelta(days=1), uuid.uuid4()))
    found = await read(chart, asker("problems:read"))
    assert found.stroke_flowsheet is None and "stroke-flowsheet" in found.unavailable
    assert "flowsheet" not in chart.calls
    found = await read(Chart(flowsheet=chart.flowsheet), asker("vitals:read"))
    assert found.stroke_flowsheet is None and "stroke-flowsheet" in found.unavailable


@pytest.mark.parametrize(("problems", "entry_days", "relevant"), [
    (["I63.9"], None, True), (["G45.9"], None, True), (["I10"], None, False),
    (["I63.9:resolved"], None, False), ([], 29, True), ([], 31, False)])
async def test_when_the_stroke_flowsheet_applies(problems: list[str], entry_days: int | None,
                                                 relevant: bool) -> None:
    found_problems = [problem(*p.split(":")) for p in problems]
    entry = (NOW - timedelta(days=entry_days), uuid.uuid4()) if entry_days else None
    found = await read(Chart(problems=found_problems, flowsheet=entry),
                       asker("problems:read", "vitals:read"))
    assert found.stroke_flowsheet is not None and found.stroke_flowsheet.relevant is relevant
    assert found.stroke_flowsheet.last_entry_at == (entry[0] if entry else None)


async def test_care_gaps_open_ones_only_and_partial_passes_through() -> None:
    chart = Chart(gaps=(gap("a1c", "overdue"), gap("eye", "met"), gap("flu", "due"),
                        gap("bp", "unknown")), partial=True)
    found = await read(chart, asker("problems:read"))
    assert [g.rule_id for g in found.care_gaps or []] == ["a1c", "flu"]
    assert found.care_gaps_partial is True


async def test_care_gaps_pass_through_whatever_records_they_rest_on(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Once the patient may be opened, the overview shows listCareGaps' answer as it is (D138)."""
    gaps = (gap("a1c", "due"), gap("bp", "overdue"), gap("flu", "due"))

    async def listed(db: Any, user: CurrentUser, patient_id: UUID) -> dict[str, Any]:
        return CareGapList(patient_id=patient_id, evaluated_at=NOW, gaps=gaps,
                           partial=False).model_dump(mode="json", by_alias=True)

    monkeypatch.setattr(care_gap_reader, "list_care_gaps", listed)
    found = await overview_api._care_gaps(cast(AsyncSession, None), asker("problems:read"),
                                          PATIENT)
    assert [g.rule_id for g in found.gaps] == ["a1c", "bp", "flu"] and found.partial is False


async def test_medications_split_into_active_and_the_newest_past() -> None:
    chart = Chart(medications=[medication("active", 1)]
                  + [medication("stopped", d) for d in range(2, 14)]
                  + [medication("completed", d) for d in range(14, 26)])
    found = await read(chart, asker("medications:read"))
    assert found.medications is not None and len(found.medications.active) == 1
    past = found.medications.past
    assert len(past) == 20 and found.medications.has_more_past is True
    assert [m.recorded_at for m in past] == sorted((m.recorded_at for m in past), reverse=True)


async def test_the_chart_check_comes_before_any_part() -> None:
    chart = Chart(refuse=Forbidden(code="break-glass-required"))
    with pytest.raises(Forbidden):
        await read(chart, asker(*EVERYTHING))
    assert chart.calls == ["open"]


# ------------------------------------------------------------------------------------- route
@pytest.fixture
def overview_client(fake_app: FastAPI, as_user: Callable[[str], TestClient]
                    ) -> Callable[[str], TestClient]:
    fake_app.dependency_overrides[overview_api.overview_parts] = lambda: Chart().parts()
    return as_user


def test_a_clinician_reads_the_overview(overview_client: Callable[[str], TestClient]) -> None:
    response = overview_client("md").get(f"/api/v1/patients/{PATIENT}/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["patientId"] == str(PATIENT) and body["unavailable"] == []
    assert [t["kind"] for t in body["trends"]] == ["blood-pressure", "weight", "bmi", "a1c",
                                                   "ldl", "egfr"]
    assert body["strokeFlowsheet"] == {"relevant": False}


def test_a_user_without_patients_read_is_refused(
        overview_client: Callable[[str], TestClient]) -> None:
    response = overview_client("none").get(f"/api/v1/patients/{PATIENT}/overview")
    assert response.status_code == 403
    assert response.json()["code"] == "permission-denied"
