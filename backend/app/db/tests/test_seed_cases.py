"""The DICOM cases of the demo seed (app.db.seed.cases): the manifest's checks and the seed's
UIDs without a database, then Lorraine Harrington's study, its source files, its precomputed
result and its finished, unacknowledged analysis on a seeded database, against a fake image
store; the analysis reads the same on every day of the demo window. Synthetic DICOM files only (the
imaging tests' builder): a few made-up bytes, a placeholder name, never a real image."""
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CLINIC_A, FACILITY_A
from app.db.imaging_studies import DICOM_UID
from app.db.seed import bleeds, cases, cohort, demo, results, stroke
from app.db.seed.history import DOCTOR_USER
from app.db.seed.images import ManifestMismatch, SeedFiles
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import seeded
from app.db.tests.test_seed_history import _as_migrator
from app.modules.ai.imaging_analyses import NOTICE
from app.modules.ai.imaging_analyses_repository import SqlAnalysisRepository
from app.modules.ai.imaging_schemas import as_contract
from app.modules.files.storage import storage_key
from app.modules.files.tests.fakes import FakeFileCrypto, MemoryFileStore
from app.modules.imaging import dicom
from app.modules.imaging.tests.dicom_files import Spec, build, uid

__all__ = ["migrator_engine", "seeded"]      # fixtures, used by name
LORRAINE = 22
FOLDER = "lorraine-ct-1"
ATTRIBUTION = {"text": "Cepeda S, García-García S (2023), doi:10.5281/zenodo.8228847, CC BY 4.0",
               "license": "CC BY 4.0", "changes": "Converted to a DICOM series (test file)"}


class FakeStore:
    """Orthanc as the seed sees it: instances keyed by their UIDs, so storing one again keeps
    one copy, as Orthanc does; ``drops`` loses that many instances of the next store."""

    def __init__(self, drops: int = 0) -> None:
        self.instances: dict[str, dicom.Header] = {}
        self.drops = drops

    @property
    def host(self) -> str:
        return "orthanc.test"

    async def store(self, instances: Any) -> None:
        for data in list(instances)[self.drops:]:
            header = dicom.read_header(data)
            assert header.sop_instance_uid is not None
            self.instances[header.sop_instance_uid] = header
        self.drops = 0

    async def study(self, study_uid: str) -> list[dict[str, Any]]:
        n = sum(1 for h in self.instances.values() if h.study_instance_uid == study_uid)
        return [{"00201208": {"vr": "IS", "Value": [n]}}] if n else []


def _files(n: int, base: int) -> list[bytes]:
    return [build(Spec(study=uid(base), series=uid(base + 1), sop=uid(base + 10 + i),
                       patient_name="DEMO^BLEED-1", patient_id="DEMO-CASE",
                       description="Synthetic head CT")) for i in range(n)]


def _overlay(base: int, series_offset: int = 2) -> bytes:
    """A synthetic segmentation of the case's study, in its own series."""
    return build(Spec(study=uid(base), series=uid(base + series_offset), sop=uid(base + 90),
                      patient_name="DEMO^BLEED-1", patient_id="DEMO-CASE", modality="SEG",
                      description="Synthetic bleed outline"))


def _folder(tmp: Path, files: list[bytes], *, name: str = FOLDER, base: int = 3600,
            entry: dict[str, Any] | None = None, overlay: bytes | None = None,
            overlay_series: int = 2) -> Path:
    (tmp / name).mkdir(parents=True, exist_ok=True)
    listed = []
    for i, data in enumerate(files, start=1):
        (tmp / name / f"IM{i:04d}.dcm").write_bytes(data)
        listed.append({"file": f"IM{i:04d}.dcm", "sha256": hashlib.sha256(data).hexdigest(),
                       "sizeBytes": len(data)})
    case = {"folder": name, "studyInstanceUid": uid(base), "seriesInstanceUid": uid(base + 1),
            "attribution": ATTRIBUTION, "files": listed, **(entry or {})}
    if overlay is not None:
        (tmp / name / "SEG0001.dcm").write_bytes(overlay)
        case["overlay"] = {"file": "SEG0001.dcm", "sha256": hashlib.sha256(overlay).hexdigest(),
                           "sizeBytes": len(overlay),
                           "seriesInstanceUid": uid(base + overlay_series)}
    (tmp / "manifest.json").write_text(json.dumps({"cases": [case]}))
    return tmp


# ================================================================== the manifest, no database
def test_no_folder_means_no_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(cases.FOLDER_VARIABLE, raising=False)
    assert cases.case_manifest() == ()
    assert cases.run(None) == 0                 # type: ignore[arg-type]  # never connects


