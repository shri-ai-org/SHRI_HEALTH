"""Ambient drafting (#635 Stage 2) through the real API on a live database, with the local
stand-in for the Claude API: the patient's agreement (one tap, saved with the time and the user),
the ambient draft and its suggestions (codes only from our tables), accepting and rejecting
them, withdrawing the agreement, and each endpoint's refusals. Synthetic data only."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.encounters.tests.test_doctor_visit_live import _checked_in, _seeded_template
from app.modules.encounters.tests.test_notes_live import _terminology
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import (
    _check_in,
    _sql,
    _today_appointment,
)

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _ai_on

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
CONSENTS = f"{API}/ai/recording-consents"
DRAFTS = f"{API}/ai/note-drafts"
Client = Callable[[str], TestClient]
#: A fictional conversation.
CONVERSATION = ("Clinician: Your blood pressure is still high, this is essential hypertension. "
                "Patient: I have been taking the tablets. Clinician: I will send a basic "
                "metabolic panel and see you again in two weeks.")
REPLY = {
    "sections": [
        {"code": "10154-3", "text": "Follow-up for high blood pressure."},
        {"code": "10164-2", "text": "Taking the tablets."},
        {"code": "29545-1", "text": ""},
        {"code": "51847-2", "text": "Basic metabolic panel; follow-up in two weeks."},
        {"code": "69730-0", "text": ""}],
    "unknowns": [],
    "suggestions": [
        {"kind": "diagnosis", "term": "essential hypertension", "confidence": "medium",
         "rationale": "The clinician named essential hypertension."},
        # Twice: one chip per code.
        {"kind": "diagnosis", "term": "essential hypertension", "confidence": "low",
         "rationale": "Said again."},
        {"kind": "diagnosis", "term": "zzunknowncondition", "confidence": "low",
         "rationale": "Not in our tables, so dropped."},
        {"kind": "follow-up", "term": "recheck", "intervalValue": 2, "intervalUnit": "week",
         "confidence": "medium", "rationale": "See you again in two weeks."},
        {"kind": "follow-up", "term": "no interval", "confidence": "low",
         "rationale": "No interval, so dropped."},
    ]}


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _consent(client: Client, encounter: str, user: str = "md") -> Any:
    return client(user).post(CONSENTS, json={"encounterId": encounter, "patientAgreed": True},
                             headers=_key())


def _ambient(client: Client, encounter: str, template: str, consent: str | None,
             user: str = "md") -> Any:
    body: dict[str, Any] = {"encounterId": encounter, "dictation": CONVERSATION,
                            "templateId": template, "mode": "ambient"}
    if consent is not None:
        body["recordingConsentId"] = consent
    return client(user).post(DRAFTS, json=body, headers=_key())


def _suggestions(client: Client, encounter: str, user: str = "md", **params: str) -> Any:
    return client(user).get(f"{API}/encounters/{encounter}/ambient-suggestions", params=params)


def test_agreement_then_an_ambient_draft_suggests_and_accepting_creates_only_a_draft(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps(REPLY)
    _ai_on(client)
    _terminology(practice)
    encounter = _checked_in(client, practice, "kaia")
    template = _seeded_template(practice)
    # No agreement: nothing is listened to or drafted.
    refused = _ambient(client, encounter, template, None)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "consent-required"
    assert claude_server.requests == []
    # One tap: saved with the time and the user.
    agreed = _consent(client, encounter)
    assert agreed.status_code == 201, agreed.text
    consent = agreed.json()
    assert consent["encounterId"] == encounter
    assert consent["patientId"] == str(practice.patients["kaia"])
    assert consent["recordedBy"]["displayName"] and "withdrawnAt" not in consent
    [(kind, status, provision)] = _sql(
        practice, "SELECT ext_kind, status, provision_type FROM clinical.consent WHERE id = :c",
        c=consent["id"])
    assert (kind, status, provision) == ("ambient-recording", "active", "permit")
    # The ambient draft: the conversation, the ambient prompt, and the suggestions.
    made = _ambient(client, encounter, template, consent["id"])
    assert made.status_code == 202, made.text
    assert made.json()["status"] == "succeeded"
    [sent] = claude_server.requests
    assert "Never write a code" in sent["system"]
    listed = _suggestions(client, encounter)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    # Kept: the diagnosis found in our tables (once) and the follow-up with its interval.
    assert sorted(i["kind"] for i in items) == ["diagnosis", "follow-up"]
    diagnosis = next(i for i in items if i["kind"] == "diagnosis")
    assert diagnosis["proposal"]["code"]["system"] == "http://hl7.org/fhir/sid/icd-10-cm"
    assert diagnosis["proposal"]["code"]["code"] == "I10"
    assert diagnosis["decision"] == "pending"
    assert diagnosis["noteId"] == made.json()["result"]["id"]
    assert diagnosis["generatedBy"]["modelName"] == "claude-sonnet-5-5"
    follow_up = next(i for i in items if i["kind"] == "follow-up")
    assert follow_up["proposal"]["interval"] == {"value": 2, "unit": "week"}
    # Accepting the follow-up sets the visit's request, nothing booked.
    accepted = client("md").post(f"{API}/ai/ambient-suggestions/{follow_up['id']}/decision",
                                 json={"decision": "accepted"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["decision"] == "accepted"
    assert accepted.json()["createdRecord"] == {"type": "follow-up-request", "id": encounter}
    [(value, unit, request_status)] = _sql(
        practice, "SELECT interval_value, interval_unit, status FROM clinical.encounter_follow_up "
        "WHERE encounter_id = :e", e=encounter)
    assert (value, unit, request_status) == (2, "week", "open")
    # Accepting the diagnosis adds an unsigned visit diagnosis.
    added = client("md").post(f"{API}/ai/ambient-suggestions/{diagnosis['id']}/decision",
                              json={"decision": "accepted"})
    assert added.status_code == 200, added.text
    record = added.json()["createdRecord"]
    assert record["type"] == "diagnosis"
    [(code,)] = _sql(practice, "SELECT code_code FROM clinical.condition WHERE id = :d",
                     d=record["id"])
    assert code == "I10"
    # Decided once only.
    again = client("md").post(f"{API}/ai/ambient-suggestions/{diagnosis['id']}/decision",
                              json={"decision": "rejected", "reason": "Changed my mind."})
    assert again.status_code == 409, again.text
    # Pending first, then the newest; the decision filter.
    assert _suggestions(client, encounter, decision="pending").json()["items"] == []


def test_rejecting_needs_a_reason_and_creates_nothing(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps(REPLY)
    _ai_on(client)
    _terminology(practice)
    encounter = _checked_in(client, practice, "kaia")
    template = _seeded_template(practice)
    consent = _consent(client, encounter).json()["id"]
    assert _ambient(client, encounter, template, consent).status_code == 202
    diagnosis = next(i for i in _suggestions(client, encounter).json()["items"]
                     if i["kind"] == "diagnosis")
    url = f"{API}/ai/ambient-suggestions/{diagnosis['id']}/decision"
    no_reason = client("md").post(url, json={"decision": "rejected"})
    assert no_reason.status_code == 422, no_reason.text
    rejected = client("md").post(url, json={"decision": "rejected", "reason": "Not today."})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["decision"] == "rejected"
    assert rejected.json()["rejectionReason"] == "Not today."
    assert "createdRecord" not in rejected.json()
    assert _sql(practice, "SELECT count(*) FROM clinical.condition c JOIN clinical.encounter e "
                "ON e.subject_patient_id = c.subject_patient_id WHERE e.id = :e "
                "AND c.code_code = 'I10'", e=encounter)[0][0] == 0


def test_withdrawing_stops_ambient_drafts_and_is_idempotent(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps(REPLY)
    _ai_on(client)
    encounter = _checked_in(client, practice, "kaia")
    template = _seeded_template(practice)
    consent = _consent(client, encounter).json()["id"]
    withdrawn = client("md").post(f"{CONSENTS}/{consent}/withdraw")
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["withdrawnAt"] and withdrawn.json()["encounterId"] == encounter
    refused = _ambient(client, encounter, template, consent)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "consent-required"
    assert claude_server.requests == []
    again = client("md").post(f"{CONSENTS}/{consent}/withdraw")
    assert again.status_code == 200, again.text
    assert again.json()["withdrawnAt"] == withdrawn.json()["withdrawnAt"]
    # A consent from another visit doesn't count (Marcus's, an hour earlier: no double booking).
    earlier = _today_appointment(practice, "marcus", hour=11)
    done = _check_in(client, earlier, selfPay=True)
    assert done.status_code == 200, done.text
    other = done.json()["encounterId"]
    elsewhere = _consent(client, other).json()["id"]
    assert _ambient(client, encounter, template, elsewhere).status_code == 409


def test_the_workspace_shows_the_visits_standing_agreement(
        client: Client, practice: Practice) -> None:
    """The #742 gap (Vimal's Claude, 22 Dec): the visit workspace carries the standing agreement,
    so Draft with AI doesn't ask again; withdrawn, it's gone; a role that can't record doesn't
    see it."""
    _ai_on(client)
    encounter = _checked_in(client, practice, "kaia")
    workspace = f"{API}/encounters/{encounter}/workspace"
    before = client("md").get(workspace)
    assert before.status_code == 200, before.text
    assert "recordingConsent" not in before.json()
    consent = _consent(client, encounter).json()
    shown = client("md").get(workspace).json()["recordingConsent"]
    assert shown["id"] == consent["id"] and shown["encounterId"] == encounter
    assert shown["agreedAt"] == consent["agreedAt"] and "withdrawnAt" not in shown
    nurse = client("ma").get(workspace)
    assert nurse.status_code == 200, nurse.text
    assert "recordingConsent" not in nurse.json()  # MA doesn't record (transcriptions:read)
    assert client("md").post(f"{CONSENTS}/{consent['id']}/withdraw").status_code == 200
    assert "recordingConsent" not in client("md").get(workspace).json()


def test_an_agreement_covers_its_own_visit_only(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    """A consent names the visit it covers (0050): another visit of the same patient, even one open
    at the same time, needs its own agreement; the withdrawal names the visit too."""
    claude_server.reply = json.dumps(REPLY)
    _ai_on(client)
    template = _seeded_template(practice)
    first = _checked_in(client, practice, "kaia")
    later = _check_in(client, _today_appointment(practice, "kaia", hour=15), selfPay=True)
    assert later.status_code == 200, later.text
    second = later.json()["encounterId"]
    consent = _consent(client, first).json()["id"]
    assert _sql(practice, "SELECT ext_encounter_id FROM clinical.consent WHERE id = :c",
                c=uuid.UUID(consent))[0][0] == uuid.UUID(first)
    workspace = client("md").get(f"{API}/encounters/{second}/workspace")
    assert workspace.status_code == 200, workspace.text
    assert "recordingConsent" not in workspace.json()
    refused = _ambient(client, second, template, consent)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "consent-required"
    assert claude_server.requests == []
    assert client("md").get(f"{API}/encounters/{first}/workspace"
                            ).json()["recordingConsent"]["id"] == consent
    withdrawn = client("md").post(f"{CONSENTS}/{consent}/withdraw")
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["encounterId"] == first
    assert _sql(practice, "SELECT ext_encounter_id FROM clinical.consent WHERE patient_id = :p "
                "AND ext_kind = 'ambient-recording' AND provision_type = 'deny'",
                p=practice.patients["kaia"])[0][0] == uuid.UUID(first)
    # A recording consent from the patient's consent list names no visit, so it covers none, even
    # one signed while the visit was open: only createRecordingConsent records a visit's agreement.
    listed = client("fd").post(f"{API}/patients/{practice.patients['kaia']}/consents", json={
        "kind": "ambient-recording", "decision": "permit", "signatureMethod": "verbal",
        "signedAt": _sql(practice, "SELECT now()")[0][0].isoformat(), "policyVersion": "2026-10"})
    assert listed.status_code == 201, listed.text
    assert "recordingConsent" not in client("md").get(
        f"{API}/encounters/{second}/workspace").json()
    refused = _ambient(client, second, template, listed.json()["id"])
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "consent-required"
    assert claude_server.requests == []


def test_dictation_mode_takes_no_consent(client: Client, practice: Practice) -> None:
    _ai_on(client)
    encounter = _checked_in(client, practice, "kaia")
    template = _seeded_template(practice)
    made = client("md").post(DRAFTS, json={
        "encounterId": encounter, "dictation": CONVERSATION, "templateId": template,
        "recordingConsentId": str(uuid.uuid4())}, headers=_key())
    assert made.status_code == 422, made.text


def test_each_endpoint_refuses_without_its_permission_or_access(
        client: Client, practice: Practice, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps(REPLY)
    _ai_on(client)
    _terminology(practice)
    encounter = _checked_in(client, practice, "kaia")
    template = _seeded_template(practice)
    # The front desk records no consent, reads no suggestions and decides none.
    assert _consent(client, encounter, "fd").status_code == 403
    consent = _consent(client, encounter).json()["id"]
    assert client("fd").post(f"{CONSENTS}/{consent}/withdraw").status_code == 403
    assert _ambient(client, encounter, template, consent).status_code == 202
    assert _suggestions(client, encounter, "fd").status_code == 403
    item = _suggestions(client, encounter).json()["items"][0]
    decide = f"{API}/ai/ambient-suggestions/{item['id']}/decision"
    assert client("fd").post(decide, json={"decision": "accepted"}).status_code == 403
    # Another clinic sees none of it.
    assert _consent(client, encounter, "md-b").status_code == 404
    assert client("md-b").post(f"{CONSENTS}/{consent}/withdraw").status_code == 404
    assert _suggestions(client, encounter, "md-b").status_code == 404
    assert client("md-b").post(decide, json={"decision": "accepted"}).status_code == 404
