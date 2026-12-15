"""shri-deepisles: DeepISLES's SEALS model on one MRI case, on CPU (D137, #635 W18).

RESEARCH USE ONLY, NOT FOR DIAGNOSIS. ISLES'22 is this model's own training data, so a result on
one of its cases is a demo, not validation.

    run_case.py --dwi dwi.nii.gz --adc adc.nii.gz --flair flair.nii.gz --out /out

Writes lesion_msk.nii.gz (0/1, in the DWI's space) and result.json (status, volume in mL,
provenance, runtime). SEALS reads DWI and ADC; FLAIR is checked and recorded, for the full
ensemble later. **It never writes an empty mask in place of a failure:** any error ends the run
with a non-zero exit code and status "failed", and an empty mask from a finished run is reported
as "done" with `needsReview`, never as "no lesion".

What upstream (ezequieldlrosa/DeepIsles at 7658b608) does in shell steps runs here in one process:
resample to 1 mm, nnU-Net v1 with the five folds, average, back to the DWI's grid. Changed from
upstream: sizes are not 8-bit (its issue 6), and a missing prediction is an error (its issue 5).
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import resource
import sys
import time
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

NOTICE = "Research use only, not for diagnosis."
TRAINING_DATA = "ISLES'22 is this model's own training data: a result on it is a demo, not validation."
MODEL_DIR = "nnUNet/3d_fullres/Task012_Ischemic_Stroke_TM_Fullset/nnUNetTrainerV2_DDP__nnUNetPlansv2.1"
CHECKPOINT = "model_final_checkpoint"
PROVENANCE = {
    "model": "deepisles-seals", "package": "DeepISLES (SEALS, nnU-Net v1)",
    "modelVersion": "7658b608fc0d890cf14448ff3e58c47ad5c761e7",
    "weights": "doi:10.5281/zenodo.14026715", "licence": "Apache-2.0", "researchUseOnly": True,
}


class Refused(Exception):
    """The case can't be run; the message is a fixed code, never file content."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_weights(root: Path, manifest: dict[str, dict[str, Any]]) -> None:
    for name, entry in manifest.items():
        path = root / name
        if not path.is_file() or sha256(path) != entry["sha256"]:
            raise Refused("weights-mismatch")


@contextlib.contextmanager
def one_job_at_a_time(lock: Path | None) -> Iterator[None]:
    """Waits for the host's imaging lock (D137: one imaging job at a time, CT and MRI together).
    The lock is a file both images mount; without one (a laptop) there is nothing to wait for."""
    if lock is None:
        yield
        return
    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def _prepare_imports(source: Path) -> None:
    """SEALS's vendored nnU-Net v1 on the path. medpy is used only to score training runs, so it is
    not installed; using it is an error rather than a silent wrong number."""
    sys.path.insert(0, str(source))

    def missing(*_: Any, **__: Any) -> None:
        raise RuntimeError("medpy is not part of this image")

    medpy, metric, binary = (types.ModuleType(n) for n in ("medpy", "medpy.metric", "medpy.metric.binary"))
    def attribute(name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)  # Python's own lookups (__file__, __path__)
        return missing

    for module in (metric, binary):
        module.__getattr__ = attribute  # type: ignore[method-assign]
    medpy.metric, metric.binary = metric, binary  # type: ignore[attr-defined]
    sys.modules.update({"medpy": medpy, "medpy.metric": metric, "medpy.metric.binary": binary})


def resample_dwi(dwi: Any) -> Any:
    """1 mm voxels, linear, as upstream's respacing_file, with a size that can't wrap (issue 6)."""
    import numpy as np
    import SimpleITK as sitk

    size = (np.array(dwi.GetSize()) * np.array(dwi.GetSpacing())).astype(int)
    r = sitk.ResampleImageFilter()
    r.SetReferenceImage(dwi)
    r.SetOutputSpacing((1.0, 1.0, 1.0))
    r.SetSize([int(v) for v in size])
    r.SetTransform(sitk.Transform(3, sitk.sitkIdentity))
    r.SetInterpolator(sitk.sitkLinear)
    return r.Execute(dwi)


def onto(image: Any, grid: Any) -> Any:
    import SimpleITK as sitk

    r = sitk.ResampleImageFilter()
    r.SetReferenceImage(grid)
    r.SetOutputPixelType(sitk.sitkFloat32)
    r.SetTransform(sitk.Transform(3, sitk.sitkIdentity))
    r.SetInterpolator(sitk.sitkLinear)
    return r.Execute(image)


