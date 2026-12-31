"""The stroke patients (app.db.seed.stroke, #635): Gerald Whitaker's chart as the plan
(~/shri-notes/stroke-seed-plan.md) describes it, checked as tables first (names, codes, dates
from every reset day, notes against results, no aspirin after the bleed), then on a seeded
database: what is written, once, text only without an image folder, and an image named by its
``studyDate`` on its one report. Synthetic demo data only."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A
from app.db.seed import cohort, demo, history, images, results, stroke, stroke_stay
from app.db.seed.starter import sid
from app.db.tests import seed_images
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_cohort import RESET_DAYS, seed_all
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_results import FILES

__all__ = ["migrator_engine"]       # a fixture, used by name
GERALD, LEONARD, LORRAINE = 20, 21, 22
ZONE = demo.CLINIC_ZONE


def _patient(n: int, anchor: dt.date | None = None) -> stroke.StrokePatient:
    return next(p for p in stroke.patients(anchor) if p.chart.person.n == n)


def _gerald(anchor: dt.date | None = None) -> stroke.StrokePatient:
    return next(p for p in stroke.patients(anchor) if p.chart.person.n == GERALD)


def _note(v: cohort.Visit) -> str:
    return " ".join((v.subjective, v.objective, v.assessment, v.plan, v.instructions))


def load_stroke(files: images.SeedFiles | None = None, now: dt.datetime | None = None) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await stroke.load_stroke(engine, files, now)
        finally:
            await engine.dispose()
    return asyncio.run(go())


# ---------------------------------------------------------------------------------- the tables
def test_the_name_is_realistic_invented_reserved_and_clashes_with_no_one() -> None:
    from app.db.seed import names

    taken = {name for p in (*demo.PATIENTS, *cohort.PATIENTS) for name in (p.given, p.family)}
    taken |= {name for p in demo.SHOWN_PATIENTS if p.emergency
              for name in (p.emergency.given, p.emergency.family)}
    taken |= {part for _, _, _, name, _, _ in demo.DEMO_USERS for part in name.split()}
    for p in stroke.PATIENTS:
        assert p.given.isalpha() and p.family.isalpha(), p
        assert p.given not in taken and p.family not in taken, p
        assert p.family in names.RESERVED_SURNAMES and p.family not in names.POOL_FAMILY
        assert p.emergency is None and not p.history                # not a shown patient
    assert [p.n for p in stroke.PATIENTS] == [GERALD, LEONARD, LORRAINE]
    assert [p.gender for p in stroke.PATIENTS] == ["male", "male", "female"]
    assert {p.n for p in stroke.PATIENTS}.isdisjoint(p.n for p in cohort.PATIENTS)


@pytest.mark.parametrize("n", [GERALD, LEONARD, LORRAINE])
def test_every_code_is_known_and_every_report_reads(n: int) -> None:
    g = _patient(n)
    sex = "F" if n in stroke.FEMALE else "M"
    for lab in g.chart.labs:
        assert lab.code in results.LOINC and lab.how in (cohort.AFTER, cohort.POC)
        for code, value in lab.values:
            assert code in results.LOINC and ((code, "") in results.RANGES
                                              or (code, sex) in results.RANGES), code
            float(value)
    for s in g.scans:
        assert s.code in results.LOINC and s.code in results.SHORT
        assert s.findings and s.impression
        assert s.performed() + s.read_after > s.performed()
    assert len(g.chart.visits) <= 9           # visit numbers n*10+1 to n*10+9, never the next n


def test_the_visits_and_reports_number_inside_their_own_ranges() -> None:
    labs = [k for k, _, _ in stroke.lab_ids()]
    scans = [k for k, _, _ in stroke.scan_ids()]
    pack = [k for k, _, _ in cohort.report_ids()]
    assert labs and scans and max(pack) < stroke.LAB_FIRST
    assert labs == list(range(stroke.LAB_FIRST, stroke.LAB_FIRST + len(labs)))
    assert max(labs) < stroke.SCAN_FIRST <= min(scans)
    assert stroke.HOSPITAL not in {results.LAB, results.RADIOLOGY, results.EYE_PRACTICE}


def test_an_appended_report_takes_the_next_number_and_none_moves() -> None:
    """The eleven reports as numbered before 29 Dec keep 2101 to 2111; Leonard's outside brain
    MRI (case leonard-mr-1), added that day, is 2112 though it comes first on his chart."""
    D = dt.date
    assert [(k, p.chart.person.n, s.code, s.done[0]) for k, p, s in stroke.scan_ids()] == [
        (2101, GERALD, stroke.CT_HEAD, D(2019, 3, 12)),
        (2102, GERALD, stroke.MR_BRAIN, D(2019, 3, 14)),
        (2103, GERALD, stroke.CT_HEAD, D(2022, 8, 9)),
        (2104, GERALD, stroke.CTA_HEAD_NECK, D(2022, 8, 9)),
        (2105, GERALD, stroke.MR_BRAIN, D(2024, 2, 13)),
        (2106, LEONARD, stroke.CT_HEAD, D(2025, 2, 3)),
        (2107, LEONARD, stroke.CT_HEAD, D(2025, 2, 4)),
        (2108, LORRAINE, stroke.CT_HEAD, D(2021, 6, 21)),
        (2109, LORRAINE, stroke.CTA_HEAD_NECK, D(2021, 6, 21)),
        (2110, LORRAINE, stroke.MR_BRAIN, D(2022, 6, 28)),
        (2111, LORRAINE, stroke.MR_BRAIN, D(2024, 2, 27)),
        (2112, LEONARD, stroke.MR_BRAIN, D(2023, 5, 15))]


def test_the_mri_reports_match_vimals_pictures() -> None:
    """Gerald's 2019 infarct is 15 mm, in the left centrum semiovale at the top of the corona
    radiata, in the report and the visit note that quotes it, with the diagnosis kept;
    Leonard's outside MRI of 15 May 2023 is the hospital's, in Vimal's words (#85, 29 Dec)."""
    g = _gerald()
    [mri] = [s for s in g.scans if (s.code, s.done[0]) == (stroke.MR_BRAIN, dt.date(2019, 3, 14))]
    assert mri.findings[1].startswith("Findings: a 15 mm focus of restricted diffusion in the "
                                      "left centrum semiovale, at the top of the corona radiata.")
    assert mri.impression == ("Acute lacunar infarct, left corona radiata. Mild small-vessel "
                              "disease.")
    notes = " ".join(_note(v) for v in g.chart.visits)
    assert "Brain MRI 14 March: a 15 mm acute infarct" in notes and "9 mm" not in notes
    [outside] = [s for s in _patient(LEONARD).scans if s.code == stroke.MR_BRAIN]
    assert (outside.done[0], outside.performer, outside.appended) == (
        dt.date(2023, 5, 15), stroke.HOSPITAL, True)
    assert outside.findings[1] == (
        "Findings: Restricted diffusion in the right middle cerebral artery territory: the "
        "frontal lobe, the insula and the basal ganglia. The left hemisphere is normal.")
    assert outside.impression == "Acute right middle cerebral artery infarct."


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_are_past_and_the_revisit_is_after_the_reset_day(reset: dt.date) -> None:
    for g in stroke.patients(reset):
        days = [v.day(reset) for v in g.chart.visits]
        assert days == sorted(days) and days[-1] < reset
        assert days[-2] < days[-1]                       # the relative visit after the fixed ones
        assert g.chart.booking is not None and g.chart.booking[0] > 0
        for s in g.scans:
            assert days[s.ordered] <= s.done[0] < reset
            assert s.ordered + 1 >= len(days) or s.done[0] < days[s.ordered + 1]


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_no_stroke_visit_shares_a_day_with_another_seeded_visit(reset: dt.date) -> None:
    """Every past visit is the demo doctor's at 09:30, and the database refuses a double
    booking, so no two seeded patients have a visit on the same day."""
    from app.db.seed import history

    taken = {v.day for h in history.HISTORY.values() for v in h.visits}
    taken |= {v.day(reset) for p in cohort.patients(reset) for v in p.visits}
    ours = [v.day(reset) for p in stroke.patients(reset) for v in p.chart.visits]
    assert len(ours) == len(set(ours))
    assert not taken & set(ours), sorted(taken & set(ours))


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    """A value in a note (LDL, creatinine, HbA1c, a point-of-care INR) was reported before the
    note's 10:10 signature; a draw after the visit is never quoted that day. Values from the
    hospital's own records are named as such ("on arrival") and aren't ours."""
    quoted = ((r"LDL (\d+) mg/dL", "13457-7"), (r"[Cc]reatinine (\d+\.\d+) mg/dL", "2160-0"),
              (r"HbA1c (\d+\.\d+)%", "4548-4"), (r"Point-of-care INR (\d+\.\d+)", stroke.INR))
    for p in stroke.patients(reset):
        reported = [(lab, *cohort.drawn_at(p.chart, lab, reset)) for lab in p.chart.labs]
        for i, v in enumerate(p.chart.visits):
            signed = v.past_visit(reset).start + dt.timedelta(minutes=40)
            note = _note(v)
            for pattern, code in quoted:
                for value in re.findall(pattern, note):
                    assert any(issued <= signed and (code, value) in lab.values
                               for lab, _, issued in reported), (p.chart.person.n, i, value)
    g = _gerald(reset)
    for i, v in enumerate(g.chart.visits):
        note = _note(v)
        for s in g.scans:
            if s.ordered < i:
                continue
            assert not (s.ordered == i and s.code == stroke.MR_BRAIN and "MRI 14 March" in note)
    hemorrhage = next(s for s in g.scans if s.done[0] == dt.date(2022, 8, 9)
                      and s.code == stroke.CT_HEAD)
    after = g.chart.visits[4]
    assert hemorrhage.performed() + hemorrhage.read_after < after.past_visit(reset).start
    # Anand's rule (31 Dec): the charts quote no volume; the report keeps its sizes.
    assert "putaminal hemorrhage" in _note(after) and "mL" not in _note(after)
    assert "mL" not in hemorrhage.impression and "4.1 x 3.2 x 2.7 cm" in hemorrhage.findings[1]


