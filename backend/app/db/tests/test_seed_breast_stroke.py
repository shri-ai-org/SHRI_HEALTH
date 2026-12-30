"""The ischemic stroke and breast cancer patients (app.db.seed.breast_stroke, Vimal's chart spec in
PR #870 sections 4 and 5): their charts as the spec describes them, checked as tables first
(names, ages, codes, dates from every reset day, notes against results, no lesion volume
anywhere, no NSAID with apixaban, each report in the spec's words, the three mammogram cases
with no AI result), then on a seeded database: what is written, once, and each mammogram case
on its report with no analysis. Synthetic demo data only; the DICOM files here are made in the
test (a few made-up bytes and a placeholder name), never a real image."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Any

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
    names,
    results,
    starter,
    stroke,
)
from app.db.seed.images import SeedFiles
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import THINNERS_AND_NSAIDS, seeded
from app.db.tests.test_seed_cases import ATTRIBUTION, FakeStore, _load, _manifest
from app.db.tests.test_seed_cohort import RESET_DAYS
from app.db.tests.test_seed_history import _as_migrator
from app.modules.files.tests.fakes import FakeFileCrypto, MemoryFileStore
from app.modules.imaging.tests.dicom_files import Spec, build, uid

__all__ = ["migrator_engine", "seeded"]       # fixtures, used by name
ZONE = demo.CLINIC_ZONE
THERESA, NADIA, CAROL, BEATRIZ = 32, 33, 34, 35
#: The spec's patients (PATIENTS.md sections 4 and 5): n, name, age on the demo day, sex.
SPEC = ((THERESA, "Theresa Vandermeer", 74, "female"), (NADIA, "Nadia Rosenthal", 54, "female"),
        (CAROL, "Carol Hendricks", 63, "female"), (BEATRIZ, "Beatriz Salcedo", 49, "female"))
#: The three mammograms (section 5 and 6): folder, case, patient, report day, side.
MAMMOGRAMS = (("mammo-00039", 15, NADIA, dt.date(2025, 2, 4), "right"),
              ("mammo-00051", 16, CAROL, dt.date(2023, 8, 8), "left"),
              ("mammo-01671", 17, BEATRIZ, dt.date(2026, 9, 1), "left"))
#: The diagnosis month and code of each breast cancer (section 5).
DIAGNOSED = {NADIA: ("2025-02", "C50.911"), CAROL: ("2023-08", "C50.912"),
             BEATRIZ: ("2026-09", "C50.912")}
#: A volume in any wording, as test_seed_bleeds' VOLUME, except that "cc" counts only in lower
#: case: the mammograms' craniocaudal view is "CC" (the spec's own name for it).
VOLUME = re.compile(r"(?<![/\w])m[lL]\b|\bcc\b|(?i:cubic|ABC/2|volume|millilit)")
#: The visit days the spec fixes for Theresa, which other seeded visits share: the stroke on 12
#: November 2024 and apixaban from 26 November 2024.
THERESA_FIXED = {dt.date(2024, 11, 12), dt.date(2024, 11, 26)}


def _patient(n: int, anchor: dt.date | None = None) -> breast_stroke.ChartPatient:
    return next(p for p in breast_stroke.patients(anchor) if p.chart.person.n == n)


def _note(v: cohort.Visit) -> str:
    return " ".join((v.reason, v.subjective, v.objective, v.assessment, v.plan,
                     v.instructions))


def _chart_text(p: breast_stroke.ChartPatient) -> list[str]:
    out = [_note(v) for v in p.chart.visits]
    out += [" ".join((s.reason, *s.findings, s.impression)) for s in p.scans]
    out += [pr.note for pr in p.chart.problems]
    out += [" ".join((m.sig, m.why, m.stop_reason or "")) for m in p.chart.medications]
    out += [lab.reason for lab in p.chart.labs]
    out += [f"{a.description} {a.note}" for a in p.allergies]
    out += [r.note for r in p.family] + [s.note for s in p.surgeries]
    return out


def load_breast_stroke(now: dt.datetime | None = None) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await breast_stroke.load_breast_stroke(engine, now)
        finally:
            await engine.dispose()
    return asyncio.run(go())


# ---------------------------------------------------------------------------------- the tables
def test_the_names_are_the_specs_reserved_and_pass_the_name_rules() -> None:
    """Realistic invented names (D112) through the seed's rules, as test_seed_bleeds checks
    its own: letters only, surnames reserved and shared with no other named person, and no name
    the duplicate check or a search would confuse with another named patient's."""
    people = [(p.given, p.family) for p in (*demo.PATIENTS, *cohort.PATIENTS, *stroke.PATIENTS,
                                            *bleeds.PATIENTS)]
    people += [(p.emergency.given, p.emergency.family) for p in demo.SHOWN_PATIENTS
               if p.emergency]
    people += [(given, family) for _, family, given, *_ in starter.PROVIDERS]
    people += [(name.split()[0], name.split()[-1]) for _, _, _, name, _, _ in demo.DEMO_USERS]
    assert [(p.n, f"{p.given} {p.family}", p.gender) for p in breast_stroke.PATIENTS] == [
        (n, name, sex) for n, name, _, sex in SPEC]
    for p in breast_stroke.PATIENTS:
        assert p.given.isalpha() and p.family.isalpha(), p
        assert p.family in names.RESERVED_SURNAMES and p.family not in names.POOL_FAMILY
        assert p.family not in {family for _, family in people}, p
        g, f = names.normalize(p.given), names.normalize(p.family)
        assert g not in names.TEAM and f"{g} {f}" not in names.FAMOUS, p
        others = [(names.normalize(og), names.normalize(of)) for og, of in [
            *people, *((q.given, q.family) for q in breast_stroke.PATIENTS if q.n != p.n)]]
        for og, of in others:
            assert not (names.within_one_edit(f, of) and names.within_one_edit(g, og)), p
            assert not all(g.startswith(w) or f.startswith(w) for w in (og, of)), p
        assert p.emergency is None and not p.history
    assert {p.n for p in breast_stroke.PATIENTS}.isdisjoint(
        p.n for p in (*cohort.PATIENTS, *stroke.PATIENTS, *bleeds.PATIENTS))


