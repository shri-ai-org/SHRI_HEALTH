"""A procedure note's structured part (#635 W9) against a live database: saved and read with the
note, its consent checked, and a missing consent shown on the wrap-up checklist without blocking
Sign & finish. Synthetic data only."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.models import systems
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import checked_in_visit

from .test_notes_live import MERGE, _note, _template
from .test_workspace_live import _is_the_doctor, _start

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
PROCEDURE = {"codings": [{"system": systems.LOINC, "code": "28570-0",
                          "display": "Procedure note"}]}


def _consent(client: Any, practice: Practice, kind: str = "procedure",
             patient: str = "kaia") -> str:
    given = client("fd").post(f"{API}/patients/{practice.patients[patient]}/consents", json={
        "kind": kind, "decision": "permit", "signatureMethod": "written",
        "signedAt": dt.datetime.now(dt.UTC).isoformat(), "policyVersion": "2026-12"})
    assert given.status_code == 201, given.text
    found: str = given.json()["id"]
    return found


def _details(client: Any, note: str, details: Any) -> Any:
    tag = client("md").get(f"{API}/notes/{note}").headers["ETag"]
    return client("md").patch(f"{API}/notes/{note}", json={"procedureDetails": details},
                              headers={"If-Match": tag, **MERGE})


def _procedure_visit(client: Any, practice: Practice, users: dict[str, CurrentUser]
                     ) -> tuple[str, str]:
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)
    assert _start(client, encounter).status_code == 200
    made = _note(client, encounter, noteType=PROCEDURE, title="Lumbar puncture")
    assert made.status_code == 201, made.text
    return encounter, str(made.json()["id"])


def _not_on_file(client: Any, encounter: str, note: str) -> bool:
    listed = client("md").post(f"{API}/encounters/{encounter}/wrap-up")
    assert listed.status_code == 200, listed.text
    hits = [i for i in listed.json()["items"]
            if i["kind"] == "consent-missing" and i.get("recordId") == note]
    assert all(i["blocking"] is False for i in hits)  # never blocks (Vimal, 18 Dec)
    return bool(hits)


def test_the_details_are_kept_with_the_note_and_the_consent_checked(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = pending_client
    encounter, note = _procedure_visit(client, practice, users)
    assert _not_on_file(client, encounter, note)
    saved = _details(client, note, {"asaClass": "II", "sedation": "minimal", "medicationsGiven": [
        {"name": "Lidocaine 1%", "doseText": "5 mL subcutaneous"}]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["procedureDetails"] == {
        "asaClass": "II", "sedation": "minimal",
        "medicationsGiven": [{"name": "Lidocaine 1%", "doseText": "5 mL subcutaneous"}]}
    assert _not_on_file(client, encounter, note)  # no consent yet

    consent = _consent(client, practice)
    merged = _details(client, note, {"consentId": consent, "sedation": None})
    assert merged.status_code == 200, merged.text
    assert merged.json()["procedureDetails"] == {
        "asaClass": "II", "consentId": consent,
        "medicationsGiven": [{"name": "Lidocaine 1%", "doseText": "5 mL subcutaneous"}]}
    assert client("md").get(f"{API}/notes/{note}").json()["procedureDetails"]["consentId"] \
        == consent
    assert not _not_on_file(client, encounter, note)


def test_only_an_active_procedure_consent_of_the_patient_is_taken(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = pending_client
    encounter, note = _procedure_visit(client, practice, users)
    for wrong in (_consent(client, practice, kind="treatment"),
                  _consent(client, practice, patient="marcus")):
        refused = _details(client, note, {"consentId": wrong})
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"] == [
            {"in": "body", "pointer": "/procedureDetails/consentId", "code": "invalid-reference"}]
    assert "procedureDetails" not in client("md").get(f"{API}/notes/{note}").json()
    cleared = _details(client, note, None)
    assert cleared.status_code == 200 and "procedureDetails" not in cleared.json()


def test_other_notes_take_no_procedure_details(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)
    assert _start(client, encounter).status_code == 200
    note = _note(client, encounter, templateId=_template(practice)).json()["id"]
    refused = _details(client, note, {"asaClass": "I"})
    assert refused.status_code == 422
    assert refused.json()["errors"] == [
        {"in": "body", "pointer": "/procedureDetails", "code": "conflicting-fields"}]
    assert not _not_on_file(client, encounter, note)  # only procedure notes are checked
