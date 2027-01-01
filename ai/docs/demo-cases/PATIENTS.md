# Stroke and cancer demo patients: cases, results and chart spec

For Anand, who owns the seed. Asked for by Vimal on 28 Dec 2026. **Everything here is invented** except the public, de-identified images (D131). Every AI result is **"Research use only, not for diagnosis"** (D133).

| Group | Patients | Already there | New | Image | AI result |
|---|---|---|---|---|---|
| Brain bleed | 10 | Lorraine Harrington | 9 | Head CT | Bleed outline and volume |
| Ischemic stroke | 2 | Leonard Haskins | 1 | None, text reports only | None |
| Breast cancer | 4 | Patricia Davis | 3 | Mammogram, two views | None |
| Lung cancer | 8 | None | 8 (sections 7 and 8) | Chest CT | Lung nodules, always computed ahead of time (D144) |

Gerald Whitaker (a bleed in 2022, text reports only) stays as he is and isn't counted. The lung patients are in sections 7 and 8.

## 1. How the ten bleed scans were chosen

**Rule: every case we had run whose overlap with the expert's outline is 0.60 or more.** We have run 23 of the set's 100 cases: 20 drawn at random and 3 picked by hand. Exactly ten pass, Lorraine's included.

**So these ten show the model at its best.** They say nothing about how often it's right. Over the 20 cases drawn at random, the middle overlap was 0.46 (`../stroke-ct/VALIDATION.md`), and 13 of the 23 cases below fail this rule.

Overlap is Dice: 1.0 is a perfect match, 0 is none. Model: TotalSegmentator `cerebral_bleed` 2.18.0, on a laptop with 2 CPUs. Data: Cepeda S, García-García S (2023), doi:10.5281/zenodo.8228847, CC BY 4.0.

| Case | Expert (mL) | Model (mL) | Overlap | Run time | How it was picked to run | Used for |
|---|---|---|---|---|---|---|
| 087 | 53.5 | 45.7 | **0.89** | 9 min 39 s (2 cores) | by hand | Marcus Delaney |
| 062 | 13.4 | 12.9 | **0.89** | 12 min 53 s | by hand | Ruth Ashworth |
| 036 | 37.7 | 37.5 | **0.86** | 12 min 45 s | by hand, then also drawn at random | Lorraine Harrington |
| 098 | 195.3 | 180.8 | **0.85** | 12 min 46 s | at random | Diane Kowalski |
| 076 | 195.6 | 137.2 | **0.79** | 12 min 48 s | at random | Samuel Adeyemi |
| 073 | 196.0 | 124.3 | **0.74** | 12 min 48 s | at random | Helen Marchetti |
| 019 | 7.6 | 4.2 | **0.69** | 13 min 28 s | at random | Owen Hadley |
| 095 | 62.5 | 36.5 | **0.64** | 13 min 20 s | by hand | Victor Lindqvist |
| 009 | 36.5 | 26.8 | **0.64** | 13 min 10 s | at random | Joyce Barrett |
| 090 | 64.7 | 51.8 | **0.63** | 13 min 18 s | at random | Raymond Ferrante |
| 060 | 14.4 | 11.4 | 0.55 | 13 min 01 s | at random | not used |
| 100 | 66.2 | 55.3 | 0.52 | 13 min 33 s | at random | not used |
| 078 | 65.3 | 54.3 | 0.46 | 12 min 42 s | at random | not used |
| 018 | 11.4 | 7.5 | 0.46 | 12 min 51 s | at random | not used |
| 047 | 34.6 | 50.4 | 0.42 | 12 min 48 s | at random | not used |
| 055 | 85.3 | 28.6 | 0.41 | 13 min 17 s | at random | not used |
| 007 | 3.1 | 4.0 | 0.32 | 13 min 08 s | at random | not used |
| 034 | 47.9 | 77.8 | 0.23 | 13 min 07 s | at random | not used |
| 057 | 65.9 | 56.6 | 0.23 | 12 min 52 s | at random | not used |
| 031 | 28.8 | 2.5 | 0.13 | 13 min 04 s | at random | not used |
| 045 | 0.4 | 44.3 | 0.01 | 12 min 48 s | at random | not used |
| 077 | 2.0 | 2.7 | 0.00 | 12 min 59 s | at random | not used |
| 030 | 0.0 | 0.0 | 0.00 | 13 min 16 s | at random | not used |

