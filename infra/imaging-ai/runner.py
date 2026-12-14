"""shri-imaging-ai: the stroke CT job runner (D133, research use only).

The container has no network. It shares one volume with the API, mounted at /jobs:

    /jobs/in/<jobId>/job.json      {"jobId": "<the same UUID>", "model": "cerebral_bleed" | "blast_ct"}
    /jobs/in/<jobId>/series/       the head CT series, one DICOM file per slice
    /jobs/out/<jobId>/result.json  written last; its presence means the job is finished
    /jobs/out/<jobId>/mask.nii.gz  the bleed mask, when status is "done"

The API writes a job under a hidden name (`/jobs/in/.<jobId>`) and renames it when complete, so
the runner never sees half a job. The runner takes one job at a time: it moves the job to
/jobs/work, runs the model in a child process with a time limit, publishes the result under a
hidden name and renames it into /jobs/out, then deletes the job's images. `status` is one of
done, failed, timeout, rejected or interrupted (the runner stopped mid-job).

Nothing about a job's content is logged: only its ID, model, status and runtime. The model's own
output is discarded, and failures are reported as fixed codes, never as exception text.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MODELS: dict[str, dict[str, str]] = json.loads((HERE / "weights.json").read_text(encoding="utf-8"))["models"]
JOB_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_JOB_FILE = 4096
POLL_SECONDS = 2.0
# Labels that count as bleed: TotalSegmentator cerebral_bleed has one (intracranial haemorrhage);
# BLAST-CT has 1 intraparenchymal, 2 extra-axial, 3 perilesional oedema (not bleed), 4 intraventricular.
BLEED_LABELS = {"cerebral_bleed": (1,), "blast_ct": (1, 2, 4)}

log = logging.getLogger("imaging-ai")


def jobs_root() -> Path:
    return Path(os.environ.get("IMAGING_AI_JOBS_DIR", "/jobs"))


def timeout_seconds() -> int:
    return int(os.environ.get("IMAGING_AI_TIMEOUT_S", "600"))


def child_command(model: str, work: Path) -> list[str]:
    """The model runs in its own process, so a time-out or a crash frees all its memory."""
    return [sys.executable, "-I", str(Path(__file__).resolve()), "--segment", model, str(work)]


# ---------------------------------------------------------------------------- the job loop


def next_job(root: Path) -> str | None:
    inbox = root / "in"
    ready = [p for p in inbox.iterdir() if p.is_dir() and JOB_ID.match(p.name)] if inbox.is_dir() else []
    return min(ready, key=lambda p: p.stat().st_mtime).name if ready else None


def read_job(work: Path, job_id: str) -> str | None:
    """The job's model, or None when job.json is missing, too big or doesn't match its folder."""
    path = work / "job.json"
    try:
        if path.stat().st_size > MAX_JOB_FILE:
            return None
        job = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(job, dict) or job.get("jobId") != job_id or job.get("model") not in MODELS:
        return None
    if not (work / "series").is_dir():
        return None
    return str(job["model"])


def publish(root: Path, job_id: str, result: dict[str, Any], mask: Path | None) -> None:
    out = root / "out"
    out.mkdir(exist_ok=True)
    staging = out / f".{job_id}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    if mask is not None:
        shutil.copyfile(mask, staging / "mask.nii.gz")
    (staging / "result.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    os.rename(staging, out / job_id)


def provenance(model: str | None) -> dict[str, Any]:
    if model is None:
        return {}
    meta = MODELS[model]
    return {"model": model, "package": meta["package"], "modelVersion": meta["version"],
            "weights": meta["weights"], "licence": meta["licence"], "researchUseOnly": True}


def run_one(root: Path, job_id: str) -> str:
    work_dir = root / "work"
    work_dir.mkdir(exist_ok=True)
    work = work_dir / job_id
    try:
        os.rename(root / "in" / job_id, work)
    except OSError:
        return "gone"
    started = time.monotonic()
    model = read_job(work, job_id)
    result: dict[str, Any] = {"jobId": job_id, **provenance(model)}
    mask = None
    if model is None:
        result["status"], result["error"] = "rejected", "bad-job"
    else:
        try:
            done = subprocess.run(child_command(model, work), timeout=timeout_seconds(),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, check=False)
            measure = work / "output" / "measure.json"
            if done.returncode == 0 and measure.is_file() and (work / "output" / "mask.nii.gz").is_file():
                result.update(json.loads(measure.read_text(encoding="utf-8")))
                result["status"] = "done"
                mask = work / "output" / "mask.nii.gz"
            else:
                result["status"], result["error"] = "failed", "model-failed"
        except subprocess.TimeoutExpired:
            result["status"], result["error"] = "timeout", "over-time-limit"
    result["runtimeSeconds"] = round(time.monotonic() - started, 1)
    publish(root, job_id, result, mask)
    shutil.rmtree(work, ignore_errors=True)
    log.info("job=%s model=%s status=%s seconds=%s", job_id, model or "-", result["status"],
             result["runtimeSeconds"])
    return str(result["status"])


def recover(root: Path) -> None:
    """A job left in work/ when the runner stopped is reported, never run twice."""
    work_dir = root / "work"
    if not work_dir.is_dir():
        return
    for work in work_dir.iterdir():
        if JOB_ID.match(work.name):
            model = read_job(work, work.name)
            publish(root, work.name, {"jobId": work.name, **provenance(model), "status": "interrupted",
                                      "error": "runner-restarted"}, None)
        shutil.rmtree(work, ignore_errors=True)


def serve() -> None:
    root = jobs_root()
    for name in ("in", "work", "out"):
        (root / name).mkdir(exist_ok=True)
    recover(root)
    log.info("ready; models=%s", ",".join(sorted(MODELS)))
    while True:
        job_id = next_job(root)
        if job_id is None:
            time.sleep(POLL_SECONDS)
        else:
            run_one(root, job_id)


# ---------------------------------------------------------------------------- the model (child)


def segment(model: str, work: Path) -> None:
    import nibabel  # noqa: PLC0415  (heavy imports only in the child)
    import numpy
    import pydicom

    home = Path(os.environ.get("TOTALSEG_HOME_DIR", "/tmp/totalseg"))
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps(
        {"totalseg_id": "shri-imaging-ai", "send_usage_stats": False, "prediction_counter": 0}))
    series, out = work / "series", work / "output"
    out.mkdir()
    mask = out / "mask.nii.gz"
    if model == "cerebral_bleed":
        from totalsegmentator.python_api import totalsegmentator  # noqa: PLC0415

        totalsegmentator(str(series), str(mask), ml=True, task="cerebral_bleed", device="cpu",
                         quiet=True, nr_thr_resamp=1, nr_thr_saving=1)
    else:
        import dicom2nifti  # noqa: PLC0415
        from blast_ct.console_tool import console_tool  # noqa: PLC0415

        image = out / "input.nii.gz"
        dicom2nifti.dicom_series_to_nifti(str(series), str(image), reorient_nifti=True)
        sys.argv = ["blast-ct", "--input", str(image), "--output", str(mask), "--device", "cpu"]
        console_tool()
        image.unlink(missing_ok=True)
    seg = nibabel.load(str(mask))
    labels = numpy.asarray(seg.dataobj)
    voxel_mm3 = float(numpy.prod(seg.header.get_zooms()[:3]))
    first = next(p for p in sorted(series.iterdir()) if p.is_file())
    header = pydicom.dcmread(first, stop_before_pixels=True)
    measure = {
        "volumeMl": round(float(numpy.isin(labels, BLEED_LABELS[model]).sum()) * voxel_mm3 / 1000.0, 2),
        "studyInstanceUid": str(header.get("StudyInstanceUID", "")),
        "seriesInstanceUid": str(header.get("SeriesInstanceUID", "")),
    }
    (out / "measure.json").write_text(json.dumps(measure), encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if len(sys.argv) == 4 and sys.argv[1] == "--segment" and sys.argv[2] in MODELS:
        segment(sys.argv[2], Path(sys.argv[3]))
    elif len(sys.argv) == 1:
        serve()
    else:
        raise SystemExit("usage: runner.py  |  runner.py --segment <model> <work-dir>")
