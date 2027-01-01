"""The first four lung cancer patients (app.db.seed.lung, Vimal's chart spec in PR #870 section
7, D144): their charts as the spec describes them, checked as tables first (names, ages, codes,
dates from every reset day, notes against results, no size or volume anywhere, each outside CT
in the spec's words, the four cases with Vimal's precomputed nodules), then on a seeded
database: what is written, once, and each CT case on its report with its finished analysis.
Synthetic demo data only; the DICOM files here are made in the test (a few made-up bytes and a
placeholder name), never a real image."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A
from app.db.seed import (
    bleeds,
    breast_stroke,
    cases,
    cohort,
    demo,
    history,
    lung,
    names,
    results,
    starter,
    stroke,
)
from app.db.seed.images import SeedFiles
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import seeded
from app.db.tests.test_seed_cases import FakeStore, _entry, _load, _manifest
from app.db.tests.test_seed_cohort import RESET_DAYS
from app.db.tests.test_seed_history import _as_migrator
from app.modules.files.tests.fakes import FakeFileCrypto, MemoryFileStore

__all__ = ["migrator_engine", "seeded"]       # fixtures, used by name
ZONE = demo.CLINIC_ZONE
YVONNE, ESTELLE, DESMOND, ANITA = 36, 37, 38, 39
#: The spec's patients (PATIENTS.md section 7): n, name, age on the demo day, sex.
SPEC = ((YVONNE, "Yvonne Hartigan", 57, "female"), (ESTELLE, "Estelle Pomeroy", 71, "female"),
        (DESMOND, "Desmond Brannigan", 68, "male"), (ANITA, "Anita Deshpande", 62, "female"))
#: The four outside CTs (section 7): folder, case, patient, CT day, with contrast, seconds, and
#: each nodule's diameter (mm) and volume (mL), as Vimal's `Precomputed` table gives them.
LUNG_CTS = (
    ("lung-0163", 18, YVONNE, dt.date(2025, 3, 18), True, 675, (("19.3", "3.26"),)),
    ("lung-0267", 19, ESTELLE, dt.date(2024, 8, 6), False, 1103,
     (("31.3", "11.78"), ("4.8", "0.08"), ("2.6", "0.01"))),
    ("lung-0610", 20, DESMOND, dt.date(2026, 2, 10), False, 1360,
     (("10.1", "0.37"), ("5.1", "0.06"))),
    ("lung-0905", 21, ANITA, dt.date(2026, 10, 6), True, 732, (("11.3", "0.57"), ("2.9", "0.01"))),
)
#: The report wording the spec gives for each scan (section 7's "What the scan shows").
SHOWS = {
    YVONNE: ("A solid mass at the base of the left lung, toward the front, against the outer "
             "chest wall.", "No other nodule."),
    ESTELLE: ("A large solid mass in the right lower lobe, at the back, against the chest wall.",
              "A tiny, hardened (calcified) nodule in the right upper lobe."),
    DESMOND: ("A small solid nodule at the top of the right lung, at the back.",
              "A very small nodule on the left side."),
    ANITA: ("A solid nodule at the back of the right lung, beside the spine.", "No other nodule."),
}
#: Each cancer's diagnosis code before treatment, and the history codes of "Now" (section 7;
#: C34.12 and C34.31 for Yvonne and Estelle are Anand's choice on #870).
DIAGNOSIS = {YVONNE: "C34.12", ESTELLE: "C34.31", DESMOND: "C34.11", ANITA: "C34.31"}
NOW = {YVONNE: {"Z85.118", "Z90.2"}, ESTELLE: {"Z85.118", "Z90.2"},
       DESMOND: {"Z85.118", "Z92.3"}, ANITA: {"C34.31", "C77.1"}}
#: The one visit day another seeded visit may share (the test's docstring says why).
ANITA_FIXED = {dt.date(2026, 11, 9)}
#: A size or a volume in any wording: no chart text quotes one (section 7).
SIZE_OR_VOLUME = re.compile(
    r"(?<![/\w])m[lL]\b|\bcc\b|(?i:cubic|volume|millilit|millimet|centimet)"
    r"|\d+(\.\d+)? ?(mm|cm)\b")


def _patient(n: int, anchor: dt.date | None = None) -> lung.ChartPatient:
    return next(p for p in lung.patients(anchor) if p.chart.person.n == n)


def _note(v: cohort.Visit) -> str:
    return " ".join((v.reason, v.subjective, v.objective, v.assessment, v.plan,
                     v.instructions))


def _chart_text(p: lung.ChartPatient) -> list[str]:
    out = [_note(v) for v in p.chart.visits]
    out += [" ".join((s.reason, *s.findings, s.impression)) for s in p.scans]
    out += [pr.note for pr in p.chart.problems]
    out += [" ".join((m.sig, m.why, m.stop_reason or "")) for m in p.chart.medications]
    out += [lab.reason for lab in p.chart.labs]
    out += [f"{a.description} {a.note}" for a in p.allergies]
    out += [r.note for r in p.family] + [s.note for s in p.surgeries]
    return out


def load_lung(now: dt.datetime | None = None) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await lung.load_lung(engine, now)
        finally:
            await engine.dispose()
    return asyncio.run(go())


# ---------------------------------------------------------------------------------- the tables
def test_the_names_are_the_specs_reserved_and_pass_the_name_rules() -> None:
    """Realistic invented names (D112) through the seed's rules, as test_seed_breast_stroke
    checks its own."""
    people = [(p.given, p.family) for p in (*demo.PATIENTS, *cohort.PATIENTS, *stroke.PATIENTS,
                                            *bleeds.PATIENTS, *breast_stroke.PATIENTS)]
    people += [(p.emergency.given, p.emergency.family) for p in demo.SHOWN_PATIENTS
               if p.emergency]
    people += [(given, family) for _, family, given, *_ in starter.PROVIDERS]
    people += [(name.split()[0], name.split()[-1]) for _, _, _, name, _, _ in demo.DEMO_USERS]
    assert [(p.n, f"{p.given} {p.family}", p.gender) for p in lung.PATIENTS] == [
        (n, name, sex) for n, name, _, sex in SPEC]
    for p in lung.PATIENTS:
        assert p.given.isalpha() and p.family.isalpha(), p
        assert p.family in names.RESERVED_SURNAMES and p.family not in names.POOL_FAMILY
        assert p.family not in {family for _, family in people}, p
        g, f = names.normalize(p.given), names.normalize(p.family)
        assert g not in names.TEAM and f"{g} {f}" not in names.FAMOUS, p
        others = [(names.normalize(og), names.normalize(of)) for og, of in [
            *people, *((q.given, q.family) for q in lung.PATIENTS if q.n != p.n)]]
        for og, of in others:
            assert not (names.within_one_edit(f, of) and names.within_one_edit(g, og)), p
            assert not all(g.startswith(w) or f.startswith(w) for w in (og, of)), p
        assert p.emergency is None and not p.history
    assert {p.n for p in lung.PATIENTS}.isdisjoint(
        p.n for p in (*cohort.PATIENTS, *stroke.PATIENTS, *bleeds.PATIENTS,
                      *breast_stroke.PATIENTS))


def test_nobody_is_on_todays_list_or_booked_in_the_coming_week() -> None:
    ours = {p.n for p in lung.PATIENTS}
    assert all(p.visit is None for p in lung.PATIENTS)
    assert ours.isdisjoint(demo.VISIT_ORDER)
    assert "lung" not in {module for module, _ in demo.TODAYS_VISITS}
    assert all(p.chart.booking is not None and p.chart.booking[0] > 30
               for p in lung.patients())


@pytest.mark.parametrize("day", [*RESET_DAYS, dt.date(2026, 12, 29), dt.date(2027, 1, 6),
                                 dt.date(2027, 3, 1)])
def test_every_age_is_the_specs_on_the_demo_day(day: dt.date) -> None:
    for n, _, age, _ in SPEC:
        assert cohort.age_on(lung.BORN[n], day) == age, n


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_each_chart_is_rich_and_every_code_and_report_reads(n: int) -> None:
    """Section 2: 6 to 9 visits with vitals, 3 to 6 problems, allergies, current and stopped
    medicines with reasons, labs over time, surgeries, family and social history, and 2 to 4
    imaging reports."""
    p = _patient(n)
    assert 6 <= len(p.chart.visits) <= 9          # visit numbers n*10+1 to n*10+9, never n+1's
    assert 3 <= len(p.chart.problems) <= 6
    assert len(p.family) >= 2 and p.surgeries and p.alcohol and p.allergies
    assert 2 <= len(p.scans) <= 4
    assert any(m.ended is None for m in p.chart.medications)
    assert any(m.ended is not None for m in p.chart.medications)
    assert all(m.stop_reason for m in p.chart.medications if m.ended is not None)
    assert len({p.chart.visits[lab.drawn].day(demo.DEMO_DAY).year for lab in p.chart.labs}) >= 2
    for lab in p.chart.labs:
        assert lab.code in results.LOINC and lab.how in (cohort.AFTER, cohort.POC, cohort.EARLY)
        for code, value in lab.values:
            assert code in results.LOINC and ((code, "") in results.RANGES
                                              or (code, "F") in results.RANGES), code
            float(value)
    for s in p.scans:
        assert s.code in results.LOINC and s.code in results.SHORT
        assert s.findings and s.impression and s.read_after > dt.timedelta(0)
    codes = {d.code for v in p.chart.visits for d in v.diagnoses} | {
        pr.code.code for pr in p.chart.problems}
    assert all(c and re.fullmatch(r"[A-Z]\d[0-9A-Z](\.[0-9A-Z]{1,4})?", c) for c in codes)


def test_the_reports_number_after_the_breast_patients_and_never_overlap() -> None:
    labs = [k for k, _, _ in lung.lab_ids()]
    scans = [k for k, _, _ in lung.scan_ids()]
    assert labs == list(range(lung.LAB_FIRST, lung.LAB_FIRST + len(labs)))
    assert scans == list(range(lung.SCAN_FIRST, lung.SCAN_FIRST + len(scans)))
    earlier = [k for k, _, _ in (*breast_stroke.lab_ids(), *breast_stroke.scan_ids())]
    assert max(earlier) < lung.LAB_FIRST == 5001
    assert max(labs) < lung.SCAN_FIRST == 5501


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_are_past_and_nothing_lands_in_the_server_checks_30_days(reset: dt.date) -> None:
    """Every visit and report is before the reset; the last visit is more than 30 days before
    it and the booked revisit more than 30 days after, so demo.doctor's "4 and 4" holds."""
    for p in lung.patients(reset):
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
        for problem in p.chart.problems:
            assert 0 <= problem.at < len(days)