All 23 are listed, the poor ones too. Case 036 was run by hand first and then came up in the random draw as well; its random-draw run is shown.

**The model measures most of these bleeds too small** (for example 124 mL against 196 mL). The findings card already says thin or spread-out bleeds may be missed or under-measured. The charts below never quote a volume, so nothing on screen contradicts the scan.

## 2. Rules for every new chart

- **Names** are invented. Please run them through the seed's name rules, add the surnames to `RESERVED_SURNAMES`, and swap any that clash.
- **A rich chart:** 6 to 9 past visits with vital signs, 3 to 6 problems, allergies, current and stopped medicines with reasons, labs over time, surgeries, family and social history, and 2 to 4 imaging reports in text. Lorraine and Patricia are the models to follow.
- **The scan's report** describes what the scan shows, in the words given here. It has no volume, and says the outside scan came without the skull.
- **The patient was treated in hospital.** We saw them before and after, as with Lorraine. The CT is an outside study on the chart.
- **No blood thinner or NSAID** after a bleed, unless the chart gives the reason.
- **No demo visit today is required.** One or two may be booked in the coming week so they show in the schedule.
- **ICD-10 codes** are suggestions, to be checked against the loaded table.

## 3. The nine new bleed patients

| # | Patient | CT date | What the scan shows (report wording) | Cause and hospital course | Now |
|---|---|---|---|---|---|
| 1 | **Marcus Delaney**, 58, male. Case 087 | 14 Mar 2024 | Large, solid blood clot in the right temporal region, with a little blood in the nearby fissure | Burst right middle cerebral artery aneurysm (I60.11), clipped the same day. Nimodipine for 21 days | Mild left arm weakness (I69.054). High blood pressure, high cholesterol, former smoker. Yearly aneurysm imaging |
| 2 | **Ruth Ashworth**, 66, female. Case 062 | 2 Sep 2025 | One small, solid clot at the outer edge of the left temporal lobe | Bleed at the surface of the brain, cause put down to blood pressure (I61.1). No surgery | Word-finding trouble, improving (I69.120). High blood pressure, osteoarthritis (no NSAIDs), prediabetes |
| 3 | **Victor Lindqvist**, 52, male. Case 095 | 21 Nov 2023 | Clot in the midline between the frontal lobes, running into the left ventricle, with thin blood in the fissures | Burst anterior communicating artery aneurysm (I60.2), coiled. Drain for 9 days | Slower planning and memory (I69.01-). Back at work part time. High blood pressure, alcohol use now stopped |
| 4 | **Diane Kowalski**, 61, female. Case 098 | 9 May 2022 | Blood filling both side ventricles and the third ventricle, with blood at the base of the brain; the ventricles are enlarged | Burst aneurysm (I60.2), coiled. Drain, then a permanent shunt (Z98.2) | Walks with a cane, needs help with money and medicines. Depression, high blood pressure. Shunt checks |
| 5 | **Samuel Adeyemi**, 64, male. Case 076 | 17 Jan 2023 | Blood filling all the ventricles, with blood around the brainstem | Burst basilar artery aneurysm (I60.4), coiled. Six weeks in hospital, shunt (Z98.2) | Unsteady walking, double vision on looking left. Type 2 diabetes, high blood pressure, CKD stage 3a |
| 6 | **Helen Marchetti**, 57, female. Case 073 | 6 Aug 2024 | Blood filling all the ventricles, and thin blood around the brainstem and in both side fissures | Burst aneurysm (I60.6), coiled. Shunt (Z98.2). Long rehabilitation | Tiredness, slower thinking (I69.01-). Migraine history, hypothyroidism. Daughter is her caregiver |
| 7 | **Owen Hadley**, 47, male. Case 019 | 11 Feb 2025 | A small amount of blood in front of the brainstem; ventricles normal | Bleed around the midbrain with no aneurysm on two angiograms (I60.8). Home after 8 days | Full recovery. Asthma, anxiety about another bleed. No follow-up imaging needed |
| 8 | **Joyce Barrett**, 69, female. Case 009. **Breast cancer history** | 3 Oct 2023 | Blood at the base of the brain and in both side fissures; ventricles slightly enlarged | Burst left posterior communicating artery aneurysm (I60.32), clipped | Left eyelid droop, nearly gone. **Right breast cancer 2016**, stage IIA, lumpectomy, radiation, 5 years of letrozole finished in 2022, no recurrence (Z85.3). Osteopenia |
| 9 | **Raymond Ferrante**, 71, male. Case 090. **Colon cancer history** | 25 Jun 2024 | Thin blood spread through both side fissures, more on the right, and at the base of the brain | Burst right middle cerebral artery aneurysm (I60.11), coiled. Treated for vessel spasm | Mild memory trouble (I69.01-). **Colon cancer 2018**, stage II, right hemicolectomy, no chemotherapy, clear colonoscopy in 2023 (Z85.038). High blood pressure, BPH |

