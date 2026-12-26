"""listFollowUpSlots (#635 Stage 2) against a live database, as shri_app, with the real core,
chart check, schedule rules and bookings: the attending clinician's free times for the revisit,
a time another booking took is not offered, the first time books, and other roles are refused.
The route waits for core's ``follow-ups:book`` (D136); ``pending_client`` grants it. Synthetic
data only."""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import ZONE, Practice
from app.modules.scheduling.tests.test_check_in_live import checked_in_visit

from .test_workspace_live import _book, _is_the_doctor, _key

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _slots(client: Any, encounter: str, user: str = "md", **params: Any) -> Any:
    return client(user).get(f"{API}/encounters/{encounter}/follow-up/slots",
                            params={"intervalValue": 2, "intervalUnit": "week", **params})


def _local_day(stamp: str) -> dt.date:
    return dt.datetime.fromisoformat(stamp).astimezone(ZoneInfo(ZONE)).date()


def test_the_clinician_gets_free_times_and_books_one(pending_client: Any, practice: Practice,
                                                     users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice)
    follow_up = str(practice.types["FU"])
    found = _slots(client, encounter, appointmentTypeId=follow_up, limit=3)
    assert found.status_code == 200, found.text
    body = found.json()
    target = dt.datetime.now(ZoneInfo(ZONE)).date() + dt.timedelta(weeks=2)
    assert body["targetDate"] == target.isoformat() and body["timeZone"] == ZONE
    assert body["providerId"] == str(practice.provider)
    assert body["facilityId"] == str(practice.facility)
    assert len(body["items"]) == 3 and body["nextCursor"]
    first = body["items"][0]
    assert _local_day(first["startAt"]) >= target and first["overbook"] is False
    assert [i["startAt"] for i in body["items"]] == sorted(i["startAt"] for i in body["items"])
    later = _slots(client, encounter, appointmentTypeId=follow_up, limit=3,
                   cursor=body["nextCursor"]).json()
    assert later["items"][0]["startAt"] > body["items"][-1]["startAt"]

    # Another patient takes the first time: it is no longer offered.
    taken = client("fd").post(f"{API}/appointments", headers=_key(), json={
        "patientId": str(practice.patients["marcus"]), "providerId": str(practice.provider),
        "facilityId": str(practice.facility), "appointmentTypeId": follow_up,
        "startAt": first["startAt"]})
    assert taken.status_code == 201, taken.text
    now_free = _slots(client, encounter, appointmentTypeId=follow_up, limit=3).json()["items"]
    assert first["startAt"] not in [i["startAt"] for i in now_free]

    # The first time still free books, and then nothing is left to suggest.
    booked = _book(client, encounter, startAt=now_free[0]["startAt"],
                   appointmentTypeId=follow_up)
    assert booked.status_code == 201, booked.text
    again = _slots(client, encounter, appointmentTypeId=follow_up)
    assert again.status_code == 409 and again.json()["currentState"] == "booked"


def test_only_the_visits_clinician_gets_times(pending_client: Any, practice: Practice,
                                              users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _, encounter = checked_in_visit(client, practice)
    assert _slots(client, encounter).status_code == 403  # md isn't this visit's provider yet
    _is_the_doctor(practice, users)
    for user in ("fd", "ma", "rn", "bil"):
        assert _slots(client, encounter, user).status_code == 403, user
    assert _slots(client, encounter, "md-b").status_code == 404  # another clinic
    assert _slots(client, encounter, intervalValue=0).status_code == 422
    assert _slots(client, encounter).status_code == 200


def test_a_restricted_chart_needs_break_glass(pending_client: Any, practice: Practice,
                                              users: dict[str, CurrentUser]) -> None:
    client = pending_client
    _is_the_doctor(practice, users)
    _, encounter = checked_in_visit(client, practice, "restricted")
    refused = _slots(client, encounter)
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"