def test_each_revisit_has_a_day_of_its_own() -> None:
    ours = [p.chart.booking[0] for p in lung.patients() if p.chart.booking]
    theirs = [p.booking[0] for p in cohort.patients() if p.booking]
    theirs += [p.chart.booking[0] for p in stroke.patients() if p.chart.booking]
    theirs += [b.chart.booking[0] for b in bleeds.patients() if b.chart.booking]
    theirs += [b.chart.booking[0] for b in breast_stroke.patients() if b.chart.booking]
    assert len(set(ours)) == len(ours) and not set(ours) & set(theirs)


@pytest.mark.parametrize("reset", [*RESET_DAYS, dt.date(2027, 1, 1)])
def test_no_visit_shares_a_day_with_another_seeded_visit_but_anitas_after_surgery(
        reset: dt.date) -> None:
    """Every past visit is the demo doctor's at 09:30. Anita's visit after surgery (5 days
    after it, the last day the server check's 30 days allow on every reset day here) falls on
    another patient's relative visit on some reset days, as every weekday in that window does;
    a fulfilled visit doesn't block the calendar, so both are written. No other day is
    shared."""
    taken = {v.day for h in history.HISTORY.values() for v in h.visits}
    taken |= {v.day(reset) for p in cohort.patients(reset) for v in p.visits}
    taken |= {v.day(reset) for p in stroke.patients(reset) for v in p.chart.visits}
    taken |= {v.day(reset) for b in bleeds.patients(reset) for v in b.chart.visits}
    taken |= {v.day(reset) for b in breast_stroke.patients(reset) for v in b.chart.visits}
    ours = [v.day(reset) for p in lung.patients(reset) for v in p.chart.visits]
    assert len(ours) == len(set(ours))
    assert taken & set(ours) <= ANITA_FIXED


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    quoted = ((r"LDL (\d+) mg/dL", "13457-7"), (r"[Cc]reatinine (\d+\.\d+) mg/dL", "2160-0"),
              (r"HbA1c (\d+\.\d+)%", "4548-4"), (r"eGFR (\d+)\b(?! to)", "98979-8"),
              (r"TSH (\d+\.\d+)", "3016-3"), (r"Hemoglobin (\d+\.\d+)", "718-7"))
    for p in lung.patients(reset):
        reported = [(lab, *cohort.drawn_at(p.chart, lab, reset)) for lab in p.chart.labs]
        for i, v in enumerate(p.chart.visits):
            signed = v.past_visit(reset).start + dt.timedelta(minutes=40)
            for pattern, code in quoted:
                for value in re.findall(pattern, _note(v)):
                    assert any(issued <= signed and (code, value) in lab.values
                               for lab, _, issued in reported), (p.chart.person.n, i, value)


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_no_chart_text_quotes_a_size_or_a_volume(n: int) -> None:
    """Section 7: no size or volume in any chart text, the radiologists' included."""
    for piece in _chart_text(_patient(n)):
        assert not SIZE_OR_VOLUME.search(piece), piece


