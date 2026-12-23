"""Demo data pack 2 (app.db.seed.cohort): the history-search patients, the demo doctor's
consultations and pending items, and Robert Miller's prescription written in the clinic. The
plan's checks (~/shri-notes/demo-data-pack-2.md) as tests: names, eGFR, notes against records,
the FDA metformin label, the CDC HbA1c schedule, and dates counted from the reset day (the 10,
11, 15, 17 and 19 Dec resets); then, on a seeded database, who each example history search
finds. Synthetic data only."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, FACILITY_A, CurrentUser
from app.db import fhir_store as fs
from app.db import history_search as hs
from app.db.seed import cohort, demo, history, results
from app.db.seed.history import DOCTOR_USER
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_history import _as_migrator
from app.modules.medications import rules

__all__ = ["migrator_engine"]       # a fixture, used by name
#: The resets before the demo runs (Vimal on #85, 7368264912): 11 Dec for the review, 15, 17 and
#: 19 Dec for the runs, and 10 Dec, the day before. Pack 2's dates count from each.
RESET_DAYS = tuple(dt.date(2026, 12, d) for d in (10, 11, 15, 17, 19))
ZONE = demo.CLINIC_ZONE
METFORMIN, METFORMIN_1000 = "861007", "861004"
#: The pack's RxNorm products and their ingredients (RxNorm 2 Nov 2026): what the history
#: search's ingredient filter maps (the test database loads no RxNorm).
INGREDIENT = {"861007": "6809", "861004": "6809", "310490": "4821", "314076": "29046",
              "314077": "29046", "617311": "83367", "847230": "274783", "1652639": "86009"}


def load_cohort(now: dt.datetime | None = None, anchor: dt.date | None = None) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await cohort.load_cohort(engine, now, anchor)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def seed_all(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every layer, as a reset loads them; pack 2's dates count from the demo day (today).
    Today's visits are booked at test_seed_demo's reset time, whichever test seeds first (a
    rerun never moves them)."""
    from app.db.tests.test_seed_demo import RESET_AT
    from app.db.tests.test_seed_linda import load_linda
    from app.db.tests.test_seed_results import _load

    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)
    _load()
    load_linda()
    with Session(migrator_engine) as db, db.begin():
        cohort._register(db)
    load_cohort()


def _day(p: cohort.CohortPatient, i: int, anchor: dt.date | None = None) -> dt.date:
    return p.visits[i].day(anchor or demo.DEMO_DAY)


def _note(v: cohort.Visit) -> str:
    return " ".join((v.subjective, v.objective, v.assessment, v.plan, v.instructions))


# ---------------------------------------------------------------------------------- the tables
def test_names_are_realistic_invented_and_clash_with_no_one_on_screen() -> None:
    """D112 as amended: realistic invented names, the first name matching the sex, letters only;
    no first or last name shared with a shown patient, a relative, a staff member or the
    realistic-names PR's staff and portal patient; no two family names with one initial."""
    taken = {name for p in demo.PATIENTS for name in (p.given, p.family)}
    taken |= {name for p in demo.SHOWN_PATIENTS if p.emergency
              for name in (p.emergency.given, p.emergency.family)}
    taken |= {part for _, _, _, name, _, _ in demo.DEMO_USERS for part in name.split()}
    taken |= {"Rachel", "Bennett", "Gloria", "Reyes", "Kevin", "Tran", "Laura", "Mitchell",
              "Thomas", "Greene", "Grace", "Okafor", "Hannah", "Price"}
    female = {"Yolanda", "Diane", "Sandra"}
    initials = set()
    for p in cohort.PATIENTS:
        assert p.given.isalpha() and p.family.isalpha(), p
        assert p.given not in taken and p.family not in taken, p
        assert (p.given in female) == (p.gender == "female"), p
        assert p.family[0] not in initials, p
        initials.add(p.family[0])
        assert p.emergency is None and not p.history       # not a shown patient
    assert [p.n for p in cohort.PATIENTS] == list(range(13, 20))


