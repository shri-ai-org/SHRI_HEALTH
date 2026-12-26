"""The scheduling API against a live database, as shri_app, with nothing replaced but the sign-in:
core's tenant_db, facility filter, chart access, audit and idempotency run for real. Each test
gets a fresh practice (conftest.py). Synthetic data only.

Per operation: success; permission denied; validation; another clinic's data → 404; a facility
the user isn't assigned to → 404; and the operation's own rules (booking conflict, hours,
overbook, the 31-day range, the shared board, restricted charts).
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.db.tests.conftest import TEST_DATABASE_URL, sync_url

from .conftest import ZONE, Practice, local, setup_session
from .test_check_in_live import _check_in, _sql, _today_appointment

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _booking(p: Practice, patient: str = "kaia", hour: int = 9, minute: int = 0,
             **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "patientId": str(p.patients[patient]), "providerId": str(p.provider),
        "facilityId": str(p.facility), "locationId": str(p.room),
        "appointmentTypeId": str(p.types["FU"]), "startAt": local(p.day, hour, minute),
        "reasonForVisit": "Follow-up on headaches.", "comment": "Prefers mornings.",
    }
    body.update(extra)
    return body


def _book(client: Any, p: Practice, **kw: Any) -> dict[str, Any]:
    made = client("fd").post(f"{API}/appointments", json=_booking(p, **kw))
    assert made.status_code == 201, made.text
    result: dict[str, Any] = made.json()
    return result


def _code(response: Any) -> str:
    code: str = response.json()["code"]
    return code


# ------------------------------------------------------------------ booking reference lists
def test_booking_lists_show_the_facilities_the_user_may_book_at(client: Any,
                                                                practice: Practice) -> None:
    """D138 (1a): the front desk (appointments:create) books at any facility of the clinic; a
    clinical user lists its own facilities only."""
    facilities = client("fd").get(f"{API}/booking/facilities").json()["items"]
    assert [f["id"] for f in facilities] == [str(practice.facility), str(practice.other_facility)]
    assert facilities[0]["timeZone"] == ZONE
    ma_facilities = client("ma").get(f"{API}/booking/facilities").json()["items"]
    assert [f["id"] for f in ma_facilities] == [str(practice.facility)]
    fd = client("fd")  # one shared test client: the user is its header, so name it again
    locations = fd.get(f"{API}/booking/locations").json()["items"]
    assert [loc["id"] for loc in locations] == [str(practice.room)]  # A2 has no rooms
    assert locations[0]["physicalType"] == "ro"
    providers = {pr["id"]: pr for pr in fd.get(f"{API}/booking/providers").json()["items"]}
    assert set(providers) == {str(practice.provider), str(practice.other_provider)}
    assert providers[str(practice.provider)]["displayName"] == "Dr. Avery401 Lindqvist58"
    assert providers[str(practice.provider)]["facilityIds"] == [str(practice.facility)]
    assert providers[str(practice.other_provider)]["facilityIds"] == [
        str(practice.other_facility)]
    ma_providers = client("ma").get(f"{API}/booking/providers").json()["items"]
    assert [pr["id"] for pr in ma_providers] == [str(practice.provider)]
    fd = client("fd")
    types = fd.get(f"{API}/booking/appointment-types").json()["items"]
    assert {t["code"] for t in types} == {"FU", "NEW", "OB"}
    assert next(t for t in types if t["code"] == "NEW")["defaultDurationMinutes"] == 40
    paged = fd.get(f"{API}/booking/appointment-types", params={"limit": 2}).json()
    assert len(paged["items"]) == 2 and paged["nextCursor"]


def test_booking_lists_refuse_and_scope(client: Any, practice: Practice) -> None:
    assert client("none").get(f"{API}/booking/facilities").status_code == 403
    assert client("dsp").get(f"{API}/booking/providers").status_code == 403  # D47: board only
    # D138 (1a): the front desk may name any facility of its clinic (x-facility-scope: clinic);
    # a facility it can't see (another clinic's, or none) is 404.
    other = client("fd").get(f"{API}/booking/locations",
                             params={"facilityId": str(practice.other_facility)})
    assert other.status_code == 200, other.text
    unseen = client("fd").get(f"{API}/booking/locations", params={"facilityId": str(uuid.uuid4())})
    assert unseen.status_code == 404
    assert client("fd").get(f"{API}/booking/providers",
                            params={"facilityId": "not-a-uuid"}).status_code == 422
    # Clinic B sees its own practice only.
    assert client("md-b").get(f"{API}/booking/facilities").json()["items"][0]["id"] == str(
        practice.facility_b)


# ------------------------------------------------------------------------------- free times
def test_free_times_leave_out_booked_ones(client: Any, practice: Practice) -> None:
    params = {"date": practice.day.isoformat(), "facilityId": str(practice.facility),
              "providerId": str(practice.provider), "limit": 100}
    before = client("fd").get(f"{API}/slots", params=params)
    assert before.status_code == 200, before.text
    body = before.json()
    assert body["timeZone"] == ZONE
    starts = [s["startAt"] for s in body["items"]]
    assert len(starts) == 24 and body["items"][0]["overbook"] is False  # 9:00–17:00, 20 minutes
    _book(client, practice)
    after = client("fd").get(f"{API}/slots", params=params).json()["items"]
    assert len(after) == 23
    new_visits = client("fd").get(f"{API}/slots", params={
        **params, "appointmentTypeId": str(practice.types["NEW"])}).json()["items"]
    assert all(s["endAt"] > s["startAt"] for s in new_visits) and len(new_visits) < 23


def _add_monday_rule(practice: Practice, start: str, end: str) -> None:
    """A second Monday rule on the facility's schedules, seeded directly (practice setup's own
    write doesn't exist yet)."""
    admin = create_engine(sync_url(), poolclass=NullPool)
    db = setup_session(admin, practice.clinic)
    try:
        db.execute(text("""
            INSERT INTO admin.schedule_availability_rule
                (id, tenant_id, schedule_id, day_of_week, start_time, end_time, slot_minutes,
                 location_id, effective_from, created_at, updated_at)
            SELECT gen_random_uuid(), tenant_id, schedule_id, day_of_week, CAST(:s AS time),
                   CAST(:e AS time), slot_minutes, location_id, effective_from, now(), now()
              FROM admin.schedule_availability_rule ru
             WHERE ru.day_of_week = 'mon' AND ru.schedule_id IN (
                   SELECT id FROM clinical.schedule WHERE ext_facility_id = :facility)"""),
                   {"s": start, "e": end, "facility": practice.facility})
        db.commit()
    finally:
        db.close()
        admin.dispose()


