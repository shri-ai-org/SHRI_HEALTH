"""The follow-up plan's lines and its one draft, by fixed rules (follow_up_plan.py, D98, D127).
Synthetic data only."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from app.core.deps import CLINIC_A, FACILITY_A, CurrentUser

from .. import follow_up_plan as plan
from ..schemas import LabTrend, LabTrendPoint, SourceRef
from ..summary import ChartLine

VISIT = dt.date(2026, 12, 8)
APPOINTMENT, METFORMIN, A1C = uuid4(), uuid4(), uuid4()


def _user(*roles: str) -> CurrentUser:
    return CurrentUser(id=uuid4(), organization_id=CLINIC_A, roles=frozenset(roles),
                       facility_ids=frozenset({FACILITY_A}), display_name="Test User")


def _facts(*, booked: dt.date | None = dt.date(2027, 1, 12)) -> plan.PlanFacts:
    return plan.PlanFacts(
        visit_day=VISIT,
        appointments=(plan.Upcoming(APPOINTMENT, booked, "Follow-up", "Dr Test", "booked"),)
        if booked else (),
        supplies=(plan.Supply(METFORMIN, "metformin 500 MG", dt.date(2026, 9, 15), 90, 0),),
        lab=LabTrend(lab_code="4548-4", display="HbA1c", points=[LabTrendPoint(
            observation_id=A1C, effective_at=dt.datetime(2026, 9, 10, tzinfo=dt.UTC),
            value="8.1", unit="%", interpretation="H")]))


@dataclass
class _Chart:
    lines: tuple[ChartLine, ...]
    start: int
    kinds: tuple[tuple[str, dt.date, str], ...]
    rule_ids: tuple[str | None, ...]
    due: tuple[dt.date | None, ...]


def _chart(facts: plan.PlanFacts, gap_due: dt.date | None = dt.date(2026, 12, 20)) -> _Chart:
    gap = ChartLine("Rule diabetes-eye-exam (Diabetes eye exam): due.", SourceRef(
        "Patient", uuid4()), "Care-gap rule: Diabetes eye exam")
    added = plan.lines(facts)
    return _Chart((gap, *added.lines), 1, added.kinds, ("diabetes-eye-exam",), (gap_due,))


def _actions(facts: plan.PlanFacts, user: CurrentUser, encounter: UUID | None = None,
             **kw: dt.date | None) -> list[dict[str, Any]]:
    c = _chart(facts, **kw)
    return plan.actions(user=user, encounter_id=encounter or uuid4(),
                        visit_day=facts.visit_day, chart_lines=c.lines, plan_start=c.start,
                        kinds=c.kinds, rule_ids=c.rule_ids, rule_due=c.due)


def test_the_lines_cite_the_appointment_the_prescription_and_the_lab() -> None:
    added = plan.lines(_facts())
    texts = [line.text for line in added.lines]
    assert texts[0] == "Upcoming appointment: 2027-01-12, Follow-up, with Dr Test, booked"
    assert texts[1] == ("Prescription supply: metformin 500 MG: 90 days' supply with no refills, "
                        "prescribed 2026-09-15; the supply runs out about 2026-12-14")
    assert texts[2] == "Lab value: HbA1c 8.1 % on 2026-09-10 (H)"
    assert [line.source.resource_type for line in added.lines] == [
        "Appointment", "MedicationRequest", "Observation"]


def test_the_draft_follows_the_booked_revisit_and_lists_what_to_check() -> None:
    [action] = _actions(_facts(), _user("MD"))
    assert action["kind"] == "follow-up" and action["followUpWeeks"] == 5
    assert action["canCreateDraft"] is True
    assert action["text"] == (
        "Follow-up visit in 5 weeks, matching the revisit already booked for 2027-01-12. "
        "To check at it: Diabetes eye exam; renewal of metformin 500 MG; HbA1c.")
    kinds = [s["resourceType"] for s in action["sources"]]
    assert kinds[0] == "Appointment" and "MedicationRequest" in kinds and "Observation" in kinds
    assert "ruleId" not in action


def test_without_a_booked_revisit_the_earliest_due_date_times_it() -> None:
    [action] = _actions(_facts(booked=None), _user("APP"))
    assert action["followUpWeeks"] == 1  # the supply runs out 2026-12-14, before the eye exam
    assert action["text"].startswith(
        "Follow-up visit in 1 week, matching the prescription supply")
    later = plan.PlanFacts(visit_day=VISIT, supplies=(
        plan.Supply(METFORMIN, "metformin", dt.date(2026, 10, 15), 90, 0),))
    [action] = _actions(later, _user("APP"))
    assert action["followUpWeeks"] == 2 and action["ruleId"] == "diabetes-eye-exam"


def test_rn_and_ma_see_the_draft_without_the_confirm_button() -> None:
    for role in ("RN", "MA"):
        [action] = _actions(_facts(), _user(role))
        assert action["canCreateDraft"] is False


def test_no_visit_no_draft() -> None:
    c = _chart(_facts())
    assert plan.actions(user=_user("MD"), encounter_id=None, visit_day=VISIT,
                        chart_lines=c.lines, plan_start=c.start, kinds=c.kinds,
                        rule_ids=c.rule_ids, rule_due=c.due) == []


def test_nothing_ahead_of_the_visit_no_draft() -> None:
    facts = plan.PlanFacts(visit_day=VISIT, supplies=(
        plan.Supply(METFORMIN, "metformin", dt.date(2026, 1, 1), 30, 0),))
    assert _actions(facts, _user("MD"), gap_due=None) == []