**To check with a clinician before the demo:** patients 4 to 6 have very large bleeds in the ventricles. People do survive these, but often with serious disability, so their charts must not read as an easy recovery.

## 4. The new ischemic stroke patient

**Theresa Vandermeer**, 74, female. No images, only text reports.

- **12 Nov 2024:** sudden trouble speaking and right-sided weakness for 70 minutes, sent by ambulance. Head CT: no bleeding. CT angiography: a clot in the left middle cerebral artery. Thrombolysis at 2 h 10 min, then the clot was removed. MRI on 13 Nov: a small new infarct in the left insula.
- **Cause:** atrial fibrillation, found during the stay (I63.412, I48.91).
- **Now:** mild aphasia, still improving with speech therapy (I69.320). Apixaban 5 mg twice daily since 26 Nov 2024, atorvastatin 40 mg, metoprolol succinate, lisinopril.
- **Also:** high blood pressure, high cholesterol, CKD stage 2, right knee osteoarthritis (acetaminophen only, because of the apixaban).
- **Labs:** creatinine and eGFR every 6 months (apixaban dosing), blood count yearly, LDL from 138 to 64 mg/dL.

## 5. The three new breast cancer patients

Mammograms from CBIS-DDSM (TCIA, CC BY 3.0), each with both views (CC and MLO). They were picked by hand: one clearly visible, spiculated mass, cancer proven by biopsy, both views present, and a readable side marker that matches the way the film is shown. P_00110 and P_00172 were tried and dropped, because a left breast is shown there the way a right one usually is. No AI is run on these images, and none is shown. The images are film mammograms from the 1990s, so the report calls them "outside films, digitized".