def test_a_good_case_is_read_with_its_files_and_credit(tmp_path: Path) -> None:
    [case] = cases.case_manifest(_folder(tmp_path, _files(3, 3600)))
    assert (case.folder, case.case.patient, case.study_uid) == (FOLDER, LORRAINE, uid(3600))
    assert [f.file for f in case.files] == ["IM0001.dcm", "IM0002.dcm", "IM0003.dcm"]
    assert case.attribution == ATTRIBUTION


@pytest.mark.parametrize(("change", "message"), [
    (lambda d: (d / FOLDER / "IM0002.dcm").write_bytes(b"x" * 10), "not the file"),
    (lambda d: (d / FOLDER / "IM0002.dcm").unlink(), "missing"),
])
def test_a_changed_or_missing_file_stops_the_seed(tmp_path: Path, change: Any,
                                                   message: str) -> None:
    folder = _folder(tmp_path, _files(3, 3600))
    change(folder)
    with pytest.raises(ManifestMismatch, match=message):
        cases.case_manifest(folder)


def test_a_file_of_another_study_a_repeated_instance_or_an_unknown_case_stops_it(
        tmp_path: Path) -> None:
    other = build(Spec(study=uid(4000), series=uid(3601), sop=uid(4010)))
    with pytest.raises(ManifestMismatch, match="another study or series"):
        cases.case_manifest(_folder(tmp_path / "a", [*_files(2, 3600), other]))
    twice = _files(1, 3600) * 2
    with pytest.raises(ManifestMismatch, match="repeated"):
        cases.case_manifest(_folder(tmp_path / "b", twice))
    with pytest.raises(ManifestMismatch, match="not a case the seed knows"):
        cases.case_manifest(_folder(tmp_path / "c", _files(1, 3600), name="someone-else"))


@pytest.mark.parametrize("attribution", [
    {"text": "A collection"},                                       # no licence
    {**ATTRIBUTION, "text": "x" * 501},                             # over the contract's 500
    {**ATTRIBUTION, "patientName": "DEMO"},                         # not a field it has
])
def test_the_credit_must_fit_the_contract(tmp_path: Path, attribution: dict[str, str]) -> None:
    with pytest.raises(ManifestMismatch, match="attribution"):
        cases.case_manifest(_folder(tmp_path, _files(1, 3600),
                                    entry={"attribution": attribution}))


def test_the_outline_is_read_from_overlay_in_its_own_series(tmp_path: Path) -> None:
    [case] = cases.case_manifest(_folder(tmp_path / "a", _files(2, 3600),
                                         overlay=_overlay(3600)))
    assert case.overlay is not None and len(case.files) == 2
    assert case.overlay.header.series_instance_uid == uid(3602)
    with pytest.raises(ManifestMismatch, match="the outline's study or series"):
        cases.case_manifest(_folder(tmp_path / "b", _files(2, 3600),
                                    overlay=_overlay(3600, 1), overlay_series=1))


def _entry(tmp: Path, name: str, base: int, *, overlay: bool = True,
           attribution: dict[str, str] | None = ATTRIBUTION) -> dict[str, Any]:
    """One case of a manifest with several: its folder of two synthetic slices (and outline)
    written under ``tmp``, and its manifest entry."""
    (tmp / name).mkdir(parents=True, exist_ok=True)
    listed = []
    for i, data in enumerate(_files(2, base), start=1):
        (tmp / name / f"IM{i:04d}.dcm").write_bytes(data)
        listed.append({"file": f"IM{i:04d}.dcm", "sha256": hashlib.sha256(data).hexdigest(),
                       "sizeBytes": len(data)})
    case: dict[str, Any] = {"folder": name, "studyInstanceUid": uid(base),
                            "seriesInstanceUid": uid(base + 1), "files": listed}
    if attribution is not None:
        case["attribution"] = attribution
    if overlay:
        seg = _overlay(base)
        (tmp / name / "SEG0001.dcm").write_bytes(seg)
        case["overlay"] = {"file": "SEG0001.dcm", "sha256": hashlib.sha256(seg).hexdigest(),
                           "sizeBytes": len(seg), "seriesInstanceUid": uid(base + 2)}
    return case


def _manifest(tmp: Path, entries: list[dict[str, Any]]) -> Path:
    (tmp / "manifest.json").write_text(json.dumps({"cases": entries}))
    return tmp


def _unread(name: str) -> dict[str, Any]:
    """A pending case's entry whose files aren't there: reading one would stop the seed."""
    return {"folder": name, "studyInstanceUid": uid(7000), "seriesInstanceUid": uid(7001),
            "attribution": ATTRIBUTION,
            "files": [{"file": "IM0001.dcm", "sha256": "0" * 64, "sizeBytes": 10}]}


