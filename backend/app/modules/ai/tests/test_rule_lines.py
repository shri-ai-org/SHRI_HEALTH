"""The fixed rules' results as the Copilot's lines (rule_lines.py; D99, D127). Fixtures are
synthetic and shaped exactly like listCareGaps (history.yaml CareGapList, #493) and
listMedicationAlerts (medications.yaml MedicationRuleAlertList, #492), following Robert
Miller's story in Anand's seed (#502): eye exam last September 2024, foot exam November 2023, no
2026-27 influenza dose, urine ACR not since June 2025, HbA1c up to date, eGFR 78-86 (so
``metformin-egfr`` does not fire). IDs are random; no real data."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.core.errors import Forbidden
from app.modules.ai import chart_answers, rule_lines
from app.modules.ai.chart_answers import RuleLines
from app.modules.ai.schemas import SourceRef
from app.modules.ai.summary import ChartLine, SummaryChart

PATIENT = uuid.uuid4()
DIABETES = uuid.uuid4()
EYE = uuid.uuid4()
FOOT = uuid.uuid4()
ACR = uuid.uuid4()
HBA1C = uuid.uuid4()
METFORMIN = uuid.uuid4()
EGFR = uuid.uuid4()
LISINOPRIL = uuid.uuid4()
POTASSIUM = uuid.uuid4()
NIDDK = {"text": "NIH (NIDDK)", "citation": "Diabetic eye disease, NIDDK"}
UNREVIEWED = "to-be-reviewed-by-a-clinician"


def _ref(kind: str, rid: uuid.UUID) -> dict[str, str]:
    return {"resourceType": kind, "resourceId": str(rid)}


def _gap(rule: str, title: str, status: str, reason: str, *, last: str | None = None,
         due: str | None = None, evidence: list[dict[str, str]] | None = None,
         population: list[dict[str, str]] | None = None) -> dict[str, Any]:
    gap: dict[str, Any] = {
        "ruleId": rule, "title": title, "status": status, "statusReason": reason,
        "evidence": evidence or [], "populationEvidence": population or [],
        "source": NIDDK, "reviewStatus": UNREVIEWED}
    if last:
        gap["lastDoneDate"] = last
    if due:
        gap["nextDueDate"] = due
    return gap


def robert_care_gaps(partial: bool = False) -> dict[str, Any]:
    """listCareGaps for Robert Miller on 5 December 2026: overdue first, then met."""
    dm = [_ref("Condition", DIABETES)]
    return {
        "patientId": str(PATIENT), "evaluatedAt": "2026-12-05T16:00:00Z", "partial": partial,
        "gaps": [
            _gap("diabetes-foot-exam", "Foot exam for type 2 diabetes", "overdue",
                 "Last diabetic foot exam more than 12 months ago.", last="2023-11-14",
                 due="2024-11-14", evidence=[_ref("Procedure", FOOT)], population=dm),
            _gap("diabetes-eye-exam", "Eye (retinal) exam for type 2 diabetes", "overdue",
                 "Last diabetic eye exam more than 12 months ago.", last="2024-09-18",
                 due="2025-09-18", evidence=[_ref("Observation", EYE)], population=dm),
            _gap("diabetes-urine-acr", "Urine albumin-to-creatinine ratio for type 2 diabetes",
                 "overdue", "Last urine ACR more than 12 months ago.", last="2025-06-10",
                 due="2026-06-10", evidence=[_ref("Observation", ACR)], population=dm),
            _gap("influenza-vaccine", "Influenza vaccine every year", "overdue",
                 "No influenza vaccine recorded for the 2026-27 season."),
            _gap("diabetes-hba1c", "HbA1c for type 2 diabetes", "met",
                 "HbA1c within the last 6 months.", last="2026-10-02", due="2027-04-02",
                 evidence=[_ref("Observation", HBA1C)], population=dm),
        ]}


def robert_medication_alerts() -> dict[str, Any]:
    """listMedicationAlerts for Robert Miller: eGFR 78-86, so no rule fires."""
    return {"patientId": str(PATIENT), "evaluatedAt": "2026-12-05T16:00:00Z", "partial": False,
            "alerts": []}


def metformin_alert_list() -> dict[str, Any]:
    """A synthetic patient whose rules do fire (the contract's own example, plus potassium)."""
    fda = {"text": "FDA label",
           "citation": "Metformin hydrochloride label, Dosage and Administration"}
    return {"patientId": str(PATIENT), "evaluatedAt": "2026-12-05T16:00:00Z", "partial": False,
            "alerts": [
                {"ruleId": "metformin-egfr", "kind": "renal-function", "severity": "warning",
                 "message": "Metformin with eGFR 42 mL/min/1.73m2 (below 45); review the dose.",
                 "medicationId": str(METFORMIN), "observationId": str(EGFR), "source": fda},
                {"ruleId": "acei-arb-potassium", "kind": "lab-monitoring", "severity": "info",
                 "message": "Lisinopril with no potassium result on the chart",
                 "medicationId": str(LISINOPRIL), "source": fda}]}


def _user(*roles: str) -> CurrentUser:
    return CurrentUser(id=uuid.uuid4(), organization_id=uuid.uuid4(), roles=frozenset(roles))


class _Source:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result, self.error, self.calls = result, error, 0

    async def __call__(self, db: Any, user: CurrentUser, patient_id: uuid.UUID) -> Any:
        self.calls += 1
        assert patient_id == PATIENT
        if self.error is not None:
            raise self.error
        return self.result


# --------------------------------------------------------------------------- care gaps
def test_each_care_gap_that_fires_is_one_cited_line_and_met_adds_none() -> None:
    rules = rule_lines.care_gap_lines(robert_care_gaps(), PATIENT)
    assert rules.rule_ids == ("diabetes-foot-exam", "diabetes-eye-exam", "diabetes-urine-acr",
                              "influenza-vaccine")
    assert [line.source for line in rules.lines] == [
        SourceRef("Procedure", FOOT), SourceRef("Observation", EYE),
        SourceRef("Observation", ACR), SourceRef("Patient", PATIENT)]
    assert rules.lines[1].text == (
        "Rule diabetes-eye-exam (Eye (retinal) exam for type 2 diabetes): overdue. Last "
        "diabetic eye exam more than 12 months ago. Last done 2024-09-18; next due 2025-09-18. "
        "Source: NIH (NIDDK), Diabetic eye disease, NIDDK. Rule not yet reviewed by a "
        "clinician.")
    assert rules.lines[1].label == "Care-gap rule: Eye (retinal) exam for type 2 diabetes"
    # Never done: no dates are claimed, only the rule's own reason.
    assert rules.lines[3].text == (
        "Rule influenza-vaccine (Influenza vaccine every year): overdue. No influenza vaccine "
        "recorded for the 2026-27 season. Source: NIH (NIDDK), Diabetic eye disease, NIDDK. "
        "Rule not yet reviewed by a clinician.")
    assert all(line.text.startswith("Rule ") for line in rules.lines)
    assert not any("diabetes-hba1c" in line.text for line in rules.lines)
    assert rules.unavailable == ()


def test_a_gap_never_done_cites_the_record_that_makes_the_rule_apply() -> None:
    body = robert_care_gaps()
    body["gaps"] = [_gap("diabetes-lipids", "Lipid panel for type 2 diabetes", "overdue",
                         "No lipid panel on the chart.", population=[_ref("Condition", DIABETES)])]
    rules = rule_lines.care_gap_lines(body, PATIENT)
    assert [line.source for line in rules.lines] == [SourceRef("Condition", DIABETES)]


def test_care_gaps_all_met_is_one_checked_line_citing_the_newest_record() -> None:
    body = robert_care_gaps()
    dm = [_ref("Condition", DIABETES)]
    body["gaps"] = [
        _gap("diabetes-hba1c", "HbA1c for type 2 diabetes", "met",
             "HbA1c within the last 6 months.", last="2026-10-02", due="2027-04-02",
             evidence=[_ref("Observation", HBA1C)], population=dm),
        _gap("diabetes-eye-exam", "Eye (retinal) exam for type 2 diabetes", "met",
             "Diabetic eye exam within the last 12 months.", last="2026-03-11",
             due="2027-03-11", evidence=[_ref("Observation", EYE)], population=dm)]
    rules = rule_lines.care_gap_lines(body, PATIENT)
    assert rules.rule_ids == (None,)
    assert rules.unavailable == ()
    (line,) = rules.lines
    assert line.text == (
        "Checked: no care gaps found by diabetes-hba1c, diabetes-eye-exam, using each rule's "
        "records (diabetes-hba1c last done 2026-10-02; diabetes-eye-exam last done "
        "2026-03-11), as of 2026-10-02.")
    assert line.source == SourceRef("Observation", HBA1C)
    assert line.label == "Care-gap rules checked"


def test_one_met_rule_carries_its_rule_id_and_no_dates_falls_back_to_the_run() -> None:
    body = robert_care_gaps()
    body["gaps"] = [_gap("colorectal-cancer-screening", "Colorectal cancer screening",
                         "met", "Screening on record.")]
    rules = rule_lines.care_gap_lines(body, PATIENT)
    assert rules.rule_ids == ("colorectal-cancer-screening",)
    assert rules.lines[0].text == (
        "Checked: no care gaps found by colorectal-cancer-screening, using each rule's records "
        "(colorectal-cancer-screening with no date given), as of 2026-12-05 (when the rules "
        "ran).")
    assert rules.lines[0].source == SourceRef("Patient", PATIENT)


def test_no_care_gap_rule_applying_is_one_checked_line_citing_the_patient() -> None:
    body = robert_care_gaps()
    body["gaps"] = []
    rules = rule_lines.care_gap_lines(body, PATIENT)
    assert rules == RuleLines(lines=(ChartLine(
        "Checked: no care-gap rule applies to this patient, as of 2026-12-05 (when the rules "
        "ran).", SourceRef("Patient", PATIENT), "Care-gap rules checked"),), rule_ids=(None,),
        due=(None,))


def test_partial_care_gaps_name_the_rules_left_out() -> None:
    rules = rule_lines.care_gap_lines(robert_care_gaps(partial=True), PATIENT)
    assert len(rules.lines) == 4
    assert rules.unavailable == (
        "some care-gap rules (their records are not readable by this user)",)


def test_results_for_another_patient_are_refused() -> None:
    with pytest.raises(ValueError):
        rule_lines.care_gap_lines(robert_care_gaps(), uuid.uuid4())
    with pytest.raises(ValueError):
        rule_lines.medication_alert_lines(robert_medication_alerts(), uuid.uuid4())


def test_a_body_that_does_not_match_the_contract_is_refused() -> None:
    body = robert_care_gaps()
    body["gaps"][0]["status"] = "maybe"
    with pytest.raises(ValueError):
        rule_lines.care_gap_lines(body, PATIENT)


def test_the_owning_modules_response_model_is_read_by_its_json_names() -> None:
    model = rule_lines.CareGapList.model_validate(robert_care_gaps())
    assert rule_lines.care_gap_lines(model, PATIENT) == rule_lines.care_gap_lines(
        robert_care_gaps(), PATIENT)


# ---------------------------------------------------------------------- medication rules
def test_ran_and_nothing_fired_for_robert_is_one_checked_line_never_silence() -> None:
    """metformin-egfr doesn't fire (eGFR 78-86): one "Checked:" line, citing the patient, since
    the response (before #550) names neither the rules run nor the records read."""
    rules = rule_lines.medication_alert_lines(robert_medication_alerts(), PATIENT)
    assert rules.rule_ids == (None,)
    assert rules.unavailable == ()
    (line,) = rules.lines
    assert line.text == (
        "Checked: no concerns found by the medication rules, as of 2026-12-05 (when they ran). "
        "The result does not name the records they read.")
    assert line.source == SourceRef("Patient", PATIENT)
    assert line.label == "Medication rules checked"
    assert not line.text.startswith("Rule ")


def test_the_wirings_rule_list_names_the_rules_while_the_response_does_not() -> None:
    rules = rule_lines.medication_alert_lines(robert_medication_alerts(), PATIENT,
                                              ("metformin-egfr", "acei-arb-potassium"))
    assert rules.lines[0].text.startswith(
        "Checked: no concerns found by the medication rules (metformin-egfr, "
        "acei-arb-potassium), as of 2026-12-05 (when they ran).")


def test_a_partial_list_that_cannot_show_a_rule_ran_gets_no_checked_line() -> None:
    body = robert_medication_alerts() | {"partial": True}
    assert rule_lines.medication_alert_lines(body, PATIENT, ("metformin-egfr",)) == RuleLines(
        unavailable=("some medication rules (their results are not readable by this user)",))
    body["evaluated"] = []
    assert rule_lines.medication_alert_lines(body, PATIENT).lines == ()


def test_with_550s_evaluated_the_checked_line_names_rules_and_records_and_cites_the_newest(
        ) -> None:
    """#550's noneFired example, shape for shape."""
    fda = {"text": "FDA label", "citation": "Metformin hydrochloride label"}
    body = robert_medication_alerts() | {"evaluated": [
        {"ruleId": "metformin-egfr", "fired": False, "source": fda, "inputs": [
            {"resourceType": "MedicationRequest", "resourceId": str(METFORMIN),
             "effectiveDate": "2026-09-15"},
            {"resourceType": "Observation", "resourceId": str(EGFR),
             "effectiveDate": "2026-11-24"}]},
        {"ruleId": "acei-arb-potassium", "fired": False, "inputs": []}]}
    rules = rule_lines.medication_alert_lines(body, PATIENT, ("ignored-once-named",))
    assert rules.rule_ids == (None,)
    (line,) = rules.lines
    assert line.text == (
        "Checked: no concerns found by metformin-egfr, acei-arb-potassium, using their records "
        "(metformin-egfr: MedicationRequest 2026-09-15, Observation 2026-11-24; "
        "acei-arb-potassium: nothing it applies to), as of 2026-11-24.")
    assert line.source == SourceRef("Observation", EGFR)


def test_with_550s_evaluated_empty_no_rule_applies() -> None:
    body = robert_medication_alerts() | {"evaluated": []}
    (line,) = rule_lines.medication_alert_lines(body, PATIENT).lines
    assert line.text == ("Checked: no medication rule applies to this patient's active "
                         "medications, as of 2026-12-05 (when the rules ran).")
    assert line.source == SourceRef("Patient", PATIENT)


def test_each_medication_alert_is_one_line_citing_its_result_or_its_medication() -> None:
    rules = rule_lines.medication_alert_lines(metformin_alert_list(), PATIENT)
    assert rules.rule_ids == ("metformin-egfr", "acei-arb-potassium")
    assert [line.source for line in rules.lines] == [
        SourceRef("Observation", EGFR), SourceRef("MedicationRequest", LISINOPRIL)]
    assert rules.lines[0].text == (
        "Rule metformin-egfr (renal-function, severity warning): Metformin with eGFR 42 "
        "mL/min/1.73m2 (below 45); review the dose. Source: FDA label, Metformin "
        "hydrochloride label, Dosage and Administration.")
    assert rules.lines[1].text.startswith(
        "Rule acei-arb-potassium (lab-monitoring, severity info): Lisinopril with no potassium "
        "result on the chart. Source:")
    assert rules.lines[0].label == "Medication rule: metformin-egfr"


# ------------------------------------------------------------------------------ the reader
async def test_care_gaps_reads_only_the_care_gaps() -> None:
    gaps, meds = _Source(robert_care_gaps()), _Source(robert_medication_alerts())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user("MD"), PATIENT, "care-gaps")  # type: ignore[arg-type]
    assert (gaps.calls, meds.calls) == (1, 0)
    assert len(rules.lines) == len(rules.rule_ids) == 4
    assert rules.unavailable == ()


