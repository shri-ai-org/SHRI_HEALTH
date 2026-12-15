# Stroke CT bleed model: validation on public cases (#635 W12)

**Research use only, not for diagnosis** (D133). 15 Dec 2026.

**In short:** TotalSegmentator's `cerebral_bleed` model outlines a **solid** bleed well and a **thin, spread-out** one poorly. It can also outline a large bleed that isn't there. Nobody may rely on its volume or its outline without looking at the scan.

| Bleed | Cases | Median overlap (Dice) | Lowest to highest |
|---|---|---|---|
| **Solid:** most of it is thick | 4 | **0.82** | 0.74 to 0.86 |
| **Thin or spread out** | 16 | **0.41** | 0.00 to 0.69 |
| All | 20 | 0.46 | 0.00 to 0.86 |

Dice is 1.0 for a perfect match with the expert's outline and 0 for no overlap.

## What went wrong, plainly
- **A large bleed that isn't there** (case 19): the model outlined **44 mL**; the expert marked 0.4 mL.
- **Most of a bleed missed** (case 13): the model outlined 2.5 of 28.8 mL. In case 4 it was 28.6 of 85.3 mL.
- **The right volume in the wrong place** (case 18): 2.7 mL against 2.0 mL, with no overlap at all. In case 6 the volumes are close (56.6 and 65.9 mL) and the overlap is only 0.23. **So a matching volume doesn't show that the outline is right.**
- **Large solid bleeds are outlined well but too small:** 124 of 196 mL in case 1.

## Why these cases are hard for it
- **The model was built for another kind of bleed.** Its own label is *intracerebral* hemorrhage, which is bleeding inside the brain tissue. The public set is *subarachnoid* hemorrhage: blood around the brain, often in thin layers. The four solid cases are probably the closest to what it was built for.
- **The scans have no skull.** It was removed for privacy before publication. The model's first step looks for a skull and cuts part of the bleed off such scans, so we skipped that step. A normal hospital scan would not need this.

**What this doesn't show:** how well the model does on intracerebral bleeds in ordinary hospital CTs, which is its real use. That needs a licensed set of such cases with expert outlines. We haven't found one we may use.

## Every case

| Case | Bleed | Expert (mL) | Model (mL) | Dice | Time |
|---|---|---|---|---|---|
| 1 | solid | 196.0 | 124.3 | 0.74 | 12 min 48 s |
| 2 | solid | 195.6 | 137.2 | 0.79 | 12 min 48 s |
| 3 | solid | 195.3 | 180.8 | 0.85 | 12 min 46 s |
| 4 | thin or spread out | 85.3 | 28.6 | 0.41 | 13 min 17 s |
| 5 | thin or spread out | 66.2 | 55.3 | 0.52 | 13 min 33 s |
| 6 | thin or spread out | 65.9 | 56.6 | 0.23 | 12 min 52 s |
| 7 | thin or spread out | 65.3 | 54.3 | 0.46 | 12 min 42 s |
| 8 | thin or spread out | 64.7 | 51.8 | 0.63 | 13 min 18 s |
| 9 | thin or spread out | 47.9 | 77.8 | 0.23 | 13 min 07 s |
| 10 | solid | 37.7 | 37.5 | 0.86 | 12 min 45 s |
| 11 | thin or spread out | 36.5 | 26.8 | 0.64 | 13 min 10 s |
| 12 | thin or spread out | 34.6 | 50.4 | 0.42 | 12 min 48 s |
| 13 | thin or spread out | 28.8 | 2.5 | 0.13 | 13 min 04 s |
| 14 | thin or spread out | 14.4 | 11.4 | 0.55 | 13 min 01 s |
| 15 | thin or spread out | 11.4 | 7.5 | 0.46 | 12 min 51 s |
| 16 | thin or spread out | 7.6 | 4.2 | 0.69 | 13 min 28 s |
| 17 | thin or spread out | 3.1 | 4.0 | 0.32 | 13 min 08 s |
| 18 | thin or spread out | 2.0 | 2.7 | 0.00 | 12 min 59 s |
| 19 | thin or spread out | 0.4 | 44.3 | 0.01 | 12 min 48 s |
| 20 | thin or spread out | 0.0 | 0.0 | 0.00 | 13 min 16 s |

Every run finished. The median volume error was 11 mL. Case 20 has almost no bleed (0.04 mL), and the model outlined almost nothing (0.02 mL), so its overlap of 0 says little.

## How it was done
- **Cases:** 20 of the set's 100, drawn at random with a fixed seed. None was left out. The demo case had been run before the draw, which happened to include it; the other 19 had not.
- **Data:** Cepeda S, García-García S. *Non-Contrast CT Scans Dataset for Subarachnoid Hemorrhage: Bleeding Segmentation* (2023), Río Hortega University Hospital, doi:10.5281/zenodo.8228847, CC BY 4.0. One hospital. The images stay in a private folder and are never committed.
- **Model:** TotalSegmentator `cerebral_bleed`, version 2.18.0, Apache-2.0.
- **Computer:** a laptop with no graphics card, limited to 2 CPUs and 5 GB of memory. **About 13 minutes a case** (12 min 42 s to 13 min 33 s), at most 2.9 GB.
- **"Solid":** at least 70% of the expert's bleed is about 9 mm thick or more. **We set this limit after seeing the results,** because the cases split clearly there. It describes these 20 cases and isn't a tested rule.
- **Our demo case is one of the 20,** and it has the best overlap (0.86). It was chosen for the demo because it's one clear, solid bleed, so it shows the model at its best.

## What it means for the product
1. **Each case takes longer than the 10-minute limit** (D133) on 2 CPUs, so the demo shows results computed ahead of time, labelled "Precomputed".
2. **The research-use banner and the clinician's acknowledgement stay** on every result.
3. **Screens must never present "no bleed found" as a finding,** nor a volume without its outline over the scan.
4. **Not done yet:** the run time on the demo server, through the `shri-imaging-ai` container, and the backup model (BLAST-CT) on the same cases.