def segment(dwi_path: Path, adc_path: Path, weights: Path, work: Path, *, mirror: bool, log: Any) -> Any:
    """The lesion probability on the DWI's grid: the mean of the five folds."""
    import numpy as np
    import SimpleITK as sitk
    import torch
    from nnunet.training.model_restore import restore_model

    dwi = sitk.ReadImage(str(dwi_path), sitk.sitkFloat32)
    adc = sitk.ReadImage(str(adc_path), sitk.sitkFloat32)
    if dwi.GetDimension() != 3 or adc.GetDimension() != 3:
        raise Refused("not-a-3d-image")
    iso = resample_dwi(dwi)
    files = [work / "case_0000.nii.gz", work / "case_0001.nii.gz"]
    sitk.WriteImage(iso, str(files[0]))
    sitk.WriteImage(onto(adc, iso), str(files[1]))

    folder = weights / MODEL_DIR
    trainer = restore_model(str(folder / "fold_0" / f"{CHECKPOINT}.model.pkl"), fp16=False)
    trainer.output_folder = trainer.output_folder_base = str(folder)
    trainer.update_fold(0)
    trainer.initialize(False)
    data, _, properties = trainer.preprocess_patient([str(f) for f in files])
    log(f"preprocessed {tuple(data.shape)}")
    axes = trainer.data_aug_params["mirror_axes"]
    total = None
    for fold in range(5):
        began = time.monotonic()
        # The file's SHA-256 was checked first; nnU-Net v1 checkpoints hold pickled objects.
        saved = torch.load(folder / f"fold_{fold}" / f"{CHECKPOINT}.model", map_location="cpu", weights_only=False)
        trainer.load_checkpoint_ram(saved, False)
        del saved
        soft = trainer.predict_preprocessed_data_return_seg_and_softmax(
            data, do_mirroring=mirror, mirror_axes=axes, use_sliding_window=True, step_size=0.5,
            use_gaussian=True, all_in_gpu=False, mixed_precision=False)[1]
        total = soft if total is None else total + soft
        log(f"fold {fold} {time.monotonic() - began:.0f} s")
    if total is None or not np.isfinite(total).all():
        raise Refused("no-prediction")
    # nnU-Net crops to the brain and may transpose; undo both, then go back to the DWI's grid.
    mean = (total / 5).transpose([0] + [a + 1 for a in trainer.transpose_backward])
    full = np.zeros(properties["original_size_of_raw_data"], dtype=np.float32)
    box = tuple(slice(*b) for b in properties["crop_bbox"])
    if mean.shape[1:] != tuple(s.stop - s.start for s in box):
        raise Refused("unexpected-shape")  # the plans resample nothing: the input is 1 mm already
    full[box] = mean[1]
    image = sitk.GetImageFromArray(full)
    image.CopyInformation(iso)
    return onto(image, dwi), dwi


def run(args: argparse.Namespace, manifest: dict[str, dict[str, Any]]) -> dict[str, Any]:
    import numpy as np
    import SimpleITK as sitk

    inputs = {"dwi": args.dwi, "adc": args.adc, "flair": args.flair}
    for path in inputs.values():
        if path is not None and not path.is_file():
            raise Refused("missing-input")
    check_weights(args.weights, manifest)
    _prepare_imports(args.source)
    probability, dwi = segment(args.dwi, args.adc, args.weights, args.work, mirror=not args.no_tta,
                               log=lambda m: print(m, file=sys.stderr, flush=True))
    mask = (sitk.GetArrayFromImage(probability) > 0.5).astype(np.uint8)
    out = sitk.GetImageFromArray(mask)
    out.CopyInformation(dwi)
    sitk.WriteImage(out, str(args.out / "lesion_msk.nii.gz"))
    volume = float(mask.sum()) * float(np.prod(dwi.GetSpacing())) / 1000.0
    return {"status": "done", "lesionVolumeMl": round(volume, 2), "needsReview": not mask.any(),
            "inputs": {k: sha256(v) for k, v in inputs.items() if v is not None},
            "mirroring": not args.no_tta}


def main() -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=NOTICE)
    p.add_argument("--dwi", type=Path)
    p.add_argument("--adc", type=Path)
    p.add_argument("--flair", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--check-weights", action="store_true", help="only compare the weights with weights.json")
    lock = os.environ.get("IMAGING_LOCK_FILE")
    p.add_argument("--lock", type=Path, default=Path(lock) if lock else None, help="the host's imaging job lock")
    p.add_argument("--work", type=Path, default=Path("/tmp"))
    p.add_argument("--weights", type=Path, default=Path(os.environ.get("DEEPISLES_WEIGHTS", "/opt/weights")))
    p.add_argument("--source", type=Path, default=Path(os.environ.get("DEEPISLES_SOURCE", "/opt/deepisles/src/SEALS")))
    p.add_argument("--manifest", type=Path, default=here / "weights.json")
    p.add_argument("--no-tta", action="store_true", help="no mirroring: about 8 times faster, less like upstream")
    args = p.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))["files"]
    if args.check_weights:
        check_weights(args.weights, manifest)
        print(f"{len(manifest)} weight files match weights.json")
        return 0
    if args.dwi is None or args.adc is None or args.out is None:
        p.error("--dwi, --adc and --out are needed")
    result: dict[str, Any] = {**PROVENANCE, "notice": NOTICE, "trainingData": TRAINING_DATA}
    began, code = time.monotonic(), 0
    try:
        with one_job_at_a_time(args.lock):
            began = time.monotonic()
            result.update(run(args, manifest))
    except Refused as refused:
        result.update(status="failed", error=str(refused))
        code = 2
    except Exception as error:  # noqa: BLE001  (a failure is never an empty mask)
        result.update(status="failed", error="model-failed", errorType=type(error).__name__)
        if os.environ.get("DEEPISLES_DEBUG"):
            raise
        code = 1
    result["runtimeSeconds"] = round(time.monotonic() - began, 1)
    result["peakMemoryMb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    (args.out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