@pytest.mark.parametrize("day", RESET_DAYS)
def test_egfr_is_the_race_free_ckd_epi_2021_equation_at_the_age_on_the_day(
        day: dt.date) -> None:
    """NIDDK: 142 x min(Scr/k,1)^a x max(Scr/k,1)^-1.200 x 0.9938^age (x 1.012 female). The
    stored eGFR is the equation's on the creatinine and the age on the draw day; Robert
    Miller's own values (results.py) give the same."""
    assert cohort.egfr_2021(Decimal("1.03"), 68, False) == 79       # Robert, Sep 2026
    assert cohort.egfr_2021(Decimal("1.02"), 67, False) == 81
    seen = {}
    for p in cohort.patients(day):
        for lab in p.labs:
            values = dict(lab.values)
            if "2160-0" in values:
                drawn = _day(p, lab.drawn, day)
                age = cohort.age_on(cohort.BORN[p.person.n], drawn)
                expected = cohort.egfr_2021(Decimal(values["2160-0"]), age,
                                            p.person.gender == "female")
                assert values["98979-8"] == str(expected)
                seen[(p.person.given, drawn)] = expected
    assert [v for (who, _), v in sorted(seen.items()) if who == "Walter"] == [49, 44, 42, 38]
    assert [v for (who, _), v in sorted(seen.items()) if who == "Diane"] == [76, 65, 56]


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    """The lesson from #502 (James Wilson's peak flows): a value in a note was reported before
    the note's 10:10 signature; a draw after the visit is never quoted that day. Every HbA1c,
    eGFR and urine ACR a note quotes is a result of the patient's on or before that day."""
    for p in cohort.patients(reset):
        reported = [(lab, *cohort.drawn_at(p, lab, reset)) for lab in p.labs]
        for i, v in enumerate(p.visits):
            day, note = _day(p, i, reset), _note(v)
            signed = dt.datetime.combine(day, dt.time(10, 10), tzinfo=ZONE)
            for lab, _, at in reported:
                if _day(p, lab.drawn, reset) == day and at > signed:
                    for code, value in lab.values:
                        if code in ("4548-4", "98979-8", "9318-7", "13457-7"):
                            assert not re.search(rf"\b{re.escape(value)}\b", note), (p, value)
            quoted = {("4548-4", m) for m in re.findall(r"HbA1c (\d+\.\d)%", note)}
            quoted |= {("98979-8", m) for m in re.findall(r"eGFR (\d+)", note)}
            quoted |= {("9318-7", m) for m in re.findall(r"creatinine (\d+) mg/g", note)}
            for code, value in quoted:
                assert any((code, value) in lab.values and at <= signed for lab, _, at
                           in reported), (p.person.given, day, code, value)


def test_metformin_follows_the_fda_labels_egfr_limits() -> None:
    """Never started at an eGFR under 45; below 45 on treatment, a later note reviews benefit
    and risk; never active under 30. Walter Hughes is the case: reduced and reviewed."""
    for p in cohort.patients():
        egfr = sorted((_day(p, lab.drawn), int(dict(lab.values)["98979-8"])) for lab in p.labs
                      if "98979-8" in dict(lab.values))
        starts = [m for m in p.medications if m.product.code == METFORMIN
                  and not m.why.startswith("For type 2 diabetes; reduced")]
        for m in starts:
            before = [value for day, value in egfr if day <= m.started]
            assert not before or before[-1] >= 45, p.person.given
        on = [(day, value) for day, value in egfr if any(
            m.product.code == METFORMIN and m.started <= day and (m.ended is None or day < m.ended)
            for m in p.medications)]
        for day, value in on:
            assert value >= 30, p.person.given
            if value < 45:
                assert any(_day(p, i) >= day and ("benefit and risk" in _note(v)
                                                  or "reviewed again" in _note(v))
                           for i, v in enumerate(p.visits)), (p.person.given, day)


