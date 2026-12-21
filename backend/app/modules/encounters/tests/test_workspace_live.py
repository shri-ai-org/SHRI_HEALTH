"""The clinician visit workspace (#635 W17) against a live database, as shri_app, with the real
core, chart check, audit, booking rules and triggers: read, start, wrap up, sign & finish, and the
clinician's own follow-up booking (D136). Synthetic data only."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.eligibility.tests.test_eligibility_live import _in_clinic
from app.modules.scheduling.tests.conftest import Practice, local
from app.modules.scheduling.tests.test_check_in_live import _sql, checked_in_visit

from .. import workspace_api
from .. import workspace_schemas as ws
from .. import workspace_service as wservice
from ..api import chart_check, facility_rooms, repository
from ..diagnoses_api import diagnosis_repository
from ..notes_api import note_repository
from ..workspace_api import visit_repository
from .test_notes_live import _icd, _note, _template, _terminology, _write

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _is_the_doctor(practice: Practice, users: dict[str, CurrentUser]) -> None:
    """``md`` is the practice's bookable provider, so the visits are their own (D136)."""
    _sql(practice, "UPDATE admin.app_user SET practitioner_id = NULL WHERE practitioner_id = :p",
         p=practice.provider)
    _sql(practice, "UPDATE admin.app_user SET practitioner_id = :p WHERE id = :u",
         p=practice.provider, u=users["md"].id)


def _start(client: Any, encounter: str, user: str = "md", **body: Any) -> Any:
    return client(user).post(f"{API}/encounters/{encounter}/start-consultation", json=body,
                             headers=_key())


def _workspace(client: Any, encounter: str, user: str = "md") -> Any:
    found = client(user).get(f"{API}/encounters/{encounter}/workspace")
    assert found.status_code == 200, found.text
    return found.json()


def _finish(client: Any, encounter: str, note: str, user: str = "md", **body: Any) -> Any:
    tag = client("md").get(f"{API}/notes/{note}").headers["ETag"]
    return client(user).post(f"{API}/encounters/{encounter}/sign-and-finish",
                             json={"noteId": note, **body}, headers={"If-Match": tag, **_key()})


def _book(client: Any, encounter: str, user: str = "md", **body: Any) -> Any:
    return client(user).post(f"{API}/encounters/{encounter}/follow-up/book", json=body,
                             headers=_key())


def _events(practice: Practice, encounter: str, appointment: str) -> list[str]:
    return sorted(r[0] for r in _sql(
        practice, "SELECT type FROM admin.event_log WHERE subject IN (:e, :a)",
        e=f"encounter/{encounter}", a=f"appointment/{appointment}"))


def _ready(client: Any, practice: Practice, encounter: str) -> str:
    """The visit's note written and a diagnosis added; the note."""
    _terminology(practice)
    note = _note(client, encounter, templateId=_template(practice)).json()
    assert _write(client, note, {"10154-3": "Headache.", "51847-2": "Tension headache."}
                  ).status_code == 200
    added = client("md").post(f"{API}/encounters/{encounter}/diagnoses", json=_icd("I10"))
    assert added.status_code == 201, added.text
    return str(note["id"])


def _note_status(client: Any, note: str) -> str:
    status: str = client("md").get(f"{API}/notes/{note}").json()["status"]
    return status


