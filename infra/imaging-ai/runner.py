"""shri-imaging-ai: the stroke CT job runner (D133, research use only).

The container has no network. It shares one volume with the API, mounted at /jobs:

    /jobs/in/<jobId>/job.json      {"jobId": "<the same UUID>", "model": "cerebral_bleed" | "blast_ct"}
    /jobs/in/<jobId>/series/       the head CT series, one DICOM file per slice
    /jobs/out/<jobId>/result.json  written last; its presence means the job is finished
    /jobs/out/<jobId>/mask.nii.gz  the bleed mask (bleed labels only, 0/1), when status is "done"
    /jobs/out/<jobId>/seg.dcm      the same mask as a DICOM Segmentation of the input series, when
                                   status is "done" and a bleed was found; result.json names its
                                   segSeriesInstanceUid (the API stores it in Orthanc)

The API writes a job under a hidden name (`/jobs/in/.<jobId>`) and renames it when complete, so
the runner never sees half a job. The runner takes one job at a time: it moves the job to
/jobs/work, runs the model in a child process with a time limit, publishes the result under a
hidden name and renames it into /jobs/out, then deletes the job's images. `status` is one of
done, failed, timeout, rejected or interrupted (the runner stopped mid-job). A result is published
once: a job ID already in /jobs/out keeps its first result, and a broken job never stops the queue.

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
# What the model's child process may report, with its type; anything else in measure.json is dropped.
MEASURE_KEYS: dict[str, tuple[type, ...]] = {"volumeMl": (int, float), "studyInstanceUid": (str,),
                                              "seriesInstanceUid": (str,), "segSeriesInstanceUid": (str,)}
OUTPUT_FILES = ("mask.nii.gz", "seg.dcm")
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


def read_measure(path: Path) -> dict[str, Any] | None:
    """The child's measurements, or None when measure.json is missing, too big or malformed."""
    try:
        if path.stat().st_size > MAX_JOB_FILE:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    volume = data.get("volumeMl")
    if isinstance(volume, bool) or not isinstance(volume, (int, float)) or volume < 0:
        return None
    return {k: v for k, v in data.items() if k in MEASURE_KEYS and not isinstance(v, bool)
            and isinstance(v, MEASURE_KEYS[k])}


