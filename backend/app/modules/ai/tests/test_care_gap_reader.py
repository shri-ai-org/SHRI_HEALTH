"""care_gap_reader's one list (``visible_gaps``), with the care-gap function and the chart check
replaced (D138): the chart check comes first and a chart the user may not open gives nothing;
once it passes, every gap the user's permissions can read is listed, whatever records it rests
on; the workspace's count is the same list's. Synthetic IDs only."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

import pytest

from app.core import access as core_access
from app.core.deps import CLINIC_A, CurrentUser
from app.core.errors import Forbidden
from app.db import care_gaps as db_care_gaps
from app.modules.ai import care_gap_reader
from app.modules.encounters import workspace_api

PATIENT = uuid.uuid4()
DIABETES, EYE_EXAM, FLU_SHOT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
FACILITIES = frozenset({uuid.uuid4()})
DOCTOR = CurrentUser(id=uuid.uuid4(), organization_id=CLINIC_A, roles=frozenset({"MD"}),
                     facility_ids=FACILITIES, display_name="Dev MD")


@dataclass(frozen=True)
class _NoResults(CurrentUser):
    """A clinician who may not read results."""
    def can(self, permission: str) -> bool:
        return permission != "results:read" and super().can(permission)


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
    """The gaps the function returns, and what the chart check does (``None``: it passes)."""
    state: dict[str, Any] = {"gaps": [], "refuse": None, "calls": []}

    async def care_gaps(db: Any, patient_id: UUID, *, user: CurrentUser
                        ) -> list[db_care_gaps.CareGap]:
        state["calls"].append("gaps")
        assert patient_id == PATIENT
        state["asker"] = user                           # the sensitivity labels are per asker
        return list(state["gaps"])

    async def ensure(db: Any, user: CurrentUser, patient_id: UUID) -> None:
        state["calls"].append("chart")
        if state["refuse"] is not None:
            raise state["refuse"]

    monkeypatch.setattr(db_care_gaps, "care_gaps", care_gaps)
    monkeypatch.setattr(core_access, "ensure_chart_access", ensure)
    return state


async def test_every_readable_gap_is_listed_whatever_records_it_rests_on(
        chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,)),
                     gap("diabetes-blood-pressure", status="due", kind="Observation"),
                     gap("diabetes-foot-exam", status="unknown"),
                     gap("influenza-vaccine", evidence=(FLU_SHOT,), population=(),
                         kind="Immunization")]
    listed = await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert {g["ruleId"] for g in listed["gaps"]} == {
        "diabetes-eye-exam", "diabetes-blood-pressure", "diabetes-foot-exam",
        "influenza-vaccine"}
    assert listed["partial"] is False
    assert chart["calls"] == ["chart", "gaps"]          # the chart check first
    assert chart["asker"] is DOCTOR


async def test_a_chart_the_user_may_not_open_gives_nothing(chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,))]
    chart["refuse"] = Forbidden("restricted", code="break-glass-required")
    with pytest.raises(Forbidden):
        await care_gap_reader.list_care_gaps(None, DOCTOR, PATIENT)  # type: ignore[arg-type]
    assert chart["calls"] == ["chart"]                  # the gaps were never read


async def test_rules_whose_records_the_user_may_not_read_are_left_out(
        chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,)),
                     gap("influenza-vaccine", evidence=(FLU_SHOT,), population=(),
                         kind="Immunization")]
    no_results = _NoResults(id=DOCTOR.id, organization_id=CLINIC_A, roles=frozenset({"MD"}),
                            facility_ids=FACILITIES, display_name="Dev MD")
    listed = await care_gap_reader.list_care_gaps(
        None, no_results, PATIENT)  # type: ignore[arg-type]
    assert [g["ruleId"] for g in listed["gaps"]] == ["influenza-vaccine"]
    assert listed["partial"] is True


async def test_the_workspace_count_is_the_same_list(chart: dict[str, Any]) -> None:
    chart["gaps"] = [gap("diabetes-eye-exam", evidence=(EYE_EXAM,)),
                     gap("diabetes-foot-exam", status="due", evidence=(EYE_EXAM,)),
                     gap("influenza-vaccine", status="met", evidence=(FLU_SHOT,),
                         population=(), kind="Immunization")]
    assert await care_gap_reader.open_gap_count(None, DOCTOR, PATIENT) == 2  # type: ignore[arg-type]
    assert await workspace_api._care_gaps(None, DOCTOR, PATIENT) == 2  # type: ignore[arg-type]
