"""The DICOM cases of the demo seed (app.db.seed.cases): the manifest's checks and the seed's
UIDs without a database, then Lorraine Harrington's study, its source files, its precomputed
result and its finished, unacknowledged analysis on a seeded database, against a fake image
store; the analysis reads the same on every day of the demo window. Synthetic DICOM files only (the
imaging tests' builder): a few made-up bytes, a placeholder name, never a real image."""
from __future__ import annotations

import asyncio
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
from app.db.seed import cases, demo
from app.db.seed.history import DOCTOR_USER
from app.db.seed.images import ManifestMismatch, SeedFiles
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_stroke import seeded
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
    """Its own case number and UIDs, so it never meets Lorraine's study."""
    monkeypatch.setitem(cases.CASES, "lost-case", cases.Case(
        9, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
        "Synthetic", ()))
    listed = cases.case_manifest(_folder(tmp_path, _files(3, 5200), name="lost-case",
                                         base=5200))
    files = SeedFiles(MemoryFileStore(), FakeFileCrypto())
    with pytest.raises(RuntimeError, match="didn't file every instance"):
        _load(FakeStore(drops=1), files, listed)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM clinical.imaging_study WHERE id = :s"),
                         {"s": sid(cases.CASE_STUDY, 9)}).scalar() == 0
    assert files.store.objects == {}                 # type: ignore[attr-defined]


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
def test_a_case_seeded_before_its_analysis_gets_it_on_the_next_run_without_a_reset(
        seeded: None, admin_engine: Engine, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A server seeded by the earlier seed (study and result, no analysis): the next seed run
    adds the analysis alone. Its own case number and UIDs, so it never meets Lorraine's."""
    monkeypatch.setitem(cases.CASES, "earlier-case", cases.Case(
        8, LORRAINE, cases.CASES[FOLDER].report_code, cases.CASES[FOLDER].report_day,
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
