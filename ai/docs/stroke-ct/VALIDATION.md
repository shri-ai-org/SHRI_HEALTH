# Stroke CT bleed models: validation on public cases (#635 W12)

**Research use only, not for diagnosis** (D133). 16 Dec 2026.

**In short:** our main model, TotalSegmentator's `cerebral_bleed`, outlines a **solid** bleed well and a **thin, spread-out** one poorly. Our backup, BLAST-CT, is about as good on solid bleeds and **clearly worse on thin ones**. Either can be badly wrong, so nobody may rely on a volume or an outline without looking at the scan.

| Bleed | Cases | Main model: median overlap (range) | BLAST-CT: median overlap (range) |
|---|---|---|---|
| **Solid (most of it is thick)** | 4 | **0.82** (0.74 to 0.86) | **0.79** (0.71 to 0.94) |
| **Thin or spread out** | 16 | **0.41** (0.00 to 0.69) | **0.15** (0.00 to 0.45) |
| **All** | 20 | **0.46** (0.00 to 0.86) | **0.21** (0.00 to 0.94) |

The overlap is Dice: 1.0 for a perfect match with the expert's outline, 0 for none.

## Does the backup do better on thin bleeds?
**No.** On the 16 thin or spread-out cases it found 8% of the expert's bleed in the typical case, against 40% for the main model, and it was clearly better on none of them and worse on 11. Over all 20 cases it was clearly better on 1 (the demo case, 0.94 against 0.86), worse on 14 and level on 5. ("Clearly" means more than 0.02.)

It counts blood outside the brain tissue as its own class, *extra-axial*, and we counted that as bleed. That didn't help: in most thin cases it marked only a few millilitres.

**What speaks for it:**
- **No false alarm here.** On the case where the main model outlined 44 mL that wasn't there, it outlined nothing.
- **Three times faster, and it needs less than half the memory** (see below).

So the main model stays the better choice, and a second model doesn't rescue the thin bleeds.

## What went wrong with the main model, plainly
- **A large bleed that isn't there** (case 19): the model outlined **44 mL**; the expert marked 0.4 mL.
- **Most of a bleed missed** (case 13): the model outlined 2.5 of 28.8 mL. In case 4 it was 28.6 of 85.3 mL.
- **The right volume in the wrong place** (case 18): 2.7 mL against 2.0 mL, with no overlap at all. In case 6 the volumes are close (56.6 and 65.9 mL) and the overlap is only 0.23. **So a matching volume doesn't show that the outline is right.**
- **Large solid bleeds are outlined well but too small:** 124 of 196 mL in case 1. BLAST-CT does the same (123 mL).

## Why these cases are hard
- **The models were built for other kinds of bleed.** The main model's own label is *intracerebral* hemorrhage, which is bleeding inside the brain tissue. The public set is *subarachnoid* hemorrhage: blood around the brain, often in thin layers. The four solid cases are probably the closest to what it was built for. BLAST-CT was made for head injuries.
- **The scans have no skull.** It was removed for privacy before publication. The main model's first step looks for a skull and cuts part of the bleed off such scans, so we skipped that step. A normal hospital scan would not need this. BLAST-CT has no such step, but it was made for ordinary scans too, so the missing skull may hurt it as well.

**What this doesn't show:** how well either model does on intracerebral bleeds in ordinary hospital CTs, which is the main model's real use. That needs a licensed set of such cases with expert outlines. We haven't found one we may use.

## Every case

