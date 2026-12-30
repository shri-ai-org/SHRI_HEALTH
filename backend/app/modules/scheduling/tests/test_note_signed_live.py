"""Whether a visit's note is signed, on the appointment list (`noteSigned`), against a live
database: left out until the patient is with the provider, false while the note is missing or a
draft, true once it is signed, and never shown for a restricted patient. For information only
(D98); the list never carries the note's text. Synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.encounters.tests.test_after_visit_summary_live import _addendum, _signed_note

from .conftest import Practice
from .test_check_in_live import _sql, _today_appointment
from .test_check_in_live import checked_in_visit as _visit

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _listed(client: Any, practice: Practice, appointment: str, user: str = "fd") -> dict[str, Any]:
    row = _sql(practice, "SELECT to_char(start AT TIME ZONE 'America/Los_Angeles', "
               "'YYYY-MM-DD') FROM clinical.appointment WHERE id = :a", a=appointment)
    page = client(user).get(f"{API}/appointments", params={
        "date": row[0][0], "facilityId": str(practice.facility)})
    assert page.status_code == 200, page.text
    found: dict[str, Any] = next(i for i in page.json()["items"] if i["id"] == appointment)
    return found


def _with_provider(client: Any, appointment: str) -> None:
    response = client("md").post(f"{API}/appointments/{appointment}/status",
                                 json={"status": "with-provider"})
    assert response.status_code == 200, response.text


def test_the_list_says_when_the_note_is_signed(client: Any, practice: Practice,
                                                users: dict[str, CurrentUser]) -> None:
    booked = _today_appointment(practice, "marcus", hour=13)
    appointment, encounter = _visit(client, practice, "kaia")
    assert "noteSigned" not in _listed(client, practice, booked)
    assert "noteSigned" not in _listed(client, practice, appointment)  # checked in only
    _with_provider(client, appointment)
    assert _listed(client, practice, appointment)["noteSigned"] is False
    note = _signed_note(practice, users, encounter)
    seen = _listed(client, practice, appointment)
    assert seen["noteSigned"] is True
    assert "Tension headache" not in str(seen)
    _addendum(practice, users, note)  # an addendum leaves the visit signed
    assert _listed(client, practice, appointment)["noteSigned"] is True


def test_a_restricted_patients_row_never_says_it(pending_client: Any, practice: Practice) -> None:
    client = pending_client
    appointment, _ = _visit(client, practice, "restricted")
    _sql(practice, "INSERT INTO admin.visit_flow_event (id, tenant_id, appointment_id, step, "
         "occurred_at) SELECT gen_random_uuid(), tenant_id, appointment_id, 'with-provider', now() "
         "FROM admin.visit_flow_event WHERE appointment_id = :a LIMIT 1", a=appointment)
    seen = _listed(client, practice, appointment)
    assert seen["patient"]["restricted"] is True and "noteSigned" not in seen


def test_the_list_needs_its_permission(client: Any, practice: Practice) -> None:
    assert client("none").get(f"{API}/appointments", params={
        "date": "2026-12-29", "facilityId": str(practice.facility)}).status_code == 403
