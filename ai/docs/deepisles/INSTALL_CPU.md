# DeepISLES on CPU: install guide (#635 W18)

**Research use only, not for diagnosis.** DeepISLES outlines ischemic stroke lesions on brain **MRI** (DWI, ADC and FLAIR). This guide covers its main model, SEALS, on a computer with no graphics card.

**Status, 15 Dec 2026:** run end to end on a laptop, on two public cases. The container image (`infra/deepisles`) has its own pull request. Not run: the full three-model ensemble, and any server.

## Results

One laptop, limited to **2 CPUs and 5 GB of memory**, with no GPU. Both cases come from ISLES'22.

| Case | Run | Lesion volume | Expert | Overlap (Dice) | Time | Peak memory |
|---|---|---|---|---|---|---|
| `sub-strokecase0210` | As upstream, with mirrored passes | 24.7 mL | 25.1 mL | 0.921 | 38 min 5 s | 2.7 GB |
| `sub-strokecase0210` | **Faster, `--no-tta`** | 24.8 mL | 25.1 mL | 0.924 | **4 min 41 s** | 2.6 GB |
| `sub-strokecase0001` (in the DeepISLES source) | As upstream | 5.8 mL | none supplied | – | 36 min 44 s | 2.6 GB |

- **Speed and accuracy:** by default each of the five networks looks at the scan in eight mirrored positions. Leaving that out was eight times faster and made no real difference on this case. One case can't show whether that holds in general.
- **D133's 10-minute rule:** the faster run fits it on 2 CPUs; the default run needs a result computed ahead of time.

**These are demo results, not validation.** ISLES'22 is DeepISLES's own training data, so a good outline shows that the software runs and says nothing about accuracy on new patients. Say so wherever a result is shown (D137).

## What is pinned

| Item | Version | Size | Licence | Check |
|---|---|---|---|---|
| Source, `ezequieldlrosa/DeepIsles` | commit `7658b608fc0d890cf14448ff3e58c47ad5c761e7` (9 Aug 2025) | 12 MB | Apache-2.0 | the commit |
| Weights, Zenodo 14026715 (`stroke_ensemble_weights.7z`) | 1 Nov 2024 | 9.09 GB; 9.98 GB unpacked | Apache-2.0 | MD5 `be5b6dfcd66b55c2e6dc6db9a5880f7f` |
| The SEALS part of those weights, which is all we keep | 11 files | 1.25 GB | Apache-2.0 | a SHA-256 for each file, in `infra/deepisles/weights.json` |
| ISLES'22 data set, Zenodo 7960856 | 2.3.1 | 1.69 GB | CC BY 4.0 | MD5 `302ee280373cdd5c190ab763d72a7a50` |
| Published image, `isleschallenge/deepisles:1.1` | `sha256:848c9eceb67dbc585bcb37f093389d142caeaa98878bd31039af04ef297a5af4` | 18.3 GB compressed | see below | **not used** |

**Why not the published image:** it needs an NVIDIA GPU, it carries CUDA and packages from Anaconda's default channel (neither is on D75's allowed list), and it needs far more disk than its 18.3 GB.

**Weights by model, unpacked:** SEALS 1.25 GB (plus 1.25 GB of "best" checkpoints that aren't used), NVAUTO 5.37 GB, SWAN 2.10 GB.

## Install issues we met

1. **The upstream install steps aren't needed for SEALS.** They pin Python 3.8 and PyTorch 1.11, and users report that they no longer work (upstream issues 2 and 3). SEALS's code ran unchanged on Python 3.12, PyTorch 2.14 (CPU), NumPy 2.5 and SciPy 1.18.
2. **`medpy` has no ready-made package** for current Python. nnU-Net v1 uses it only to score training runs, so it's left out.
3. **No GPU library is needed.** The weights folder is named after a multi-GPU trainer, but the checkpoints name the ordinary one.
4. **Zenodo was very slow** (16 to 90 KB/s), so the 9 GB archive wasn't practical. The same files are in one layer of the authors' Docker image (`sha256:b2a427df2fcbfde9edd7c465243093869631c7874c622676a7ebec6d557350c2`, 9.2 GB). We streamed that layer, kept only SEALS's 11 files, and checked that each one's CRC-32 equals the one in Zenodo's archive. All three models share that layer, so it can't be fetched in part.
5. **The checkpoints are Python pickles**, so PyTorch has to load them with `weights_only=False`. The runner compares each file with its SHA-256 first.
6. **Disk:** plan for about 2.5 GB for a run, and about 5 GB more to build the image.

## What we changed from upstream

Upstream runs SEALS as a chain of shell steps that hide their errors. Our runner does the same work in one process:

| Upstream | Ours |
|---|---|
| A missing prediction becomes an **empty mask** ([issue 5](https://github.com/ezequieldlrosa/DeepIsles/issues/5)) | The run fails, with no mask |
| The image size wraps at 256 mm ([issue 6](https://github.com/ezequieldlrosa/DeepIsles/issues/6)) | A wide scan keeps its size |
| Errors go to `/dev/null` | A non-zero exit code and a fixed error code |
| An empty result looks like "no lesion" | It's reported with `needsReview: true` |
| It writes into its own source folder | It writes to a temporary folder, so the container can be read-only |

NVAUTO would also need its fixed GPU calls changed; SWAN already falls back to the CPU. We haven't run either.

## Run one case

Build and run commands are in `infra/deepisles/README.md`, in the image's pull request. The inputs are the DWI (b=1000) and the ADC, as NIfTI files; FLAIR is only recorded. ISLES'22 images are already skull-stripped, and SEALS expects that.

**Before calling a run good:**
1. `status` is `done`, and the exit code is 0.
2. The mask has the DWI's shape and position, and the outline has been looked at.
3. The volume, the model's version, the runtime and the peak memory are recorded with it.
4. **An empty mask is checked by hand**, never reported as "no lesion".

**Credit to show:** Hernandez Petzsche et al., *ISLES 2022*, Scientific Data 2022, CC BY 4.0 (doi:10.5281/zenodo.7960856); de la Rosa et al., *DeepISLES*, Nature Communications 2025 (doi:10.1038/s41467-025-62373-x).
