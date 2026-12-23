"""Sensitivity labels and the AI (labels.py, D86), through the real API on a live database with a
local stand-in for the Claude API: a record with a sensitivity label never reaches the model, for
a clinician who may read it, and nothing of a restricted chart does, for a clinician refused it
and for one who opened it with break-glass. Synthetic data only."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.ai.labels import CLOSED, SENSITIVE_LABELS
from app.modules.encounters.tests.test_doctor_visit_live import (
    _checked_in,
    _grant,
    _seeded_template,
)
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

from .stub_claude_server import StubClaudeServer
from .test_ai01_dictation_live import DRAFTS, REPLY, _body, _chart
from .test_ai01_live import _code, _settings

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
SUMMARIES = f"{API}/ai/chart-summaries"
Client = Callable[[str], TestClient]
#: Fictional entries that only a labelled record carries, so the model's input shows any leak.
HIDDEN_ALLERGY = "Shellfish"
HIDDEN_PROBLEM = "hypertension"   # the history seed's I10 problem, labelled below


def _all_on(client: Client) -> None:
    saved = _settings(client, {"clinicEnabled": True, "features": [
        {"feature": "chart-summary", "enabled": True},
        {"feature": "ambient-documentation", "enabled": True}]})
    assert saved.status_code == 200, saved.text


def _labelled(client: Client, practice: Practice, users: dict[str, CurrentUser],
              patient: str = "kaia") -> None:
    """One allergy labelled PSY and one problem labelled SUD (42 CFR Part 2), beside the
    unlabelled allergy and medication _chart writes."""
    from app.modules.history.tests.history_seed import seed_history
    seed_history(practice.clinic, users["md"].id, practice.patients[patient])
    base = f"{API}/patients/{practice.patients[patient]}"
    allergy = client("ma").post(f"{base}/allergies", json={
        "code": {"text": HIDDEN_ALLERGY}, "type": "allergy", "categories": ["food"],
        "criticality": "low"}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert allergy.status_code == 201, allergy.text
    _sql(practice, "UPDATE clinical.allergy_intolerance SET meta_security = '{PSY}' "
         "WHERE id = :id", id=allergy.json()["id"])
    _sql(practice, "UPDATE clinical.condition SET meta_security = '{SUD}' "
         "WHERE subject_patient_id = :p AND code_code = 'I10'", p=practice.patients[patient])


def _sent(claude_server: StubClaudeServer) -> str:
    return json.dumps(claude_server.requests[-1])


def test_the_labels_are_every_sensitive_one() -> None:
    assert set(SENSITIVE_LABELS) == {"R", "V", "PSY", "SUD", "ETH", "HIV", "SEX", "SOC", "CEL"}


def test_a_labelled_record_never_reaches_a_summary_or_a_draft(
        client: Client, practice: Practice, users: dict[str, CurrentUser],
        claude_server: StubClaudeServer) -> None:
    _all_on(client)
    _chart(client, practice)
    _labelled(client, practice, users)
    encounter = _checked_in(client, practice, "kaia")
    patient = str(practice.patients["kaia"])
    # The clinician may read both labelled records on the chart itself ...
    base = f"{API}/patients/{patient}"
    shown = json.dumps([client("md").get(f"{base}/allergies").json(),
                        client("md").get(f"{base}/problems").json()]).lower()
    assert HIDDEN_ALLERGY.lower() in shown and HIDDEN_PROBLEM in shown
    # ... but the chart summary's model input has neither, and still has the unlabelled ones.
    claude_server.reply = "{}"
    client("md").post(SUMMARIES, json={"patientId": patient})
    sent = _sent(claude_server)
    assert "Peanuts" in sent and "Lisinopril" in sent
    assert HIDDEN_ALLERGY not in sent and HIDDEN_PROBLEM not in sent.lower()
    # The note draft's chart lines leave them out too.
    claude_server.reply = json.dumps(REPLY)
    made = client("md").post(DRAFTS, json=_body(encounter, _seeded_template(practice)),
                             headers={"Idempotency-Key": str(uuid.uuid4())})
    assert made.status_code == 202, made.text
    sent = _sent(claude_server)
    assert "Allergies: Peanuts (high criticality)." in sent
    assert HIDDEN_ALLERGY not in sent
    # The draft itself can't carry them either: the model never had them.
    note = client("md").get(f"{API}/notes/{made.json()['result']['id']}").json()
    assert HIDDEN_ALLERGY not in json.dumps(note)


def test_nothing_of_a_restricted_chart_reaches_the_model(
        client: Client, practice: Practice, users: dict[str, CurrentUser],
        claude_server: StubClaudeServer) -> None:
    _all_on(client)
    patient = practice.patients["restricted"]
    # A clinician without break-glass can't open it, so nothing is read or sent.
    refused = client("md").post(SUMMARIES, json={"patientId": str(patient)})
    assert refused.status_code == 403 and _code(refused) == "break-glass-required"
    assert claude_server.requests == []
    # With break-glass they may read the chart, but the AI still reads none of it.
    _grant(practice, users["md"], patient)
    allergy = client("md").post(f"{API}/patients/{patient}/allergies", json={
        "code": {"text": HIDDEN_ALLERGY}, "type": "allergy", "categories": ["food"],
        "criticality": "low"}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert allergy.status_code == 201, allergy.text
    claude_server.reply = json.dumps({"sections": [], "missing": [
        {"topic": "outstanding-issues", "description": "Nothing recorded."}]})
    made = client("md").post(SUMMARIES, json={"patientId": str(patient)})
    assert made.status_code == 202, made.text
    sent = _sent(claude_server)
    assert HIDDEN_ALLERGY not in sent
    assert CLOSED in sent


def test_the_records_of_a_labelled_visit_never_reach_the_model(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    _all_on(client)
    encounter = _checked_in(client, practice, "kaia")
    patient = str(practice.patients["kaia"])
    claude_server.reply = "{}"
    client("md").post(SUMMARIES, json={"patientId": patient})
    assert "Visit: " in _sent(claude_server)       # the visit is read while it's unlabelled
    _sql(practice, "UPDATE clinical.encounter SET meta_security = '{SUD}' WHERE id = :id",
         id=encounter)
    client("md").post(SUMMARIES, json={"patientId": patient})
    assert "Visit: " not in _sent(claude_server)