def test_no_aspirin_after_the_brain_hemorrhage_and_the_codes_tell_the_story() -> None:
    """Aspirin stopped on the day of the bleed and never restarted; no other antiplatelet or
    anticoagulant on the list; the bleed visit, its follow-up and the sequelae coded (ICD-10-CM
    FY2026, checked against CMS's code file on 14 Dec)."""
    g = _gerald()
    bleed = dt.date(2022, 8, 9)
    aspirin = [m for m in g.chart.medications if m.product.code == stroke.ASPIRIN_81.code]
    assert len(aspirin) == 1 and aspirin[0].ended == bleed
    active = [m for m in g.chart.medications if m.ended is None]
    assert {m.product.code for m in active} == {"617311", "308135", "314077"}
    codes = {i: {d.code for d in v.diagnoses} for i, v in enumerate(g.chart.visits)}
    assert codes[3] == {"I16.1", "R47.81"} and "I61.0" in codes[4]
    assert all("I69.151" in codes[i] for i in range(5, len(codes)))
    problems = {p.code.code for p in g.chart.problems}
    assert problems == {"I10", "E78.5", "Z86.73", "I69.151", "I69.122"}
    assert all(p.abatement is None for p in g.chart.problems)
    assert "No aspirin" in _note(g.chart.visits[3]) and "no aspirin" in _note(g.chart.visits[-1])


