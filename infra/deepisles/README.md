# shri-deepisles: stroke lesions on MRI, on CPU (D137, research use only)

This container runs **SEALS**, the main model of DeepISLES, on one brain MRI case: DWI and ADC in, a lesion mask and its volume out. **Every result is research use only, not for diagnosis.** It writes nothing to a chart. The banner, the clinician's acknowledgement and the audit belong to the AI service and the screens, as for the CT models (D133).

**ISLES'22 is this model's own training data.** A result on one of its cases shows that the software runs. It says nothing about accuracy, and every place that shows a result must say so (D137).

## What's in the image
- **Base and packages:** the same pinned Python image as `shri-imaging-ai`, and 36 of its packages at the same versions and hashes. `make_lock.py` writes the lock from that one; torch is the CPU-only wheel.
- **Source:** DeepISLES at commit `7658b608`, only `src/SEALS`. `fetch_source.py` stops the build when the files don't match the pinned content. **To recompute that hash yourself:** `python3 infra/deepisles/fetch_source.py --print`.
- **Weights:** 11 files, 1.25 GB, Apache-2.0, each with its SHA-256 in `weights.json`. They're checked at build time and before every run.
- **User:** uid 10002. It needs no network.

`medpy` isn't installed. nnU-Net v1 uses it only to score training runs, and any such use here is an error.

## What we changed from upstream
Upstream runs shell steps that hide errors. `run_case.py` does the same work in one process:
1. **A failure is never an empty mask.** Any error ends the run with a non-zero exit code and `status: failed` (upstream issue 5).
2. **The image size can't wrap at 256** (upstream issue 6).
3. **An empty mask from a finished run** is reported with `needsReview: true`, never as "no lesion".
4. **One imaging job at a time:** with `IMAGING_LOCK_FILE` set to a file both imaging containers mount, a job waits for the lock (D137).

## Build
The weights come from a local folder, so a build doesn't download them again:
```bash
docker build -f infra/deepisles/Dockerfile --build-context weights=<folder that holds nnUNet/> -t shri-health/deepisles:dev .
```
The build also runs the D75 licence check and the tests.

## Run one case
```bash
docker run --rm --network none --read-only --tmpfs /tmp:size=2g --cpus 2 --memory 5g --memory-swap 5g --cap-drop ALL --security-opt no-new-privileges -v <case folder>:/data:ro -v <output folder>:/out shri-health/deepisles:dev --dwi /data/dwi.nii.gz --adc /data/adc.nii.gz --flair /data/flair.nii.gz --out /out
```
- **The output folder** must be writable by uid 10002.
- **`--no-tta`** skips the mirrored passes. It's much faster and less like upstream.
- **`lesion_msk.nii.gz`** is the mask (0 or 1) in the DWI's space. It's written only when the run finishes.
- **`result.json`** holds the status, `lesionVolumeMl`, `needsReview`, the model, commit, weights and licence, the inputs' SHA-256, the runtime and the peak memory.

SEALS reads DWI and ADC. FLAIR is only recorded; the full ensemble would use it. Measured runtimes and the comparison with an expert outline are in the install guide (`ai/docs/deepisles/INSTALL_CPU.md`, #648).

## Where it may run
A laptop, for now. The shared demo server comes only under D137's conditions, and nothing in the deploy kit builds or starts this image.

## Tests
```bash
python3 -I -m unittest discover -s infra/deepisles/tests
```
