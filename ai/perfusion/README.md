# Our own CT perfusion maps (`shri_perfusion`)

This replaces PyPeT in the stroke CT research container. PyPeT is allowed only under the D75 exception, and it must be removed before any pilot, and no later than **Thu 31 Dec 2026** (D75, D133; #635 W7). Like every stroke CT result, these maps are **research use only, not for diagnosis** (D133).

## What it computes
`perfusion_maps(frames, dt)` takes a CT perfusion series in HU, shaped (t, z, y, x), with `dt` seconds between frames. It returns CBF, CBV, MTT and Tmax maps, the tissue mask and the arterial input curve. `volumes(maps, voxel_ml)` applies the runner's rule and returns:
- **at risk:** Tmax > 6 s;
- **core:** the part of the at-risk region where CBF is below 30% of the median CBF of the normally perfused brain;
- a label map (1 core, 2 at risk outside the core), and both volumes in mL.

The method comes from the published literature, not from any other program's code:
1. **Baseline:** the frames before the bolus reaches the brain.
2. **Enhancement:** each voxel's enhancement over that baseline.
3. **Tissue:** the voxels between cerebrospinal fluid and bone, with vessels left out.
4. **Arterial input:** the curves that peak early, high and narrow, then wash out.
5. **Smoothing:** in-plane Gaussian smoothing within the tissue only.
6. **Deconvolution:** block-circulant SVD, with the truncation chosen per voxel by its oscillation index (oSVD). References: Østergaard et al., *Magn Reson Med* 1996; Wu et al., *Magn Reson Med* 2003.

The maps are relative: there's no haematocrit or density factor, and no venous scaling. The volume rule only needs relative values.

**Known behaviour:** Tmax reads up to 2 s later than the true delay, because the truncated deconvolution smooths k(t). This is the same in every truncated-SVD method, and the tests pin it.

## Dependencies and checks
It uses only numpy and scipy, both already in `infra/imaging-ai/requirements.lock`. No new dependency.

```bash
cd ai/perfusion && pytest -p no:cacheprovider -q --rootdir . -o pythonpath=. tests
```

The tests use synthetic phantoms whose flow, delay and core are known. No patient data.
- Relative flow and delays are recovered.
- A tissue that leads the artery reads Tmax 0.
- The baseline is found.
- On a two-slice phantom with noise at 1.5, 5 and 8 HU, the normal, at-risk and core regions are found (at least 95%, 90%, and 90/85/75%).
- The maps are finite and zero outside the tissue.
- Studies the maps can't be made for get short error codes.

**Speed:** a full-size synthetic study at PyPeT's limits (100 frames, 25 × 250 × 250) takes **15.6 s with a 2.4 GB peak**. That was measured in the imaging image, with 2 CPUs and a 5 GB cap, and the network off.

## Switching the runner over (Thulasi: `infra/imaging-ai`)
1. **Dockerfile:** copy `ai/perfusion/shri_perfusion` into the image. Drop PyPeT's fetch, its `weights.json` entry and `PYPET_DIR`.
2. **`runner.py` `perfusion()`:** in place of `load_pypet(...)` and its calls, use:
   ```python
   maps = perfusion_maps(volume, interval)
   labels, core_ml, at_risk_ml = volumes(maps, voxel_ml)
   ```
   Then:
   - keep `read_perfusion_series` and its size limits;
   - report `package: "shri_perfusion"` and `licence: "AGPL-3.0"`, with a version;
   - map a `PerfusionError` to the job's error code.
3. **Naming:** the API names a result from `package: "shri_perfusion"` as "Shri AI perfusion (oSVD)", with its credit line (`backend/app/modules/ai/imaging_jobs.py`, `imaging_findings_card.py`).
4. **Before switching:** run PyPeT and these maps on the same demo perfusion case in the laptop container, and compare the core and at-risk volumes. The perfusion jobs gate (`IMAGING_AI_RESEARCH_DEMO`) existed for PyPeT's licence. Whether it stays is decided with the switch. D133's research-only rules stay either way.