def test_a_rule_ending_at_2359_gives_slots_up_to_its_end(client: Any,
                                                          practice: Practice) -> None:
    """A rule runs at most to 23:59 (0019: the database refuses 24:00, which asyncpg can't read
    back). Its slots stop where a whole slot still fits, and a booking past its end is refused,
    never a 500."""
    with pytest.raises(IntegrityError, match="before_midnight"):
        _add_monday_rule(practice, "22:00", "24:00")
    _add_monday_rule(practice, "22:00", "23:59")
    params = {"date": practice.day.isoformat(), "facilityId": str(practice.facility),
              "providerId": str(practice.provider), "limit": 100}
    found = client("fd").get(f"{API}/slots", params=params)
    assert found.status_code == 200, found.text
    items = found.json()["items"]
    assert len(items) == 24 + 5  # 9:00–17:00 and 22:00–23:40, 20 minutes
    last = items[-1]
    assert dt.datetime.fromisoformat(last["startAt"]) == dt.datetime.fromisoformat(
        local(practice.day, 23, 20))
    assert dt.datetime.fromisoformat(last["endAt"]) == dt.datetime.fromisoformat(
        local(practice.day, 23, 40))
    booked = client("fd").post(f"{API}/appointments", json=_booking(practice, hour=23,
                                                                    minute=20))
    assert booked.status_code == 201, booked.text
    late = client("fd").post(f"{API}/appointments", json=_booking(
        practice, patient="marcus", hour=23, minute=40))  # would end at 0:00, past 23:59
    assert late.status_code == 422 and _code(late) == "business-rule-violation", late.text
    assert len(client("fd").get(f"{API}/slots", params=params).json()["items"]) == 28