def test_hba1c_monitoring_follows_the_cdc_care_schedule() -> None:
    """About 3-monthly after a treatment change (up to 135 days), at most 6-monthly otherwise
    (190 days); a longer gap only where the next note says a visit was missed."""
    for p in cohort.patients():
        if not any((prob.code.code or "").startswith(("E10", "E11")) for prob in p.problems):
            continue
        a1c = sorted((_day(p, lab.drawn), lab.ordered) for lab in p.labs if lab.code == "4548-4")
        for (a, _), (b, _) in zip(a1c, a1c[1:], strict=False):
            i = next(i for i in range(len(p.visits)) if _day(p, i) == a)
            changed = any(w in p.visits[i].plan for w in ("Increase", "Start", "reduced"))
            nxt = next(v for j, v in enumerate(p.visits) if _day(p, j) == b)
            if (b - a).days > (135 if changed else 190):
                assert "missed" in (_note(nxt) + nxt.reason).lower(), (p.person.given, a, b)


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_count_from_the_reset_day_and_nothing_lands_on_it(reset: dt.date) -> None:
    """Vimal on #85 (7368264912): every relative date counts from the reset day, so each run
    (15, 17, 19 Dec) has the same story. Four past visits with the demo doctor in the 30 days
    before it (chest pain 28 days before, Sandra Coleman's unsigned visit 5 days before), four
    revisits booked in the 30 after (Robert Miller's among them), nothing on the day itself
    (today's visits and Linda Thompson's first place hold), and every past record before the
    reset (00:00 in San Jose, 13:30 IST), so a reset writes all of them, none in the future."""
    patients = cohort.patients(reset)
    past = [(_day(p, i, reset), p.person.given, v.reason, v.signed) for p in patients
            for i, v in enumerate(p.visits)
            if reset - dt.timedelta(days=30) <= _day(p, i, reset) < reset]
    ahead = [p.booking for p in patients if p.booking and 0 < p.booking[0] <= 30] + [
        cohort.ROBERT_REVISIT]
    assert len(past) == 4 and len(ahead) == 4
    assert [(reset - d).days for d, _, r, _ in past if "chest pain" in r.lower()] == [28]
    assert [(reset - d).days for d, who, _, signed in past if not signed] == [5]
    reset_at = dt.datetime.combine(reset, dt.time(0, 0), tzinfo=ZONE)
    for p in patients:
        days = [_day(p, i, reset) for i in range(len(p.visits))]
        assert days == sorted(days) and reset not in days and days[-1] < reset
        for v in p.visits:
            assert v.past_visit(reset).start + cohort.HELD_AFTER <= reset_at
        for lab in p.labs:
            assert cohort.drawn_at(p, lab, reset)[1] <= reset_at
    assert cohort.ROBERT_REVISIT == (28, "Diabetes follow-up")


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_every_example_search_finds_the_same_patients_on_every_reset_day(
        reset: dt.date) -> None:
    """The fixed history (2025 HbA1c, metformin starts and stops, the eGFR series) decides the
    searches; the dates that move with the reset day never change who is found."""
    patients = {p.person.given: p for p in cohort.patients(reset)}

    def latest(p: cohort.CohortPatient, code: str, frm: dt.date | None = None,
               to: dt.date | None = None) -> Decimal | None:
        rows = sorted((cohort.drawn_at(p, lab, reset)[0], Decimal(value))
                      for lab in p.labs for c, value in lab.values if c == code
                      and (frm is None or _day(p, lab.drawn, reset) >= frm)
                      and (to is None or _day(p, lab.drawn, reset) <= to))
        return rows[-1][1] if rows else None

    def active(p: cohort.CohortPatient, prefix: str) -> bool:
        return any((prob.code.code or "").startswith(prefix) and prob.abatement is None
                   for prob in p.problems)

    y2025 = (dt.date(2025, 1, 1), dt.date(2025, 12, 31))
    s1 = {n for n, p in patients.items() if active(p, "E11")
          and (latest(p, "4548-4", *y2025) or 0) > 9}
    s3 = {n for n, p in patients.items() if (latest(p, "98979-8") or 99) < 45}
    s4 = {n for n, p in patients.items() if any("chest pain" in v.reason.lower()
                                                for v in p.visits)}
    on_metformin = {n for n, p in patients.items() if any(
        m.product.code == METFORMIN and m.ended is None for m in p.medications)}
    assert (s1, s3, s4) == ({"Harold", "Yolanda"}, {"Walter"}, {"Raymond"})
    assert on_metformin == {"Harold", "Walter", "Diane"}


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_roberts_prescription_is_due_for_renewal_on_the_reset_day(reset: dt.date) -> None:
    """360 tablets is 2 tablets twice a day for 90 days; no refills; first filled 87 days
    before the reset day (never before the day after the 15 Sep visit), so the supply ends 2
    to 7 days after it: a renewal is due. The history no longer lists it as reported."""
    quantity, unit, days, refills = cohort.RX_SUPPLY
    assert (quantity, unit, days, refills) == (Decimal(360), "tablet", 90, 0)
    assert quantity == 2 * 2 * days
    filled = cohort.rx_filled(reset)
    assert filled.date() > cohort.RX_VISIT
    last = filled.date() + dt.timedelta(days=days - 1)
    assert 2 <= (last - reset).days <= 7
    [metformin] = [m for m in history.HISTORY[2].medications if m.product.code == METFORMIN]
    assert metformin.prescribed_in_clinic and not metformin.reported
    assert all(m.reported for n, h in history.HISTORY.items() for m in h.medications
               if m is not metformin)


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_roberts_four_care_gaps_hold_on_every_reset_day(reset: dt.date) -> None:
    """#484's intervals on #502's fixed records: eye exam (24 Sep 2024), urine ACR (10 Jun
    2025), foot exam (14 Nov 2023) and influenza (7 Oct 2025) overdue; HbA1c (15 Sep 2026, 6
    months), kidney function and lipids (15 Sep 2026, a year) and blood pressure (27 Oct 2026,
    6 months) met, on every reset day. Pack 2 adds no exam, vaccine or lab to his chart."""
    def due(last: dt.date, months: int) -> dt.date:
        y, m = divmod(last.month - 1 + months, 12)
        return last.replace(year=last.year + y, month=m + 1)

    open_ = {code for code, last, months in (
        ("diabetes-eye-exam", dt.date(2024, 9, 24), 12),
        ("diabetes-urine-acr", dt.date(2025, 6, 10), 12),
        ("diabetes-foot-exam", dt.date(2023, 11, 14), 12),
        ("influenza-vaccine", dt.date(2025, 10, 7), 12),
        ("diabetes-hba1c", dt.date(2026, 9, 15), 6),
        ("diabetes-kidney-function", dt.date(2026, 9, 15), 12),
        ("diabetes-lipids", dt.date(2026, 9, 15), 12),
        ("diabetes-blood-pressure", dt.date(2026, 10, 27), 6)) if reset > due(last, months)}
    assert open_ == {"diabetes-eye-exam", "diabetes-urine-acr", "diabetes-foot-exam",
                     "influenza-vaccine"}


