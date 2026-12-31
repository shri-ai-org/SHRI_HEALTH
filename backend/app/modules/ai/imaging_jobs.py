"""The stroke CT job folder shared with ``shri-imaging-ai`` (D133, #635 W7; research use only).

The models run only in that container, which has no network. The two sides share one volume
(infra/imaging-ai/README.md, "The job interface"): this side writes a job under a hidden name and
renames it when it is complete; the runner publishes ``out/<jobId>/`` once, ``result.json`` last,
and deletes the job's images itself.

``SHRI_IMAGING_AI_JOBS_DIR`` is the volume in the API's container. Not set, or without a runner
behind it, means "not configured": the API answers ``503``. The runner says which models it has in
``ready.json``, which it writes when it starts and removes when it stops.

What the runner writes is checked, not trusted: sizes are limited, only known fields with the
right types are read, and links are never followed. Every folder below the volume is opened from
the one above it (``_folder``), so a folder swapped for a link is refused, for reading and for
writing. Nothing here logs a job's content. All of it is blocking file work, so callers run it in
a thread.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

JOBS_DIR_ENV = "SHRI_IMAGING_AI_JOBS_DIR"

#: What the container can be asked to run now.
LiveKind = Literal["bleed", "perfusion"]
#: Every kind a result can have. ``lung`` is only ever computed ahead of time (D144).
Kind = Literal["bleed", "perfusion", "lung"]
#: The model asked for, per kind the container runs (the contract's ImagingAnalysisKind).
MODEL_FOR: dict[LiveKind, str] = {"bleed": "cerebral_bleed", "perfusion": "perfusion"}
#: How the screens name each model (``model.name``).
MODEL_NAMES = {"cerebral_bleed": "TotalSegmentator cerebral_bleed", "blast_ct": "BLAST-CT",
               "perfusion": "PyPeT"}
#: A runner package that replaces a model's default program names the result instead: our own
#: perfusion maps (ai/perfusion/shri_perfusion), which replace PyPeT before any pilot (D75, D133).
PACKAGE_NAMES = {"shri_perfusion": "Shri AI perfusion (oSVD)"}
#: The volumes a finished job must report, and the contract's name for each.
VOLUMES: dict[LiveKind, dict[str, str]] = {
    "bleed": {"volumeMl": "bleed_volume_ml"},
    "perfusion": {"coreVolumeMl": "core_volume_ml", "atRiskVolumeMl": "at_risk_volume_ml"}}
MAX_VOLUME_ML = 5000.0
#: Why a job failed, in plain words (``failureReason``), by the runner's fixed codes.
FAILURES = {
    "over-time-limit": "The analysis took longer than this server allows.",
    "model-failed": "The model could not analyze this scan.",
    "bad-job": "The scan could not be read.",
    "perfusion-not-enabled": "Perfusion analysis is not available on this server.",
    "runner-restarted": "The analysis was interrupted. Please run it again.",
}
FAILED = "The analysis did not finish."

MAX_RESULT_BYTES = 64 * 1024
MAX_OVERLAY_BYTES = 256 * 1024 * 1024
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_UID = re.compile(r"^[0-2](\.(0|[1-9][0-9]*))+$")


class JobsUnavailable(Exception):
    """No imaging container behind this server, or it has no model for the kind."""


class BadResult(Exception):
    """The runner's result isn't what the interface says; reported as a failed analysis."""


@dataclass(frozen=True)
class Nodule:
    """One nodule the model outlined on a chest CT (D144): its place, 1 the largest, and its size.
    Never whether it is cancer."""
    number: int
    diameter_mm: float
    volume_ml: float


@dataclass(frozen=True)
class JobResult:
    """A finished job as the AI service stores it."""
    succeeded: bool
    failure_reason: str | None
    model_name: str | None
    model_version: str | None
    license: str | None
    runtime_seconds: int | None
    volumes: dict[str, float]
    overlay_series_uid: str | None
    #: ``lung`` only: every nodule outlined, and the largest 20 of them. None for the others.
    nodule_count: int | None = None
    nodules: tuple[Nodule, ...] | None = None


def configured_jobs() -> ImagingJobs | None:
    """The job folder in effect, or None when this server has none."""
    where = os.environ.get(JOBS_DIR_ENV, "").strip()
    return ImagingJobs(Path(where)) if where else None


class ImagingJobs:
    def __init__(self, root: Path) -> None:
        self._root = root

    @contextmanager
    def _folder(self, *names: str) -> Iterator[int]:
        """A folder of the volume, opened step by step from its root, never through a link."""
        handle = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for name in names:
                inner = os.open(name, _FOLDER, dir_fd=handle)
                os.close(handle)
                handle = inner
            yield handle
        finally:
            os.close(handle)

    # ------------------------------------------------------------------------------- writing
    def require(self, kind: LiveKind) -> None:
        """Refuses when the runner isn't there or lacks the kind's model."""
        try:
            with self._folder("in"):
                pass
        except OSError as absent:
            raise JobsUnavailable("the imaging container has never run") from absent
        if MODEL_FOR[kind] not in self._models():
            raise JobsUnavailable(f"no model for {kind}")

    def _models(self) -> set[str]:
        try:
            with self._folder() as root:
                said = json.loads(_read(root, "ready.json", MAX_RESULT_BYTES))
        except (OSError, ValueError, BadResult):
            return set()  # it isn't running
        models = said.get("models") if isinstance(said, dict) else None
        return {m for m in models if isinstance(m, str)} if isinstance(models, list) else set()

    @contextmanager
    def job(self, job_id: UUID, kind: LiveKind, *, scan_interval_seconds: float | None = None,
            crop: bool = True) -> Iterator[Callable[[bytes], None]]:
        """A new job: the caller adds the series' DICOM files one at a time, so a large series is
        never held in memory, and the runner sees the job only when the block ends. One that
        fails half-way leaves nothing behind. ``crop=False`` (bleed only) skips the model's own
        brain crop, which needs a skull to find the brain."""
        self.require(kind)
        job: dict[str, Any] = {"jobId": str(job_id), "model": MODEL_FOR[kind]}
        if scan_interval_seconds is not None:
            job["scanIntervalSeconds"] = scan_interval_seconds
        if not crop and kind == "bleed":
            job["crop"] = False
        hidden = f".{job_id}"
        with self._folder("in") as inbox:
            shutil.rmtree(hidden, ignore_errors=True, dir_fd=inbox)  # from a stopped request
            try:
                os.mkdir(hidden, dir_fd=inbox)
                with self._folder("in", hidden) as staging:
                    os.mkdir("series", dir_fd=staging)
                    count = 0
                    with self._folder("in", hidden, "series") as series:
                        def add(data: bytes) -> None:
                            nonlocal count
                            count += 1
                            _write(series, f"{count:06d}.dcm", data)

                        yield add
                    if not count:
                        raise ValueError("a job needs at least one slice")
                    _write(staging, "job.json", json.dumps(job).encode())
                os.rename(hidden, str(job_id), src_dir_fd=inbox, dst_dir_fd=inbox)
            except BaseException:
                shutil.rmtree(hidden, ignore_errors=True, dir_fd=inbox)
                raise

    # ------------------------------------------------------------------------------- reading
    def status(self, job_id: UUID) -> Literal["missing", "queued", "running", "finished"]:
        """Where the job stands. A published result wins, even while the runner is still clearing
        work/. Then the places are looked at in the order the runner moves a job (in/, work/,
        out/), so one that moves between two looks is still found."""
        places: tuple[tuple[str, Literal["queued", "running", "finished"]], ...] = (
            ("out", "finished"), ("in", "queued"), ("work", "running"), ("out", "finished"))
        for folder, state in places:
            try:
                with self._folder(folder, str(job_id)):
                    return state
            except OSError:
                continue
        return "missing"

    def result(self, job_id: UUID, kind: LiveKind) -> JobResult:
        """The finished job's result. A failure stays a failure, and so does a result that
        breaks the interface: neither is ever shown as "no bleed"."""
        try:
            with self._folder("out", str(job_id)) as out:
                said = json.loads(_read(out, "result.json", MAX_RESULT_BYTES))
        except (OSError, ValueError) as unreadable:
            raise BadResult("result.json can't be read") from unreadable
        if not isinstance(said, dict) or said.get("jobId") != str(job_id):
            raise BadResult("result.json is for another job")
        status, model = said.get("status"), said.get("model")
        done = status == "done"
        if done and model != MODEL_FOR[kind]:
            raise BadResult("another model's result")
        volumes = {ours: _volume(said.get(theirs)) for theirs, ours in VOLUMES[kind].items()
                   } if done else {}
        version, license_ = _text(said, "modelVersion", 40), _text(said, "licence", 60)
        if done and not (version and license_):  # a finding always names what made it (D133)
            raise BadResult("the model's version or licence is missing")
        overlay = said.get("segSeriesInstanceUid")
        return JobResult(
            succeeded=done,
            failure_reason=None if done else FAILURES.get(str(said.get("error")), FAILED),
            model_name=PACKAGE_NAMES.get(str(said.get("package"))) or MODEL_NAMES.get(str(model)),
            model_version=version, license=license_,
            volumes=volumes,
            runtime_seconds=_seconds(said.get("runtimeSeconds")),
            overlay_series_uid=overlay if done and isinstance(overlay, str) and len(overlay) <= 64
            and _UID.match(overlay) else None)

    def overlay(self, job_id: UUID) -> bytes | None:
        """The DICOM segmentation for the viewer, when the runner made one."""
        try:
            with self._folder("out", str(job_id)) as out:
                return _read(out, "seg.dcm", MAX_OVERLAY_BYTES)
        except FileNotFoundError:
            return None

    def clear(self, job_id: UUID) -> None:
        """Removes a finished job once its result is stored."""
        with self._folder("out") as out:
            shutil.rmtree(str(job_id), ignore_errors=True, dir_fd=out)


def _write(folder: int, name: str, data: bytes) -> None:
    """A new file in an open folder; it never replaces or follows anything already there."""
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                     dir_fd=folder)
    with os.fdopen(handle, "wb") as f:
        f.write(data)


def _read(folder: int, name: str, limit: int) -> bytes:
    """A regular file of at most ``limit`` bytes in an open folder, never through a link."""
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(handle, "rb") as f:
        about = os.fstat(f.fileno())
        if not stat.S_ISREG(about.st_mode) or about.st_size > limit:
            raise BadResult(f"{name} is not a file of a usable size")
        return f.read(limit)


def _volume(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
            math.isfinite(value) and 0 <= value <= MAX_VOLUME_ML):
        raise BadResult("a volume is missing or out of range")
    return float(value)


def _seconds(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return min(max(round(value), 0), 86400)


def _text(said: dict[str, Any], key: str, longest: int) -> str | None:
    value = said.get(key)
    return value[:longest] if isinstance(value, str) and value else None