def test_free_times_refuse(client: Any, practice: Practice) -> None:
    day = practice.day.isoformat()
    assert client("none").get(f"{API}/slots", params={
        "date": day, "facilityId": str(practice.facility)}).status_code == 403
    assert client("fd").get(f"{API}/slots", params={  # D138 (1a): any facility of the clinic
        "date": day, "facilityId": str(practice.other_facility)}).status_code == 200
    assert client("fd").get(f"{API}/slots", params={
        "date": day, "facilityId": str(uuid.uuid4())}).status_code == 404
    assert client("fd").get(f"{API}/slots", params={
        "facilityId": str(practice.facility)}).status_code == 422  # no date
    unknown = client("fd").get(f"{API}/slots", params={
        "date": day, "facilityId": str(practice.facility),
        "appointmentTypeId": str(uuid.uuid4())})
    assert unknown.status_code == 422 and _code(unknown) == "validation-failed"


# ---------------------------------------------------------------------------------- booking
def test_book_returns_the_appointment(client: Any, practice: Practice) -> None:
    made = client("fd").post(f"{API}/appointments", json=_booking(practice))
    assert made.status_code == 201, made.text
    a = made.json()
    assert made.headers["Location"] == f"/api/v1/appointments/{a['id']}"
    assert made.headers["ETag"].startswith('"')
    assert a["status"] == "booked" and a["durationMinutes"] == 20
    assert a["patient"] == {"id": str(practice.patients["kaia"]),
                            "displayName": "Kaia401 Lindgren118", "restricted": False}
    assert a["provider"]["displayName"] == "Dr. Avery401 Lindqvist58"
    assert a["appointmentType"]["code"] == "FU" and a["timeZone"] == ZONE
    assert a["reasonForVisit"] == "Follow-up on headaches." and a["locationId"] == str(
        practice.room)
    assert "visitStatus" not in a and "encounterId" not in a


def test_a_slot_naming_the_site_can_be_booked(client: Any, practice: Practice) -> None:
    """A schedule rule may name the facility's site, so its slots carry the site as their
    location; booking that slot must work ("Room or site"). Another facility's site is refused."""
    at_site = client("fd").post(f"{API}/appointments",
                                json=_booking(practice, locationId=str(practice.site)))
    assert at_site.status_code == 201, at_site.text
    assert at_site.json()["locationId"] == str(practice.site)
    stranger = client("fd").post(f"{API}/appointments", json=_booking(
        practice, hour=10, locationId=str(uuid.uuid4())))
    assert stranger.status_code == 422
    assert stranger.json()["errors"][0] == {
        "in": "body", "pointer": "/locationId", "code": "invalid-reference"}


def test_book_refuses(client: Any, practice: Practice) -> None:
    assert client("ma").post(f"{API}/appointments",
                             json=_booking(practice)).status_code == 403  # D67
    assert client("none").post(f"{API}/appointments", json=_booking(practice)).status_code == 403
    missing = client("fd").post(f"{API}/appointments", json={
        k: v for k, v in _booking(practice).items() if k != "startAt"})
    assert missing.status_code == 422 and _code(missing) == "validation-failed"
    naive = client("fd").post(f"{API}/appointments",
                              json=_booking(practice, startAt="2035-01-08T09:00:00"))
    assert naive.status_code == 422  # a time without its offset
    unknown_field = client("fd").post(f"{API}/appointments", json=_booking(practice, roomId="x"))
    assert unknown_field.status_code == 422
    # Booking at A2 is allowed (D138 (1a)), under A2's rules: A1's provider doesn't work there.
    elsewhere = client("fd").post(f"{API}/appointments", json=_booking(
        practice, facilityId=str(practice.other_facility)))
    assert elsewhere.status_code == 422 and _code(elsewhere) == "business-rule-violation"
    other_clinic = client("fd").post(f"{API}/appointments", json=_booking(
        practice, facilityId=str(practice.facility_b)))
    assert other_clinic.status_code == 404  # never across clinics
    stranger = client("fd").post(f"{API}/appointments", json=_booking(
        practice, patientId=str(uuid.uuid4())))
    assert stranger.status_code == 404
    wrong_provider = client("fd").post(f"{API}/appointments", json=_booking(
        practice, providerId=str(practice.other_provider)))
    assert wrong_provider.status_code == 422
    assert wrong_provider.json()["errors"][0] == {
        "in": "body", "pointer": "/providerId", "code": "invalid-reference"}
    after_hours = client("fd").post(f"{API}/appointments", json=_booking(practice, hour=17))
    assert after_hours.status_code == 422 and _code(after_hours) == "business-rule-violation"