def test_leonard_moves_from_warfarin_to_full_dose_apixaban_by_the_fda_label() -> None:
    """Warfarin stops on the day of the subdural; apixaban starts 9 weeks later, at 5 mg twice
    daily: the label reduces the dose only with two of age 80 or older, weight 60 kg or less
    and creatinine 1.5 mg/dL or more, and he has at most one (age 80 from November 2026)."""
    p = _patient(LEONARD)
    meds = {m.product.code: m for m in p.chart.medications}
    warfarin, apixaban = meds[stroke.WARFARIN_5.code], meds[stroke.APIXABAN_5.code]
    assert warfarin.ended == dt.date(2025, 2, 3) and apixaban.ended is None
    assert (apixaban.started - warfarin.ended).days >= 56
    assert stroke.ASPIRIN_81.code not in meds                  # no antiplatelet with it
    latest = p.chart.visits[-1]
    weight_kg = float(latest.vitals[2]) * 0.45359237
    creatinine = max(float(v) for lab in p.chart.labs for c, v in lab.values if c == "2160-0")
    age = cohort.age_on(stroke.BORN[LEONARD], demo.DEMO_DAY)
    criteria = [age >= 80, weight_kg <= 60, creatinine >= 1.5]
    assert sum(criteria) < 2 and "5 mg twice daily continues" in _note(latest)
    inr_2025 = [float(v) for lab in p.chart.labs for c, v in lab.values
                if c == stroke.INR and p.chart.visits[lab.drawn].day(demo.DEMO_DAY).year == 2025]
    assert max(inr_2025) > 3


