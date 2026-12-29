"""The nine brain-bleed patients (app.db.seed.bleeds, Vimal's chart spec in PR #870): their
charts as the spec describes them, checked as tables first (names, ages, codes, dates from every
reset day, notes against results, no bleed volume anywhere, no blood thinner or NSAID after a
bleed, each head CT in the spec's words), then on a seeded database: what is written, once.
Synthetic demo data only; no image is read or built here (the DICOM cases are test_seed_cases')."""
from __future__ import annotations

import asyncio
import datetime as dt
import re

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A
from app.db.seed import bleeds, cases, cohort, demo, history, names, results, starter, stroke
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_cohort import RESET_DAYS, seed_all
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_stroke import load_stroke

__all__ = ["migrator_engine"]       # a fixture, used by name
ZONE = demo.CLINIC_ZONE
#: The spec's table (PATIENTS.md section 3): n, name, age on the demo day, sex, CT date and
#: what the scan shows, word for word.
SPEC = (
    (23, "Marcus Delaney", 58, "male", dt.date(2024, 3, 14),
     "Large, solid blood clot in the right temporal region, with a little blood in the nearby "
     "fissure"),
    (24, "Ruth Ashworth", 66, "female", dt.date(2025, 9, 2),
     "One small, solid clot at the outer edge of the left temporal lobe"),
    (25, "Victor Lindqvist", 52, "male", dt.date(2023, 11, 21),
     "Clot in the midline between the frontal lobes, running into the left ventricle, with thin "
     "blood in the fissures"),
    (26, "Diane Kowalski", 61, "female", dt.date(2022, 5, 9),
     "Blood filling both side ventricles and the third ventricle, with blood at the base of the "
     "brain; the ventricles are enlarged"),
    (27, "Samuel Adeyemi", 64, "male", dt.date(2023, 1, 17),
     "Blood filling all the ventricles, with blood around the brainstem"),
    (28, "Helen Marchetti", 57, "female", dt.date(2024, 8, 6),
     "Blood filling all the ventricles, and thin blood around the brainstem and in both side "
     "fissures"),
    (29, "Owen Hadley", 47, "male", dt.date(2025, 2, 11),
     "A small amount of blood in front of the brainstem; ventricles normal"),
    (30, "Joyce Barrett", 69, "female", dt.date(2023, 10, 3),
     "Blood at the base of the brain and in both side fissures; ventricles slightly enlarged"),
    (31, "Raymond Ferrante", 71, "male", dt.date(2024, 6, 25),
     "Thin blood spread through both side fissures, more on the right, and at the base of the "
     "brain"),
)
#: Blood thinners and NSAIDs, by name in the product (RxNorm SCD names).
THINNERS_AND_NSAIDS = ("aspirin", "warfarin", "apixaban", "rivaroxaban", "dabigatran",
                       "edoxaban", "clopidogrel", "prasugrel", "ticagrelor", "heparin",
                       "enoxaparin", "ibuprofen", "naproxen", "diclofenac", "celecoxib",
                       "meloxicam", "ketorolac", "indomethacin")
#: A volume in any wording: mL (not a unit like ng/mL), cc, cubic centimeters, ABC/2 or the
#: word itself.
VOLUME = re.compile(r"(?<![/\w])m[lL]\b|\bcc\b|cubic|ABC/2|volume|millilit", re.IGNORECASE)


def _patient(n: int, anchor: dt.date | None = None) -> bleeds.BleedPatient:
    return next(p for p in bleeds.patients(anchor) if p.chart.person.n == n)


def _note(v: cohort.Visit) -> str:
    return " ".join((v.reason, v.subjective, v.objective, v.assessment, v.plan,
                     v.instructions))


def _chart_text(p: bleeds.BleedPatient) -> list[str]:
    """Every piece of text the chart writes: notes, reports, problems, medicines, labs' reasons,
    allergies, family history, alcohol and surgeries."""
    out = [_note(v) for v in p.chart.visits]
    out += [" ".join((s.reason, *s.findings, s.impression)) for s in p.scans]
    out += [pr.note for pr in p.chart.problems]
    out += [" ".join((m.sig, m.why, m.stop_reason or "")) for m in p.chart.medications]
    out += [lab.reason for lab in p.chart.labs]
    out += [f"{a.description} {a.note}" for a in p.allergies]
    out += [r.note for r in p.family] + [s.note for s in p.surgeries]
    out += [p.alcohol if isinstance(p.alcohol, str) else ""]
    return out