async def test_medication_concerns_reads_only_the_medication_rules() -> None:
    gaps, meds = _Source(robert_care_gaps()), _Source(metformin_alert_list())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user("MD"), PATIENT, "medication-concerns")  # type: ignore[arg-type]
    assert (gaps.calls, meds.calls) == (0, 1)
    assert rules.rule_ids == ("metformin-egfr", "acei-arb-potassium")


@pytest.mark.parametrize("intent", ["investigations", "follow-up-plan"])
async def test_investigations_and_follow_up_read_both_kinds(intent: str) -> None:
    gaps, meds = _Source(robert_care_gaps()), _Source(metformin_alert_list())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user("MD"), PATIENT, intent)  # type: ignore[arg-type]
    assert (gaps.calls, meds.calls) == (1, 1)
    assert rules.rule_ids == ("diabetes-foot-exam", "diabetes-eye-exam", "diabetes-urine-acr",
                              "influenza-vaccine", "metformin-egfr", "acei-arb-potassium")
    assert len(rules.lines) == 6


async def test_until_a_backend_exists_the_kind_is_not_available_yet_never_empty() -> None:
    read = rule_lines.reader()
    rules = await read(None, _user("MD"), PATIENT, "follow-up-plan")  # type: ignore[arg-type]
    assert rules == RuleLines(unavailable=("care-gap results (not available yet)",
                                           "medication rule results (not available yet)"))