@pytest.mark.parametrize(("folder", "case_n", "n", "day", "contrast", "seconds", "nodules"),
                         LUNG_CTS)
def test_each_outside_ct_is_in_the_specs_words_and_its_case_has_vimals_nodules(
        folder: str, case_n: int, n: int, day: dt.date, contrast: bool, seconds: int,
        nodules: tuple[tuple[str, str], ...]) -> None:
    """Section 7: the outside hospital's chest CT, with or without contrast as Vimal's codes
    say, naming every nodule the radiologists marked; whole, so nothing was removed. The case
    is that report's study, with TotalSegmentator's nodules as Vimal's table lists them, the
    specks no radiologist marked included, always precomputed (D144)."""
    p = _patient(n)
    code = "24628-0" if contrast else "106845-1"
    [report] = [s for s in p.scans if s.code == code and s.done[0] == day]
    technique, findings = report.findings
    assert technique.startswith("Technique: the outside hospital's axial CT of the chest")
    assert ("with intravenous contrast" in technique) == contrast
    assert not re.search(r"removed|skull", technique)
    assert all(words in findings for words in SHOWS[n]), findings
    assert report.performer == stroke.HOSPITAL and "tissue diagnosis" in report.impression.lower()
    assert not re.search(r"\b(cancer|carcinoma)\b(?! recommended)", findings)
    case = cases.CASES[folder]
    assert (case.n, case.patient, case.report_code, case.report_day) == (case_n, n, code, day)
    [result] = case.precomputed
    assert (result.kind, result.model_name, result.model_version, result.model_license,
            result.runtime_seconds, result.bleed_volume_ml, result.nodule_count) == (
        "lung", "TotalSegmentator lung_nodules", "2.18.0", "Apache-2.0", seconds, None,
        len(nodules))
    assert result.nodules == tuple((Decimal(d), Decimal(v)) for d, v in nodules)
    assert [d for d, _ in result.nodules] == sorted((d for d, _ in result.nodules), reverse=True)
    [k] = [k for k, q, s in lung.scan_ids()
           if (q.chart.person.n, s.code, s.done[0]) == (n, code, day)]
    assert cases.report_id(case) == sid(cohort.COHORT_REPORT, k)