# ------------------------------------------------------------------------- on a seeded database
@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    seed_all(migrator_engine, monkeypatch)
    yield


SEEDED = [sid(demo.PATIENT, n) for n in range(1, 20)]
_PROBLEMS = """
SELECT DISTINCT c.subject_patient_id FROM clinical.condition c
JOIN clinical.condition_category k ON k.condition_id = c.id
WHERE k.category_code = 'problem-list-item' AND c.clinical_status = 'active'
  AND c.verification_status <> 'entered-in-error'
  AND c.code_system = 'http://hl7.org/fhir/sid/icd-10-cm'
  AND (c.code_code = :code OR (:descendants AND c.code_code LIKE :code || '%'))
  AND c.subject_patient_id = ANY(:seeded)
"""
_LATEST_LAB = """
SELECT o.subject_patient_id, (array_agg(o.value_quantity_value ORDER BY o.effective_date_time
                                        DESC))[1] AS latest,
       max(o.value_quantity_value) AS highest
FROM clinical.observation o
WHERE o.code_code = :code AND o.status IN ('final', 'amended', 'corrected')
  AND o.value_quantity_code = :unit
  AND (CAST(:frm AS date) IS NULL
       OR (o.effective_date_time AT TIME ZONE :zone)::date >= CAST(:frm AS date))
  AND (CAST(:to AS date) IS NULL
       OR (o.effective_date_time AT TIME ZONE :zone)::date <= CAST(:to AS date))
  AND o.subject_patient_id = ANY(:seeded)
GROUP BY o.subject_patient_id
"""
_MEDICATIONS = """
SELECT m.subject_patient_id, m.medication_codeable_concept_code AS code, m.status
FROM clinical.medication_request m
WHERE ((m.intent = 'plan' AND m.reported_boolean)
       OR (m.intent = 'order' AND m.ext_signed_at IS NOT NULL))
  AND m.subject_patient_id = ANY(:seeded)
"""
_REASONS = """
SELECT a.subject_patient_id, a.start, r.reason_code_text FROM clinical.appointment a
JOIN clinical.appointment_reason r ON r.appointment_id = a.id
WHERE a.status = 'fulfilled' AND a.subject_patient_id = ANY(:seeded)
"""


