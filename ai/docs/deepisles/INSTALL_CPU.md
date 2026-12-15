# DeepISLES on CPU: install guide (#635 W18)

**Research use only, not for diagnosis.** DeepISLES outlines ischemic stroke lesions on brain **MRI** (DWI, ADC and FLAIR). This guide is for a demo on one public case.

**Status, 15 Dec 2026:** written from the source and the published files. **Nothing here has been run end to end yet.** Steps marked *(to verify)* are confirmed by the first run. Read `ASSESSMENT.md` first: the published image doesn't work without a GPU.

## What is pinned

| Item | Version | Size | Licence | Check |
|---|---|---|---|---|
| Source, `ezequieldlrosa/DeepIsles` | commit `7658b608fc0d890cf14448ff3e58c47ad5c761e7` (9 Aug 2025) | 12 MB | Apache-2.0; NVAUTO part MIT | the commit |
| Weights, Zenodo 14026715 (`stroke_ensemble_weights.7z`) | 1 Nov 2024 | 9.09 GB; 9.98 GB unpacked | Apache-2.0 | MD5 `be5b6dfcd66b55c2e6dc6db9a5880f7f` |
| Example case, ISLES'22 `sub-strokecase0001` | in the source's `data/` | 8.6 MB | CC BY 4.0 (ISLES'22) | the commit |
| ISLES'22 data set, Zenodo 7960856 | 2.3.1 | 1.69 GB | CC BY 4.0 | MD5 `302ee280373cdd5c190ab763d72a7a50` |
| Published image, `isleschallenge/deepisles:1.1` | `sha256:848c9eceb67dbc585bcb37f093389d142caeaa98878bd31039af04ef297a5af4` | **18.3 GB compressed** | see below | **not used** |

**Why not the published image:**
- It needs an NVIDIA GPU: one of its three models calls the GPU directly.
- It carries CUDA (NVIDIA's own terms) and packages from Anaconda's default channel. Neither is on D75's allowed list.
- It needs far more disk than its 18.3 GB: the layers are unpacked on top of the download.

## Unpacked weights by model

| Model | Files | Size | Needed for |
|---|---|---|---|
| SEALS (nnU-Net), final checkpoints | 5 | 1.25 GB | `fast` mode and the ensemble |
| SEALS, "best" checkpoints | 5 | 1.25 GB | not used at inference |
| NVAUTO (MONAI) | 15 | 5.37 GB | the ensemble |
| SWAN (Factorizer) | 10 | 2.10 GB | the ensemble |

**Disk to plan for (estimates):**

| Build | Image | Free space while building |
|---|---|---|
| SEALS only (`fast`) | about 5 GB | about 25 GB |
| All three models | about 13 GB | about 35 GB |

## Install (our own CPU image)

D133 rule 2 is followed here too: no model is installed on a server by hand. The image is built from a reviewed pull request, with a hashed lock, the 7-day rule and the D75 licence check.

1. **Get the source** at the pinned commit:
   ```bash
   git clone https://github.com/ezequieldlrosa/DeepIsles.git
   ```
   ```bash
   git -C DeepIsles checkout 7658b608fc0d890cf14448ff3e58c47ad5c761e7
   ```
2. **Get the weights** and check them before unpacking:
   ```bash
   curl -L -o weights.7z "https://zenodo.org/records/14026715/files/stroke_ensemble_weights.7z?download=1"
   ```
   ```bash
   echo "be5b6dfcd66b55c2e6dc6db9a5880f7f  weights.7z" | md5sum -c
   ```
   ```bash
   7z x weights.7z -oDeepIsles
   ```
   Then record a SHA-256 for each file that is kept. Leave out SEALS's `model_best.*`.
3. **Python environment:** Python 3.8 and PyTorch 1.11.0, the **CPU-only** build, with no conda. The upstream instructions pin Python 3.8.0 exactly; users report that they can't be followed today (upstream issue 3). Use the newest 3.8 release instead *(to verify)*.
   - Python 3.8 has had no security fixes since October 2024. Keep it inside a container with no network.
4. **Apply the CPU changes** (next section).
5. **No downloads at run time.** Two steps would otherwise fetch files: skull stripping (HD-BET's parameters, Zenodo 2540695, CC BY 4.0) and MNI output (an atlas, Zenodo 3379848, CC BY 4.0). The demo needs neither, because ISLES'22 images are already skull-stripped.

## CPU changes

| File | Today | Change |
|---|---|---|
| `src/NVAUTO/process.py` | `torch.cuda.set_device(0)`, `.cuda(0)` twice, `torch.jit.load(checkpoint)` | pick the device once; load with `map_location`; no GPU autocast on CPU |
| `src/isles22_ensemble.py` | skull stripping always asks for the GPU | pass the device (only needed if skull stripping is used) |
| `src/isles22_ensemble.py`, `run_command` | a model's failure is ignored | check the exit code and stop |
| `src/SEALS/nnunet_launcher.sh` | every step's errors go to `/dev/null` | keep them, and stop on the first failure |
| `src/SEALS/threshold_redirect.py` | **if there's no prediction, it writes an empty mask** | fail instead |

- SWAN already falls back to the CPU.
- SEALS's nnU-Net code also does, unless its checkpoints name the multi-GPU trainer class, which needs a GPU library to start *(to verify when the weights are unpacked)*.

**The last three rows are required even for a demo.** Without them a crashed model looks like "no lesion".

## Run one case *(to verify)*

The input is three files: DWI (b=1000), ADC and FLAIR, as NIfTI.

```bash
docker run --rm --network none --read-only --tmpfs /tmp:size=4g --cpus 2 --memory 6g --memory-swap 6g -v "$PWD/case:/data:ro" -v "$PWD/out:/out" shri-deepisles:dev --dwi /data/dwi.nii.gz --adc /data/adc.nii.gz --flair /data/flair.nii.gz --out /out
```

`shri-deepisles:dev` and its arguments are ours and don't exist yet. SEALS writes into its own source folder today, so the wrapper has to point that at `/tmp` for the read-only root to work.

**Output:** `lesion_msk.nii.gz`, a mask in the DWI's space, and `output_screenshot.png`.

**Before calling a run good:**
1. Each model that was asked for finished without an error and wrote its own mask.
2. The mask has the DWI's shape and position.
3. The lesion volume in mL is recorded with the model versions, the runtime and the peak memory.
4. **An empty mask is checked by hand**, never reported as "no lesion".

## What the result may be used for

ISLES'22 (250 cases) is **DeepISLES's own training data**, and so is the example case in its source. A good outline on one of these cases shows that the software runs. **It says nothing about accuracy and is not validation.** Say so wherever the result is shown.

**Credit to show:** Hernandez Petzsche et al., *ISLES 2022*, Scientific Data 2022, CC BY 4.0 (doi:10.5281/zenodo.7960856); de la Rosa et al., *DeepISLES*, Nature Communications 2025 (doi:10.1038/s41467-025-62373-x).