def load_bleeds(now: dt.datetime | None = None) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await bleeds.load_bleeds(engine, now)
        finally:
            await engine.dispose()
    return asyncio.run(go())


# ---------------------------------------------------------------------------------- the tables
def test_the_names_are_the_specs_reserved_and_pass_the_name_rules() -> None:
    """Realistic invented names (D112) through the seed's rules: letters only, surnames reserved
    and shared with no other named person, and no name the duplicate check or a search would
    confuse with another named patient's (``names.Rules``' tests; ``Rules.allows`` itself
    refuses every reserved surname, these included, so it isn't called). Diane and Raymond
    share first names with pack 2's Diane Wallace and Raymond Russell, which the rules allow
    (different surnames)."""
    people = [(p.given, p.family) for p in (*demo.PATIENTS, *cohort.PATIENTS, *stroke.PATIENTS)]
    people += [(p.emergency.given, p.emergency.family) for p in demo.SHOWN_PATIENTS
               if p.emergency]
    people += [(given, family) for _, family, given, *_ in starter.PROVIDERS]
    people += [(name.split()[0], name.split()[-1]) for _, _, _, name, _, _ in demo.DEMO_USERS]
    assert [(p.n, f"{p.given} {p.family}", p.gender) for p in bleeds.PATIENTS] == [
        (n, name, sex) for n, name, _, sex, _, _ in SPEC]
    for p in bleeds.PATIENTS:
        assert p.given.isalpha() and p.family.isalpha(), p
        assert p.family in names.RESERVED_SURNAMES and p.family not in names.POOL_FAMILY
        assert p.family not in {family for _, family in people}, p
        g, f = names.normalize(p.given), names.normalize(p.family)
        assert g not in names.TEAM and f"{g} {f}" not in names.FAMOUS, p
        others = [(names.normalize(og), names.normalize(of)) for og, of in [
            *people, *((q.given, q.family) for q in bleeds.PATIENTS if q.n != p.n)]]
        for og, of in others:                 # names.Rules' two tests against named patients
            assert not (names.within_one_edit(f, of) and names.within_one_edit(g, og)), p
            assert not all(g.startswith(w) or f.startswith(w) for w in (og, of)), p
        assert p.emergency is None and not p.history                # not a shown patient
    assert {p.n for p in bleeds.PATIENTS}.isdisjoint(
        p.n for p in (*cohort.PATIENTS, *stroke.PATIENTS))


@pytest.mark.parametrize("day", [*RESET_DAYS, dt.date(2026, 12, 29), dt.date(2027, 3, 1)])
def test_every_age_is_the_specs_on_the_demo_day(day: dt.date) -> None:
    for n, _, age, *_ in SPEC:
        assert cohort.age_on(bleeds.BORN[n], day) == age, n


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_each_chart_is_rich_and_every_code_and_report_reads(n: int) -> None:
    """The spec's section 2: 6 to 9 visits with vitals, 3 to 6 problems, allergies, current and
    stopped medicines with reasons, labs over time, surgeries, family and social history, and
    2 to 4 imaging reports."""
    p = _patient(n)
    sex = "F" if n in bleeds.FEMALE else "M"
    assert 6 <= len(p.chart.visits) <= 9          # visit numbers n*10+1 to n*10+9, never n+1's
    assert 3 <= len(p.chart.problems) <= 6
    assert p.allergies and len(p.family) >= 2 and p.surgeries and p.alcohol
    assert 2 <= len(p.scans) <= 4
    assert any(m.ended is None for m in p.chart.medications)
    assert all(m.stop_reason for m in p.chart.medications if m.ended is not None)
    assert any(m.ended is not None for m in p.chart.medications)
    assert len({v.day(demo.DEMO_DAY).year for lab in p.chart.labs
                for v in (p.chart.visits[lab.drawn],)}) >= 2 or n == 29   # Owen: one draw
    for lab in p.chart.labs:
        assert lab.code in results.LOINC and lab.how in (cohort.AFTER, cohort.POC, cohort.EARLY)
        for code, value in lab.values:
            assert code in results.LOINC and ((code, "") in results.RANGES
                                              or (code, sex) in results.RANGES), code
            float(value)
    for s in p.scans:
        assert s.code in results.LOINC and s.code in results.SHORT
        assert s.findings and s.impression and s.read_after > dt.timedelta(0)
    codes = {d.code for v in p.chart.visits for d in v.diagnoses} | {
        pr.code.code for pr in p.chart.problems}
    assert all(c and re.fullmatch(r"[A-Z]\d[0-9A-Z](\.[0-9A-Z]{1,4})?", c) for c in codes)