def _names(c: object, ids: set[object]) -> set[str]:
    rows = c.execute(text(  # type: ignore[attr-defined]
        "SELECT p.id, n.given[1] FROM clinical.patient p JOIN clinical.human_name n "
        "ON n.patient_id = p.id WHERE p.id = ANY(:ids)"), {"ids": list(ids)}).all()
    return {r[1] for r in rows}


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_each_example_search_finds_who_the_plan_says(seeded: None, admin_engine: Engine) -> None:
    """The plan's searches on the seeded data (#504's filter semantics: active problems with
    the ICD-10 hierarchy, RxNorm ingredients, the latest LOINC result in the window, visit
    reasons), over the seeded patients."""
    with admin_engine.connect() as c:
        def problems(code: str, descendants: bool) -> set[object]:
            return {r[0] for r in c.execute(text(_PROBLEMS), {
                "code": code, "descendants": descendants, "seeded": SEEDED})}

        def lab(code: str, unit: str, frm: dt.date | None = None, to: dt.date | None = None
                ) -> dict[object, tuple[Decimal, Decimal]]:
            return {r[0]: (r[1], r[2]) for r in c.execute(text(_LATEST_LAB), {
                "code": code, "unit": unit, "frm": frm, "to": to, "zone": ZONE.key,
                "seeded": SEEDED})}

        meds = c.execute(text(_MEDICATIONS), {"seeded": SEEDED}).all()
        reasons = c.execute(text(_REASONS), {"seeded": SEEDED}).all()
        t2d = problems("E11", True)
        a1c = lab("4548-4", "%", dt.date(2025, 1, 1), dt.date(2025, 12, 31))
        egfr = lab("98979-8", "mL/min/{1.73_m2}")
        metformin = {m.subject_patient_id for m in meds
                     if INGREDIENT.get(m.code) == "6809" and m.status == "active"}
        ever = {m.subject_patient_id for m in meds if INGREDIENT.get(m.code) == "6809"}
        found = {
            "S1": t2d & {p for p, (latest, _) in a1c.items() if latest > 9},
            "S1b": t2d & {p for p, (_, top) in a1c.items() if top > 9},
            "S1c": {p for p, (latest, _) in a1c.items() if latest > 9},
            "S2": metformin, "S2b": ever,
            "S3": {p for p, (latest, _) in egfr.items() if latest < 45},
            "S4": {r.subject_patient_id for r in reasons
                   if "chest pain" in r.reason_code_text.lower()},
            "S5": t2d & metformin & {p for p, (latest, _) in egfr.items() if latest < 45},
            "S6": problems("E11.9", False),
        }
        names = {k: _names(c, set(v)) for k, v in found.items()}
        chest = [r.start.astimezone(ZONE).date() for r in reasons
                 if "chest pain" in r.reason_code_text.lower()]
    assert names == {
        "S1": {"Harold", "Yolanda"}, "S1b": {"Harold", "Yolanda", "Diane"},
        "S1c": {"Harold", "Yolanda", "Tyler"},
        "S2": {"Robert", "Harold", "Walter", "Diane"},
        "S2b": {"Robert", "Harold", "Yolanda", "Walter", "Diane"},
        "S3": {"Walter"}, "S4": {"Raymond"}, "S5": {"Walter"},
        "S6": {"Robert", "Yolanda", "Diane"}}, names
    assert chest == [demo.DEMO_DAY - dt.timedelta(days=28)]