async def test_a_role_without_the_operations_permission_is_never_read() -> None:
    gaps, meds = _Source(robert_care_gaps()), _Source(metformin_alert_list())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user(), PATIENT, "investigations")  # type: ignore[arg-type]
    assert (gaps.calls, meds.calls) == (0, 0)
    assert rules == RuleLines(unavailable=(
        "care-gap results (not readable by this role)",
        "medication rule results (not readable by this role)"))


async def test_a_source_that_refuses_is_not_available_and_the_other_kind_still_answers() -> None:
    gaps = _Source(error=Forbidden(code="break-glass-required"))
    meds = _Source(metformin_alert_list())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user("MD"), PATIENT, "follow-up-plan")  # type: ignore[arg-type]
    assert rules.unavailable == ("care-gap results (not available)",)
    assert rules.rule_ids == ("metformin-egfr", "acei-arb-potassium")


async def test_a_refused_medication_source_is_named_and_adds_no_line() -> None:
    gaps = _Source(robert_care_gaps())
    meds = _Source(error=Forbidden())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    rules = await read(None, _user("MD"), PATIENT, "medication-concerns")  # type: ignore[arg-type]
    assert rules == RuleLines(unavailable=("medication rule results (not available)",))


async def test_robert_medication_concerns_read_as_checked_not_unavailable() -> None:
    read = rule_lines.reader(medication_alerts=_Source(robert_medication_alerts()))
    rules = await read(None, _user("MD"), PATIENT, "medication-concerns")  # type: ignore[arg-type]
    assert rules.unavailable == ()
    assert [line.text.split(":")[0] for line in rules.lines] == ["Checked"]