def test_the_reports_number_after_the_stroke_patients_and_never_overlap() -> None:
    labs = [k for k, _, _ in bleeds.lab_ids()]
    scans = [k for k, _, _ in bleeds.scan_ids()]
    stroke_ks = [k for k, _, _ in stroke.lab_ids()] + [k for k, _, _ in stroke.scan_ids()]
    assert labs == list(range(bleeds.LAB_FIRST, bleeds.LAB_FIRST + len(labs)))
    assert scans == list(range(bleeds.SCAN_FIRST, bleeds.SCAN_FIRST + len(scans)))
    assert max(stroke_ks) < bleeds.LAB_FIRST == 3001 and max(labs) < bleeds.SCAN_FIRST == 3501
    assert max(k for k, _, _ in cohort.report_ids()) < 1000          # RESULT_ACK 1000 + k


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_are_past_and_nothing_lands_in_the_server_checks_30_days(reset: dt.date) -> None:
    """Every visit and report is before the reset; the last visit is more than 30 days before
    it and the booked revisit more than 30 days after, so demo.doctor's "4 and 4" holds."""
    for p in bleeds.patients(reset):
        days = [v.day(reset) for v in p.chart.visits]
        assert days == sorted(days) and len(set(days)) == len(days)
        assert days[-1] < reset - dt.timedelta(days=30)
        assert p.chart.booking is not None and p.chart.booking[0] > 30
        for s in p.scans:
            assert days[s.ordered] <= s.done[0] < reset
            if s.ordered + 1 < len(days):            # read before the next visit
                nxt = p.chart.visits[s.ordered + 1].past_visit(reset).start
                assert s.performed() + s.read_after < nxt, (p.chart.person.n, s.done)
        for lab in p.chart.labs:
            assert cohort.drawn_at(p.chart, lab, reset)[1] < dt.datetime.combine(
                reset, dt.time(0), tzinfo=ZONE)
        for m in p.chart.medications:              # recorded at the visit it started at
            assert m.started < days[0] or m.started in days, (p.chart.person.n, m.started)


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_no_visit_shares_a_day_with_another_seeded_visit_but_one_walk_in(reset: dt.date) -> None:
    """Every past visit is the demo doctor's at 09:30. Owen Hadley's walk-in on the day of his
    bleed (his CT date, fixed by the spec) is the one shared day: pack 2's Diane Wallace was
    seen that morning too. A fulfilled visit doesn't block the calendar, so both are written."""
    taken = {v.day for h in history.HISTORY.values() for v in h.visits}
    taken |= {v.day(reset) for p in cohort.patients(reset) for v in p.visits}
    taken |= {v.day(reset) for p in stroke.patients(reset) for v in p.chart.visits}
    ours = [v.day(reset) for p in bleeds.patients(reset) for v in p.chart.visits]
    assert len(ours) == len(set(ours))
    assert taken & set(ours) == {_patient(29).bleed}


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    """A value in a note was reported before the note's signature (40 minutes after the
    start); a draw after the visit is never quoted that day."""
    quoted = ((r"LDL (\d+) mg/dL", "13457-7"), (r"[Cc]reatinine (\d+\.\d+) mg/dL", "2160-0"),
              (r"HbA1c (\d+\.\d+)%", "4548-4"), (r"eGFR (\d+)\b(?! to)", "98979-8"),
              (r"TSH (\d+\.\d+)", "3016-3"), (r"CEA (\d+\.\d+)", "2039-6"),
              (r"[Vv]itamin D (\d+) ng/mL", "62292-8"), (r"AST (\d+)", "1920-8"),
              (r"ALT (\d+)", "1742-6"), (r"MCV (\d+)", "787-2"),
              (r"albumin/creatinine (\d+) mg/g", "9318-7"), (r"Hemoglobin (\d+\.\d+)", "718-7"))
    for p in bleeds.patients(reset):
        reported = [(lab, *cohort.drawn_at(p.chart, lab, reset)) for lab in p.chart.labs]
        for i, v in enumerate(p.chart.visits):
            signed = v.past_visit(reset).start + dt.timedelta(minutes=40)
            for pattern, code in quoted:
                for value in re.findall(pattern, _note(v)):
                    assert any(issued <= signed and (code, value) in lab.values
                               for lab, _, issued in reported), (p.chart.person.n, i, value)


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_no_chart_text_quotes_a_volume(n: int) -> None:
    """PATIENTS.md: the charts never quote a volume; only cases.py's precomputed result has
    one."""
    for piece in _chart_text(_patient(n)):
        assert not VOLUME.search(piece), piece


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_no_blood_thinner_or_nsaid_after_the_bleed(n: int) -> None:
    """None is started on or after the bleed day; one taken before it stopped by that day, with
    the reason; none is active."""
    p = _patient(n)
    for m in p.chart.medications:
        name = (m.product.display or "").lower()
        if any(drug in name for drug in THINNERS_AND_NSAIDS):
            assert m.started < p.bleed and m.ended is not None and m.ended <= p.bleed, m
            assert m.stop_reason and ("bleed" in m.stop_reason or "hemorrhage" in
                                      m.stop_reason), m
    plans = " ".join(v.plan for v in p.chart.visits if v.day(demo.DEMO_DAY) > p.bleed)
    assert re.search(r"[Nn]o (aspirin|NSAIDs|naproxen)", plans), n