def test_the_checked_manifest_keeps_no_files_bytes_and_refuses_a_later_change(
        tmp_path: Path) -> None:
    """Vimal on #85, 2 Jan: holding every case's bytes at once went past the reset's 1 GB. The
    check keeps each file's path, SHA-256 and header; the bytes are read again when the case is
    stored, and refused if the file changed since."""
    [case] = cases.case_manifest(_folder(tmp_path, _files(3, 3600), overlay=_overlay(3600)))
    assert case.overlay is not None
    held = [getattr(f, field.name) for f in (*case.files, case.overlay)
            for field in dataclasses.fields(f)]
    assert not [v for v in held if isinstance(v, bytes | bytearray | memoryview)]
    assert case.files[0].read() == (tmp_path / FOLDER / "IM0001.dcm").read_bytes()
    (tmp_path / FOLDER / "IM0002.dcm").write_bytes(_files(1, 4100)[0])
    with pytest.raises(ManifestMismatch, match="IM0002.dcm: changed since"):
        case.files[1].read()


#: A folder waiting for its chart, for the mechanism's tests: none is pending since the
#: breast patients' mammograms moved into ``CASES``.
PENDING = frozenset({"pending-00001", "pending-00002"})


def test_nothing_is_pending_now_the_mammograms_are_cases() -> None:
    """Anand's decision (29 Dec) held the breast patients' three mammograms until their charts
    existed; they are cases now (15 to 17), so nothing waits."""
    assert cases.PENDING_CASES == frozenset()
    assert {"mammo-00039", "mammo-00051", "mammo-01671"} <= set(cases.CASES)