| Case | Bleed | Expert (mL) | Main (mL) | Main, Dice | BLAST-CT (mL) | BLAST-CT, Dice | Main, time | BLAST-CT, time |
|---|---|---|---|---|---|---|---|---|
| 1 | solid | 196.0 | 124.3 | 0.74 | 122.6 | 0.71 | 12 min 48 s | 4 min 17 s |
| 2 | solid | 195.6 | 137.2 | 0.79 | 126.0 | 0.76 | 12 min 48 s | 4 min 16 s |
| 3 | solid | 195.3 | 180.8 | 0.85 | 157.1 | 0.82 | 12 min 46 s | 4 min 15 s |
| 4 | thin or spread out | 85.3 | 28.6 | 0.41 | 22.1 | 0.35 | 13 min 17 s | 4 min 15 s |
| 5 | thin or spread out | 66.2 | 55.3 | 0.52 | 26.2 | 0.45 | 13 min 33 s | 4 min 16 s |
| 6 | thin or spread out | 65.9 | 56.6 | 0.23 | 10.1 | 0.22 | 12 min 52 s | 4 min 16 s |
| 7 | thin or spread out | 65.3 | 54.3 | 0.46 | 2.4 | 0.07 | 12 min 42 s | 4 min 15 s |
| 8 | thin or spread out | 64.7 | 51.8 | 0.63 | 5.2 | 0.14 | 13 min 18 s | 4 min 17 s |
| 9 | thin or spread out | 47.9 | 77.8 | 0.23 | 0.3 | 0.01 | 13 min 07 s | 4 min 16 s |
| 10 | solid | 37.7 | 37.5 | 0.86 | 36.4 | 0.94 | 12 min 45 s | 4 min 18 s |
| 11 | thin or spread out | 36.5 | 26.8 | 0.64 | 3.0 | 0.15 | 13 min 10 s | 4 min 42 s |
| 12 | thin or spread out | 34.6 | 50.4 | 0.42 | 2.0 | 0.09 | 12 min 48 s | 4 min 14 s |
| 13 | thin or spread out | 28.8 | 2.5 | 0.13 | 1.2 | 0.03 | 13 min 04 s | 4 min 15 s |
| 14 | thin or spread out | 14.4 | 11.4 | 0.55 | 2.2 | 0.20 | 13 min 01 s | 4 min 15 s |
| 15 | thin or spread out | 11.4 | 7.5 | 0.46 | 3.0 | 0.28 | 12 min 51 s | 4 min 37 s |
| 16 | thin or spread out | 7.6 | 4.2 | 0.69 | 1.9 | 0.30 | 13 min 28 s | 4 min 39 s |
| 17 | thin or spread out | 3.1 | 4.0 | 0.32 | 2.5 | 0.33 | 13 min 08 s | 4 min 53 s |
| 18 | thin or spread out | 2.0 | 2.7 | 0.00 | 0.3 | 0.00 | 12 min 59 s | 4 min 16 s |
| 19 | thin or spread out | 0.4 | 44.3 | 0.01 | 0.0 | 0.00 | 12 min 48 s | 4 min 11 s |
| 20 | thin or spread out | 0.0 | 0.0 | 0.00 | 0.2 | 0.00 | 13 min 16 s | 4 min 38 s |

Every run finished. The median volume error was 11 mL for the main model and 33 mL for BLAST-CT. Case 20 has almost no bleed (0.04 mL) and both models outlined almost nothing, so an overlap of 0 there says little.

## How it was done
- **Cases:** 20 of the set's 100, drawn at random with a fixed seed. None was left out. The demo case had been run before the draw, which happened to include it; the other 19 had not.
- **Data:** Cepeda S, García-García S. *Non-Contrast CT Scans Dataset for Subarachnoid Hemorrhage: Bleeding Segmentation* (2023), Río Hortega University Hospital, doi:10.5281/zenodo.8228847, CC BY 4.0. One hospital. The images stay in a private folder and are never committed.
- **Main model:** TotalSegmentator `cerebral_bleed`, version 2.18.0, Apache-2.0.
- **Backup:** BLAST-CT 2.1.0, Apache-2.0, as `shri-imaging-ai` runs it: one model, not its ensemble of 12. Bleed is its *tissue*, *extra-axial* and *ventricle* classes; its *swelling* class isn't counted. It read the scan 4 pieces at a time instead of 32, which needs 1.2 GB instead of 5.1 GB; on one case we checked that the outline is exactly the same.
- **Computer:** a laptop with no graphics card, limited to 2 CPUs and 5 GB of memory.

| | On all 20 cases, 2 CPUs on one core | One case again, 2 CPUs on two cores | Most memory |
|---|---|---|---|
| Main model | 12 min 42 s to 13 min 33 s | **8 min 21 s** | 2.9 GB |
| BLAST-CT | 4 min 11 s to 4 min 53 s | **3 min 08 s** | 1.2 GB |

A processor core counts as two CPUs, so "2 CPUs" can mean one core or two. The 20 runs used one; two make it much faster, with exactly the same outline.
- **"Solid":** at least 70% of the expert's bleed is about 9 mm thick or more. **We set this limit after seeing the results,** because the cases split clearly there. It describes these 20 cases and isn't a tested rule.
- **Our demo case is one of the 20,** and it has the best overlap of all 20 for both models (0.86 and 0.94). It was chosen for the demo because it's one clear, solid bleed, so it shows the model at its best.

## What it means for the product
1. **The 10-minute limit** (D133) is met on two full cores and missed on one. A server's "2 CPUs" are often one core, so until it's measured on the demo server, the demo shows results computed ahead of time, labelled "Precomputed".
2. **The research-use banner and the clinician's acknowledgement stay** on every result.
3. **Screens must never present "no bleed found" as a finding,** nor a volume without its outline over the scan.
4. **Not done yet:** the run time on the demo server, which we measure once the `shri-imaging-ai` container is there, and a licensed set of intracerebral bleeds.