def publish(root: Path, job_id: str, result: dict[str, Any], files: dict[str, Path]) -> bool:
    """Publishes the result once; False when this job ID already has one (it is kept as it is)."""
    out = root / "out"
    out.mkdir(exist_ok=True)
    if (out / job_id).exists():
        return False
    staging = out / f".{job_id}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    for name, path in files.items():
        shutil.copyfile(path, staging / name)
    (staging / "result.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    os.rename(staging, out / job_id)
    return True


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
    files: dict[str, Path] = {}
    if model is None:
        result["status"], result["error"] = "rejected", "bad-job"
    else:
        try:
            done = subprocess.run(child_command(model, work), timeout=timeout_seconds(),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, check=False)
            output = work / "output"
            measure = read_measure(output / "measure.json") if done.returncode == 0 else None
            if measure is not None and (output / "mask.nii.gz").is_file():
                result.update(measure)
                result["status"] = "done"
                files = {name: output / name for name in OUTPUT_FILES if (output / name).is_file()}
                if "seg.dcm" not in files:
                    result.pop("segSeriesInstanceUid", None)
            else:
                result["status"], result["error"] = "failed", "model-failed"
        except subprocess.TimeoutExpired:
            result["status"], result["error"] = "timeout", "over-time-limit"
    result["runtimeSeconds"] = round(time.monotonic() - started, 1)
    publish(root, job_id, result, files)
    shutil.rmtree(work, ignore_errors=True)
    log.info("job=%s model=%s status=%s seconds=%s", job_id, model or "-", result["status"],
             result["runtimeSeconds"])
    return str(result["status"])


def recover(root: Path) -> None:
    """A job left in work/ when the runner stopped is reported, never run twice. One already
    published before the stop keeps its result; only its work folder is removed."""
    work_dir = root / "work"
    if not work_dir.is_dir():
        return
    for work in work_dir.iterdir():
        if JOB_ID.match(work.name):
            model = read_job(work, work.name)
            publish(root, work.name, {"jobId": work.name, **provenance(model), "status": "interrupted",
                                      "error": "runner-restarted"}, {})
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
            try:
                run_one(root, job_id)
            except Exception:  # noqa: BLE001  (one broken job never stops the queue; no exception text)
                log.error("job=%s status=error", job_id)
                recover(root)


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
    raw = nibabel.load(str(mask))
    bleed = numpy.isin(numpy.asarray(raw.dataobj), BLEED_LABELS[model])
    voxel_mm3 = float(numpy.prod(raw.header.get_zooms()[:3]))
    # The published mask is the bleed only (0/1), so it always matches volumeMl: BLAST-CT's
    # oedema label (3) is never outlined as bleed.
    nibabel.save(nibabel.Nifti1Image(bleed.astype(numpy.uint8), raw.affine), str(mask))
    first = next(p for p in sorted(series.iterdir()) if p.is_file())
    header = pydicom.dcmread(first, stop_before_pixels=True)
    measure: dict[str, Any] = {
        "volumeMl": round(float(bleed.sum()) * voxel_mm3 / 1000.0, 2),
        "studyInstanceUid": str(header.get("StudyInstanceUID", "")),
        "seriesInstanceUid": str(header.get("SeriesInstanceUID", "")),
    }
    if bleed.any():
        measure["segSeriesInstanceUid"] = write_seg(series, bleed, raw.affine, model, out / "seg.dcm")
    (out / "measure.json").write_text(json.dumps(measure), encoding="utf-8")


def mask_frames(sources: list[Any], bleed: Any, affine: Any) -> Any:
    """The NIfTI mask resampled (nearest voxel) onto each DICOM slice, in the order of ``sources``.

    DICOM positions are LPS; the NIfTI affine maps voxels to RAS. A pixel at row j and column i of
    a slice lies at IPP + X * dCol * i + Y * dRow * j (X, Y: ImageOrientationPatient)."""
    import numpy  # noqa: PLC0415

    to_voxel = numpy.linalg.inv(numpy.asarray(affine, dtype=float))
    rows, cols = int(sources[0].Rows), int(sources[0].Columns)
    j, i = numpy.mgrid[0:rows, 0:cols]
    frames = numpy.zeros((len(sources), rows, cols), dtype=bool)
    shape = numpy.array(bleed.shape[:3])
    for k, d in enumerate(sources):
        orient = numpy.array(d.ImageOrientationPatient, dtype=float)
        d_row, d_col = (float(v) for v in d.PixelSpacing)
        lps = (numpy.array(d.ImagePositionPatient, dtype=float)
               + orient[:3] * (i[..., None] * d_col) + orient[3:] * (j[..., None] * d_row))
        ijk = numpy.rint((lps * (-1.0, -1.0, 1.0)) @ to_voxel[:3, :3].T + to_voxel[:3, 3]).astype(int)
        inside = numpy.all((ijk >= 0) & (ijk < shape), axis=-1)
        frames[k][inside] = bleed[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
    return frames


def write_seg(series: Path, bleed: Any, affine: Any, model: str, path: Path) -> str:
    """Writes the bleed as a binary DICOM Segmentation of the input series; returns its series UID."""
    import highdicom  # noqa: PLC0415
    import numpy
    import pydicom
    from pydicom.sr.codedict import codes  # noqa: PLC0415

    sources = [pydicom.dcmread(p) for p in sorted(series.iterdir()) if p.is_file()]
    sources = [d for d in sources if "ImagePositionPatient" in d and "ImageOrientationPatient" in d]
    orient = numpy.array(sources[0].ImageOrientationPatient, dtype=float)
    normal = numpy.cross(orient[:3], orient[3:])
    sources.sort(key=lambda d: float(numpy.dot(normal, numpy.array(d.ImagePositionPatient, dtype=float))))
    meta = MODELS[model]
    seg = highdicom.seg.Segmentation(
        source_images=sources,
        pixel_array=mask_frames(sources, bleed, affine),
        segmentation_type=highdicom.seg.SegmentationTypeValues.BINARY,
        segment_descriptions=[highdicom.seg.SegmentDescription(
            segment_number=1,
            segment_label="Intracranial bleed (research use only)",
            segmented_property_category=codes.SCT.MorphologicallyAbnormalStructure,
            segmented_property_type=codes.SCT.Hemorrhage,
            algorithm_type=highdicom.seg.SegmentAlgorithmTypeValues.AUTOMATIC,
            algorithm_identification=highdicom.AlgorithmIdentificationSequence(
                name=meta["package"], version=meta["version"],
                family=codes.cid7162.ArtificialIntelligence),
        )],
        series_instance_uid=highdicom.UID(),
        series_number=9901,
        sop_instance_uid=highdicom.UID(),
        instance_number=1,
        manufacturer="Shri Health (research use only)",
        manufacturer_model_name="shri-imaging-ai",
        software_versions=f"{meta['package']} {meta['version']}",
        device_serial_number="shri-imaging-ai",
        series_description="Stroke CT AI, bleed (research use only)",
    )
    seg.save_as(str(path))
    return str(seg.SeriesInstanceUID)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if len(sys.argv) == 4 and sys.argv[1] == "--segment" and sys.argv[2] in MODELS:
        segment(sys.argv[2], Path(sys.argv[3]))
    elif len(sys.argv) == 1:
        serve()
    else:
        raise SystemExit("usage: runner.py  |  runner.py --segment <model> <work-dir>")