def test_lorraine_takes_no_antithrombotic_or_statin_and_quit_smoking() -> None:
    p = _patient(LORRAINE)
    active = {m.product.code for m in p.chart.medications if m.ended is None}
    assert active == {stroke.AMLODIPINE_5.code, stroke.SERTRALINE_50.code,
                      stroke.ACETAMINOPHEN_500.code}
    assert p.chart.smoking.code == "8517006"                   # ex-smoker (SNOMED CT)
    smoking = next(pr for pr in p.chart.problems if pr.code.code == "F17.210")
    assert smoking.abatement is not None
    # Her bleed is one solid clot on the right (#85 7763122647), as on the CT images that
    # illustrate it: CT and CT angiography the day she was sent in, then brain MRIs. The CT report
    # is Vimal's wording (7766174291), neutral on whether the clot is in the brain tissue; the
    # hospital's diagnosis stays an intracerebral hemorrhage (I61.1).
    assert [(s.code, s.done[0]) for s in p.scans] == [
        (stroke.CT_HEAD, dt.date(2021, 6, 21)), (stroke.CTA_HEAD_NECK, dt.date(2021, 6, 21)),
        (stroke.MR_BRAIN, dt.date(2022, 6, 28)), (stroke.MR_BRAIN, dt.date(2024, 2, 27))]
    bleed = p.scans[0]
    words = " ".join((*bleed.findings, bleed.impression)).lower()
    # Vimal's measurement on the scan's expert outline (#85, 31 Dec). Her report is the one
    # exception to "no volume in chart text" (Anand, 31 Dec): the card compares the volume.
    assert bleed.findings[1] == ("Findings: One large, solid acute blood clot in the right "
                                 "temporal region, 5.4 × 3.3 cm in the axial plane and 6.0 cm "
                                 "craniocaudal, irregular in shape, on the right only; "
                                 "measured volume 38 mL.")
    note = " ".join(f"{v.subjective} {v.assessment} {v.plan}" for v in p.chart.visits)
    assert "mL" not in note and "5.4 x 3.3 cm" in note     # her notes quote no volume
    assert bleed.impression == "Large acute hematoma, right temporal region."
    assert not any(w in words for w in ("subarachnoid", "sylvian", "fissure", "mass effect",
                                         "shift"))
    story = " ".join(f"{v.subjective} {v.assessment} {v.plan}" for v in p.chart.visits).lower()
    assert not any(w in story for w in ("subarachnoid", "vasospasm", "clip", "coil"))
    assert "no aneurysm" in story                   # her CT angiogram found no vascular cause
    codes = {d.code for v in p.chart.visits for d in v.diagnoses} | {
        pr.code.code for pr in p.chart.problems}
    assert {"I61.1", "I69.114", "I69.134"} <= codes
    assert not {"I60.11", "I60.2", "I69.014", "I69.334", "I67.848", "I63.89"} & codes


# ----------------------------------------------------------------------- the image loader (D131)
def _folder(tmp: Path, entries: list[dict[str, object]], data: bytes | None = None) -> Path:
    """A manifest folder of generated grey PNGs (``data``: these bytes for every file)."""
    tmp.mkdir(parents=True, exist_ok=True)
    listed = []
    for e in entries:
        grey = e.pop("grey", 120)
        raw = data or seed_images.png(grey if isinstance(grey, int) else 120)
        (tmp / str(e["file"])).write_bytes(raw)
        listed.append({"sha256": hashlib.sha256(raw).hexdigest(), "sizeBytes": len(raw),
                       "contentType": "image/png", "caption": "Head CT without contrast, axial",
                       "attribution": seed_images.ATTRIBUTION, **e})
    (tmp / "manifest.json").write_text(json.dumps({"images": listed}), encoding="utf-8")
    return tmp


def test_study_date_picks_one_of_a_patients_reports_with_the_same_code(tmp_path: Path) -> None:
    folder = _folder(tmp_path, [
        {"file": "a.png", "patient": GERALD, "studyLoinc": stroke.CT_HEAD,
         "studyDate": "2022-08-09"},
        {"file": "b.png", "patient": 4, "studyLoinc": "36643-5", "grey": 160}])
    dated, undated = images.manifest(folder)
    assert dated.study_date == dt.date(2022, 8, 9) and undated.study_date is None
    assert dated.fits(GERALD, stroke.CT_HEAD, dt.date(2022, 8, 9))
    assert not dated.fits(GERALD, stroke.CT_HEAD, dt.date(2019, 3, 12))   # the 2019 CT: none
    assert undated.fits(4, "36643-5", dt.date(2025, 12, 2))               # as before
    assert stroke.has_report_for(dated)
    assert not stroke.has_report_for(images.SeedImage(
        "c.png", "", 0, "image/png", GERALD, stroke.CT_HEAD, "x", "y", b"",
        dt.date(2022, 8, 10)))                                            # no CT that day


