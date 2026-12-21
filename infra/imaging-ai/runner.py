"""shri-imaging-ai: the stroke CT job runner (D133, research use only).

The container has no network. It shares one volume with the API, mounted at /jobs:

    /jobs/in/<jobId>/job.json      {"jobId": "<the same UUID>", "model": "cerebral_bleed" | "blast_ct"
                                    | "perfusion", optional "scanIntervalSeconds" for perfusion,
                                    optional "crop": false for cerebral_bleed}
    /jobs/in/<jobId>/series/       the head CT series, one DICOM file per slice (for perfusion: the
                                   CT perfusion series, every slice at every time point)
    /jobs/ready.json               {"models": [...]}: what this runner can run, written at start
                                   (perfusion only where it's enabled) and removed at stop
    /jobs/out/<jobId>/result.json  written last; its presence means the job is finished
    /jobs/out/<jobId>/mask.nii.gz  the bleed mask (bleed labels only, 0/1), when status is "done";
                                   for perfusion, 1 = core and 2 = at risk outside the core
    /jobs/out/<jobId>/seg.dcm      the same mask as a DICOM Segmentation of the input series, when
                                   status is "done" and a bleed was found; result.json names its
                                   segSeriesInstanceUid (the API stores it in Orthanc)

The API writes a job under a hidden name (`/jobs/in/.<jobId>`) and renames it when complete, so
the runner never sees half a job. The runner takes one job at a time: it moves the job to
/jobs/work, runs the model in a child process with a time limit, publishes the result under a
hidden name and renames it into /jobs/out, then deletes the job's images. `status` is one of
done, failed, timeout, rejected or interrupted (the runner stopped mid-job). A result is published
once: a job ID already in /jobs/out keeps its first result, and a broken job never stops the queue.

**"crop": false** (cerebral_bleed only) skips TotalSegmentator's first step, which finds the brain
and crops to it. That step expects a skull, so on skull-stripped public cases it cuts part of the
bleed off; without it the run is about four times slower, so it's for the results computed ahead
of time (D133 rule 5, "Precomputed"). result.json records "crop" for every cerebral_bleed job.

Perfusion runs PyPeT (CT perfusion maps) under the D75 exception: only on a demo server, where the
deploy kit sets IMAGING_AI_RESEARCH_DEMO=true; anywhere else a perfusion job is rejected unrun.

Nothing about a job's content is logged: only its ID, model, status and runtime. The model's own
output is discarded, and failures are reported as fixed codes, never as exception text.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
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
MEASURE_KEYS: dict[str, tuple[type, ...]] = {"volumeMl": (int, float), "coreVolumeMl": (int, float),
                                              "atRiskVolumeMl": (int, float), "studyInstanceUid": (str,),
                                              "seriesInstanceUid": (str,), "segSeriesInstanceUid": (str,)}
# The volumes each model must report (#647): the bleed models one, perfusion two.
REQUIRED_VOLUMES = {"cerebral_bleed": ("volumeMl",), "blast_ct": ("volumeMl",),
                    "perfusion": ("coreVolumeMl", "atRiskVolumeMl")}
# Perfusion (PyPeT on the CT perfusion maps): at risk where Tmax > 6 s; core where, inside that
# region, CBF is below 30% of the median CBF of the normally perfused brain (Tmax <= 6 s).
TMAX_AT_RISK_S = 6.0
CORE_RELATIVE_CBF = 0.30
# PyPeT's own size limits (load_and_preprocess.downsample_image); the series is reduced to them
# while it is read, so a large perfusion study fits in memory.
PERFUSION_LIMITS = {"t": 100, "z": 25, "y": 250, "x": 250}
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


def child_command(model: str, work: Path, crop: bool = True) -> list[str]:
    """The model runs in its own process, so a time-out or a crash frees all its memory."""
    return [sys.executable, "-I", str(Path(__file__).resolve()), "--segment", model, str(work),
            *(() if crop else ("--no-crop",))]


# ---------------------------------------------------------------------------- the job loop


def next_job(root: Path) -> str | None:
    inbox = root / "in"
    ready = [p for p in inbox.iterdir() if p.is_dir() and JOB_ID.match(p.name)] if inbox.is_dir() else []
    return min(ready, key=lambda p: p.stat().st_mtime).name if ready else None


def research_demo() -> bool:
    return os.environ.get("IMAGING_AI_RESEARCH_DEMO", "false") == "true"


def load_job(work: Path, job_id: str) -> dict[str, Any] | None:
    """job.json, or None when it is missing, too big, malformed or doesn't match its folder."""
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
    interval = job.get("scanIntervalSeconds")
    if interval is not None and (isinstance(interval, bool) or not isinstance(interval, (int, float))
                                 or not 0.2 <= interval <= 10.0):
        return None
    crop = job.get("crop")
    if crop is not None and (not isinstance(crop, bool) or job["model"] != "cerebral_bleed"):
        return None
    return job