def test_nobody_is_on_todays_list_or_booked_in_the_coming_week() -> None:
    """No demo visit today is required (section 2), and Anand's brief: none today, none in the
    coming week."""
    ours = {p.n for p in breast_stroke.PATIENTS}
    assert all(p.visit is None for p in breast_stroke.PATIENTS)
    assert ours.isdisjoint(demo.VISIT_ORDER)
    assert "breast_stroke" not in {module for module, _ in demo.TODAYS_VISITS}
    assert all(p.chart.booking is not None and p.chart.booking[0] > 30
               for p in breast_stroke.patients())


@pytest.mark.parametrize("day", [*RESET_DAYS, dt.date(2026, 12, 29), dt.date(2027, 3, 1)])
def test_every_age_is_the_specs_on_the_demo_day(day: dt.date) -> None:
    for n, _, age, _ in SPEC:
        assert cohort.age_on(breast_stroke.BORN[n], day) == age, n


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_each_chart_is_rich_and_every_code_and_report_reads(n: int) -> None:
    """Section 2: 6 to 9 visits with vitals, 3 to 6 problems, allergies or a "no known
    allergies" statement, current and stopped medicines with reasons, labs over time,
    surgeries, family and social history, and 2 to 4 imaging reports."""
    p = _patient(n)
    assert 6 <= len(p.chart.visits) <= 9          # visit numbers n*10+1 to n*10+9, never n+1's
    assert 3 <= len(p.chart.problems) <= 6
    assert len(p.family) >= 2 and p.surgeries and p.alcohol
    assert p.allergies or n == BEATRIZ            # Beatriz: the "no known allergies" statement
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