def test_a_taken_slot_is_409_and_overbooks_follow_the_type(client: Any,
                                                            practice: Practice) -> None:
    _book(client, practice)
    taken = client("fd").post(f"{API}/appointments", json=_booking(practice, "marcus",
                                                                   minute=10))
    assert taken.status_code == 409 and _code(taken) == "booking-conflict"
    not_allowed = client("fd").post(f"{API}/appointments", json=_booking(
        practice, "marcus", overbook=True))
    assert not_allowed.status_code == 422
    assert not_allowed.json()["errors"][0]["pointer"] == "/overbook"
    ok = client("fd").post(f"{API}/appointments", json=_booking(
        practice, "marcus", overbook=True, appointmentTypeId=str(practice.types["OB"])))
    assert ok.status_code == 201, ok.text
    assert ok.json()["overbook"] is True
    again = client("fd").post(f"{API}/appointments", json=_booking(
        practice, "restricted", overbook=True, appointmentTypeId=str(practice.types["OB"])))
    assert again.status_code == 422  # the type's limit of one is reached


def test_a_merged_patient_cannot_be_booked(client: Any, practice: Practice) -> None:
    admin = create_engine(sync_url(), poolclass=NullPool)
    db = setup_session(admin, practice.clinic)
    db.execute(text("INSERT INTO clinical.patient_link (id, tenant_id, patient_id, "
                    "other_patient_id, type) VALUES (:i, :t, :p, :o, 'replaced-by')"),
               {"i": uuid.uuid4(), "t": practice.clinic, "p": practice.patients["marcus"],
                "o": practice.patients["kaia"]})
    db.commit()
    db.close()
    admin.dispose()
    merged = client("fd").post(f"{API}/appointments", json=_booking(practice, "marcus"))
    assert merged.status_code == 409 and _code(merged) == "patient-merged"


def test_a_follow_up_is_booked_only_from_the_users_facilities(client: Any,
                                                             practice: Practice) -> None:
    """D98: booking with followUpOfEncounterId books the visit's open request. A visit at a
    facility the user isn't assigned to (A2) is one they can't see (SECURITY_MODEL §5.1), so its
    request is refused like one that isn't open, and nothing changes; at A1 it is booked."""
    done = _check_in(client, _today_appointment(practice, "marcus"), selfPay=True)
    assert done.status_code == 200, done.text
    encounter = done.json()["encounterId"]
    _sql(practice, "INSERT INTO clinical.encounter_follow_up (id, tenant_id, encounter_id, "
         "patient_id, interval_value, interval_unit, requested_by_user_id) VALUES "
         "(gen_random_uuid(), :t, :e, :p, 2, 'week', (SELECT id FROM admin.app_user "
         "WHERE tenant_id = :t LIMIT 1))", t=practice.clinic, e=encounter,
         p=practice.patients["marcus"])
    body = _booking(practice, "marcus", hour=10, followUpOfEncounterId=encounter)
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.other_facility, e=encounter)
    refused = client("fd").post(f"{API}/appointments", json=body)
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["pointer"] == "/followUpOfEncounterId"
    assert refused.json()["errors"][0]["code"] == "invalid-reference"
    assert _sql(practice, "SELECT status FROM clinical.encounter_follow_up "
                "WHERE encounter_id = :e", e=encounter) == [("open",)]
    assert _sql(practice, "SELECT count(*) FROM clinical.appointment WHERE tenant_id = :t "
                "AND start > now() + interval '1 day'", t=practice.clinic)[0][0] == 0
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.facility, e=encounter)
    booked = client("fd").post(f"{API}/appointments", json=body)
    assert booked.status_code == 201, booked.text
    assert [tuple(r) for r in _sql(
        practice, "SELECT status, booked_appointment_id::text FROM clinical.encounter_follow_up "
        "WHERE encounter_id = :e", e=encounter)] == [("booked", booked.json()["id"])]


# ---------------------------------------------------------------------------- one appointment
def test_get_one_appointment(client: Any, practice: Practice) -> None:
    a = _book(client, practice)
    got = client("ma").get(f"{API}/appointments/{a['id']}")
    assert got.status_code == 200 and got.json()["id"] == a["id"]
    assert got.headers["ETag"].startswith('"')
    assert client("none").get(f"{API}/appointments/{a['id']}").status_code == 403
    assert client("md-b").get(f"{API}/appointments/{a['id']}").status_code == 404
    assert client("fd").get(f"{API}/appointments/{uuid.uuid4()}").status_code == 404
    assert client("fd").get(f"{API}/appointments/not-a-uuid").status_code == 422