async def test_an_intent_without_rules_reads_nothing() -> None:
    gaps, meds = _Source(robert_care_gaps()), _Source(metformin_alert_list())
    read = rule_lines.reader(care_gaps=gaps, medication_alerts=meds)
    assert await read(None, _user("MD"), PATIENT, "history-summary") == RuleLines()  # type: ignore[arg-type]
    assert (gaps.calls, meds.calls) == (0, 0)


def test_every_rule_intent_reads_at_least_one_kind() -> None:
    assert set(rule_lines.KINDS) == set(chart_answers.RULE_INTENTS)


async def test_a_statement_explaining_a_rule_line_carries_its_rule_id() -> None:
    """End to end with chart_answers.keep: the line numbers follow the chart's own lines."""
    read = rule_lines.reader(care_gaps=_Source(robert_care_gaps()))
    rules = await read(None, _user("MD"), PATIENT, "care-gaps")  # type: ignore[arg-type]
    chart = SummaryChart(lines=rules.lines)
    kept = chart_answers.keep(
        {"statements": [{"text": "The eye exam is overdue.", "sources": ["S2"]}],
         "insufficientEvidence": False}, chart, rules.rule_ids)
    assert kept is not None
    assert kept.statements[0]["ruleId"] == "diabetes-eye-exam"
    assert kept.statements[0]["sources"] == [{
        "resourceType": "Observation", "resourceId": str(EYE),
        "label": "Care-gap rule: Eye (retinal) exam for type 2 diabetes"}]