def test_a_bad_study_date_an_oversized_image_or_four_on_one_report_stop_the_seed(
        tmp_path: Path) -> None:
    assert images.SIZE_MAX == 512 * 1024                 # the orders API's limit (Vimal, #85)
    bad = _folder(tmp_path / "bad", [{"file": "a.png", "patient": GERALD,
                                      "studyLoinc": stroke.CT_HEAD, "studyDate": "9 Aug 2022"}])
    with pytest.raises(images.ManifestMismatch, match="studyDate"):
        images.manifest(bad)
    big = _folder(tmp_path / "big", [{"file": "a.png", "patient": GERALD,
                                      "studyLoinc": stroke.CT_HEAD}],
                  data=os.urandom(images.SIZE_MAX + 1))
    assert (big / "a.png").stat().st_size > images.SIZE_MAX
    with pytest.raises(images.ManifestMismatch, match="media type or size"):
        images.manifest(big)
    four = [{"file": f"{i}.png", "patient": GERALD, "studyLoinc": stroke.CT_HEAD,
             "studyDate": "2022-08-09", "grey": 100 + i} for i in range(4)]
    with pytest.raises(images.ManifestMismatch, match="more than 3"):
        images.manifest(_folder(tmp_path / "four", four))
    two_days = [{"file": f"{i}.png", "patient": GERALD, "studyLoinc": stroke.CT_HEAD,
                 "studyDate": day, "grey": 100 + i}
                for i, day in enumerate(("2022-08-09",) * 3 + ("2019-03-12",))]
    assert len(images.manifest(_folder(tmp_path / "days", two_days))) == 4   # 3 + 1


