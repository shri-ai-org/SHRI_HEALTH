"""The history patients' lab results and imaging reports (app.db.seed.results). The table's
rules need no database; the written rows, the second run and /fhir's restricted chart do.
Synthetic data only."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A
from app.db import fhir_store as fs
from app.db.models import systems
from app.db.seed import demo, history, images, results
from app.db.seed.starter import sid
from app.db.tests import seed_images
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_history import _as_migrator
from app.modules.files.tests.fakes import FakeFileCrypto, MemoryFileStore

__all__ = ["migrator_engine"]       # a fixture, used by name
S = results.STUDIES
ANASTROZOLE = "199224"              # RxNorm: an aromatase inhibitor


# ================================================================== the table, no database
def test_each_study_is_ordered_at_a_visit_done_after_it_and_reported_before_the_next() -> None:
    for s in S:
        days = [v.day for v in history.HISTORY[s.patient].visits]
        assert s.ordered_at in days, (s.patient, s.code)
        order = next(v.start for v in history.HISTORY[s.patient].visits if v.day == s.ordered_at)
        later = [d for d in days if d > s.ordered_at]
        assert results.performed(s) >= order + results.SIGNED_AFTER, (s.patient, s.code)
        assert results.issued(s) > results.performed(s)
        if later:                                        # reported before the next visit
            nxt = next(v.start for v in history.HISTORY[s.patient].visits if v.day == later[0])
            assert results.issued(s) < nxt, (s.patient, s.code)
        # A draw on a later visit's morning is that visit's day, before it starts.
        assert s.before_visit == (s.done[0] in later and s.done[1] == results.EARLY), s
        assert results.issued(s) < dt.datetime(2026, 11, 1, tzinfo=dt.UTC)   # all in the past


def test_two_to_four_lab_dates_per_patient_and_every_history_patient_has_results() -> None:
    """Linda Thompson, the demo's patient, has her graph series (Vimal's assignment, 16 Nov):
    six lab dates, on her visits and nurse checks. Robert Miller, the clinician AI workspace's
    patient, has three years of them (1 Dec): one at each of his eight visits, and the March
    2026 metabolic panel two weeks after the lisinopril increase."""
    dates: dict[int, set[dt.date]] = {}
    for s in S:
        if s.category == "LAB":
            dates.setdefault(s.patient, set()).add(s.done[0])
    assert set(dates) == set(history.HISTORY)
    assert all(2 <= len(d) <= 4 for n, d in dates.items() if n not in (2, 3)), dates
    assert len(dates[3]) == 6
    assert dates[2] == {v.day for v in history.HISTORY[2].visits} | {dt.date(2026, 3, 24)}


def test_linda_has_five_to_eight_values_for_each_graph_and_they_fit_her_chart() -> None:
    def series(code: str) -> list[tuple[dt.date, Decimal]]:
        return sorted((s.done[0], Decimal(v)) for s in S if s.patient == 3
                      for c, v in s.values if c == code)
    creatinine, egfr = series("2160-0"), series("98979-8")
    crp, vitamin_d = series("1988-5"), series("62292-8")
    assert all(5 <= len(x) <= 8 for x in (creatinine, egfr, crp, vitamin_d))
    assert [d for d, _ in creatinine] == [d for d, _ in egfr]          # drawn together
    assert [v for _, v in creatinine] == sorted(v for _, v in creatinine)   # a slow drift
    assert all(results._result(3, "2160-0", str(v)).flag is None for _, v in creatinine)
    assert all(results._result(3, "98979-8", str(v)).flag is None for _, v in egfr)
    assert max(crp, key=lambda x: x[1])[0] == dt.date(2026, 9, 29)    # the September flare
    assert all(results._result(3, "62292-8", str(v)).flag is None for _, v in vitamin_d)
    visits = {v.day for v in history.HISTORY[3].visits}
    nurse = {dt.date(2026, 1, 6), dt.date(2026, 4, 7), dt.date(2026, 7, 21)}
    assert {d for d, _ in creatinine + crp + vitamin_d} <= visits | nurse


def test_every_code_is_listed_with_one_unit_and_each_value_reads() -> None:
    units: dict[str, set[str]] = {}
    for (code, _), (unit, _, _) in results.RANGES.items():
        units.setdefault(code, set()).add(unit)
    assert all(len(u) == 1 for u in units.values()), units
    for s in S:
        assert s.code in results.LOINC
        assert bool(s.findings) == bool(s.impression) and bool(s.findings) != bool(s.values)
        for code, value in s.values:
            assert code in results.LOINC and code in units, code
            Decimal(value)


def test_the_values_match_the_signed_notes() -> None:
    def values(n: int, code: str) -> list[tuple[dt.date, Decimal]]:
        return [(s.done[0], Decimal(v)) for s in S if s.patient == n
                for c, v in s.values if c == code]
    a1c = sorted((s.done[0], Decimal(v), s.point_of_care) for s in S if s.patient == 2
                 for c, v in s.values if c == "4548-4")
    assert [(d.isoformat(), str(v), poc) for d, v, poc in a1c] == [
        ("2023-11-14", "6.8", False), ("2024-05-21", "7.0", False), ("2024-11-19", "7.4", False),
        ("2025-06-10", "7.6", False), ("2025-12-09", "7.9", False), ("2026-03-10", "7.4", True),
        ("2026-06-16", "7.2", False), ("2026-09-15", "7.1", True)]     # 6 lab, 2 point-of-care
    assert all(s.point_of_care == (s.done[1] == results.POC) for s in S)
    # Point-of-care: Robert's two HbA1c tests and James Wilson's three peak flows (#515).
    assert {(s.patient, s.code) for s in S if s.point_of_care} == {(2, "4548-4"), (4, "19935-6")}
    ldl = dict(values(2, "13457-7"))
    assert {d.isoformat(): int(v) for d, v in ldl.items()} == {
        "2023-11-14": 98, "2024-11-19": 104, "2025-12-09": 108, "2026-06-16": 92,
        "2026-09-15": 81}
    acr = sorted(values(2, "9318-7"))                    # none since June 2025
    assert [(d.isoformat(), int(v)) for d, v in acr] == [
        ("2023-11-14", 12), ("2024-11-19", 15), ("2025-06-10", 17)]
    assert dict(values(2, "2823-3"))[dt.date(2026, 3, 24)] == Decimal("4.6")
    assert sorted(d for d, _ in values(2, "6690-2")) == [      # a blood count each year
        dt.date(2023, 11, 14), dt.date(2024, 11, 19), dt.date(2025, 12, 9)]
    for s in S:                                          # Friedewald: LDL = TC - HDL - TG/5
        v = dict(s.values)
        if "13457-7" in v:
            calc = Decimal(v["2093-3"]) - Decimal(v["2085-9"]) - Decimal(v["2571-8"]) / 5
            assert abs(calc - Decimal(v["13457-7"])) <= 1, s
    assert [v for _, v in values(4, "19935-6")] == [410, 500, 530]   # James's peak flows
    dxa = [s for s in S if s.code == "38268-9"]
    assert [s.patient for s in dxa] == [5] and dxa[0].done[0] == dt.date(2026, 7, 9)
    assert "-1.8 at the left femoral neck" in (dxa[0].impression or "")
    meds = {m.product.code for m in history.HISTORY[5].medications}
    assert ANASTROZOLE in meds                           # a bone scan only on the inhibitor
    mammogram = next(s for s in S if s.code == "26346-7")
    assert mammogram.done[0] == dt.date(2026, 4, 7) and "BI-RADS 2" in (mammogram.impression
                                                                        or "")


def test_roberts_egfr_is_the_race_free_ckd_epi_2021_equation_at_his_age() -> None:
    """NIDDK's adult equation (2021 CKD-EPI creatinine, no race term), male: 142 x
    min(Scr/0.9, 1)^-0.302 x max(Scr/0.9, 1)^-1.200 x 0.9938^age, rounded."""
    born = next(p.birth_date for p in demo.PATIENTS if p.n == 2)
    pairs = []
    for s in S:
        v = dict(s.values)
        if s.patient == 2 and "2160-0" in v:
            day = s.done[0]
            age = day.year - born.year - ((day.month, day.day) < (born.month, born.day))
            scr = float(v["2160-0"])
            egfr = (142 * min(scr / 0.9, 1) ** -0.302 * max(scr / 0.9, 1) ** -1.200
                    * 0.9938 ** age)
            pairs.append((day.isoformat(), v["2160-0"], int(v["98979-8"])))
            assert int(v["98979-8"]) == round(egfr), (day, scr, egfr)
    assert sorted(pairs) == [("2023-11-14", "0.98", 86), ("2024-11-19", "1.00", 83),
                             ("2025-06-10", "1.01", 82), ("2025-12-09", "1.02", 81),
                             ("2026-03-24", "1.05", 78), ("2026-09-15", "1.03", 79)]


#: The time a past visit's note is signed (history's ``_sign_as_imported``: the visit's end).
NOTE_SIGNED_AFTER = dt.timedelta(minutes=40)


def quoted_too_early(n: int) -> list[tuple[dt.date, str, str]]:
    """Results a patient's signed note quotes that were reported after the note was signed:
    (visit day, LOINC, value) for each value of a study collected on a visit's day, reported
    after that visit's note, whose number appears in the note's text."""
    found = []
    for v in history.HISTORY[n].visits:
        note = " ".join((v.subjective, v.objective, v.assessment, v.plan, v.instructions))
        signed = v.start + NOTE_SIGNED_AFTER
        for s in S:
            if s.patient != n or s.done[0] != v.day or results.issued(s) <= signed:
                continue
            for code, value in s.values:
                if re.search(rf"(?<![\d.]){re.escape(value)}(?![\d])", note):
                    found.append((v.day, code, value))
    return found


def test_roberts_notes_quote_only_results_reported_before_they_are_signed() -> None:
    """Each HbA1c and LDL his notes quote was reported before the note was signed: the lab's
    on the morning of the visit (08:00, reported 08:30), a point-of-care test at the visit
    (09:50, reported 10:00); the note is signed at 10:10."""
    assert quoted_too_early(2) == []
    quotes = {(dt.date(2025, 6, 10), "4548-4", "7.6"), (dt.date(2025, 12, 9), "4548-4", "7.9"),
              (dt.date(2026, 3, 10), "4548-4", "7.4"), (dt.date(2026, 6, 16), "4548-4", "7.2"),
              (dt.date(2026, 6, 16), "13457-7", "92"), (dt.date(2026, 9, 15), "4548-4", "7.1"),
              (dt.date(2026, 9, 15), "13457-7", "81")}
    visits = {v.day: v for v in history.HISTORY[2].visits}
    for day, code, value in quotes:
        study = next(s for s in S if s.patient == 2 and s.done[0] == day
                     and (code, value) in s.values)
        assert results.issued(study) < visits[day].start + NOTE_SIGNED_AFTER, (day, code)
        assert value in " ".join((visits[day].objective, visits[day].assessment)), (day, code)


def test_flags_follow_the_ranges() -> None:
    robert = results._result(2, "4548-4", "7.9")
    assert (robert.flag, robert.low, robert.high) == ("H", Decimal("4.0"), Decimal("5.6"))
    assert results._result(3, "2160-0", "0.78").flag is None      # a woman's range
    assert results._result(2, "2160-0", "1.40").flag == "H"
    assert results._result(7, "19926-5", "56").flag == "L"        # FEV1/FVC under 70%


# ================================================================== the written rows


#: The seed's file store and key service, in memory (real AES-256-GCM, fake data keys).
FILES = images.SeedFiles(MemoryFileStore(), FakeFileCrypto())


def _load(files: images.SeedFiles = FILES) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            await history.load_history(engine)
            return await results.load_results(engine, files)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def _reports(admin: Engine) -> Counter[tuple[int, str]]:
    with admin.connect() as c:
        rows = c.execute(text(
            "SELECT r.subject_patient_id, k.category_code FROM clinical.diagnostic_report r "
            "JOIN clinical.diagnostic_report_category k ON k.diagnostic_report_id = r.id "
            "WHERE r.id::text LIKE '5eed0040-%'")).all()
    patients = {sid(demo.PATIENT, p.n): p.n for p in demo.PATIENTS}
    return Counter((patients[r.subject_patient_id], r.category_code) for r in rows)


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_seed_writes_every_study_once_and_hides_the_restricted_chart_on_fhir(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    expected = Counter((s.patient, s.category) for s in S)
    assert _reports(admin_engine) == expected
    assert _load() == 0                                   # a second run writes nothing
    assert _reports(admin_engine) == expected
    with admin_engine.connect() as c:
        flags = c.execute(text(
            "SELECT o.value_quantity_value, i.interpretation_code, rr.low_value, rr.high_value "
            "FROM clinical.diagnostic_report_result x JOIN clinical.observation o "
            "ON o.id = x.observation_id LEFT JOIN clinical.observation_interpretation i "
            "ON i.observation_id = o.id LEFT JOIN clinical.observation_reference_range rr "
            "ON rr.observation_id = o.id WHERE x.diagnostic_report_id = :r"),
            {"r": sid(results.LAB_REPORT, 1)}).one()                  # Robert's first A1c
        assert tuple(flags) == (Decimal("7.9"), "H", Decimal("4.0"), Decimal("5.6"))
        mri = c.execute(text(
            "SELECT r.conclusion, string_agg(o.value_string, ' | ' ORDER BY x.sequence) "
            "FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_result x "
            "ON x.diagnostic_report_id = r.id JOIN clinical.observation o "
            "ON o.id = x.observation_id WHERE r.code_code = '30679-5' GROUP BY r.conclusion"
        )).one()
        parts = mri[1].split(" | ")
        assert "no nerve root compression" in mri[0]
        assert parts[0] == "Indication: Chronic low back pain for more than 12 weeks"
        assert parts[1].startswith("Technique:") and parts[2].startswith("Comparison:")
        c.execute(text("SET ROLE shri_fhir_reader"))
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"),
                  {"t": str(CLINIC_A)})
        seen: Any = dict(c.execute(text(
            "SELECT subject_patient_id, count(*) FROM clinical.diagnostic_report "
            "WHERE id::text LIKE '5eed0040-%' GROUP BY 1")).tuples().all())
        c.execute(text("RESET ROLE"))
    assert sid(demo.PATIENT, 6) not in seen               # David Nguyen: restricted (D22)
    assert seen[sid(demo.PATIENT, 2)] == expected[(2, "LAB")] + expected[(2, "RAD")]


def test_a_report_reads_in_a_hospital_report_s_order() -> None:
    """Vimal's item 3 of 30 Dec: indication, technique, comparison, findings, then the call of a
    critical result; the impression is the conclusion, not a narrative part."""
    reported = dt.datetime(2026, 3, 4, 15, 5, tzinfo=dt.UTC)          # 07:05 in San Jose
    earlier = ("30799-1", dt.datetime(2021, 6, 9, 10, 0, tzinfo=demo.CLINIC_ZONE))
    parts = results.report_text("Sudden weakness", ("Technique: axial images.", "No bleed."),
                                "Acute infarct in the left MCA territory.", earlier, reported)
    assert parts == ("Indication: Sudden weakness", "Technique: axial images.",
                     f"Comparison: {results.SHORT['30799-1']} of 9 June 2021.", "No bleed.",
                     "Critical result: discussed by phone with the ordering physician at "
                     "7:05 AM, who confirmed it.")
    plain = results.report_text("Cough", ("Technique: PA view.",), "No acute disease.", None,
                                reported)
    assert plain == ("Indication: Cough", "Technique: PA view.", "Comparison: None available.")


def test_the_comparison_is_the_latest_earlier_study_of_the_same_part() -> None:
    """A CT angiogram right after a head CT compares with that CT; a study never with itself
    or a later one, and a breast study never with a head study."""
    def at(y: int, m: int, d: int, h: int = 9) -> dt.datetime:
        return dt.datetime(y, m, d, h, tzinfo=demo.CLINIC_ZONE)
    studies = [("30799-1", at(2020, 1, 1)), ("37498-3", at(2023, 5, 2)),
               ("36643-5", at(2024, 1, 1)), ("30799-1", at(2025, 1, 10, 9)),
               ("30799-1", at(2025, 1, 11))]
    assert results.earlier_study(studies, "37498-3", at(2025, 1, 10, 10)) == (
        "30799-1", at(2025, 1, 10, 9))
    assert results.earlier_study(studies, "30799-1", at(2025, 1, 10, 9)) == (
        "37498-3", at(2023, 5, 2))
    assert results.earlier_study(studies, "26346-7", at(2025, 1, 10)) is None


def test_every_code_has_a_short_name_for_the_screen_and_keeps_its_loinc_name() -> None:
    """Vimal's A6: the screens show the text, a clinical short name; the coding keeps the code
    and NLM's long name."""
    assert set(results.SHORT) == set(results.LOINC)
    assert results.loinc("24331-1") == fs.Coded(
        systems.LOINC, "24331-1", "Lipid 1996 panel - Serum or Plasma", "Lipid panel")
    assert results.SHORT["13457-7"] == "LDL cholesterol (calculated)"
    assert results.SHORT["98979-8"] == "eGFR (CKD-EPI 2021)"
    assert results.SHORT["30679-5"] == "MR lumbar spine without contrast"
    assert all(len(name) <= 40 for name in results.SHORT.values())


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_short_names_are_stored_as_text_with_the_loinc_coding(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    with admin_engine.connect() as c:
        for table, code, short in (("diagnostic_report", "24331-1", "Lipid panel"),
                                   ("service_request", "24331-1", "Lipid panel"),
                                   ("observation", "13457-7", "LDL cholesterol (calculated)"),
                                   ("diagnostic_report", "30679-5",
                                    "MR lumbar spine without contrast")):
            names = {tuple(r) for r in c.execute(text(
                f"SELECT code_system, code_display, code_text FROM clinical.{table} "  # noqa: S608
                "WHERE code_code = :c AND subject_patient_id::text LIKE '5eed0017-%'"),
                {"c": code})}                         # the seeded patients' rows
            assert names == {("http://loinc.org", results.LOINC[code], short)}


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_rerun_over_past_visits_at_other_times_writes_nothing(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Thulasi's finding on #342: a database seeded before the San Jose move has the past
    visits at other times. History and results find them by their bookings' fixed IDs, so an
    additive rerun adds nothing and hits no duplicate key."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()

    def counts() -> tuple[int, ...]:
        with admin_engine.connect() as c:
            return tuple(c.execute(text(
                f"SELECT count(*) FROM clinical.{t}")).scalar_one()  # noqa: S608
                for t in ("appointment", "encounter", "service_request", "diagnostic_report",
                          "observation", "condition", "related_person"))

    before = counts()
    with admin_engine.begin() as c:                  # every past visit two hours later
        c.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))  # the triggers'
        c.execute(text("UPDATE clinical.appointment SET start = start + interval '2 hours', "
                       "\"end\" = \"end\" + interval '2 hours' WHERE id::text LIKE '5eed0035-%'"))
        c.execute(text("UPDATE clinical.encounter SET period_start = period_start + interval "
                       "'2 hours', period_end = period_end + interval '2 hours' "
                       "WHERE appointment_id::text LIKE '5eed0035-%'"))

    async def again() -> tuple[int, int]:
        engine = _as_migrator()
        try:
            return (await history.load_history(engine),
                    await results.load_results(engine, FILES))
        finally:
            await engine.dispose()

    assert asyncio.run(again()) == (0, 0)
    assert counts() == before