def test_another_facilitys_appointment_is_not_found(client: Any, practice: Practice) -> None:
    # The API refuses a booking at A2 for this user, so a booked appointment is moved there.
    a = _book(client, practice)
    admin = create_engine(sync_url(), poolclass=NullPool)
    with admin.begin() as c:
        c.execute(text("UPDATE clinical.appointment SET ext_facility_id = :f WHERE id = :a"),
                  {"f": practice.other_facility, "a": a["id"]})
    admin.dispose()
    assert client("fd").get(f"{API}/appointments/{a['id']}").status_code == 404
    assert client("fd").post(f"{API}/appointments/{a['id']}/cancel",
                             json={"reasonCode": "patient-request"}).status_code == 404


def test_a_restricted_chart_shows_name_and_appointment_only(client: Any,
                                                            practice: Practice) -> None:
    """SECURITY_MODEL §5.2 rule 2: no break-glass needed to book or view the schedule, but the
    clinical text stays hidden (D60)."""
    a = _book(client, practice, patient="restricted")
    assert a["patient"]["restricted"] is True
    assert "reasonForVisit" not in a and "comment" not in a
    got = client("ma").get(f"{API}/appointments/{a['id']}").json()
    assert got["patient"]["displayName"] == "Elena88 Vasquez512"
    assert "reasonForVisit" not in got



def test_the_desks_schedule_and_board_show_a_restricted_visit_without_clinical_text(
        client: Any, practice: Practice) -> None:
    """D37, D60, SECURITY_MODEL §5.2: the front desk finds a restricted patient's appointment on
    its day list and the staff status board, so it can check them in, with the name and the
    appointment only; reason for visit, staff note and patient instructions stay hidden."""
    a = _book(client, practice, patient="restricted", patientInstruction="Fast overnight.")
    day = practice.day.isoformat()
    listed = client("fd").get(f"{API}/appointments", params={"date": day})
    assert listed.status_code == 200, listed.text
    (item,) = [x for x in listed.json()["items"] if x["id"] == a["id"]]
    assert item["patient"]["displayName"] == "Elena88 Vasquez512"
    assert item["patient"]["restricted"] is True and item["status"] == "booked"
    for hidden in ("reasonForVisit", "comment", "patientInstruction"):
        assert hidden not in item, hidden
    board = client("fd").get(f"{API}/status-board", params={
        "facilityId": str(practice.facility), "date": day, "view": "staff"})
    assert board.status_code == 200, board.text
    (row,) = [x for x in board.json()["items"] if x.get("appointmentId") == a["id"]]
    assert "reasonForVisit" not in row
    assert "Follow-up on headaches" not in board.text and "Prefers mornings" not in board.text
    assert "Fast overnight" not in listed.text + board.text


# --------------------------------------------------------------------------- the day and week
def test_list_by_day_by_range_and_by_patient(client: Any, practice: Practice) -> None:
    first = _book(client, practice)
    second = _book(client, practice, patient="marcus", hour=10)
    day = practice.day.isoformat()
    by_day = client("ma").get(f"{API}/appointments", params={"date": day})
    assert by_day.status_code == 200, by_day.text
    assert [a["id"] for a in by_day.json()["items"]] == [first["id"], second["id"]]
    assert by_day.json()["timeZone"] == ZONE
    week = client("ma").get(f"{API}/appointments", params={
        "dateFrom": day, "dateTo": (practice.day + timedelta(days=6)).isoformat()})
    assert len(week.json()["items"]) == 2
    mine = client("ma").get(f"{API}/appointments", params={
        "patientId": str(practice.patients["marcus"])}).json()["items"]
    assert [a["id"] for a in mine] == [second["id"]]
    booked = client("ma").get(f"{API}/appointments", params={
        "date": day, "status": ["cancelled"]}).json()["items"]
    assert booked == []
    assert client("md-b").get(f"{API}/appointments", params={"date": day}).json()["items"] == []


