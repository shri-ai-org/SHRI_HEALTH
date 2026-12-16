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
from app.db.seed import cohort, demo, images, results, stroke
from app.db.seed.starter import sid
from app.db.tests import seed_images
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_cohort import RESET_DAYS, seed_all
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_results import FILES

__all__ = ["migrator_engine"]       # a fixture, used by name
GERALD = 20
ZONE = demo.CLINIC_ZONE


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
    assert [p.n for p in stroke.PATIENTS] == [GERALD]
    assert stroke.PATIENTS[0].gender == "male"
    assert {p.n for p in stroke.PATIENTS}.isdisjoint(p.n for p in cohort.PATIENTS)


def test_every_code_is_known_and_every_report_reads() -> None:
    g = _gerald()
    for lab in g.chart.labs:
        assert lab.code in results.LOINC and lab.how == cohort.AFTER
        for code, value in lab.values:
            assert code in results.LOINC and (code, "") in results.RANGES or \
                (code, "M") in results.RANGES, code
            float(value)
    for s in g.scans:
        assert s.code in results.LOINC and s.code in results.SHORT
        assert s.findings and s.impression
        assert s.performed() + s.read_after > s.performed()
    assert len(g.chart.visits) <= 9                     # visit numbers 201 to 209, never 210


def test_the_visits_and_reports_number_inside_their_own_ranges() -> None:
    labs = [k for k, _, _ in stroke.lab_ids()]
    scans = [k for k, _, _ in stroke.scan_ids()]
    pack = [k for k, _, _ in cohort.report_ids()]
    assert labs and scans and max(pack) < stroke.LAB_FIRST
    assert labs == list(range(stroke.LAB_FIRST, stroke.LAB_FIRST + len(labs)))
    assert max(labs) < stroke.SCAN_FIRST <= min(scans)
    assert stroke.HOSPITAL not in {results.LAB, results.RADIOLOGY, results.EYE_PRACTICE}


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_dates_are_past_and_the_revisit_is_after_the_reset_day(reset: dt.date) -> None:
    g = _gerald(reset)
    days = [v.day(reset) for v in g.chart.visits]
    assert days == sorted(days) and days[-1] < reset
    assert days[-2] < days[-1]                           # the relative visit after the fixed ones
    assert g.chart.booking is not None and g.chart.booking[0] > 0
    for s in g.scans:
        assert days[s.ordered] <= s.done[0] < reset
        assert s.ordered + 1 >= len(days) or s.done[0] < days[s.ordered + 1]


@pytest.mark.parametrize("reset", RESET_DAYS)
def test_a_note_quotes_only_results_reported_before_it_is_signed(reset: dt.date) -> None:
    """A value in a note (LDL, creatinine, HbA1c) or an imaging finding was reported before the
    note's 10:10 signature; a draw after the visit is never quoted that day."""
    g = _gerald(reset)
    reported = [(lab, *cohort.drawn_at(g.chart, lab, reset)) for lab in g.chart.labs]
    for i, v in enumerate(g.chart.visits):
        signed = v.past_visit(reset).start + dt.timedelta(minutes=40)
        note = _note(v)
        for value in re.findall(r"LDL (\d+) mg/dL", note):
            assert any(issued <= signed and ("13457-7", value) in lab.values
                       for lab, _, issued in reported), (i, value)
        for value in re.findall(r"creatinine (\d+\.\d+) mg/dL", note):
            assert any(issued <= signed and ("2160-0", value) in lab.values
                       for lab, _, issued in reported), (i, value)
        for value in re.findall(r"HbA1c (\d+\.\d+)%", note):
            assert any(issued <= signed and ("4548-4", value) in lab.values
                       for lab, _, issued in reported), (i, value)
        for s in g.scans:
            if s.ordered < i:
                continue
            assert not (s.ordered == i and s.code == stroke.MR_BRAIN and "MRI 14 March" in note)
    hemorrhage = next(s for s in g.scans if s.done[0] == dt.date(2022, 8, 9)
                      and s.code == stroke.CT_HEAD)
    after = g.chart.visits[4]
    assert hemorrhage.performed() + hemorrhage.read_after < after.past_visit(reset).start
    assert "18 mL" in _note(after) and "18 mL" in hemorrhage.impression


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
    assert sid(demo.PATIENT, GERALD) in found
    assert ("617311", "active") in meds and (stroke.ASPIRIN_81.code, "stopped") in meds
