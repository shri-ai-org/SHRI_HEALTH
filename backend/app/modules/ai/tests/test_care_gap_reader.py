"""care_gap_reader's one list (``visible_gaps``) and the facility rule (SECURITY_MODEL §5.1, D37,
D127 rule 1), with the care-gap function and the facility queries replaced: a gap is shown only
when every record it cites may be read at the user's facilities, and a gap that counts visits
only when the patient has no visit elsewhere; the workspace's count is the same list's. Synthetic
IDs only."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

import pytest

from app.core import access as core_access
from app.core.deps import CLINIC_A, CurrentUser
from app.db import care_gaps as db_care_gaps
from app.modules.ai import care_gap_reader, care_gap_repository
from app.modules.encounters import workspace_api

PATIENT = uuid.uuid4()
HERE, THERE = uuid.uuid4(), uuid.uuid4()
DIABETES, DIABETES_THERE = uuid.uuid4(), uuid.uuid4()
EYE_EXAM, EYE_EXAM_THERE = uuid.uuid4(), uuid.uuid4()
DOCTOR = CurrentUser(id=uuid.uuid4(), organization_id=CLINIC_A, roles=frozenset({"MD"}),
                     facility_ids=frozenset({HERE}), display_name="Dev MD")


def gap(code: str, *, status: str = "overdue", evidence: Sequence[UUID] = (),
        population: Sequence[UUID] = (DIABETES,), kind: str = "Procedure"
        ) -> db_care_gaps.CareGap:
    return db_care_gaps.CareGap(
        rule_code=code, rule_name=code, status=status, status_reason="why",
        last_done=date(2026, 1, 2) if evidence else None, next_due=None,
        evidence=tuple(db_care_gaps.RecordRef(kind, e) for e in evidence),
        population_evidence=tuple(db_care_gaps.RecordRef("Condition", p) for p in population),
        source_text="source", source_citation="citation", review_status="draft")


@pytest.fixture
def chart(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The gaps the function returns, the records made at THERE, and whether the patient has a
    visit at THERE; the chart check passes."""
    state: dict[str, Any] = {"gaps": [], "there": {DIABETES_THERE, EYE_EXAM_THERE},
                             "visit_there": False, "asked": []}

    async def care_gaps(db: Any, patient_id: UUID) -> list[db_care_gaps.CareGap]:
        assert patient_id == PATIENT
        return list(state["gaps"])

    async def records_outside(db: Any, ids: Sequence[UUID], facilities: Sequence[UUID]
                              ) -> set[UUID]:
        state["asked"].append(set(facilities))
        return {i for i in ids if i in state["there"] and THERE not in facilities}

    async def visit_elsewhere(db: Any, patient_id: UUID, facilities: Sequence[UUID]) -> bool:
        return bool(state["visit_there"]) and THERE not in facilities

    async def chart_ok(db: Any, user: CurrentUser, patient_id: UUID) -> None:
        return None

    monkeypatch.setattr(db_care_gaps, "care_gaps", care_gaps)
    monkeypatch.setattr(care_gap_repository, "records_outside", records_outside)
    monkeypatch.setattr(care_gap_repository, "visit_elsewhere", visit_elsewhere)
    monkeypatch.setattr(core_access, "ensure_chart_access", chart_ok)
    return state


async def test_a_gap_resting_on_records_at_the_users_facilities_is_shown(
        chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,))]
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert [g["ruleId"] for g in listed["gaps"]] == ["diabetes-eye-exam"]
    assert listed["partial"] is False
    assert chart["asked"] == [{HERE}]


@pytest.mark.parametrize("evidence,population", [
    ((EYE_EXAM_THERE,), (DIABETES,)),          # the exam was done on a visit at THERE
    ((EYE_EXAM,), (DIABETES_THERE,)),          # the diagnosis was made on a visit at THERE
])
async def test_a_gap_citing_a_record_from_another_facility_is_left_out(
        chart: dict[str, Any], evidence: tuple[UUID, ...], population: tuple[UUID, ...]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=evidence, population=population),
                     gap("diabetes-foot-exam", evidence=(EYE_EXAM,))]
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert [g["ruleId"] for g in listed["gaps"]] == ["diabetes-foot-exam"]
    assert listed["partial"] is True
    cited = {r["resourceId"] for g in listed["gaps"]
             for r in (*g["evidence"], *g["populationEvidence"])}
    assert not cited & {str(DIABETES_THERE), str(EYE_EXAM_THERE)}


async def test_a_user_at_both_facilities_sees_the_gap(chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM_THERE,),
                         population=(DIABETES_THERE,))]
    both = CurrentUser(id=DOCTOR.id, organization_id=CLINIC_A, roles=frozenset({"MD"}),
                       facility_ids=frozenset({HERE, THERE}), display_name="Dev MD")
    listed = await care_gap_reader.list_care_gaps(None, both, PATIENT)  # type: ignore[arg-type]
    assert [g["ruleId"] for g in listed["gaps"]] == ["diabetes-eye-exam"]
    assert listed["partial"] is False


async def test_a_user_with_no_facility_sees_no_visit_record(chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM_THERE,))]
    nowhere = CurrentUser(id=DOCTOR.id, organization_id=CLINIC_A, roles=frozenset({"MD"}),
                          facility_ids=frozenset(), display_name="Dev MD")
    listed = await care_gap_reader.list_care_gaps(None, nowhere, PATIENT)  # type: ignore[arg-type]
    assert listed["gaps"] == [] and listed["partial"] is True


@pytest.mark.parametrize("visit_there,shown", [(False, True), (True, False)])
async def test_a_gap_that_counts_visits_is_shown_only_without_a_visit_elsewhere(
        chart: dict[str, Any], visit_there: bool, shown: bool) -> None:
    chart["gaps"] = [gap("diabetes-blood-pressure", status="due")]
    chart["visit_there"] = visit_there
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert bool(listed["gaps"]) is shown and listed["partial"] is (not shown)


@pytest.mark.parametrize("visit_there,shown", [(False, True), (True, False)])
async def test_an_unknown_gap_is_shown_only_without_a_visit_elsewhere(
        chart: dict[str, Any], visit_there: bool, shown: bool) -> None:
    """``unknown`` rests on a matching record with no readable date, which the function doesn't
    cite, so the gap can't say where that record was made."""
    chart["gaps"] = [gap("diabetes-eye-exam", status="unknown"),
                     gap("diabetes-foot-exam", evidence=(EYE_EXAM,))]
    chart["visit_there"] = visit_there
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert [g["ruleId"] for g in listed["gaps"]] == (
        ["diabetes-foot-exam", "diabetes-eye-exam"] if shown else ["diabetes-foot-exam"])
    assert listed["partial"] is (not shown)


async def test_a_record_type_the_reader_does_not_know_is_never_shown(
        chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,), kind="DiagnosticReport")]
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert listed["gaps"] == [] and listed["partial"] is True


async def test_the_workspace_count_is_the_same_list(chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM_THERE,)),
                     gap("diabetes-foot-exam", evidence=(EYE_EXAM,)),
                     gap("influenza-vaccine", status="met", evidence=(EYE_EXAM,),
                         population=(), kind="Immunization")]
    assert await care_gap_reader.open_gap_count(None, DOCTOR, PATIENT) == 1  # type: ignore[arg-type]
    assert await workspace_api._care_gaps(None, DOCTOR, PATIENT) == 1  # type: ignore[arg-type]
