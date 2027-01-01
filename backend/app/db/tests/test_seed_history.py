"""The demo patients' clinical history (app.db.seed.history): loaded as shri_migrator through the
fhir_store helpers after the demo layer, re-runnable, and what the doctor's screens read back
through the API as the demo clinic's doctor. Synthetic data only."""
from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.deps import CLINIC_A, DEV_USER_HEADER, DEV_USERS
from app.db.seed import demo, history
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, TEST_DATABASE_URL, sync_url
from app.db.tests.test_seed import migrator_engine
from app.main import create_app

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["migrator_engine"]       # a fixture, used by name

COUNTS = """
SELECT (SELECT count(*) FROM clinical.condition WHERE subject_patient_id = :p),
       (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = :p),
       (SELECT count(*) FROM clinical.medication_request WHERE subject_patient_id = :p
          AND intent = 'plan'),   -- the history's list; linda.py adds a signed one
       (SELECT count(*) FROM clinical.encounter WHERE subject_patient_id = :p
          AND status = 'finished'),
       (SELECT count(*) FROM clinical.observation o WHERE subject_patient_id = :p
          AND NOT EXISTS (SELECT 1 FROM clinical.observation_category k     -- results.py's
                           WHERE k.observation_id = o.id
                             AND k.category_code IN ('laboratory', 'imaging'))),
       (SELECT count(*) FROM clinical.family_member_history WHERE patient_id = :p),
       (SELECT count(*) FROM clinical.procedure WHERE subject_patient_id = :p),
       (SELECT count(*) FROM clinical.composition WHERE subject_patient_id = :p
          AND status = 'final'),
       (SELECT count(*) FROM clinical.immunization WHERE patient_id = :p
          AND status = 'completed')
"""


@pytest.fixture(autouse=True)
def _test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)


