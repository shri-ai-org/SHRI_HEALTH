"""The other four new patients of Vimal's chart spec (PR #870, ``ai/docs/demo-cases/PATIENTS.md``
sections 2, 4, 5 and 6): Theresa Vandermeer, an ischemic stroke from atrial fibrillation with
text reports only, and the three breast cancer patients, Nadia Rosenthal, Carol Hendricks and
Beatriz Salcedo, each with an outside mammogram whose images are a DICOM case (``cases.py``,
folders ``mammo-00039``, ``mammo-00051`` and ``mammo-01671``), with no AI result.

**All clinical content here is synthetic demo data** (D12, D112): invented people with invented
stories that fit their codes, medicines, results and notes, written from public sources only
(NINDS, NCI, CDC, VA/DoD, FDA labels; D127), never AHA/ASA, ASCO or NCCN text, and not clinical
advice or a clinician's review. The names are realistic and invented, and pass the seed's name
rules (``names.py``).

Two rules that never bend here (Anand, 29 Dec), as in ``bleeds.py``:

1. **No lesion volume in any chart text:** no note, report, problem, reason or instruction
   quotes a volume, and the mammogram reports give no size either, so nothing on screen
   contradicts the image.
2. **No real image, manifest or analysis file in the repository**, not even as a test fixture.
   The mammograms stay in Vimal's private cases folder on each demo server, which ``cases.py``
   reads only at run time through ``SEED_CASES_DIR``. These charts are text only; the tests
   build synthetic DICOM files of their own. No AI is run on the mammograms, and none is shown.

- **Theresa Vandermeer, 74** (section 4): on 12 November 2024 she came to her booked visit 70
  minutes after sudden trouble speaking and right-sided weakness began; the demo doctor called
  911 and she went by ambulance to the outside hospital (``stroke.HOSPITAL``): head CT, no
  bleeding; CT angiography, a clot in the left middle cerebral artery; thrombolysis at 2 h 10
  min, then the clot removed; MRI on 13 November, a small new infarct in the left insula.
  Atrial fibrillation found during the stay. Apixaban 5 mg twice daily since 26 November 2024
  (the FDA label's dose criteria checked in the note), atorvastatin 40 mg, metoprolol succinate
  and lisinopril; naproxen stopped for good when apixaban started (acetaminophen only for her
  right knee). Mild aphasia, still improving with speech therapy. Her three imaging reports are
  outside studies, text only (no image).
- **The breast cancer patients** (section 5): each found a lump, was sent for a diagnostic
  mammogram at the outside hospital's breast center, and the report says what the collection's
  own labels say, in its words ("outside films, digitized"; craniocaudal and mediolateral
  oblique views of the side given; density B; an irregular, spiculated mass; BI-RADS 5). Nadia
  (right, February 2025, stage IIA, ER and PR positive, HER2 negative) and Carol (left, August
  2023, stage IA, ER positive) are survivors on an aromatase inhibitor; Beatriz (left, September
  2026, invasive ductal carcinoma, stage IIB, ER and PR positive, HER2 negative, one armpit
  lymph node positive: Vimal's addition on #944, invented and provisional until a clinician has
  looked at it) is in chemotherapy before surgery, which the outside oncology practice leads,
  while the demo doctor follows her blood pressure and mood. The outside mammogram's code is one
  breast's diagnostic mammogram (26348-3 right, 26347-5 left; Vimal on #944, from the LOINC 2.83
  table on the demo stack); the yearly ones after treatment are both breasts' (26346-7).
- **Visits** go through the history's own helpers (``cohort._patient``), by the demo doctor at
  the main office; the last one counts back from the demo day, more than 30 days before it, and
  the revisit booked after it is more than 30 days ahead, so the server check's "4 and 4"
  (demo.doctor's visits 30 days either side) is unchanged. None is booked in the coming week,
  and none of them is on today's list (``demo.TODAYS_VISITS``). No visit shares a day with
  another seeded visit except Theresa's two the spec fixes (the stroke on 12 November 2024 and
  the apixaban start on 26 November 2024); a fulfilled visit doesn't block the calendar, so both
  are written. **Allergies** (Beatriz has none: a "no known allergies" statement, as
  ``stroke.py`` writes it), **family history, alcohol use and surgeries** go through
  ``fhir_store``, as ``bleeds.py`` writes them. **Labs** as pack 2's, never quoted by the visit
  that ordered them.
- **Codes:** ICD-10-CM FY2026 and RxNorm (2 Nov 2026) as pinned, each checked against the CMS
  and NLM release files on 30 Dec 2026; the spec's ICD-10 codes (I63.412, I48.91, I69.320,
  C50.911, C50.912) are all in the table. SNOMED CT isn't loaded (Q8), so the allergy reactions
  and surgeries reuse ``history.py``'s codes or are text only.

As shri_migrator, in the demo clinic, as the demo doctor, after ``bleeds``. Fixed IDs: the demo
layer's patient and past-visit kinds (n 32 to 35, their visits 321 to 359), pack 2's order,
report, acknowledgement and future-booking kinds (4001 onward for the labs, 4501 onward for the
imaging; the booking's n is the patient's), and the outside hospital of ``stroke.py``
(``RESULT_ORG`` n 4). No new kind. A patient whose first past booking exists is skipped, so a
second run changes nothing.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A
from app.db import fhir_store as fs
from app.db.models import MAPPERS, systems
from app.db.models.admin.orders import ResultAcknowledgement
from app.db.seed import cohort, demo, results, starter
from app.db.seed.bleeds import (
    AUNT,
    BROTHER,
    CALCIUM_D,
    FATHER,
    HIVES,
    HOSPITAL_TEAM,
    LETROZOLE_2_5,
    MOTHER,
    NAPROXEN_500,
    NAUSEA,
    ONCOLOGY,
    RASH,
    SISTER,
    _text,
)
from app.db.seed.cohort import (
    AFTER,
    COHORT_ORDER,
    COHORT_REPORT,
    POC,
    RESULT_ACK,
    CohortPatient,
    Lab,
    ListMedication,
    Problem,
    Visit,
    age_on,
    egfr_2021,
)
from app.db.seed.demo import CLINIC_ZONE, P_PHARMACY, PAST_APPOINTMENT, PATIENT, PHARMACY_ID
from app.db.seed.history import (
    ALCOHOL,
    DOCTOR,
    DOCTOR_USER,
    DR_GREENE,
    EX_SMOKER,
    NEVER_SMOKED,
    NON_DRINKER,
    OCCASIONAL_DRINKER,
    Allergy,
    Relative,
    Surgery,
    _as_user,
    _exists,
    _noon,
    icd,
    rx,
    sct,
)
from app.db.seed.starter import sid
from app.db.seed.stroke import (
    ACETAMINOPHEN_500,
    AMLODIPINE_5,
    APIXABAN_5,
    ATORVASTATIN_20,
    ATORVASTATIN_40,
    CT_HEAD,
    CTA_HEAD_NECK,
    E78_5,
    HOSPITAL,
    HOSPITAL_NAME,
    I10,
    I48_91,
    LISINOPRIL_10,
    LISINOPRIL_20,
    MR_BRAIN,
    NO_KNOWN_ALLERGY,
    R29_810,
    SERTRALINE_50,
    Z79_01,
    Scan,
    _cbc,
    _encounter,
)

M = MAPPERS
D, T = dt.date, dt.time
#: The first order and report numbers of the labs and of the imaging (``COHORT_ORDER`` and
#: ``COHORT_REPORT``): after pack 2's (1 to about 60), the stroke patients' (2001 onward) and the
#: bleed patients' (3001 onward); acknowledgements take the same numbers.
LAB_FIRST, SCAN_FIRST = 4001, 4501
#: The mammograms (``results.LOINC``): one breast's diagnostic mammogram for the outside one
#: that found the cancer (Vimal on #944, from the LOINC 2.83 table on the demo stack), and both
#: breasts' for the yearly one after treatment.
MAMMOGRAM, DXA, CHEST_XR = "26346-7", "38268-9", "36643-5"
MAMMOGRAM_SIDE = {"right": "26348-3", "left": "26347-5"}

# --------------------------------------------------------------------------------------- codes
I63_412 = icd("I63.412", "Cerebral infarction due to embolism of left middle cerebral artery")
I69_320 = icd("I69.320", "Aphasia following cerebral infarction")
I12_9 = icd("I12.9", "Hypertensive chronic kidney disease with stage 1 through stage 4 chronic "
                     "kidney disease, or unspecified chronic kidney disease")
N18_2 = icd("N18.2", "Chronic kidney disease, stage 2 (mild)")
M17_11 = icd("M17.11", "Unilateral primary osteoarthritis, right knee")
R47_01 = icd("R47.01", "Aphasia")
R53_1 = icd("R53.1", "Weakness")
C50_911 = icd("C50.911", "Malignant neoplasm of unspecified site of right female breast")
C50_912 = icd("C50.912", "Malignant neoplasm of unspecified site of left female breast")
Z17_0 = icd("Z17.0", "Estrogen receptor positive status [ER+]")
Z79_811 = icd("Z79.811", "Long term (current) use of aromatase inhibitors")
G62_0 = icd("G62.0", "Drug-induced polyneuropathy")
Z92_21 = icd("Z92.21", "Personal history of antineoplastic chemotherapy")
M85_89 = icd("M85.89", "Other specified disorders of bone density and structure, multiple "
                       "sites")
M81_0 = icd("M81.0", "Age-related osteoporosis without current pathological fracture")
E11_9 = icd("E11.9", "Type 2 diabetes mellitus without complications")
F43_23 = icd("F43.23", "Adjustment disorder with mixed anxiety and depressed mood")
Z95_828 = icd("Z95.828", "Presence of other vascular implants and grafts")
N63_10 = icd("N63.10", "Unspecified lump in the right breast, unspecified quadrant")
N63_20 = icd("N63.20", "Unspecified lump in the left breast, unspecified quadrant")
R03_0 = icd("R03.0", "Elevated blood-pressure reading, without diagnosis of hypertension")
Z00_00 = icd("Z00.00", "Encounter for general adult medical examination without abnormal "
                       "findings")
Z00_01 = icd("Z00.01", "Encounter for general adult medical examination with abnormal findings")
#: Relatives' conditions (family history), ICD-10-CM as the history's.
I21_9 = icd("I21.9", "Acute myocardial infarction, unspecified")
I63_9 = icd("I63.9", "Cerebral infarction, unspecified")
C50_919 = icd("C50.919", "Malignant neoplasm of unspecified site of unspecified female breast")
#: RxNorm SCD products (RxNorm 2 Nov 2026), with their ingredients, each checked in the
#: release's RXNCONSO on 30 Dec 2026; the rest are ``stroke.py``'s, ``bleeds.py``'s and
#: ``cohort.py``'s.
METFORMIN_500 = cohort.METFORMIN_500                                          # ingredient 6809
GLIPIZIDE_5 = cohort.GLIPIZIDE_5                                              # 4821
METOPROLOL_ER_25 = rx("866427", "24 HR metoprolol succinate 25 MG Extended Release Oral "
                                "Tablet")                                     # 6918
ANASTROZOLE_1 = rx("199224", "anastrozole 1 MG Oral Tablet")                  # 84857
ALENDRONATE_70 = rx("904431", "alendronic acid 70 MG Oral Tablet")            # 46041
ONDANSETRON_8 = rx("312086", "ondansetron 8 MG Oral Tablet")                  # 26225
PROCHLORPERAZINE_10 = rx("198365", "prochlorperazine 10 MG Oral Tablet")      # 8704
NORETHINDRONE_0_35 = rx("198042", "norethindrone 0.35 MG Oral Tablet")        # 7514
#: Body sites (SNOMED CT, as ``history.py``; unverified, Q8).
LEFT_BREAST = sct("80248007", "Left breast")
AXILLARY_NODE = sct("68171009", "Axillary lymph node")


@dataclass(frozen=True)
class ChartPatient:
    chart: CohortPatient
    scans: tuple[Scan, ...]
    #: Empty: a "no known allergies" statement instead (``stroke.NO_KNOWN_ALLERGY``).
    allergies: tuple[Allergy, ...]
    family: tuple[Relative, ...]
    surgeries: tuple[Surgery, ...]
    #: The alcohol answer: a SNOMED CT code, or the patient's own words.
    alcohol: fs.Coded | str


#: Birth dates: each spec age holds on the demo day (December 2026 into the spring).
BORN = {32: D(1952, 8, 14), 33: D(1972, 6, 18), 34: D(1963, 7, 2), 35: D(1977, 10, 3)}
FEMALE = {32, 33, 34, 35}


def _bmp(n: int, day: dt.date, glucose: str, bun: str, creatinine: str, potassium: str
         ) -> tuple[tuple[str, str], ...]:
    """A basic metabolic panel whose eGFR is the CKD-EPI 2021 equation (NIDDK) at the age on
    the draw day."""
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", glucose), ("3094-0", bun), ("2160-0", creatinine), ("2951-2", "139"),
            ("2823-3", potassium), ("2075-0", "103"), ("2028-9", "25"), ("17861-6", "9.4"),
            ("98979-8", str(egfr)))


def _cmp(n: int, day: dt.date, creatinine: str, albumin: str, alt: str, ast: str
         ) -> tuple[tuple[str, str], ...]:
    """A comprehensive metabolic panel (the liver tests with the basic panel)."""
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", "92"), ("3094-0", "12"), ("2160-0", creatinine), ("2951-2", "140"),
            ("2823-3", "4.1"), ("2075-0", "102"), ("2028-9", "26"), ("17861-6", "9.5"),
            ("2885-2", "7.1"), ("1751-7", albumin), ("1975-2", "0.6"), ("6768-6", "74"),
            ("1742-6", alt), ("1920-8", ast), ("98979-8", str(egfr)))


def _hba1c(value: str) -> tuple[tuple[str, str], ...]:
    return (("4548-4", value),)


def _uacr(value: str) -> tuple[tuple[str, str], ...]:
    return (("9318-7", value),)


def _vitamin_d(value: str) -> tuple[tuple[str, str], ...]:
    return (("62292-8", value),)


def _outside_mammogram(ordered: int, day: dt.date, side: str, reason: str) -> Scan:
    """The case's mammogram: the outside breast center's, in the collection's own words
    (PATIENTS.md section 5), read 3 hours after it was done; no size."""
    return Scan(ordered, MAMMOGRAM_SIDE[side], (day, T(9, 0)), dt.timedelta(hours=3), reason,
                (f"Technique: outside films, digitized: diagnostic mammogram of the {side} "
                 "breast, craniocaudal (CC) and mediolateral oblique (MLO) views.",
                 "Findings: density B (scattered areas of fibroglandular density). An "
                 f"irregular, spiculated mass in the {side} breast."),
                f"Irregular, spiculated mass in the {side} breast. BI-RADS 5: highly "
                "suggestive of malignancy; biopsy recommended.", HOSPITAL)


def _after_treatment_mammogram(ordered: int, day: dt.date, side: str, reason: str) -> Scan:
    return Scan(ordered, MAMMOGRAM, (day, T(9, 0)), dt.timedelta(hours=4), reason,
                ("Technique: bilateral diagnostic mammogram, craniocaudal and mediolateral "
                 "oblique views.",
                 f"Findings: expected changes after lumpectomy and radiation in the {side} "
                 "breast: a scar and mild skin thickening. No suspicious mass, calcifications "
                 "or architectural distortion in either breast."),
                "Expected changes after treatment; no sign of recurrence. BI-RADS 2: benign. "
                "Mammogram again in a year.")


def _dxa(ordered: int, day: dt.date, reason: str, findings: str, impression: str) -> Scan:
    return Scan(ordered, DXA, (day, T(9, 0)), dt.timedelta(hours=6), reason,
                ("Technique: DXA of the lumbar spine (L1-L4) and both hips.",
                 f"Findings: {findings}"), impression)


def patients(anchor: dt.date | None = None) -> tuple[ChartPatient, ...]:
    """The four patients, in the spec's order. ``anchor`` (the demo day when None) places each
    one's last visit and the age its kidney function is computed at."""
    a = anchor or cohort.demo_day()
    return (_theresa(a), _nadia(a), _carol(a), _beatriz(a))