def test_the_diagnosis_comes_from_a_biopsy_and_now_is_the_specs() -> None:
    """Section 7: the diagnosis from an invented biopsy, never from the scan's report or the
    AI; each cancer's code, stage and course, and the codes of "Now"."""
    stages = {YVONNE: "stage IB", ESTELLE: "stage IIB", DESMOND: "stage IA", ANITA: "stage IIB"}
    kinds = {YVONNE: "adenocarcinoma", ESTELLE: "squamous cell carcinoma",
             DESMOND: "adenocarcinoma", ANITA: "adenocarcinoma"}
    for n, *_ in SPEC:
        p = _patient(n)
        diagnosed = next(v for v in p.chart.visits if DIAGNOSIS[n] in {d.code for d in
                                                                       v.diagnoses})
        assert "biopsy" in _note(diagnosed) and kinds[n] in _note(diagnosed)
        assert all(kinds[n] not in " ".join((*s.findings, s.impression)) for s in p.scans)
        assert any(stages[n] in pr.note for pr in p.chart.problems), n
        assert NOW[n] <= {pr.code.code for pr in p.chart.problems}, n
    assert "EGFR" in _note(_patient(ANITA).chart.visits[-2])
    assert "osimertinib" in _note(_patient(ANITA).chart.visits[-1])
    assert "16 December" in _note(_patient(ANITA).chart.visits[-1])
    assert _patient(ANITA).chart.smoking == history.NEVER_SMOKED
    assert _patient(DESMOND).chart.smoking == lung.LIGHT_SMOKER
    assert "too poor for surgery" in _note(_patient(DESMOND).chart.visits[4])
    assert "Four rounds" in _note(_patient(ESTELLE).chart.visits[4]) or "four rounds" in _note(
        _patient(ESTELLE).chart.visits[4])