def test_a_pending_folder_is_skipped_unread_and_logged(
        tmp_path: Path, caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The mechanism stays for the next case that arrives ahead of its chart: each pending
    folder is skipped, its files never read."""
    monkeypatch.setattr(cases, "PENDING_CASES", PENDING)
    folder = _manifest(tmp_path, [_entry(tmp_path, FOLDER, 3600),
                                  *(_unread(name) for name in sorted(PENDING))])
    with caplog.at_level("INFO", logger="app.db.seed.cases"):
        listed = cases.case_manifest(folder)
    assert [c.folder for c in listed] == [FOLDER]
    skipped = [r.getMessage() for r in caplog.records if r.name == "app.db.seed.cases"]
    assert skipped == [f"seed cases: {name} is waiting for its chart; skipped"
                       for name in sorted(PENDING)]


@pytest.mark.parametrize("attribution", [None, {"text": "A collection"}])
def test_a_pending_folder_without_a_valid_credit_is_refused(
        tmp_path: Path, attribution: dict[str, str] | None,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cases, "PENDING_CASES", PENDING)
    entry = {**_unread("pending-00001"), "attribution": attribution}
    with pytest.raises(ManifestMismatch, match="pending-00001: attribution"):
        cases.case_manifest(_manifest(tmp_path, [entry]))


@pytest.mark.parametrize("name", ["mammo-99999", "bleed-036", "bleed-060"])
def test_any_other_unknown_folder_still_stops_the_seed(tmp_path: Path, name: str) -> None:
    """Not pending, not known: an unused bleed case (PATIENTS.md section 1) or another
    mammogram is refused."""
    with pytest.raises(ManifestMismatch, match="not a case the seed knows"):
        cases.case_manifest(_manifest(tmp_path, [_entry(tmp_path, name, 3600)]))


def test_a_known_case_the_manifest_doesnt_list_is_not_loaded(tmp_path: Path) -> None:
    """Only listed cases are read and loaded: a manifest of Lorraine's case alone gives hers;
    nothing listed loads nothing (and never needs the stores or the database)."""
    [only] = cases.case_manifest(_manifest(tmp_path, [_entry(tmp_path, FOLDER, 3600)]))
    assert only.folder == FOLDER and len(cases.CASES) == 21
    assert asyncio.run(cases.load_cases(None, None, None, ())) == 0  # type: ignore[arg-type]


#: The nine bleed cases (PATIENTS.md section 6): folder, case, patient, CT day, seconds, mL.
BLEEDS = (("bleed-087", 2, 23, dt.date(2024, 3, 14), 579, "45.68"),
          ("bleed-062", 3, 24, dt.date(2025, 9, 2), 773, "12.87"),
          ("bleed-095", 4, 25, dt.date(2023, 11, 21), 800, "36.45"),
          ("bleed-098", 5, 26, dt.date(2022, 5, 9), 766, "180.77"),
          ("bleed-076", 6, 27, dt.date(2023, 1, 17), 768, "137.20"),
          ("bleed-073", 7, 28, dt.date(2024, 8, 6), 769, "124.26"),
          ("bleed-019", 8, 29, dt.date(2025, 2, 11), 808, "4.24"),
          ("bleed-009", 9, 30, dt.date(2023, 10, 3), 791, "26.76"),
          ("bleed-090", 10, 31, dt.date(2024, 6, 25), 798, "51.81"))


def test_the_nine_bleed_cases_are_their_patients_head_ct_reports_and_vimals_results() -> None:
    assert [f for f in cases.CASES if f != FOLDER][:len(BLEEDS)] == [b[0] for b in BLEEDS]
    assert sorted(c.n for c in cases.CASES.values()) == list(range(1, len(cases.CASES) + 1))
    for folder, n, patient, day, seconds, ml in BLEEDS:
        case = cases.CASES[folder]
        assert (case.n, case.patient, case.report_code, case.report_day, case.description) == (
            n, patient, stroke.CT_HEAD, day, "CT head without contrast")
        [result] = case.precomputed
        assert (result.kind, result.model_name, result.model_version, result.model_license,
                result.runtime_seconds, result.bleed_volume_ml) == (
            "bleed", "TotalSegmentator cerebral_bleed", "2.18.0", "Apache-2.0", seconds,
            Decimal(ml))
        [k] = [k for k, p, s in bleeds.scan_ids() if p.chart.person.n == patient
               and s.code == stroke.CT_HEAD and s.done[0] == day]
        assert cases.report_id(case) == sid(cohort.COHORT_REPORT, k)


#: Vimal's four of 29 Dec (#85): folder, case, patient, report code, report day, description.
STUDIES = (("gerald-mr-1", 11, 20, stroke.MR_BRAIN, dt.date(2019, 3, 14), "MRI brain"),
           ("leonard-mr-1", 12, 21, stroke.MR_BRAIN, dt.date(2023, 5, 15), "MRI brain"),
           ("linda-mr-1", 13, 3, "30679-5", dt.date(2026, 3, 10), "MRI lumbar spine"),
           ("maria-ct-1", 14, 7, "79086-5", dt.date(2026, 9, 22), "CT chest low dose"))


def test_vimals_four_studies_are_on_their_reports_without_an_ai_result() -> None:
    """Gerald's and Leonard's brain MRIs are stroke reports (``COHORT_REPORT``; Leonard's the
    appended 2112), Linda's lumbar MRI and Maria's chest CT history reports (``LAB_REPORT``).
    Only Maria's has an AI result: the lung one (D144)."""
    assert list(cases.CASES)[10:14] == [f for f, *_ in STUDIES]
    for folder, n, patient, code, day, description in STUDIES:
        case = cases.CASES[folder]
        assert (case.n, case.patient, case.report_code, case.report_day, case.description) == (
            n, patient, code, day, description)
        assert (len(case.precomputed) == 1) == (folder == "maria-ct-1")
    [gerald, leonard] = [cases.report_id(cases.CASES[f]) for f in ("gerald-mr-1", "leonard-mr-1")]
    assert gerald == sid(cohort.COHORT_REPORT, stroke.SCAN_FIRST + 1)
    assert leonard == sid(cohort.COHORT_REPORT, stroke.SCAN_FIRST + 11)
    for folder, patient, code in (("linda-mr-1", 3, "30679-5"), ("maria-ct-1", 7, "79086-5")):
        [k] = [k for k, s in enumerate(results.STUDIES, start=1)
               if (s.patient, s.code) == (patient, code)]
        assert cases.report_id(cases.CASES[folder]) == sid(results.LAB_REPORT, k)


def test_the_seeds_uids_are_its_own_the_same_length_and_the_same_every_run() -> None:
    old = uid(3600)
    new = cases.seed_uid(old)
    assert new != old and len(new) == len(old) and new.startswith("2.25.")
    assert new[5] != "0" and DICOM_UID.match(new)
    assert cases.seed_uid(old) == new and cases.seed_uid(uid(3601)) != new
    with pytest.raises(ValueError):
        cases.seed_uid("1.2.3")


def test_lorraines_case_is_her_2021_head_ct_report_and_vimals_result() -> None:
    case = cases.CASES[FOLDER]
    assert cases.report_id(case) is not None         # exactly one stroke report matches
    [result] = case.precomputed
    assert (result.kind, result.model_name, result.model_version, result.model_license,
            result.runtime_seconds, result.bleed_volume_ml) == (
        "bleed", "TotalSegmentator cerebral_bleed", "2.18.0", "Apache-2.0", 776,
        Decimal("37.55"))


# =============================================================== on a seeded database
def _load(store: FakeStore, files: SeedFiles, listed: Any) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            return await cases.load_cases(engine, store, files, listed)
        finally:
            await engine.dispose()
    return asyncio.run(go())


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_a_store_that_loses_an_instance_writes_nothing(
        seeded: None, admin_engine: Engine, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Its own case number (past the real ones, 1 to 17) and UIDs, so it never meets a real
    case's study."""
    monkeypatch.setitem(cases.CASES, "lost-case", cases.Case(
        99, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
        "Synthetic", ()))
    listed = cases.case_manifest(_folder(tmp_path, _files(3, 5200), name="lost-case",
                                         base=5200))
    files = SeedFiles(MemoryFileStore(), FakeFileCrypto())
    with pytest.raises(RuntimeError, match="didn't file every instance"):
        _load(FakeStore(drops=1), files, listed)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = :s"),
                         {"s": sid(cases.CASE_STUDY, 99)}).scalar() == 0
    assert files.store.objects == {}                 # type: ignore[attr-defined]


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_cases_are_read_one_at_a_time(
        seeded: None, admin_engine: Engine, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The second case's files are read only after the first case is in the image store: its
    file, changed after the check, stops the seed there, with the first case's instances stored
    and nothing written (cases of their own, 97 and 98, past the real ones)."""
    for name, n in (("first-case", 97), ("second-case", 98)):
        monkeypatch.setitem(cases.CASES, name, cases.Case(
            n, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
            "Synthetic", ()))
    listed = cases.case_manifest(_manifest(tmp_path, [
        _entry(tmp_path, "first-case", 5300), _entry(tmp_path, "second-case", 5400)]))
    (tmp_path / "second-case" / "IM0001.dcm").write_bytes(_files(1, 5500)[0])
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    with pytest.raises(ManifestMismatch, match="second-case/IM0001.dcm: changed since"):
        _load(store, files, listed)
    first = cases.seed_uid(uid(5300))
    assert [h.study_instance_uid for h in store.instances.values()] == [first] * 3
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = ANY(:s)"),
                         {"s": [sid(cases.CASE_STUDY, 97), sid(cases.CASE_STUDY, 98)]}
                         ).scalar() == 0


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_lorraines_ct_is_her_study_with_its_files_credit_and_precomputed_bleed(
        seeded: None, admin_engine: Engine, tmp_path: Path) -> None:
    listed = cases.case_manifest(_folder(tmp_path, _files(3, 3600), overlay=_overlay(3600)))
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    study_id = sid(cases.CASE_STUDY, 1)
    with admin_engine.connect() as c:                # an earlier run may have written it
        before = c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = :s"),
                           {"s": study_id}).scalar()
    file_ids = [sid(cases.CASE_FILE, cases.FILES_PER_CASE + i) for i in (1, 2, 3)]
    for file_id in file_ids:                         # what an earlier reset left behind
        asyncio.run(files.store.put(storage_key(CLINIC_A, file_id), b"old", "application/dicom"))
    written = _load(store, files, listed)
    assert written in ((0, 1) if before else (3,))   # 1: an earlier run before the analysis
    assert _load(store, files, listed) == 0                       # a second run: nothing
    new_uid = cases.seed_uid(uid(3600))
    with admin_engine.connect() as c:
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"),
                  {"t": str(CLINIC_A)})
        study = c.execute(text(
            "SELECT * FROM clinical.imaging_study WHERE id = :s"), {"s": study_id}).one()
        sources = c.execute(text(
            "SELECT b.id, b.purpose, b.content_type, b.state FROM "
            "clinical.imaging_study_source_file s JOIN admin.binary_object b "
            "ON b.id = s.binary_object_id WHERE s.imaging_study_id = :s ORDER BY b.id"),
            {"s": study_id}).all()
        [result] = c.execute(text(
            "SELECT kind, model_name, model_version, model_license, runtime_seconds, "
            "bleed_volume_ml, patient_id, overlay_series_uid "
            "FROM admin.imaging_analysis_precomputed "
            "WHERE imaging_study_id = :s"), {"s": study_id}).all()
    assert (study.subject_patient_id, study.facility_id, study.status) == (
        sid(demo.PATIENT, LORRAINE), FACILITY_A, "available")
    assert study.diagnostic_report_id == cases.report_id(cases.CASES[FOLDER])
    assert (study.original_study_instance_uid, study.store_study_instance_uid) == (
        uid(3600), new_uid)
    assert (study.number_of_instances, study.number_of_series) == (3, 1)
    assert study.mismatch_reason == cases.MISMATCH_REASON
    assert study.attribution == ATTRIBUTION
    assert [r.id for r in sources] == sorted(file_ids)
    assert {(r.purpose, r.content_type, r.state) for r in sources} == {
        ("imaging", "application/dicom", "clean")}
    assert result == ("bleed", "TotalSegmentator cerebral_bleed", "2.18.0", "Apache-2.0", 776,
                      Decimal("37.55"), sid(demo.PATIENT, LORRAINE), cases.seed_uid(uid(3602)))
    if written:                                      # what this run gave the image store
        assert {h.study_instance_uid for h in store.instances.values()} == {new_uid}
        assert set(store.instances) == {cases.seed_uid(uid(3600 + 10 + i)) for i in range(3)} | {
            cases.seed_uid(uid(3690))}                  # the slices and the outline
        assert len(files.store.objects) == 3          # type: ignore[attr-defined]
        assert all(v[0] != b"old" for v in files.store.objects.values())  # type: ignore[attr-defined]


def test_a_reset_reuses_the_same_keys_and_never_keeps_a_second_copy() -> None:
    """The reset empties the database, not the stores: the same UIDs and file keys again."""
    store = FakeStore()
    data = _files(2, 3600)
    mapping = {u: cases.seed_uid(u) for u in (uid(3600), uid(3601), uid(3610), uid(3611))}
    for _ in range(2):
        asyncio.run(store.store([dicom.reidentify(d, mapping) for d in data]))
    assert len(store.instances) == 2


# ============================================================ the finished analysis (step 6)
def _read(analysis_id: Any, aged_days: int = 0) -> Any:
    """The analysis as the API reads it (the module's repository and contract), in the clinic,
    after ``aged_days``: from day 8 the 7-day runtime purge has removed its operation, which a
    read never needs. Rolled back, so the seeded rows stay as they are."""
    async def go() -> Any:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine) as db, db.begin():
                await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                                 {"t": str(CLINIC_A)})
                if aged_days > 7:
                    await db.execute(text("RESET ROLE"))
                    await db.execute(text("DELETE FROM admin.operation WHERE result_id = :a"),
                                     {"a": analysis_id})
                    await db.execute(text("SET LOCAL ROLE shri_migrator"))
                found = await SqlAnalysisRepository().get(db, analysis_id)
                await db.rollback()
                return found
        finally:
            await engine.dispose()
    return asyncio.run(go())


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_lorraines_bleed_analysis_is_finished_unacknowledged_and_research_use_only(
        seeded: None, admin_engine: Engine, tmp_path: Path) -> None:
    """Vimal's #85 8084564789, on Anand's terms: the stored result's values, fixed IDs, not
    acknowledged, the fixed notice; the same on the demo day and its 13 working days."""
    listed = cases.case_manifest(_folder(tmp_path, _files(3, 3600), overlay=_overlay(3600)))
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    _load(store, files, listed)
    assert _load(store, files, listed) == 0                       # a second run: nothing
    case = cases.CASES[FOLDER]
    analysis_id = cases.analysis_id(case, 1)
    operation_id = sid(cases.CASE_OPERATION, 11)
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT * FROM admin.imaging_analysis WHERE id = :a"),
                        {"a": analysis_id}).one()
        stored = c.execute(text("SELECT * FROM admin.imaging_analysis_precomputed WHERE id = :p"),
                           {"p": sid(cases.CASE_PRECOMPUTED, 11)}).one()
        operation = c.execute(text("SELECT * FROM admin.operation WHERE id = :o"),
                              {"o": operation_id}).one()
        assert c.execute(text("SELECT count(*) FROM admin.imaging_analysis "
                              "WHERE imaging_study_id = :s"),
                         {"s": sid(cases.CASE_STUDY, 1)}).scalar() == 1
    assert (row.status, row.precomputed, row.kind, row.requested_by_user_id, row.operation_id) == (
        "succeeded", True, "bleed", DOCTOR_USER, operation_id)
    assert (row.acknowledged_at, row.acknowledged_by_user_id, row.failure_reason) == (
        None, None, None)
    assert row.completed_at is not None
    for column in ("tenant_id", "imaging_study_id", "patient_id", "model_name", "model_version",
                   "model_license", "runtime_seconds", "bleed_volume_ml", "core_volume_ml",
                   "at_risk_volume_ml", "overlay_series_uid"):
        assert getattr(row, column) == getattr(stored, column), column
    assert (operation.kind, operation.status, operation.result_type, operation.result_id,
            operation.created_by_user_id) == (
        "ai.imaging-analysis", "succeeded", "imaging-analysis", analysis_id, DOCTOR_USER)

    demo_day = dt.date(2030, 12, 9)
    days = [demo_day, *demo.window_days(demo_day)]
    assert len(days) == 14
    for day in days:
        read = as_contract(_read(analysis_id, (day - demo_day).days))
        assert read.research_use_notice == NOTICE == "Research use only, not for diagnosis."
        assert (read.status, read.precomputed, read.acknowledged_at) == ("succeeded", True, None)
        assert read.findings is not None and read.findings.bleed_volume_ml == 37.55
        assert read.model is not None and read.model.name == "TotalSegmentator cerebral_bleed"
        assert read.overlay_series_uid == cases.seed_uid(uid(3602))
        assert read.requested_by.id == DOCTOR_USER


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_a_lung_result_keeps_its_nodules_and_its_analysis_shows_them(
        seeded: None, admin_engine: Engine, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """D144: a precomputed lung result is stored with its count and nodules, numbered by place,
    and its finished analysis copies them, so the card lists them. Synthetic values, its own
    case number (past the real ones) and UIDs, so it never meets a real case."""
    result = cases.Precomputed("lung", "TotalSegmentator lung_nodules", "2.18.0", "Apache-2.0",
                               1080, None, nodule_count=3,
                               nodules=((Decimal("15.2"), Decimal("1.24")),
                                        (Decimal("8"), Decimal("0.26")),
                                        (Decimal("5.5"), Decimal("0.09"))))
    monkeypatch.setitem(cases.CASES, "lung-case", cases.Case(
        97, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
        "Synthetic", (result,)))
    listed = cases.case_manifest(_folder(tmp_path, _files(2, 5600), name="lung-case",
                                         base=5600))
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    _load(store, files, listed)
    assert _load(store, files, listed) == 0                       # a second run: nothing
    analysis_id = cases.analysis_id(cases.CASES["lung-case"], 1)
    with admin_engine.connect() as c:
        stored = c.execute(text(
            "SELECT kind, bleed_volume_ml, nodule_count, nodules FROM "
            "admin.imaging_analysis_precomputed WHERE id = :p"),
            {"p": sid(cases.CASE_PRECOMPUTED, 971)}).one()
        row = c.execute(text("SELECT kind, precomputed, nodule_count, nodules, bleed_volume_ml "
                             "FROM admin.imaging_analysis WHERE id = :a"),
                        {"a": analysis_id}).one()
    nodules = [{"number": 1, "diameterMm": 15.2, "volumeMl": 1.24},
               {"number": 2, "diameterMm": 8.0, "volumeMl": 0.26},
               {"number": 3, "diameterMm": 5.5, "volumeMl": 0.09}]
    assert tuple(stored) == ("lung", None, 3, nodules)
    assert tuple(row) == ("lung", True, 3, nodules, None)
    read = as_contract(_read(analysis_id, 0))
    assert read.findings is not None and read.findings.nodule_count == 3
    assert read.findings_card is not None and [line.text for line in read.findings_card.lines] == [
        "Nodule 1: 15 mm, 1.2 mL", "Nodule 2: 8 mm, 0.3 mL", "Nodule 3: 6 mm, 0.1 mL"]


def test_a_bleed_result_has_no_nodules() -> None:
    assert cases.CASES[FOLDER].precomputed[0].nodule_list() is None


def test_marias_chest_ct_is_vimals_run_that_outlined_no_nodule() -> None:
    """#85 8239919224: a finished run, count 0 and an empty list (never None, which would read
    as no result), no outline."""
    case = cases.CASES["maria-ct-1"]
    [result] = case.precomputed
    assert (result.kind, result.model_name, result.model_version, result.model_license,
            result.runtime_seconds, result.bleed_volume_ml, result.nodule_count) == (
        "lung", "TotalSegmentator lung_nodules", "2.18.0", "Apache-2.0", 941, None, 0)
    assert result.nodule_list() == []


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_a_case_seeded_before_its_analysis_gets_it_on_the_next_run_without_a_reset(
        seeded: None, admin_engine: Engine, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A server seeded by the earlier seed (study and result, no analysis): the next seed run
    adds the analysis alone. Its own case number (past the real ones) and UIDs, so it never
    meets a real case."""
    monkeypatch.setitem(cases.CASES, "earlier-case", cases.Case(
        98, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
        "Synthetic", cases.CASES[FOLDER].precomputed))
    listed = cases.case_manifest(_folder(tmp_path, _files(2, 5400), name="earlier-case",
                                         base=5400))
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    analysis_id = cases.analysis_id(cases.CASES["earlier-case"], 1)
    with admin_engine.connect() as c:                # an earlier test run may have written it
        before = c.execute(text("SELECT count(*) FROM admin.imaging_analysis WHERE id = :a"),
                           {"a": analysis_id}).scalar()
    if not before:
        real = cases._add_analyses

        async def earlier_seed(db: Any, case: Any) -> int:
            return 0
        monkeypatch.setattr(cases, "_add_analyses", earlier_seed)
        assert _load(store, files, listed) == 2           # the study and its result
        monkeypatch.setattr(cases, "_add_analyses", real)
        assert _load(store, files, listed) == 1           # the analysis, nothing else
    assert _load(store, files, listed) == 0
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT status, precomputed, acknowledged_at IS NULL FROM "
                              "admin.imaging_analysis WHERE id = :a"),
                         {"a": analysis_id}).one() == ("succeeded", True, True)


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_each_bleed_case_is_its_patients_study_on_the_head_ct_report(
        seeded: None, admin_engine: Engine, tmp_path: Path) -> None:
    """The nine cases from one synthetic manifest (two slices and an outline each, made in the
    test): each study on its patient's CT report of the case's day, with its precomputed
    result. The mammograms are test_seed_breast_stroke's (their charts are seeded there)."""
    entries = [_entry(tmp_path, folder, 6000 + 100 * i) for i, (folder, *_) in enumerate(BLEEDS)]
    listed = cases.case_manifest(_manifest(tmp_path, entries))
    assert [c.folder for c in listed] == [b[0] for b in BLEEDS]
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    ids = [sid(cases.CASE_STUDY, n) for _, n, *_ in BLEEDS]
    with admin_engine.connect() as c:                # an earlier run may have written them
        before = c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = "
                                "ANY(:s)"), {"s": ids}).scalar()
    written = _load(store, files, listed)
    assert written == (0 if before == len(BLEEDS) else 3 * len(BLEEDS))
    assert _load(store, files, listed) == 0                       # a second run: nothing
    with admin_engine.connect() as c:
        rows = {r.id: r for r in c.execute(text(
            "SELECT s.id, s.subject_patient_id, s.diagnostic_report_id, s.number_of_instances, "
            "r.code_code, (r.effective_date_time AT TIME ZONE :z)::date AS d, "
            "p.bleed_volume_ml, p.runtime_seconds, a.status, a.acknowledged_at FROM "
            "clinical.imaging_study s JOIN clinical.diagnostic_report r ON r.id = "
            "s.diagnostic_report_id JOIN admin.imaging_analysis_precomputed p ON "
            "p.imaging_study_id = s.id JOIN admin.imaging_analysis a ON a.imaging_study_id = "
            "s.id WHERE s.id = ANY(:s)"), {"s": ids, "z": demo.CLINIC_ZONE.key})}
    for folder, n, patient, day, seconds, ml in BLEEDS:
        row = rows[sid(cases.CASE_STUDY, n)]
        assert (row.subject_patient_id, row.diagnostic_report_id, row.code_code, row.d) == (
            sid(demo.PATIENT, patient), cases.report_id(cases.CASES[folder]), stroke.CT_HEAD,
            day)
        assert (row.number_of_instances, row.bleed_volume_ml, row.runtime_seconds) == (
            2, Decimal(ml), seconds)
        assert (row.status, row.acknowledged_at) == ("succeeded", None)


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_vimals_four_studies_load_on_their_reports_with_no_result_and_once(
        seeded: None, admin_engine: Engine, tmp_path: Path) -> None:
    """The four from one synthetic manifest (two slices each, no outline): each study on its
    report, with its description; only Maria's chest CT has a result (lung, no nodule
    outlined) and its finished analysis; a second run writes nothing."""
    entries = [_entry(tmp_path, folder, 8000 + 100 * i, overlay=False)
               for i, (folder, *_) in enumerate(STUDIES)]
    listed = cases.case_manifest(_manifest(tmp_path, entries))
    store, files = FakeStore(), SeedFiles(MemoryFileStore(), FakeFileCrypto())
    ids = [sid(cases.CASE_STUDY, n) for _, n, *_ in STUDIES]
    with admin_engine.connect() as c:                # an earlier run may have written them
        before = c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = "
                                "ANY(:s)"), {"s": ids}).scalar()
    # The four studies, and Maria's result with its analysis.
    assert _load(store, files, listed) == (0 if before == len(STUDIES) else len(STUDIES) + 2)
    assert _load(store, files, listed) == 0                       # a second run: nothing
    with admin_engine.connect() as c:
        rows = {r.id: r for r in c.execute(text(
            "SELECT s.id, s.subject_patient_id, s.diagnostic_report_id, s.description, "
            "s.number_of_instances, r.code_code, (r.effective_date_time AT TIME ZONE :z)::date "
            "AS d FROM clinical.imaging_study s JOIN clinical.diagnostic_report r ON r.id = "
            "s.diagnostic_report_id WHERE s.id = ANY(:s)"),
            {"s": ids, "z": demo.CLINIC_ZONE.key})}
        results_ = c.execute(text(
            "SELECT (SELECT count(*) FROM admin.imaging_analysis_precomputed WHERE "
            "imaging_study_id = ANY(:s)) + (SELECT count(*) FROM admin.imaging_analysis "
            "WHERE imaging_study_id = ANY(:s))"), {"s": ids}).scalar()
        maria = c.execute(text(
            "SELECT kind, precomputed, nodule_count, nodules, overlay_series_uid, "
            "runtime_seconds FROM admin.imaging_analysis WHERE imaging_study_id = :s"),
            {"s": sid(cases.CASE_STUDY, 14)}).one()
    assert results_ == 2
    assert tuple(maria) == ("lung", True, 0, [], None, 941)
    read = as_contract(_read(cases.analysis_id(cases.CASES["maria-ct-1"], 1)))
    assert read.findings is not None and read.findings.nodule_count == 0
    assert read.findings.nodules == [] and read.findings_card is None
    for folder, n, patient, code, day, description in STUDIES:
        row = rows[sid(cases.CASE_STUDY, n)]
        assert (row.subject_patient_id, row.diagnostic_report_id, row.code_code, row.d,
                row.description, row.number_of_instances) == (
            sid(demo.PATIENT, patient), cases.report_id(cases.CASES[folder]), code, day,
            description, 2)