# ================================================================== the illustrative images
def test_the_manifest_pins_each_image_to_an_imaging_report_with_its_attribution() -> None:
    listed = images.manifest()                           # SEED_IMAGES_DIR: the synthetic folder
    assert {(i.patient, i.study_loinc) for i in listed} == {(4, "36643-5"), (3, "30679-5")}
    for i in listed:
        study = next(s for s in S if (s.patient, s.code) == (i.patient, i.study_loinc))
        assert study.category == "RAD" and i.content_type == "image/png"
        assert i.title == f"{i.caption}. {seed_images.ATTRIBUTION}"
        assert len(i.data) == i.size_bytes and len(i.title) <= images.TITLE_MAX


def test_no_folder_no_images_and_none_in_the_repository(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(images.FOLDER_VARIABLE)
    assert images.manifest() == ()                       # reports stay text only
    seed = Path(images.__file__).parent
    assert not [p for p in seed.rglob("*") if p.suffix.lower() in
                {".jpg", ".jpeg", ".png", ".dcm", ".gif", ".webp"}]   # D131


def _edit(folder: Path, change: Any) -> None:
    raw = json.loads((folder / "manifest.json").read_text())
    change(raw["images"])
    (folder / "manifest.json").write_text(json.dumps(raw))


def test_a_changed_missing_or_unshowable_image_stops_the_seed(tmp_path: Path) -> None:
    folder = seed_images.write_folder(tmp_path / "a")
    assert len(images.manifest(folder)) == 2
    first = json.loads((folder / "manifest.json").read_text())["images"][0]["file"]
    data = bytearray((folder / first).read_bytes())
    data[-13] ^= 0xFF                                    # one byte changed, same size
    (folder / first).write_bytes(bytes(data))
    with pytest.raises(images.ManifestMismatch, match="not the file the manifest pins"):
        images.manifest(folder)
    (folder / first).unlink()
    with pytest.raises(images.ManifestMismatch, match="missing"):
        images.manifest(folder)
    refusals: list[tuple[Any, str]] = [
        (lambda e: e[0].update(file="../manifest.json"), "not a path"),
        (lambda e: e[0].update(attribution=" "), "caption and attribution"),
        (lambda e: e[0].update(attribution="x" * images.TITLE_MAX), "caption and attribution"),
        (lambda e: e[0].update(contentType="application/dicom"), "media type"),
        (lambda e: e.extend([e[0]] * images.PER_REPORT), "more than 3 images"),
    ]
    for n, (change, message) in enumerate(refusals):
        folder = seed_images.write_folder(tmp_path / f"b{n}")
        _edit(folder, change)
        with pytest.raises(images.ManifestMismatch, match=message):
            images.manifest(folder)
    with pytest.raises(images.ManifestMismatch, match="no manifest.json"):
        images.manifest(tmp_path / "empty")


def test_the_seed_refuses_to_run_without_a_file_store_or_a_key_service(
        monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SHRI_S3_ENDPOINT", "SHRI_FILE_STORE_DIR"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="need the file store"):
        images.seed_files()


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_images_are_stored_encrypted_on_their_reports_once_and_hidden_on_fhir(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    files = FILES                    # the reports may already be there, from another test
    memory = files.store
    assert isinstance(memory, MemoryFileStore)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load(files)
    query = text(
        "SELECT r.subject_patient_id, r.code_code, f.title, f.content_type, b.id, b.purpose, "
        "b.state, b.scan_status, b.bucket, b.storage_key, b.size_bytes, b.sha256, "
        "b.wrapped_data_key FROM clinical.diagnostic_report_presented_form f "
        "JOIN clinical.diagnostic_report r ON r.id = f.diagnostic_report_id "
        "JOIN admin.binary_object b ON b.id = f.binary_object_id "
        "WHERE r.id::text LIKE '5eed0040-%' ORDER BY r.code_code")
    with admin_engine.connect() as c:
        rows = c.execute(query).all()
    by_file = {i.sha256: i for i in images.manifest()}
    # Linda's lumbar MRI picture is in the folder but skipped: her report shows its DICOM case.
    assert [(r.subject_patient_id, r.code_code, r.title) for r in rows] == [
        (sid(demo.PATIENT, 4), "36643-5", f"Chest X-ray, PA view. {seed_images.ATTRIBUTION}")]
    for r in rows:
        image = by_file[r.sha256]                        # the plaintext's hash and size
        assert (r.purpose, r.state, r.scan_status, r.bucket) == (
            "imaging", "clean", "pending", "clean")      # server-made: clean, never scanned
        assert r.size_bytes == image.size_bytes and r.content_type == image.content_type
        assert r.storage_key == f"{CLINIC_A}/{r.id}" and r.wrapped_data_key
        stored = asyncio.run(files.store.get(r.storage_key))
        assert stored.startswith(b"SHF1") and image.data not in stored      # ciphertext only
        assert asyncio.run(files.crypto.open(stored, r.wrapped_data_key,
                                             context=r.storage_key)) == image.data
    assert _load(files) == 0                             # a second run writes nothing
    with admin_engine.connect() as c:
        assert c.execute(query).all() == rows
        assert c.execute(text(                          # the seed's reports' files only
            "SELECT count(*) FROM admin.binary_object b JOIN "
            "clinical.diagnostic_report_presented_form f ON f.binary_object_id = b.id "
            "WHERE b.purpose = 'imaging' AND f.diagnostic_report_id::text LIKE '5eed0040-%'"
        )).scalar_one() == 1
    assert sum(key[1] in {r.storage_key for r in rows} for key in memory.objects) == 1
    with admin_engine.connect() as c:
        seen_before = _presented(c)
        c.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :p"),
                  {"p": sid(demo.PATIENT, 4)})        # James's chart restricted (D22)
        seen = _presented(c)
        c.rollback()                                     # nothing is kept
    assert seen_before == [sid(demo.PATIENT, 4)] and seen == []      # James's, then hidden


def _presented(c: Any) -> list[Any]:
    """The patients whose report images FHIR's reader sees, in the caller's transaction."""
    c.execute(text("SET LOCAL ROLE shri_fhir_reader"))
    c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(CLINIC_A)})
    seen = list(c.execute(text(
        "SELECT r.subject_patient_id FROM clinical.diagnostic_report_presented_form f "
        "JOIN clinical.diagnostic_report r ON r.id = f.diagnostic_report_id")).scalars().all())
    c.execute(text("RESET ROLE"))
    return seen