def read_job(work: Path, job_id: str) -> str | None:
    """The job's model, or None when job.json is missing, too big or doesn't match its folder."""
    job = load_job(work, job_id)
    return None if job is None else str(job["model"])


def read_measure(path: Path, model: str = "cerebral_bleed") -> dict[str, Any] | None:
    """The child's measurements, or None when measure.json is missing, too big or malformed."""
    try:
        if path.stat().st_size > MAX_JOB_FILE:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for key in REQUIRED_VOLUMES[model]:
        volume = data.get(key)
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
    job = load_job(work, job_id)
    model = None if job is None else str(job["model"])
    crop = job is None or job.get("crop") is not False
    result: dict[str, Any] = {"jobId": job_id, **provenance(model)}
    if model == "cerebral_bleed":
        result["crop"] = crop
    files: dict[str, Path] = {}
    if model is None:
        result["status"], result["error"] = "rejected", "bad-job"
    elif model == "perfusion" and not research_demo():
        result["status"], result["error"] = "rejected", "perfusion-not-enabled"
    else:
        try:
            done = subprocess.run(child_command(model, work, crop), timeout=timeout_seconds(),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, check=False)
            output = work / "output"
            measure = read_measure(output / "measure.json", model) if done.returncode == 0 else None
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


def runnable_models() -> list[str]:
    """The models this runner runs here: perfusion only where it's enabled (D75 exception)."""
    return sorted(m for m in MODELS if m != "perfusion" or research_demo())


def write_ready(root: Path) -> None:
    """/jobs/ready.json, so the API answers 503 for a model the runner can't run here."""
    hidden = root / ".ready.json"
    hidden.write_text(json.dumps({"models": runnable_models()}), encoding="utf-8")
    os.replace(hidden, root / "ready.json")


def stop(root: Path) -> None:
    """At stop (SIGTERM from docker stop) the API stops sending jobs: ready.json goes first."""
    (root / "ready.json").unlink(missing_ok=True)
    raise SystemExit(0)


def serve() -> None:
    root = jobs_root()
    for name in ("in", "work", "out"):
        (root / name).mkdir(exist_ok=True)
    recover(root)
    signal.signal(signal.SIGTERM, lambda *_: stop(root))
    write_ready(root)
    log.info("ready; models=%s", ",".join(runnable_models()))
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


