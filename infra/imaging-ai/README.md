# shri-imaging-ai: stroke CT models on CPU (D133, research use only)

This is a separate container that runs the stroke CT bleed models: **TotalSegmentator `cerebral_bleed`** (primary) and **BLAST-CT** (backup). Both are Apache-2.0, code and weights. Every result is **research use only, not for diagnosis** (D133). The banner, the clinician's acknowledgement and the audit belong to the AI service and the screens, not here.

## What's in the image
- **Base:** the API's pinned `python:3.13` image.
- **Packages:** only from `requirements.lock`, which pins exact versions with hashes, wheels only and releases at least 7 days old. torch is PyTorch's CPU-only wheel, so no CUDA or NVIDIA packages. `make_lock.py` says how the lock is made.
- **Build checks:** the D75 licence check (`.github/licences/check_python.py`) runs at build time, and so do the runner's tests.
- **Weights:** listed in `weights.json`, downloaded at build time and checked against each file's sha256 (`fetch_weights.py`). That's about 530 MB:
  - TotalSegmentator `v2.0.0-weights`: task 150 (bleed) and task 298 (the 6 mm model that crops the brain first);
  - BLAST-CT's 15 models and its templates, at the commit blast-ct 2.1.0 pins. On a CPU the runner has it read 4 patches at a time instead of its own 32 (1.2 GB instead of 5.1 GB, the same outline and time; Vimal's run on #642), runs one model (no `--ensemble`), and the container has 2 GB of shared memory for its data loader.
- **User:** it runs as uid 10001, the API's user.
- **PyPeT (CT perfusion, the D75 exception):** six processing modules and the licence from commit `1e8938c2`, fetched by sha256 like the weights, with its licence kept beside them in `/opt/weights/pypet`. Its plotting code isn't fetched. Its one extra package, antspyx 0.6.1 (Apache-2.0, motion correction), is in the lock; with it come numpy 2.4.6 and scipy 1.15.3. **It runs only on a demo server:** the runner rejects a perfusion job unrun (`perfusion-not-enabled`) unless `IMAGING_AI_RESEARCH_DEMO=true`, which only deploy.sh sets, and only with `SHRI_DEMO=true`. It's removed before any pilot (D75 exception).

## How it runs
Compose service `imaging-ai`. Locally: `docker compose --profile imaging-ai up imaging-ai`. On a demo host, deploy.sh switches it on with `SHRI_IMAGING_AI=true`, and only when `SHRI_DEMO=true`.

- **No network:** `network_mode: none`.
- **Limits:** 2 CPUs at low priority (`cpu_shares: 256`), 6 GiB of memory and no swap above it, 256 processes.
- **Locked down:** read-only root, a 2 GiB `/tmp`, every capability dropped, `no-new-privileges`.
- **One job at a time,** each stopped after 10 minutes by default. D133 then has the demo use a result computed ahead of time. Computing those runs in this same container with a longer limit: `IMAGING_AI_TIMEOUT_S` in the container (600 in compose), set by deploy.sh from `SHRI_IMAGING_AI_TIMEOUT_S` (60 to 7200 seconds) on a demo host, then back to 600.

## The job interface (runner.py)
Jobs and results are files on the `imaging-ai-jobs` volume, at `/jobs` here and at `/var/lib/shri/imaging-ai-jobs` in the API (both uid 10001), whose `SHRI_IMAGING_AI_JOBS_DIR` names it. deploy.sh sets that only with `SHRI_IMAGING_AI=true`; empty means not configured (`503`).

**What the runner can run:** at start it writes `ready.json`, `{"models": [...]}`, listing `perfusion` only where it's enabled, and removes it when stopped. No `ready.json`, or a model not in it, means `503` for that `kind` (#647).

1. **The AI service writes a job** under a hidden name, `in/.<jobId>/`: a `job.json` (`{"jobId", "model"}`, for `perfusion` an optional `scanIntervalSeconds`, 0.2 to 10, and for `cerebral_bleed` an optional `"crop": false`) and a `series/` folder with one DICOM file per slice. For `perfusion`, the folder holds every slice at every time point (at least 10). Without `scanIntervalSeconds`, the interval comes from the slices' acquisition times. It then renames the folder to `in/<jobId>/`.
2. **The runner takes it** into `work/`, runs the model in a child process and publishes `out/<jobId>/`:
   - `result.json`, always, and written last;
   - `mask.nii.gz`, when `status` is `done`: the bleed only, 0 or 1, so it always matches `volumeMl` (BLAST-CT's oedema label is left out);
   - for `perfusion`, `mask.nii.gz` labels 1 = core and 2 = at risk outside the core, on PyPeT's reduced grid (no `seg.dcm` yet);
   - `seg.dcm`, when `status` is `done` and a bleed was found: the same mask as a binary DICOM Segmentation of the input series (highdicom), labelled research use only. The AI service stores it in Orthanc for the viewer overlay (`overlaySeriesUid` in #647).
3. **The runner deletes the job's images.**

**`"crop": false`** skips TotalSegmentator's first step, which finds the brain and crops to it. That step expects a skull, so on skull-stripped public cases it cuts part of the bleed off (Vimal's run on #642: 10.3 mL with the crop, 37.6 mL without, against an expert's 37.7 mL). Without the crop a run takes about four times as long, past the 10-minute limit, so it's for the results computed ahead of time (D133 rule 5, labelled "Precomputed"), with a longer `SHRI_IMAGING_AI_TIMEOUT_S`.

**Each result is published once.** A job ID already in `out/` keeps its first result. That covers a restart after publishing and a repeated job ID. A malformed `measure.json`, or any other broken job, fails that job and never stops the queue.

`result.json` holds:
- `status`: `done`, `failed`, `timeout`, `rejected` or `interrupted`, and an `error` code when it isn't `done`;
- `volumeMl` for the bleed models; for `perfusion`, `coreVolumeMl` and `atRiskVolumeMl` (#647). **At risk** is Tmax > 6 s. **Core** is the part of that region where CBF is below 30% of the median CBF of the normally perfused brain. Both are computed on PyPeT's maps before its own normalisation. They're research figures, not RAPID's;
- `model`, `package`, `modelVersion`, `weights`, `licence` (a short identifier, at most 60 characters: `Apache-2.0`, or `LicenseRef-PyPeT` for PyPeT, whose full licence is in the image beside its code and in the D75 record), `researchUseOnly`, `runtimeSeconds`;
- `crop` for `cerebral_bleed`: `true`, or `false` when the job asked for it;
- the input's `studyInstanceUid` and `seriesInstanceUid`;
- `segSeriesInstanceUid`, when there is a `seg.dcm`.

The runner logs only the job ID, the model, the status and the runtime. The model's own output is discarded.


## Checks
```bash
python3 -I -m unittest discover -s infra/imaging-ai/tests      # the job loop, with a stand-in model
docker build -f infra/imaging-ai/Dockerfile -t shri-health/imaging-ai:dev .   # lock, licences, weights, tests
```