def test_a_report_showing_a_dicom_case_skips_its_pictures_and_says_nothing_of_them(
        caplog: pytest.LogCaptureFixture) -> None:
    """Linda's lumbar MRI and Maria's low-dose chest CT show their DICOM cases (Vimal, #85,
    29 Dec): a manifest picture for either is skipped with a log line, never stored (no
    database or file store is touched) and never refused; their text names no pictures."""
    linda = next(s for s in S if (s.patient, s.code) == (3, "30679-5"))
    maria = next(s for s in S if (s.patient, s.code) == (7, "79086-5"))
    assert [s for s in S if not s.pictures] == [linda, maria]
    assert linda.findings[0] == ("Technique: MRI of the lumbar spine without contrast; the "
                                 "sagittal T2 images are shown.")
    assert maria.findings[0] == "Technique: low-dose CT of the chest without contrast."
    assert not any("multiplanar" in t or "chest images" in t
                   for s in (linda, maria) for t in s.findings)
    listed = images.manifest()                           # Linda's synthetic picture is in it
    with caplog.at_level("INFO", logger="app.db.seed.results"):
        stored = asyncio.run(results._images(None, None, linda, listed))  # type: ignore[arg-type]
    assert stored == ()
    assert [r.getMessage() for r in caplog.records if r.name == "app.db.seed.results"] == [
        "seed results: linda_lumbar_mri.png: its report shows a DICOM case; skipped"]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_changed_image_writes_no_result_at_all(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    folder = seed_images.write_folder(tmp_path)
    first = json.loads((folder / "manifest.json").read_text())["images"][0]["file"]
    (folder / first).write_bytes((folder / first).read_bytes() + b"\0")
    monkeypatch.setenv(images.FOLDER_VARIABLE, str(folder))
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    def counts() -> tuple[int, int]:
        with admin_engine.connect() as c:
            return (c.execute(text("SELECT count(*) FROM clinical.diagnostic_report "
                                   "WHERE id::text LIKE '5eed0040-%'")).scalar_one(),
                    c.execute(text("SELECT count(*) FROM admin.binary_object "
                                   "WHERE purpose = 'imaging'")).scalar_one())

    before = counts()
    with pytest.raises(images.ManifestMismatch):        # before any report or file
        _load()
    assert counts() == before


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_record_report_takes_clean_imaging_files_on_an_imaging_report_only(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    with admin_engine.connect() as c:
        image, report = c.execute(text(
            "SELECT f.binary_object_id, r.id FROM clinical.diagnostic_report_presented_form f "
            "JOIN clinical.diagnostic_report r ON r.id = f.diagnostic_report_id "
            "WHERE r.id::text LIKE '5eed0040-%' LIMIT 1")).one()
        base = c.execute(text(
            "SELECT r.subject_patient_id, r.encounter_id, b.service_request_id, r.issued "
            "FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_based_on b "
            "ON b.diagnostic_report_id = r.id WHERE r.id = :r"), {"r": report}).one()

    def report_in(category: str, *pictures: fs.ImageIn) -> fs.ReportIn:
        return fs.ReportIn(
            patient_id=base[0], encounter_id=base[1], order_id=base[2], category=category,
            code=results.loinc("36643-5"), effective=base[3], issued=base[3],
            performer_organization_id=results.RADIOLOGY,
            results=(fs.ResultIn(results.loinc("18782-3"), text="Findings: clear."),),
            images=pictures)

    async def refused(data: fs.ReportIn) -> str:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine) as db, db.begin():
                await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
                await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                                 {"t": str(CLINIC_A)})
                with pytest.raises(fs.InvalidInput) as caught:
                    await fs.SqlFhirStore().record_report(db, data)
                await db.rollback()
                return str(caught.value)
        finally:
            await engine.dispose()

    jpeg = fs.ImageIn(image, "image/jpeg", "Chest X-ray, PA view")
    assert "only an imaging report" in asyncio.run(refused(report_in("LAB", jpeg)))
    assert "JPEG or PNG" in asyncio.run(refused(report_in(
        "RAD", fs.ImageIn(image, "application/pdf", "x"))))
    assert "at most three" in asyncio.run(refused(report_in("RAD", *[jpeg] * 4)))
    assert "clean imaging file" in asyncio.run(refused(report_in(
        "RAD", fs.ImageIn(sid(demo.PATIENT, 3), "image/jpeg", "not a file"))))


