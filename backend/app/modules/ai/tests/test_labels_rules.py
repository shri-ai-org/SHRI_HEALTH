"""The rules' results are filtered on every record they rest on before a line is built
(labels.py, api._unlabelled_gaps and _unlabelled_alerts). Database-free: the gate is a fake."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai import api, rule_lines
from app.modules.ai.labels import SensitivityGate
from app.modules.ai.schemas import SourceRef

SOURCE = {"text": "A guideline.", "citation": "Public domain, 2026."}


class _Gate:
    def __init__(self, hidden: set[UUID]) -> None:
        self.hidden = hidden

    async def labelled(self, db: AsyncSession, refs: Iterable[SourceRef]
                       ) -> set[tuple[str, UUID]]:
        return {(r.resource_type, r.resource_id) for r in refs if r.resource_id in self.hidden}


def _gap(rule: str, evidence: UUID, population: UUID) -> dict[str, Any]:
    return {"ruleId": rule, "title": rule, "status": "due", "statusReason": "Due.",
            "evidence": [{"resourceType": "Observation", "resourceId": str(evidence)}],
            "populationEvidence": [{"resourceType": "Condition", "resourceId": str(population)}],
            "source": SOURCE, "reviewStatus": "to-be-reviewed-by-a-clinician"}


async def test_a_gap_resting_on_a_labelled_record_is_left_out(
        monkeypatch: pytest.MonkeyPatch) -> None:
    labelled_population = uuid4()
    monkeypatch.setattr(api, "_GATE", _Gate({labelled_population}))
    found = rule_lines.shape(rule_lines.CareGapList, {
        "patientId": str(uuid4()), "evaluatedAt": datetime.now(UTC).isoformat(),
        "partial": False,
        "gaps": [_gap("kept", uuid4(), uuid4()), _gap("gone", uuid4(), labelled_population)]})
    kept = await api._unlabelled_gaps(cast(AsyncSession, None), found)
    assert [g.rule_id for g in kept.gaps] == ["kept"] and kept.partial


async def test_an_alert_or_a_run_that_read_a_labelled_record_is_left_out(
        monkeypatch: pytest.MonkeyPatch) -> None:
    labelled_lab = uuid4()
    monkeypatch.setattr(api, "_GATE", _Gate({labelled_lab}))
    found = rule_lines.shape(rule_lines.MedicationRuleAlertList, {
        "patientId": str(uuid4()), "evaluatedAt": datetime.now(UTC).isoformat(),
        "partial": False,
        "alerts": [{"ruleId": "a", "kind": "renal-function", "severity": "warning",
                    "message": "Review.", "medicationId": str(uuid4()),
                    "observationId": str(labelled_lab), "source": SOURCE}],
        "evaluated": [
            {"ruleId": "a", "fired": True, "inputs": [
                {"resourceType": "Observation", "resourceId": str(labelled_lab)}]},
            {"ruleId": "b", "fired": False, "inputs": [
                {"resourceType": "Observation", "resourceId": str(uuid4())}]}]})
    kept = await api._unlabelled_alerts(cast(AsyncSession, None), found)
    assert kept.alerts == () and kept.partial
    assert [e.rule_id for e in kept.evaluated or ()] == ["b"]


async def test_an_alert_goes_with_its_run_when_the_run_read_a_labelled_record(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The alert names only the newest eGFR; the earlier one it compared is labelled."""
    earlier = uuid4()
    monkeypatch.setattr(api, "_GATE", _Gate({earlier}))
    newest = uuid4()
    found = rule_lines.shape(rule_lines.MedicationRuleAlertList, {
        "patientId": str(uuid4()), "evaluatedAt": datetime.now(UTC).isoformat(),
        "partial": False,
        "alerts": [{"ruleId": "acei-arb-egfr-fall", "kind": "renal-function",
                    "severity": "warning", "message": "Review.", "medicationId": str(uuid4()),
                    "observationId": str(newest), "source": SOURCE}],
        "evaluated": [{"ruleId": "acei-arb-egfr-fall", "fired": True, "inputs": [
            {"resourceType": "Observation", "resourceId": str(newest)},
            {"resourceType": "Observation", "resourceId": str(earlier)}]}]})
    kept = await api._unlabelled_alerts(cast(AsyncSession, None), found)
    assert kept.alerts == () and kept.evaluated == () and kept.partial


def test_no_rule_applies_is_never_said_when_rules_were_left_out() -> None:
    patient = uuid4()
    lines = rule_lines.care_gap_lines({
        "patientId": str(patient), "evaluatedAt": datetime.now(UTC).isoformat(),
        "partial": True, "gaps": []}, patient)
    assert lines.lines == ()
    assert lines.unavailable


async def test_a_therapy_plan_is_never_given_to_the_ai() -> None:
    """D142: the gate has no rule for CarePlan yet, so every one counts as labelled. A reader
    that adds therapy plans must add their label query to labels.py and change this test."""
    plan = uuid4()
    hidden = await SensitivityGate().labelled(
        cast(AsyncSession, None), [SourceRef(resource_type="CarePlan", resource_id=plan)])
    assert hidden == {("CarePlan", plan)}
