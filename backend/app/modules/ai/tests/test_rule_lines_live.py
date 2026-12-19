"""The Copilot's fixed rules through the real API on the demo seed's clinic (D99, D127), for
both the chart question and the bubble's patient mode, read as the asker:

- medication rules in the medications service (listMedicationAlerts' function, #545): Robert
  Miller's eGFR (78-86) fires no rule, so the model gets one "Checked:" line naming the rules
  and the records they read (``evaluated``, #550, #562), never silence; an asker who may not read
  results gets no line for the metformin rule, only "not available" (the ACE/ARB rules, which
  read no result of his, still say "Checked:");
- care gaps through ``admin.care_gaps()`` (#484, care_gap_reader.py): Robert Miller's four
  gaps (eye exam, foot exam, influenza dose, urine ACR), each one cited line; an asker who may
  not read results gets only the rules whose records they may read, and "partial".

A local stand-in answers for the Claude API. Synthetic data only: Robert Miller is the demo
seed's fictional patient (Anand's seed)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.models import systems
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_seed import migrator_engine  # noqa: F401
from app.db.tests.test_seed_demo import RESET_AT
from app.db.tests.test_seed_results import _load as load_history_and_results

from .stub_claude_server import StubClaudeServer

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
Client = Callable[[str], TestClient]
ROBERT = sid(demo.PATIENT, 2)
#: A facility of the demo clinic none of Robert Miller's visits were at.
ELSEWHERE = uuid4()
NOTHING_SAID = json.dumps({"statements": [], "insufficientEvidence": True})
CHECKED = ("Checked: no concerns found by metformin-egfr, acei-arb-potassium, "
           "acei-arb-egfr-fall, using their records (metformin-egfr: MedicationRequest ")
NOT_RUN = "some medication rules (their results are not readable by this user)"
GAPS_LEFT_OUT = "some care-gap rules (their records are not readable by this user)"
ROBERT_GAPS = {"diabetes-eye-exam", "diabetes-foot-exam", "influenza-vaccine",
               "diabetes-urine-acr"}
_RULE_LINE = re.compile(r"^(S[0-9]+): Rule ([a-z0-9-]+) ")
#: Synthetic RxNorm rows (as the medications module's live tests load them): the seed's
#: metformin product (861007) with its ingredient (6809), so the metformin rule applies. The
#: test database holds no RxNorm release.
CONCEPTS = (("861007", "metFORMIN HCl 500 MG Oral Tablet", ("6809",)),
            ("6809", "metformin", ()))


@dataclass(frozen=True)
class _NoResults(CurrentUser):
    """A clinician who may not read results (no seeded role is one): the rules that need a
    result are not run."""
    def can(self, permission: str) -> bool:
        return permission != "results:read" and super().can(permission)


@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor, the same doctor without results:read, the same doctor working
    only at another facility of the clinic, and the dev administrator who turns the switches
    on."""
    def doctor(kind: type[CurrentUser], facility: UUID = FACILITY_A) -> CurrentUser:
        return kind(id=sid(demo.DEMO_USER, 3), organization_id=CLINIC_A,
                    roles=frozenset({"MD"}), facility_ids=frozenset({facility}),
                    display_name="Rowan318 Halvorsen64")
    return {"doctor": doctor(CurrentUser), "no-results": doctor(_NoResults),
            "elsewhere": doctor(CurrentUser, ELSEWHERE), "adm": DEV_USERS["adm"]}


