"""D138 (1a) against the live database: the front desk books at any facility of its own clinic,
under that facility's own booking rules (``x-facility-scope: clinic``). The front desk at A1
books and reschedules into A2, and the appointment is A2's (which places the patient there, so
A2's clinicians may open the chart). Everything else at A2 stays A2's: the A1 front desk cannot
cancel, change or check in what it booked there (D138 (2a)), nor move A2's own appointments. A
clinical user keeps to A1. The clinic boundary holds. Synthetic data only."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL

from .conftest import Practice, local
from .facility_scope import API, staff
from .test_check_in_live import _sql

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

APPOINTMENTS = f"{API}/appointments"


def _booking(p: Practice, facility: uuid.UUID, provider: uuid.UUID, hour: int,
             patient: str = "kaia", **extra: Any) -> dict[str, Any]:
    return {"patientId": str(p.patients[patient]), "providerId": str(provider),
            "facilityId": str(facility), "appointmentTypeId": str(p.types["FU"]),
            "startAt": local(p.day, hour), "reasonForVisit": "Follow-up on headaches.", **extra}


def _facility_of(p: Practice, appointment: str) -> uuid.UUID:
    found: uuid.UUID = _sql(p, "SELECT ext_facility_id FROM clinical.appointment WHERE id = :a",
                            a=appointment)[0][0]
    return found


def test_the_front_desk_books_at_another_facility_of_its_clinic(
        client: Any, practice: Practice) -> None:
    p = practice
    made = client("fd").post(APPOINTMENTS, json=_booking(p, p.other_facility, p.other_provider,
                                                         10))
    assert made.status_code == 201, made.text
    booked = made.json()
    assert booked["facilityId"] == str(p.other_facility)
    assert _facility_of(p, booked["id"]) == p.other_facility
    # A2's own rules: its provider only, and only in its hours.
    wrong_provider = client("fd").post(APPOINTMENTS, json=_booking(
        p, p.other_facility, p.provider, 11))
    assert wrong_provider.status_code == 422, wrong_provider.text
    out_of_hours = client("fd").post(APPOINTMENTS, json=_booking(
        p, p.other_facility, p.other_provider, 20))
    assert out_of_hours.status_code == 422, out_of_hours.text
    # The slot is taken for everyone, A2's own desk included.
    taken = client("fd").post(APPOINTMENTS, json=_booking(
        p, p.other_facility, p.other_provider, 10, patient="marcus"))
    assert taken.status_code == 409, taken.text
    assert taken.json()["code"] == "booking-conflict"


def test_what_was_booked_at_another_facility_stays_that_facilitys(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    p = practice
    staff(p, users, "fd-a2", "fd", facility=p.other_facility)
    booked = client("fd").post(APPOINTMENTS, json=_booking(
        p, p.other_facility, p.other_provider, 10)).json()["id"]
    # D138 (2a): changes stay with the facility's own staff.
    assert client("fd").get(f"{APPOINTMENTS}/{booked}").status_code == 404
    assert client("fd").post(f"{APPOINTMENTS}/{booked}/cancel",
                             json={"reasonCode": "patient-request"}).status_code == 404
    assert client("fd").post(f"{APPOINTMENTS}/{booked}/reschedule", json={
        "startAt": local(p.day, 11), "reasonCode": "patient-request"}).status_code == 404
    # A2's front desk sees and works it as any of its appointments.
    seen = client("fd-a2").get(f"{APPOINTMENTS}/{booked}")
    assert seen.status_code == 200, seen.text
    cancelled = client("fd-a2").post(f"{APPOINTMENTS}/{booked}/cancel",
                                     json={"reasonCode": "patient-request"})
    assert cancelled.status_code == 200, cancelled.text


def test_rescheduling_moves_an_appointment_into_another_facility(
        client: Any, practice: Practice) -> None:
    p = practice
    mine = client("fd").post(APPOINTMENTS, json=_booking(
        p, p.facility, p.provider, 9, locationId=str(p.room))).json()["id"]
    moved = client("fd").post(f"{APPOINTMENTS}/{mine}/reschedule", json={
        "startAt": local(p.day, 14), "reasonCode": "patient-request",
        "facilityId": str(p.other_facility), "providerId": str(p.other_provider)})
    assert moved.status_code == 201, moved.text
    new = moved.json()
    assert new["facilityId"] == str(p.other_facility)
    assert new["rescheduledFromId"] == mine
    assert _sql(p, "SELECT status FROM clinical.appointment WHERE id = :a",
                a=mine)[0][0] == "cancelled"


def test_the_booking_lists_cover_the_clinic_for_the_front_desk_only(
        client: Any, practice: Practice) -> None:
    p = practice
    facilities = client("fd").get(f"{API}/booking/facilities")
    assert facilities.status_code == 200, facilities.text
    assert {f["id"] for f in facilities.json()["items"]} == {
        str(p.facility), str(p.other_facility)}
    providers = client("fd").get(f"{API}/booking/providers").json()["items"]
    assert {(r["id"], tuple(r["facilityIds"])) for r in providers} >= {
        (str(p.provider), (str(p.facility),)),
        (str(p.other_provider), (str(p.other_facility),))}
    # A clinical user keeps to A1.
    theirs = client("ma").get(f"{API}/booking/facilities").json()["items"]
    assert [f["id"] for f in theirs] == [str(p.facility)]
    assert str(p.other_provider) not in client("ma").get(f"{API}/booking/providers").text


def test_the_clinic_boundary_holds(client: Any, practice: Practice) -> None:
    p = practice
    # Clinic A's front desk at clinic B's facility, and clinic B's at clinic A's: 404.
    into_b = client("fd").post(APPOINTMENTS, json=_booking(p, p.facility_b, p.provider, 10))
    assert into_b.status_code == 404, into_b.text
    into_a = client("fd-b").post(APPOINTMENTS, json=_booking(
        p, p.other_facility, p.other_provider, 10))
    assert into_a.status_code == 404, into_a.text
    assert str(p.other_facility) not in client("fd-b").get(f"{API}/booking/facilities").text
    assert _sql(p, "SELECT count(*) FROM clinical.appointment WHERE ext_facility_id = :f",
                f=p.facility_b)[0][0] == 0