def test_the_reports_number_after_the_bleed_patients_and_never_overlap() -> None:
    labs = [k for k, _, _ in breast_stroke.lab_ids()]
    scans = [k for k, _, _ in breast_stroke.scan_ids()]
    assert labs == list(range(breast_stroke.LAB_FIRST, breast_stroke.LAB_FIRST + len(labs)))
    assert scans == list(range(breast_stroke.SCAN_FIRST, breast_stroke.SCAN_FIRST + len(scans)))
    earlier = [k for k, _, _ in (*stroke.lab_ids(), *stroke.scan_ids(), *bleeds.lab_ids(),
                                 *bleeds.scan_ids())]
    assert max(earlier) < breast_stroke.LAB_FIRST == 4001
    assert max(labs) < breast_stroke.SCAN_FIRST == 4501
    assert max(k for k, _, _ in cohort.report_ids()) < 1000          # RESULT_ACK 1000 + k


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_are_past_and_nothing_lands_in_the_server_checks_30_days(reset: dt.date) -> None:
    """Every visit and report is before the reset; the last visit is more than 30 days before
    it and the booked revisit more than 30 days after, so demo.doctor's "4 and 4" holds."""
    for p in breast_stroke.patients(reset):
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
    """A booked revisit is the demo doctor's at 09:30 on its day, so no two seeded revisits
    share a day (the database refuses a double booking)."""
    ours = [p.chart.booking[0] for p in breast_stroke.patients() if p.chart.booking]
    theirs = [p.booking[0] for p in cohort.patients() if p.booking]
    theirs += [p.chart.booking[0] for p in stroke.patients() if p.chart.booking]
    theirs += [b.chart.booking[0] for b in bleeds.patients() if b.chart.booking]
    assert len(set(ours)) == len(ours) and not set(ours) & set(theirs)


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_no_visit_shares_a_day_with_another_seeded_visit_but_theresas_two(
        reset: dt.date) -> None:
    """Every past visit is the demo doctor's at 09:30. The two days the spec fixes for Theresa
    (her stroke and her apixaban start) are shared with other seeded visits; a fulfilled visit
    doesn't block the calendar, so both are written. No other day is shared."""
    taken = {v.day for h in history.HISTORY.values() for v in h.visits}
    taken |= {v.day(reset) for p in cohort.patients(reset) for v in p.visits}
    taken |= {v.day(reset) for p in stroke.patients(reset) for v in p.chart.visits}
    taken |= {v.day(reset) for b in bleeds.patients(reset) for v in b.chart.visits}
    ours = [v.day(reset) for p in breast_stroke.patients(reset) for v in p.chart.visits]
    assert len(ours) == len(set(ours))
    assert taken & set(ours) <= THERESA_FIXED


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    quoted = ((r"LDL (\d+) mg/dL", "13457-7"), (r"[Cc]reatinine (\d+\.\d+) mg/dL", "2160-0"),
              (r"HbA1c (\d+\.\d+)%", "4548-4"), (r"eGFR (\d+)\b(?! to)", "98979-8"),
              (r"[Vv]itamin D (\d+) ng/mL", "62292-8"),
              (r"albumin/creatinine (\d+) mg/g", "9318-7"), (r"Hemoglobin (\d+\.\d+)", "718-7"))
    for p in breast_stroke.patients(reset):
        reported = [(lab, *cohort.drawn_at(p.chart, lab, reset)) for lab in p.chart.labs]
        for i, v in enumerate(p.chart.visits):
            signed = v.past_visit(reset).start + dt.timedelta(minutes=40)
            for pattern, code in quoted:
                for value in re.findall(pattern, _note(v)):
                    assert any(issued <= signed and (code, value) in lab.values
                               for lab, _, issued in reported), (p.chart.person.n, i, value)