# ---------------------------------------------------------------- 32 Theresa Vandermeer, 74
def _theresa(a: dt.date) -> ChartPatient:
    """An embolic left middle cerebral artery stroke on 12 November 2024, thrombolysis then
    thrombectomy; a small left insular infarct on the MRI of 13 November; atrial fibrillation
    found in hospital; apixaban since 26 November 2024. Mild aphasia, still improving.
    Hypertension with CKD stage 2, high cholesterol, right knee osteoarthritis (acetaminophen
    only, because of the apixaban)."""
    n, stroke_day = 32, D(2024, 11, 12)
    visits = (
        Visit(D(2023, 5, 2), "Blood pressure and cholesterol",
              "Takes lisinopril 10 mg every morning. Home readings in the 140s over 80s. Walks "
              "most days. Takes naproxen for the right knee a few times a week.",
              "Blood pressure 146/84. Regular pulse, rate 74. Right knee crepitus, no "
              "effusion.",
              "Hypertension above goal. Right knee osteoarthritis. Cholesterol not checked for "
              "3 years.",
              "Lipid panel, metabolic panel and urine albumin/creatinine after the visit. Use "
              "naproxen as little as possible (blood pressure and kidneys). Revisit in 6 "
              "months.",
              "Keep your blood pressure log. Try acetaminophen for the knee first.",
              (I10, M17_11), ("146/84", 74, "150", "98.2", 16), revisit_months=6),
        Visit(D(2023, 11, 1), "Blood pressure and kidney follow-up",
              "Home readings still in the 140s over 80s. Knee about the same.",
              "Blood pressure 144/86. LDL 138 mg/dL and urine albumin/creatinine 45 mg/g in "
              "May.",
              "Hypertension above goal. Albumin in the urine, to be confirmed. High "
              "cholesterol.",
              "Increase lisinopril from 10 to 20 mg (blood pressure and the urine albumin). "
              "Repeat urine albumin/creatinine and metabolic panel after the visit. Diet for "
              "the cholesterol first, as she prefers. Revisit in 6 months.",
              "Take lisinopril 20 mg every morning.",
              (I10, E78_5), ("144/86", 76, "151", "98.3", 16), revisit_months=6),
        Visit(D(2024, 5, 7), "Blood pressure, kidney and cholesterol follow-up",
              "Home readings in the 130s over 80s on lisinopril 20 mg. Cut down on cheese and "
              "red meat.",
              "Blood pressure 134/80. Urine albumin/creatinine 41 mg/g in November, the second "
              "raised result 6 months apart; creatinine 0.90 mg/dL.",
              "Chronic kidney disease stage 2 (albumin in the urine on two tests, kidney "
              "function normal for age) with hypertension. High cholesterol despite diet.",
              "Atorvastatin 20 mg started: LDL 138 mg/dL last May on diet alone, with kidney "
              "disease and hypertension. Lisinopril 20 mg continues. Baseline lipid panel, "
              "metabolic panel and blood count after the visit. Revisit in 6 months.",
              "Take atorvastatin 20 mg at bedtime.",
              (I12_9, N18_2, E78_5), ("134/80", 72, "149", "98.2", 16), revisit_months=6),
        Visit(stroke_day, "Sudden trouble speaking and right-sided weakness",
              "Her husband brought her to her booked 09:30 visit: at 08:20, at breakfast, she "
              "suddenly couldn't get her words out and her right arm and leg felt weak; it "
              "hasn't passed.",
              "Blood pressure 168/92. Irregular pulse, rate 96. Alert. Halting, effortful "
              "speech with wrong words; understands and follows commands. Right arm drifts, "
              "right leg weak, mild right facial droop.",
              "Sudden aphasia and right-sided weakness for 70 minutes: a stroke until shown "
              "otherwise. An irregular pulse, new.",
              "911 called at 09:32. Head CT without contrast and CT angiography of the head "
              f"and neck ordered for her arrival at the emergency department of {HOSPITAL_NAME}"
              "; transferred by ambulance at 09:45. Symptoms began at 08:20. No aspirin given.",
              "You are going to the emergency department by ambulance.",
              (R47_01, R53_1, R29_810), ("168/92", 96, "148", "98.4", 18)),
        Visit(D(2024, 11, 26), "Hospital follow-up after a stroke",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (12 to 18 November 2024). Head CT: no bleeding. CT angiography: "
              "a clot in the left middle cerebral artery. Thrombolysis at 2 hours 10 minutes "
              "after the symptoms began, then the clot was removed (thrombectomy). Brain MRI on "
              "13 November: a small new infarct in the left insula. Atrial fibrillation found "
              "on the heart monitor during the stay; the hospital's plan was apixaban from "
              "today. Atorvastatin raised to 40 mg and metoprolol succinate 25 mg started. "
              "Speech therapy started: words come slowly, she understands well. Right arm and "
              "leg strength back to normal.",
              "Irregular pulse, rate 76. Blood pressure 132/78. Weight 66 kg. Fluent speech "
              "with word-finding pauses; names 4 of 5 objects; follows commands. Right arm and "
              "leg strength 5/5. Creatinine 0.92 mg/dL (May 2024).",
              "Embolic stroke of the left middle cerebral artery (small left insular infarct), "
              "treated with thrombolysis and thrombectomy; cause: atrial fibrillation, new. "
              "Mild aphasia, improving. Hypertension with CKD stage 2. Right knee "
              "osteoarthritis.",
              "Apixaban 5 mg twice daily from today, as the hospital planned: the FDA label's "
              "dose reduction needs two of age 80 or older, weight 60 kg or less and a "
              "creatinine at or above 1.5 mg/dL, and she has none. No aspirin with it. "
              "Naproxen stopped for good: no NSAIDs with apixaban; acetaminophen for the knee. "
              "Continue atorvastatin 40 mg, metoprolol succinate 25 mg and lisinopril 20 mg. "
              "Outpatient speech therapy. Metabolic panel and blood count after the visit; "
              "kidney function every 6 months on apixaban. Revisit in 6 months.",
              "Take apixaban 5 mg every morning and evening; don't skip doses. Do not take "
              "ibuprofen, naproxen or aspirin. Call 911 for new weakness, numbness, trouble "
              "speaking or seeing.",
              (I63_412, I48_91, Z79_01, I69_320), ("132/78", 76, "146", "98.3", 16),
              revisit_months=6),
        Visit(D(2025, 5, 29), "Six-month stroke and atrial fibrillation follow-up",
              "Speech therapy twice a week: finds words more easily, still pauses on names. No "
              "bleeding or bruising. Knee pain manageable with acetaminophen.",
              "Irregular pulse, rate 72. Blood pressure 128/76. Weight 66 kg. Creatinine "
              "0.90 mg/dL (November 2024).",
              "Mild aphasia after the stroke, improving. Atrial fibrillation on apixaban. "
              "Hypertension with CKD stage 2.",
              "Same medicines; apixaban dose unchanged. Kidney function every 6 months on "
              "apixaban: metabolic panel and lipid panel after the visit. Revisit in 6 months.",
              "Same medicines. Keep doing the speech exercises.",
              (I69_320, I48_91, Z79_01, I12_9), ("128/76", 72, "146", "98.2", 16),
              revisit_months=6),
        Visit(D(2025, 11, 20), "One-year stroke follow-up",
              "Speech therapy now once a week; reads and writes as before, words slow when she "
              "is tired. No falls or bleeding.",
              "Irregular pulse, rate 70. Blood pressure 126/76. LDL 70 mg/dL in May on "
              "atorvastatin 40 mg.",
              "Mild aphasia after the stroke, still improving. Atrial fibrillation on "
              "apixaban. High cholesterol at goal.",
              "Same medicines. Metabolic panel, the yearly blood count and urine "
              "albumin/creatinine after the visit. Revisit in 6 months.",
              "Same medicines.",
              (I69_320, I48_91, E78_5), ("126/76", 70, "147", "98.4", 16), revisit_months=6),
        Visit(D(2026, 5, 21), "Atrial fibrillation and kidney check",
              "Speech therapy every other week; still improving. No bleeding or bruising. Knee "
              "manageable with acetaminophen.",
              "Irregular pulse, rate 72. Blood pressure 126/76. Weight 67 kg. Urine "
              "albumin/creatinine 32 mg/g in November.",
              "Atrial fibrillation on apixaban. Hypertension with CKD stage 2, stable. Mild "
              "aphasia, improving.",
              "Same medicines. Kidney function every 6 months on apixaban: metabolic panel "
              "after the visit. Revisit in 5 months.",
              "Same medicines.",
              (I48_91, I12_9, I69_320), ("126/76", 72, "148", "98.2", 16), revisit_months=5),
        Visit(-53, "Atrial fibrillation and stroke follow-up",
              "Still in speech therapy every other week and still improving; her husband says "
              "she rarely loses a word now. No bleeding or bruising.",
              "Irregular pulse, rate 70. Blood pressure 124/74. Weight 67 kg. Hemoglobin "
              "13.2 g/dL (November 2025).",
              "Mild aphasia after the stroke, still improving. Atrial fibrillation on apixaban. "
              "Hypertension with CKD stage 2, controlled. Right knee osteoarthritis.",
              "Apixaban dose reviewed against the FDA label: none of the three dose-reduction "
              "criteria, so 5 mg twice daily continues. No NSAIDs with apixaban; acetaminophen "
              "only for the knee. Kidney function every 6 months and the yearly blood count: "
              "metabolic panel, blood count and lipid panel after the visit. Revisit in 4 "
              "months.",
              "Same medicines. Call 911 for new weakness, numbness, trouble speaking or "
              "seeing.",
              (I69_320, I48_91, I12_9, M17_11), ("124/74", 70, "148", "98.3", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Theresa", "Vandermeer", BORN[n], "female", 2, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired bookkeeper", "Finance and insurance",
                       "Example Credit Union (synthetic, retired)"),
        Decimal("63"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Cholesterol, not checked for 3 years",
             cohort._lipids("220", "52", "138", "150")),
         Lab(0, 0, "24321-2", AFTER, "Hypertension on lisinopril; naproxen",
             _bmp(n, visits[0].day(a), "98", "17", "0.88", "4.4")),
         Lab(0, 0, "9318-7", AFTER, "Hypertension: kidney screen", _uacr("45")),
         Lab(1, 1, "9318-7", AFTER, "Albumin in the urine: repeat", _uacr("41")),
         Lab(1, 1, "24321-2", AFTER, "Hypertension, lisinopril increased",
             _bmp(n, visits[1].day(a), "96", "18", "0.90", "4.6")),
         Lab(2, 2, "24331-1", AFTER, "High cholesterol: before atorvastatin",
             cohort._lipids("214", "54", "132", "140")),
         Lab(2, 2, "24321-2", AFTER, "Chronic kidney disease stage 2",
             _bmp(n, visits[2].day(a), "97", "18", "0.92", "4.5")),
         Lab(2, 2, "58410-2", AFTER, "Yearly blood count",
             _cbc("6.2", "4.4", "13.4", "40", "91", "238")),
         Lab(4, 4, "24321-2", AFTER, "Kidney function on apixaban",
             _bmp(n, visits[4].day(a), "99", "17", "0.90", "4.4")),
         Lab(4, 4, "58410-2", AFTER, "Blood count on apixaban",
             _cbc("6.8", "4.3", "13.1", "39", "91", "226")),
         Lab(5, 5, "24321-2", AFTER, "Kidney function on apixaban (every 6 months)",
             _bmp(n, visits[5].day(a), "96", "18", "0.91", "4.5")),
         Lab(5, 5, "24331-1", AFTER, "High cholesterol on atorvastatin 40 mg",
             cohort._lipids("150", "56", "70", "120")),
         Lab(6, 6, "24321-2", AFTER, "Kidney function on apixaban (every 6 months)",
             _bmp(n, visits[6].day(a), "98", "19", "0.93", "4.6")),
         Lab(6, 6, "58410-2", AFTER, "Yearly blood count on apixaban",
             _cbc("6.5", "4.4", "13.2", "40", "91", "231")),
         Lab(6, 6, "9318-7", AFTER, "Chronic kidney disease stage 2", _uacr("32")),
         Lab(7, 7, "24321-2", AFTER, "Kidney function on apixaban (every 6 months)",
             _bmp(n, visits[7].day(a), "95", "18", "0.92", "4.4")),
         Lab(8, 8, "24321-2", AFTER, "Kidney function on apixaban (every 6 months)",
             _bmp(n, visits[8].day(a), "97", "18", "0.94", "4.5")),
         Lab(8, 8, "58410-2", AFTER, "Yearly blood count on apixaban",
             _cbc("6.6", "4.4", "13.3", "40", "90", "229")),
         Lab(8, 8, "24331-1", AFTER, "High cholesterol on atorvastatin 40 mg",
             cohort._lipids("144", "58", "64", "110"))),
        problems=(
            Problem(I12_9, "2018", "Hypertension since 2018, with CKD stage 2 since May 2024. "
                                   "On lisinopril 20 mg.", at=2),
            Problem(N18_2, "2024-05", "Albumin in the urine on two tests 6 months apart "
                                      "(2023), kidney function normal for age; kidney "
                                      "function every 6 months on apixaban.", at=2),
            Problem(E78_5, "2023-05", "LDL 138 mg/dL in May 2023; atorvastatin 20 mg from May "
                                      "2024, 40 mg since the stroke; LDL 64 mg/dL since."),
            Problem(M17_11, "2021", "Acetaminophen only since November 2024 (apixaban); "
                                    "naproxen stopped."),
            Problem(I69_320, "2024-11", "Mild aphasia after an embolic left middle cerebral "
                                        "artery stroke (small left insular infarct), 12 "
                                        "November 2024; speech therapy, still improving.",
                    at=4),
            Problem(I48_91, "2024-11", "Found in hospital, November 2024. Apixaban 5 mg twice "
                                       "daily since 26 November 2024; metoprolol succinate "
                                       "for rate control.", at=4)),
        medications=(
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2018, 4, 10), DR_GREENE, "For hypertension.",
                           ended=D(2023, 11, 1),
                           stop_reason="increased to 20 mg (blood pressure and albumin in the "
                                       "urine)."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2023, 11, 1), DR_GREENE,
                           "For hypertension and albumin in the urine."),
            ListMedication(NAPROXEN_500, "500 mg (1 tablet) by mouth twice daily with food as "
                           "needed for knee pain", D(2021, 6, 15), DR_GREENE,
                           "Right knee osteoarthritis.", ended=D(2024, 11, 26),
                           stop_reason="apixaban started: no NSAIDs with a blood thinner; "
                                       "acetaminophen instead."),
            ListMedication(ATORVASTATIN_20, "20 mg (1 tablet) by mouth at bedtime",
                           D(2024, 5, 7), DR_GREENE, "For high cholesterol.",
                           ended=D(2024, 11, 26),
                           stop_reason="raised to 40 mg in hospital after the stroke."),
            ListMedication(ATORVASTATIN_40, "40 mg (1 tablet) by mouth at bedtime",
                           D(2024, 11, 26), HOSPITAL_TEAM,
                           "After the stroke; started in hospital, continued."),
            ListMedication(METOPROLOL_ER_25, "25 mg (1 tablet) by mouth once daily",
                           D(2024, 11, 26), HOSPITAL_TEAM,
                           "Rate control for atrial fibrillation found in hospital."),
            ListMedication(APIXABAN_5, "5 mg (1 tablet) by mouth twice daily",
                           D(2024, 11, 26), DR_GREENE,
                           "For atrial fibrillation after the embolic stroke, from the day the "
                           "hospital planned; full dose per the FDA label's criteria."),
            ListMedication(ACETAMINOPHEN_500, "1,000 mg (2 tablets) by mouth every 8 hours as "
                           "needed for knee pain, at most 3,000 mg a day", D(2024, 11, 26),
                           DR_GREENE, "Right knee osteoarthritis; acetaminophen only, because "
                                      "of apixaban.")),
        booking=(66, "Atrial fibrillation and stroke follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        Scan(3, CT_HEAD, (stroke_day, T(10, 10)), dt.timedelta(minutes=20),
             "Sudden aphasia and right-sided weakness for 70 minutes",
             ("Technique: axial images of the head without contrast.",
              "Findings: no bleeding. No established infarct; the gray-white matter "
              "differentiation is preserved. No mass."),
             "No bleeding. No established infarct.", HOSPITAL),
        Scan(3, CTA_HEAD_NECK, (stroke_day, T(10, 18)), dt.timedelta(minutes=20),
             "Acute stroke: look for a blocked artery",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: a clot occluding the left middle cerebral artery. The other "
              "intracranial arteries are open. Neck vessels without significant narrowing."),
             "Clot in the left middle cerebral artery.", HOSPITAL),
        Scan(3, MR_BRAIN, (D(2024, 11, 13), T(9, 0)), dt.timedelta(hours=4),
             "Stroke after thrombolysis and thrombectomy",
             ("Technique: brain MRI without contrast, with diffusion-weighted images.",
              "Findings: a small area of restricted diffusion in the left insula, a small new "
              "infarct. No bleeding. The left middle cerebral artery is open."),
             "Small new infarct in the left insula.", HOSPITAL),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(rx("723", "amoxicillin"), "allergy", "low", RASH, "mild",
                 "Itchy rash on day 4 of a course for a sinus infection.", D(1990, 1, 1),
                 "Avoid amoxicillin."),),
        (Relative(MOTHER, "female", I63_9, 79, True, "Stroke at 79; died at 84.",
                  contributed_to_death=True),
         Relative(FATHER, "male", I21_9, 70, True, "Died of a heart attack at 70.",
                  contributed_to_death=True),
         Relative(BROTHER, "male", I48_91, 72, False, "Atrial fibrillation; living, 77.")),
        (Surgery(sct("38102005", "Cholecystectomy"), "2006", sct("28231008", "Gallbladder"),
                 "Laparoscopic, for gallstones."),
         Surgery(_text("Mechanical thrombectomy of the left middle cerebral artery"),
                 "2024-11-12", _text("Left middle cerebral artery"),
                 f"At {HOSPITAL_NAME}, after thrombolysis, the day of the stroke.")),
        NON_DRINKER)


