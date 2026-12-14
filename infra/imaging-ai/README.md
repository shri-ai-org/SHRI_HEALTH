# shri-imaging-ai: stroke CT models on CPU (D133, research use only)

This is a separate container that runs the stroke CT bleed models: **TotalSegmentator `cerebral_bleed`** (primary) and **BLAST-CT** (backup). Both are Apache-2.0, code and weights. Every result is **research use only, not for diagnosis** (D133). The banner, the clinician's acknowledgement and the audit belong to the AI service and the screens, not here.

## What's in the image
- **Base:** the API's pinned `python:3.13` image.
- **Packages:** only from `requirements.lock`, which pins exact versions with hashes, wheels only and releases at least 7 days old. torch is PyTorch's CPU-only wheel, so no CUDA or NVIDIA packages. `make_lock.py` says how the lock is made.
- **Build checks:** the D75 licence check (`.github/licences/check_python.py`) runs at build time, and so do the runner's tests.
- **Weights:** listed in `weights.json`, downloaded at build time and checked against each file's sha256 (`fetch_weights.py`). That's about 530 MB:
  - TotalSegmentator `v2.0.0-weights`: task 150 (bleed) and task 298 (the 6 mm model that crops the brain first);
  - BLAST-CT's 15 models and its templates, at the commit blast-ct 2.1.0 pins.
- **User:** it runs as uid 10001, the API's user.
- **PyPeT (perfusion, the D75 amendment):** not in this image yet; it comes in a follow-up.

## How it runs
Compose service `imaging-ai`. Locally: `docker compose --profile imaging-ai up imaging-ai`. On a demo host, deploy.sh switches it on with `SHRI_IMAGING_AI=true`, and only when `SHRI_DEMO=true`.

- **No network:** `network_mode: none`.
- **Limits:** 2 CPUs at low priority (`cpu_shares: 256`), 6 GiB of memory and no swap above it, 256 processes.
- **Locked down:** read-only root, a 2 GiB `/tmp`, every capability dropped, `no-new-privileges`.
- **One job at a time,** each stopped after 10 minutes (`IMAGING_AI_TIMEOUT_S`). D133 then has the demo use a result computed ahead of time.

## The job interface (runner.py)
Jobs and results are files on the `imaging-ai-jobs` volume, at `/jobs` here.

1. **The AI service writes a job** under a hidden name, `in/.<jobId>/`: a `job.json` (`{"jobId", "model"}`) and a `series/` folder with one DICOM file per slice. It then renames the folder to `in/<jobId>/`.
2. **The runner takes it** into `work/`, runs the model in a child process and publishes `out/<jobId>/`:
   - `result.json`, always, and written last;
   - `mask.nii.gz`, when `status` is `done`.
3. **The runner deletes the job's images.**

`result.json` holds:
- `status`: `done`, `failed`, `timeout`, `rejected` or `interrupted`, and an `error` code when it isn't `done`;
- `volumeMl`;
- `model`, `package`, `modelVersion`, `weights`, `licence`, `researchUseOnly`, `runtimeSeconds`;
- the input's `studyInstanceUid` and `seriesInstanceUid`.

The runner logs only the job ID, the model, the status and the runtime. The model's own output is discarded.

**Still to add:**
- **The API's mount** of the volume. Mount it at `/var/lib/shri/imaging-ai-jobs`, owned by uid 10001 in the API image, together with the AI service that writes the jobs (Vimal).
- **The DICOM SEG** for the viewer overlay, once its format is agreed (Vimal, Minalini).

## Checks
```bash
python3 -I -m unittest discover -s infra/imaging-ai/tests      # the job loop, with a stand-in model
docker build -f infra/imaging-ai/Dockerfile -t shri-health/imaging-ai:dev .   # lock, licences, weights, tests
```