@pytest.mark.parametrize("n", [row[0] for row in SPEC])
def test_no_chart_text_quotes_a_volume(n: int) -> None:
    for piece in _chart_text(_patient(n)):
        assert not VOLUME.search(piece), piece


def test_theresas_stroke_is_the_specs_with_text_reports_only() -> None:
    """Section 4: 12 November 2024, 70 minutes of trouble speaking and right-sided weakness,
    sent by ambulance; head CT no bleeding; CT angiography a clot in the left middle cerebral
    artery; thrombolysis at 2 h 10 min, then the clot removed; MRI on 13 November a small new
    infarct in the left insula; atrial fibrillation; no image (no DICOM case)."""
    p = _patient(THERESA)
    day = dt.date(2024, 11, 12)
    stroke_visit = next(i for i, v in enumerate(p.chart.visits) if v.day(demo.DEMO_DAY) == day)
    note = _note(p.chart.visits[stroke_visit])
    assert "70 minutes" in note and "ambulance" in note and "right" in note
    ct, cta, mri = p.scans
    assert (ct.code, ct.done[0], cta.code, cta.done[0], mri.code, mri.done[0]) == (
        stroke.CT_HEAD, day, stroke.CTA_HEAD_NECK, day, stroke.MR_BRAIN, dt.date(2024, 11, 13))
    assert all(s.performer == stroke.HOSPITAL and s.ordered == stroke_visit for s in p.scans)
    assert "No bleeding" in ct.impression
    assert "left middle cerebral artery" in cta.impression
    assert "left insula" in mri.impression
    after = _note(p.chart.visits[stroke_visit + 1])
    assert "Outside records reviewed" in after and "2 hours 10 minutes" in after
    assert "thrombectomy" in after
    assert THERESA not in {c.patient for c in cases.CASES.values()}
    codes = {d.code for v in p.chart.visits for d in v.diagnoses}
    assert {"I63.412", "I48.91", "I69.320"} <= codes
    assert {"I69.320", "I48.91", "I12.9", "N18.2", "E78.5", "M17.11"} == {
        pr.code.code for pr in p.chart.problems}


def test_theresa_takes_apixaban_from_26_november_and_acetaminophen_never_an_nsaid() -> None:
    """Apixaban 5 mg twice daily since 26 November 2024, atorvastatin 40 mg, metoprolol
    succinate and lisinopril; no NSAID with it (acetaminophen only, because of the apixaban),
    and no other blood thinner."""
    p = _patient(THERESA)
    start = dt.date(2024, 11, 26)
    active = {m.product.code: m for m in p.chart.medications if m.ended is None}
    assert active[stroke.APIXABAN_5.code].started == start
    assert {stroke.ATORVASTATIN_40.code, breast_stroke.METOPROLOL_ER_25.code,
            stroke.LISINOPRIL_20.code, stroke.ACETAMINOPHEN_500.code} <= set(active)
    assert "apixaban" in active[stroke.ACETAMINOPHEN_500.code].why
    for m in p.chart.medications:
        name = (m.product.display or "").lower()
        if any(drug in name for drug in THINNERS_AND_NSAIDS) and "apixaban" not in name:
            assert m.ended is not None and m.ended <= start and "apixaban" in (
                m.stop_reason or ""), m
    later = " ".join(v.plan for v in p.chart.visits if v.day(demo.DEMO_DAY) >= start)
    assert "No NSAIDs" in later or "no NSAIDs" in later