# ------------------------------------------------------------------------- on a seeded database
@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_all(migrator_engine, monkeypatch)
    with Session(migrator_engine) as db, db.begin():
        stroke._register(db)
    load_stroke()


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_a_dated_image_goes_on_its_one_report_and_the_other_ct_stays_text(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path) -> None:
    seed_all(migrator_engine, monkeypatch)
    folder = _folder(tmp_path, [{"file": "ct.png", "patient": GERALD,
                                 "studyLoinc": stroke.CT_HEAD, "studyDate": "2022-08-09"}])
    monkeypatch.setenv(images.FOLDER_VARIABLE, str(folder))
    with Session(migrator_engine) as db, db.begin():
        stroke._register(db)
    query = text(
        "SELECT r.id, (r.effective_date_time AT TIME ZONE :z)::date AS d, count(f.id) AS n "
        "FROM clinical.diagnostic_report r LEFT JOIN "
        "clinical.diagnostic_report_presented_form f ON f.diagnostic_report_id = r.id "
        "WHERE r.subject_patient_id = :p AND r.code_code = :c GROUP BY r.id")
    args = {"p": sid(demo.PATIENT, GERALD), "c": stroke.CT_HEAD, "z": ZONE.key}
    with admin_engine.connect() as c:        # an earlier test may have written the report
        before = {r.d: r.n for r in c.execute(query, args)}
    load_stroke(FILES)
    with admin_engine.connect() as c:
        by_day = {r.d: r.n for r in c.execute(query, args)}
    assert set(by_day) == {dt.date(2019, 3, 12), dt.date(2022, 8, 9)}
    assert by_day[dt.date(2019, 3, 12)] == 0         # never the 2019 CT
    bleed = dt.date(2022, 8, 9)
    assert by_day[bleed] == before.get(bleed, 1)      # written now: with it; else unchanged
    assert by_day[bleed] <= 1


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_server_check_counts_lorraines_three_ct_images(
        seeded: None, admin_engine: Engine) -> None:
    """Friday's images (#85 7767364505) go on Lorraine's 2021 head CT, a stroke report; the
    server check counts them with the history patients' (``IMAGES``, 22:3). Synthetic files,
    attached here and rolled back."""
    from app.db.tools import server_check as sc
    [k] = [k for k, p, s in stroke.scan_ids() if p.chart.person.n == LORRAINE
           and s.code == stroke.CT_HEAD and s.done[0] == dt.date(2021, 6, 21)]
    [line] = [c for c in sc.demo_checks(demo.DEMO_DAY) if c.name.startswith("real images")]
    with admin_engine.connect() as c:
        # The images go with a report as it is written (a final report's attachments are frozen),
        # so this test adds them to the seeded report with the triggers off, for this
        # transaction only (it is rolled back), as Friday's seed run would have written them.
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for i in range(3):
            file_id = sid(99, 900 + i)          # a kind no seed row uses; rolled back below
            c.execute(text(
                "INSERT INTO admin.binary_object (id, tenant_id, bucket, storage_key, "
                "content_type, size_bytes, sha256, purpose, state, scan_status, "
                "wrapped_data_key) VALUES (:i, :t, 'clean', :k, 'image/png', 10, :h, "
                "'imaging', 'clean', 'pending', 'vault:v1:test-wrapped-key')"),
                {"i": file_id, "t": CLINIC_A, "k": f"{CLINIC_A}/{file_id}", "h": "e" * 64})
            c.execute(text(
                "INSERT INTO clinical.diagnostic_report_presented_form (id, tenant_id, "
                "diagnostic_report_id, binary_object_id, content_type, title) VALUES "
                "(:f, :t, :r, :b, 'image/png', 'Head CT (synthetic test image)')"),
                {"f": sid(99, 950 + i), "t": CLINIC_A, "r": sid(cohort.COHORT_REPORT, k),
                 "b": file_id})
        [(_, value)] = sc.run(c, [line])
        c.rollback()
    assert value is not None and "22:3" in value.split()


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_geralds_chart_is_written_once_text_only_and_reviewed(
        seeded: None, migrator_engine: Engine, admin_engine: Engine) -> None:
    g = _gerald()
    patient = sid(demo.PATIENT, GERALD)
    with admin_engine.connect() as c:
        visits = c.execute(text(
            "SELECT count(*) FROM clinical.encounter WHERE subject_patient_id = :p "
            "AND status = 'finished'"), {"p": patient}).scalar_one()
        reports = c.execute(text(
            "SELECT k.category_code, r.code_code, r.issued, count(f.id) AS images, "
            "count(a.id) AS reviewed FROM clinical.diagnostic_report r "
            "JOIN clinical.diagnostic_report_category k ON k.diagnostic_report_id = r.id "
            "LEFT JOIN clinical.diagnostic_report_presented_form f "
            "ON f.diagnostic_report_id = r.id "
            "LEFT JOIN admin.result_acknowledgement a ON a.diagnostic_report_id = r.id "
            "WHERE r.subject_patient_id = :p GROUP BY k.category_code, r.id, r.code_code, "
            "r.issued"), {"p": patient}).all()
        performer = c.execute(text(
            "SELECT o.name FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_"
            "performer p ON p.diagnostic_report_id = r.id JOIN clinical.organization o "
            "ON o.id = p.organization_id WHERE r.id = :r"),
            {"r": sid(cohort.COHORT_REPORT, stroke.SCAN_FIRST + 2)}).scalar_one()
        tenant = c.execute(text("SELECT tenant_id FROM clinical.patient WHERE id = :p"),
                           {"p": patient}).scalar_one()
    assert visits == len(g.chart.visits)
    rad = [r for r in reports if r.category_code == "RAD"]
    lab = [r for r in reports if r.category_code == "LAB"]
    assert len(rad) == len(g.scans) and len(lab) == len(g.chart.labs)
    # No stroke image in the shared folder: text only (the 2022 CT has one only when the dated
    # image test wrote it first).
    assert all(r.images == 0 for r in reports
               if (r.code_code, r.issued.astimezone(ZONE).date()) != (stroke.CT_HEAD,
                                                                       dt.date(2022, 8, 9)))
    assert all(r.reviewed == 1 for r in reports)
    assert performer == stroke.HOSPITAL_NAME and tenant == CLINIC_A
    with Session(migrator_engine) as db, db.begin():
        stroke._register(db)
    assert load_stroke() == 0                            # a second run writes nothing


