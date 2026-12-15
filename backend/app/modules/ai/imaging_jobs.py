"""The stroke CT job folder shared with ``shri-imaging-ai`` (D133, #635 W7; research use only).

The models run only in that container, which has no network. The two sides share one volume
(infra/imaging-ai/README.md, "The job interface"): this side writes a job under a hidden name and
renames it when it is complete; the runner publishes ``out/<jobId>/`` once, ``result.json`` last,
and deletes the job's images itself.

``SHRI_IMAGING_AI_JOBS_DIR`` is the volume in the API's container. Not set, or without a runner
behind it, means "not configured": the API answers ``503``. The runner says which models it has in
``ready.json``; until it does, only the bleed models are assumed.

What the runner writes is checked, not trusted: sizes are limited, links are never followed, and
only known fields with the right types are read. Nothing here logs a job's content. All of it is
blocking file work, so callers run it in a thread.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

JOBS_DIR_ENV = "SHRI_IMAGING_AI_JOBS_DIR"

Kind = Literal["bleed", "perfusion"]
#: The model asked for, per kind (the contract's ImagingAnalysisKind).
MODEL_FOR: dict[Kind, str] = {"bleed": "cerebral_bleed", "perfusion": "perfusion"}
#: How the screens name each model (``model.name``).
MODEL_NAMES = {"cerebral_bleed": "TotalSegmentator cerebral_bleed", "blast_ct": "BLAST-CT",
               "perfusion": "PyPeT"}
#: The volumes a finished job must report, and the contract's name for each.
VOLUMES: dict[Kind, dict[str, str]] = {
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
_UID = re.compile(r"^[0-2](\.(0|[1-9][0-9]*))+$")


class JobsUnavailable(Exception):
    """No imaging container behind this server, or it has no model for the kind."""


class BadResult(Exception):
    """The runner's result isn't what the interface says; reported as a failed analysis."""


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


def configured_jobs() -> ImagingJobs | None:
    """The job folder in effect, or None when this server has none."""
    where = os.environ.get(JOBS_DIR_ENV, "").strip()
    return ImagingJobs(Path(where)) if where else None


class ImagingJobs:
    def __init__(self, root: Path) -> None:
        self._root = root

    # ------------------------------------------------------------------------------- writing
    def require(self, kind: Kind) -> None:
        """Refuses when the runner isn't there (it makes ``in/`` when it starts) or lacks the
        kind's model."""
        if not (self._root / "in").is_dir():
            raise JobsUnavailable("the imaging container is not running")
        if MODEL_FOR[kind] not in self._models():
            raise JobsUnavailable(f"no model for {kind}")

    def _models(self) -> set[str]:
        try:
            said = json.loads(_read(self._root / "ready.json", MAX_RESULT_BYTES))
        except (OSError, ValueError, BadResult):
            return {"cerebral_bleed", "blast_ct"}
        models = said.get("models") if isinstance(said, dict) else None
        return {m for m in models if isinstance(m, str)} if isinstance(models, list) else set()

    def submit(self, job_id: UUID, kind: Kind, slices: Iterable[bytes], *,
               scan_interval_seconds: float | None = None) -> None:
        """Writes the job whole, then shows it to the runner. A job that fails half-way leaves
        nothing behind; one that is already there is left as it is."""
        self.require(kind)
        if self.status(job_id) != "missing":
            return
        staging, ready = self._root / "in" / f".{job_id}", self._root / "in" / str(job_id)
        shutil.rmtree(staging, ignore_errors=True)  # a half-written job from a stopped request
        try:
            (staging / "series").mkdir(parents=True)
            count = 0
            for count, data in enumerate(slices, start=1):
                (staging / "series" / f"{count:06d}.dcm").write_bytes(data)
            if not count:
                raise ValueError("a job needs at least one slice")
            job: dict[str, Any] = {"jobId": str(job_id), "model": MODEL_FOR[kind]}
            if scan_interval_seconds is not None:
                job["scanIntervalSeconds"] = scan_interval_seconds
            (staging / "job.json").write_text(json.dumps(job), encoding="utf-8")
            os.rename(staging, ready)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    # ------------------------------------------------------------------------------- reading
    def status(self, job_id: UUID) -> Literal["missing", "queued", "running", "finished"]:
        """Where the job stands. The runner moves it from in/ to work/ to out/, so the places are
        looked at in that order and a job between two looks is still found."""
        name = str(job_id)
        for folder, state in (("in", "queued"), ("work", "running"), ("out", "finished")):
            if (self._root / folder / name).is_dir():
                return state  # type: ignore[return-value]
        return "missing"

    def result(self, job_id: UUID, kind: Kind) -> JobResult:
        """The finished job's result. A failure stays a failure, and so does a result that
        breaks the interface: neither is ever shown as "no bleed"."""
        try:
            said = json.loads(_read(self._root / "out" / str(job_id) / "result.json",
                                    MAX_RESULT_BYTES))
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
        overlay = said.get("segSeriesInstanceUid")
        return JobResult(
            succeeded=done,
            failure_reason=None if done else FAILURES.get(str(said.get("error")), FAILED),
            model_name=MODEL_NAMES.get(str(model)), model_version=_text(said, "modelVersion", 40),
            license=_text(said, "licence", 60), volumes=volumes,
            runtime_seconds=_seconds(said.get("runtimeSeconds")),
            overlay_series_uid=overlay if done and isinstance(overlay, str) and len(overlay) <= 64
            and _UID.match(overlay) else None)

    def overlay(self, job_id: UUID) -> bytes | None:
        """The DICOM segmentation for the viewer, when the runner made one."""
        try:
            return _read(self._root / "out" / str(job_id) / "seg.dcm", MAX_OVERLAY_BYTES)
        except FileNotFoundError:
            return None

    def clear(self, job_id: UUID) -> None:
        """Removes a finished job once its result is stored."""
        shutil.rmtree(self._root / "out" / str(job_id), ignore_errors=True)


def _read(path: Path, limit: int) -> bytes:
    """A regular file of at most ``limit`` bytes, never through a link."""
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(handle, "rb") as f:
        about = os.fstat(f.fileno())
        if not stat.S_ISREG(about.st_mode) or about.st_size > limit:
            raise BadResult(f"{path.name} is not a file of a usable size")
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