#: The care-gap rules of #484 (migration 0034) that Robert Miller's story leaves open on the
#: demo day; every other rule that applies to him is met (~/shri-notes/robert-miller-story.md).
CARE_GAPS_ON = dt.date(2026, 12, 15)
OPEN_GAPS = {"diabetes-eye-exam", "diabetes-urine-acr", "diabetes-foot-exam", "influenza-vaccine"}


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_roberts_eight_hba1c_values_and_his_care_gaps_on_the_demo_day(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Eight HbA1c results, six from the lab and two point-of-care, all final laboratory
    results; and, once admin.care_gaps() exists (#484), exactly four rules due or overdue on 15
    Dec 2026, the demo day (Vimal on #85, 7312034878), each from the record the story says was
    last: skipped until then."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    robert = sid(demo.PATIENT, 2)
    with admin_engine.connect() as c:
        a1c = c.execute(text(
            "SELECT o.value_quantity_value AS v, r.code_text AS report, g.name AS by, "
            "q.reason_code_text AS why FROM clinical.observation o "
            "JOIN clinical.diagnostic_report_result x ON x.observation_id = o.id "
            "JOIN clinical.diagnostic_report r ON r.id = x.diagnostic_report_id "
            "JOIN clinical.diagnostic_report_performer f ON f.diagnostic_report_id = r.id "
            "JOIN clinical.organization g ON g.id = f.organization_id "
            "JOIN clinical.diagnostic_report_based_on b ON b.diagnostic_report_id = r.id "
            "JOIN clinical.service_request_reason q ON q.service_request_id = b.service_request_id "
            "WHERE o.subject_patient_id = :p AND o.code_code = '4548-4' AND o.status = 'final' "
            "AND EXISTS (SELECT 1 FROM clinical.observation_category k WHERE "
            "k.observation_id = o.id AND k.category_code = 'laboratory') "
            "ORDER BY o.effective_date_time"), {"p": robert}).all()
        installed = c.execute(text(
            "SELECT to_regprocedure('admin.care_gaps(uuid,date)') IS NOT NULL")).scalar_one()
    assert [r.v for r in a1c] == [Decimal(v) for v in ("6.8", "7.0", "7.4", "7.6", "7.9", "7.4",
                                                       "7.2", "7.1")]
    assert {r.report for r in a1c} == {"Hemoglobin A1c"}           # one series on the screen
    poc = [(r.why == results.POC_REASON, r.by) for r in a1c]
    practice, lab = "Riverbend Family Medicine", "Ardmoor Reference Laboratory"
    assert poc == [(False, lab)] * 5 + [(True, practice), (False, lab), (True, practice)]
    if not installed:
        pytest.skip("admin.care_gaps() is not installed: it comes with #484 (migration 0034)")
    with admin_engine.connect() as c, c.begin():       # as the API calls it, in the clinic
        c.execute(text("SET LOCAL ROLE shri_app"))
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                  {"t": str(CLINIC_A)})
        gaps = {r.rule_code: r for r in c.execute(text(
            "SELECT rule_code, status, last_done FROM admin.care_gaps(:p, :d)"),
            {"p": robert, "d": CARE_GAPS_ON})}
    assert {k for k, g in gaps.items() if g.status in ("due", "overdue")} == OPEN_GAPS, {
        k: g.status for k, g in gaps.items()}
    assert {k: g.status for k, g in gaps.items() if k not in OPEN_GAPS} == {
        k: "met" for k in gaps if k not in OPEN_GAPS}
    assert {"diabetes-hba1c", "diabetes-kidney-function", "diabetes-lipids",
            "diabetes-blood-pressure", "pneumococcal-vaccine",
            "colorectal-cancer-screening"} <= set(gaps)
    assert {k: gaps[k].last_done.isoformat() for k in OPEN_GAPS} == {
        "diabetes-eye-exam": "2024-09-24", "diabetes-urine-acr": "2025-06-10",
        "diabetes-foot-exam": "2023-11-14", "influenza-vaccine": "2025-10-07"}
    assert gaps["diabetes-hba1c"].last_done == dt.date(2026, 9, 15)   # the point-of-care test