def test_bmi_is_recorded_with_the_height_and_weight_it_comes_from() -> None:
    """#694: kg/m2 from the pounds and inches the MA entered, to one decimal."""
    assert history.bmi(Decimal("216"), Decimal("71")) == Decimal("30.1")
    assert history.bmi(Decimal("200"), Decimal("70")) == Decimal("28.7")
    vitals = {v.type: v for v in history._vitals(history.VITALS[2][0], Decimal("70"))}
    assert vitals["bmi"].value == fs.Measured(
        history.bmi(history.VITALS[2][0].weight_lb, Decimal("70")), "kg/m2")
    assert "bmi" not in {v.type for v in history._vitals(history.VITALS[2][0], None)}


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_obesity_and_blood_pressure_searches_on_the_seed(seeded: None,
                                                          admin_engine: Engine) -> None:
    """#694, through the history search itself, as demo.doctor: a latest BMI of 30 or more,
    and blood pressure by its systolic and diastolic components (the latest panel, or any).
    "Uncontrolled hypertension" is I10 with a latest systolic of 140 or more, or I10 with a
    latest diastolic of 90 or more (two searches joined, as Vimal's alternatives run them):
    Harold Foster, through his nurse check a week before the demo day."""
    user = CurrentUser(id=DOCTOR_USER, organization_id=CLINIC_A, roles=frozenset({"MD"}),
                       facility_ids=frozenset({FACILITY_A}), display_name="Demo doctor")

    def lab(code: str, value: str, unit: str, latest: bool = True) -> hs.HistoryFilter:
        return hs.HistoryFilter(labs=(hs.LabCriterion(code, "ge", Decimal(value), unit,
                                                      latest_only=latest),))

    searches = {"obese": lab("39156-5", "30", "kg/m2"),
                "obese ever": lab("39156-5", "30", "kg/m2", latest=False),
                "systolic": lab("8480-6", "140", "mm[Hg]"),
                "diastolic": lab("8462-4", "90", "mm[Hg]"),
                "systolic ever": lab("8480-6", "140", "mm[Hg]", latest=False)}
    hypertension = (hs.ConditionCriterion("I10"),)
    for name, part in (("I10 and systolic", "systolic"), ("I10 and diastolic", "diastolic")):
        searches[name] = hs.HistoryFilter(conditions=hypertension, labs=searches[part].labs)

    async def go() -> dict[str, set[uuid.UUID]]:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine) as db, db.begin():
                await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                                 {"t": str(CLINIC_A)})
                return {k: set((await hs.search_by_history(db, f, user=user)).patient_ids)
                        & set(SEEDED) for k, f in searches.items()}
        finally:
            await engine.dispose()

    found = asyncio.run(go())
    with admin_engine.connect() as c:
        names = {k: _names(c, set(v)) for k, v in found.items()}
    assert names == {"obese": {"Harold", "Sandra"},
                     "obese ever": {"Robert", "Harold", "Yolanda", "Sandra"},
                     "systolic": {"Harold"}, "diastolic": {"Harold"},
                     "systolic ever": {"Robert", "Harold"},
                     "I10 and systolic": {"Harold"}, "I10 and diastolic": {"Harold"}}, names
    assert names["I10 and systolic"] | names["I10 and diastolic"] == {"Harold"}