# --------------------------------------------------------------------------------- the visit
def test_a_visit_from_waiting_to_done(pending_client: Any, practice: Practice,
                                      users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    appointment, encounter = checked_in_visit(client, practice)
    waiting, _ = checked_in_visit(client, practice, "marcus", hour=13)
    before = _workspace(client, encounter)
    assert before["visitState"] == "waiting" and "consultationStartedAt" not in before
    assert before["appointment"]["id"] == appointment and before["waitingSince"]
    assert before["telehealth"] is False and before["allergies"] == []
    assert before["unavailable"] == [] and before["counts"] == {
        "resultsToReview": 0, "openCareGaps": before["counts"]["openCareGaps"],
        "unsignedOrders": 0, "draftPrescriptions": 0}
    early = client("md").post(f"{API}/encounters/{encounter}/wrap-up")
    assert early.status_code == 409 and early.json()["currentState"] == "arrived"

    room = client("ma").post(f"{API}/appointments/{appointment}/status", json={
        "status": "roomed", "roomLocationId": str(practice.room)})
    assert room.status_code == 200, room.text
    started = _start(client, encounter, ambientDictation=True)
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["visitState"] == "in-consultation" and body["roomName"]
    assert body["encounter"]["status"] == "in-progress"
    assert body["appointment"]["visitStatus"] == "with-provider"
    assert started.headers["ETag"].startswith('"')
    seen = _events(practice, encounter, appointment)
    assert seen.count("appointment.called-in") == 1
    assert seen.count("encounter.consultation-started") == 1
    # A second press changes nothing and announces nothing.
    again = _start(client, encounter)
    assert again.status_code == 200
    assert again.json()["consultationStartedAt"] == body["consultationStartedAt"]
    assert _events(practice, encounter, appointment) == seen

    empty = client("md").post(f"{API}/encounters/{encounter}/wrap-up").json()
    assert empty["visitState"] == "wrapping-up" and empty["canSignAndFinish"] is False
    blocking = [i["kind"] for i in empty["items"] if i["blocking"]]
    assert blocking == ["no-draft-note", "no-diagnosis"]
    assert "no-follow-up" in [i["kind"] for i in empty["items"] if not i["blocking"]]

    note = _ready(client, practice, encounter)
    assert _workspace(client, encounter)["draftNote"]["id"] == note
    ready = client("md").post(f"{API}/encounters/{encounter}/wrap-up").json()
    assert ready["canSignAndFinish"] is True
    assert not [i for i in ready["items"] if i["blocking"]]

    done = _finish(client, encounter, note, followUp={
        "startAt": local(practice.day, 10), "appointmentTypeId": str(practice.types["FU"])})
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["encounter"]["status"] == "finished" and result["note"]["status"] == "final"
    assert result["followUp"]["status"] == "booked"
    assert result["nextPatient"] == {"appointmentId": waiting,
                                     "patientId": str(practice.patients["marcus"])}
    revisit = client("md").get(f"{API}/appointments/{result['followUp']['bookedAppointmentId']}")
    assert revisit.json()["provider"]["id"] == str(practice.provider)
    assert _workspace(client, encounter)["visitState"] == "done"
    final = _events(practice, encounter, appointment)
    assert "encounter.closed" in final
    signed_again = _finish(client, encounter, note)
    assert signed_again.status_code == 409 and signed_again.json()["code"] == "record-locked"
    assert _start(client, encounter).status_code == 409


class _Rolled(Exception):
    """Raised inside the caller's transaction to roll it back."""


def test_a_start_inside_a_larger_write_keeps_nothing_on_its_own(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    """``commit=False`` (startVideoVisit, D134): the caller's transaction decides."""
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)

    async def start_then_fail(db: Any) -> None:
        parts = workspace_api.workspace_parts(
            repository(), note_repository(), diagnosis_repository(), visit_repository())
        started = await wservice.start(db, parts, chart_check(), facility_rooms(), users["md"],
                                       uuid.UUID(encounter), ws.ConsultationStart(),
                                       lambda patient: None, commit=False)
        assert started.value.visit_state == "in-consultation"
        raise _Rolled

    with pytest.raises(_Rolled):
        _in_clinic(practice, start_then_fail, user=users["md"])
    assert _workspace(client, encounter)["visitState"] == "waiting"
    assert _start(client, encounter).status_code == 200  # the normal start still commits
    assert _workspace(client, encounter)["visitState"] == "in-consultation"


def test_only_the_clinician_starts(pending_client: Any, practice: Practice) -> None:
    client = pending_client
    _, encounter = checked_in_visit(client, practice)
    for user in ("ma", "rn", "fd"):
        refused = _start(client, encounter, user)
        assert refused.status_code == 403, (user, refused.text)
    assert _start(client, encounter, "bil").status_code == 403
    assert _start(client, encounter, "md-b").status_code == 404
    elsewhere = _start(client, encounter, roomLocationId=str(uuid.uuid4()))
    assert elsewhere.status_code == 422
    assert elsewhere.json()["errors"][0]["pointer"] == "/roomLocationId"
    assert _workspace(client, encounter)["visitState"] == "waiting"


def test_only_md_and_app_set_with_provider(pending_client: Any, practice: Practice) -> None:
    """Vimal, 15 Dec: neither the older status step nor a nursing note starts the consultation."""
    client = pending_client
    appointment, encounter = checked_in_visit(client, practice)
    step = f"{API}/appointments/{appointment}/status"
    for user in ("rn", "ma"):
        refused = client(user).post(step, json={"status": "with-provider"})
        assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"
    roomed = client("rn").post(step, json={"status": "roomed",
                                           "roomLocationId": str(practice.room)})
    assert roomed.status_code == 200, roomed.text
    _sql(practice, "UPDATE clinical.encounter SET status = 'in-progress' WHERE id = :e",
         e=encounter)  # as a nurse's first note leaves it
    waiting = _workspace(client, encounter)
    assert waiting["visitState"] == "waiting" and "consultationStartedAt" not in waiting
    assert _start(client, encounter).json()["visitState"] == "in-consultation"
    assert _workspace(client, encounter)["consultationStartedAt"]


def test_a_telehealth_visit_needs_the_consent(pending_client: Any, practice: Practice) -> None:
    client = pending_client
    appointment, encounter = checked_in_visit(client, practice)
    _sql(practice, "UPDATE admin.appointment_type SET is_telehealth = true WHERE id = "
         "(SELECT ext_appointment_type_id FROM clinical.appointment WHERE id = :a)", a=appointment)
    refused = _start(client, encounter)
    assert refused.status_code == 409 and refused.json()["code"] == "consent-required"
    assert refused.json()["consentType"] == "telehealth"
    assert _workspace(client, encounter)["visitState"] == "waiting"
    given = client("fd").post(f"{API}/patients/{practice.patients['kaia']}/consents", json={
        "kind": "telehealth", "decision": "permit", "signatureMethod": "verbal",
        "signedAt": dt.datetime.now(dt.UTC).isoformat(), "policyVersion": "2026-10"})
    assert given.status_code == 201, given.text
    started = _start(client, encounter)
    assert started.status_code == 200 and started.json()["telehealth"] is True


def test_parts_a_role_may_not_read_are_named(pending_client: Any, practice: Practice) -> None:
    client = pending_client
    _, encounter = checked_in_visit(client, practice)
    biller = _workspace(client, encounter, "bil")
    assert "draftNote" not in biller and biller["unavailable"]
    for part in biller["unavailable"]:
        assert part not in biller and part not in biller["counts"]
    assert client("dsp").get(f"{API}/encounters/{encounter}/workspace").status_code == 403
    assert client("md-b").get(f"{API}/encounters/{encounter}/workspace").status_code == 404


# ------------------------------------------------------------------------------ all or nothing
def test_sign_and_finish_keeps_nothing_when_a_rule_refuses(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)
    assert _start(client, encounter).status_code == 200
    note = _note(client, encounter, templateId=_template(practice)).json()["id"]
    refused = _finish(client, encounter, note)
    assert refused.status_code == 409, refused.text
    pointers = [e["pointer"] for e in refused.json()["errors"]]
    assert "/diagnoses" in pointers and any(p.startswith("/sections/") for p in pointers)
    note = _ready(client, practice, encounter)  # a second draft: the first still blocks
    other = _finish(client, encounter, note)
    assert other.status_code == 409
    assert other.json()["errors"] == [
        {"in": "body", "pointer": "/notes", "code": "not-allowed-value"}]
    checklist = client("md").post(f"{API}/encounters/{encounter}/wrap-up").json()
    assert "other-draft-open" in [i["kind"] for i in checklist["items"] if i["blocking"]]


def test_a_taken_time_signs_nothing(pending_client: Any, practice: Practice,
                                    users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)
    assert _start(client, encounter).status_code == 200
    note = _ready(client, practice, encounter)
    revisit = {"startAt": local(practice.day, 11), "appointmentTypeId": str(practice.types["FU"])}
    taken = client("fd").post(f"{API}/appointments", headers=_key(), json={
        "patientId": str(practice.patients["marcus"]), "providerId": str(practice.provider),
        "facilityId": str(practice.facility), **revisit})
    assert taken.status_code == 201, taken.text
    night = _finish(client, encounter, note,
                    followUp={**revisit, "startAt": local(practice.day, 3)})
    assert night.status_code == 422, night.text
    assert night.json()["errors"][0]["pointer"] == "/followUp/startAt"
    refused = _finish(client, encounter, note, followUp=revisit)
    assert refused.status_code == 409 and refused.json()["code"] == "booking-conflict"
    assert _note_status(client, note) == "preliminary"
    visit = _workspace(client, encounter)
    assert visit["visitState"] == "in-consultation" and "followUp" not in visit
    stale = client("md").post(f"{API}/encounters/{encounter}/sign-and-finish",
                              json={"noteId": note}, headers={"If-Match": '"0"', **_key()})
    assert stale.status_code == 412
    none = client("md").post(f"{API}/encounters/{encounter}/sign-and-finish",
                             json={"noteId": note}, headers=_key())
    assert none.status_code == 428
    assert client("ma").post(f"{API}/encounters/{encounter}/sign-and-finish",
                             json={"noteId": note}, headers={"If-Match": '"1"', **_key()}
                             ).status_code == 403


# --------------------------------------------------------------------------- own follow-up (D136)
def test_the_clinician_books_only_their_own_visits_follow_up(
        pending_client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _, encounter = checked_in_visit(client, practice)
    revisit = {"startAt": local(practice.day, 14), "appointmentTypeId": str(practice.types["FU"])}
    stranger = _book(client, encounter, **revisit)  # md isn't this visit's provider yet
    assert stranger.status_code == 403, stranger.text
    _is_the_doctor(practice, users)
    for user in ("fd", "ma", "rn"):
        assert _book(client, encounter, user, **revisit).status_code == 403
    assert _book(client, encounter, "md-b", **revisit).status_code == 404
    night = _book(client, encounter, **{**revisit, "startAt": local(practice.day, 3)})
    assert night.status_code == 422
    booked = _book(client, encounter, reasonForVisit="Recheck.", **revisit)
    assert booked.status_code == 201, booked.text
    body = booked.json()
    assert body["followUp"]["status"] == "booked"
    assert body["followUp"]["bookedAppointmentId"] == body["appointment"]["id"]
    assert body["appointment"]["facilityId"] == str(practice.facility)
    twice = _book(client, encounter, **{**revisit, "startAt": local(practice.day, 15)})
    assert twice.status_code == 409 and twice.json()["currentState"] == "booked"


def test_a_restricted_chart_needs_break_glass(pending_client: Any, practice: Practice,
                                              users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice, "restricted")
    base = f"{API}/encounters/{encounter}"
    answers = [client("md").get(f"{base}/workspace"), _start(client, encounter),
               client("md").post(f"{base}/wrap-up"),
               client("md").post(f"{base}/sign-and-finish", json={"noteId": str(uuid.uuid4())},
                                 headers={"If-Match": '"1"', **_key()}),
               _book(client, encounter, startAt=local(practice.day, 10))]
    for answer in answers:
        assert answer.status_code == 403, answer.text
        assert answer.json()["code"] == "break-glass-required"