def without_crop(api: Any) -> None:
    """TotalSegmentator's cerebral_bleed task crops to the brain first (its task config's "crop");
    with "crop": false the config is read without it, so the whole image is outlined."""
    read_config = api.get_task_config

    def no_crop(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {**read_config(*args, **kwargs), "crop": None}

    api.get_task_config = no_crop


#: BLAST-CT's patches per batch on a CPU. It sets 32 itself (5.1 GB, near the 6 GB limit); 4 gives
#: the same outline in 1.2 GB in the same time (Vimal's run on #642).
BLAST_CT_CPU_BATCH = 4


def smaller_batches(tool: Any, batch: int = BLAST_CT_CPU_BATCH) -> None:
    """console_tool() overrides its config's batch size on a CPU, so the loader is wrapped."""
    make_loader = tool.get_test_loader

    def loader(config: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        config["test"]["batch_size"] = batch
        return make_loader(config, *args, **kwargs)

    tool.get_test_loader = loader


def segment(model: str, work: Path, crop: bool = True) -> None:
    if model == "perfusion":
        perfusion(work)
        return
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
        import totalsegmentator.python_api as api  # noqa: PLC0415

        if not crop:
            without_crop(api)
        api.totalsegmentator(str(series), str(mask), ml=True, task="cerebral_bleed", device="cpu",
                         quiet=True, nr_thr_resamp=1, nr_thr_saving=1)
    else:
        import dicom2nifti  # noqa: PLC0415
        import blast_ct.console_tool as tool  # noqa: PLC0415

        smaller_batches(tool)

        image = out / "input.nii.gz"
        dicom2nifti.dicom_series_to_nifti(str(series), str(image), reorient_nifti=True)
        sys.argv = ["blast-ct", "--input", str(image), "--output", str(mask), "--device", "cpu"]
        tool.console_tool()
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
    """Writes the bleed as an on/off DICOM Segmentation (8-bit, 0 or 255) of the input series;
    returns its series UID. FRACTIONAL of type OCCUPANCY, not BINARY: the image store can't send
    single frames of a 1-bit segmentation whose frames don't start on a byte, and the viewer loads
    segmentations frame by frame (D132). Viewers read 0/255 occupancy as an ordinary outline."""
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
        pixel_array=mask_frames(sources, bleed, affine).astype(numpy.float32),
        segmentation_type=highdicom.seg.SegmentationTypeValues.FRACTIONAL,
        fractional_type=highdicom.seg.SegmentationFractionalTypeValues.OCCUPANCY,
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



# ---------------------------------------------------------------------------- perfusion (child)


def pick(size: int, limit: int) -> Any:
    """PyPeT's index choice: evenly spaced indices when a dimension is over its limit."""
    import numpy  # noqa: PLC0415

    return numpy.arange(size) if size <= limit else numpy.linspace(0, size - 1, limit, dtype=int)


def spatial_size(x_size: int, y_size: int) -> tuple[int, int]:
    """PyPeT's in-plane limit, keeping the aspect ratio."""
    if x_size <= PERFUSION_LIMITS["x"] and y_size <= PERFUSION_LIMITS["y"]:
        return x_size, y_size
    scale = min(PERFUSION_LIMITS["x"] / x_size, PERFUSION_LIMITS["y"] / y_size)
    return int(x_size * scale), int(y_size * scale)


def acquisition_seconds(d: Any) -> float | None:
    raw = str(d.get("AcquisitionTime", "") or d.get("ContentTime", "")).strip()
    if len(raw) < 6 or not raw[:6].isdigit():
        return None
    return int(raw[:2]) * 3600 + int(raw[2:4]) * 60 + float(raw[4:] or 0)


def read_perfusion_series(series: Path, interval: float | None) -> tuple[Any, tuple[float, ...], float, Any]:
    """The CT perfusion series as a (t, z, y, x) float32 array in HU, reduced to PyPeT's limits
    while it is read; with the reduced voxel spacing (x, y, z) in mm, the time between frames and
    the first slice's header. Each slice position must have every time point."""
    import numpy  # noqa: PLC0415
    import pydicom

    headers = [(p, pydicom.dcmread(p, stop_before_pixels=True)) for p in sorted(series.iterdir()) if p.is_file()]
    headers = [(p, d) for p, d in headers if "ImagePositionPatient" in d and "ImageOrientationPatient" in d]
    if not headers:
        raise ValueError("no-slices")
    orient = numpy.array(headers[0][1].ImageOrientationPatient, dtype=float)
    normal = numpy.cross(orient[:3], orient[3:])
    by_position: dict[float, list[tuple[Any, Any]]] = {}
    for p, d in headers:
        z = round(float(numpy.dot(normal, numpy.array(d.ImagePositionPatient, dtype=float))), 2)
        by_position.setdefault(z, []).append((p, d))
    positions = sorted(by_position)
    frames = {len(v) for v in by_position.values()}
    if len(frames) != 1 or min(frames) < 10:
        raise ValueError("not-a-perfusion-series")
    n_t = frames.pop()

    def order(item: tuple[Any, Any]) -> tuple[float, int]:
        d = item[1]
        t = d.get("TemporalPositionIdentifier")
        return (float(t) if t is not None else (acquisition_seconds(d) or 0.0), int(d.get("InstanceNumber", 0)))

    for z in positions:
        by_position[z].sort(key=order)
    if interval is None:
        times = [acquisition_seconds(d) for _, d in by_position[positions[0]]]
        if any(t is None for t in times):
            raise ValueError("no-scan-interval")
        steps = numpy.diff(numpy.array(times, dtype=float))
        interval = float(numpy.median(steps)) if len(steps) else 0.0
        if not 0.2 <= interval <= 10.0:
            raise ValueError("no-scan-interval")
    first = headers[0][1]
    rows, cols = int(first.Rows), int(first.Columns)
    new_x, new_y = spatial_size(cols, rows)
    t_idx, z_idx = pick(n_t, PERFUSION_LIMITS["t"]), pick(len(positions), PERFUSION_LIMITS["z"])
    y_idx, x_idx = pick(rows, new_y), pick(cols, new_x)
    volume = numpy.zeros((len(t_idx), len(z_idx), len(y_idx), len(x_idx)), dtype=numpy.float32)
    for zi, z in enumerate(z_idx):
        for ti, t in enumerate(t_idx):
            d = pydicom.dcmread(by_position[positions[z]][t][0])
            pixels = d.pixel_array.astype(numpy.float32) * float(d.get("RescaleSlope", 1)) + float(d.get("RescaleIntercept", 0))
            volume[ti, zi] = pixels[numpy.ix_(y_idx, x_idx)]
    d_row, d_col = (float(v) for v in first.PixelSpacing)
    gap = (positions[-1] - positions[0]) / (len(positions) - 1) if len(positions) > 1 else float(first.get("SliceThickness", 1))

    def step(spacing: float, size: int, kept: int) -> float:
        return spacing * (size - 1) / (kept - 1) if kept > 1 else spacing

    spacing = (step(d_col, cols, len(x_idx)), step(d_row, rows, len(y_idx)), step(abs(gap), len(positions), len(z_idx)))
    t_step = interval * (n_t - 1) / (len(t_idx) - 1) if len(t_idx) > 1 else interval
    return volume, spacing, t_step, first


def perfusion_volumes(cbf: Any, tmax: Any, mask: Any, voxel_ml: float) -> tuple[Any, float, float]:
    """The label map (1 core, 2 at risk outside the core) and the two volumes in mL."""
    import numpy  # noqa: PLC0415

    brain = (mask > 0) & (cbf >= 0) & (tmax >= 0) & numpy.isfinite(cbf) & numpy.isfinite(tmax)
    at_risk = brain & (tmax > TMAX_AT_RISK_S)
    normal = brain & ~at_risk
    if int(normal.sum()) < 100:
        raise ValueError("no-normal-tissue")
    core = at_risk & (cbf < CORE_RELATIVE_CBF * float(numpy.median(cbf[normal])))
    labels = numpy.where(core, 1, numpy.where(at_risk, 2, 0)).astype(numpy.uint8)
    return labels, round(float(core.sum()) * voxel_ml, 2), round(float(at_risk.sum()) * voxel_ml, 2)


def load_pypet(interval: float) -> dict[str, Any]:
    """PyPeT's processing modules, with its settings module replaced by ours (CT perfusion, no plots)."""
    import types  # noqa: PLC0415

    settings = types.ModuleType("config")
    settings.__dict__.update(DATASET_PATH="", IMAGE_TYPE="ctp", SCAN_INTERVAL=interval, ECHO_TIME=0.03,
                             DEBUG=False, GENERATE_PERFUSION_MAPS=True, SHOW_COMPARISONS=False,
                             CALCULATE_METRICS=False, PROJECTION="max")
    sys.modules["config"] = settings
    sys.path.insert(0, os.environ.get("PYPET_DIR", "/opt/weights/pypet"))
    from utils import determine_aif, generate_mask, generate_perfusion_maps, load_and_preprocess  # noqa: PLC0415

    load_and_preprocess.SCAN_INTERVAL = interval
    return {"load": load_and_preprocess.load_and_preprocess_raw_perf, "mask": generate_mask.generate_mask_ctp,
            "ctc": generate_perfusion_maps.extract_ctc, "ttp": generate_perfusion_maps.generate_ttp,
            "aif": determine_aif.determine_aif, "maps": generate_perfusion_maps.generate_perfusion_maps}


def perfusion(work: Path) -> None:
    import SimpleITK as sitk  # noqa: PLC0415
    import numpy

    job = json.loads((work / "job.json").read_text(encoding="utf-8"))
    series, out = work / "series", work / "output"
    out.mkdir()
    volume, spacing, interval, header = read_perfusion_series(series, job.get("scanIntervalSeconds"))
    ctp = out / "ctp.nii.gz"
    image = sitk.GetImageFromArray(volume)
    image.SetSpacing((*spacing, interval))
    sitk.WriteImage(image, str(ctp))
    del volume, image
    pypet = load_pypet(interval)
    frames, time_index = pypet["load"](str(ctp))
    mask, _ = pypet["mask"](frames[0], str(ctp))
    ctc, s0_index, _ = pypet["ctc"](frames, mask)
    ttp = pypet["ttp"](ctc, time_index, s0_index, mask)
    aif, _ = pypet["aif"](ctc, time_index, mask, ttp)
    if aif is None:
        raise ValueError("no-arterial-input")
    _mtt, _cbv, cbf, tmax = pypet["maps"](ctc, time_index, mask, aif)
    labels, core_ml, at_risk_ml = perfusion_volumes(numpy.asarray(cbf), numpy.asarray(tmax), numpy.asarray(mask),
                                                    float(numpy.prod(spacing)) / 1000.0)
    seg = sitk.GetImageFromArray(labels)
    seg.SetSpacing(spacing)
    sitk.WriteImage(seg, str(out / "mask.nii.gz"))
    ctp.unlink(missing_ok=True)
    (out / "brain_mask.nii.gz").unlink(missing_ok=True)
    measure = {"coreVolumeMl": core_ml, "atRiskVolumeMl": at_risk_ml,
               "studyInstanceUid": str(header.get("StudyInstanceUID", "")),
               "seriesInstanceUid": str(header.get("SeriesInstanceUID", ""))}
    (out / "measure.json").write_text(json.dumps(measure), encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if len(sys.argv) in (4, 5) and sys.argv[1] == "--segment" and sys.argv[2] in MODELS \
            and sys.argv[4:] in ([], ["--no-crop"]):
        segment(sys.argv[2], Path(sys.argv[3]), crop=sys.argv[4:] != ["--no-crop"])
    elif len(sys.argv) == 1:
        serve()
    else:
        raise SystemExit("usage: runner.py  |  runner.py --segment <model> <work-dir> [--no-crop]")
