"""Robert Miller's visit today (app.db.seed.visit_today, #635 Stage 2): checked in and roomed,
his vitals, a recording consent naming the visit, a new HbA1c to review, and free follow-up
times. Each database test writes in one transaction and rolls it back, so his demo-day visit
stays booked for every other test on the shared database. Synthetic data only."""
from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed import demo, stroke, visit_today
from app.db.seed.cohort import WORK_ITEM
from app.db.seed.history import DOCTOR, DOCTOR_USER, EXAM_ROOM, FRONT_DESK_USER, MA_USER
from app.db.seed.starter import SCHEDULE, sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_cohort import seed_all
from app.db.tests.test_seed_history import _as_migrator

__all__ = ["migrator_engine"]       # a fixture, used by name
ZONE = demo.CLINIC_ZONE
ROBERT = sid(demo.PATIENT, 2)
APPOINTMENT = sid(demo.APPOINTMENT, 2)


def _at(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ZONE)


def test_the_steps_come_just_before_the_reset_or_the_visit() -> None:
    day = dt.date(2026, 12, 22)
    minutes = [-15, -9, -6]
    for now, start, anchor in ((_at(day, 9), _at(day, 9, 40), _at(day, 9)),
                               (_at(day, 11), _at(day, 9, 40), _at(day, 9, 40))):
        times = visit_today.step_times(now, start)
        assert times == tuple(anchor + dt.timedelta(minutes=m) for m in minutes)


def test_a_reset_just_after_midnight_keeps_the_steps_on_the_day() -> None:
    day = dt.date(2026, 12, 22)
    times = visit_today.step_times(_at(day, 0, 4), _at(day, 0, 30))
    assert times is not None
    assert all(t.astimezone(ZONE).date() == day for t in times)
    assert list(times) == sorted(times) and times[-1] <= _at(day, 0, 4)


def test_a_visit_on_another_day_is_left_booked() -> None:
    day = dt.date(2026, 12, 22)
    assert visit_today.step_times(_at(day, 9), _at(day + dt.timedelta(days=1), 9, 40)) is None