@pytest.mark.parametrize(("n", "day", "shows"), [(row[0], row[4], row[5]) for row in SPEC])
def test_the_head_ct_is_the_outside_study_on_the_ct_date_in_the_specs_words(
        n: int, day: dt.date, shows: str) -> None:
    p = _patient(n)
    assert p.bleed == day
    [ct] = [s for s in p.scans if s.code == stroke.CT_HEAD and s.done[0] == day]
    assert ct.performer == stroke.HOSPITAL
    assert "skull removed" in ct.findings[0] and ct.findings[0].startswith("Technique:")
    assert ct.findings[1] == f"Findings: {shows}."
    assert shows[1:] in ct.impression
    visit = next(i for i, v in enumerate(p.chart.visits) if v.day(demo.DEMO_DAY) == day)
    assert ct.ordered == visit                    # seen in the clinic and sent in that day
    later = [v for v in p.chart.visits if v.day(demo.DEMO_DAY) > day]
    assert "Outside records reviewed" in later[0].subjective
    assert stroke.HOSPITAL_NAME in later[0].subjective
    [case] = [c for c in cases.CASES.values() if c.patient == n]
    assert (case.report_code, case.report_day) == (stroke.CT_HEAD, day)


def test_patients_4_to_6_live_with_serious_lasting_disability() -> None:
    """The spec's clinician note: very large bleeds into the ventricles; people survive them,
    often with serious disability, so these charts never read as an easy recovery."""
    for n in (26, 27, 28):
        p = _patient(n)
        problems = {pr.code.code for pr in p.chart.problems}
        assert "Z98.2" in problems                           # a permanent shunt
        last = _note(p.chart.visits[-1]).lower()
        assert "lasting" in last and "recover" not in last
        assert any("rehabilitation" in v.subjective for v in p.chart.visits)


def test_the_cancer_histories_are_the_specs() -> None:
    joyce, raymond = _patient(30), _patient(31)
    letrozole = next(m for m in joyce.chart.medications if m.product.code == "200064")
    assert letrozole.ended == dt.date(2022, 6, 7) and letrozole.started.year == 2017
    assert {"Z85.3", "Z92.3", "M85.89"} <= {pr.code.code for pr in joyce.chart.problems}
    assert "Right breast cancer, stage IIA, 2016" in next(
        pr.note for pr in joyce.chart.problems if pr.code.code == "Z85.3")
    assert {"Z85.038", "Z90.49"} <= {pr.code.code for pr in raymond.chart.problems}
    colon = next(pr.note for pr in raymond.chart.problems if pr.code.code == "Z85.038")
    assert "stage II" in colon and "no chemotherapy" in colon and "2023" in colon
    owen = _patient(29)
    assert "no follow-up imaging needed" in next(
        pr.note for pr in owen.chart.problems if pr.code.code == "Z86.79")
    assert all(s.done[0] <= owen.bleed + dt.timedelta(days=8) for s in owen.scans)