def _as_migrator() -> AsyncEngine:
    engine = create_async_engine(sync_url(), poolclass=NullPool)  # psycopg 3 does both

    @event.listens_for(engine.sync_engine, "connect")
    def _role(dbapi_connection: Any, _record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("SET ROLE shri_migrator")
        cursor.close()
        dbapi_connection.commit()

    return engine


def _load() -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await history.load_history(engine)
        finally:
            await engine.dispose()
    return asyncio.run(go())


@pytest.fixture
def seeded(migrator_engine: Engine) -> Iterator[None]:
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    yield


def _counts(admin: Engine, n: int) -> tuple[int, ...]:
    with admin.connect() as c:
        return tuple(c.execute(text(COUNTS), {"p": sid(demo.PATIENT, n)}).one())


def _listed(h: history.History) -> int:
    """The reported medications the history records: none written in the clinic (Robert
    Miller's metformin is a signed prescription, seed/cohort.py)."""
    return sum(1 for m in h.medications if m.reported)


def _observations(n: int, h: history.History) -> int:
    """Each reading's vitals (a visit's adds height and BMI, #694), and the two social history
    answers."""
    days = {v.day for v in h.visits}
    return 2 + sum(3 + (r.spo2 is not None) + (r.temperature_f is not None)
                   + (r.respiratory_rate is not None) + 2 * (r.day in days)
                   for r in history.VITALS[n])


def _expected(n: int, h: history.History) -> tuple[int, ...]:
    """problems and visit diagnoses, allergies, meds, finished visits (the doctor's, and a
    nurse visit for every other reading), observations, family, surgery and coded exams,
    signed notes, immunizations."""
    return (len(h.problems) + sum(len(v.diagnoses) for v in h.visits), len(h.allergies),
            0 if h.prescribed else _listed(h), len(history.VITALS[n]),
            _observations(n, h), len(h.family),
            len(h.surgeries) + len(h.exams), len(h.visits), len(h.vaccines))


def test_the_last_follow_up_stays_open_when_todays_visit_was_left_out() -> None:
    """Vimal on #940: a patient added to today's list without a reset, whose visit
    ``demo._appointment`` left out (its time taken), has no demo-day appointment, so the last
    past visit's follow-up is recorded as open instead of naming a visit that doesn't exist."""
    n, h = next((n, h) for n, h in history.HISTORY.items() if h.last_follow_up is None)
    last = h.visits[-1]
    months, booked, declined = history.last_follow_up(h, last, n, today_booked=True)
    assert booked == sid(demo.APPOINTMENT, n) and declined is None and months >= 1
    assert history.follow_up_status(booked, declined) == "booked"
    months, booked, declined = history.last_follow_up(h, last, n, today_booked=False)
    assert booked is None and declined is None and months >= 1
    assert history.follow_up_status(booked, declined) == "open"
    # A history that records the patient declining keeps its reason, booked or not.
    n, h = next((n, h) for n, h in history.HISTORY.items() if h.last_follow_up is not None)
    assert h.last_follow_up is not None
    interval, reason = h.last_follow_up
    for today in (True, False):
        months, booked, declined = history.last_follow_up(h, h.visits[-1], n, today)
        assert (months, booked, declined) == (interval, None, reason)
        assert history.follow_up_status(booked, declined) == "declined"


def test_each_history_patient_has_a_vitals_series() -> None:
    """Six to eight readings in the year before the demo (20 Nov), oldest first, one on each
    visit's day (with its temperature) and none in the future; SpO2 only for asthma and COPD.
    Robert Miller's also go back to his first visit, in November 2023."""
    asthma_or_copd = {n for n, h in history.HISTORY.items()
                      if any((c.code.code or "")[:3] in ("J44", "J45") for c in h.problems)}
    assert set(history.VITALS) == set(history.HISTORY) and asthma_or_copd == {4, 7}
    for n, readings in history.VITALS.items():
        days = [r.day for r in readings]
        in_the_year = [d for d in days if d >= dt.date(2025, 11, 20)]
        assert 6 <= len(in_the_year) <= 8 and days == sorted(set(days)), n
        first = dt.date(2023, 11, 14) if n == 2 else dt.date(2025, 11, 1)
        assert all(first <= d < dt.date(2026, 11, 11) for d in days), n
        visits = {v.day for v in history.HISTORY[n].visits}
        assert visits <= set(days), n
        assert all((r.temperature_f is not None) == (r.day in visits) for r in readings), n
        assert all((r.respiratory_rate is not None) == (r.day in visits) for r in readings), n
        assert all((r.spo2 is not None) == (n in asthma_or_copd) for r in readings), n


def test_the_trends_fit_the_conditions() -> None:
    def first_last(n: int, value: Any, since: dt.date = dt.date(2025, 11, 1)) -> tuple[Any, Any]:
        readings = [r for r in history.VITALS[n] if r.day >= since]
        return value(readings[0]), value(readings[-1])

    systolic = first_last(2, lambda r: r.bp[0])        # from December 2025, on treatment
    assert systolic[0] >= 140 > 130 >= systolic[1]                   # to goal on treatment
    assert first_last(2, lambda r: r.weight_lb)[1] < first_last(2, lambda r: r.weight_lb)[0]
    # Before it, from November 2023: blood pressure and weight drift up after he retires.
    before = [r for r in history.VITALS[2] if r.day <= dt.date(2025, 12, 9)]
    assert [r.bp[0] for r in before] == sorted(r.bp[0] for r in before)
    assert before[0].bp == (132, 82) and before[-1].bp == (148, 90)
    assert first_last(4, lambda r: r.spo2) == (95, 98)                 # the controller
    rates = first_last(6, lambda r: r.heart_rate)
    assert rates[1] <= rates[0] - 10                                   # propranolol
    lowest = min(history.VITALS[7], key=lambda r: r.spo2 or 100)
    assert lowest.day == dt.date(2026, 2, 17) and lowest.spo2 == 89   # the exacerbation


def test_each_demo_patient_gets_their_history_once(seeded: None,
                                                   admin_engine: Engine) -> None:
    nothing = (0,) * 9
    expected = {p.n: _expected(p.n, history.HISTORY[p.n]) if p.history else nothing
                for p in demo.PATIENTS}           # 1, the demo visit's patient, and 8 to 12
    assert {n: _counts(admin_engine, n) for n in expected} == expected
    assert _load() == 0                                 # a second run changes nothing
    assert {n: _counts(admin_engine, n) for n in expected} == expected


def test_every_history_row_is_the_demo_clinics_and_the_doctors(seeded: None,
                                                               admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        notes = c.execute(text(
            "SELECT DISTINCT n.tenant_id, a.party_practitioner_id FROM clinical.composition n "
            "JOIN clinical.composition_attester a ON a.composition_id = n.id "
            "WHERE n.subject_patient_id = ANY(:ps)"),
            {"ps": [sid(demo.PATIENT, n) for n in history.HISTORY]}).all()
    assert notes == [(CLINIC_A, history.DOCTOR)]


def test_every_past_visit_was_booked_checked_in_and_out(seeded: None,
                                                        admin_engine: Engine) -> None:
    """As the live visit leaves it: a fulfilled booking with its reason, the four visit steps,
    the exam room, and a follow-up request booked as the next visit (or declined)."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT a.status, (SELECT count(*) FROM clinical.appointment_reason r "
            "  WHERE r.appointment_id = a.id) AS reasons, "
            "(SELECT string_agg(v.step, ',' ORDER BY v.occurred_at) "
            "  FROM admin.visit_flow_event v WHERE v.appointment_id = a.id) AS steps, "
            "(SELECT count(*) FROM clinical.encounter_location l WHERE l.encounter_id = e.id) "
            "  AS rooms, f.status AS follow_up "
            "FROM clinical.appointment a JOIN clinical.encounter e ON e.appointment_id = a.id "
            "JOIN clinical.encounter_follow_up f ON f.encounter_id = e.id "
            "WHERE a.subject_patient_id = ANY(:ps)"),
            {"ps": [sid(demo.PATIENT, n) for n in history.HISTORY]}).all()
    assert len(rows) == sum(len(h.visits) for h in history.HISTORY.values())
    assert {(r.status, r.reasons, r.steps, r.rooms) for r in rows} == {
        ("fulfilled", 1, "checked-in,roomed,with-provider,checked-out", 1)}
    declined = [r for r in rows if r.follow_up == "declined"]
    assert len(declined) == sum(h.last_follow_up is not None
                                for h in history.HISTORY.values())


def test_the_restricted_chart_has_its_label_and_provenance(seeded: None,
                                                           admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT p.id, pv.reason_text, pv.created_by_user_id FROM clinical.patient p "
            "JOIN clinical.provenance pv ON pv.target_id = p.id AND pv.activity_code = 'UPDATE' "
            "WHERE 'R' = ANY(p.meta_security) AND p.id = ANY(:ps)"),
            {"ps": [sid(demo.PATIENT, p.n) for p in demo.PATIENTS]}).all()
    assert [tuple(r) for r in rows] == [(sid(demo.PATIENT, 6), history.RESTRICT_REASON,
                                         history.ADMIN_USER)]


def test_the_doctor_reads_it_through_the_api(seeded: None, admin_engine: Engine) -> None:
    app = create_app(Settings(environment="test", auth_mode="dev_header",
                              database_url=TEST_DATABASE_URL))
    robert, david = sid(demo.PATIENT, 2), sid(demo.PATIENT, 6)
    with TestClient(app) as client:
        client.headers[DEV_USER_HEADER] = "md"
        visits = client.get(f"/api/v1/patients/{robert}/encounters")
        vitals = client.get(f"/api/v1/patients/{robert}/vitals")
        meds = client.get(f"/api/v1/patients/{robert}/medications")
        allergies = client.get(f"/api/v1/patients/{robert}/allergies")
        contacts = client.get(f"/api/v1/patients/{robert}/related-persons")
        # Restricted: refused without a grant (D37). The grant itself is a write with an
        # Idempotency-Key, which needs core's Transit; the dry run's step 8 makes one.
        sealed = client.get(f"/api/v1/patients/{david}/problems")
        assert client.portal is not None
        client.portal.call(app.state.db.dispose)
    with admin_engine.connect() as c:     # a grant left by an earlier run lasts 4 hours (D53)
        granted = c.execute(text(
            "SELECT EXISTS (SELECT 1 FROM audit.break_glass_access WHERE patient_id = :p "
            "AND user_id = :u AND expires_at > now())"),
            {"p": david, "u": DEV_USERS["md"].id}).scalar_one()
    if granted:
        assert sealed.status_code == 200, sealed.text
    else:
        assert sealed.status_code == 403 and sealed.json()["code"] == "break-glass-required"
    for response in (visits, vitals, meds, allergies, contacts):
        assert response.status_code == 200, response.text
    assert contacts.json()["items"]
    finished = [v for v in visits.json()["items"] if v["status"] == "finished"]
    assert len(finished) == len(history.VITALS[2])     # the doctor's visits and nurse visits
    def codes(concept: dict[str, Any]) -> set[str]:
        return {c["code"] for c in concept.get("codings") or []}

    # His metformin is a prescription written in the clinic (seed/cohort.py, demo data pack 2),
    # not on the history's reported list, so this layer alone doesn't list it.
    assert set().union(*(codes(m["medication"]) for m in meds.json()["items"])) >= {
        "314076", "617311"}
    assert [codes(a["code"]) for a in allergies.json()["items"]] == [{"723"}]
    assert vitals.json()["items"]


def test_past_notes_are_signed_at_the_visits_end_as_a_synthetic_import(
        seeded: None, admin_engine: Engine) -> None:
    """Anand's decision (12 Nov): the seed signs each past note at its visit's end, and the
    signature's Provenance, recorded at the real load time, says "synthetic demo import"."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT a.time = e.period_end AS at_the_end, pv.reason_text, "
            "pv.recorded > e.period_end AS recorded_at_load "
            "FROM clinical.composition n JOIN clinical.encounter e ON e.id = n.encounter_id "
            "JOIN clinical.composition_attester a ON a.composition_id = n.id "
            "AND a.mode = 'legal' "
            "JOIN clinical.provenance pv ON pv.target_id = n.id "
            "WHERE n.subject_patient_id = ANY(:ps)"),
            {"ps": [sid(demo.PATIENT, n) for n in history.HISTORY]}).all()
    assert len(rows) == sum(len(h.visits) for h in history.HISTORY.values())
    assert {tuple(r) for r in rows} == {(True, history.IMPORT_REASON, True)}