def test_theresas_labs_follow_the_apixaban_and_the_ldl_falls_from_138_to_64() -> None:
    """Creatinine and eGFR every 6 months on apixaban, a yearly blood count, and LDL from 138
    to 64 mg/dL."""
    p = _patient(THERESA)
    start = dt.date(2024, 11, 26)

    def drawn(code: str) -> list[dt.date]:
        return [p.chart.visits[lab.drawn].day(dt.date(2026, 12, 15)) for lab in p.chart.labs
                if lab.code == code]
    kidney = [d for d in drawn("24321-2") if d >= start]
    assert len(kidney) >= 4
    assert all(dt.timedelta(days=120) <= b - a <= dt.timedelta(days=200)
               for a, b in zip(kidney, kidney[1:], strict=False))
    counts = drawn("58410-2")
    assert all(b - a <= dt.timedelta(days=400) for a, b in zip(counts, counts[1:], strict=False))
    ldl = [dict(lab.values)["13457-7"] for lab in p.chart.labs if lab.code == "24331-1"]
    assert (ldl[0], ldl[-1]) == ("138", "64")
    for lab in p.chart.labs:
        if lab.code == "24321-2":
            assert dict(lab.values)["98979-8"].isdigit()      # the eGFR with each creatinine


@pytest.mark.parametrize(("folder", "case_n", "n", "day", "side"), MAMMOGRAMS)
def test_each_mammogram_is_an_outside_report_in_the_specs_words_and_its_case(
        folder: str, case_n: int, n: int, day: dt.date, side: str) -> None:
    """Section 5: outside films, digitized; both views (CC and MLO) of the side given; density
    B; an irregular, spiculated mass; BI-RADS 5. The case is its study, with no precomputed
    result (no AI is run on these images)."""
    p = _patient(n)
    code = breast_stroke.MAMMOGRAM_SIDE[side]       # one breast's, Vimal on #944
    assert code == {"right": "26348-3", "left": "26347-5"}[side]
    [report] = [s for s in p.scans if s.code == code and s.done[0] == day]
    technique, findings = report.findings
    assert technique.startswith("Technique: outside films, digitized")
    assert f"of the {side} breast" in technique and "(CC)" in technique and "(MLO)" in technique
    assert "density B" in findings and f"irregular, spiculated mass in the {side} breast" in (
        findings)
    assert "BI-RADS 5" in report.impression and report.performer == stroke.HOSPITAL
    assert not re.search(r"\d+(\.\d+)? ?(mm|cm)\b", " ".join((*report.findings,
                                                              report.impression)))
    case = cases.CASES[folder]
    assert (case.n, case.patient, case.report_code, case.report_day, case.precomputed) == (
        case_n, n, code, day, ())
    assert side in case.description
    [k] = [k for k, q, s in breast_stroke.scan_ids()
           if (q.chart.person.n, s.code, s.done[0]) == (n, code, day)]
    assert cases.report_id(case) == sid(cohort.COHORT_REPORT, k)
    month, cancer_code = DIAGNOSED[n]
    [cancer] = [pr for pr in p.chart.problems if pr.code.code == cancer_code]
    assert cancer.onset == month and day.isoformat().startswith(month)
    ordered = p.chart.visits[report.ordered]
    assert f"lump in the {side} breast" in _note(ordered).lower()