# ------------------------------------------------------------------------- on a seeded database
@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every layer up to and including these patients, as a reset loads them."""
    seed_all(migrator_engine, monkeypatch)
    with Session(migrator_engine) as db, db.begin():
        stroke._register(db)
    load_stroke()
    with Session(migrator_engine) as db, db.begin():
        bleeds._register(db)
    load_bleeds()


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_charts_are_written_once_reviewed_and_each_ct_is_on_its_case_day(
        seeded: None, migrator_engine: Engine, admin_engine: Engine) -> None:
    ids = [sid(demo.PATIENT, n) for n, *_ in SPEC]
    with admin_engine.connect() as c:
        visits: dict[object, int] = dict(c.execute(text(
            "SELECT subject_patient_id, count(*) FROM clinical.encounter WHERE "
            "subject_patient_id = ANY(:p) AND status = 'finished' GROUP BY 1"), {"p": ids}).all())
        reports = c.execute(text(
            "SELECT r.id, r.subject_patient_id, k.category_code, r.code_code, r.conclusion, "
            "(r.effective_date_time AT TIME ZONE :z)::date AS d, count(a.id) AS reviewed "
            "FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_category k ON "
            "k.diagnostic_report_id = r.id LEFT JOIN admin.result_acknowledgement a ON "
            "a.diagnostic_report_id = r.id WHERE r.subject_patient_id = ANY(:p) GROUP BY r.id, "
            "k.category_code"), {"p": ids, "z": ZONE.key}).all()
        counts = c.execute(text(
            "SELECT (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
            "ANY(:p)), (SELECT count(*) FROM clinical.family_member_history WHERE patient_id = "
            "ANY(:p)), (SELECT count(*) FROM clinical.procedure WHERE subject_patient_id = "
            "ANY(:p)), (SELECT count(*) FROM clinical.observation WHERE subject_patient_id = "
            "ANY(:p) AND code_code IN ('72166-2', '11331-6'))"), {"p": ids}).one()
        texts = c.execute(text(
            "SELECT o.value_string FROM clinical.observation o JOIN "
            "clinical.diagnostic_report_result x ON x.observation_id = o.id JOIN "
            "clinical.diagnostic_report r ON r.id = x.diagnostic_report_id WHERE "
            "r.subject_patient_id = ANY(:p) AND o.value_string IS NOT NULL"),
            {"p": ids}).scalars().all()
        tenants = set(c.execute(text("SELECT tenant_id FROM clinical.patient WHERE id = ANY(:p)"),
                                {"p": ids}).scalars())
    every = bleeds.patients()
    assert visits == {sid(demo.PATIENT, p.chart.person.n): len(p.chart.visits) for p in every}
    assert len([r for r in reports if r.category_code == "LAB"]) == len(bleeds.lab_ids())
    assert len([r for r in reports if r.category_code == "RAD"]) == len(bleeds.scan_ids())
    assert all(r.reviewed == 1 for r in reports)
    assert tuple(counts) == (sum(len(p.allergies) for p in every),
                             sum(len(p.family) for p in every),
                             sum(len(p.surgeries) for p in every), 2 * len(every))
    assert tenants == {CLINIC_A}
    for folder, case in cases.CASES.items():
        if not folder.startswith("bleed-"):
            continue
        [ct] = [r for r in reports if r.id == cases.report_id(case)]
        assert (ct.subject_patient_id, ct.code_code, ct.d) == (
            sid(demo.PATIENT, case.patient), stroke.CT_HEAD, case.report_day)
        assert ct.conclusion.startswith("Acute bleed: ")
    assert not [t for t in [*texts, *(r.conclusion for r in reports if r.conclusion)]
                if VOLUME.search(t)]
    with Session(migrator_engine) as db, db.begin():
        bleeds._register(db)
    assert load_bleeds() == 0                           # a second run writes nothing


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_no_blood_thinner_or_nsaid_is_active_on_their_lists(
        seeded: None, admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        active = c.execute(text(
            "SELECT lower(medication_codeable_concept_display) FROM clinical.medication_request "
            "WHERE subject_patient_id = ANY(:p) AND status = 'active'"),
            {"p": [sid(demo.PATIENT, n) for n, *_ in SPEC]}).scalars().all()
    assert active and not [m for m in active if any(d in (m or "") for d in THINNERS_AND_NSAIDS)]