# ------------------------------------------------------------------ 33 Nadia Rosenthal, 54
def _nadia(a: dt.date) -> ChartPatient:
    """Right breast cancer diagnosed in February 2025 (mammogram case ``mammo-00039``), stage
    IIA, ER and PR positive, HER2 negative: lumpectomy, chemotherapy, radiation to November
    2025; letrozole since. Mild numbness in the feet after chemotherapy. Genetic test
    negative."""
    n = 33
    visits = (
        Visit(D(2023, 9, 19), "Yearly physical",
              "Feels well. Periods stopped last year, at 50. Screening mammogram in June "
              "(outside): normal. Walks and does yoga.",
              "Blood pressure 122/76. Breast exam normal. Normal exam.",
              "Well adult. Postmenopausal.",
              "Lipid panel and metabolic panel after the visit. Yearly screening mammogram. "
              "Revisit in a year.",
              "Keep up the walking and yoga.",
              (Z00_00,), ("122/76", 68, "142", "98.2", 14), revisit_months=12),
        Visit(D(2024, 9, 24), "Yearly physical",
              "Feels well. Screening mammogram in June (outside): normal.",
              "Blood pressure 120/76. LDL 118 mg/dL last September. Breast exam normal.",
              "Well adult. LDL a little high, diet only.",
              "HbA1c and metabolic panel after the visit. Revisit in a year.",
              "Less saturated fat; keep walking.",
              (Z00_00, E78_5), ("120/76", 66, "141", "98.3", 14), revisit_months=12),
        Visit(D(2025, 1, 30), "A lump in the right breast",
              "Found a firm lump in the right breast in the shower 10 days ago. Not painful. No "
              "nipple discharge.",
              "Blood pressure 124/78. A firm, irregular, non-tender lump in the right breast; "
              "no skin or nipple change; no enlarged lymph nodes in the armpit.",
              "New palpable right breast lump: needs diagnostic imaging and, if suspicious, a "
              "biopsy.",
              f"Diagnostic mammogram and ultrasound at the breast center of {HOSPITAL_NAME}, "
              "urgent; they will biopsy the same week if needed. Revisit after the results.",
              "The breast center will call you today.",
              (N63_10,), ("124/78", 74, "141", "98.4", 14)),
        Visit(D(2025, 4, 3), "Breast cancer: after surgery, before chemotherapy",
              "Outside records reviewed: core biopsy of the right breast mass on 7 February "
              f"2025 at the breast center of {HOSPITAL_NAME}: invasive ductal carcinoma, "
              "estrogen and progesterone receptor positive, HER2 negative. Lumpectomy with "
              "sentinel lymph node biopsy on 11 March: margins clear; stage IIA. Genetic "
              "testing (a multigene panel): no harmful variant found. The oncology team plans "
              "chemotherapy (docetaxel and cyclophosphamide) from 8 April, then radiation, "
              "then hormone therapy; ondansetron for nausea, from oncology. Anxious, but "
              "sleeping well.",
              "Blood pressure 124/78. Healed right breast and armpit scars; full shoulder "
              "movement.",
              "Right breast cancer, stage IIA, ER and PR positive, HER2 negative, after "
              "lumpectomy; chemotherapy next. Genetic test negative.",
              "Blood count and comprehensive metabolic panel after the visit, for oncology. "
              "Call the oncology team for a fever of 100.4 F or higher during chemotherapy. "
              "Revisit after chemotherapy.",
              "Call the oncology team for a fever of 100.4 F or higher.",
              (C50_911, Z17_0), ("124/78", 72, "138", "98.3", 14)),
        Visit(D(2025, 8, 14), "After chemotherapy",
              "Chemotherapy finished on 22 July (six cycles, every 3 weeks). Numbness and "
              "tingling in the toes and soles of both feet since the fourth cycle; walking and "
              "balance fine. Radiation to the right breast from 24 September.",
              "Blood pressure 120/76. Reduced light touch and vibration sense in both feet up "
              "to the ankles; reflexes present; steady gait.",
              "Numbness in the feet after chemotherapy (drug-induced polyneuropathy), mild. "
              "Right breast cancer, between chemotherapy and radiation.",
              "No medicine needed for the numbness now; foot care and checking the feet every "
              "day. Blood count and metabolic panel after the visit. Revisit after radiation.",
              "Check your feet every day. Tell us if the numbness spreads or you stumble.",
              (C50_911, G62_0, Z92_21), ("120/76", 76, "134", "98.4", 14)),
        Visit(D(2025, 12, 18), "After radiation; starting letrozole",
              "Radiation finished on 7 November; skin healed. The oncology team started "
              "letrozole 2.5 mg today, for at least 5 years. Feet still numb, a little "
              "better.",
              "Blood pressure 122/76. Right breast skin healed, mildly darker. Feet as in "
              "August.",
              "Right breast cancer, stage IIA, treatment completed; letrozole begun. Numbness "
              "in the feet after chemotherapy, improving. An aromatase inhibitor thins the "
              "bones.",
              "Bone density scan (DXA) ordered before letrozole goes far. Vitamin D and lipid "
              "panel after the visit. Revisit in 4 months.",
              "Take letrozole every day. Weight-bearing exercise most days.",
              (C50_911, Z79_811, G62_0), ("122/76", 70, "137", "98.2", 14), revisit_months=4),
        Visit(D(2026, 4, 16), "Letrozole follow-up",
              "Mild stiffness in the hands in the morning and some hot flashes on letrozole; "
              "takes it every day. Numbness in the feet milder.",
              "Blood pressure 120/74. DXA on 23 December 2025: osteopenia, lowest T-score -1.6 "
              "at the lumbar spine. Vitamin D 24 ng/mL in December.",
              "Right breast cancer on letrozole. Osteopenia on an aromatase inhibitor. Low "
              "vitamin D. Numbness in the feet after chemotherapy, improving.",
              "Calcium 600 mg with vitamin D3 400 units twice daily; weight-bearing exercise. "
              "Mammogram of both breasts in May, 6 months after radiation. Revisit in 6 "
              "months.",
              "Take the calcium and vitamin D tablet twice a day with food.",
              (C50_911, Z79_811, M85_89), ("120/74", 68, "139", "98.3", 14), revisit_months=6),
        Visit(-61, "Breast cancer survivorship follow-up",
              "Mammogram in May: no sign of recurrence. Hand stiffness better with stretching. "
              "Feet tingle only at night.",
              "Blood pressure 122/76. LDL 124 mg/dL in December. Light touch slightly reduced "
              "in the toes only.",
              "Right breast cancer, stage IIA, on letrozole, no recurrence. Numbness in the "
              "feet after chemotherapy, mild. Osteopenia.",
              "Letrozole continues (oncology). Calcium and vitamin D continue. Comprehensive "
              "metabolic panel and vitamin D after the visit. Repeat DXA in December 2027. "
              "Revisit in 4 months.",
              "Same medicines. Yearly mammogram next May.",
              (C50_911, Z79_811, G62_0), ("122/76", 68, "140", "98.2", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Nadia", "Rosenthal", BORN[n], "female", 1, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Architect", "Professional, scientific and technical "
                       "services", "Example Design Studio (synthetic)"),
        Decimal("65"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Yearly physical",
             cohort._lipids("200", "62", "118", "100")),
         Lab(0, 0, "24321-2", AFTER, "Yearly physical",
             _bmp(n, visits[0].day(a), "90", "13", "0.76", "4.2")),
         Lab(1, 1, "4548-4", AFTER, "Diabetes screen", _hba1c("5.5")),
         Lab(1, 1, "24321-2", AFTER, "Yearly physical",
             _bmp(n, visits[1].day(a), "92", "14", "0.78", "4.3")),
         Lab(3, 3, "58410-2", AFTER, "Before chemotherapy, for oncology",
             _cbc("6.4", "4.5", "13.6", "41", "90", "268")),
         Lab(3, 3, "24323-8", AFTER, "Before chemotherapy, for oncology",
             _cmp(n, visits[3].day(a), "0.76", "4.3", "22", "24")),
         Lab(4, 4, "58410-2", AFTER, "After chemotherapy",
             _cbc("4.6", "4.0", "12.1", "37", "94", "214")),
         Lab(4, 4, "24321-2", AFTER, "After chemotherapy",
             _bmp(n, visits[4].day(a), "94", "12", "0.80", "4.2")),
         Lab(5, 5, "62292-8", AFTER, "Before an aromatase inhibitor: bone health",
             _vitamin_d("24")),
         Lab(5, 5, "24331-1", AFTER, "Before letrozole",
             cohort._lipids("206", "60", "124", "110")),
         Lab(7, 7, "24323-8", AFTER, "On letrozole",
             _cmp(n, visits[7].day(a), "0.79", "4.4", "20", "22")),
         Lab(7, 7, "62292-8", AFTER, "Osteopenia on calcium and vitamin D",
             _vitamin_d("38"))),
        problems=(
            Problem(C50_911, "2025-02", "Invasive ductal carcinoma, stage IIA, ER and PR "
                                        "positive, HER2 negative: lumpectomy 11 March 2025, "
                                        "chemotherapy April to July, radiation to 7 November "
                                        "2025; letrozole since December 2025. Genetic test "
                                        "negative.", at=3),
            Problem(Z17_0, "2025-02", "Estrogen and progesterone receptor positive.", at=3),
            Problem(G62_0, "2025-06", "Mild numbness in both feet after docetaxel, from the "
                                      "fourth cycle; improving.", at=4),
            Problem(Z79_811, "2025-12", "Letrozole 2.5 mg since 18 December 2025 (oncology).",
                    at=5),
            Problem(M85_89, "2025-12", "DXA 23 December 2025: osteopenia, lowest T-score -1.6 "
                                       "(lumbar spine); calcium and vitamin D.", at=6)),
        medications=(
            ListMedication(ONDANSETRON_8, "8 mg (1 tablet) by mouth every 8 hours as needed "
                           "for nausea on chemotherapy days", D(2025, 4, 3), ONCOLOGY,
                           "Nausea with chemotherapy.", ended=D(2025, 7, 22),
                           stop_reason="chemotherapy completed."),
            ListMedication(LETROZOLE_2_5, "2.5 mg (1 tablet) by mouth once daily",
                           D(2025, 12, 18), ONCOLOGY,
                           "Right breast cancer, ER and PR positive, after radiation; at least "
                           "5 years."),
            ListMedication(CALCIUM_D, "1 tablet by mouth twice daily with food",
                           D(2026, 4, 16), DR_GREENE,
                           "Osteopenia and low vitamin D on an aromatase inhibitor.")),
        booking=(61, "Breast cancer survivorship and bone health follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _outside_mammogram(2, D(2025, 2, 4), "right", "New palpable lump in the right breast"),
        _dxa(5, D(2025, 12, 23), "Baseline before an aromatase inhibitor",
             "lowest T-score -1.6 at the lumbar spine; left total hip -1.2; right total hip "
             "-1.1.",
             "Low bone mass (osteopenia). Repeat in 2 years on an aromatase inhibitor."),
        _after_treatment_mammogram(6, D(2026, 5, 21), "right",
                                   "Right breast cancer: first mammogram after radiation"),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(rx("2670", "codeine"), "intolerance", "low", NAUSEA, "moderate",
                 "Nausea and vomiting after a dose for a wisdom tooth extraction.",
                 D(1995, 6, 1), "Uses acetaminophen."),),
        (Relative(AUNT, "female", C50_919, 61, False, "Breast cancer at 61; living, 75."),
         Relative(FATHER, "male", I10, 55, False, "Living, 80."),
         Relative(MOTHER, "female", M81_0, 70, False, "Osteoporosis; living, 78.")),
        (Surgery(sct("392021009", "Lumpectomy of breast"), "2025-03", _text("Right breast"),
                 "Stage IIA, margins clear; followed by chemotherapy and radiation."),
         Surgery(sct("396487001", "Sentinel lymph node biopsy"), "2025-03", AXILLARY_NODE,
                 "Right axilla, at the lumpectomy."),
         Surgery(sct("11466000", "Cesarean section"), "2004-08", sct("35039007", "Uterus"),
                 "Her daughter's birth.")),
        OCCASIONAL_DRINKER)