def test_the_breast_stories_are_the_specs() -> None:
    nadia, carol, beatriz = _patient(NADIA), _patient(CAROL), _patient(BEATRIZ)
    cancer = next(pr.note for pr in nadia.chart.problems if pr.code.code == "C50.911")
    assert "stage IIA" in cancer and "ER and PR positive, HER2 negative" in cancer
    assert "Genetic test negative" in cancer and "7 November 2025" in cancer
    active = {m.product.code for m in nadia.chart.medications if m.ended is None}
    assert bleeds.LETROZOLE_2_5.code in active
    assert "G62.0" in {pr.code.code for pr in nadia.chart.problems}            # the feet
    cancer = next(pr.note for pr in carol.chart.problems if pr.code.code == "C50.912")
    assert "stage IA" in cancer and "ER positive" in cancer
    active = {m.product.code for m in carol.chart.medications if m.ended is None}
    assert {breast_stroke.ANASTROZOLE_1.code, breast_stroke.ALENDRONATE_70.code} <= active
    assert {"M81.0", "E11.9", "I10"} <= {pr.code.code for pr in carol.chart.problems}
    # Beatriz: in treatment now, oncology leads, we follow blood pressure and mood; a port.
    last = _note(beatriz.chart.visits[-1])
    assert "blood counts before each cycle" in last and "port" in last
    assert "Nausea" in last and "Oncology leads" in _note(beatriz.chart.visits[-2])
    assert {"C50.912", "Z17.0", "I10", "F43.23", "Z95.828"} == {
        pr.code.code for pr in beatriz.chart.problems}
    assert not beatriz.allergies
    # Vimal on #944: stage and receptors, which decide chemotherapy before surgery.
    cancer = next(pr.note for pr in beatriz.chart.problems if pr.code.code == "C50.912")
    assert "stage IIB" in cancer and "ER and PR positive, HER2 negative" in cancer
    diagnosed = _note(next(v for v in beatriz.chart.visits if v.when == dt.date(2026, 9, 23)))
    assert "invasive ductal carcinoma" in diagnosed and "stage IIB" in diagnosed
    assert "one lymph node in the left armpit found on ultrasound and positive on biopsy" in (
        diagnosed)
    # Nadia's radiation from 24 September 2025 (Vimal: about 6 weeks after a lumpectomy).
    assert "Radiation to the right breast from 24 September." in _note(next(
        v for v in nadia.chart.visits if v.when == dt.date(2025, 8, 14)))
    # Carol's yearly mammogram of May 2026, in her last visit.
    assert "Yearly mammogram in May (outside): unchanged, benign." in _note(
        carol.chart.visits[-1])


# ------------------------------------------------------------------------- on a seeded database
@pytest.fixture
def seeded_all(seeded: None, migrator_engine: Engine) -> None:
    """Every layer up to and including these patients, as a reset loads them (bleeds' fixture,
    then this module)."""
    with Session(migrator_engine) as db, db.begin():
        breast_stroke._register(db)
    load_breast_stroke()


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
            "ANY(:p)), (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
            ":b AND code_code = '716186003'), (SELECT count(*) FROM "
            "clinical.family_member_history WHERE patient_id = ANY(:p)), (SELECT count(*) FROM "
            "clinical.procedure WHERE subject_patient_id = ANY(:p)), (SELECT count(*) FROM "
            "clinical.observation WHERE subject_patient_id = ANY(:p) AND code_code IN "
            "('72166-2', '11331-6'))"), {"p": ids, "b": sid(demo.PATIENT, BEATRIZ)}).one()
        tenants = set(c.execute(text("SELECT tenant_id FROM clinical.patient WHERE id = ANY(:p)"),
                                {"p": ids}).scalars())
        active = c.execute(text(
            "SELECT lower(medication_codeable_concept_display) FROM clinical.medication_request "
            "WHERE subject_patient_id = :p AND status = 'active'"),
            {"p": sid(demo.PATIENT, THERESA)}).scalars().all()
        today = c.execute(text(
            "SELECT count(*) FROM clinical.appointment WHERE subject_patient_id = ANY(:p) AND "
            "status = 'booked' AND start < now() + interval '30 days'"), {"p": ids}).scalar()
    every = breast_stroke.patients()
    assert visits == {sid(demo.PATIENT, p.chart.person.n): len(p.chart.visits) for p in every}
    assert len([r for r in reports if r.category_code == "LAB"]) == len(
        breast_stroke.lab_ids())
    assert len([r for r in reports if r.category_code == "RAD"]) == len(
        breast_stroke.scan_ids())
    assert all(r.reviewed == 1 for r in reports)
    assert tuple(counts) == (sum(len(p.allergies) for p in every) + 1, 1,
                             sum(len(p.family) for p in every),
                             sum(len(p.surgeries) for p in every), 2 * len(every))
    assert tenants == {CLINIC_A}
    assert any("apixaban" in (m or "") for m in active)
    assert not [m for m in active if any(d in (m or "") for d in THINNERS_AND_NSAIDS)
                and "apixaban" not in (m or "")]
    assert today == 0                               # nothing booked in the next 30 days
    assert not [r.conclusion for r in reports if r.conclusion and VOLUME.search(r.conclusion)]
    with Session(migrator_engine) as db, db.begin():
        breast_stroke._register(db)
    assert load_breast_stroke() == 0                    # a second run writes nothing