def test_no_report_describes_what_the_scans_dont_show() -> None:
    """Vimal on #1002: the scans show no emphysema (at most 1.3% of any third of a lung below
    -950 HU), so no report says so; the COPD diagnoses stand without it."""
    for n, *_ in SPEC:
        for s in _patient(n).scans:
            assert "emphysema" not in " ".join((s.reason, *s.findings, s.impression)).lower()
    assert any(pr.code.code == "J44.9" for pr in _patient(ESTELLE).chart.problems)
    assert any(pr.code.code == "J44.9" for pr in _patient(DESMOND).chart.problems)


def test_later_scans_say_what_changed_in_words() -> None:
    """Section 7: later scans are text only (no case) and say what changed in words; Desmond's
    small left nodule is unchanged on two later scans."""
    in_cases = {(c.patient, c.report_code, c.report_day) for c in cases.CASES.values()}
    for n, *_ in SPEC:
        later = [s for s in _patient(n).scans
                 if s.code in ("24628-0", "106845-1")
                 and (n, s.code, s.done[0]) not in in_cases]
        assert all(re.search(r"unchanged|smaller|No sign", s.impression) for s in later), n
    desmond = [s for s in _patient(DESMOND).scans if s.done[0] > dt.date(2026, 2, 10)]
    assert len(desmond) == 2 and all("unchanged" in " ".join(s.findings) for s in desmond)