# ------------------------------------------------- care_gap_reader's per-rule permissions
@dataclass(frozen=True)
class _Without(CurrentUser):
    missing: frozenset[str] = frozenset()

    def can(self, permission: str) -> bool:
        return permission not in self.missing and super().can(permission)


def _md_without(*missing: str) -> CurrentUser:
    return _Without(id=uuid.uuid4(), organization_id=uuid.uuid4(), roles=frozenset({"MD"}),
                    missing=frozenset(missing))


def test_every_platform_rule_names_the_permissions_of_its_records() -> None:
    from app.modules.ai import care_gap_reader as cg
    assert cg.RULE_KINDS, "the platform rules (#484)"
    for code, kinds in cg.RULE_KINDS.items():
        assert kinds and all(k in cg.KIND_PERMISSIONS for k in kinds), code
        assert cg.readable(_user("MD"), code), code


def test_a_rule_whose_records_the_asker_may_not_read_is_left_out() -> None:
    from app.modules.ai import care_gap_reader as cg
    no_results = _md_without("results:read")
    assert not cg.readable(no_results, "diabetes-urine-acr")     # lab
    assert not cg.readable(no_results, "diabetes-eye-exam")      # exam: results or procedures
    assert not cg.readable(no_results, "colorectal-cancer-screening")  # its lab alternative
    assert cg.readable(no_results, "influenza-vaccine")
    assert not cg.readable(_md_without("timeline:read"), "influenza-vaccine")
    assert not cg.readable(_md_without("vitals:read"), "diabetes-blood-pressure")
    assert not cg.readable(_user("MD"), "a-clinics-own-rule")      # unknown inputs: left out