| # | Patient | Image | What the mammogram shows (from the collection's own labels) | Course | Now |
|---|---|---|---|---|---|
| 1 | **Nadia Rosenthal**, 54, female | P_00039, right | Irregular, spiculated mass; density B; BI-RADS 5 | Diagnosed Feb 2025 (C50.911), stage IIA, ER and PR positive, HER2 negative. Lumpectomy, chemotherapy (Apr to Jul 2025), radiation 24 Sep to 7 Nov 2025 | On letrozole. Mild numbness in the feet after chemotherapy. Genetic test negative |
| 2 | **Carol Hendricks**, 63, female | P_00051, left | Irregular, spiculated mass; density B; BI-RADS 5 | Diagnosed Aug 2023 (C50.912), stage IA, ER positive. Lumpectomy and radiation | On anastrozole, osteoporosis treated with alendronate. Type 2 diabetes, high blood pressure |
| 3 | **Beatriz Salcedo**, 49, female | P_01671, left | Irregular, spiculated mass; density B; BI-RADS 5 | Diagnosed Sep 2026 (C50.912). Invasive ductal carcinoma, ER and PR positive, HER2 negative (Z17.0), stage IIB: one left armpit lymph node, found on ultrasound, positive on biopsy. Chemotherapy before surgery has started | In treatment: blood counts before each cycle, nausea plan, port in place. Oncology leads; we follow blood pressure and mood |

**Report codes** (LOINC 2.83): `26348-3` for a right diagnostic mammogram, `26347-5` for a left one, `26346-7` for both breasts.

**To check with a clinician before the demo:** Beatriz's stage and receptors (added 30 Dec) and Nadia's treatment dates.

Beatriz is the one patient in active treatment, so the demo has a current cancer case and not only survivors.

## 6. What Anand gets for each image

One folder per case, in the private image store and never in this repository:

- the scan as DICOM, with a new header holding no identifier, date or institution;
- for bleeds, the AI's outline as a DICOM segmentation in its own series;
- the `manifest.json` entry in the format `seed/cases.py` reads today: UIDs, SHA-256, sizes, credit and changes;
- the result for `Precomputed`: model, version, licence, seconds and volume.

**Folder names for `CASES`** follow the source case, so a changed patient name doesn't move a file: `bleed-087`, `bleed-062`, `bleed-095`, `bleed-098`, `bleed-076`, `bleed-073`, `bleed-019`, `bleed-009`, `bleed-090`, `mammo-00039`, `mammo-00051`, `mammo-01671`. The three mammogram cases have no `precomputed` and no overlay.

**`Precomputed` for the nine bleeds:** kind `bleed`, `TotalSegmentator cerebral_bleed`, 2.18.0, Apache-2.0, then seconds and mL:

| Folder | Seconds | mL |
|---|---|---|
| `bleed-087` | 579 | 45.68 |
| `bleed-062` | 773 | 12.87 |
| `bleed-095` | 800 | 36.45 |
| `bleed-098` | 766 | 180.77 |
| `bleed-076` | 768 | 137.20 |
| `bleed-073` | 769 | 124.26 |
| `bleed-019` | 808 | 4.24 |
| `bleed-009` | 791 | 26.76 |
| `bleed-090` | 798 | 51.81 |

**Order matters.** The seed refuses a manifest that lists a case it doesn't know, so the new manifest goes on a server only together with the release that has these cases.

**All 12 are ready** (28 Dec): every image compared with its source, pixel for pixel; no name, date, institution or private tag; no burned-in text except the film's own side and view markers on the mammograms.

**Space:** about 16 to 20 MB per head CT with its outline, and about 45 to 51 MB per mammogram pair; about 310 MB for all 12, and the servers keep each study twice (image store and file store).

## 7. The lung cancer patients, first four (1 Jan 2027, D144)

Chest CTs from LIDC-IDRI (TCIA, CC BY 3.0). **Chosen by size only, before any run:** of the eight scans on #873, the four with the fewest slices. All four are shown, whatever the model did.

**The model was trained partly on this collection**, so a good result shows that the software runs and says nothing about accuracy (D144). Model: TotalSegmentator `lung_nodules` 2.18.0 on a laptop with 2 CPUs. "Marked by" counts the four radiologists who outlined nodules for the collection.