WINDOW = range(14)     # the demo day and the 13 days after it (#746's booked window)


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_harolds_nurse_check_is_after_his_visits_and_before_every_day_of_the_window(
        reset: dt.date) -> None:
    """146/92 a week before the demo day: after his last visit, never on the demo day, and in
    the past on each of the 14 days the demo may run on, so his latest reading stays it."""
    harold = next(p for p in cohort.patients(reset) if p.person.n == cohort.HAROLD)
    check = cohort.harold_check(reset)
    assert check.bp == (146, 92) and check.day == reset - dt.timedelta(days=7)
    assert all(v.day(reset) < check.day for v in harold.visits)
    for k in WINDOW:
        assert check.day < reset + dt.timedelta(days=k), k


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_harolds_nurse_check_is_written_once_by_its_fixed_id(seeded: None,
                                                            admin_engine: Engine) -> None:
    """One walk-in nurse check (no booking, no note) with its vitals, at the main office; his
    six booked visits and their notes are as before."""
    with admin_engine.connect() as c:
        visit = c.execute(text(
            "SELECT e.status, e.appointment_id, e.ext_facility_id, e.period_start, "
            "(SELECT count(*) FROM clinical.composition n WHERE n.encounter_id = e.id) AS notes, "
            "(SELECT array_agg(o.code_code ORDER BY o.code_code) FROM clinical.observation o "
            " WHERE o.encounter_id = e.id) AS vitals, "
            "(SELECT array_agg(k.value_quantity_value ORDER BY k.sequence) "
            " FROM clinical.observation o JOIN clinical.observation_component k "
            " ON k.observation_id = o.id WHERE o.encounter_id = e.id) AS bp "
            "FROM clinical.encounter e WHERE e.id = :e"),
            {"e": sid(cohort.NURSE_CHECK, cohort.HAROLD)}).one()
        booked = c.execute(text(
            "SELECT count(*) FILTER (WHERE appointment_id IS NOT NULL), "
            "count(*) FILTER (WHERE appointment_id IS NULL) FROM clinical.encounter "
            "WHERE subject_patient_id = :p AND status <> 'entered-in-error'"),
            {"p": sid(demo.PATIENT, cohort.HAROLD)}).one()
    assert (visit.status, visit.appointment_id, visit.ext_facility_id, visit.notes) == (
        "finished", None, FACILITY_A, 0)
    assert visit.period_start.astimezone(ZONE).date() == cohort.harold_check().day
    assert visit.vitals == ["29463-7", "85354-9", "8867-4"]       # weight, BP, pulse; no BMI
    assert visit.bp == [Decimal(146), Decimal(92)]
    harold = next(p for p in cohort.patients() if p.person.n == cohort.HAROLD)
    assert tuple(booked) == (len(harold.visits), 1)


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_doctor_has_one_unsigned_note_and_one_result_to_acknowledge(
        seeded: None, admin_engine: Engine) -> None:
    """Sandra Coleman's last visit's note stays a draft, with its open unsigned-note item; her
    HbA1c is the one seeded report without an acknowledgement, with its open result-review
    item. Every other seeded report was reviewed a business day after it was issued."""
    reports = [sid(results.LAB_REPORT, k) for k in range(1, len(results.STUDIES) + 1)] + [
        sid(cohort.COHORT_REPORT, k) for k, _, _ in cohort.report_ids()]
    with admin_engine.connect() as c:
        drafts = c.execute(text(
            "SELECT c.subject_patient_id FROM clinical.composition c WHERE c.status = "
            "'preliminary' AND c.subject_patient_id = ANY(:ids)"),
            {"ids": [sid(demo.PATIENT, n) for n in range(13, 20)]}).scalars().all()
        unreviewed = c.execute(text(
            "SELECT r.id FROM clinical.diagnostic_report r WHERE r.id = ANY(:ids) AND NOT EXISTS "
            "(SELECT 1 FROM admin.result_acknowledgement a WHERE a.diagnostic_report_id = r.id)"),
            {"ids": reports}).scalars().all()
        items = c.execute(text(
            "SELECT item_type, status, assigned_user_id, composition_id IS NOT NULL, "
            "diagnostic_report_id FROM admin.work_item WHERE id = ANY(:ids) ORDER BY id"),
            {"ids": [sid(cohort.WORK_ITEM, 1), sid(cohort.WORK_ITEM, 2)]}).all()
        late = c.execute(text(
            "SELECT count(*) FROM admin.result_acknowledgement a JOIN clinical.diagnostic_report "
            "r ON r.id = a.diagnostic_report_id WHERE a.id::text LIKE :kind AND "
            "(a.acknowledged_at <= r.issued OR a.acknowledged_at > r.issued + interval '4 days' "
            "OR a.action <> 'reviewed')"),
            {"kind": str(sid(cohort.RESULT_ACK, 0))[:9] + "%"}).scalar_one()
    assert drafts == [sid(demo.PATIENT, 18)]
    assert unreviewed == [sid(cohort.COHORT_REPORT, cohort.PENDING_REPORT)]
    doctor = sid(demo.DEMO_USER, 3)
    assert [tuple(i) for i in items] == [
        ("unsigned-note", "open", doctor, True, None),
        ("result-review", "open", doctor, False, sid(cohort.COHORT_REPORT,
                                                     cohort.PENDING_REPORT))]
    assert late == 0


def _robert_alerts(c: object, entry: object) -> tuple[int, list[rules.Alert]]:
    """His amoxicillin allergy, and the duplicate warning a metformin 1,000 mg draft gets against
    his one metformin entry (the rule the medications service runs; ingredients from RxNorm)."""
    allergy = c.execute(text(  # type: ignore[attr-defined]
        "SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = :p "
        "AND code_code = '723' AND clinical_status = 'active'"),
        {"p": sid(demo.PATIENT, 2)}).scalar_one()
    drug = rules.Drug("metFORMIN HCl 1000 MG Oral Tablet", frozenset({INGREDIENT[METFORMIN_1000]}))
    entries = [rules.ListEntry(entry, "active",  # type: ignore[arg-type]
                               "metFORMIN HCl 500 MG Oral Tablet",
                               frozenset({INGREDIENT[METFORMIN]}))]
    return allergy, rules.duplicate_alerts(drug, entries)