def test_a_suite_running_across_midnight_keeps_the_reset_on_the_demo_day(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The seed fixed the demo day at import; a test reached after midnight in San Jose still
    writes today's visit on that day, not the next."""
    yesterday = dt.datetime.now(dt.UTC).astimezone(ZONE).date() - dt.timedelta(days=1)
    monkeypatch.setattr(demo, "DEMO_DAY", yesterday)
    assert _reset_time().astimezone(ZONE).date() == yesterday
    assert visit_today.step_times(_reset_time(), _at(yesterday, 9, 40)) is not None


@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    seed_all(migrator_engine, monkeypatch)
    yield


def _reset_time() -> dt.datetime:
    """The clock, kept on the demo day: the seed fixed ``demo.DEMO_DAY`` when it was imported,
    so a suite that runs across midnight in San Jose (13:30 IST) would otherwise ask for
    today's visit on the next day, and find none. The last minute of the demo day stands in."""
    now = dt.datetime.now(dt.UTC)
    if now.astimezone(ZONE).date() == demo.DEMO_DAY:
        return now
    return _at(demo.DEMO_DAY, 23, 59)


def _rolled_back[T](body: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """``body`` after the layer's writes, in one transaction that is then rolled back."""
    async def go() -> T:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                async with db.begin() as tx:
                    await visit_today.write(db, _reset_time())
                    found = await body(db)
                    await tx.rollback()
                    return found
        finally:
            await engine.dispose()
    return asyncio.run(go())


async def _rows(db: AsyncSession, sql: str, **params: Any) -> list[Any]:
    return list((await db.execute(text(sql), params)).all())


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_he_is_checked_in_and_roomed_and_waits_for_the_clinician(seeded: None) -> None:
    async def body(db: AsyncSession) -> dict[str, Any]:
        return {
            "status": (await _rows(db, "SELECT status FROM clinical.appointment WHERE id = :a",
                                   a=APPOINTMENT))[0][0],
            "steps": await _rows(db, "SELECT step, user_id, location_id, occurred_at FROM "
                                 "admin.visit_flow_event WHERE appointment_id = :a "
                                 "ORDER BY occurred_at", a=APPOINTMENT),
            "visit": await _rows(db, "SELECT e.id, e.status, e.period_start, "
                                 "(SELECT r.reason_code_text FROM clinical.encounter_reason r "
                                 " WHERE r.encounter_id = e.id) AS reason, "
                                 "(SELECT array_agg(p.individual_practitioner_id) FROM "
                                 " clinical.encounter_participant p WHERE p.encounter_id = e.id) "
                                 "AS performers, "
                                 "(SELECT array_agg(l.location_id) FROM "
                                 " clinical.encounter_location l WHERE l.encounter_id = e.id "
                                 " AND l.status = 'active') AS rooms, "
                                 "(SELECT count(*) FROM clinical.composition c "
                                 " WHERE c.encounter_id = e.id) AS notes "
                                 "FROM clinical.encounter e WHERE e.appointment_id = :a "
                                 "AND e.status <> 'entered-in-error'", a=APPOINTMENT),
            "now": (await _rows(db, "SELECT now()"))[0][0]}

    found = _rolled_back(body)
    assert found["status"] == "checked-in"
    steps = found["steps"]
    assert [(s.step, s.user_id, s.location_id) for s in steps] == [
        ("checked-in", FRONT_DESK_USER, None), ("roomed", MA_USER, EXAM_ROOM)]
    assert steps[-1].occurred_at <= found["now"]
    [visit] = found["visit"]
    assert visit.status == "triaged" and visit.period_start == steps[0].occurred_at
    assert visit.reason == demo.DEMO_DAY_REASONS[2]
    assert visit.performers == [DOCTOR] and visit.rooms == [EXAM_ROOM]
    assert visit.notes == 0                              # "Draft with AI" starts live


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_lorraine_is_checked_in_and_roomed_first_in_the_second_exam_room(seeded: None) -> None:
    """The first of today's visits (Vimal's list on #85, 29 Dec), the same way as Robert's: her
    own steps and room rows, exam 2, her reason, vitals and recording consent, before his."""
    lorraine = sid(demo.APPOINTMENT, visit_today.LORRAINE)

    async def body(db: AsyncSession) -> dict[str, Any]:
        return {
            "status": (await _rows(db, "SELECT status FROM clinical.appointment WHERE id = :a",
                                   a=lorraine))[0][0],
            "steps": await _rows(db, "SELECT id, step, location_id, occurred_at FROM "
                                 "admin.visit_flow_event WHERE appointment_id = :a "
                                 "ORDER BY occurred_at", a=lorraine),
            "robert": await _rows(db, "SELECT occurred_at FROM admin.visit_flow_event WHERE "
                                  "appointment_id = :a ORDER BY occurred_at", a=APPOINTMENT),
            "visit": await _rows(db, "SELECT e.status, (SELECT r.reason_code_text FROM "
                                 "clinical.encounter_reason r WHERE r.encounter_id = e.id) AS "
                                 "reason, (SELECT count(*) FROM clinical.observation o WHERE "
                                 "o.encounter_id = e.id) AS vitals, (SELECT count(*) FROM "
                                 "clinical.consent c WHERE c.ext_encounter_id = e.id AND "
                                 "c.ext_kind = 'ambient-recording') AS consents, (SELECT "
                                 "l.name FROM clinical.location l WHERE l.id = :room) AS room "
                                 "FROM clinical.encounter e WHERE e.appointment_id = :a "
                                 "AND e.status <> 'entered-in-error'",
                                 a=lorraine, room=visit_today.EXAM_ROOM_2)}

    found = _rolled_back(body)
    assert found["status"] == "checked-in"
    assert [(s.id, s.step, s.location_id) for s in found["steps"]] == [
        (sid(visit_today.TODAY_STEP, 3), "checked-in", None),
        (sid(visit_today.TODAY_STEP, 4), "roomed", visit_today.EXAM_ROOM_2)]
    assert found["steps"][0].occurred_at < found["robert"][0].occurred_at   # seen first
    [visit] = found["visit"]
    assert (visit.status, visit.reason) == ("triaged", stroke.TODAY[visit_today.LORRAINE][2])
    assert visit.vitals == len(visit_today.lorraine_vitals()) and visit.consents == 1
    assert visit.room.endswith(", exam 2") and EXAM_ROOM != visit_today.EXAM_ROOM_2


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_four_patients_wait_in_rooms_of_their_own_and_one_is_with_the_doctor(
        seeded: None) -> None:
    """Vimal's list of 30 Dec, item 1: after a reset several data-rich patients are already in,
    Lorraine first, each in a room of their own with a different wait, and Leonard Haskins is
    with the doctor (the step ``with-provider``, the encounter ``in-progress``, no note yet)."""
    async def body(db: AsyncSession) -> list[Any]:
        return await _rows(db, "SELECT a.id AS appointment, a.status, e.status AS visit, "
                           "l.location_id AS room, (SELECT max(s.occurred_at) FROM "
                           "admin.visit_flow_event s WHERE s.appointment_id = a.id AND "
                           "s.step = 'roomed') AS roomed, (SELECT array_agg(s.step ORDER BY "
                           "s.occurred_at) FROM admin.visit_flow_event s WHERE "
                           "s.appointment_id = a.id) AS steps, (SELECT count(*) FROM "
                           "clinical.composition c WHERE c.encounter_id = e.id) AS notes "
                           "FROM clinical.appointment a JOIN clinical.encounter e ON "
                           "e.appointment_id = a.id AND e.status <> 'entered-in-error' "
                           "JOIN clinical.encounter_location l ON l.encounter_id = e.id AND "
                           "l.status = 'active' WHERE a.id = ANY(:a)",
                           a=[sid(demo.APPOINTMENT, t.patient) for t in visit_today.VISITS])

    rows = {r.appointment: r for r in _rolled_back(body)}
    by_patient = {t.patient: rows[sid(demo.APPOINTMENT, t.patient)] for t in visit_today.VISITS}
    assert len(by_patient) == 4 and {r.status for r in rows.values()} == {"checked-in"}
    assert len({r.room for r in rows.values()}) == 4                  # a room of their own
    assert len({r.roomed for r in rows.values()}) == 4                # each wait differs
    # At a reset every visit counts back from the reset (today's visits start after it), so
    # the waits follow the minutes: Lorraine waits longest of those waiting for the doctor.
    rooming = {t.patient: t.minutes[1] for t in visit_today.VISITS if not t.with_provider}
    assert sorted(rooming, key=rooming.__getitem__, reverse=True) == [
        visit_today.LORRAINE, visit_today.ROBERT, visit_today.LINDA]
    leonard = by_patient[visit_today.LEONARD]
    assert (leonard.visit, leonard.steps, leonard.notes) == (
        "in-progress", ["checked-in", "roomed", "with-provider"], 0)
    assert leonard.room == visit_today.EXAM_ROOM_4
    for n in (visit_today.LORRAINE, visit_today.ROBERT, visit_today.LINDA):
        assert (by_patient[n].visit, by_patient[n].steps) == ("triaged", ["checked-in", "roomed"])


def test_the_doctor_arrives_after_rooming_even_just_after_midnight() -> None:
    """The doctor's time is worked out with the other steps, so a reset in the clinic's first
    minutes still keeps check-in, rooming, the consent and the doctor in that order."""
    day = demo.DEMO_DAY
    leonard = next(t for t in visit_today.VISITS if t.with_provider)
    assert leonard.with_provider is not None
    times = visit_today.step_times(_at(day, 0, 20), _at(day, 9, 0),
                                   leonard.minutes + (leonard.with_provider[1],))
    assert times is not None and list(times) == sorted(times)
    assert times[0] >= _at(day, 0, 0)


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_his_vitals_at_rooming_show_bmi(seeded: None) -> None:
    async def body(db: AsyncSession) -> list[Any]:
        return await _rows(db, "SELECT o.code_code, o.value_quantity_value, "
                           "o.value_quantity_code, o.effective_date_time, s.occurred_at "
                           "FROM clinical.observation o JOIN clinical.encounter e "
                           "ON e.id = o.encounter_id JOIN admin.visit_flow_event s "
                           "ON s.appointment_id = e.appointment_id AND s.step = 'roomed' "
                           "WHERE e.appointment_id = :a ORDER BY o.code_code", a=APPOINTMENT)

    rows = _rolled_back(body)
    assert {r.code_code: (r.value_quantity_value, r.value_quantity_code) for r in rows} == {
        "85354-9": (None, None),                         # blood pressure: two components
        "8867-4": (Decimal(71), "/min"), "29463-7": (Decimal(199), "[lb_av]"),
        "8302-2": (Decimal(70), "[in_i]"), "8310-5": (Decimal("98.4"), "[degF]"),
        "59408-5": (Decimal(97), "%"), "9279-1": (Decimal(16), "/min"),
        "39156-5": (Decimal("28.6"), "kg/m2")}            # from 199 lb and 70 in (#694)
    assert {r.effective_date_time for r in rows} == {rows[0].occurred_at}


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_his_recording_consent_names_todays_visit_and_counts_for_it(seeded: None) -> None:
    """The ambient draft's own check (ai.ambient.require_consent): his, agreed after the visit
    started, a permit, and nothing recorded after it withdraws it."""
    async def body(db: AsyncSession) -> list[Any]:
        return await _rows(db, "SELECT c.status, c.provision_type, c.ext_signature_method, "
                           "c.date_time, c.created_by_user_id, e.period_start, "
                           "(SELECT count(*) FROM clinical.consent n WHERE n.patient_id = "
                           " c.patient_id AND n.ext_kind = c.ext_kind AND n.created_at > "
                           " c.created_at) AS later "
                           "FROM clinical.consent c JOIN clinical.encounter e "
                           "ON e.id = c.ext_encounter_id WHERE c.patient_id = :p "
                           "AND c.ext_kind = 'ambient-recording' AND e.appointment_id = :a",
                           p=ROBERT, a=APPOINTMENT)

    [consent] = _rolled_back(body)
    assert (consent.status, consent.provision_type, consent.ext_signature_method) == (
        "active", "permit", "verbal")
    assert consent.created_by_user_id == MA_USER
    assert consent.date_time >= consent.period_start and consent.later == 0


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_new_hba1c_waits_for_review(seeded: None) -> None:
    async def body(db: AsyncSession) -> dict[str, Any]:
        report = sid(visit_today.TODAY_REPORT, 1)
        return {
            "report": await _rows(db, "SELECT r.status, r.issued, r.effective_date_time, "
                                  "o.value_quantity_value, o.value_quantity_code, s.authored_on, "
                                  "a.start AS visit FROM clinical.diagnostic_report r "
                                  "JOIN clinical.diagnostic_report_result x "
                                  "ON x.diagnostic_report_id = r.id JOIN clinical.observation o "
                                  "ON o.id = x.observation_id JOIN clinical.service_request s "
                                  "ON s.id = :o JOIN clinical.encounter e ON e.id = r.encounter_id "
                                  "JOIN clinical.appointment a ON a.id = e.appointment_id "
                                  "WHERE r.id = :r",
                                  r=report, o=sid(visit_today.TODAY_ORDER, 1)),
            "reviewed": await _rows(db, "SELECT 1 FROM admin.result_acknowledgement "
                                    "WHERE diagnostic_report_id = :r", r=report),
            "item": await _rows(db, "SELECT item_type, status, assigned_user_id, "
                                "diagnostic_report_id FROM admin.work_item WHERE id = :i",
                                i=sid(WORK_ITEM, visit_today.REVIEW_ITEM))}

    found = _rolled_back(body)
    [r] = found["report"]
    drawn = _at(demo.DEMO_DAY - dt.timedelta(days=7), 8)
    assert r.status == "final" and r.effective_date_time == drawn
    assert r.issued == drawn + dt.timedelta(hours=4)
    assert (r.value_quantity_value, r.value_quantity_code) == (Decimal("6.9"), "%")
    assert r.visit.astimezone(ZONE).date() == visit_today.ORDERED_AT
    assert found["reviewed"] == []
    report = sid(visit_today.TODAY_REPORT, 1)
    assert [tuple(i) for i in found["item"]] == [("result-review", "open", DOCTOR_USER, report)]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_second_run_writes_nothing(seeded: None) -> None:
    async def body(db: AsyncSession) -> int:
        return await visit_today.write(db, _reset_time())

    assert _rolled_back(body) == 0


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_doctor_has_free_times_for_each_revisit_interval(seeded: None) -> None:
    """1 week, 2 weeks, 1 month and 3 months after the demo day: the main-office schedule's
    all-day rule for that weekday, with no end date, and the day nowhere near full."""
    day = demo.DEMO_DAY
    month = (day.replace(day=1) + dt.timedelta(days=32)).replace(day=min(day.day, 28))
    later = [day + dt.timedelta(days=7), day + dt.timedelta(days=14), month,
             day + dt.timedelta(days=91)]

    async def body(db: AsyncSession) -> list[tuple[int, int]]:
        found = []
        for d in later:
            rules = (await _rows(db, "SELECT count(*) FROM admin.schedule_availability_rule "
                                 "WHERE schedule_id = :s AND day_of_week = :w AND start_time = "
                                 "'00:00' AND effective_to IS NULL AND effective_from <= :d",
                                 s=sid(SCHEDULE, 31), w=demo.DAYS_OF_WEEK[d.weekday()],
                                 d=d))[0][0]
            booked = (await _rows(db, "SELECT count(*) FROM clinical.appointment a JOIN "
                                  "clinical.appointment_participant p ON p.appointment_id = a.id "
                                  "WHERE p.actor_practitioner_id = :doc AND a.status NOT IN "
                                  "('cancelled', 'entered-in-error') AND "
                                  "(a.start AT TIME ZONE :z)::date = :d",
                                  doc=DOCTOR, z=ZONE.key, d=d))[0][0]
            found.append((rules, booked))
        return found

    assert all(rules == 1 and booked < 10 for rules, booked in _rolled_back(body))