| Case | Radiologists marked | Radiologists (mL) | Model (mL) | Overlap | What the model found | Run time |
|---|---|---|---|---|---|---|
| 0163 | One mass, by 4 of 4 | 5.5 | 3.3 | 0.74 | The mass | 11 min 15 s |
| 0267 | A large mass, by 3 of 4; a 6 mm nodule, by 2 of 4 | 18.3 | 11.9 | 0.78 | Both, and a 3 mm speck that no radiologist marked | 18 min 23 s |
| 0610 | A nodule, by 4 of 4; a 6 mm nodule, by 2 of 4 | 0.8 | 0.4 | 0.67 | Both | 22 min 40 s |
| 0905 | One nodule, by 4 of 4 | 0.9 | 0.6 | 0.72 | The nodule, and a 3 mm speck that no radiologist marked | 12 min 12 s |

**Everything is measured too small:** the model gives about 60% of the radiologists' volume. The card's fixed limit "may measure too small" covers this. The radiologists' volume is what at least half of them outlined.

**What the scans don't say:** the collection doesn't tell us here whether a nodule was cancer. In these charts the diagnosis comes from an invented biopsy, never from the scan's report and never from the AI.

| # | Patient | CT date | What the scan shows (report wording) | Diagnosis and course | Now |
|---|---|---|---|---|---|
| 1 | **Yvonne Hartigan**, 57, female. Case 0163, with contrast | 18 Mar 2025 | A solid mass at the base of the left lung, toward the front, against the outer chest wall. No other nodule is described | Found after six weeks of cough. Biopsy Mar 2025: adenocarcinoma. Left upper lobe removed Apr 2025 (the mass was in its lowest part, the lingula), lymph nodes clear, stage IB. No chemotherapy | No sign of it coming back (Z85.118, Z90.2). Former smoker, quit 2011. High blood pressure, hypothyroidism. Mild ache at the scar |
| 2 | **Estelle Pomeroy**, 71, female. Case 0267, without contrast | 6 Aug 2024 | A large solid mass in the right lower lobe, at the back, against the chest wall. A tiny, hardened (calcified) nodule in the right upper lobe | Found on a scan for weight loss. Biopsy Aug 2024: squamous cell carcinoma. Right lower lobe removed Sep 2024, lymph nodes clear, stage IIB. Four rounds of chemotherapy, Nov 2024 to Jan 2025 | No sign of it coming back (Z85.118, Z90.2). COPD, short of breath on stairs. Mild hearing loss after chemotherapy. Quit smoking at diagnosis. Osteoporosis |
| 3 | **Desmond Brannigan**, 68, male. Case 0610, without contrast | 10 Feb 2026 | A small solid nodule at the top of the right lung, at the back. A very small nodule on the left side | Biopsy Feb 2026: adenocarcinoma (C34.11), stage IA. His lungs were too weak for surgery, so five sessions of focused radiation, Mar 2026 | The treated spot has shrunk to a scar (Z85.118, Z92.3). The small left nodule is unchanged on two later scans. Severe COPD on inhalers, coronary artery disease, still smoking a little and working on quitting |
| 4 | **Anita Deshpande**, 62, female. Case 0905, with contrast | 6 Oct 2026 | A solid nodule at the back of the right lung, beside the spine. No other nodule is described | Never smoked. Biopsy Oct 2026: adenocarcinoma (C34.31). Right lower lobe removed 4 Nov 2026; one lymph node inside the lung had cancer, stage IIB (C77.1). EGFR change found | **In treatment:** chemotherapy every 3 weeks since 16 Dec 2026, then a daily tablet (osimertinib) is planned. Blood counts before each round. Oncology leads; we follow type 2 diabetes, blood pressure and mood |

**For the seed**

- **Section 2's rules apply,** with one change: these scans are whole, so the report doesn't say anything was removed.
- **No size or volume in any chart text,** the radiologists' numbers included. The card shows the model's numbers, and they are often too small.
- **Later scans are text only,** and say what changed in words ("unchanged", "smaller"). Patients 1 and 2: a chest CT every 6 months. Patient 3: at 3 and 9 months after radiation.
- **Reports name what the radiologists marked, also where the model missed it,** so the page shows a real gap and not a mistake in the chart.
- **Report codes** (LOINC 2.83): `24628-0` (CT Chest W contrast IV) for 0163 and 0905, `106845-1` (CT Chest WO contrast IV) for 0267 and 0610. All the ICD-10 codes here are in our loaded table.
- **Sex:** the source files give it for 0163 and 0267. For 0610 and 0905 it was read from the pictures.