def test_list_pages_in_the_database(client: Any, practice: Practice) -> None:
    """#121 (Anand): pages come from the query (limit + 1), so every row is reachable and the
    last page has no nextCursor."""
    made = [_book(client, practice, patient=p, hour=h)["id"]
            for p, h in (("kaia", 9), ("marcus", 10), ("restricted", 11))]
    params: dict[str, Any] = {"date": practice.day.isoformat(), "limit": 2}
    first = client("ma").get(f"{API}/appointments", params=params).json()
    assert [a["id"] for a in first["items"]] == made[:2] and first["nextCursor"]
    second = client("ma").get(f"{API}/appointments",
                              params={**params, "cursor": first["nextCursor"]}).json()
    assert [a["id"] for a in second["items"]] == made[2:]
    assert "nextCursor" not in second or second["nextCursor"] is None


def test_list_refuses(client: Any, practice: Practice) -> None:
    day = practice.day
    too_long = client("ma").get(f"{API}/appointments", params={
        "dateFrom": day.isoformat(), "dateTo": (day + timedelta(days=31)).isoformat()})
    assert too_long.status_code == 422  # 32 days (D62)
    assert too_long.json()["errors"][0] == {"in": "query", "name": "dateTo",
                                            "code": "out-of-range"}
    ok = client("ma").get(f"{API}/appointments", params={
        "dateFrom": day.isoformat(), "dateTo": (day + timedelta(days=30)).isoformat()})
    assert ok.status_code == 200
    assert client("ma").get(f"{API}/appointments").status_code == 422
    assert client("none").get(f"{API}/appointments",
                              params={"date": day.isoformat()}).status_code == 403
    assert client("ma").get(f"{API}/appointments", params={
        "date": day.isoformat(), "facilityId": str(practice.other_facility)}).status_code == 404


# ------------------------------------------------------------------------- reschedule, cancel
def test_reschedule_cancels_the_old_and_books_the_new(client: Any, practice: Practice) -> None:
    old = _book(client, practice)
    moved = client("fd").post(f"{API}/appointments/{old['id']}/reschedule", json={
        "startAt": local(practice.day, 11), "reasonCode": "patient-request",
        "reasonText": "Work shift moved."})
    assert moved.status_code == 201, moved.text
    new = moved.json()
    assert moved.headers["Location"] == f"/api/v1/appointments/{new['id']}"
    assert new["rescheduledFromId"] == old["id"] and new["status"] == "booked"
    assert new["reasonForVisit"] == "Follow-up on headaches."  # carried over
    was = client("fd").get(f"{API}/appointments/{old['id']}").json()
    assert was["status"] == "cancelled"
    assert was["cancellation"]["reasonCode"] == "patient-request"
    longer = client("fd").post(f"{API}/appointments/{new['id']}/reschedule", json={
        "startAt": local(practice.day, 13), "reasonCode": "visit-type-changed",
        "appointmentTypeId": str(practice.types["NEW"])})
    assert longer.status_code == 201 and longer.json()["durationMinutes"] == 40  # #68


def test_rescheduling_an_overbook_doesnt_count_itself(client: Any, practice: Practice) -> None:
    """#121 (Anand): the appointment being moved is cancelled in the same transaction, so it
    doesn't use up its type's overbook limit (D61: the same rules as booking)."""
    _book(client, practice)
    ob = _book(client, practice, patient="marcus", overbook=True,
               appointmentTypeId=str(practice.types["OB"]))  # the type's limit is one
    moved = client("fd").post(f"{API}/appointments/{ob['id']}/reschedule", json={
        "startAt": local(practice.day, 9, 10), "reasonCode": "patient-request"})
    assert moved.status_code == 201, moved.text
    assert moved.json()["overbook"] is True
    another = client("fd").post(f"{API}/appointments", json=_booking(
        practice, "restricted", minute=10, overbook=True,
        appointmentTypeId=str(practice.types["OB"])))
    assert another.status_code == 422  # the moved overbook still counts for everyone else
    assert another.json()["errors"][0]["pointer"] == "/overbook"