def test_each_medication_starts_at_a_visit_or_before_the_history() -> None:
    """A medication is linked to the visit it started at, or to the first visit when it predates
    the history, so the date it is recorded at is never a guess."""
    for h in history.HISTORY.values():
        days = {v.day for v in h.visits}
        for m in h.medications:
            assert m.started in days or m.started < h.visits[0].day, m.product.display
            if m.ended is not None:     # stopped at a visit, after it started, with the reason
                assert m.started < m.ended and m.ended in days and m.stop_reason, \
                    m.product.display


def test_each_medication_is_recorded_at_its_visits_start_as_a_synthetic_import(
        seeded: None, admin_engine: Engine) -> None:
    """Vimal on #305: a medication's recordedAt is the start of the visit it is linked to, never
    a later time or the load time, and its Provenance says "synthetic demo import"."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT m.authored_on = e.period_start AS at_the_visit, "
            "(m.status = 'stopped') = (m.status_reason_text IS NOT NULL) AS reason_if_stopped, "
            "m.authored_on < m.created_at AS before_the_load, pv.reason_text "
            "FROM clinical.medication_request m "
            "JOIN clinical.encounter e ON e.id = m.encounter_id "
            "JOIN clinical.provenance pv ON pv.target_id = m.id "
            "AND pv.activity_code = 'CREATE' "
            "WHERE m.subject_patient_id = ANY(:ps) AND m.intent = 'plan'"),
            {"ps": [sid(demo.PATIENT, n) for n in history.HISTORY]}).all()
    assert len(rows) == sum(_listed(h) for h in history.HISTORY.values() if not h.prescribed)
    assert {tuple(r) for r in rows} == {(True, True, True, history.IMPORT_REASON)}


def test_roberts_notes_tell_his_story_and_document_no_missing_exam_or_vaccine() -> None:
    """The story's note changes (~/shri-notes/robert-miller-story.md, 1 Dec): no note says an
    exam or a vaccine was done that the coded records don't have, and each lab or
    point-of-care HbA1c is called what it is."""
    h = history.HISTORY[2]
    notes = {v.day: " ".join((v.subjective, v.objective, v.assessment, v.plan, v.instructions))
             for v in h.visits}
    assert sorted(notes) == [dt.date(2023, 11, 14), dt.date(2024, 5, 21), dt.date(2024, 11, 19),
                             dt.date(2025, 6, 10), dt.date(2025, 12, 9), dt.date(2026, 3, 10),
                             dt.date(2026, 6, 16), dt.date(2026, 9, 15)]
    every = " ".join([*notes.values(), *(p.note for p in h.problems)]).lower()
    for gone in ("feet intact", "eye exam done", "influenza vaccine given", "(august 2026)",
                 "ldl 66", "goal under 70", "point-of-care a1c 7.9", "point-of-care a1c 7.2",
                 "home blood pressure 140s"):
        assert gone not in every, gone
    for day, said in ((dt.date(2025, 12, 9), "HbA1c 7.9% (lab)"),
                      (dt.date(2025, 12, 9), "Missed the September recheck. Misses atorvastatin "
                                             "some evenings."),
                      (dt.date(2025, 12, 9), "GLP-1 RA or SGLT2 inhibitor discussed; he prefers "
                                             "to titrate metformin first."),
                      (dt.date(2026, 3, 10), "Now taking atorvastatin every day."),
                      (dt.date(2026, 3, 10), "Point-of-care A1c 7.4%"),
                      (dt.date(2026, 6, 16), "HbA1c 7.2% (lab)"),
                      (dt.date(2026, 6, 16), "LDL 92 on 20 mg."),
                      (dt.date(2026, 9, 15), "Eye exam not booked yet; last one September 2024."),
                      (dt.date(2026, 9, 15), "LDL 81 mg/dL"),
                      (dt.date(2026, 9, 15), "Not yet vaccinated this season."),
                      (dt.date(2026, 9, 15), "Next visit in about three months."),
                      (dt.date(2024, 11, 19), "Dilated eye exam 24 Sep 2024: no retinopathy."),
                      (dt.date(2025, 6, 10), "HbA1c 7.6%, slightly above goal: diet, recheck in "
                                             "3 months.")):
        assert said in notes[day], (day, said)
    # Only the 2023 visit examined his feet, and only the 2024 one gave a vaccine.
    assert [d for d, t in notes.items() if "monofilament" in t] == [dt.date(2023, 11, 14)]
    assert [d for d, t in notes.items() if "vaccine (PCV20) given" in t] == [
        dt.date(2024, 11, 19)]
    assert {(e.code.code, e.day) for e in h.exams} == {
        ("401191002", dt.date(2023, 11, 14)), ("36228007", dt.date(2024, 9, 24)),
        ("73761001", dt.date(2019, 4, 16))}
    assert {(v.code.code, v.day) for v in h.vaccines} == {
        ("135", dt.date(2025, 10, 7)), ("216", dt.date(2024, 11, 19))}
    assert all(not hh.exams and not hh.vaccines for n, hh in history.HISTORY.items() if n != 2)


def test_roberts_exams_and_vaccines_are_written_as_the_care_gap_rules_read_them(
        seeded: None, admin_engine: Engine) -> None:
    """Completed, coded, dated in the clinic's zone, each with its note and a "synthetic demo
    import" Provenance; at the visit of its day (the foot exam, PCV20) or at none (outside)."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT 'Procedure' AS kind, p.code_system AS sys, p.code_code AS code, "
            "(p.performed_date_time AT TIME ZONE 'America/Los_Angeles')::date AS day, "
            "p.encounter_id IS NOT NULL AS at_visit, p.status, "
            "(SELECT count(*) FROM clinical.annotation a WHERE a.procedure_id = p.id) AS notes, "
            "(SELECT pv.reason_text FROM clinical.provenance pv WHERE pv.target_id = p.id) AS why "
            "FROM clinical.procedure p WHERE p.subject_patient_id = :p "
            "AND p.category_code IS NULL "
            "UNION ALL SELECT 'Immunization', i.vaccine_code_system, i.vaccine_code_code, "
            "(i.occurrence_date_time AT TIME ZONE 'America/Los_Angeles')::date, "
            "i.encounter_id IS NOT NULL, i.status, "
            "(SELECT count(*) FROM clinical.annotation a WHERE a.immunization_id = i.id), "
            "(SELECT pv.reason_text FROM clinical.provenance pv WHERE pv.target_id = i.id) "
            "FROM clinical.immunization i WHERE i.patient_id = :p"),
            {"p": sid(demo.PATIENT, 2)}).all()
    sct, cvx = "http://snomed.info/sct", "http://hl7.org/fhir/sid/cvx"
    assert {tuple(r) for r in rows} == {
        ("Procedure", sct, "401191002", dt.date(2023, 11, 14), True, "completed", 1,
         history.IMPORT_REASON),
        ("Procedure", sct, "36228007", dt.date(2024, 9, 24), False, "completed", 1,
         history.IMPORT_REASON),
        ("Procedure", sct, "73761001", dt.date(2019, 4, 16), False, "completed", 1,
         history.IMPORT_REASON),
        ("Immunization", cvx, "135", dt.date(2025, 10, 7), False, "completed", 1,
         history.IMPORT_REASON),
        ("Immunization", cvx, "216", dt.date(2024, 11, 19), True, "completed", 1,
         history.IMPORT_REASON)}