**To check with a clinician before the demo:** which lobe patients 1 and 4 had it in (the scans show the place, not the lobe border clearly), the four stages, and Anita's treatment dates.

**Images, all four ready** (1 Jan): folders `lung-0163`, `lung-0267`, `lung-0610` and `lung-0905`, in the private image store only, about 350 MB with their outlines. Every picture was compared with its source, pixel for pixel; no name, age, sex, date, institution or private tag is left.

- **Credit,** on every place an image or result is shown: *Armato SG III, et al. Data From LIDC-IDRI. The Cancer Imaging Archive, 2015. doi:10.7937/K9/TCIA.2015.LO9QL9SX, CC BY 3.0*, with the changes: values stored as Hounsfield units and limited to -1024 to 3071, and a new DICOM header.
- **Case 0267 was scanned in three overlapping passes.** Only the main pass is used, 133 of 150 slices. The 17 left out are the lowest ones. This is in its credit as a change.

**`Precomputed`:** kind `lung`, `TotalSegmentator lung_nodules`, 2.18.0, Apache-2.0, then:

| Folder | Seconds | Nodules | Each one: longest diameter in mm, volume in mL |
|---|---|---|---|
| `lung-0163` | 675 | 1 | 19.3, 3.26 |
| `lung-0267` | 1103 | 3 | 31.3, 11.78; 4.8, 0.08; 2.6, 0.01 |
| `lung-0610` | 1360 | 2 | 10.1, 0.37; 5.1, 0.06 |
| `lung-0905` | 732 | 2 | 11.3, 0.57; 2.9, 0.01 |

The diameter is the longest line across the outline on any one slice. The two 3 mm specks stay in the lists: the contract counts every nodule the model outlined, and leaving them out would hide false alarms.

The other four (0377, 0493, 0811 and 0875) are in section 8.

## 8. The lung cancer patients, last four (1 Jan 2027, D144)

Section 7's rules, model, credit and warnings apply unchanged. These are the other four scans on #873.

| Case | Radiologists marked | Radiologists (mL) | Model (mL) | Overlap | What the model found | Run time |
|---|---|---|---|---|---|---|
| 0377 | One nodule, by 4 of 4; a 7 mm nodule, by 3 of 4; an 8 mm nodule, by 1 of 4 | 2.0 | 1.2 | 0.72 | The main nodule only. **It missed the 7 mm and the 8 mm one** | 18 min 7 s |
| 0875 | One nodule, by 4 of 4; an 11 mm spot, by 1 of 4 | 1.7 | 1.1 | 0.77 | The main nodule, and a 3 mm speck that no radiologist marked. **It missed the 11 mm spot** | 10 min 42 s |
| 0493 | A mass, by 3 of 4; a 6 mm nodule, by 3 of 4 | 8.4 | 6.9 | 0.84 | Both | 12 min 29 s |
| 0811 | One partly solid nodule, by 4 of 4 | 8.6 | 4.5 | 0.68 | The nodule, mostly its solid part | 16 min 32 s |

**Again everything is measured too small,** by about a fifth to a half. Over all eight scans the model found every main nodule, missed two small ones on 0377 and one spot on 0875, and added three specks that no radiologist marked.

Marks of 5 mm or less made by only one or two radiologists are left out of this table (0875 and 0811).

