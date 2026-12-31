"""The stroke CT job folder (#635 W7), with a stand-in for the runner: a job appears whole or not
at all, each state is found, a result is read with its provenance, and nothing the runner writes
wrongly is ever shown as a finding. Synthetic bytes only."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.ai import imaging_jobs as ij

DONE: dict[str, Any] = {
    "status": "done", "model": "cerebral_bleed", "package": "TotalSegmentator",
    "modelVersion": "2.18.0", "licence": "Apache-2.0", "researchUseOnly": True,
    "volumeMl": 37.55, "runtimeSeconds": 775.7, "segSeriesInstanceUid": "1.2.826.0.1.3680043.10"}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    (tmp_path / "ready.json").write_text(json.dumps({"models": ["cerebral_bleed", "blast_ct"]}))
    return tmp_path


@pytest.fixture
def jobs(root: Path) -> ij.ImagingJobs:
    return ij.ImagingJobs(root)


def finish(root: Path, job: UUID, result: Any, **files: bytes) -> None:
    out = root / "out" / str(job)
    out.mkdir()
    for name, data in files.items():
        (out / name.replace("_", ".")).write_bytes(data)
    body = {"jobId": str(job), **result} if isinstance(result, dict) else result
    (out / "result.json").write_text(json.dumps(body))


def submit(jobs: ij.ImagingJobs, job: UUID, kind: ij.LiveKind, *slices: bytes,
           interval: float | None = None) -> None:
    with jobs.job(job, kind, scan_interval_seconds=interval) as add:
        for data in slices:
            add(data)


def test_a_job_is_written_whole_then_shown(jobs: ij.ImagingJobs, root: Path) -> None:
    job = uuid4()
    assert jobs.status(job) == "missing"
    with jobs.job(job, "bleed") as add:
        add(b"first")
        assert not (root / "in" / str(job)).exists()  # the runner can't see half a job
        assert jobs.status(job) == "missing"
        add(b"second")
    folder = root / "in" / str(job)
    assert json.loads((folder / "job.json").read_text()) == {
        "jobId": str(job), "model": "cerebral_bleed"}
    assert [p.read_bytes() for p in sorted((folder / "series").iterdir())] == [b"first", b"second"]
    assert jobs.status(job) == "queued"
    with pytest.raises(OSError):  # asked twice: the first stays
        submit(jobs, job, "bleed", b"again")
    assert len(list((folder / "series").iterdir())) == 2
    assert [p.name for p in (root / "in").iterdir()] == [str(job)]
    os.rename(folder, root / "work" / str(job))
    assert jobs.status(job) == "running"


def test_a_scan_without_its_skull_is_not_cropped(jobs: ij.ImagingJobs, root: Path) -> None:
    job = uuid4()
    with jobs.job(job, "bleed", crop=False) as add:
        add(b"slice")
    said = json.loads((root / "in" / str(job) / "job.json").read_text())
    assert said == {"jobId": str(job), "model": "cerebral_bleed", "crop": False}


def test_a_job_that_breaks_half_way_leaves_nothing(jobs: ij.ImagingJobs, root: Path) -> None:
    with pytest.raises(RuntimeError), jobs.job(uuid4(), "bleed") as add:
        add(b"first")
        raise RuntimeError("the image store stopped")
    with pytest.raises(ValueError, match="at least one slice"):
        submit(jobs, uuid4(), "bleed")
    assert list((root / "in").iterdir()) == []


def test_only_what_the_runner_can_run(jobs: ij.ImagingJobs, root: Path, tmp_path: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    jobs.require("bleed")
    with pytest.raises(ij.JobsUnavailable):
        submit(jobs, uuid4(), "perfusion", b"x")
    (root / "ready.json").write_text(json.dumps({"models": ["perfusion"]}))
    submit(jobs, uuid4(), "perfusion", b"x", interval=1.5)
    with pytest.raises(ij.JobsUnavailable):
        jobs.require("bleed")
    for gone in ("", "{", "[]", '{"models": "cerebral_bleed"}'):
        (root / "ready.json").write_text(gone)
        with pytest.raises(ij.JobsUnavailable):
            jobs.require("bleed")
    (root / "ready.json").unlink()  # the runner stopped
    with pytest.raises(ij.JobsUnavailable):
        jobs.require("bleed")
    with pytest.raises(ij.JobsUnavailable):
        ij.ImagingJobs(tmp_path / "nowhere").require("bleed")
    monkeypatch.delenv(ij.JOBS_DIR_ENV, raising=False)
    assert ij.configured_jobs() is None
    monkeypatch.setenv(ij.JOBS_DIR_ENV, str(root))
    assert ij.configured_jobs() is not None


def test_a_finished_bleed(jobs: ij.ImagingJobs, root: Path) -> None:
    job = uuid4()
    finish(root, job, DONE, seg_dcm=b"DICM")
    assert jobs.status(job) == "finished"
    found = jobs.result(job, "bleed")
    assert found == ij.JobResult(
        succeeded=True, failure_reason=None, model_name="TotalSegmentator cerebral_bleed",
        model_version="2.18.0", license="Apache-2.0", runtime_seconds=776,
        volumes={"bleed_volume_ml": 37.55}, overlay_series_uid="1.2.826.0.1.3680043.10")
    assert jobs.overlay(job) == b"DICM"
    jobs.clear(job)
    assert jobs.status(job) == "missing"


def test_a_finished_perfusion_and_an_empty_bleed(jobs: ij.ImagingJobs, root: Path) -> None:
    perfusion, empty = uuid4(), uuid4()
    finish(root, perfusion, {**DONE, "model": "perfusion", "coreVolumeMl": 12,
                             "atRiskVolumeMl": 48.5})
    assert jobs.result(perfusion, "perfusion").volumes == {"core_volume_ml": 12.0,
                                                           "at_risk_volume_ml": 48.5}
    assert jobs.result(perfusion, "perfusion").model_name == "PyPeT"
    ours = uuid4()  # our own perfusion maps name themselves (D75: PyPeT leaves before any pilot)
    finish(root, ours, {**DONE, "model": "perfusion", "package": "shri_perfusion",
                        "licence": "AGPL-3.0", "coreVolumeMl": 3, "atRiskVolumeMl": 20})
    assert jobs.result(ours, "perfusion").model_name == "Shri AI perfusion (oSVD)"
    finish(root, empty, {**DONE, "volumeMl": 0, "segSeriesInstanceUid": None})
    found = jobs.result(empty, "bleed")
    assert found.succeeded and found.volumes == {"bleed_volume_ml": 0.0}
    assert found.overlay_series_uid is None and jobs.overlay(empty) is None


@pytest.mark.parametrize(("error", "words"), [
    ("over-time-limit", "longer than this server allows"), ("model-failed", "could not analyze"),
    ("runner-restarted", "run it again"), ("something-new", "did not finish")])
def test_a_failure_is_never_a_finding(jobs: ij.ImagingJobs, root: Path, error: str, words: str
                                      ) -> None:
    job = uuid4()
    finish(root, job, {**DONE, "status": "failed", "error": error, "volumeMl": 0})
    found = jobs.result(job, "bleed")
    assert not found.succeeded and found.volumes == {} and found.overlay_series_uid is None
    assert words in str(found.failure_reason)
    assert error not in str(found.failure_reason)


@pytest.mark.parametrize("result", [
    [], {**DONE, "volumeMl": None}, {**DONE, "volumeMl": -1}, {**DONE, "volumeMl": True},
    {**DONE, "volumeMl": "0"}, {**DONE, "volumeMl": 5001}, {**DONE, "volumeMl": float("nan")},
    {**DONE, "model": "perfusion"}, {**DONE, "jobId": "another"},
    {**DONE, "modelVersion": None}, {**DONE, "licence": ""}])  # a finding names what made it
def test_a_wrong_result_is_refused(jobs: ij.ImagingJobs, root: Path, result: Any) -> None:
    job = uuid4()
    finish(root, job, result)
    with pytest.raises(ij.BadResult):
        jobs.result(job, "bleed")


def test_links_and_oversized_files_are_refused(jobs: ij.ImagingJobs, root: Path) -> None:
    job, big = uuid4(), uuid4()
    secret = root / "elsewhere"
    secret.write_text(json.dumps({"jobId": str(job), **DONE}))
    (root / "out" / str(job)).mkdir()
    (root / "out" / str(job) / "result.json").symlink_to(secret)
    with pytest.raises(ij.BadResult):
        jobs.result(job, "bleed")
    finish(root, big, {**DONE, "note": "x" * ij.MAX_RESULT_BYTES})
    with pytest.raises(ij.BadResult):
        jobs.result(big, "bleed")


def test_a_folder_swapped_for_a_link_is_refused(jobs: ij.ImagingJobs, root: Path,
                                                tmp_path_factory: pytest.TempPathFactory) -> None:
    """The runner's side of the volume can't send a read, a write or a removal elsewhere."""
    job, outside = uuid4(), tmp_path_factory.mktemp("outside")
    (outside / "result.json").write_text(json.dumps({"jobId": str(job), **DONE}))
    (outside / "seg.dcm").write_bytes(b"elsewhere")
    (root / "out" / str(job)).symlink_to(outside, target_is_directory=True)
    assert jobs.status(job) == "missing"
    with pytest.raises(ij.BadResult):
        jobs.result(job, "bleed")
    with pytest.raises(OSError):
        jobs.overlay(job)
    jobs.clear(job)
    assert (outside / "result.json").is_file()

    (root / "in").rmdir()
    (root / "in").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ij.JobsUnavailable):
        submit(jobs, job, "bleed", b"x")
    assert sorted(p.name for p in outside.iterdir()) == ["result.json", "seg.dcm"]