# ------------------------------------------------- Gerald's visit under observation (W8 flowsheet)
def test_geralds_checks_are_every_20_to_30_minutes_but_one_late_and_raise_one_warning() -> None:
    """#85 7859987060: over the 4 hours before the seed runs; one check 45 minutes after the one
    before; the NIHSS rises 4 from the stay's best exactly once; the GCS never falls 2."""
    checks = stroke_stay.CHECKS
    gaps = [a.before - b.before for a, b in zip(checks, checks[1:], strict=False)]
    assert checks[0].before == 240 and all(c.before > 0 for c in checks)
    assert sorted(gaps)[:-1] == sorted(g for g in gaps if 20 <= g <= 30)
    assert max(gaps) == 45 and gaps.index(45) == stroke_stay.WORSE - 1
    totals = [stroke_stay.nihss_total(c.nihss) for c in checks]
    risen = [i for i in range(1, len(totals)) if totals[i] - min(totals[:i]) >= 4]
    assert risen[0] == stroke_stay.WORSE == 5 and totals[5] - min(totals[:5]) == 4
    gcs = [sum(stroke_stay.GCS[c.gcs]) for c in checks]
    assert all(max(gcs[:i]) - gcs[i] < 2 for i in range(1, len(gcs)))
    assert [c.pending for c in checks].count(True) == 1 and checks[-1].pending
    assert checks[-1].by == "ma" and {c.by for c in checks} == {"ma", "rn"}
    # His lasting deficits stay in every score (mild dysarthria, right arm and leg).
    assert all(stroke_stay.NIHSS[c.nihss][code] == 1 for c in checks
               for code in ("70967-5", "70968-3", "70195-3"))


@pytest.mark.parametrize("reset", [
    dt.datetime(2026, 12, 28, 0, 5, tzinfo=ZONE),      # a Monday, just after midnight (dep)
    dt.datetime(2026, 12, 26, 0, 5, tzinfo=ZONE),      # a Saturday
    dt.datetime(2027, 1, 1, 0, 0, tzinfo=ZONE),        # midnight on New Year's Day
    dt.datetime(2026, 12, 28, 6, 12, tzinfo=ZONE),     # the tests' reset time
    dt.datetime(2026, 12, 28, 23, 55, tzinfo=ZONE),    # late in the evening
    dt.datetime(2027, 3, 14, 0, 5, tzinfo=ZONE),       # the night the clocks go forward
    dt.datetime(2027, 11, 7, 3, 0, tzinfo=ZONE),       # the night they go back
])
def test_geralds_overnight_stay_starts_the_evening_before_and_holds_every_check(
        reset: dt.datetime) -> None:
    """#85 8019148512: admitted at 19:40 the evening before the reset's day in San Jose, the
    order 5 minutes later, every check after both and none after the reset (the database
    refuses a future time), however early or late in the day the reset runs."""
    admitted = stroke_stay.admitted_at(reset.astimezone(dt.UTC))
    local = admitted.astimezone(ZONE)
    assert local.date() == reset.date() - dt.timedelta(days=1)
    assert local.time() == stroke_stay.ADMITTED == dt.time(19, 40)
    signed = admitted + stroke_stay.ORDER_SIGNED
    checks = stroke_stay.check_times(reset)
    assert admitted < signed < checks[0] and checks == sorted(checks)
    assert all(admitted < at < reset for at in checks)
    assert reset - admitted >= dt.timedelta(hours=4, minutes=20)      # a night, not a visit