# ------------------------------------------------------------------ 34 Carol Hendricks, 63
def _carol(a: dt.date) -> ChartPatient:
    """Left breast cancer diagnosed in August 2023 (mammogram case ``mammo-00051``), stage IA,
    ER positive: lumpectomy and radiation; anastrozole since, and osteoporosis treated with
    alendronate. Type 2 diabetes and hypertension."""
    n = 34
    visits = (
        Visit(D(2022, 10, 25), "Diabetes and blood pressure follow-up",
              "Two low sugars at night (60s) on glipizide last month. Metformin 1,000 mg twice "
              "daily and lisinopril every morning. Walks after dinner.",
              "Blood pressure 134/80. Feet: normal sensation, pulses present.",
              "Type 2 diabetes with low sugars on glipizide. Hypertension.",
              "Glipizide stopped for good (low blood sugar); metformin continues. HbA1c, "
              "metabolic panel, lipid panel and urine albumin/creatinine after the visit. "
              "Screening mammogram due in the spring. Revisit in 6 months.",
              "Stop glipizide. Check your sugar if you feel shaky or sweaty.",
              (E11_9, I10), ("134/80", 76, "176", "98.2", 16), revisit_months=6),
        Visit(D(2023, 8, 3), "A lump in the left breast",
              "Felt a lump in the left breast a week ago. Missed this spring's screening "
              "mammogram. No pain or discharge. Morning sugars 110 to 140.",
              "Blood pressure 132/78. A firm, irregular, non-tender lump in the left breast; "
              "no skin or nipple change; no armpit nodes. HbA1c 7.4% in October.",
              "New palpable left breast lump: needs diagnostic imaging. Type 2 diabetes.",
              f"Diagnostic mammogram and ultrasound at the breast center of {HOSPITAL_NAME}, "
              "urgent, with a biopsy if needed. HbA1c after the visit. Revisit after the "
              "results.",
              "The breast center will call you today.",
              (N63_20, E11_9), ("132/78", 78, "174", "98.4", 16)),
        Visit(D(2023, 10, 26), "Breast cancer: after surgery, during radiation",
              "Outside records reviewed: core biopsy of the left breast mass on 11 August 2023: "
              "invasive ductal carcinoma, estrogen receptor positive, HER2 negative. "
              "Lumpectomy with sentinel lymph node biopsy on 6 September: margins clear, lymph "
              "nodes clear; stage IA. Radiation to the left breast since 2 October, to finish "
              "on 3 November. The oncology team plans an aromatase inhibitor after radiation. "
              "Sugars steady.",
              "Blood pressure 130/78. Left breast skin pink in the radiation field. HbA1c 7.0% "
              "in August.",
              "Left breast cancer, stage IA, ER positive, after lumpectomy, in radiation. Type "
              "2 diabetes. Postmenopausal: an aromatase inhibitor will thin the bones.",
              "Bone density scan (DXA) ordered before the aromatase inhibitor starts. Metabolic "
              "panel after the visit. Revisit in 6 weeks.",
              "Same medicines.",
              (C50_912, Z17_0, E11_9), ("130/78", 76, "172", "98.3", 16)),
        Visit(D(2023, 12, 7), "Starting anastrozole; bone density",
              "Radiation finished on 3 November. The oncology team started anastrozole 1 mg "
              "daily today, for 5 years or more. No fractures; no heartburn or trouble "
              "swallowing.",
              "Blood pressure 128/76. DXA on 14 November: osteoporosis, lowest T-score -2.6 at "
              "the lumbar spine. Creatinine 0.80 mg/dL in October.",
              "Osteoporosis, with an aromatase inhibitor starting. Left breast cancer, "
              "treatment completed apart from hormone therapy. Type 2 diabetes.",
              "Alendronate 70 mg once a week, as the FDA label directs: first thing in the "
              "morning with a full glass of plain water, upright for 30 minutes, before food or "
              "other medicines; with calcium and vitamin D. Vitamin D, HbA1c and metabolic "
              "panel after the visit. Mammogram in May, 6 months after radiation. Revisit in 6 "
              "months.",
              "Take alendronate on Sunday mornings with a full glass of water and stay upright "
              "for 30 minutes.",
              (M81_0, Z79_811, C50_912), ("128/76", 74, "171", "98.2", 16), revisit_months=6),
        Visit(D(2024, 6, 6), "Diabetes, bones and breast cancer follow-up",
              "Takes alendronate every Sunday as directed; no heartburn. Mild joint aches on "
              "anastrozole. Mammogram in May.",
              "Blood pressure 128/78. Mammogram 14 May 2024: expected changes in the left "
              "breast, no sign of recurrence. Vitamin D 26 ng/mL and HbA1c 6.9% in December.",
              "Osteoporosis on alendronate. Left breast cancer on anastrozole, no recurrence. "
              "Type 2 diabetes at goal. Vitamin D low, on calcium with vitamin D.",
              "Same medicines. HbA1c and lipid panel after the visit. Revisit in 6 months.",
              "Same medicines. Stretch for the joint aches.",
              (M81_0, Z79_811, E11_9), ("128/78", 74, "170", "98.3", 16), revisit_months=6),
        Visit(D(2025, 6, 5), "Yearly diabetes and survivorship visit",
              "Yearly mammogram at the breast center in May (outside): unchanged, benign. No "
              "fractures. Sugars steady.",
              "Blood pressure 126/76. HbA1c 7.0% and LDL 88 mg/dL in June 2024. Feet: normal "
              "sensation.",
              "Type 2 diabetes at goal. Hypertension controlled. Left breast cancer on "
              "anastrozole, no recurrence. Osteoporosis on alendronate.",
              "Repeat DXA in November, after 2 years on alendronate. HbA1c, metabolic panel, "
              "vitamin D and urine albumin/creatinine after the visit. Revisit in 6 months.",
              "Same medicines.",
              (E11_9, I10, Z79_811, M81_0), ("126/76", 72, "169", "98.2", 16),
              revisit_months=6),
        Visit(D(2025, 12, 10), "Diabetes and bone follow-up",
              "No falls or fractures. Still taking alendronate every Sunday.",
              "Blood pressure 126/78. DXA 18 November 2025: lumbar spine T-score -2.3, from "
              "-2.6 in 2023. HbA1c 6.8% and vitamin D 36 ng/mL in June.",
              "Osteoporosis improving on alendronate. Type 2 diabetes at goal.",
              "Alendronate continues while on anastrozole (oncology agrees). HbA1c after the "
              "visit. Revisit in 6 months.",
              "Same medicines.",
              (M81_0, Z79_811, E11_9), ("126/78", 72, "168", "98.3", 16), revisit_months=6),
        Visit(-68, "Diabetes, blood pressure and breast cancer follow-up",
              "Feels well. Walks after dinner. Joint aches mild. Yearly mammogram in May "
              "(outside): unchanged, benign.",
              "Blood pressure 124/76. HbA1c 6.9% in December. Feet: normal sensation.",
              "Type 2 diabetes at goal. Hypertension controlled. Left breast cancer on "
              "anastrozole, no recurrence. Osteoporosis on alendronate.",
              "Same medicines. HbA1c, metabolic panel and lipid panel after the visit. Yearly "
              "mammogram due in May. Revisit in 4 months.",
              "Same medicines.",
              (E11_9, I10, C50_912, M81_0), ("124/76", 72, "168", "98.2", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Carol", "Hendricks", BORN[n], "female", 1, "W", demo.BLACK,
                       demo.NOT_HISPANIC, "School administrator", "Educational services",
                       "Example Unified School District (synthetic)"),
        Decimal("64"), visits,
        (Lab(0, 0, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.4")),
         Lab(0, 0, "24321-2", AFTER, "Type 2 diabetes and hypertension",
             _bmp(n, visits[0].day(a), "138", "15", "0.78", "4.3")),
         Lab(0, 0, "24331-1", AFTER, "Type 2 diabetes on atorvastatin",
             cohort._lipids("178", "50", "96", "160")),
         Lab(0, 0, "9318-7", AFTER, "Type 2 diabetes: kidney screen", _uacr("12")),
         Lab(1, 1, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.0")),
         Lab(2, 2, "24321-2", AFTER, "Type 2 diabetes; before a bone medicine",
             _bmp(n, visits[2].day(a), "128", "14", "0.80", "4.2")),
         Lab(3, 3, "62292-8", AFTER, "Osteoporosis", _vitamin_d("26")),
         Lab(3, 3, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.9")),
         Lab(3, 3, "24321-2", AFTER, "Type 2 diabetes; on alendronate",
             _bmp(n, visits[3].day(a), "126", "15", "0.79", "4.3")),
         Lab(4, 4, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.0")),
         Lab(4, 4, "24331-1", AFTER, "Type 2 diabetes on atorvastatin",
             cohort._lipids("170", "52", "88", "150")),
         Lab(5, 5, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.8")),
         Lab(5, 5, "24321-2", AFTER, "Type 2 diabetes and hypertension",
             _bmp(n, visits[5].day(a), "124", "16", "0.82", "4.4")),
         Lab(5, 5, "62292-8", AFTER, "Osteoporosis on calcium and vitamin D",
             _vitamin_d("36")),
         Lab(5, 5, "9318-7", AFTER, "Type 2 diabetes: kidney screen", _uacr("14")),
         Lab(6, 6, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.9")),
         Lab(7, 7, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.8")),
         Lab(7, 7, "24321-2", AFTER, "Type 2 diabetes and hypertension",
             _bmp(n, visits[7].day(a), "122", "16", "0.84", "4.3")),
         Lab(7, 7, "24331-1", AFTER, "Type 2 diabetes on atorvastatin",
             cohort._lipids("166", "54", "84", "140"))),
        problems=(
            Problem(E11_9, "2015", "On metformin 1,000 mg twice daily; glipizide stopped in "
                                   "October 2022 (low sugars)."),
            Problem(I10, "2017", "On lisinopril 10 mg."),
            Problem(C50_912, "2023-08", "Invasive ductal carcinoma, stage IA, ER positive, "
                                        "HER2 negative: lumpectomy 6 September 2023, "
                                        "radiation to 3 November 2023; anastrozole since "
                                        "December 2023.", at=2),
            Problem(Z17_0, "2023-08", "Estrogen receptor positive.", at=2),
            Problem(Z79_811, "2023-12", "Anastrozole 1 mg since 7 December 2023 (oncology).",
                    at=3),
            Problem(M81_0, "2023-11", "DXA 14 November 2023: lowest T-score -2.6 (lumbar "
                                      "spine); alendronate since December 2023; -2.3 in "
                                      "November 2025.", at=3)),
        medications=(
            ListMedication(METFORMIN_500, "1,000 mg (2 tablets) by mouth twice daily with "
                           "meals", D(2015, 3, 10), DR_GREENE, "Type 2 diabetes."),
            ListMedication(GLIPIZIDE_5, "5 mg (1 tablet) by mouth every morning",
                           D(2019, 6, 11), DR_GREENE, "Type 2 diabetes, added to metformin.",
                           ended=D(2022, 10, 25),
                           stop_reason="low blood sugars at night; metformin alone."),
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2017, 2, 14), DR_GREENE, "For hypertension."),
            ListMedication(ATORVASTATIN_20, "20 mg (1 tablet) by mouth at bedtime",
                           D(2018, 5, 8), DR_GREENE, "Type 2 diabetes: cardiovascular risk."),
            ListMedication(ANASTROZOLE_1, "1 mg (1 tablet) by mouth once daily",
                           D(2023, 12, 7), ONCOLOGY,
                           "Left breast cancer, ER positive, after radiation; 5 years or "
                           "more."),
            ListMedication(ALENDRONATE_70, "70 mg (1 tablet) by mouth once a week, first thing "
                           "in the morning with a full glass of plain water; stay upright for "
                           "30 minutes", D(2023, 12, 7), DR_GREENE,
                           "Osteoporosis on an aromatase inhibitor."),
            ListMedication(CALCIUM_D, "1 tablet by mouth twice daily with food",
                           D(2023, 12, 7), DR_GREENE, "Osteoporosis, with alendronate.")),
        booking=(54, "Diabetes, bone and breast cancer follow-up"),
        smoking=EX_SMOKER)
    scans = (
        _outside_mammogram(1, D(2023, 8, 8), "left", "New palpable lump in the left breast"),
        _dxa(2, D(2023, 11, 14), "Baseline before an aromatase inhibitor",
             "lowest T-score -2.6 at the lumbar spine; left femoral neck -2.1; right femoral "
             "neck -2.0.",
             "Osteoporosis (lumbar spine)."),
        _after_treatment_mammogram(3, D(2024, 5, 14), "left",
                                   "Left breast cancer: first mammogram after radiation"),
        _dxa(5, D(2025, 11, 18), "Osteoporosis after 2 years on alendronate",
             "lowest T-score -2.3 at the lumbar spine (-2.6 in November 2023); left femoral "
             "neck -2.0.",
             "Osteoporosis, improved at the lumbar spine on treatment."),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(rx("7984", "penicillin V"), "allergy", "low", HIVES, "moderate",
                 "Hives after a course for strep throat.", D(1982, 1, 1),
                 "Avoid penicillins."),),
        (Relative(MOTHER, "female", E11_9, 55, True, "Type 2 diabetes at 55; died at 78."),
         Relative(FATHER, "male", I21_9, 66, True, "Died of a heart attack at 66.",
                  contributed_to_death=True),
         Relative(SISTER, "female", M81_0, 64, False, "Osteoporosis; living, 67.")),
        (Surgery(sct("392021009", "Lumpectomy of breast"), "2023-09", LEFT_BREAST,
                 "Stage IA, margins clear; followed by radiation."),
         Surgery(sct("396487001", "Sentinel lymph node biopsy"), "2023-09", AXILLARY_NODE,
                 "Left axilla; nodes clear."),
         Surgery(sct("80146002", "Appendectomy"), "1981", sct("66754008", "Appendix"),
                 "Age 18.")),
        OCCASIONAL_DRINKER)


# ------------------------------------------------------------------- 35 Beatriz Salcedo, 49
def _beatriz(a: dt.date) -> ChartPatient:
    """Left breast cancer diagnosed in September 2026 (mammogram case ``mammo-01671``): biopsy
    done, chemotherapy before surgery started, a port in place. The outside oncology practice
    leads; the demo doctor follows her blood pressure and mood. No known allergies."""
    n = 35
    visits = (
        Visit(D(2024, 4, 18), "Yearly physical",
              "Feels well. Works full time as a dental hygienist. Takes the progestin-only "
              "pill. Periods irregular lately. Screening mammogram in March (outside): "
              "normal.",
              "Blood pressure 144/92, and 142/90 repeated. Normal exam; breast exam normal.",
              "Raised blood pressure, new: home readings needed. Perimenopause.",
              "Home blood pressure readings for 2 weeks. Lipid panel, metabolic panel and "
              "HbA1c after the visit. Revisit in 6 months, sooner if home readings are over "
              "135/85.",
              "Check your blood pressure at home twice a day for 2 weeks.",
              (Z00_01, R03_0), ("144/92", 78, "158", "98.3", 14), revisit_months=6),
        Visit(D(2024, 10, 24), "Blood pressure follow-up",
              "Home readings average 142/90 over 2 weeks.",
              "Blood pressure 140/90. LDL 112 mg/dL in April.",
              "Hypertension.",
              "Amlodipine 5 mg started. Less salt, regular exercise. Metabolic panel in 6 "
              "months. Revisit in 6 months.",
              "Take amlodipine 5 mg every morning.",
              (I10,), ("140/90", 80, "159", "98.2", 14), revisit_months=6),
        Visit(D(2025, 4, 24), "Blood pressure follow-up",
              "Mild ankle swelling in the evenings on amlodipine; nothing else.",
              "Blood pressure 128/80. Trace ankle swelling.",
              "Hypertension controlled.",
              "Same medicine; raise the legs in the evening. Metabolic panel after the visit. "
              "Screening mammogram this spring (outside). Revisit in a year.",
              "Same medicine.",
              (I10,), ("128/80", 76, "157", "98.3", 14), revisit_months=12),
        Visit(D(2026, 8, 27), "A lump in the left breast",
              "Noticed a lump in the left breast 2 weeks ago. No pain or discharge. Last "
              "screening mammogram in May 2025 (outside): normal.",
              "Blood pressure 134/84. A firm, irregular, non-tender lump in the left breast; "
              "no skin or nipple change; no armpit nodes.",
              "New palpable left breast lump: needs diagnostic imaging and, if suspicious, a "
              "biopsy.",
              f"Diagnostic mammogram and ultrasound at the breast center of {HOSPITAL_NAME}, "
              "urgent, with a biopsy if needed. Revisit after the results.",
              "The breast center will call you today.",
              (N63_20, I10), ("134/84", 82, "156", "98.4", 14)),
        Visit(D(2026, 9, 23), "New breast cancer; mood and blood pressure",
              "Outside records reviewed: core biopsy of the left breast mass on 4 September "
              f"2026 at the breast center of {HOSPITAL_NAME}: invasive ductal carcinoma, ER "
              "and PR positive, HER2 negative, stage IIB, with one lymph node in the left "
              "armpit found on ultrasound and positive on biopsy. The "
              "oncology team plans chemotherapy before surgery, every 2 weeks from 6 October, "
              "through a port to be placed on 30 September. The progestin-only pill stopped on "
              "8 September on the oncology team's advice. Ondansetron and prochlorperazine "
              "from oncology for nausea. Not sleeping, tearful, worried about her two "
              "teenagers and her job.",
              "Blood pressure 146/92. PHQ-9 score 12. Tearful but engaged; no thoughts of "
              "self-harm.",
              "Left breast cancer, stage IIB, ER and PR positive, HER2 negative; "
              "chemotherapy before surgery about to start. Adjustment "
              "disorder with anxiety and low mood. Hypertension above goal (stress).",
              "Oncology leads the cancer care; we follow her blood pressure and mood. "
              "Sertraline 50 mg daily, and a referral to the cancer center's counselor and "
              "social worker. Amlodipine continues; home readings. Blood count and metabolic "
              "panel after the visit. Chest X-ray before chemotherapy, as oncology asked. "
              "Revisit in 6 weeks.",
              "Take sertraline 50 mg every morning. Call us or 988 if you feel hopeless or "
              "think of harming yourself.",
              (C50_912, Z17_0, F43_23, I10), ("146/92", 88, "154", "98.3", 14)),
        Visit(-40, "Blood pressure and mood follow-up during chemotherapy",
              "Chemotherapy every 2 weeks since 6 October; oncology checks her blood counts "
              "before each cycle, and every cycle has been given on time. Nausea controlled "
              "with the plan: ondansetron for 2 days after each cycle, prochlorperazine if "
              "needed. The port (right chest, placed 30 September) works well. Sleeping "
              "better on sertraline; sees the counselor every 2 weeks.",
              "Blood pressure 128/80. Port site clean, no redness. PHQ-9 score 7. Hair "
              "thinning.",
              "Left breast cancer in chemotherapy before surgery (oncology). Adjustment "
              "disorder, improving on sertraline. Hypertension controlled. Implanted port in "
              "place.",
              "Same medicines. Blood count after the visit, copied to oncology. Call the "
              "oncology team for a fever of 100.4 F or higher. Revisit in 3 months.",
              "Call the oncology team for a fever of 100.4 F or higher.",
              (C50_912, F43_23, I10, Z95_828), ("128/80", 84, "150", "98.4", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Beatriz", "Salcedo", BORN[n], "female", 1, "M", demo.WHITE,
                       demo.HISPANIC, "Dental hygienist", "Health care and social assistance",
                       "Example Family Dental (synthetic)"),
        Decimal("62"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Yearly physical",
             cohort._lipids("188", "58", "112", "90")),
         Lab(0, 0, "24321-2", AFTER, "Raised blood pressure",
             _bmp(n, visits[0].day(a), "88", "12", "0.72", "4.1")),
         Lab(0, 0, "4548-4", AFTER, "Diabetes screen", _hba1c("5.4")),
         Lab(2, 2, "24321-2", AFTER, "Hypertension on amlodipine",
             _bmp(n, visits[2].day(a), "90", "13", "0.74", "4.2")),
         Lab(4, 4, "58410-2", AFTER, "Before chemotherapy",
             _cbc("6.4", "4.4", "13.2", "40", "89", "262")),
         Lab(4, 4, "24321-2", AFTER, "Before chemotherapy; hypertension",
             _bmp(n, visits[4].day(a), "92", "12", "0.73", "4.0")),
         Lab(5, 5, "58410-2", AFTER, "During chemotherapy",
             _cbc("4.2", "3.9", "11.4", "34", "92", "188"))),
        problems=(
            Problem(I10, "2024-10", "On amlodipine 5 mg since October 2024.", at=1),
            Problem(C50_912, "2026-09", "Invasive ductal carcinoma, stage IIB, ER and PR "
                                        "positive, HER2 negative, one left armpit lymph "
                                        "node positive; biopsy 4 September 2026; "
                                        "chemotherapy before surgery every 2 weeks since 6 "
                                        "October 2026 (outside oncology, which leads).",
                    at=4),
            Problem(Z17_0, "2026-09", "Estrogen and progesterone receptor positive.", at=4),
            Problem(F43_23, "2026-09", "After the cancer diagnosis; sertraline and counseling "
                                       "since September 2026.", at=4),
            Problem(Z95_828, "2026-09", "Implanted venous port, right chest, placed 30 "
                                        "September 2026 for chemotherapy.", at=5)),
        medications=(
            ListMedication(NORETHINDRONE_0_35, "0.35 mg (1 tablet) by mouth once daily",
                           D(2022, 3, 1), DR_GREENE, "Contraception.", ended=D(2026, 9, 8),
                           stop_reason="breast cancer: hormonal contraception stopped on the "
                                       "oncology team's advice."),
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily",
                           D(2024, 10, 24), DR_GREENE, "For hypertension."),
            ListMedication(SERTRALINE_50, "50 mg (1 tablet) by mouth once daily",
                           D(2026, 9, 23), DR_GREENE,
                           "Anxiety and low mood after the cancer diagnosis."),
            ListMedication(ONDANSETRON_8, "8 mg (1 tablet) by mouth every 8 hours as needed "
                           "for nausea, for 2 days after each chemotherapy cycle",
                           D(2026, 9, 23), ONCOLOGY, "Oncology's nausea plan."),
            ListMedication(PROCHLORPERAZINE_10, "10 mg (1 tablet) by mouth every 6 hours as "
                           "needed for nausea not settled by ondansetron", D(2026, 9, 23),
                           ONCOLOGY, "Oncology's nausea plan.")),
        booking=(45, "Blood pressure and mood follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _outside_mammogram(3, D(2026, 9, 1), "left", "New palpable lump in the left breast"),
        Scan(4, CHEST_XR, (D(2026, 9, 25), T(9, 0)), dt.timedelta(hours=3),
             "Before chemotherapy for breast cancer",
             ("Technique: chest X-ray, front and side views.",
              "Findings: clear lungs. Normal heart size. No nodules, no fluid around the "
              "lungs. Bones normal."),
             "Normal chest X-ray."),
    )
    return ChartPatient(
        chart, scans, (),
        (Relative(FATHER, "male", I10, 50, False, "Living, 76."),
         Relative(MOTHER, "female", E11_9, 58, False, "Type 2 diabetes; living, 74.")),
        (Surgery(_text("Core needle biopsy of the left breast"), "2026-09-04", LEFT_BREAST,
                 f"At the breast center of {HOSPITAL_NAME}."),
         Surgery(_text("Implanted venous access port placement"), "2026-09-30",
                 _text("Right chest wall"), "For chemotherapy."),
         Surgery(sct("173422009", "Tonsillectomy"), "1985", sct("75573002", "Palatine tonsil"),
                 "Age 8.")),
        OCCASIONAL_DRINKER)


#: No visit today and none in the coming week: none of them is on ``demo.TODAYS_VISITS``.
PATIENTS = tuple(p.chart.person for p in patients())


def lab_ids(anchor: dt.date | None = None) -> list[tuple[int, ChartPatient, Lab]]:
    """Each lab report's number k (``sid(COHORT_ORDER, k)``, ``sid(COHORT_REPORT, k)``)."""
    return [(k, p, lab) for k, (p, lab) in enumerate(
        ((p, lab) for p in patients(anchor) for lab in p.chart.labs), start=LAB_FIRST)]


def scan_ids() -> list[tuple[int, ChartPatient, Scan]]:
    """Each imaging report's number k, after the labs' range."""
    return [(k, p, s) for k, (p, s) in enumerate(
        ((p, s) for p in patients() for s in p.scans), start=SCAN_FIRST)]


# --------------------------------------------------------------------------------------- loading
def _register(db: Session) -> None:
    """The patients' registration (the demo layer's own helpers), once each."""
    starter.require_dev_environment()
    db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    starter._set_clinic(db, CLINIC_A)
    for p in patients():
        first = p.chart.visits[0].day(cohort.demo_day())
        registered = dt.datetime.combine(first, dt.time(9, 30), tzinfo=CLINIC_ZONE) \
            - dt.timedelta(days=7)
        demo._patient(db, p.chart.person, registered)
        demo._coverage(db, p.chart.person)
        starter._ensure(db, "patient_pharmacy", sid(P_PHARMACY, p.chart.person.n),
                        tenant_id=CLINIC_A, patient_id=sid(PATIENT, p.chart.person.n),
                        pharmacy_id=PHARMACY_ID, is_default=True)
    db.flush()


async def _history(store: fs.SqlFhirStore, db: AsyncSession, p: ChartPatient,
                   first: uuid.UUID) -> int:
    """Allergies, family history, alcohol use and surgeries, recorded at the first visit (as
    ``bleeds.py``); returns the records written. No allergy: the statement is written later
    (``_no_known_allergies``)."""
    patient_id = sid(PATIENT, p.chart.person.n)
    for al in p.allergies:
        await store.create_allergy(db, fs.AllergyIn(
            patient_id=patient_id, code=al.code, type=al.type, categories=("medication",),
            criticality=al.criticality, onset_date_time=_noon(al.onset), encounter_id=first,
            note=al.note,
            reactions=(fs.ReactionIn(manifestations=(al.manifestation,), severity=al.severity,
                                     description=al.description, onset=_noon(al.onset)),)))
    for r in p.family:
        await store.create_family_history(db, fs.FamilyHistoryIn(
            patient_id=patient_id, relationship=r.relationship, sex=r.sex,
            deceased=r.deceased, note=r.note,
            conditions=(fs.FamilyConditionIn(code=r.condition, onset_age=r.onset_age,
                                             contributed_to_death=r.contributed_to_death),)))
    await store.record_social_history(db, fs.SocialHistoryIn(
        patient_id=patient_id, code=ALCOHOL, value=p.alcohol,
        effective=p.chart.visits[0].day(cohort.demo_day()).isoformat(), encounter_id=first))
    for s in p.surgeries:
        await store.create_surgical_history(db, fs.SurgicalHistoryIn(
            patient_id=patient_id, code=s.code, performed=s.performed, body_site=s.body_site,
            note=s.note, encounter_id=first))
    return len(p.allergies) + len(p.family) + 1 + len(p.surgeries)


async def _no_known_allergies(store: fs.SqlFhirStore, db: AsyncSession, anchor: dt.date) -> int:
    """A "no known allergies" statement (``stroke.NO_KNOWN_ALLERGY``) for each patient without
    an allergy, recorded at the last past visit; skipped when the patient has any allergy entry
    already, or the last visit isn't written yet, so a second run writes nothing."""
    written = 0
    for p in patients(anchor):
        if p.allergies:
            continue
        n = p.chart.person.n
        encounter = await _encounter(db, n, len(p.chart.visits) - 1)
        if encounter is None or await _exists(
                db, "SELECT 1 FROM clinical.allergy_intolerance WHERE patient_id = :p",
                p=sid(PATIENT, n)):
            continue
        await store.create_allergy(db, fs.AllergyIn(
            patient_id=sid(PATIENT, n), code=NO_KNOWN_ALLERGY, encounter_id=encounter))
        written += 1
    return written


def _result(n: int, code: str, value: str) -> fs.ResultIn:
    """A result with its unit, the reference range of the patient's sex and its flag."""
    unit, low, high = (results.RANGES.get((code, "F" if n in FEMALE else "M"))
                       or results.RANGES[(code, "")])
    v = Decimal(value)
    flag = ("H" if high is not None and v > Decimal(high)
            else "L" if low is not None and v < Decimal(low) else None)
    return fs.ResultIn(results.loinc(code), fs.Measured(v, unit),
                       low=Decimal(low) if low is not None else None,
                       high=Decimal(high) if high is not None else None, flag=flag)


async def _labs(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                anchor: dt.date) -> int:
    written = 0
    for k, p, lab in lab_ids(anchor):
        if await _exists(db, "SELECT 1 FROM clinical.diagnostic_report WHERE id = :r",
                         r=sid(COHORT_REPORT, k)):
            continue
        n = p.chart.person.n
        encounter = await _encounter(db, n, lab.ordered)
        collected, issued = cohort.drawn_at(p.chart, lab, anchor)
        if encounter is None or issued > now:
            continue
        order_visit = p.chart.visits[lab.ordered].past_visit(anchor)
        await store.record_order(db, fs.OrderIn(
            id=sid(COHORT_ORDER, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            code=results.loinc(lab.code), category="laboratory",
            requester_practitioner_id=DOCTOR,
            signed_at=order_visit.start + results.SIGNED_AFTER, reason=lab.reason))
        await store.record_report(db, fs.ReportIn(
            id=sid(COHORT_REPORT, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            order_id=sid(COHORT_ORDER, k), category="LAB", code=results.loinc(lab.code),
            effective=collected, issued=issued,
            performer_organization_id=results.PRACTICE if lab.how == POC else results.LAB,
            results=tuple(_result(n, c, v) for c, v in lab.values)))
        written += 1
    return written


async def _scans(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                 anchor: dt.date) -> int:
    """Every imaging report, text only (the mammograms' images are ``cases.py``'s studies)."""
    written = 0
    for k, p, s in scan_ids():
        if await _exists(db, "SELECT 1 FROM clinical.diagnostic_report WHERE id = :r",
                         r=sid(COHORT_REPORT, k)):
            continue
        n = p.chart.person.n
        encounter = await _encounter(db, n, s.ordered)
        issued = s.performed() + s.read_after
        if encounter is None or issued > now:
            continue
        order_visit = p.chart.visits[s.ordered].past_visit(anchor)
        await store.record_order(db, fs.OrderIn(
            id=sid(COHORT_ORDER, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            code=results.loinc(s.code), category="imaging", requester_practitioner_id=DOCTOR,
            signed_at=order_visit.start + results.SIGNED_AFTER, reason=s.reason))
        await store.record_report(db, fs.ReportIn(
            id=sid(COHORT_REPORT, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            order_id=sid(COHORT_ORDER, k), category="RAD", code=results.loinc(s.code),
            effective=s.performed(), issued=issued, performer_organization_id=s.performer,
            results=tuple(fs.ResultIn(results.loinc("18782-3"), text=t) for t in s.findings),
            conclusion=s.impression))
        written += 1
    return written


async def _acknowledge(db: AsyncSession, now: dt.datetime) -> int:
    """Every report reviewed by the demo doctor one business day after it was issued; once."""
    written = 0
    for k in [k for k, _, _ in lab_ids()] + [k for k, _, _ in scan_ids()]:
        if await db.get(ResultAcknowledgement, sid(RESULT_ACK, k)) is not None:
            continue
        found = (await db.execute(text(
            "SELECT meta_version_id, issued FROM clinical.diagnostic_report WHERE id = :r"),
            {"r": sid(COHORT_REPORT, k)})).one_or_none()
        if found is None:
            continue
        at = cohort.next_business_day(found.issued.astimezone(CLINIC_ZONE))
        if at > now:
            continue
        db.add(ResultAcknowledgement(id=sid(RESULT_ACK, k), diagnostic_report_id=sid(
            COHORT_REPORT, k), report_version_id=found.meta_version_id, user_id=DOCTOR_USER,
            action="reviewed", acknowledged_at=at, created_by_user_id=DOCTOR_USER,
            updated_by_user_id=DOCTOR_USER))
        written += 1
    await db.flush()
    return written


async def load_breast_stroke(engine: AsyncEngine, now: dt.datetime | None = None,
                             anchor: dt.date | None = None) -> int:
    """Writes what is missing as of ``now`` (the clock when None); returns how many records it
    wrote."""
    now = now or dt.datetime.now(dt.UTC)
    anchor = anchor or cohort.demo_day()
    store, written = fs.SqlFhirStore(), 0
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-breast-stroke', true)"),
            {"t": str(CLINIC_A)})
        await _as_user(db, DOCTOR_USER)
        if await db.get(M["organization"], HOSPITAL) is None:     # stroke.py's, when run alone
            db.add(M["organization"](id=HOSPITAL, tenant_id=CLINIC_A, name=HOSPITAL_NAME,
                                     type_system=systems.ORGANIZATION_TYPE, type_code="prov"))
            await db.flush()
        for p in patients(anchor):
            n = p.chart.person.n
            if await _exists(db, "SELECT 1 FROM clinical.appointment WHERE id = :a",
                             a=sid(PAST_APPOINTMENT, n * 10 + 1)):
                continue
            written += await cohort._patient(store, db, p.chart, now, anchor)
            first = await _encounter(db, n, 0)
            if first is not None:
                written += await _history(store, db, p, first)
        written += await _labs(store, db, now, anchor)
        written += await _scans(store, db, now, anchor)
        written += await _acknowledge(db, now)
        written += await _no_known_allergies(store, db, anchor)
    return written


def run(engine: Engine, now: dt.datetime | None = None) -> int:
    """The registration (synchronous, the demo layer's helpers), then
    ``load_breast_stroke``."""
    with Session(engine) as db, db.begin():
        _register(db)
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_breast_stroke(async_engine, now)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
