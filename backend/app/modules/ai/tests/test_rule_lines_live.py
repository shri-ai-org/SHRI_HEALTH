"""The Copilot's medication rules through the real API on the demo seed's clinic (D99, D127):
the rules run in the medications service (listMedicationAlerts' function, #545) as the asker,
for both the chart question and the bubble's patient mode. Robert Miller's eGFR (78-86) fires
no rule, so the model gets one "Checked:" line, never silence; an asker who may not read
results gets no "Checked:" line, only "not available"; care gaps stay "not available yet"
until #484. A local stand-in answers for the Claude API. Synthetic data only: Robert Miller is
the demo seed's fictional patient (Anand's seed)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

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

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _settings

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
Client = Callable[[str], TestClient]
ROBERT = sid(demo.PATIENT, 2)
NOTHING_SAID = json.dumps({"statements": [], "insufficientEvidence": True})
CHECKED = ("Checked: no concerns found by the medication rules (metformin-egfr, "
           "acei-arb-potassium, acei-arb-egfr-fall), as of ")
NOT_RUN = "some medication rules (their results are not readable by this user)"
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
    """The seed's demo doctor, the same doctor without results:read, and the dev administrator
    who turns the switches on."""
    def doctor(kind: type[CurrentUser]) -> CurrentUser:
        return kind(id=sid(demo.DEMO_USER, 3), organization_id=CLINIC_A,
                    roles=frozenset({"MD"}), facility_ids=frozenset({FACILITY_A}),
                    display_name="Rowan318 Halvorsen64")
    return {"doctor": doctor(CurrentUser), "no-results": doctor(_NoResults),
            "adm": DEV_USERS["adm"]}


@pytest.fixture
def seeded(migrator_engine: Engine,  # noqa: F811
           monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo seed (idempotent), at the seed tests' own reset time, and the metformin rows."""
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


def _switches_on(client: Client) -> None:
    saved = _settings(client, {"clinicEnabled": True, "features": [
        {"feature": "chart-summary", "enabled": True},
        {"feature": "medication-assistance", "enabled": True},
        {"feature": "order-suggestion", "enabled": True}]})
    assert saved.status_code == 200, saved.text


def _ask(client: Client, user: str, path: str, answers: str, body: dict[str, Any]
         ) -> dict[str, Any]:
    made = client(user).post(path, json=body)
    assert made.status_code == 202 and made.json()["status"] == "succeeded", made.text
    got = client(user).get(f"{answers}/{made.json()['result']['id']}")
    assert got.status_code == 200, got.text
    answer: dict[str, Any] = got.json()
    return answer


def _chart_question(client: Client, user: str = "doctor") -> dict[str, Any]:
    return _ask(client, user, f"{API}/ai/chart-questions", f"{API}/ai/chart-answers", {
        "question": "Are there any medication concerns?", "intent": "medication-concerns",
        "pageType": "chart", "patientId": str(ROBERT)})


def _sent(claude_server: StubClaudeServer) -> str:
    text: str = claude_server.requests[-1]["messages"][0]["content"][0]["text"]
    return text


def test_robert_millers_medication_concerns_get_the_checked_line_and_can_cite_it(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _switches_on(client)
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
    assert statement["sources"] == [{"resourceType": "Patient", "resourceId": str(ROBERT),
                                     "label": "Medication rules checked"}]


def test_without_results_read_the_rules_are_not_run_and_nothing_is_claimed(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _switches_on(client)
    alerts = client("no-results").get(f"{API}/patients/{ROBERT}/medication-alerts")
    assert alerts.status_code == 200, alerts.text
    assert alerts.json()["partial"] is True, "the seed's Robert Miller takes metformin"
    claude_server.reply = NOTHING_SAID
    answer = _chart_question(client, "no-results")
    chart = _sent(claude_server)
    assert "Checked:" not in chart and "Rule metformin-egfr" not in chart
    assert NOT_RUN in chart
    assert answer["insufficientEvidence"] is True


def test_the_bubbles_patient_mode_reads_the_same_rules_and_names_care_gaps_unbuilt(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _switches_on(client)
    claude_server.reply = NOTHING_SAID
    _ask(client, "doctor", f"{API}/ai/assistant-questions", f"{API}/ai/assistant-answers", {
        "question": "What investigations should be considered?", "intent": "investigations",
        "patientId": str(ROBERT)})
    chart = _sent(claude_server)
    assert len([line for line in chart.splitlines() if CHECKED in line]) == 1, chart
    assert "care-gap results (not available yet)" in chart