def test_geralds_stay_says_it_is_an_overnight_observation_stay() -> None:
    assert stroke_stay.REASON.startswith("Overnight observation stay: ")
    assert "left-sided weakness" in stroke_stay.REASON
    assert stroke_stay.STAY_TYPE == "Observation stay, overnight"


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_geralds_stay_has_its_order_checks_and_acknowledged_warning_and_no_booking(
        seeded: None, admin_engine: Engine) -> None:
    patient = sid(demo.PATIENT, GERALD)
    with admin_engine.connect() as c:
        stay = c.execute(text(
            "SELECT id, status, class AS visit_class, period_start, appointment_id FROM "
            "clinical.encounter WHERE subject_patient_id = :p AND appointment_id IS NULL"),
            {"p": patient}).one()
        order = c.execute(text(
            "SELECT status, ext_repeat_minutes, ext_signed_at, ext_signed_by_user_id "
            "FROM clinical.service_request WHERE encounter_id = :e"), {"e": stay.id}).one()
        entries = c.execute(text(
            "SELECT status, code_code, effective_date_time, created_by_user_id, "
            "verified_by_user_id, verified_at FROM clinical.observation "
            "WHERE encounter_id = :e ORDER BY effective_date_time, code_code"),
            {"e": stay.id}).all()
        said = c.execute(text(
            "SELECT (SELECT array_agg(reason_code_text) FROM clinical.encounter_reason "
            "WHERE encounter_id = :e) AS reasons, (SELECT array_agg(type_text) FROM "
            "clinical.encounter_type WHERE encounter_id = :e) AS types, now() AS db_now"),
            {"e": stay.id}).one()
        warning = c.execute(text(
            "SELECT d.identified_date_time, d.detail, m.date AS seen_at, m.author_practitioner_id "
            "FROM clinical.detected_issue d JOIN clinical.detected_issue_mitigation m "
            "ON m.detected_issue_id = d.id JOIN clinical.detected_issue_implicated i "
            "ON i.detected_issue_id = d.id JOIN clinical.observation o ON o.id = "
            "i.observation_id WHERE o.encounter_id = :e GROUP BY d.id, m.id"),
            {"e": stay.id}).all()
    assert (stay.status, stay.visit_class, stay.appointment_id) == ("in-progress", "AMB", None)
    assert (order.status, order.ext_repeat_minutes) == ("active", 30)
    assert order.ext_signed_by_user_id == history.DOCTOR_USER
    assert stay.period_start < order.ext_signed_at < entries[0].effective_date_time
    assert len(entries) == 2 * len(stroke_stay.CHECKS)
    # An overnight observation stay: admitted at 19:40 the evening before the seed's day (the
    # seed ran 15 minutes after the last check), every check inside it and none in the future.
    ran = entries[-1].effective_date_time + dt.timedelta(minutes=stroke_stay.CHECKS[-1].before)
    admitted = stay.period_start.astimezone(ZONE)
    assert admitted.time() == dt.time(19, 40)
    assert admitted.date() == ran.astimezone(ZONE).date() - dt.timedelta(days=1)
    assert all(stay.period_start < e.effective_date_time <= ran <= said.db_now for e in entries)
    assert (said.reasons, said.types) == ([stroke_stay.REASON], [stroke_stay.STAY_TYPE])
    pending = [e for e in entries if e.status == "preliminary"]
    assert len(pending) == 2 and {e.created_by_user_id for e in pending} == {history.MA_USER}
    assert all(e.verified_by_user_id == stroke_stay.RN_USER and e.verified_at is not None
               and e.verified_at >= e.effective_date_time for e in entries
               if e.status == "final")
    [w] = warning
    assert w.detail == "NIHSS from 6 to 10" and w.author_practitioner_id == history.DOCTOR
    assert w.seen_at - w.identified_date_time == stroke_stay.ACKNOWLEDGED_AFTER
    assert load_stroke() == 0                            # a second run writes nothing


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_history_search_finds_gerald_by_his_stroke_codes_and_medicines(
        seeded: None, admin_engine: Engine) -> None:
    """The plan's searches (#504's semantics): I69 with its descendants, the I6 block, and the
    medication list's atorvastatin (active) and aspirin (stopped)."""
    with admin_engine.connect() as c:
        def problems(prefix: str) -> set[object]:
            return set(c.execute(text(
                "SELECT DISTINCT c.subject_patient_id FROM clinical.condition c JOIN "
                "clinical.condition_category k ON k.condition_id = c.id WHERE "
                "k.category_code = 'problem-list-item' AND c.clinical_status = 'active' AND "
                "c.code_code LIKE :p || '%'"), {"p": prefix}).scalars())
        meds = {(r.code, r.status) for r in c.execute(text(
            "SELECT medication_codeable_concept_code AS code, status FROM "
            "clinical.medication_request WHERE subject_patient_id = :p AND intent = 'plan'"),
            {"p": sid(demo.PATIENT, GERALD)})}
        found = problems("I69") & problems("I69.1")
        sequelae = problems("I69")
        high_inr = set(c.execute(text(
            "SELECT DISTINCT o.subject_patient_id FROM clinical.observation o WHERE "
            "o.code_code = :c AND o.status = 'final' AND o.value_quantity_value > 3 AND "
            "o.value_quantity_code = '{INR}' AND o.effective_date_time >= '2025-01-01' AND "
            "o.effective_date_time < '2026-01-01'"), {"c": stroke.INR}).scalars())
        warfarin = set(c.execute(text(
            "SELECT DISTINCT subject_patient_id FROM clinical.medication_request WHERE "
            "medication_codeable_concept_code = :c AND intent = 'plan'"),
            {"c": stroke.WARFARIN_5.code}).scalars())
    # Intracerebral hemorrhage's sequelae (I69.1): Gerald and Lorraine, not Leonard (an infarct).
    assert {sid(demo.PATIENT, n) for n in (GERALD, LORRAINE)} <= found
    assert sid(demo.PATIENT, LEONARD) not in found
    assert {sid(demo.PATIENT, n) for n in (GERALD, LEONARD, LORRAINE)} <= sequelae
    assert high_inr == warfarin == {sid(demo.PATIENT, LEONARD)}
    assert ("617311", "active") in meds and (stroke.ASPIRIN_81.code, "stopped") in meds