def test_roberts_june_2025_recheck_is_3_months_and_september_has_no_visit(
        seeded: None, admin_engine: Engine) -> None:
    """The June 2025 note asks for a recheck in 3 months; he missed it, so there is no visit or
    booking in September 2025 and the request is booked as the December visit."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT (e.period_start AT TIME ZONE 'America/Los_Angeles')::date AS day, "
            "f.interval_value, f.interval_unit, f.status, "
            "(b.start AT TIME ZONE 'America/Los_Angeles')::date AS booked "
            "FROM clinical.encounter_follow_up f JOIN clinical.encounter e "
            "ON e.id = f.encounter_id LEFT JOIN clinical.appointment b "
            "ON b.id = f.booked_appointment_id WHERE f.patient_id = :p ORDER BY 1"),
            {"p": sid(demo.PATIENT, 2)}).all()
        september = c.execute(text(
            "SELECT count(*) FROM clinical.appointment WHERE subject_patient_id = :p "
            "AND start >= '2025-09-01' AND start < '2025-10-01'"),
            {"p": sid(demo.PATIENT, 2)}).scalar_one()
    june = next(r for r in rows if r.day == dt.date(2025, 6, 10))
    assert (june.interval_value, june.interval_unit, june.status, june.booked) == (
        3, "month", "booked", dt.date(2025, 12, 9))
    assert september == 0
    assert [r.interval_value for r in rows] == [6, 6, 6, 3, 3, 3, 3, 3]