@pytest.fixture
def seeded(migrator_engine: Engine,  # noqa: F811
           monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo seed (idempotent), at the seed tests' own reset time, Robert Miller's history and
    results (his conditions, medications, exams and labs; idempotent, as the reset loads them),
    and the metformin rows."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)
        system = db.execute(text("SELECT id FROM admin.code_system WHERE uri = :u"),
                            {"u": systems.RXNORM}).scalar_one()
        for code, display, ingredients in CONCEPTS:
            concept = db.execute(text(
                "INSERT INTO admin.concept (id, code_system_id, code, display, is_active) "
                "VALUES (gen_random_uuid(), :s, :c, :d, true) ON CONFLICT (code_system_id, code) "
                "DO UPDATE SET is_active = true RETURNING id"),
                {"s": system, "c": code, "d": display}).scalar_one()
            for value in ingredients:
                db.execute(text(
                    "INSERT INTO admin.concept_property (id, concept_id, property, value) "
                    "VALUES (gen_random_uuid(), :c, 'ingredient', :v) ON CONFLICT DO NOTHING"),
                    {"c": concept, "v": value})
    load_history_and_results()


@pytest.fixture(autouse=True)
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo clinic's AI on as on a demo server (D118: a feature never set is on), so the
    tests write no settings row that would outlive them on the shared demo clinic."""
    monkeypatch.setenv("SHRI_AI_ON_BY_DEFAULT", "true")


def _ask(client: Client, user: str, path: str, answers: str, body: dict[str, Any]
         ) -> dict[str, Any]:
    made = client(user).post(path, json=body)
    assert made.status_code == 202 and made.json()["status"] == "succeeded", made.text
    got = client(user).get(f"{answers}/{made.json()['result']['id']}")
    assert got.status_code == 200, got.text
    answer: dict[str, Any] = got.json()
    return answer


def _chart_question(client: Client, user: str = "doctor",
                    intent: str = "medication-concerns") -> dict[str, Any]:
    return _ask(client, user, f"{API}/ai/chart-questions", f"{API}/ai/chart-answers", {
        "question": "Are there any concerns?", "intent": intent, "pageType": "chart",
        "patientId": str(ROBERT)})


def _rule_lines(chart: str) -> dict[str, str]:
    """The rule lines sent: rule ID -> its line number."""
    return {m.group(2): m.group(1) for m in map(_RULE_LINE.match, chart.splitlines()) if m}


def _sent(claude_server: StubClaudeServer) -> str:
    text: str = claude_server.requests[-1]["messages"][0]["content"][0]["text"]
    return text


def test_robert_millers_medication_concerns_get_the_checked_line_and_can_cite_it(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    claude_server.reply = NOTHING_SAID
    _chart_question(client)
    chart = _sent(claude_server)
    checked = [line for line in chart.splitlines() if CHECKED in line]
    assert len(checked) == 1, chart
    assert "Rule metformin-egfr" not in chart       # his eGFR fires nothing
    assert "care-gap" not in chart                  # not read for this intent
    handle = re.match(r"^(S[0-9]+): ", checked[0])
    assert handle is not None
    claude_server.reply = json.dumps({"statements": [
        {"text": "The medication rules found no concerns.", "sources": [handle.group(1)]}],
        "insufficientEvidence": False})
    answer = _chart_question(client)
    (statement,) = answer["statements"]
    assert "ruleId" not in statement                # one line for several rules
    (source,) = statement["sources"]                # the newest record the rules read: the
    # eGFR or the metformin order, whichever the seed dates later (#528 renews the order)
    assert source["resourceType"] in ("Observation", "MedicationRequest")
    assert source["label"] == "Medication rules checked"


def test_without_results_read_the_metformin_rule_is_not_run_and_not_claimed(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    alerts = client("no-results").get(f"{API}/patients/{ROBERT}/medication-alerts")
    assert alerts.status_code == 200, alerts.text
    assert alerts.json()["partial"] is True, "the seed's Robert Miller takes metformin"
    claude_server.reply = NOTHING_SAID
    answer = _chart_question(client, "no-results")
    chart = _sent(claude_server)
    assert "Rule metformin-egfr" not in chart and "metformin-egfr" not in chart
    assert [line for line in chart.splitlines() if "Checked:" in line
            and "acei-arb-potassium, acei-arb-egfr-fall" not in line] == [], chart
    assert NOT_RUN in chart
    assert answer["insufficientEvidence"] is True


def test_robert_millers_care_gaps_are_his_four_gaps_each_cited_by_its_rule(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    claude_server.reply = NOTHING_SAID
    _chart_question(client, intent="care-gaps")
    chart = _sent(claude_server)
    lines = _rule_lines(chart)
    assert set(lines) == ROBERT_GAPS, chart
    assert "Checked:" not in chart and "care-gap" not in chart.split("Not available:")[-1]
    assert "medication rule" not in chart                       # not read for this intent
    claude_server.reply = json.dumps({"statements": [
        {"text": "The eye exam is overdue.", "sources": [lines["diabetes-eye-exam"]]}],
        "insufficientEvidence": False})
    (statement,) = _chart_question(client, intent="care-gaps")["statements"]
    assert statement["ruleId"] == "diabetes-eye-exam"
    (source,) = statement["sources"]
    assert source["resourceType"] in {"Observation", "Procedure", "Condition"}
    assert source["label"].startswith("Care-gap rule: ")


def test_without_results_read_only_the_rules_whose_records_are_readable_are_sent(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    claude_server.reply = NOTHING_SAID
    _chart_question(client, "no-results", intent="care-gaps")
    chart = _sent(claude_server)
    assert set(_rule_lines(chart)) == {"influenza-vaccine"}, chart  # lab and exam rules: out
    assert GAPS_LEFT_OUT in chart and "Checked:" not in chart


def test_a_doctor_at_another_facility_gets_no_gap_resting_on_robert_millers_visits(
        client: Client, seeded: None, claude_server: StubClaudeServer,
        migrator_engine: Engine) -> None:  # noqa: F811
    """The facility rule (SECURITY_MODEL §5.1, D37): Robert Miller's visits are all at the
    demo facility, so a doctor of the same clinic who works only elsewhere is sent no care gap
    that cites a record from one of them, and the list says some were left out."""
    with migrator_engine.connect() as db:                  # row security: the clinic first
        db.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"),
                   {"t": str(CLINIC_A)})
        on_visits = {str(r[0]) for r in db.execute(text("""
            SELECT r.id FROM (SELECT id, encounter_id, subject_patient_id FROM clinical.condition
                              UNION ALL SELECT id, encounter_id, subject_patient_id
                                          FROM clinical.observation
                              UNION ALL SELECT id, encounter_id, subject_patient_id
                                          FROM clinical.procedure
                              UNION ALL SELECT id, encounter_id, patient_id
                                          FROM clinical.immunization) r
             WHERE r.subject_patient_id = :p AND r.encounter_id IS NOT NULL"""),
            {"p": ROBERT})}
    def cited(user: str) -> tuple[set[str], str]:
        """The rules sent for ``user``, and the records they rest on (each line cited once)."""
        claude_server.reply = NOTHING_SAID
        _chart_question(client, user, intent="care-gaps")
        chart = _sent(claude_server)
        lines = _rule_lines(chart)
        if not lines:
            return set(), chart
        claude_server.reply = json.dumps({"statements": [
            {"text": f"Rule {rule}.", "sources": [line]} for rule, line in lines.items()],
            "insufficientEvidence": False})
        answer = _chart_question(client, user, intent="care-gaps")
        return {s["resourceId"] for st in answer["statements"] for s in st["sources"]}, chart

    here, chart = cited("doctor")
    assert set(_rule_lines(chart)) == ROBERT_GAPS
    assert here & on_visits, (here, on_visits)        # his gaps rest on records of his visits
    there, chart = cited("elsewhere")
    assert set(_rule_lines(chart)) < ROBERT_GAPS and GAPS_LEFT_OUT in chart, chart
    assert not there & on_visits, there


def test_the_bubbles_patient_mode_reads_both_kinds(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    claude_server.reply = NOTHING_SAID
    _ask(client, "doctor", f"{API}/ai/assistant-questions", f"{API}/ai/assistant-answers", {
        "question": "What investigations should be considered?", "intent": "investigations",
        "patientId": str(ROBERT)})
    chart = _sent(claude_server)
    assert len([line for line in chart.splitlines() if CHECKED in line]) == 1, chart
    assert set(_rule_lines(chart)) == ROBERT_GAPS
    assert "(not available yet)" not in chart