def test_reschedule_refuses(client: Any, practice: Practice) -> None:
    a = _book(client, practice)
    other = _book(client, practice, patient="marcus", hour=12)
    url = f"{API}/appointments/{a['id']}/reschedule"
    assert client("ma").post(url, json={"startAt": local(practice.day, 11),
                                        "reasonCode": "x"}).status_code == 403
    no_reason = client("fd").post(url, json={"startAt": local(practice.day, 11)})
    assert no_reason.status_code == 422
    clash = client("fd").post(url, json={"startAt": local(practice.day, 12),
                                         "reasonCode": "patient-request"})
    assert clash.status_code == 409 and _code(clash) == "booking-conflict"
    still = client("fd").get(f"{API}/appointments/{a['id']}").json()
    assert still["status"] == "booked"  # the failed reschedule changed nothing
    assert client("fd-b").post(url, json={"startAt": local(practice.day, 11),
                                          "reasonCode": "x"}).status_code == 404
    client("fd").post(f"{API}/appointments/{other['id']}/cancel", json={"reasonCode": "x"})
    gone = client("fd").post(f"{API}/appointments/{other['id']}/reschedule", json={
        "startAt": local(practice.day, 14), "reasonCode": "x"})
    assert gone.status_code == 409 and gone.json()["currentState"] == "cancelled"


def test_cancel(client: Any, practice: Practice) -> None:
    a = _book(client, practice)
    url = f"{API}/appointments/{a['id']}/cancel"
    assert client("ma").post(url, json={"reasonCode": "x"}).status_code == 403
    assert client("fd").post(url, json={}).status_code == 422
    assert client("fd-b").post(url, json={"reasonCode": "x"}).status_code == 404
    done = client("fd").post(url, json={"reasonCode": "patient-request",
                                        "reasonText": "Feeling better."})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "cancelled"
    assert done.json()["cancellation"]["reasonText"] == "Feeling better."
    again = client("fd").post(url, json={"reasonCode": "patient-request"})
    assert again.status_code == 409 and _code(again) == "invalid-state-transition"
    # The slot is free again.
    assert client("fd").post(f"{API}/appointments",
                             json=_booking(practice, "marcus")).status_code == 201


def test_update_appointment_edits_only_its_text_and_room(client: Any, practice: Practice) -> None:
    """updateAppointment (D61): room, reason for visit, staff note and patient instructions,
    with If-Match; null clears; nothing else is accepted; a booked appointment only."""
    a = _book(client, practice)
    url = f"{API}/appointments/{a['id']}"
    merge = {"Content-Type": "application/merge-patch+json"}
    tag = client("fd").get(url).headers["ETag"]
    change = {"patientInstruction": "Arrive 15 minutes early."}
    assert client("fd").patch(url, json=change, headers=merge).status_code == 428
    stale = client("fd").patch(url, json=change, headers={"If-Match": '"999"', **merge})
    assert stale.status_code == 412 and stale.headers["ETag"] == tag
    assert client("ma").patch(url, json=change, headers={"If-Match": tag, **merge}
                              ).status_code == 403  # clinicians are read-only (D67)
    assert client("fd-b").patch(url, json=change, headers={"If-Match": tag, **merge}
                                ).status_code == 404  # another clinic
    for bad in ({"startAt": local(practice.day, 11)}, {"providerId": str(practice.provider)},
                {"status": "cancelled"}, {"comment": "x" * 2001}):
        refused = client("fd").patch(url, json=bad, headers={"If-Match": tag, **merge})
        assert refused.status_code == 422, bad  # the body is closed (D61)
    elsewhere = client("fd").patch(url, json={"locationId": str(uuid.uuid4())},
                                   headers={"If-Match": tag, **merge})
    assert elsewhere.status_code == 422
    assert elsewhere.json()["errors"][0] == {"in": "body", "pointer": "/locationId",
                                             "code": "invalid-reference"}
    edited = client("fd").patch(url, json={**change, "comment": "Bring the glucose log.",
                                           "reasonForVisit": "Blood pressure check."},
                                headers={"If-Match": tag, **merge})
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["patientInstruction"] == "Arrive 15 minutes early."
    assert body["comment"] == "Bring the glucose log."
    assert body["reasonForVisit"] == "Blood pressure check."
    assert body["locationId"] == str(practice.room)  # absent: unchanged
    assert body["startAt"] == a["startAt"] and body["status"] == "booked"
    new_tag = edited.headers["ETag"]
    assert new_tag != tag and client("fd").get(url).headers["ETag"] == new_tag
    cleared = client("fd").patch(url, json={"locationId": None, "reasonForVisit": None,
                                            "comment": None},
                                 headers={"If-Match": new_tag, **merge})
    assert cleared.status_code == 200, cleared.text
    gone = cleared.json()
    assert "locationId" not in gone and "reasonForVisit" not in gone and "comment" not in gone
    assert gone["patientInstruction"] == "Arrive 15 minutes early."  # kept
    back = client("fd").patch(url, json={"locationId": str(practice.room)},
                              headers={"If-Match": cleared.headers["ETag"], **merge})
    assert back.status_code == 200 and back.json()["locationId"] == str(practice.room)
    assert _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE entity_id = :a AND "
                "patient_id = :p AND action = 'update'", a=a["id"],
                p=practice.patients["kaia"])[0][0] == 3
    cancelled = client("fd").post(f"{url}/cancel", json={"reasonCode": "patient-request"})
    assert cancelled.status_code == 200
    late = client("fd").patch(url, json=change,
                              headers={"If-Match": cancelled.headers["ETag"], **merge})
    assert late.status_code == 409 and _code(late) == "invalid-state-transition"