| # | Patient | CT date | What the scan shows (report wording) | Diagnosis and course | Now |
|---|---|---|---|---|---|
| 5 | **Leland Ostrowski**, 66, male. Case 0377, with contrast | 20 May 2025 | A solid nodule in the left upper lobe, next to the fissure. A small nodule just behind it, and another at the front of the left lung | Found on a yearly lung screening scan. Biopsy Jun 2025: adenocarcinoma (C34.12), stage IA. Part of the left upper lobe removed Jul 2025, lymph nodes clear. No chemotherapy | No sign of it coming back (Z85.118, Z90.2). The two small nodules are unchanged on two later scans. Former smoker, quit 2018. High cholesterol, enlarged prostate |
| 6 | **Noreen Kilbride**, 59, female. Case 0875, with contrast | 14 Jan 2026 | A solid nodule in the right upper lobe. A small, faint spot toward the back of the left lung, to be followed | Found by chance on a scan after a fall. Biopsy Feb 2026: adenocarcinoma (C34.11), stage IA. Right upper lobe removed Mar 2026, lymph nodes clear. No chemotherapy | No sign of it coming back (Z85.118, Z90.2). The left spot was gone on the next scan. Never smoked. Asthma, migraine |
| 7 | **Cedric Pendergast**, 74, male. Case 0493, with contrast | 9 Jun 2026 | A large solid mass in the right lower lobe, beside the spine and the gullet. A very small nodule at the base of the left lung | Found after coughing up blood. Biopsy Jun 2026: squamous cell carcinoma (C34.31), lymph nodes in the middle of the chest involved (C77.1), stage IIIA, no surgery. Radiation with weekly chemotherapy, Jul to Aug 2026 | **In treatment:** durvalumab every 4 weeks since Sep 2026, for a year. The mass is smaller, the small nodule unchanged. Thyroid and lungs watched for side effects. COPD, high blood pressure, quit smoking in June |
| 8 | **Ignacio Solberg**, 69, male. Case 0811, with contrast | 8 Dec 2026 | A partly solid nodule at the back of the right upper lobe, against the chest wall. No other nodule is described | Found after a chest infection that left a shadow on the X-ray. Biopsy 17 Dec 2026: adenocarcinoma (C34.11), stage IB before surgery | **Newly diagnosed:** surgery planned for 20 Jan 2027, lung function test and heart check first. Type 2 diabetes, former smoker, quit 2009. Worried, and his daughter comes to the visits |

**For the seed**

- **Reports name the small nodules too,** in words and without a size, also where the model missed them. Patients 5 and 6 are the two where the page shows a real miss.
- **Report code:** `24628-0` (CT Chest W contrast IV) for all four.
- **Sex:** the source files give it for 0875 and 0811. For 0377 and 0493 it was read from the pictures.
- **Contrast:** the source files name it for 0377 and 0493. For 0875 and 0811 it was read from the pictures.

**To check with a clinician before the demo:** the lobe for patients 5 and 8 (both sit close to the fissure), the four stages, patient 7's treatment dates, and whether 0493 shows a little fluid at the back of the right lung, which the report would then mention.

**`Precomputed`:** as in section 7.

| Folder | Seconds | Nodules | Each one: longest diameter in mm, volume in mL |
|---|---|---|---|
| `lung-0377` | 1087 | 1 | 16.6, 1.15 |
| `lung-0875` | 642 | 2 | 13.5, 1.11; 3.3, 0.01 |
| `lung-0493` | 749 | 2 | 24.5, 6.80; 4.7, 0.05 |
| `lung-0811` | 992 | 1 | 25.9, 4.50 |

**Images:** folders `lung-0377`, `lung-0493`, `lung-0811` and `lung-0875`, in the private image store only. Checked like the first four: every picture matches its source and no identifying tag is left.

**Space:** these four are about 620 MB and all eight about 960 MB, and a server keeps each study twice. So the first four need about 0.7 GB on a server and these four another 1.2 GB. **They go to a server only when it stays above its free-space limit afterwards;** until then the first four are enough for the demo.