def _mammogram_entry(tmp: Path, name: str, base: int) -> dict[str, Any]:
    """One synthetic case: two made-up mammogram views (a few bytes, a placeholder name), no
    outline, written under ``tmp``, and its manifest entry."""
    (tmp / name).mkdir(parents=True, exist_ok=True)
    listed = []
    for i, view in enumerate(("CC", "MLO"), start=1):
        data = build(Spec(study=uid(base), series=uid(base + 1), sop=uid(base + 10 + i),
                          patient_name="DEMO^MAMMO", patient_id="DEMO-CASE", modality="MG",
                          description=f"Synthetic mammogram {view}"))
        (tmp / name / f"IM{i:04d}.dcm").write_bytes(data)
        listed.append({"file": f"IM{i:04d}.dcm", "sha256": hashlib.sha256(data).hexdigest(),
                       "sizeBytes": len(data)})
    return {"folder": name, "studyInstanceUid": uid(base), "seriesInstanceUid": uid(base + 1),
            "attribution": ATTRIBUTION, "files": listed}


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_each_mammogram_case_is_its_patients_study_with_no_analysis_once(
        seeded_all: None, admin_engine: Engine, tmp_path: Path) -> None:
    """The three cases from one synthetic manifest: each study on its patient's mammogram
    report of the case's day, with its description, and no precomputed result or analysis; a
    second run writes nothing."""
    entries = [_mammogram_entry(tmp_path, folder, 9000 + 100 * i)
               for i, (folder, *_) in enumerate(MAMMOGRAMS)]
    listed = cases.case_manifest(_manifest(tmp_path, entries))
    assert [c.folder for c in listed] == [m[0] for m in MAMMOGRAMS]
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    ids = [sid(cases.CASE_STUDY, n) for _, n, *_ in MAMMOGRAMS]
    with admin_engine.connect() as c:                # an earlier run may have written them
        before = c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = "
                                "ANY(:s)"), {"s": ids}).scalar()
    assert _load(store, files, listed) == (0 if before == len(MAMMOGRAMS) else len(MAMMOGRAMS))
    assert _load(store, files, listed) == 0                       # a second run: nothing
    with admin_engine.connect() as c:
        rows = {r.id: r for r in c.execute(text(
            "SELECT s.id, s.subject_patient_id, s.diagnostic_report_id, s.description, "
            "s.number_of_instances, r.code_code, r.conclusion, "
            "(r.effective_date_time AT TIME ZONE :z)::date AS d FROM clinical.imaging_study s "
            "JOIN clinical.diagnostic_report r ON r.id = s.diagnostic_report_id WHERE s.id = "
            "ANY(:s)"), {"s": ids, "z": ZONE.key})}
        ai = c.execute(text(
            "SELECT (SELECT count(*) FROM admin.imaging_analysis_precomputed WHERE "
            "imaging_study_id = ANY(:s)) + (SELECT count(*) FROM admin.imaging_analysis "
            "WHERE imaging_study_id = ANY(:s))"), {"s": ids}).scalar()
    assert ai == 0
    for folder, n, patient, day, side in MAMMOGRAMS:
        row = rows[sid(cases.CASE_STUDY, n)]
        assert (row.subject_patient_id, row.diagnostic_report_id, row.code_code, row.d,
                row.number_of_instances) == (
            sid(demo.PATIENT, patient), cases.report_id(cases.CASES[folder]),
            breast_stroke.MAMMOGRAM_SIDE[side], day, 2)
        assert row.description == cases.CASES[folder].description and side in row.description
        assert "BI-RADS 5" in row.conclusion