# ------------------------------------------------------------------------------ status board
def test_the_shared_board_shows_initials_time_and_status_only(client: Any,
                                                             practice: Practice) -> None:
    _book(client, practice)
    params = {"facilityId": str(practice.facility), "date": practice.day.isoformat()}
    shared = client("fd").get(f"{API}/status-board", params=params)
    assert shared.status_code == 200, shared.text
    item = shared.json()["items"][0]
    assert set(item) == {"appointmentId", "initials", "startAt", "status"}
    assert item["initials"] == "KL"
    assert shared.json()["facilityName"] == "Main office (synthetic)"
    display = client("dsp").get(f"{API}/status-board", params={**params, "view": "staff"})
    assert set(display.json()["items"][0]) == set(item)  # DSP always gets the shared view (D47)


def test_the_staff_board(client: Any, practice: Practice) -> None:
    _book(client, practice)
    _book(client, practice, patient="restricted", hour=10)
    cancelled = _book(client, practice, patient="marcus", hour=11)
    client("fd").post(f"{API}/appointments/{cancelled['id']}/cancel", json={"reasonCode": "x"})
    params = {"facilityId": str(practice.facility), "date": practice.day.isoformat(),
              "view": "staff"}
    items = client("ma").get(f"{API}/status-board", params=params).json()["items"]
    assert len(items) == 2  # cancelled visits leave the board
    open_chart, restricted = items
    assert open_chart["patient"]["displayName"] == "Kaia401 Lindgren118"
    assert open_chart["reasonForVisit"] == "Follow-up on headaches."
    assert open_chart["appointmentType"]["code"] == "FU"
    assert restricted["patient"]["restricted"] is True and "reasonForVisit" not in restricted
    assert client("none").get(f"{API}/status-board", params=params).status_code == 403
    assert client("ma").get(f"{API}/status-board", params={
        **params, "facilityId": str(practice.other_facility)}).status_code == 404
    assert client("ma").get(f"{API}/status-board", params={
        "view": "staff"}).status_code == 422  # facilityId is required
    assert client("md-b").get(f"{API}/status-board", params={
        **params, "facilityId": str(practice.facility_b)}).json()["items"] == []


# ----------------------------------------------------------------------- safe retries (T21)
@pytest.mark.skipif(not os.environ.get("OPENBAO_TRANSIT_ADDR")
                    and os.environ.get("REQUIRE_OPENBAO") != "1",
                    reason="OPENBAO_TRANSIT_ADDR not set (the stored response is encrypted)")
def test_a_keyed_booking_is_replayed_not_repeated(client: Any, practice: Practice) -> None:
    key = {"Idempotency-Key": str(uuid.uuid4())}
    body = _booking(practice)
    first = client("fd").post(f"{API}/appointments", json=body, headers=key)
    assert first.status_code == 201, first.text
    replay = client("fd").post(f"{API}/appointments", json=body, headers=key)
    assert replay.status_code == 201 and replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json()["id"] == first.json()["id"]
    reused = client("fd").post(f"{API}/appointments", json=_booking(practice, hour=13),
                               headers=key)
    assert reused.status_code == 422 and _code(reused) == "idempotency-key-reused"
    day = client("fd").get(f"{API}/appointments",
                           params={"date": practice.day.isoformat()}).json()["items"]
    assert len(day) == 1  # booked once