# ------------------------------------------------------------------------- on a seeded database
@pytest.fixture
def seeded_all(seeded: None, migrator_engine: Engine) -> None:
    """Every layer up to the bleeds (their fixture), then these patients."""
    with Session(migrator_engine) as db, db.begin():
        lung._register(db)
    load_lung()


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_charts_are_written_once_and_reviewed(
        seeded_all: None, migrator_engine: Engine, admin_engine: Engine) -> None:
    ids = [sid(demo.PATIENT, n) for n, *_ in SPEC]
    with admin_engine.connect() as c:
        visits: dict[object, int] = dict(c.execute(text(
            "SELECT subject_patient_id, count(*) FROM clinical.encounter WHERE "
            "subject_patient_id = ANY(:p) AND status = 'finished' GROUP BY 1"), {"p": ids}).all())
        reports = c.execute(text(
            "SELECT r.id, k.category_code, r.conclusion, count(a.id) AS reviewed "
            "FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_category k ON "
            "k.diagnostic_report_id = r.id LEFT JOIN admin.result_acknowledgement a ON "
            "a.diagnostic_report_id = r.id WHERE r.subject_patient_id = ANY(:p) GROUP BY r.id, "
            "k.category_code"), {"p": ids}).all()
        counts = c.execute(text(
            "SELECT (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
            "ANY(:p)), (SELECT count(*) FROM clinical.family_member_history WHERE patient_id = "
            "ANY(:p)), (SELECT count(*) FROM clinical.procedure WHERE subject_patient_id = "
            "ANY(:p))"), {"p": ids}).one()
        tenants = set(c.execute(text("SELECT tenant_id FROM clinical.patient WHERE id = ANY(:p)"),
                                {"p": ids}).scalars())
        soon = c.execute(text(
            "SELECT count(*) FROM clinical.appointment WHERE subject_patient_id = ANY(:p) AND "
            "status = 'booked' AND start < now() + interval '30 days'"), {"p": ids}).scalar()
    every = lung.patients()
    assert visits == {sid(demo.PATIENT, p.chart.person.n): len(p.chart.visits) for p in every}
    assert len([r for r in reports if r.category_code == "LAB"]) == len(lung.lab_ids())
    assert len([r for r in reports if r.category_code == "RAD"]) == len(lung.scan_ids())
    assert all(r.reviewed == 1 for r in reports)
    assert tuple(counts) == (sum(len(p.allergies) for p in every),
                             sum(len(p.family) for p in every),
                             sum(len(p.surgeries) for p in every))
    assert tenants == {CLINIC_A}
    assert soon == 0                                # nothing booked in the next 30 days
    assert not [r.conclusion for r in reports
                if r.conclusion and SIZE_OR_VOLUME.search(r.conclusion)]
    with Session(migrator_engine) as db, db.begin():
        lung._register(db)
    assert load_lung() == 0                         # a second run writes nothing


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_each_lung_case_is_its_patients_study_with_its_finished_analysis_once(
        seeded_all: None, admin_engine: Engine, tmp_path: Path) -> None:
    """The four cases from one synthetic manifest (made-up slices and outline): each study on
    its patient's CT report of the case's day, its precomputed nodules, and the finished,
    unacknowledged analysis that copies them; a second run writes nothing."""
    entries = [_entry(tmp_path, folder, 9500 + 100 * i) for i, (folder, *_) in
               enumerate(LUNG_CTS)]
    listed = cases.case_manifest(_manifest(tmp_path, entries))
    assert [c.folder for c in listed] == [m[0] for m in LUNG_CTS]
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    ids = [sid(cases.CASE_STUDY, n) for _, n, *_ in LUNG_CTS]
    with admin_engine.connect() as c:                # an earlier run may have written them
        before = c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = "
                                "ANY(:s)"), {"s": ids}).scalar()
    assert _load(store, files, listed) > 0 or before == len(LUNG_CTS)
    assert _load(store, files, listed) == 0                       # a second run: nothing
    with admin_engine.connect() as c:
        rows = {r.id: r for r in c.execute(text(
            "SELECT s.id, s.subject_patient_id, s.diagnostic_report_id, r.code_code, "
            "(r.effective_date_time AT TIME ZONE :z)::date AS d FROM clinical.imaging_study s "
            "JOIN clinical.diagnostic_report r ON r.id = s.diagnostic_report_id WHERE s.id = "
            "ANY(:s)"), {"s": ids, "z": ZONE.key})}
        analyses = {r.imaging_study_id: r for r in c.execute(text(
            "SELECT imaging_study_id, kind, status, precomputed, nodule_count, nodules, "
            "acknowledged_at FROM admin.imaging_analysis WHERE imaging_study_id = ANY(:s)"),
            {"s": ids})}
    for folder, n, patient, day, contrast, _, nodules in LUNG_CTS:
        study = sid(cases.CASE_STUDY, n)
        row = rows[study]
        assert (row.subject_patient_id, row.diagnostic_report_id, row.code_code, row.d) == (
            sid(demo.PATIENT, patient), cases.report_id(cases.CASES[folder]),
            "24628-0" if contrast else "106845-1", day)
        a = analyses[study]
        assert (a.kind, a.status, a.precomputed, a.nodule_count, a.acknowledged_at) == (
            "lung", "succeeded", True, len(nodules), None)
        assert [(x["diameterMm"], x["volumeMl"]) for x in a.nodules] == [
            (float(d), float(v)) for d, v in nodules]
