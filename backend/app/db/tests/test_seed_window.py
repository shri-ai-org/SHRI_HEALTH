"""The demo patients' visits on the 13 working days after the demo day (``demo.book_window``;
Vimal on #85, 7888143872; working days only, #85 8019148512): first the days it picks, for a
reset on a weekday, a Saturday, 24 Dec and 31 Dec; then on a database seeded as a reset seeds
it. Every database test books inside its own transaction and rolls it back, so the other seed
tests never see the copies. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A
from app.db.seed import demo, starter
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import seeded
from app.db.tests.test_seed_demo import RESET_AT

__all__ = ["migrator_engine", "seeded"]      # fixtures, used by name
SJ = demo.CLINIC_ZONE
FIRST, DOCTOR = demo.VISIT_ORDER[0], starter.sid(starter.PRACTITIONER, 3)
#: Reset days far from every other seeded booking (no copy is left out for an overlap), with
#: 25 Dec and 1 Jan on weekdays: Monday 9 Dec 2030, Saturday 7 Dec, Tuesday 24 and 31 Dec.
WEEKDAY, SATURDAY = dt.date(2030, 12, 9), dt.date(2030, 12, 7)
CHRISTMAS_EVE, NEW_YEARS_EVE = dt.date(2030, 12, 24), dt.date(2030, 12, 31)
RESET_DAYS = (WEEKDAY, SATURDAY, CHRISTMAS_EVE, NEW_YEARS_EVE)


def _dec(*days: int) -> list[dt.date]:
    return [dt.date(2030, 12, d) for d in days]


def _jan(*days: int) -> list[dt.date]:
    return [dt.date(2031, 1, d) for d in days]


# ------------------------------------------------------------------------- the days it picks
def test_a_working_day_is_monday_to_friday_and_not_christmas_or_new_years_day() -> None:
    assert demo.CLOSED_DAYS == ((12, 25), (1, 1))
    assert [demo.is_working_day(d) for d in _dec(6, 7, 8, 9, 13)] == [
        True, False, False, True, True]                     # Fri, Sat, Sun, Mon, Fri
    assert not demo.is_working_day(dt.date(2030, 12, 25))   # a Wednesday
    assert not demo.is_working_day(dt.date(2031, 1, 1))     # a Wednesday
    assert all(demo.is_working_day(d) for d in _dec(24, 26) + _jan(2))


@pytest.mark.parametrize(("reset", "expected"), [
    (WEEKDAY, _dec(10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 26, 27)),
    (SATURDAY, _dec(9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 26)),
    (CHRISTMAS_EVE, _dec(26, 27, 30, 31) + _jan(2, 3, 6, 7, 8, 9, 10, 13, 14)),
    (NEW_YEARS_EVE, _jan(2, 3, 6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20)),
])
def test_the_window_is_the_next_13_working_days(reset: dt.date, expected: list[dt.date]) -> None:
    """No Saturday, Sunday, 25 Dec or 1 Jan; 13 of them, as there were 13 copies before."""
    days = demo.window_days(reset)
    assert days == expected and len(days) == demo.WINDOW_WORKING_DAYS == 13
    assert all(d.weekday() < 5 and (d.month, d.day) not in ((12, 25), (1, 1)) for d in days)
    # Every working day of the old window (the 13 calendar days after) is still in it.
    old = (reset + dt.timedelta(days=k) for k in range(1, 14))
    assert {d for d in old if demo.is_working_day(d)} <= set(days)


@pytest.fixture
def db(seeded: None, migrator_engine: Engine) -> Iterator[Session]:
    with Session(migrator_engine) as session:
        session.begin()
        session.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        starter._set_clinic(session, CLINIC_A)
        yield session
        session.rollback()


def _visits(db: Session) -> dict[dt.date, list[tuple[dt.datetime, int]]]:
    """The seed's booked visits by day in San Jose: (start, patient number), in start order."""
    rows = db.execute(text(
        "SELECT a.start, a.subject_patient_id FROM clinical.appointment a WHERE a.status = "
        "'booked' AND a.id::text LIKE :kind ORDER BY a.start, a.id"),
        {"kind": str(sid(demo.APPOINTMENT, 0))[:9] + "%"}).all()
    patients = {sid(demo.PATIENT, n): n for n in demo.VISIT_ORDER}
    by_day: dict[dt.date, list[tuple[dt.datetime, int]]] = defaultdict(list)
    for start, patient in rows:
        by_day[start.astimezone(SJ).date()].append((start, patients[patient]))
    return by_day


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_each_of_the_next_13_working_days_has_the_demo_days_visits_at_the_same_times(
        db: Session) -> None:
    before = _visits(db)
    written = demo.book_window(db, RESET_AT)
    after = _visits(db)
    first = before[demo.DEMO_DAY]
    assert after[demo.DEMO_DAY] == first                      # the demo day is unchanged
    assert [n for _, n in first] == list(demo.VISIT_ORDER)
    clock = {n: s.astimezone(SJ).time() for s, n in first}
    days = demo.window_days(demo.DEMO_DAY)
    assert sorted(d for d in after if d != demo.DEMO_DAY) == days     # no other day booked
    assert written == sum(len(after[d]) for d in days)
    for day in days:
        visits = after[day]
        assert visits[0][1] == FIRST, day                      # Lorraine first, every day
        assert all(s.astimezone(SJ).time() == clock[n] for s, n in visits), day
        assert len(visits) >= 6, day                          # server_check's "visits today"
    copied = [n for n in demo.VISIT_ORDER if n != demo.BOOKS_ONLINE]
    left_out = {(d, n) for d in days for n in copied} - {(d, n) for d in days for _, n in after[d]}
    # Only where a visit the seed books elsewhere is in the way (pack 2's revisits).
    assert len(left_out) <= 4, sorted(left_out)
    assert not [d for d in days if demo.BOOKS_ONLINE in [n for _, n in after[d]]]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_james_wilson_keeps_one_upcoming_visit_so_he_can_book_online(db: Session) -> None:
    """Minalini and Vimal on #85, 2 Jan: the portal allows 2 upcoming visits, so with every copy
    James could neither book nor move a visit online. He keeps only his visit on the demo day."""
    james = demo.todays_patients()[demo.BOOKS_ONLINE]
    assert (james.given, james.family) == ("James", "Wilson")
    assert demo.BOOKS_ONLINE in demo.VISIT_ORDER
    demo.book_window(db, RESET_AT)
    upcoming = db.execute(text(
        "SELECT a.id FROM clinical.appointment a WHERE a.subject_patient_id = :p AND "
        "a.status = 'booked' AND a.start > :now"),
        {"p": sid(demo.PATIENT, demo.BOOKS_ONLINE), "now": RESET_AT}).scalars().all()
    assert upcoming == [sid(demo.APPOINTMENT, demo.BOOKS_ONLINE)]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_copy_keeps_the_type_provider_room_and_reason_and_has_its_own_ids(
        db: Session) -> None:
    demo.book_window(db, RESET_AT)
    day = demo.window_days(demo.DEMO_DAY)[4]
    n = demo.window_n(day, FIRST)
    rows = db.execute(text(
        "SELECT a.id, a.status, a.ext_appointment_type_id, a.ext_facility_id, "
        "a.minutes_duration, (SELECT r.reason_code_text FROM clinical.appointment_reason r "
        "WHERE r.appointment_id = a.id), array_agg(x.id ORDER BY x.id) AS parts FROM "
        "clinical.appointment a JOIN clinical.appointment_participant x ON x.appointment_id = "
        "a.id WHERE a.id IN (:first, :copy) GROUP BY a.id ORDER BY a.id"),
        {"first": sid(demo.APPOINTMENT, FIRST), "copy": sid(demo.APPOINTMENT, n)}).all()
    first, copy = sorted(rows, key=lambda r: r.id != sid(demo.APPOINTMENT, FIRST))
    assert copy[1:6] == first[1:6]                             # status, type, facility, ...
    assert sorted(copy.parts) == sorted([sid(demo.A_PATIENT, n), sid(demo.A_PROVIDER, n),
                                         sid(demo.A_LOCATION, n)])


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_copy_that_would_overlap_is_left_out_and_a_rerun_books_nothing(db: Session) -> None:
    day, after = demo.window_days(demo.DEMO_DAY)[2:4]
    first = db.get_one(demo.M["appointment"], sid(demo.APPOINTMENT, FIRST))
    start = dt.datetime.combine(day, first.start.astimezone(SJ).time(), tzinfo=SJ)
    other = next(n for n in demo.VISIT_ORDER if n != FIRST)
    db.execute(text(                         # another patient already with demo.doctor then
        "INSERT INTO clinical.appointment (id, tenant_id, status, subject_patient_id, start, "
        "\"end\", minutes_duration, created) VALUES (:a, :t, 'booked', :p, :s, :e, 10, now())"),
        {"a": sid(99, 7001), "t": CLINIC_A, "p": sid(demo.PATIENT, other), "s": start,
         "e": start + dt.timedelta(minutes=10)})
    db.execute(text(
        "INSERT INTO clinical.appointment_participant (id, tenant_id, appointment_id, "
        "actor_practitioner_id, required, status) VALUES (:x, :t, :a, :d, 'required', "
        "'accepted')"), {"x": sid(99, 7002), "t": CLINIC_A, "a": sid(99, 7001), "d": DOCTOR})
    demo.book_window(db, RESET_AT)
    assert db.get(demo.M["appointment"], sid(demo.APPOINTMENT, demo.window_n(day, FIRST))) is None
    assert db.get(demo.M["appointment"], sid(demo.APPOINTMENT, demo.window_n(
        after, FIRST))) is not None
    assert demo.book_window(db, RESET_AT) == 0


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_an_up_after_the_list_changes_leaves_out_a_visit_whose_time_is_taken(
        db: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Vimal on #85 (8189300965): a release that adds a patient to today's list, without a
    reset, over a visit already at that time, stopped the seed on the double-booking constraint.
    Now that visit is left out with one line naming no patient, the visit already there stays
    where it is, and the rest of the list is still booked."""
    today = demo.todays_patients()
    first = db.get_one(demo.M["appointment"], sid(demo.APPOINTMENT, FIRST))
    at = first.start
    clash, free = (replace(p, visit=today[FIRST].visit) for p in demo.population()[:2])
    later = at + dt.timedelta(days=400)
    monkeypatch.setattr(demo, "VISIT_ORDER", (*demo.VISIT_ORDER, clash.n, free.n))
    monkeypatch.setattr(demo, "todays_patients", lambda: {**today, clash.n: clash, free.n: free})
    monkeypatch.setattr(demo, "_todays_starts", lambda now: {clash.n: at, free.n: later})
    with caplog.at_level(logging.WARNING, logger="app.db.seed.demo"):
        demo.load_demo(db, RESET_AT)
    assert db.get(demo.M["appointment"], sid(demo.APPOINTMENT, clash.n)) is None
    assert db.get_one(demo.M["appointment"], sid(demo.APPOINTMENT, free.n)).start == later
    db.refresh(first)
    assert first.start == at and first.status == "booked"
    lines = [r.getMessage() for r in caplog.records if r.name == "app.db.seed.demo"]
    assert lines == [f"Today's visit {clash.n} left out: its time is taken. A reset is needed."]
    assert clash.given not in lines[0] and clash.family not in lines[0]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_no_copy_starts_in_the_past(db: Session) -> None:
    later = RESET_AT + dt.timedelta(days=4)
    demo.book_window(db, later)
    by_day = _visits(db)
    days = demo.window_days(demo.DEMO_DAY)
    assert all(by_day.get(d, []) == [] for d in days if d < later.astimezone(SJ).date())
    assert by_day[days[-1]] and all(s > later for d in days for s, _ in by_day.get(d, []))


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_server_check_holds_on_every_day_of_the_window(db: Session) -> None:
    """Every demo check that passes on the demo day passes on each of the next 13 working days,
    so a deploy on any of them needs no reset; the window's own two checks among them."""
    from app.db.tools import server_check as sc

    demo.book_window(db, RESET_AT)
    conn = db.connection()
    passing = {c.name for c, v in sc.run(conn, sc.demo_checks(demo.DEMO_DAY)) if c.passes(v)}
    assert {"visits today with demo.doctor (the clinic's day)",
            "Lorraine Harrington's visit is the first of today's seeded visits"} <= passing
    failing: dict[int, list[str]] = {}
    for k, day in enumerate(demo.window_days(demo.DEMO_DAY), start=1):
        failed = sorted(c.name for c, v in sc.run(conn, sc.demo_checks(day))
                        if c.name in passing and not c.passes(v))
        if failed:
            failing[k] = failed
    assert failing == {}


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_reset_on_any_day_books_the_first_visit_at_7_05_on_each_working_day_and_no_other(
        db: Session, reset: dt.date) -> None:
    """The audit's case (#85 7999177333): a reset at 06:55 books the first visit (Linda then,
    Lorraine since 29 Dec) at 07:05. The demo day's
    visits are moved to ``reset`` (same order and spacing) as that reset would book them; every
    copy is then on a working day, and every working day has all of them but James Wilson's
    (``demo.BOOKS_ONLINE``), the first at 07:05."""
    ids = [sid(demo.APPOINTMENT, n) for n in demo.VISIT_ORDER]
    first = db.get_one(demo.M["appointment"], sid(demo.APPOINTMENT, FIRST))
    shift = dt.datetime.combine(reset, dt.time(7, 5), SJ) - first.start
    db.execute(text('UPDATE clinical.appointment SET start = start + :d, "end" = "end" + :d '
                    "WHERE id = ANY(:ids)"), {"d": shift, "ids": ids})
    db.expire_all()
    reset_at = dt.datetime.combine(reset, dt.time(6, 55), SJ)
    written = demo.book_window(db, reset_at)
    by_day = _visits(db)
    days = demo.window_days(reset)
    copies = {d: v for d, v in by_day.items() if d > reset}
    copied = [n for n in demo.VISIT_ORDER if n != demo.BOOKS_ONLINE]   # James keeps one visit
    assert sorted(copies) == days and written == len(days) * len(copied)
    assert all(demo.is_working_day(d) for d in copies)
    for day in days:
        visits = copies[day]
        assert [n for _, n in visits] == copied, day
        assert visits[0][0] == dt.datetime.combine(day, dt.time(7, 5), SJ), day
    assert demo.book_window(db, reset_at) == 0                 # a rerun books nothing more
