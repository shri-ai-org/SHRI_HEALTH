# DeepISLES: architecture and upstream contributions (#635 W18)

**Research use only, not for diagnosis.** Read from the source at commit `7658b608` (9 Aug 2025), its Zenodo records and its published image's manifest, on 15 Dec 2026. The main model, SEALS, was then run on a laptop the same day; the other two weren't. Where something was tested, it says so.

## In short

- **What it does:** outlines ischemic stroke lesions on brain MRI from DWI, ADC and FLAIR. It doesn't read CT, so it complements W7 and doesn't replace it.
- **Evidence:** peer-reviewed (Nature Communications, 2025). The authors report tests on 1,685 external cases, with a Dice score 7.4% and an F1 score 12.6% better than earlier models.
- **Licences are fine for us:** code Apache-2.0 and MIT, weights Apache-2.0. The published image isn't (CUDA, Anaconda's default channel), so we would build our own.
- **As published, it's not ready to run unattended.** A crashed model can be reported as "no lesion". Our runner fixes that for SEALS.
- **It runs well on a CPU.** SEALS alone, on 2 CPUs: 24.8 mL against the expert's 25.1 mL on one public case, in under 5 minutes (`INSTALL_CPU.md`). The case is from its training data, so this is a demo, not validation.
- **Recommendation:** use SEALS alone, in our own image, and offer the small fixes upstream.

## How it works

1. **Input:** DICOM folders, NIfTI or MHA. DICOM is converted with `dcm2niix`.
2. **Skull stripping** (HD-BET): always for DICOM, optional for the other formats.
3. **Three independent models:**

| Model | Built on | Sequences | Weights used | Runs on CPU today |
|---|---|---|---|---|
| SEALS | nnU-Net v1, 5 folds | DWI, ADC | 1.25 GB | **yes, tested** |
| NVAUTO | MONAI Auto3DSeg, 15 TorchScript models | DWI, ADC | 5.37 GB | **no**, the GPU calls are fixed in the code |
| SWAN | Factorizer, 5 ResU-Nets and 5 Swin-Factorizers | DWI, ADC, FLAIR | 2.10 GB | yes, by its code; not run |

4. **Vote:** a voxel is lesion when at least two of the three say so. `fast` runs SEALS alone.
5. **Output:** one mask in the DWI's space and a screenshot. There's no volume, no confidence and no record of which models contributed.

Each model is a separate program, started through a shell and joined by files. That keeps their clashing dependencies workable, but it ties everything to Python 3.8 and PyTorch 1.11.

## Findings

| # | Finding | Effect | How we know |
|---|---|---|---|
| 1 | SEALS's last step writes an **all-zero mask when there's no prediction**, and its launcher discards every error | A crash looks like "no lesion". In `fast` mode that is the final answer; in the ensemble it counts as a vote against | code: `threshold_redirect.py`, `nnunet_launcher.sh` |
| 2 | The resampled image size is stored in 8 bits, so it **wraps at 256** | A field of view of 256 mm or more gives SEALS an image of size 0 (or 3 pixels at 259 mm). Finding 1 then hides it | **tested** on synthetic images: 255 mm gives 255 pixels, 256 mm gives 0 |
| 3 | Exit codes of the three models are ignored | The run ends "successfully" with fewer models, and only a printed line says so | code: `run_command`, `majority_voting.py` |
| 4 | NVAUTO needs a GPU | On a CPU the ensemble silently loses a model | code: `NVAUTO/process.py` |
| 5 | Without FLAIR, skull stripping fails: a file path is used as an image | DWI and ADC alone can't be run from DICOM | code; already reported as upstream issue 4 |
| 6 | SEALS works in fixed folders inside its own source | Two runs at once would mix two patients' files; a read-only container fails | code: `nnunet_launcher.sh` |
| 7 | HD-BET's parameters and the MNI atlas are downloaded at run time, with no checksum | Fails without a network | code: `HD_BET/utils.py`, `utils.py` |
| 8 | The install steps can't be followed today | Blocks a source install | upstream issues 2 and 3 |
| 9 | There are no tests of the pipeline itself | Changes can't be checked by upstream | the source tree |

## Fit with our system

- **Same pattern as W7:** a separate container with no network, one job at a time, a memory cap, files in and files out, a banner and provenance. The job interface in #642 could carry it as another model.
- **The decision:** D137 (proposed in #649) puts this model under D133's rules. It must be merged before the model runs on a server.
- **Package versions:** the full ensemble is tied to Python 3.8 and PyTorch 1.11, but SEALS alone runs on current versions, the same ones `shri-imaging-ai` uses. D137 still gives it its own image.
- **Speed on 2 CPUs:** SEALS takes 4 min 41 s without the mirrored passes and 38 min with them. The full ensemble runs up to 30 networks per case and hasn't been tried; expect it to be well over the 10-minute rule.
- **Where the demo case comes from matters:** ISLES'22 is its training data. Accuracy can only be judged on other data with expert outlines.

## What we could contribute upstream

The author answered issues in September 2025 and said a newer Python version is planned; issue 4 (June 2026) has no reply yet. There is no contributing guide, so open an issue before each change.

| Order | Contribution | Size | Covers |
|---|---|---|---|
| 1 | Stop on a model's failure, and never write an empty mask in its place; list the models that contributed | small | 1, 3 |
| 2 | The 8-bit size bug, with a test on a synthetic image | a few lines | 2 |
| 3 | Load the mask image when there's no FLAIR | two lines | 5 |
| 4 | Run on CPU: one device setting for all three models and HD-BET | small | 4 |
| 5 | A working folder per run | small | 6 |
| 6 | Checksums and an offline option for the two downloads | small | 7 |
| 7 | A CPU image and a smoke test on the bundled example case | medium | 8, 9 |
| 8 | A newer Python and PyTorch | large; the three models must be re-checked against the published results | 8 |

**First step, done 15 Dec with Vimal's OK:** findings 1 and 2 are reported upstream (`UPSTREAM_REPORTS.md`). Next would be pull requests for items 1 to 3: they're small, easy to review, and matter to every user. **Nothing more is sent upstream without Vimal's OK**, because it's public and in the company's name.

## Open points

1. D137 merged, before this runs on any server.
2. Upstream's answer to the two reports.
3. The full D75 licence check of every package, which runs when the image is built.
4. Accuracy on data the model hasn't seen, with expert outlines. ISLES'22 can't answer that.