_METFORMIN_ROWS = """
SELECT m.id, m.intent, m.status, m.reported_boolean, m.ext_signed_at IS NOT NULL AS signed,
       m.dispense_request_quantity_value AS quantity,
       m.dispense_request_number_of_repeats_allowed AS refills,
       m.dispense_request_performer_pharmacy_id AS pharmacy
FROM clinical.medication_request m
WHERE m.subject_patient_id = :p AND m.medication_codeable_concept_code = :code
  AND m.intent <> 'proposal'
"""


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_roberts_metformin_is_one_signed_order_sent_and_filled_and_his_alerts_hold(
        seeded: None, admin_engine: Engine) -> None:
    """Vimal's yes (#85, 7368264912): one active metformin row on his list, the clinic's signed
    order at his 15 Sep 2026 visit (the history's reported entry is gone): 360 tablets for 90
    days, no refills, to the Demo Pharmacy, the NewRx accepted and the fill received 87 days
    before the demo day. The amoxicillin allergy stays, and a metformin 1,000 mg draft still
    gets the duplicate warning against that order."""
    with admin_engine.connect() as c:
        rows = c.execute(text(_METFORMIN_ROWS), {"p": sid(demo.PATIENT, 2),
                                                "code": METFORMIN}).all()
        [row] = rows
        visit = c.execute(text(
            "SELECT m.encounter_id = e.id FROM clinical.medication_request m JOIN "
            "clinical.encounter e ON e.appointment_id = :a WHERE m.id = :m"),
            {"a": sid(demo.PAST_APPOINTMENT, 28), "m": row.id}).scalar_one()
        messages = c.execute(text(
            "SELECT message_type, direction, status, occurred_at FROM admin.erx_transaction "
            "WHERE medication_request_id = :m ORDER BY occurred_at"), {"m": row.id}).all()
        allergy, [alert] = _robert_alerts(c, row.id)
    assert (row.intent, row.status, row.signed, row.quantity, row.refills, row.pharmacy) == (
        "order", "active", True, Decimal(360), 0, demo.PHARMACY_ID) and visit
    assert [(m.message_type, m.direction, m.status) for m in messages] == [
        ("NewRx", "outbound", "accepted"), ("RxFill", "inbound", "received")]
    assert messages[1].occurred_at == cohort.rx_filled(demo.DEMO_DAY)
    assert allergy == 1 and alert.severity == "warning"


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_a_second_run_writes_nothing(seeded: None, migrator_engine: Engine) -> None:
    with Session(migrator_engine) as db, db.begin():
        cohort._register(db)
    assert load_cohort() == 0


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_pack_is_the_demo_clinics_and_its_visits_are_the_doctors(
        seeded: None, admin_engine: Engine) -> None:
    """Every pack patient in the demo clinic, with the Demo Pharmacy; every visit's booking
    fulfilled with the demo doctor at the main office; every booked revisit after the anchor."""
    with admin_engine.connect() as c:
        tenants = set(c.execute(text(
            "SELECT tenant_id FROM clinical.patient WHERE id = ANY(:ids)"),
            {"ids": [sid(demo.PATIENT, n) for n in range(13, 20)]}).scalars())
        bookings = c.execute(text(
            "SELECT a.status, (a.start AT TIME ZONE :zone)::date AS d FROM clinical.appointment a "
            "WHERE a.subject_patient_id = ANY(:ids) AND (a.id::text LIKE :past "
            "OR a.id::text LIKE :future)"),
            {"ids": [sid(demo.PATIENT, n) for n in (2, *range(13, 20))], "zone": ZONE.key,
             "past": str(sid(demo.PAST_APPOINTMENT, 0))[:9] + "%",
             "future": str(sid(cohort.FUTURE_APPOINTMENT, 0))[:9] + "%"}).all()
    assert tenants == {CLINIC_A}
    booked = sorted(b.d for b in bookings if b.status == "booked")
    assert booked == sorted(demo.DEMO_DAY + dt.timedelta(days=d) for d in (7, 14, 22, 28, 91))
    assert {b.status for b in bookings} == {"booked", "fulfilled"}
