"""The nine brain-bleed patients of the stroke CT demo (Vimal's chart spec, PR #870,
``ai/docs/demo-cases/PATIENTS.md`` sections 1 to 3 and 6): each one's head CT is a DICOM case
(``cases.py``, folders ``bleed-087`` to ``bleed-090``) with TotalSegmentator's precomputed bleed
outline, beside Lorraine Harrington's (``stroke.py``, case ``lorraine-ct-1``).

**These ten scans show the model at its best, and say nothing about how often it is right.**
They were chosen because their overlap (Dice) with the expert's outline was 0.60 or more: every
case run that passed, Lorraine's included. Over the 20 cases drawn at random, the middle
overlap was 0.46, and 13 of the 23 cases run fail that rule (PATIENTS.md section 1, and
``ai/docs/stroke-ct/VALIDATION.md``). A demo on these cases is not validation (D133 rule 6).

**All clinical content here is synthetic demo data** (D12, D112): invented people with invented
stories that fit their codes, medicines, results and notes, written from public sources only
(NINDS, CDC, VA/DoD, FDA labels; D127), never AHA/ASA, and not clinical advice or a clinician's
review. The names are realistic and invented, and pass the seed's name rules (``names.py``).

Two rules that never bend here (Anand, 29 Dec):

1. **No bleed volume in any chart text:** no note, report, problem, reason or instruction of
   these patients quotes a volume (PATIENTS.md: the charts never quote one, so nothing on screen
   contradicts the scan). The only volume is the precomputed result's, in ``cases.py``, from
   the spec's section 6 table; the AI card shows it with its own notice.
2. **No real image, manifest or analysis file in the repository**, not even as a test fixture.
   The DICOM files, the outlines and the manifest stay in Vimal's private cases folder on each
   demo server, which ``cases.py`` reads only at run time through ``SEED_CASES_DIR``. These
   charts are text only; the tests build synthetic DICOM files of their own.

- **The story of each chart** (PATIENTS.md section 3): we saw the patient before the bleed and
  on its day (sent from the clinic to the emergency department of the outside hospital, which
  did the head CT and CT angiography), and after it; the hospital stay is summarized in the
  post-discharge visit ("Outside records reviewed"). The head CT is an outside study dated as
  the spec's "CT date", its findings in the spec's own words, and it says the outside scan came
  without the skull (the source removed it). Patients 4 to 6 (Diane Kowalski, Samuel Adeyemi,
  Helen Marchetti) had very large bleeds into the ventricles and live with serious, lasting
  disability. No blood thinner or NSAID is taken after a bleed: an NSAID or a triptan taken
  before it is stopped with the reason.
- **Visits** go through the history's own helpers (``cohort._patient``, as ``stroke.py``), by
  the demo doctor at the main office; the last one counts back from the demo day, more than 30
  days before it, and the revisit booked after it is more than 30 days ahead, so the server
  check's "4 and 4" (demo.doctor's visits 30 days either side) is unchanged. None is booked in
  the coming week: that would change that line, which is Vimal's item 6. No visit shares a day
  with another seeded visit but one: Owen Hadley's walk-in on his CT date (fixed by the spec)
  falls on a morning pack 2's Diane Wallace was seen too; a fulfilled visit doesn't block the
  calendar, so both are written. **Allergies, family history, alcohol use and surgeries** go
  through ``fhir_store``, as ``history.py`` writes them. **Labs** as pack 2's, never quoted by
  the visit that ordered them.
- **Codes:** ICD-10-CM FY2026 and RxNorm (2 Nov 2026) as pinned, each checked against the CMS
  and NLM release files on 29 Dec 2026; the spec's ICD-10 codes are suggestions, and Marcus
  Delaney's arm weakness is I69.034 (monoplegia of the upper limb), not I69.054 (hemiparesis).
  SNOMED CT isn't loaded (Q8), so the allergy reactions reuse ``history.py``'s codes and the
  aneurysm, shunt and bowel operations are written as text only (no code).

As shri_migrator, in the demo clinic, as the demo doctor, after ``stroke``. Fixed IDs: the demo
layer's patient and past-visit kinds (n 23 to 31, their visits 231 to 319), pack 2's order,
report, acknowledgement and future-booking kinds (3001 onward for the labs, 3501 onward for the
imaging), and the outside hospital of ``stroke.py`` (``RESULT_ORG`` n 4). No new kind. A patient
whose first past booking exists is skipped, so a second run changes nothing.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass, replace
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
from app.db.seed.cohort import (
    AFTER,
    COHORT_ORDER,
    COHORT_REPORT,
    EARLY,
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
    role,
    rx,
    sct,
)
from app.db.seed.starter import sid
from app.db.seed.stroke import (
    ACETAMINOPHEN_500,
    AMLODIPINE_5,
    AMLODIPINE_10,
    ATORVASTATIN_20,
    ATORVASTATIN_40,
    CT_HEAD,
    CTA_HEAD_NECK,
    E78_5,
    F32_A,
    HOSPITAL,
    HOSPITAL_NAME,
    I10,
    I61_1,
    LISINOPRIL_10,
    LISINOPRIL_20,
    MR_BRAIN,
    R51_9,
    SERTRALINE_50,
    Z87_891,
    Scan,
    _cbc,
    _encounter,
)

M = MAPPERS
D, T = dt.date, dt.time
#: The first order and report numbers of the labs and of the imaging (``COHORT_ORDER`` and
#: ``COHORT_REPORT``): after pack 2's (1 to about 60) and the stroke patients' (2001 onward).
LAB_FIRST, SCAN_FIRST = 3001, 3501
#: Who started a medicine in hospital, and the outside oncology practice.
HOSPITAL_TEAM = f"the hospital team, {HOSPITAL_NAME}"
ONCOLOGY = "Outside oncology practice (synthetic)"
NEUROSURGERY = f"Neurosurgery, {HOSPITAL_NAME}"

# --------------------------------------------------------------------------------------- codes
I60_11 = icd("I60.11", "Nontraumatic subarachnoid hemorrhage from right middle cerebral artery")
I60_2 = icd("I60.2", "Nontraumatic subarachnoid hemorrhage from anterior communicating artery")
I60_32 = icd("I60.32", "Nontraumatic subarachnoid hemorrhage from left posterior communicating "
                       "artery")
I60_4 = icd("I60.4", "Nontraumatic subarachnoid hemorrhage from basilar artery")
I60_6 = icd("I60.6", "Nontraumatic subarachnoid hemorrhage from other intracranial arteries")
I60_8 = icd("I60.8", "Other nontraumatic subarachnoid hemorrhage")
I69_011 = icd("I69.011", "Memory deficit following nontraumatic subarachnoid hemorrhage")
I69_014 = icd("I69.014", "Frontal lobe and executive function deficit following nontraumatic "
                         "subarachnoid hemorrhage")
I69_018 = icd("I69.018", "Other symptoms and signs involving cognitive functions following "
                         "nontraumatic subarachnoid hemorrhage")
I69_034 = icd("I69.034", "Monoplegia of upper limb following nontraumatic subarachnoid "
                         "hemorrhage affecting left non-dominant side")
I69_093 = icd("I69.093", "Ataxia following nontraumatic subarachnoid hemorrhage")
I69_098 = icd("I69.098", "Other sequelae following nontraumatic subarachnoid hemorrhage")
I69_120 = icd("I69.120", "Aphasia following nontraumatic intracerebral hemorrhage")
Z98_2 = icd("Z98.2", "Presence of cerebrospinal fluid drainage device")
Z98_890 = icd("Z98.890", "Other specified postprocedural states")
R47_01 = icd("R47.01", "Aphasia")
R40_0 = icd("R40.0", "Somnolence")
R11_10 = icd("R11.10", "Vomiting, unspecified")
R55 = icd("R55", "Syncope and collapse")
H53_2 = icd("H53.2", "Diplopia")
H49_02 = icd("H49.02", "Third [oculomotor] nerve palsy, left eye")
H49_22 = icd("H49.22", "Sixth [abducent] nerve palsy, left eye")
R26_89 = icd("R26.89", "Other abnormalities of gait and mobility")
Z91_81 = icd("Z91.81", "History of falling")
Z63_6 = icd("Z63.6", "Dependent relative needing care at home")
M17_0 = icd("M17.0", "Bilateral primary osteoarthritis of knee")
R73_03 = icd("R73.03", "Prediabetes")
F10_10 = icd("F10.10", "Alcohol abuse, uncomplicated")
F10_11 = icd("F10.11", "Alcohol abuse, in remission")
F17_210 = icd("F17.210", "Nicotine dependence, cigarettes, uncomplicated")
Z00_00 = icd("Z00.00", "Encounter for general adult medical examination without abnormal "
                       "findings")
Z00_01 = icd("Z00.01", "Encounter for general adult medical examination with abnormal findings")
E11_22 = icd("E11.22", "Type 2 diabetes mellitus with diabetic chronic kidney disease")
I12_9 = icd("I12.9", "Hypertensive chronic kidney disease with stage 1 through stage 4 chronic "
                     "kidney disease, or unspecified chronic kidney disease")
N18_31 = icd("N18.31", "Chronic kidney disease, stage 3a")
R53_83 = icd("R53.83", "Other fatigue")
G43_009 = icd("G43.009", "Migraine without aura, not intractable, without status migrainosus")
E03_9 = icd("E03.9", "Hypothyroidism, unspecified")
Z86_79 = icd("Z86.79", "Personal history of other diseases of the circulatory system")
J45_20 = icd("J45.20", "Mild intermittent asthma, uncomplicated")
J30_2 = icd("J30.2", "Other seasonal allergic rhinitis")
F41_1 = icd("F41.1", "Generalized anxiety disorder")
Z85_3 = icd("Z85.3", "Personal history of malignant neoplasm of breast")
Z92_3 = icd("Z92.3", "Personal history of irradiation")
Z79_811 = icd("Z79.811", "Long term (current) use of aromatase inhibitors")
M85_89 = icd("M85.89", "Other specified disorders of bone density and structure, multiple "
                       "sites")
Z85_038 = icd("Z85.038", "Personal history of other malignant neoplasm of large intestine")
Z90_49 = icd("Z90.49", "Acquired absence of other specified parts of digestive tract")
N40_1 = icd("N40.1", "Benign prostatic hyperplasia with lower urinary tract symptoms")
#: Relatives' conditions (family history), ICD-10-CM as the history's.
I21_9 = icd("I21.9", "Acute myocardial infarction, unspecified")
I63_9 = icd("I63.9", "Cerebral infarction, unspecified")
I60_9 = icd("I60.9", "Nontraumatic subarachnoid hemorrhage, unspecified")
I67_1 = icd("I67.1", "Cerebral aneurysm, nonruptured")
E11_9 = icd("E11.9", "Type 2 diabetes mellitus without complications")
C50_919 = icd("C50.919", "Malignant neoplasm of unspecified site of unspecified female breast")
C18_9 = icd("C18.9", "Malignant neoplasm of colon, unspecified")
G43_909 = icd("G43.909", "Migraine, unspecified, not intractable, without status migrainosus")
J45_909 = icd("J45.909", "Unspecified asthma, uncomplicated")
M81_0 = icd("M81.0", "Age-related osteoporosis without current pathological fracture")
F10_20 = icd("F10.20", "Alcohol dependence, uncomplicated")
G30_9 = icd("G30.9", "Alzheimer's disease, unspecified")
C61 = icd("C61", "Malignant neoplasm of prostate")
#: RxNorm SCD products (RxNorm 2 Nov 2026), with their ingredients; the first group as in
#: ``cohort.py`` and ``history.py``, the second new here, each checked in the release's RXNCONSO.
METFORMIN_500 = cohort.METFORMIN_500                                       # ingredient 6809
GLARGINE_PEN = cohort.GLARGINE_PEN                                          # 274783
NAPROXEN_500 = rx("198014", "naproxen 500 MG Oral Tablet")                  # 7258
PROPRANOLOL_20 = rx("856457", "propranolol HCl 20 MG Oral Tablet")          # 8787
SUMATRIPTAN_50 = rx("313161", "SUMAtriptan succinate 50 MG Oral Tablet")    # 37418
ALBUTEROL_HFA = rx("801092", "albuterol 90 MCG/INHAL Metered Dose Inhaler, 60 ACTUAT, "
                             "Oral Inhalation")                             # 435
CALCIUM_D = rx("428485", "calcium 600 MG / vitamin D3 10 MCG (400 UNT) Oral Tablet, "
                         "Chewable")                                        # 1897, 2418
NIMODIPINE_30 = rx("198037", "nimodipine 30 MG Oral Capsule")               # 7426
LOSARTAN_50 = rx("979492", "losartan potassium 50 MG Oral Tablet")          # 52175
LOSARTAN_100 = rx("979480", "losartan potassium 100 MG Oral Tablet")        # 52175
EMPAGLIFLOZIN_10 = rx("1545658", "empagliflozin 10 MG Oral Tablet")         # 1545653
LEVOTHYROXINE_75 = rx("966222", "levothyroxine sodium 75 MCG Oral Tablet")  # 10582
LEVOTHYROXINE_88 = rx("966253", "levothyroxine sodium 88 MCG Oral Tablet")  # 10582
LETROZOLE_2_5 = rx("200064", "letrozole 2.5 MG Oral Tablet")                # 72965
TAMSULOSIN_0_4 = rx("863669", "tamsulosin HCl 0.4 MG Oral Capsule")         # 77492
MRA_HEAD, DXA = "36881-1", "38268-9"
#: Allergy reactions (SNOMED CT, as ``history.py``; unverified, Q8).
HIVES, NAUSEA, RASH = sct("247472004", "Hives"), sct("422587007", "Nausea"), \
    sct("271807003", "Skin rash")
WHEEZING, UPSET_STOMACH = sct("56018004", "Wheezing"), sct("162059005", "Upset stomach")
MOTHER, FATHER = role("MTH", "mother"), role("FTH", "father")
SISTER, BROTHER = role("SIS", "sister"), role("BRO", "brother")
AUNT = role("MAUNT", "maternal aunt")


def _text(name: str) -> fs.Coded:
    """A procedure or body site written as text only (no code; SNOMED CT isn't loaded)."""
    return fs.Coded(text=name)


#: What each head CT shows, in the spec's own words (PATIENTS.md section 3), by patient.
SHOWS = {
    23: "Large, solid blood clot in the right temporal region, with a little blood in the "
        "nearby fissure",
    24: "One small, solid clot at the outer edge of the left temporal lobe",
    25: "Clot in the midline between the frontal lobes, running into the left ventricle, with "
        "thin blood in the fissures",
    26: "Blood filling both side ventricles and the third ventricle, with blood at the base of "
        "the brain; the ventricles are enlarged",
    27: "Blood filling all the ventricles, with blood around the brainstem",
    28: "Blood filling all the ventricles, and thin blood around the brainstem and in both side "
        "fissures",
    29: "A small amount of blood in front of the brainstem; ventricles normal",
    30: "Blood at the base of the brain and in both side fissures; ventricles slightly enlarged",
    31: "Thin blood spread through both side fissures, more on the right, and at the base of "
        "the brain",
}
#: The outside scan came without the skull (the source removed it; PATIENTS.md section 2).
NO_SKULL = ("Technique: the outside hospital's axial head CT without contrast, received as a "
            "series with the skull removed (brain only), so the skull and scalp can't be "
            "assessed.")


def _bleed_ct(n: int, ordered: int, day: dt.date, at: dt.time, reason: str) -> Scan:
    """The case's head CT: an outside study, read 30 minutes after it was done."""
    shows = SHOWS[n]
    return Scan(ordered, CT_HEAD, (day, at), dt.timedelta(minutes=30), reason,
                (NO_SKULL, f"Findings: {shows}."),
                f"Acute bleed: {shows[0].lower()}{shows[1:]}.", HOSPITAL)


@dataclass(frozen=True)
class BleedPatient:
    chart: CohortPatient
    scans: tuple[Scan, ...]
    #: The head CT's day: the case's report day (``cases.CASES``).
    bleed: dt.date
    allergies: tuple[Allergy, ...]
    family: tuple[Relative, ...]
    surgeries: tuple[Surgery, ...]
    #: The alcohol answer: a SNOMED CT code, or the patient's own words.
    alcohol: fs.Coded | str


#: Birth dates: each spec age holds on the demo day (late December 2026 into the spring).
BORN = {23: D(1968, 4, 17), 24: D(1960, 6, 3), 25: D(1974, 8, 22), 26: D(1965, 3, 9),
        27: D(1962, 7, 14), 28: D(1969, 5, 26), 29: D(1979, 9, 30), 30: D(1957, 4, 11),
        31: D(1955, 6, 19)}
FEMALE = {24, 26, 28, 30}


def _bmp(n: int, day: dt.date, glucose: str, bun: str, creatinine: str, potassium: str
         ) -> tuple[tuple[str, str], ...]:
    """A basic metabolic panel whose eGFR is the CKD-EPI 2021 equation (NIDDK) at the age on
    the draw day."""
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", glucose), ("3094-0", bun), ("2160-0", creatinine), ("2951-2", "139"),
            ("2823-3", potassium), ("2075-0", "102"), ("2028-9", "25"), ("17861-6", "9.4"),
            ("98979-8", str(egfr)))


def _cmp(n: int, day: dt.date, creatinine: str, albumin: str, alt: str, ast: str
         ) -> tuple[tuple[str, str], ...]:
    """A comprehensive metabolic panel (the liver tests with the basic panel)."""
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", "96"), ("3094-0", "13"), ("2160-0", creatinine), ("2951-2", "138"),
            ("2823-3", "4.2"), ("2075-0", "101"), ("2028-9", "26"), ("17861-6", "9.3"),
            ("2885-2", "7.2"), ("1751-7", albumin), ("1975-2", "0.8"), ("6768-6", "88"),
            ("1742-6", alt), ("1920-8", ast), ("98979-8", str(egfr)))


def _hba1c(value: str) -> tuple[tuple[str, str], ...]:
    return (("4548-4", value),)


def patients(anchor: dt.date | None = None) -> tuple[BleedPatient, ...]:
    """The nine patients, in the spec's order. ``anchor`` (the demo day when None) places each
    one's last visit and the age its kidney function is computed at."""
    a = anchor or cohort.demo_day()
    return (_marcus(a), _ruth(a), _victor(a), _diane(a), _samuel(a), _helen(a), _owen(a),
            _joyce(a), _raymond(a))


def _ago(a: dt.date, days: int) -> dt.date:
    return a - dt.timedelta(days=days)


# --------------------------------------------------------------------- 23 Marcus Delaney, 58
def _marcus(a: dt.date) -> BleedPatient:
    """A burst right middle cerebral artery aneurysm with a right temporal clot on 14 March 2024,
    clipped the same day; nimodipine for 21 days; mild left arm weakness since. Hypertension,
    high cholesterol, a former smoker; a CT angiogram of the clip every year."""
    n, bleed = 23, D(2024, 3, 14)
    visits = (
        Visit(D(2023, 6, 13), "Blood pressure and cholesterol follow-up",
              "Quit smoking last year after 30 years of a pack a day. Takes lisinopril 10 mg "
              "and atorvastatin 20 mg. Home blood pressures 140s over 90s.",
              "Blood pressure 146/90. Heart regular, lungs clear, no edema.",
              "Hypertension above goal. High cholesterol. Former smoker.",
              "Increase lisinopril from 10 to 20 mg. Lipid panel and metabolic panel after the "
              "visit. Revisit in 6 months.",
              "Take lisinopril 20 mg every morning. Keep your blood pressure log.",
              (I10, E78_5, Z87_891), ("146/90", 78, "212", "98.4", 16), revisit_months=6),
        Visit(D(2023, 12, 12), "Blood pressure follow-up",
              "Home blood pressures 130s over 80s. Still not smoking.",
              "Blood pressure 138/86. LDL 118 mg/dL in June on atorvastatin 20 mg.",
              "Hypertension improving. High cholesterol above goal.",
              "Increase atorvastatin from 20 to 40 mg. Continue lisinopril 20 mg. Revisit in 6 "
              "months.",
              "Take atorvastatin 40 mg at bedtime.",
              (I10, E78_5), ("138/86", 76, "210", "98.3", 16), revisit_months=6),
        Visit(bleed, "Sudden severe headache",
              "At 08:10, lifting conduit at work, the worst headache of his life came on at "
              "once, then he vomited twice. A coworker drove him here. His left arm feels "
              "heavy.",
              "Blood pressure 192/104. In pain, drowsy but oriented. Neck stiff. Left arm "
              "drifts, strength 4/5; speech normal.",
              "Sudden, worst-ever headache with neck stiffness and left arm weakness: a brain "
              "bleed until shown otherwise.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for his arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 09:55. No aspirin.",
              "You are going to the emergency department by ambulance.",
              (R51_9, R11_10), ("192/104", 96, "210", "98.6", 18)),
        Visit(D(2024, 4, 23), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (14 March to 2 April 2024). A burst right middle cerebral "
              "artery aneurysm with a clot in the right temporal region and a little "
              "subarachnoid blood; the aneurysm was clipped through a craniotomy the same day. "
              "Nimodipine 60 mg every 4 hours for 21 days, finished 4 April; no vessel spasm "
              "needing treatment. Amlodipine 5 mg added for blood pressure. Home on 2 April. "
              "Left arm still weak and clumsy; tired by the afternoon; headaches easing with "
              "acetaminophen.",
              "Blood pressure 134/82. Healed right frontotemporal scar. Left arm 4/5, grip "
              "weaker; speech and walking normal.",
              "Subarachnoid hemorrhage with a right temporal clot from a burst right middle "
              "cerebral artery aneurysm, clipped. Mild left arm weakness. Hypertension.",
              "Continue lisinopril 20 mg, amlodipine 5 mg and atorvastatin 40 mg. "
              "Acetaminophen for headache; no aspirin, ibuprofen or naproxen after the brain "
              "bleed. Outpatient occupational therapy for the left arm. Metabolic panel and "
              "blood count after the visit. Revisit in 3 months.",
              "Use acetaminophen, not ibuprofen. Call 911 for a sudden severe headache.",
              (I60_11, I69_034, I10), ("134/82", 80, "201", "98.3", 16)),
        Visit(D(2024, 7, 23), "Follow-up after the aneurysm clipping",
              "Back at work on light duties since early July. Grip improving with the "
              "exercises. No headaches.",
              "Blood pressure 128/80. Creatinine 0.96 mg/dL in April. Left arm 4+/5.",
              "Mild left arm weakness after the subarachnoid hemorrhage, improving. "
              "Hypertension controlled.",
              "Neurosurgery's plan: a CT angiogram of the clip one year after the bleed, then "
              "yearly; ordered for March. Same medicines. Revisit after it.",
              "Same medicines. The imaging center will call you in March.",
              (I69_034, I10), ("128/80", 76, "203", "98.4", 16), revisit_months=8),
        Visit(D(2025, 3, 20), "One-year follow-up after the brain hemorrhage",
              "Full duties at work since January. Left hand a little slower on fine work.",
              "Blood pressure 126/78. Left arm nearly normal, 5-/5. CT angiography 4 March "
              "2025: the clip in place, no remnant or new aneurysm.",
              "Mild left arm weakness after the subarachnoid hemorrhage, nearly resolved. "
              "Clipped aneurysm, stable. Hypertension. High cholesterol.",
              "Same medicines. Yearly CT angiogram. Lipid panel and metabolic panel after the "
              "visit. Revisit in 6 months.",
              "Same medicines.",
              (I69_034, I10, E78_5), ("126/78", 74, "204", "98.2", 16), revisit_months=6),
        Visit(D(2025, 9, 16), "Blood pressure and cholesterol follow-up",
              "Walks 30 minutes most days. Still not smoking.",
              "Blood pressure 124/78. LDL 72 mg/dL in March on atorvastatin 40 mg.",
              "Hypertension controlled. High cholesterol at goal. Former smoker.",
              "Same medicines. The yearly CT angiogram is ordered for March. Revisit after it.",
              "Same medicines.",
              (I10, E78_5, Z87_891), ("124/78", 72, "202", "98.4", 16), revisit_months=6),
        Visit(D(2026, 3, 24), "Yearly aneurysm and stroke follow-up",
              "No headaches. Left hand back to normal for most work.",
              "Blood pressure 122/76. CT angiography 10 March 2026: the clip in place, no "
              "remnant or new aneurysm, unchanged from 2025.",
              "Mild left arm weakness after the subarachnoid hemorrhage, stable. Clipped "
              "aneurysm, stable. Hypertension controlled.",
              "Same medicines; still no aspirin or NSAIDs. Revisit in 6 months.",
              "Same medicines.",
              (I69_034, I10), ("122/76", 72, "201", "98.3", 16), revisit_months=6),
        Visit(-38, "Six-month blood pressure and stroke follow-up",
              "Feels well. Home blood pressures about 120/75.",
              "Blood pressure 122/76. Left arm strength normal; grip slightly weaker on the "
              "left.",
              "Hypertension controlled. Mild left arm weakness after the subarachnoid "
              "hemorrhage, stable.",
              "Same medicines. Next CT angiogram in March. Metabolic panel after the visit. "
              "Revisit in 4 months, after it.",
              "Same medicines. Call 911 for a sudden severe headache.",
              (I10, I69_034), ("122/76", 70, "200", "98.4", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Marcus", "Delaney", BORN[n], "male", 1, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Electrician", "Construction",
                       "Example Electric Company (synthetic)"),
        Decimal("71"), visits,
        (Lab(0, 0, "24331-1", AFTER, "High cholesterol on atorvastatin 20 mg",
             results._lipids("198", "42", "118", "190")),
         Lab(0, 0, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(n, visits[0].day(a), "101", "15", "0.92", "4.3")),
         Lab(3, 3, "24321-2", AFTER, "After the brain hemorrhage, on new medicines",
             _bmp(n, visits[3].day(a), "98", "16", "0.96", "4.4")),
         Lab(3, 3, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("7.4", "4.9", "14.6", "43", "89", "262")),
         Lab(5, 5, "24331-1", AFTER, "High cholesterol on atorvastatin 40 mg",
             results._lipids("146", "46", "72", "140")),
         Lab(5, 5, "24321-2", AFTER, "Hypertension on lisinopril and amlodipine",
             _bmp(n, visits[5].day(a), "97", "15", "0.98", "4.3")),
         Lab(8, 8, "24321-2", AFTER, "Hypertension on lisinopril and amlodipine",
             _bmp(n, visits[8].day(a), "99", "16", "1.00", "4.4"))),
        problems=(
            Problem(I10, "2016", "On lisinopril 20 mg and amlodipine 5 mg since April 2024."),
            Problem(E78_5, "2016", "On atorvastatin 40 mg since December 2023."),
            Problem(Z87_891, "2022", "Smoked a pack a day for 30 years; quit in 2022."),
            Problem(I69_034, "2024-03", "Left arm, after a burst right middle cerebral artery "
                                        "aneurysm, 14 March 2024. No aspirin or NSAIDs since.",
                    at=3),
            Problem(Z98_890, "2024-03", "Right middle cerebral artery aneurysm clipped on 14 "
                                        "March 2024; CT angiogram every year.", at=3)),
        medications=(
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily", D(2016, 5, 10),
                           DR_GREENE, "For hypertension.", ended=D(2023, 6, 13),
                           stop_reason="increased to 20 mg."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily", D(2023, 6, 13),
                           DR_GREENE, "For hypertension."),
            ListMedication(ATORVASTATIN_20, "20 mg (1 tablet) by mouth at bedtime",
                           D(2016, 5, 10), DR_GREENE, "For high cholesterol.",
                           ended=D(2023, 12, 12), stop_reason="increased to 40 mg."),
            ListMedication(ATORVASTATIN_40, "40 mg (1 tablet) by mouth at bedtime",
                           D(2023, 12, 12), DR_GREENE, "For high cholesterol."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) by mouth every 4 hours for 21 "
                           "days", bleed, HOSPITAL_TEAM,
                           "After the burst aneurysm, as the FDA label gives it.",
                           ended=D(2024, 4, 4), stop_reason="21-day course completed."),
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily", D(2024, 4, 23),
                           HOSPITAL_TEAM, "For hypertension; started in hospital, continued."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2024, 4, 23),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed.")),
        booking=(84, "Blood pressure and aneurysm follow-up"),
        smoking=EX_SMOKER)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 35), "Sudden worst-ever headache, neck stiffness and left "
                                          "arm weakness"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 45)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: a lobulated aneurysm at the right middle cerebral artery bifurcation, "
              "about 7 mm, pointing toward the clot. No other aneurysm. Neck vessels normal."),
             "Right middle cerebral artery bifurcation aneurysm, the likely source of the "
             "bleed.", HOSPITAL),
        Scan(4, CTA_HEAD_NECK, (D(2025, 3, 4), T(8, 30)), dt.timedelta(hours=6),
             "One year after a clipped right middle cerebral artery aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm clip at the right middle cerebral artery bifurcation with "
              "no filling of the aneurysm and no remnant. No new aneurysm. A small healed "
              "area in the right temporal lobe."),
             "Clipped right middle cerebral artery aneurysm, completely excluded. No new "
             "aneurysm."),
        Scan(6, CTA_HEAD_NECK, (D(2026, 3, 10), T(8, 30)), dt.timedelta(hours=6),
             "Yearly check of a clipped right middle cerebral artery aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: the clip unchanged, no remnant, no new aneurysm."),
             "Stable clipped aneurysm; nothing new."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("2670", "codeine"), "intolerance", "low", NAUSEA, "moderate",
                 "Nausea and vomiting after a dose for a dental extraction.", D(2005, 3, 1),
                 "Uses acetaminophen."),),
        (Relative(FATHER, "male", I21_9, 62, True, "Died of a heart attack at 62.",
                  contributed_to_death=True),
         Relative(MOTHER, "female", I10, 50, False, "Living, 81.")),
        (Surgery(_text("Right craniotomy and clipping of a right middle cerebral artery "
                       "aneurysm"), "2024-03-14", _text("Right middle cerebral artery"),
                 f"At {HOSPITAL_NAME}, the day of the bleed."),
         Surgery(sct("80146002", "Appendectomy"), "1990", sct("66754008", "Appendix"),
                 "Age 22.")),
        OCCASIONAL_DRINKER)


# ----------------------------------------------------------------------- 24 Ruth Ashworth, 66
def _ruth(a: dt.date) -> BleedPatient:
    """A small cortical left temporal intracerebral hemorrhage on 2 September 2025, put down to
    blood pressure; no surgery; word-finding trouble, improving with speech therapy. Knee
    osteoarthritis (naproxen stopped for good after the bleed), prediabetes."""
    n, bleed = 24, D(2025, 9, 2)
    visits = (
        Visit(D(2024, 2, 6), "Knee pain and blood pressure",
              "Both knees ache on stairs and after gardening. Takes naproxen 500 mg twice a "
              "day most days. Lisinopril 10 mg every morning.",
              "Blood pressure 148/88. Both knees with crepitus and bony enlargement, no "
              "effusion.",
              "Bilateral knee osteoarthritis. Hypertension above goal; naproxen can raise blood "
              "pressure.",
              "Increase lisinopril from 10 to 20 mg. Use naproxen only on bad days; physical "
              "therapy for the knees. Metabolic panel and HbA1c after the visit. Revisit in 6 "
              "months.",
              "Take lisinopril 20 mg every morning. Try to use naproxen less.",
              (M17_0, I10), ("148/88", 76, "176", "98.4", 16), revisit_months=6),
        Visit(D(2024, 8, 20), "Blood pressure follow-up",
              "Misses lisinopril some mornings. Knees better after therapy; naproxen a few "
              "times a week.",
              "Blood pressure 146/90. HbA1c 6.0% in February: prediabetes.",
              "Hypertension above goal, missed doses. Prediabetes. Knee osteoarthritis.",
              "A second blood pressure medicine offered; she prefers to take lisinopril every "
              "day first. Pill box. National Diabetes Prevention Program information. "
              "Revisit in 6 months.",
              "Take lisinopril every day. Check your blood pressure at home twice a week.",
              (I10, R73_03, M17_0), ("146/90", 78, "175", "98.3", 16), revisit_months=6),
        Visit(D(2025, 4, 1), "Blood pressure follow-up; dry cough",
              "A dry, tickly cough for 3 months, worse at night. No fever or wheeze. Stopped "
              "lisinopril herself 2 weeks ago because of it.",
              "Blood pressure 152/92. Lungs clear.",
              "Dry cough from lisinopril (an ACE inhibitor). Hypertension above goal.",
              "Lisinopril stopped for good; losartan 50 mg started. Revisit in 6 months, "
              "sooner if home readings stay over 140.",
              "Take losartan 50 mg every morning. The cough should settle within a few weeks.",
              (I10,), ("152/92", 80, "174", "98.4", 16), revisit_months=6),
        Visit(bleed, "Sudden headache and trouble finding words",
              "Her husband drove her in: at 07:30 a sudden headache, and since then she "
              "can't find the words she wants and mixes them up. No weakness. Took naproxen "
              "for her knees last night.",
              "Blood pressure 204/112. Alert. Fluent speech with long pauses and wrong words; "
              "names 2 of 5 objects; understands and follows commands. No weakness or facial "
              "droop.",
              "Sudden headache with new language trouble and very high blood pressure: a brain "
              "bleed or stroke.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for her arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 10:00. Naproxen held.",
              "You are going to the emergency department by ambulance. Take no naproxen.",
              (R51_9, R47_01), ("204/112", 92, "174", "98.6", 18)),
        Visit(D(2025, 9, 30), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (2 to 9 September 2025). A small bleed at the surface of the "
              "left temporal lobe; CT angiography showed no aneurysm or malformation and brain "
              "MRI on 4 September no other bleeds and no mass. Blood pressure lowered in "
              "intensive care; no surgery; put down to high blood pressure. Losartan raised to "
              "100 mg and amlodipine 5 mg added. Speech therapy started; still searches for "
              "words, especially names.",
              "Blood pressure 136/84. Mild word-finding pauses in conversation; understands "
              "well; reads aloud slowly. No weakness.",
              "Intracerebral hemorrhage, left temporal (cortical), from hypertension. "
              "Word-finding trouble (aphasia), improving. Hypertension. Knee osteoarthritis.",
              "Naproxen stopped for good after the brain bleed; acetaminophen for the knees. "
              "No aspirin. Continue losartan 100 mg and amlodipine 5 mg. Outpatient speech "
              "therapy. Metabolic panel and blood count after the visit. Revisit in 3 months.",
              "Do not take naproxen, ibuprofen or aspirin. Use acetaminophen for your knees.",
              (I61_1, I69_120, I10, M17_0), ("136/84", 78, "171", "98.3", 16)),
        Visit(D(2025, 12, 11), "Brain hemorrhage follow-up",
              "Speech therapy every week. Fewer pauses; reading the newspaper again. Knees "
              "manageable with acetaminophen and the exercises.",
              "Blood pressure 130/80. Creatinine 0.82 mg/dL in September. Occasional "
              "word-finding pause.",
              "Aphasia after the intracerebral hemorrhage, improving. Hypertension controlled. "
              "Knee osteoarthritis.",
              "Same medicines. HbA1c and lipid panel after the visit. Revisit in 4 months.",
              "Same medicines. Keep doing the speech exercises.",
              (I69_120, I10, M17_0), ("130/80", 74, "170", "98.4", 16), revisit_months=4),
        Visit(D(2026, 4, 23), "Follow-up",
              "Finished speech therapy in March. Words come slowly only when she is tired.",
              "Blood pressure 126/78. HbA1c 6.1% and LDL 124 mg/dL in December.",
              "Aphasia after the intracerebral hemorrhage, nearly resolved. Prediabetes. "
              "Hypertension controlled.",
              "Diet and walking for prediabetes. Brain MRI at one year, in September. Same "
              "medicines. Revisit after it.",
              "Same medicines. The imaging center will call you.",
              (I69_120, R73_03, I10), ("126/78", 72, "168", "98.2", 16), revisit_months=6),
        Visit(-45, "Follow-up after the one-year MRI",
              "Feels well. Walks with a friend most mornings.",
              "Blood pressure 124/76. Brain MRI 8 September 2026: the healed left temporal "
              "bleed, no new bleeding and no microbleeds.",
              "Aphasia after the intracerebral hemorrhage, nearly resolved. Hypertension "
              "controlled. Prediabetes.",
              "Same medicines; no NSAIDs or aspirin. Metabolic panel after the visit. Revisit "
              "in 5 months.",
              "Same medicines.",
              (I69_120, I10, R73_03), ("124/76", 72, "167", "98.4", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Ruth", "Ashworth", BORN[n], "female", 2, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired schoolteacher", "Educational services",
                       "Example Unified School District (synthetic, retired)"),
        Decimal("64"), visits,
        (Lab(0, 0, "24321-2", AFTER, "Hypertension on lisinopril; naproxen",
             _bmp(n, visits[0].day(a), "104", "17", "0.80", "4.5")),
         Lab(0, 0, "4548-4", AFTER, "Diabetes screen", _hba1c("6.0")),
         Lab(4, 4, "24321-2", AFTER, "After the brain hemorrhage, on new medicines",
             _bmp(n, visits[4].day(a), "99", "15", "0.82", "4.3")),
         Lab(4, 4, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("6.6", "4.3", "13.1", "39", "91", "236")),
         Lab(5, 5, "4548-4", AFTER, "Prediabetes", _hba1c("6.1")),
         Lab(5, 5, "24331-1", AFTER, "Cardiovascular risk",
             results._lipids("210", "56", "124", "150")),
         Lab(7, 7, "24321-2", AFTER, "Hypertension on losartan and amlodipine",
             _bmp(n, visits[7].day(a), "98", "16", "0.84", "4.4"))),
        problems=(
            Problem(I10, "2015", "On losartan 100 mg and amlodipine 5 mg since September "
                                 "2025 (lisinopril stopped for a cough)."),
            Problem(M17_0, "2019", "Acetaminophen and exercises; no NSAIDs since the brain "
                                   "bleed of September 2025."),
            Problem(R73_03, "2024-02", "HbA1c 6.0% in February 2024, 6.1% in December 2025.",
                    at=1),
            Problem(I69_120, "2025-09", "Word-finding trouble after a left temporal "
                                        "intracerebral hemorrhage, 2 September 2025.", at=4)),
        medications=(
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily", D(2015, 9, 8),
                           DR_GREENE, "For hypertension.", ended=D(2024, 2, 6),
                           stop_reason="increased to 20 mg."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily", D(2024, 2, 6),
                           DR_GREENE, "For hypertension.", ended=D(2025, 4, 1),
                           stop_reason="dry cough (a known effect of ACE inhibitors); changed "
                                       "to losartan."),
            ListMedication(LOSARTAN_50, "50 mg (1 tablet) by mouth once daily", D(2025, 4, 1),
                           DR_GREENE, "For hypertension, in place of lisinopril.",
                           ended=D(2025, 9, 30),
                           stop_reason="raised to 100 mg in hospital after the brain bleed."),
            ListMedication(LOSARTAN_100, "100 mg (1 tablet) by mouth once daily",
                           D(2025, 9, 30), HOSPITAL_TEAM,
                           "For hypertension after the brain hemorrhage."),
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily", D(2025, 9, 30),
                           HOSPITAL_TEAM, "For hypertension after the brain hemorrhage."),
            ListMedication(NAPROXEN_500, "500 mg (1 tablet) by mouth twice daily with food as "
                           "needed for knee pain", D(2019, 4, 2), DR_GREENE,
                           "Knee osteoarthritis.", ended=bleed,
                           stop_reason="brain hemorrhage; no NSAIDs from now on."),
            ListMedication(ACETAMINOPHEN_500, "1,000 mg (2 tablets) by mouth every 8 hours as "
                           "needed for knee pain, at most 3,000 mg a day", D(2025, 9, 30),
                           DR_GREENE, "Knee osteoarthritis, in place of naproxen.")),
        booking=(98, "Blood pressure and speech follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 3, bleed, T(10, 40), "Sudden headache and new word-finding trouble, blood "
                                          "pressure 204/112"),
        Scan(3, CTA_HEAD_NECK, (bleed, T(10, 50)), dt.timedelta(minutes=30),
             "Left temporal brain bleed: look for a vascular cause",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: no aneurysm, arteriovenous malformation or venous thrombosis. No "
              "contrast within the clot. Neck vessels normal."),
             "No vascular cause of the left temporal bleed.", HOSPITAL),
        Scan(3, MR_BRAIN, (D(2025, 9, 4), T(9, 0)), dt.timedelta(hours=4),
             "Left temporal brain bleed: look for an underlying cause",
             ("Technique: brain MRI without and with contrast, with susceptibility-weighted "
              "images.",
              "Findings: the recent bleed at the outer edge of the left temporal lobe, with "
              "mild surrounding swelling. No other bleeds, no microbleeds, no enhancing mass. "
              "Mild white-matter change for age."),
             "Recent left temporal cortical bleed with no underlying mass and no other "
             "bleeds.", HOSPITAL),
        Scan(6, MR_BRAIN, (D(2026, 9, 8), T(8, 0)), dt.timedelta(hours=6),
             "One year after a left temporal intracerebral hemorrhage",
             ("Technique: brain MRI without contrast, with susceptibility-weighted images.",
              "Findings: a small healed cavity with old blood products at the outer edge of "
              "the left temporal lobe. No new bleeding, no microbleeds, no mass."),
             "Healed left temporal bleed; nothing new."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("10180", "sulfamethoxazole"), "allergy", "low", RASH, "moderate",
                 "Itchy rash over the trunk on day 5 of a course for a urinary infection.",
                 D(1998, 7, 1), "Avoid sulfonamide antibiotics."),),
        (Relative(MOTHER, "female", I63_9, 78, True, "Died after a stroke at 80.",
                  contributed_to_death=True),
         Relative(BROTHER, "male", E11_9, 60, False, "Living, 70.")),
        (Surgery(sct("11466000", "Cesarean section"), "1988-10", sct("35039007", "Uterus"),
                 "Her son's birth."),
         Surgery(sct("38102005", "Cholecystectomy"), "2009", sct("28231008", "Gallbladder"),
                 "Laparoscopic, for gallstones.")),
        OCCASIONAL_DRINKER)


# -------------------------------------------------------------------- 25 Victor Lindqvist, 52
def _victor(a: dt.date) -> BleedPatient:
    """A burst anterior communicating artery aneurysm on 21 November 2023, a clot between the
    frontal lobes running into the left ventricle; coiled; a drain for 9 days. Slower planning
    and memory since; back at work part time. Hypertension; heavy drinking, stopped since."""
    n, bleed = 25, D(2023, 11, 21)
    visits = (
        Visit(D(2022, 10, 18), "Blood pressure check",
              "Referred by his workplace screening. Drinks 4 to 6 beers most evenings. No "
              "chest pain or headaches.",
              "Blood pressure 152/96, and 150/94 repeated. Heart regular. Liver not enlarged.",
              "Hypertension, new. Heavy alcohol use.",
              "Amlodipine 5 mg started. Alcohol and blood pressure discussed; advised to cut "
              "down to at most 2 drinks a day. Metabolic panel with liver tests and blood "
              "count after the visit. Revisit in 3 months.",
              "Take amlodipine every morning. Cut down on alcohol.",
              (I10, F10_10), ("152/96", 84, "218", "98.4", 16)),
        Visit(D(2023, 1, 24), "Blood pressure and alcohol follow-up",
              "Down to 2 or 3 beers on most evenings.",
              "Blood pressure 144/92. AST 64 and ALT 58 U/L, MCV 101 fL in October: fit "
              "heavy drinking.",
              "Hypertension above goal. Alcohol use, heavy, cutting down.",
              "Increase amlodipine from 5 to 10 mg. Keep cutting down; support offered. "
              "Revisit in 6 months.",
              "Take amlodipine 10 mg every morning.",
              (I10, F10_10), ("144/92", 82, "216", "98.3", 16), revisit_months=6),
        Visit(bleed, "Sudden severe headache and a faint",
              "At 07:45 at home a sudden, severe headache, then he fainted for under a minute. "
              "His wife drove him in. Vomited in the car. Confused about the date.",
              "Blood pressure 186/108. Drowsy, opens eyes to voice, oriented to person only. "
              "Neck stiff. Moves all limbs.",
              "Sudden severe headache with a faint, confusion and neck stiffness: a "
              "subarachnoid hemorrhage until shown otherwise.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for his arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 09:50.",
              "You are going to the emergency department by ambulance.",
              (R51_9, R55, R40_0), ("186/108", 102, "214", "98.8", 18)),
        Visit(D(2024, 1, 16), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (21 November to 15 December 2023) and the inpatient "
              "rehabilitation summary (15 December to 5 January). A burst anterior "
              "communicating artery aneurysm, coiled the same day; an external ventricular "
              "drain for 9 days, removed without needing a shunt; nimodipine for 21 days; "
              "watched for alcohol withdrawal, none severe. Lisinopril 10 mg added. No alcohol "
              "since 21 November. His wife says he is slow to plan, forgets appointments and "
              "loses track in conversations.",
              "Blood pressure 132/84. Slow on a trail-making task; recalls 2 of 5 words at "
              "5 minutes. Walks normally.",
              "Subarachnoid hemorrhage from a burst anterior communicating artery aneurysm, "
              "coiled, with a frontal clot into the left ventricle. Planning (executive) and "
              "memory problems after it. Hypertension. Alcohol use, now stopped.",
              "Neuropsychology referral and cognitive rehabilitation. No driving until "
              "cleared. No alcohol. No aspirin or NSAIDs; acetaminophen for headache. Brain "
              "MR angiography of the coils at 6 months. Metabolic panel with liver tests and "
              "blood count after the visit. Revisit in 4 months.",
              "Use a phone calendar for every appointment. No alcohol. Use acetaminophen, not "
              "ibuprofen.",
              (I60_2, I69_014, I69_011, I10), ("132/84", 80, "201", "98.3", 16)),
        Visit(D(2024, 5, 14), "Follow-up after the aneurysm coiling",
              "Cognitive rehabilitation twice a week. Still slow with tasks of many steps. No "
              "alcohol since November.",
              "Blood pressure 128/80. AST 32 and ALT 30 U/L in January. MR angiography 7 May "
              "2024: the coils stable, no regrowth.",
              "Planning and memory problems after the subarachnoid hemorrhage, slowly "
              "improving. Alcohol use in remission. Hypertension controlled.",
              "Return to work part time with a written plan (letter for his employer). Yearly "
              "MR angiography. Same medicines. Revisit in 6 months.",
              "Start with 4 hours a day, 5 days a week.",
              (I69_014, I69_011, F10_11), ("128/80", 76, "203", "98.4", 16), revisit_months=6),
        Visit(D(2024, 11, 12), "Follow-up; back at work part time",
              "Works 20 hours a week in logistics, with reminders on his phone. Tired by the "
              "end of a shift. No alcohol.",
              "Blood pressure 126/80. Neuropsychology (outside, October): slowed planning and "
              "working memory, moderate, expected to improve slowly.",
              "Planning and memory problems after the subarachnoid hemorrhage. Hypertension "
              "controlled. Alcohol use in remission.",
              "Stay at 20 hours for now. Same medicines. Lipid panel and metabolic panel "
              "after the visit. Revisit in 6 months, after the yearly MR angiography.",
              "Same medicines.",
              (I69_014, I10, F10_11), ("126/80", 74, "205", "98.2", 16), revisit_months=6),
        Visit(D(2025, 5, 20), "Yearly aneurysm follow-up",
              "Driving again since March, cleared by neuropsychology. Same hours at work.",
              "Blood pressure 124/78. LDL 110 mg/dL in November. MR angiography 13 May 2025: "
              "the coils stable, no regrowth or new aneurysm.",
              "Coiled anterior communicating artery aneurysm, stable. Planning problems after "
              "the subarachnoid hemorrhage. Hypertension.",
              "Next MR angiography in 2 years. Same medicines. Revisit in 6 months.",
              "Same medicines.",
              (I69_014, I10), ("124/78", 74, "204", "98.4", 16), revisit_months=6),
        Visit(D(2025, 12, 4), "Two years after the brain hemorrhage",
              "Two years without alcohol. Still part time; finds noise and multitasking hard.",
              "Blood pressure 124/78. Recalls 4 of 5 words at 5 minutes.",
              "Planning and memory problems after the subarachnoid hemorrhage, stable. "
              "Alcohol use in remission.",
              "Same medicines. Metabolic panel after the visit. Revisit in 6 months.",
              "Same medicines.",
              (I69_014, I69_011, F10_11), ("124/78", 72, "206", "98.3", 16), revisit_months=6),
        Visit(-49, "Follow-up",
              "Steady at 20 hours a week. Uses lists and phone reminders for everything.",
              "Blood pressure 122/78. Creatinine 0.94 mg/dL in December.",
              "Planning and memory problems after the subarachnoid hemorrhage, stable. "
              "Hypertension controlled. Alcohol use in remission.",
              "Same medicines; no NSAIDs or aspirin. MR angiography in May. Revisit in 5 "
              "months.",
              "Same medicines. Call 911 for a sudden severe headache.",
              (I69_014, I10, F10_11), ("122/78", 72, "205", "98.4", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Victor", "Lindqvist", BORN[n], "male", 1, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Logistics coordinator",
                       "Transportation and warehousing", "Example Freight Lines (synthetic)"),
        Decimal("72"), visits,
        (Lab(0, 0, "24323-8", AFTER, "Hypertension; heavy alcohol use",
             _cmp(n, visits[0].day(a), "0.90", "4.1", "58", "64")),
         Lab(0, 0, "58410-2", AFTER, "Heavy alcohol use",
             _cbc("6.2", "4.4", "14.8", "44", "101", "168")),
         Lab(3, 3, "24323-8", AFTER, "After the brain hemorrhage; no alcohol",
             _cmp(n, visits[3].day(a), "0.92", "4.0", "30", "32")),
         Lab(3, 3, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("6.8", "4.6", "14.2", "42", "95", "244")),
         Lab(5, 5, "24331-1", AFTER, "Cardiovascular risk",
             results._lipids("182", "48", "110", "120")),
         Lab(5, 5, "24321-2", AFTER, "Hypertension",
             _bmp(n, visits[5].day(a), "94", "14", "0.93", "4.2")),
         Lab(7, 7, "24321-2", AFTER, "Hypertension",
             _bmp(n, visits[7].day(a), "95", "15", "0.94", "4.3"))),
        problems=(
            Problem(I10, "2022-10", "On amlodipine 10 mg and lisinopril 10 mg."),
            Problem(F10_10, "2022-10", "4 to 6 beers most evenings until November 2023.",
                    abatement="2023-11"),
            Problem(I69_014, "2023-11", "After a burst anterior communicating artery aneurysm, "
                                        "21 November 2023.", at=3),
            Problem(I69_011, "2023-11", "After the same bleed.", at=3),
            Problem(F10_11, "2023-11", "No alcohol since 21 November 2023.", at=4)),
        medications=(
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily",
                           D(2022, 10, 18), DR_GREENE, "For hypertension.",
                           ended=D(2023, 1, 24), stop_reason="increased to 10 mg."),
            ListMedication(AMLODIPINE_10, "10 mg (1 tablet) by mouth once daily",
                           D(2023, 1, 24), DR_GREENE, "For hypertension."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) by mouth every 4 hours for 21 "
                           "days", bleed, HOSPITAL_TEAM,
                           "After the burst aneurysm, as the FDA label gives it.",
                           ended=D(2023, 12, 12), stop_reason="21-day course completed."),
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2024, 1, 16), HOSPITAL_TEAM,
                           "For hypertension; started in hospital, continued."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2024, 1, 16),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed.")),
        booking=(112, "Blood pressure and memory follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 30), "Sudden severe headache with a faint and confusion"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 40)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm of the anterior communicating artery, about 6 mm, "
              "pointing up and forward. No other aneurysm."),
             "Anterior communicating artery aneurysm, the likely source of the bleed.",
             HOSPITAL),
        Scan(3, MRA_HEAD, (D(2024, 5, 7), T(8, 0)), dt.timedelta(hours=6),
             "Six months after a coiled anterior communicating artery aneurysm",
             ("Technique: MR angiography of the head vessels without contrast "
              "(time-of-flight).",
              "Findings: the coil mass at the anterior communicating artery, with no flow "
              "into the aneurysm and no regrowth. No new aneurysm."),
             "Stable coiled anterior communicating artery aneurysm."),
        Scan(5, MRA_HEAD, (D(2025, 5, 13), T(8, 0)), dt.timedelta(hours=6),
             "Yearly check of a coiled anterior communicating artery aneurysm",
             ("Technique: MR angiography of the head vessels without contrast "
              "(time-of-flight).",
              "Findings: the coil mass unchanged, no flow into the aneurysm, no new "
              "aneurysm."),
             "Stable coiled aneurysm; nothing new."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("723", "amoxicillin"), "allergy", "low", HIVES, "moderate",
                 "Hives on day 3 of a course for a sinus infection.", D(2011, 2, 1),
                 "Avoid penicillins."),),
        (Relative(MOTHER, "female", I67_1, 64, False,
                  "An unruptured brain aneurysm found at 64, watched with scans; living, 76."),
         Relative(FATHER, "male", F10_20, 40, True, "Alcohol dependence; died at 66.")),
        (Surgery(_text("Endovascular coiling of an anterior communicating artery aneurysm"),
                 "2023-11-21", _text("Anterior communicating artery"),
                 f"At {HOSPITAL_NAME}, the day of the bleed."),
         Surgery(_text("External ventricular drain"), "2023-11-21", _text("Right frontal"),
                 "Removed after 9 days; no shunt needed.")),
        "No alcohol since 21 November 2023; before that 4 to 6 beers most evenings.")


# ---------------------------------------------------------------------- 26 Diane Kowalski, 61
def _diane(a: dt.date) -> BleedPatient:
    """A burst anterior communicating artery aneurysm on 9 May 2022 with blood filling the
    ventricles and hydrocephalus: coiled, a drain, then a permanent shunt; seven weeks in
    hospital and two months of rehabilitation. Serious lasting disability: walks with a cane
    or walker, needs her husband for money and medicines. Depression, hypertension."""
    n, bleed = 26, D(2022, 5, 9)
    visits = (
        Visit(D(2021, 9, 14), "Annual physical",
              "No complaints. Smokes 10 cigarettes a day. Not on any medicines.",
              "Blood pressure 148/92, and 146/90 repeated. Heart regular, lungs clear.",
              "Adult physical exam with abnormal findings: hypertension, new. Cigarette "
              "smoking.",
              "Lisinopril 10 mg started. Advised to quit smoking; she isn't ready. Lipid panel "
              "and metabolic panel after the visit. Revisit in 4 months.",
              "Take lisinopril every morning. Call the quitline when you are ready.",
              (Z00_01, I10, F17_210), ("148/92", 80, "158", "98.4", 16), revisit_months=4),
        Visit(D(2022, 1, 11), "Blood pressure follow-up",
              "Takes lisinopril every day. Still smoking 10 a day.",
              "Blood pressure 142/88. LDL 134 mg/dL in September.",
              "Hypertension above goal. Cigarette smoking.",
              "Increase lisinopril from 10 to 20 mg. Smoking raises the risk of heart disease "
              "and stroke: advised again to quit. Revisit in 6 months.",
              "Take lisinopril 20 mg every morning.",
              (I10, F17_210), ("142/88", 78, "157", "98.3", 16), revisit_months=6),
        Visit(bleed, "Sudden headache, vomiting and drowsiness",
              "Her husband brought her in at 09:00: a sudden, severe headache at 08:15 while "
              "gardening, then vomiting three times. In the exam room she became drowsier.",
              "Blood pressure 196/110. Opens eyes to voice, confused, follows simple commands "
              "slowly. Neck stiff. Moves all limbs.",
              "Sudden severe headache, vomiting and falling alertness: a subarachnoid "
              "hemorrhage until shown otherwise; she is getting worse.",
              "911 called at 09:40. Head CT without contrast and CT angiography of the head "
              f"and neck ordered for her arrival at the emergency department of {HOSPITAL_NAME}"
              "; transferred by ambulance at 09:55.",
              "She is going to the emergency department by ambulance.",
              (R51_9, R40_0, R11_10), ("196/110", 104, "156", "98.9", 20)),
        Visit(D(2022, 9, 13), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (9 May to 24 June 2022) and the inpatient rehabilitation "
              "summary (24 June to 26 August). A burst anterior communicating artery aneurysm "
              "with blood filling the ventricles and hydrocephalus; three weeks in intensive "
              "care; the aneurysm coiled on 10 May; an external ventricular drain, then a "
              "right ventriculoperitoneal shunt on 17 June because the hydrocephalus didn't "
              "settle; nimodipine for 21 days; pneumonia treated. Her husband reports she "
              "can't remember what she was told an hour before, can't plan a meal or handle "
              "money, and walks with a four-wheeled walker. He gives her medicines from a "
              "pill organizer. Not smoking since May.",
              "Blood pressure 128/80. Slow to answer; oriented to place, not to date; recalls "
              "0 of 5 words at 5 minutes. Walks slowly with the walker, unsteady turning. "
              "Shunt valve behind the right ear, healed.",
              "Subarachnoid hemorrhage with intraventricular hemorrhage and hydrocephalus from "
              "a burst anterior communicating artery aneurysm, coiled and shunted. Severe "
              "memory and planning problems. Gait impairment. Hypertension.",
              "Home physical, occupational and speech therapy. Neurosurgery shunt clinic. Her "
              "husband manages medicines and money. No driving. No aspirin or NSAIDs; "
              "acetaminophen for headache. Disability paperwork. Metabolic panel and blood "
              "count after the visit. Revisit in 3 months.",
              "Use the walker every time you walk. Call 911 for a severe headache, vomiting or "
              "new sleepiness: the shunt may need checking.",
              (I60_2, I69_014, I69_011, Z98_2, R26_89), ("128/80", 82, "139", "98.3", 16)),
        Visit(D(2022, 12, 13), "Follow-up; low mood",
              "Her husband says she cries most days, sleeps poorly and has lost interest in "
              "her grandchildren. No thoughts of self-harm. Therapy continues at home.",
              "Blood pressure 126/78. Depression questionnaire score in the moderately severe "
              "range. Walks with a cane indoors, walker outside.",
              "Depression after the brain hemorrhage. Memory and planning problems. Shunt in "
              "place.",
              "Sertraline 50 mg started; counseling for her and caregiver support for her "
              "husband. Revisit in 6 months, phone check in 6 weeks.",
              "Take sertraline every morning; it takes a few weeks to help. Call us at once if "
              "she has thoughts of harming herself.",
              (F32_A, I69_014, Z98_2), ("126/78", 80, "141", "98.4", 16), revisit_months=6),
        Visit(D(2023, 6, 20), "Shunt and stroke follow-up",
              "Mood somewhat better on sertraline. Fell once in April at home, no injury. Shunt "
              "clinic visit in June: the shunt works and the ventricles are stable. Still "
              "needs her husband for medicines and money; can't follow a recipe.",
              "Blood pressure 124/78. Walks with a cane indoors and short distances outside, "
              "slow and wide-based. Recalls 1 of 5 words.",
              "Severe memory and planning problems and gait impairment after the subarachnoid "
              "hemorrhage. Shunt in place. History of a fall.",
              "Home safety check, grab bars and a shower chair; balance therapy. Same "
              "medicines. Metabolic panel after the visit. Revisit in 9 months.",
              "Use the cane every time; the walker outside on uneven ground.",
              (I69_014, I69_011, R26_89, Z98_2, Z91_81), ("124/78", 78, "143", "98.3", 16),
              revisit_months=9),
        Visit(D(2024, 3, 26), "Stroke and blood pressure follow-up",
              "Neuropsychology testing (outside, February) confirmed lasting moderate to "
              "severe memory and planning impairment; she won't return to work, and disability "
              "was approved. Her husband says she forgets meals and can't manage money.",
              "Blood pressure 124/76. Mood brighter. Walks with a cane.",
              "Severe lasting memory and planning problems after the subarachnoid hemorrhage. "
              "Depression improving. Hypertension controlled.",
              "Adult day program two days a week, which also gives her husband a rest. Same "
              "medicines. Revisit in 6 months.",
              "Same medicines, given by your husband.",
              (I69_014, I69_011, F32_A, I10), ("124/76", 76, "145", "98.4", 16),
              revisit_months=10),
        Visit(D(2025, 1, 14), "Headaches for a week",
              "Her husband reports a headache every morning for a week, a little more "
              "sleepiness, no vomiting. No fall.",
              "Blood pressure 130/80. Alert as usual for her; no new weakness. Shunt valve "
              "site normal.",
              "New morning headaches in a patient with a shunt: shunt malfunction to be "
              "excluded.",
              "Head CT without contrast this afternoon; the shunt clinic told. Acetaminophen. "
              "Revisit after it.",
              "Go to the emergency department at once for vomiting, worse headache or "
              "sleepiness.",
              (R51_9, Z98_2, I69_014), ("130/80", 82, "146", "98.5", 16), revisit_months=2),
        Visit(-54, "Follow-up",
              "Headaches settled in January (head CT 14 January: the shunt in place, "
              "ventricles unchanged). Walks with a cane, the walker on bad days. Needs help "
              "with money and medicines. Mood steady. Her husband is tired and has help from "
              "their son on weekends.",
              "Blood pressure 122/76. Walks slowly with a cane. Recalls 1 of 5 words.",
              "Severe lasting memory and planning problems and gait impairment after the "
              "subarachnoid hemorrhage. Shunt in place. Depression controlled. Her husband is "
              "her caregiver.",
              "Same medicines. Respite care information for her husband. Metabolic panel and "
              "blood count after the visit. Revisit in 6 months.",
              "Same medicines, given by your husband. Call 911 for vomiting or new "
              "sleepiness.",
              (I69_014, I69_011, R26_89, Z98_2, Z63_6), ("122/76", 76, "148", "98.4", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Diane", "Kowalski", BORN[n], "female", 1, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Dental hygienist (on disability)",
                       "Health care and social assistance",
                       "Example Dental Group (synthetic, former)"),
        Decimal("63"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Annual physical",
             results._lipids("214", "48", "134", "160")),
         Lab(0, 0, "24321-2", AFTER, "Hypertension, new",
             _bmp(n, visits[0].day(a), "92", "13", "0.74", "4.1")),
         Lab(3, 3, "24321-2", AFTER, "After the brain hemorrhage and shunt",
             _bmp(n, visits[3].day(a), "96", "14", "0.70", "4.0")),
         Lab(3, 3, "58410-2", AFTER, "After the brain hemorrhage and pneumonia",
             _cbc("7.8", "4.0", "11.8", "36", "89", "312")),
         Lab(5, 5, "24321-2", AFTER, "Hypertension on lisinopril; sertraline",
             _bmp(n, visits[5].day(a), "94", "13", "0.72", "4.2")),
         Lab(8, 8, "24321-2", AFTER, "Hypertension on lisinopril; sertraline",
             _bmp(n, visits[8].day(a), "95", "14", "0.76", "4.2")),
         Lab(8, 8, "58410-2", AFTER, "Yearly blood count",
             _cbc("6.4", "4.3", "12.9", "39", "90", "248"))),
        problems=(
            Problem(I10, "2021-09", "On lisinopril 20 mg since January 2022."),
            Problem(I69_014, "2022-05", "Severe, lasting, after a burst anterior communicating "
                                        "artery aneurysm, 9 May 2022; her husband manages "
                                        "money and medicines.", at=3),
            Problem(I69_011, "2022-05", "Severe, lasting, after the same bleed.", at=3),
            Problem(Z98_2, "2022-06", "Right ventriculoperitoneal shunt, 17 June 2022, for "
                                      "hydrocephalus after the bleed; shunt clinic yearly.",
                    at=3),
            Problem(R26_89, "2022-05", "Walks with a cane, a walker outside; a fall in April "
                                       "2023.", at=3),
            Problem(F32_A, "2022-12", "On sertraline 50 mg since December 2022.", at=4)),
        medications=(
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2021, 9, 14), DR_GREENE, "For hypertension.",
                           ended=D(2022, 1, 11), stop_reason="increased to 20 mg."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily, given by her "
                           "husband", D(2022, 1, 11), DR_GREENE, "For hypertension."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) every 4 hours for 21 days", bleed,
                           HOSPITAL_TEAM, "After the burst aneurysm, as the FDA label gives "
                                          "it.",
                           ended=D(2022, 5, 30), stop_reason="21-day course completed."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2022, 9, 13),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed."),
            ListMedication(SERTRALINE_50, "50 mg (1 tablet) by mouth once daily, given by her "
                           "husband", D(2022, 12, 13), DR_GREENE,
                           "For depression after the brain hemorrhage.")),
        booking=(126, "Stroke, shunt and mood follow-up"),
        smoking=EX_SMOKER)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 30), "Sudden severe headache, vomiting and falling "
                                          "alertness"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 40)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm of the anterior communicating artery, about 5 mm. No "
              "other aneurysm."),
             "Anterior communicating artery aneurysm, the likely source of the bleed.",
             HOSPITAL),
        Scan(2, CT_HEAD, (D(2022, 6, 20), T(9, 0)), dt.timedelta(hours=2),
             "After a right ventriculoperitoneal shunt",
             ("Technique: axial images of the head without contrast.",
              "Findings: a shunt catheter entering from the right, its tip in the right "
              "lateral ventricle. The ventricles are smaller than on 9 May and the blood in "
              "them has cleared. Coils at the anterior communicating artery."),
             "Shunt in place with smaller ventricles; the blood has cleared.", HOSPITAL),
        Scan(7, CT_HEAD, (D(2025, 1, 14), T(13, 30)), dt.timedelta(hours=2),
             "Morning headaches in a patient with a shunt",
             ("Technique: axial images of the head without contrast.",
              "Findings: the shunt catheter in place, its tip in the right lateral ventricle. "
              "Ventricle size unchanged from June 2022. Old changes in both frontal lobes. No "
              "new bleeding or fluid collection."),
             "No sign of shunt malfunction; nothing new."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("7052", "morphine"), "allergy", "low", HIVES, "moderate",
                 "Hives after a dose for a broken wrist.", D(2010, 11, 1),
                 "Avoid morphine."),),
        (Relative(MOTHER, "female", I10, 55, True, "Died at 79."),
         Relative(AUNT, "female", I60_9, 50, True, "Died of a brain hemorrhage at 50.",
                  contributed_to_death=True)),
        (Surgery(_text("Endovascular coiling of an anterior communicating artery aneurysm"),
                 "2022-05-10", _text("Anterior communicating artery"),
                 f"At {HOSPITAL_NAME}, the day after the bleed."),
         Surgery(_text("External ventricular drain"), "2022-05-09", _text("Right frontal"),
                 "Replaced by a shunt in June."),
         Surgery(_text("Right ventriculoperitoneal shunt"), "2022-06-17",
                 _text("Right lateral ventricle"),
                 "For hydrocephalus after the bleed; valve behind the right ear.")),
        NON_DRINKER)


# ---------------------------------------------------------------------- 27 Samuel Adeyemi, 64
def _samuel(a: dt.date) -> BleedPatient:
    """A burst basilar artery aneurysm on 17 January 2023, blood filling all the ventricles:
    coiled, six weeks in hospital, a shunt, then rehabilitation. Unsteady walking and double
    vision on looking left (a left sixth nerve palsy) since: serious lasting disability. Type 2
    diabetes, hypertension, chronic kidney disease stage 3a."""
    n, bleed = 27, D(2023, 1, 17)
    visits = (
        Visit(D(2022, 4, 12), "Diabetes and kidney follow-up",
              "Takes metformin 1,000 mg twice daily and lisinopril 20 mg. Home sugars 120s to "
              "150s fasting.",
              "Blood pressure 142/86. Feet: normal sensation and pulses. Point-of-care HbA1c "
              "7.6%.",
              "Type 2 diabetes above goal, with chronic kidney disease. Hypertension above "
              "goal.",
              "Amlodipine 5 mg added. Metabolic panel and urine albumin/creatinine after the "
              "visit. Revisit in 6 months.",
              "Take amlodipine every morning.",
              (E11_22, I12_9, N18_31), ("142/86", 78, "224", "98.4", 16), revisit_months=6),
        Visit(D(2022, 10, 11), "Diabetes and kidney follow-up",
              "No low sugars. Walking after dinner.",
              "Blood pressure 134/82. eGFR 59 and urine albumin/creatinine 64 mg/g in April. "
              "Point-of-care HbA1c 7.4%.",
              "Type 2 diabetes with chronic kidney disease stage 3a and albumin in the urine. "
              "Hypertension improving.",
              "Empagliflozin 10 mg added, for the diabetes and the kidneys (FDA label). "
              "Metformin continues (eGFR above 45). Revisit in 6 months.",
              "Take empagliflozin every morning; drink enough water.",
              (E11_22, I12_9, N18_31), ("134/82", 76, "221", "98.3", 16), revisit_months=6),
        Visit(bleed, "Sudden headache and double vision",
              "At 08:30 a sudden, explosive headache, then double vision and unsteadiness. "
              "His wife drove him in. Vomited once.",
              "Blood pressure 198/104. Drowsy, oriented. The left eye doesn't turn out. Neck "
              "stiff. Unsteady sitting.",
              "Sudden severe headache with double vision and unsteadiness: a brain bleed at "
              "the back of the brain until shown otherwise.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for his arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 09:50.",
              "You are going to the emergency department by ambulance.",
              (R51_9, H53_2, R40_0), ("198/104", 98, "220", "98.7", 18)),
        Visit(D(2023, 4, 11), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (17 January to 1 March 2023) and the inpatient "
              "rehabilitation summary (1 to 31 March). A burst basilar artery aneurysm with "
              "blood in all the ventricles; coiled the same day; an external drain, then a "
              "right ventriculoperitoneal shunt on 14 February for hydrocephalus; vessel spasm "
              "on days 6 to 10, treated in intensive care; pneumonia; acute kidney injury. "
              "Metformin and empagliflozin were held and insulin glargine started. Now walks "
              "with a walker, sees double on looking left, and can't drive. Patches one eye "
              "to read.",
              "Blood pressure 132/80. Point-of-care HbA1c 7.9%. Left eye doesn't turn out "
              "past the midline. Wide-based, unsteady gait with the walker; can't stand with "
              "feet together. Shunt valve behind the right ear, healed.",
              "Subarachnoid hemorrhage with blood in all the ventricles from a burst basilar "
              "artery aneurysm, coiled and shunted. Unsteady walking (ataxia) and a left sixth "
              "nerve palsy after it. Type 2 diabetes on insulin for now.",
              "Home physical therapy; neuro-ophthalmology for prisms. Neurosurgery shunt "
              "clinic. Insulin glargine 14 units at bedtime for now. No aspirin or NSAIDs; "
              "acetaminophen for headache. Metabolic panel and blood count after the visit to "
              "decide on metformin. Revisit in 3 months.",
              "Use the walker every time you walk. Check your sugar before breakfast. Call 911 "
              "for a severe headache, vomiting or new sleepiness.",
              (I60_4, I69_093, H49_22, Z98_2, E11_22), ("132/80", 84, "201", "98.3", 16)),
        Visit(D(2023, 7, 11), "Follow-up; walking, vision and diabetes",
              "Walker outdoors, a cane indoors. Double vision less with prism glasses but "
              "still there on looking left. Fasting sugars 130s to 160s.",
              "Blood pressure 128/78. Creatinine 1.46 mg/dL in April; eGFR 55.",
              "Unsteady walking and left sixth nerve palsy after the subarachnoid hemorrhage. "
              "Type 2 diabetes with chronic kidney disease stage 3a.",
              "Metformin restarted at 500 mg twice daily (eGFR 55); empagliflozin 10 mg "
              "restarted; glargine down to 8 units. Revisit in 3 months.",
              "Take metformin with meals. Check your sugar before breakfast.",
              (I69_093, H49_22, E11_22, N18_31), ("128/78", 80, "204", "98.4", 16)),
        Visit(D(2023, 10, 10), "Diabetes and kidney follow-up",
              "Fasting sugars 110s to 130s; two falls at home in September, no injury. Double "
              "vision unchanged.",
              "Blood pressure 130/78. Point-of-care HbA1c 7.2%. Unsteady turning.",
              "Type 2 diabetes improving. Unsteady walking with falls after the subarachnoid "
              "hemorrhage. Chronic kidney disease stage 3a.",
              "Glargine stopped. Home safety check and balance therapy. MR angiography of the "
              "coils at one year. Metabolic panel and urine albumin/creatinine after the "
              "visit. Revisit after the MR angiography.",
              "Stop the insulin. Keep checking your sugar twice a week.",
              (E11_22, I12_9, N18_31, I69_093), ("130/78", 78, "206", "98.3", 16),
              revisit_months=3),
        Visit(D(2024, 1, 23), "One-year follow-up after the brain hemorrhage",
              "Still a walker outdoors and a cane at home; not driving; his wife drives. "
              "Neuro-ophthalmology says the left sixth nerve palsy is permanent; prism "
              "glasses help straight ahead. Frustrated, not depressed.",
              "Blood pressure 126/76. eGFR 56 and urine albumin/creatinine 48 mg/g in "
              "October. MR angiography 9 January 2024: the coils stable, no regrowth.",
              "Unsteady walking and double vision on looking left after the subarachnoid "
              "hemorrhage, lasting. Shunt in place. Coiled basilar aneurysm, stable.",
              "Same medicines. Shunt clinic yearly. Revisit in a year with labs.",
              "Same medicines. Use the walker outdoors.",
              (I69_093, H49_22, Z98_2), ("126/76", 76, "207", "98.4", 16), revisit_months=12),
        Visit(D(2025, 1, 21), "Diabetes, kidney and stroke follow-up",
              "One fall in the summer, no injury. Walks 10 minutes with the walker twice a "
              "day.",
              "Blood pressure 128/76. Point-of-care HbA1c 7.0%. Unsteady gait, unchanged.",
              "Type 2 diabetes at goal. Chronic kidney disease stage 3a. Unsteady walking "
              "after the subarachnoid hemorrhage, unchanged.",
              "Same medicines. Metabolic panel and urine albumin/creatinine after the visit. "
              "Revisit in a year.",
              "Same medicines.",
              (E11_22, I12_9, N18_31, I69_093), ("128/76", 76, "208", "98.2", 16),
              revisit_months=12),
        Visit(-59, "Diabetes, kidney and stroke follow-up",
              "Walker outdoors, cane at home. Double vision on looking left, unchanged. His "
              "wife helps him in the shower.",
              "Blood pressure 128/76. Point-of-care HbA1c 7.1%. eGFR 52 and urine "
              "albumin/creatinine 42 mg/g in January 2025.",
              "Type 2 diabetes at goal. Chronic kidney disease stage 3a, stable. Lasting "
              "unsteady walking and double vision after the subarachnoid hemorrhage.",
              "Same medicines. Revisit in 4 months with labs.",
              "Same medicines. Use the walker outdoors.",
              (E11_22, N18_31, I69_093, H49_22), ("128/76", 76, "207", "98.4", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Samuel", "Adeyemi", BORN[n], "male", 1, "M", demo.BLACK,
                       demo.NOT_HISPANIC, "Civil engineer (on disability)",
                       "Professional, scientific and technical services",
                       "Example Engineering Partners (synthetic, former)"),
        Decimal("70"), visits,
        (Lab(0, 0, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("7.6")),
         Lab(0, 0, "24321-2", AFTER, "Diabetes and kidney disease",
             _bmp(n, visits[0].day(a), "142", "22", "1.38", "4.6")),
         Lab(0, 0, "9318-7", AFTER, "Diabetes: kidney screen", (("9318-7", "64"),)),
         Lab(1, 1, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("7.4")),
         Lab(3, 3, "4548-4", POC, "Type 2 diabetes on insulin: point-of-care test",
             _hba1c("7.9")),
         Lab(3, 3, "24321-2", AFTER, "After the hospital stay: kidney function for metformin",
             _bmp(n, visits[3].day(a), "148", "24", "1.46", "4.7")),
         Lab(3, 3, "58410-2", AFTER, "After the hospital stay",
             _cbc("7.1", "4.2", "12.4", "37", "88", "296")),
         Lab(5, 5, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("7.2")),
         Lab(5, 5, "24321-2", AFTER, "Diabetes and kidney disease",
             _bmp(n, visits[5].day(a), "128", "22", "1.42", "4.6")),
         Lab(5, 5, "9318-7", AFTER, "Diabetes: kidney screen", (("9318-7", "48"),)),
         Lab(7, 7, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("7.0")),
         Lab(7, 7, "24321-2", AFTER, "Diabetes and kidney disease",
             _bmp(n, visits[7].day(a), "124", "23", "1.50", "4.7")),
         Lab(7, 7, "9318-7", AFTER, "Diabetes: kidney screen", (("9318-7", "42"),)),
         Lab(8, 8, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("7.1"))),
        problems=(
            Problem(E11_22, "2012", "Metformin 500 mg twice daily since July 2023 and "
                                    "empagliflozin 10 mg."),
            Problem(I12_9, "2020", "On lisinopril 20 mg and amlodipine 5 mg."),
            Problem(N18_31, "2021", "eGFR 50 to 59 with albumin in the urine."),
            Problem(I69_093, "2023-01", "Lasting, after a burst basilar artery aneurysm, 17 "
                                        "January 2023; walker outdoors, cane at home; falls.",
                    at=3),
            Problem(H49_22, "2023-01", "Double vision on looking left after the same bleed; "
                                       "permanent; prism glasses.", at=3),
            Problem(Z98_2, "2023-02", "Right ventriculoperitoneal shunt, 14 February 2023; "
                                      "shunt clinic yearly.", at=3)),
        medications=(
            ListMedication(METFORMIN_500, "1,000 mg (2 tablets) by mouth twice daily with meals",
                           D(2016, 3, 8), DR_GREENE, "For type 2 diabetes.", ended=bleed,
                           stop_reason="held in hospital (contrast and acute kidney injury); "
                                       "restarted at a lower dose in July 2023."),
            ListMedication(METFORMIN_500, "500 mg (1 tablet) by mouth twice daily with meals",
                           D(2023, 7, 11), DR_GREENE,
                           "For type 2 diabetes; reduced dose, eGFR 55."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2018, 5, 15), DR_GREENE,
                           "For hypertension and albumin in the urine."),
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily", D(2022, 4, 12),
                           DR_GREENE, "For hypertension."),
            ListMedication(EMPAGLIFLOZIN_10, "10 mg (1 tablet) by mouth once daily",
                           D(2022, 10, 11), DR_GREENE, "For type 2 diabetes with chronic "
                                                       "kidney disease.",
                           ended=bleed, stop_reason="held in hospital; restarted in July "
                                                    "2023."),
            ListMedication(EMPAGLIFLOZIN_10, "10 mg (1 tablet) by mouth once daily",
                           D(2023, 7, 11), DR_GREENE,
                           "For type 2 diabetes with chronic kidney disease, restarted."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) every 4 hours for 21 days", bleed,
                           HOSPITAL_TEAM, "After the burst aneurysm, as the FDA label gives "
                                          "it.",
                           ended=D(2023, 2, 7), stop_reason="21-day course completed."),
            ListMedication(GLARGINE_PEN, "14 units under the skin at bedtime, then 8 units",
                           D(2023, 4, 11), HOSPITAL_TEAM,
                           "Started in hospital while metformin was held.",
                           ended=D(2023, 10, 10), stop_reason="no longer needed once metformin "
                                                              "and empagliflozin restarted."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2023, 4, 11),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed and with "
                                      "kidney disease.")),
        booking=(63, "Diabetes, kidney and stroke follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 30), "Sudden severe headache, double vision and "
                                          "unsteadiness"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 40)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm at the tip of the basilar artery, about 8 mm. No other "
              "aneurysm."),
             "Basilar tip aneurysm, the likely source of the bleed.", HOSPITAL),
        Scan(5, MRA_HEAD, (D(2024, 1, 9), T(8, 0)), dt.timedelta(hours=6),
             "One year after a coiled basilar tip aneurysm",
             ("Technique: MR angiography of the head vessels without contrast "
              "(time-of-flight).",
              "Findings: the coil mass at the basilar tip, with no flow into the aneurysm and "
              "no regrowth. Both posterior cerebral arteries open. No new aneurysm."),
             "Stable coiled basilar tip aneurysm."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("2551", "ciprofloxacin"), "allergy", "low", RASH, "moderate",
                 "Rash on the arms and chest during a course for a urinary infection.",
                 D(2015, 6, 1), "Avoid ciprofloxacin."),),
        (Relative(MOTHER, "female", E11_9, 50, True, "Died at 78."),
         Relative(FATHER, "male", I63_9, 70, True, "Died after a stroke at 72.",
                  contributed_to_death=True)),
        (Surgery(_text("Endovascular coiling of a basilar tip aneurysm"), "2023-01-17",
                 _text("Basilar artery"), f"At {HOSPITAL_NAME}, the day of the bleed."),
         Surgery(_text("External ventricular drain"), "2023-01-17", _text("Right frontal"),
                 "Replaced by a shunt in February."),
         Surgery(_text("Right ventriculoperitoneal shunt"), "2023-02-14",
                 _text("Right lateral ventricle"), "For hydrocephalus after the bleed.")),
        NON_DRINKER)


# --------------------------------------------------------------------- 28 Helen Marchetti, 57
def _helen(a: dt.date) -> BleedPatient:
    """A burst left posterior inferior cerebellar artery aneurysm on 6 August 2024, blood
    filling all the ventricles: coiled, a shunt, a long rehabilitation. Tiredness and slower
    thinking since, with her daughter as caregiver: serious lasting disability. Migraine
    (sumatriptan stopped for good after the bleed), hypothyroidism."""
    n, bleed = 28, D(2024, 8, 6)
    visits = (
        Visit(D(2023, 9, 12), "Migraine and thyroid follow-up",
              "Migraines 2 or 3 a month on propranolol; sumatriptan stops most within 2 "
              "hours. Levothyroxine 75 mcg every morning.",
              "Blood pressure 122/78. Thyroid not enlarged.",
              "Migraine without aura, controlled. Hypothyroidism.",
              "Same medicines. TSH after the visit. Revisit in 6 months.",
              "Same medicines. Keep the headache diary.",
              (G43_009, E03_9), ("122/78", 66, "148", "98.4", 14), revisit_months=6),
        Visit(D(2024, 3, 19), "Migraine follow-up",
              "Four migraines a month with stress at work; same pattern as always, with "
              "warning of nausea and light sensitivity.",
              "Blood pressure 120/76. TSH 2.1 in September. Normal neurological exam.",
              "Migraine without aura, more frequent with stress. Hypothyroidism controlled.",
              "Same medicines; sleep and stress plan. Revisit in 6 months.",
              "Same medicines. Keep the headache diary.",
              (G43_009, E03_9), ("120/76", 64, "149", "98.3", 14), revisit_months=6),
        Visit(bleed, "The worst headache of her life",
              "Not like her migraines: at 07:50 a sudden headache, worst at once, with neck "
              "pain and vomiting. Took a sumatriptan at 08:00 without relief. Her daughter "
              "drove her in.",
              "Blood pressure 178/100. Drowsy, confused about the day. Neck stiff. Moves all "
              "limbs.",
              "Sudden, worst-ever headache unlike her migraines, with neck stiffness and "
              "confusion: a subarachnoid hemorrhage until shown otherwise.",
              "911 called. No more sumatriptan. Head CT without contrast and CT angiography of "
              f"the head and neck ordered for her arrival at the emergency department of "
              f"{HOSPITAL_NAME}; transferred by ambulance at 09:50.",
              "You are going to the emergency department by ambulance. Take no more "
              "migraine tablets.",
              (R51_9, R40_0, R11_10), ("178/100", 98, "148", "98.7", 18)),
        Visit(D(2024, 11, 21), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (6 August to 13 September 2024) and the inpatient "
              "rehabilitation summary (13 September to 25 October). A burst left posterior "
              "inferior cerebellar artery aneurysm with blood in all the ventricles; coiled "
              "the same day; an external drain, then a right ventriculoperitoneal shunt on 2 "
              "September; nimodipine for 21 days. She sleeps 12 hours and is exhausted by "
              "noon, thinks slowly and can't follow a conversation of several people. Her "
              "daughter has moved in to care for her. Not back at work.",
              "Blood pressure 118/74. Slow to answer; recalls 3 of 5 words. Walks "
              "independently, slowly. Shunt valve behind the right ear, healed.",
              "Subarachnoid hemorrhage with blood in all the ventricles from a burst left "
              "posterior inferior cerebellar artery aneurysm, coiled and shunted. Slowed "
              "thinking and severe tiredness after it. Migraine. Hypothyroidism.",
              "Sumatriptan stopped for good: triptans must not be used after a stroke (FDA "
              "label). Propranolol continues for migraine prevention. Acetaminophen for "
              "headache; no NSAIDs or aspirin. Neuropsychology and cognitive rehabilitation; "
              "caregiver support for her daughter. TSH, metabolic panel and blood count after "
              "the visit. Revisit in 2 months.",
              "Do not take sumatriptan or any triptan again. Use acetaminophen for headaches. "
              "Rest between activities.",
              (I60_6, I69_018, R53_83, Z98_2, G43_009), ("118/74", 70, "136", "98.3", 14)),
        Visit(D(2025, 2, 4), "Tiredness follow-up",
              "Still sleeps 10 to 12 hours; one task a day wears her out. Headaches twice a "
              "week, milder than migraines, eased by acetaminophen.",
              "Blood pressure 116/74. TSH 4.8 in November, above range.",
              "Severe tiredness and slowed thinking after the subarachnoid hemorrhage. "
              "Hypothyroidism under-replaced, which can add to tiredness.",
              "Levothyroxine from 75 to 88 mcg. TSH drawn before the next visit. Revisit in 3 "
              "months.",
              "Take levothyroxine 88 mcg on an empty stomach every morning.",
              (I69_018, R53_83, E03_9), ("116/74", 68, "135", "98.4", 14), revisit_months=3),
        Visit(D(2025, 4, 22), "Follow-up",
              "Naps every afternoon. Cognitive rehabilitation twice a week. Her daughter "
              "handles bills and appointments.",
              "Blood pressure 118/74. TSH 2.6 this morning. Recalls 3 of 5 words.",
              "Slowed thinking and severe tiredness after the subarachnoid hemorrhage, "
              "lasting. Hypothyroidism now controlled.",
              "MR angiography of the coils at one year. Same medicines. Revisit after it.",
              "Same medicines. The imaging center will call you.",
              (I69_018, R53_83, E03_9), ("118/74", 68, "136", "98.2", 14), revisit_months=4),
        Visit(D(2025, 8, 19), "One-year follow-up after the brain hemorrhage",
              "Cognitive rehabilitation finished. Neuropsychology (outside, July): slowed "
              "processing speed and attention, lasting; can't return to her work as a "
              "paralegal; disability applied for. Her daughter still lives with her. "
              "Migraine-like headaches rare now.",
              "Blood pressure 118/74. MR angiography 5 August 2025: the coils stable, no "
              "regrowth.",
              "Slowed thinking and tiredness after the subarachnoid hemorrhage, lasting. Shunt "
              "in place. Migraine, quiet. Her daughter is her caregiver.",
              "Same medicines. Shunt clinic yearly. Revisit in 6 months.",
              "Same medicines.",
              (I69_018, R53_83, Z98_2, G43_009, Z63_6), ("118/74", 66, "138", "98.4", 14),
              revisit_months=6),
        Visit(D(2026, 2, 26), "Follow-up",
              "Walks 15 minutes a day. Still needs a nap; one outing a day at most. Mood "
              "steady.",
              "Blood pressure 116/72. Normal gait.",
              "Tiredness and slowed thinking after the subarachnoid hemorrhage, lasting. "
              "Hypothyroidism.",
              "Same medicines. TSH and blood count after the visit. Revisit in 6 months.",
              "Same medicines.",
              (I69_018, R53_83, E03_9), ("116/72", 66, "139", "98.3", 14), revisit_months=6),
        Visit(-66, "Follow-up",
              "Uses a weekly planner her daughter sets up. Tired by mid-afternoon every day.",
              "Blood pressure 118/74. TSH 2.3 in February.",
              "Lasting tiredness and slowed thinking after the subarachnoid hemorrhage. "
              "Hypothyroidism controlled. Migraine quiet.",
              "Same medicines; no triptans, NSAIDs or aspirin. Revisit in 5 months.",
              "Same medicines. Call 911 for a sudden severe headache or new sleepiness.",
              (I69_018, R53_83, E03_9, Z63_6), ("118/74", 66, "140", "98.4", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Helen", "Marchetti", BORN[n], "female", 3, "D", demo.WHITE,
                       demo.NOT_HISPANIC, "Paralegal (on disability)",
                       "Professional, scientific and technical services",
                       "Example Law Office (synthetic, former)"),
        Decimal("65"), visits,
        (Lab(0, 0, "3016-3", AFTER, "Hypothyroidism on levothyroxine", (("3016-3", "2.1"),)),
         Lab(3, 3, "3016-3", AFTER, "Tiredness; hypothyroidism", (("3016-3", "4.8"),)),
         Lab(3, 3, "24321-2", AFTER, "After the brain hemorrhage",
             _bmp(n, visits[3].day(a), "90", "12", "0.68", "4.1")),
         Lab(3, 3, "58410-2", AFTER, "After the brain hemorrhage; tiredness",
             _cbc("6.0", "4.2", "12.6", "38", "90", "254")),
         Lab(4, 5, "3016-3", EARLY, "Hypothyroidism on levothyroxine 88 mcg",
             (("3016-3", "2.6"),)),
         Lab(7, 7, "3016-3", AFTER, "Hypothyroidism", (("3016-3", "2.3"),)),
         Lab(7, 7, "58410-2", AFTER, "Tiredness",
             _cbc("6.2", "4.3", "12.8", "39", "90", "240"))),
        problems=(
            Problem(G43_009, "2005", "Propranolol for prevention; no triptans since the brain "
                                     "bleed of August 2024."),
            Problem(E03_9, "2016", "On levothyroxine 88 mcg since February 2025."),
            Problem(I69_018, "2024-08", "Slowed thinking after a burst left posterior inferior "
                                        "cerebellar artery aneurysm, 6 August 2024; lasting.",
                    at=3),
            Problem(R53_83, "2024-08", "Severe tiredness after the same bleed; lasting.", at=3),
            Problem(Z98_2, "2024-09", "Right ventriculoperitoneal shunt, 2 September 2024; "
                                      "shunt clinic yearly.", at=3)),
        medications=(
            ListMedication(PROPRANOLOL_20, "20 mg (1 tablet) by mouth twice daily",
                           D(2019, 2, 12), DR_GREENE, "Migraine prevention."),
            ListMedication(SUMATRIPTAN_50, "50 mg (1 tablet) by mouth at migraine onset, may "
                           "repeat once after 2 hours", D(2015, 5, 5), DR_GREENE,
                           "For migraine attacks.", ended=bleed,
                           stop_reason="brain hemorrhage: triptans are contraindicated after a "
                                       "stroke (FDA label); not to be restarted."),
            ListMedication(LEVOTHYROXINE_75, "75 mcg (1 tablet) by mouth every morning before "
                           "breakfast", D(2016, 10, 4), DR_GREENE, "For hypothyroidism.",
                           ended=D(2025, 2, 4), stop_reason="increased to 88 mcg (TSH 4.8)."),
            ListMedication(LEVOTHYROXINE_88, "88 mcg (1 tablet) by mouth every morning before "
                           "breakfast", D(2025, 2, 4), DR_GREENE, "For hypothyroidism."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) every 4 hours for 21 days", bleed,
                           HOSPITAL_TEAM, "After the burst aneurysm, as the FDA label gives "
                                          "it.",
                           ended=D(2024, 8, 27), stop_reason="21-day course completed."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2024, 11, 21),
                           DR_GREENE, "Headache; no NSAIDs or triptans after the brain "
                                      "bleed.")),
        booking=(77, "Tiredness, thyroid and stroke follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 30), "Sudden worst-ever headache unlike her migraines, "
                                          "with confusion"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 40)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm of the left posterior inferior cerebellar artery near "
              "its origin, about 5 mm. No other aneurysm."),
             "Left posterior inferior cerebellar artery aneurysm, the likely source of the "
             "bleed.", HOSPITAL),
        Scan(5, MRA_HEAD, (D(2025, 8, 5), T(8, 0)), dt.timedelta(hours=6),
             "One year after a coiled left posterior inferior cerebellar artery aneurysm",
             ("Technique: MR angiography of the head vessels without contrast "
              "(time-of-flight).",
              "Findings: the coil mass at the origin of the left posterior inferior cerebellar "
              "artery, with no flow into the aneurysm; the artery beyond it is open. No new "
              "aneurysm."),
             "Stable coiled aneurysm."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("2231", "cephalexin"), "allergy", "low", HIVES, "moderate",
                 "Hives on day 2 of a course for a skin infection.", D(2012, 8, 1),
                 "Avoid cephalexin."),),
        (Relative(MOTHER, "female", G43_909, 20, False, "Migraines since her twenties; living, "
                                                        "82."),
         Relative(FATHER, "male", I21_9, 68, True, "Died of a heart attack at 70.",
                  contributed_to_death=True)),
        (Surgery(_text("Endovascular coiling of a left posterior inferior cerebellar artery "
                       "aneurysm"), "2024-08-06",
                 _text("Left posterior inferior cerebellar artery"),
                 f"At {HOSPITAL_NAME}, the day of the bleed."),
         Surgery(_text("Right ventriculoperitoneal shunt"), "2024-09-02",
                 _text("Right lateral ventricle"), "For hydrocephalus after the bleed."),
         Surgery(sct("173422009", "Tonsillectomy"), "1976", sct("75573002", "Palatine tonsil"),
                 "Age 7.")),
        NON_DRINKER)


# -------------------------------------------------------------------------- 29 Owen Hadley, 47
def _owen(a: dt.date) -> BleedPatient:
    """A small bleed in front of the brainstem on 11 February 2025, with no aneurysm on two
    angiograms (a perimesencephalic, non-aneurysmal subarachnoid hemorrhage); home after 8
    days; a full recovery and no follow-up imaging. Mild asthma; anxiety about another bleed,
    treated for a year."""
    n, bleed = 29, D(2025, 2, 11)
    visits = (
        Visit(D(2023, 10, 17), "Asthma check",
              "Uses albuterol once or twice a month, mostly with colds. Runs 3 times a week.",
              "Blood pressure 124/78. Lungs clear. Peak flow normal for him.",
              "Mild intermittent asthma, controlled. Seasonal allergic rhinitis.",
              "Albuterol as needed. Flu shot today at the pharmacy. Revisit in a year.",
              "Carry your inhaler when you run.",
              (J45_20, J30_2), ("124/78", 62, "176", "98.4", 14), revisit_months=12),
        Visit(D(2024, 10, 15), "Asthma and allergy follow-up",
              "A bad hay fever season; over-the-counter cetirizine helped. Albuterol rarely.",
              "Blood pressure 122/78. Lungs clear.",
              "Mild intermittent asthma. Seasonal allergic rhinitis.",
              "Same plan. Revisit in a year.",
              "Carry your inhaler when you run.",
              (J45_20, J30_2), ("122/78", 60, "175", "98.3", 14), revisit_months=12),
        Visit(bleed, "Sudden headache during a run",
              "At 07:10, a mile into his run, a severe headache came on over about a minute, "
              "then neck stiffness. He walked home and his partner drove him here.",
              "Blood pressure 162/94. Alert and oriented. Neck stiff. No weakness, normal "
              "speech and eye movements.",
              "Sudden severe headache with neck stiffness: a subarachnoid hemorrhage must be "
              "excluded today.",
              "Sent by ambulance to the emergency department of "
              f"{HOSPITAL_NAME} for a head CT and CT angiography today.",
              "Go to the hospital by ambulance now. Do not drive.",
              (R51_9,), ("162/94", 88, "174", "98.6", 16)),
        Visit(D(2025, 3, 4), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (11 to 19 February 2025). A small bleed in front of the "
              "brainstem (perimesencephalic); CT angiography and catheter angiograms on days "
              "1 and 7 showed no aneurysm; brain MRI no other cause. No complications; home "
              "on day 8. The neurology letter says no follow-up imaging is needed. Headaches "
              "fading. Worried it will happen again; sleeps badly and checks his pulse.",
              "Blood pressure 128/80. Normal neurological exam.",
              "Perimesencephalic subarachnoid hemorrhage with no aneurysm on two angiograms, "
              "recovered. Worry about another bleed.",
              "Explained the neurology team's view: this kind of bleed, with two normal "
              "angiograms, rarely comes back and needs no more scans. Back to work next week; "
              "running again gradually. No aspirin or NSAIDs (he wheezes with ibuprofen); "
              "acetaminophen for headache. Counseling offered. Revisit in 2 months.",
              "Use acetaminophen for headaches. Start with short, easy runs.",
              (I60_8, J45_20), ("128/80", 70, "171", "98.4", 14)),
        Visit(D(2025, 5, 27), "Follow-up; worry about another bleed",
              "Headaches gone. Back at work. Worries every day about another bleed, avoids "
              "running, sleeps poorly, can't stop checking for headaches.",
              "Blood pressure 124/78. Anxiety questionnaire score in the moderate range. "
              "Normal exam.",
              "Generalized anxiety after the subarachnoid hemorrhage. Recovered bleed.",
              "Cognitive behavioral therapy referral. Sertraline 50 mg started. Revisit in 3 "
              "months.",
              "Take sertraline every morning; it takes a few weeks to help.",
              (F41_1, Z86_79), ("124/78", 68, "172", "98.3", 14), revisit_months=3),
        Visit(D(2025, 8, 26), "Anxiety follow-up",
              "Much better on sertraline and after 8 therapy sessions. Running 3 times a week "
              "again.",
              "Blood pressure 122/76. Anxiety questionnaire score in the mild range.",
              "Generalized anxiety, improving. Mild intermittent asthma.",
              "Continue sertraline 50 mg for at least 6 more months. Revisit in 6 months.",
              "Same medicines.",
              (F41_1, Z86_79, J45_20), ("122/76", 62, "174", "98.4", 14), revisit_months=6),
        Visit(D(2026, 2, 3), "Follow-up, a year after the bleed",
              "No headaches. Anxiety mild; uses the therapy tools. Wants to come off "
              "sertraline.",
              "Blood pressure 120/76. Normal exam.",
              "Generalized anxiety in remission. Recovered subarachnoid hemorrhage.",
              "Taper sertraline over 4 weeks from May. Lipid panel and metabolic panel after "
              "the visit. Revisit in 6 months.",
              "Take half a tablet daily for 2 weeks, then every other day for 2 weeks, then "
              "stop. Call us if the worry comes back.",
              (F41_1, Z86_79), ("120/76", 60, "175", "98.3", 14), revisit_months=6),
        Visit(-70, "Follow-up after the sertraline taper",
              "Off sertraline since June. Anxiety stays mild. Running and working full time.",
              "Blood pressure 120/76. LDL 116 mg/dL in February. Normal exam.",
              "Generalized anxiety in remission off medicine. Mild intermittent asthma.",
              "No medicine needed. Revisit in 4 months, with the asthma check.",
              "Call us if the worry comes back. Carry your inhaler when you run.",
              (F41_1, J45_20), ("120/76", 60, "175", "98.4", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Owen", "Hadley", BORN[n], "male", 1, "S", demo.WHITE,
                       demo.NOT_HISPANIC, "Software tester", "Information",
                       "Example Software Studio (synthetic)"),
        Decimal("70"), visits,
        (Lab(6, 6, "24331-1", AFTER, "Cardiovascular risk",
             results._lipids("186", "52", "116", "90")),
         Lab(6, 6, "24321-2", AFTER, "Routine",
             _bmp(n, visits[6].day(a), "88", "14", "1.02", "4.1"))),
        problems=(
            Problem(J45_20, "1995", "Albuterol as needed; wheezes with ibuprofen."),
            Problem(J30_2, "2005", "Cetirizine in spring."),
            Problem(Z86_79, "2025-02", "A perimesencephalic subarachnoid hemorrhage, 11 "
                                       "February 2025, with no aneurysm on two angiograms; full "
                                       "recovery; no follow-up imaging needed.", at=3),
            Problem(F41_1, "2025-05", "After the bleed; sertraline May 2025 to June 2026, now "
                                      "off it.", at=4)),
        medications=(
            ListMedication(ALBUTEROL_HFA, "2 puffs by mouth every 4 hours as needed for "
                           "wheeze", D(2010, 4, 6), DR_GREENE, "Mild intermittent asthma."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2025, 3, 4),
                           DR_GREENE, "Headache; no NSAIDs (wheezes with ibuprofen) after the "
                                      "brain bleed."),
            ListMedication(SERTRALINE_50, "50 mg (1 tablet) by mouth once daily",
                           D(2025, 5, 27), DR_GREENE, "For anxiety after the brain bleed.",
                           ended=D(2026, 6, 16), stop_reason="tapered off as planned; anxiety "
                                                             "in remission.")),
        booking=(42, "Asthma check and anxiety follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 2, bleed, T(11, 0), "Sudden severe headache with neck stiffness during a "
                                         "run"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(11, 10)), dt.timedelta(minutes=30),
             "Blood in front of the brainstem: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: no aneurysm, arteriovenous malformation or dissection. The basilar "
              "artery and its branches are normal."),
             "No aneurysm or other vascular cause.", HOSPITAL),
        Scan(2, MR_BRAIN, (D(2025, 2, 13), T(9, 0)), dt.timedelta(hours=4),
             "Bleed in front of the brainstem with a normal angiogram: look for another cause",
             ("Technique: brain MRI without and with contrast, with susceptibility-weighted "
              "images.",
              "Findings: a little blood in the cisterns in front of the brainstem. No "
              "vascular malformation, mass or other bleed. Brain otherwise normal."),
             "Small perimesencephalic subarachnoid bleed with no underlying cause.", HOSPITAL),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("5640", "ibuprofen"), "allergy", "high", WHEEZING, "moderate",
                 "Wheezing and chest tightness within an hour of a dose.", D(2008, 5, 1),
                 "Avoid NSAIDs."),),
        (Relative(MOTHER, "female", J45_909, 10, False, "Asthma since childhood; living, 72."),
         Relative(FATHER, "male", I10, 55, False, "Living, 75.")),
        (Surgery(_text("Anterior cruciate ligament reconstruction"), "2008",
                 _text("Left knee"), "A soccer injury."),),
        OCCASIONAL_DRINKER)


# ------------------------------------------------------------------------ 30 Joyce Barrett, 69
def _joyce(a: dt.date) -> BleedPatient:
    """A burst left posterior communicating artery aneurysm on 3 October 2023, clipped; a left
    eyelid droop (third nerve palsy), nearly gone. Right breast cancer in 2016, stage IIA:
    lumpectomy, radiation and 5 years of letrozole, finished in 2022; no recurrence. Osteopenia
    after the letrozole."""
    n, bleed = 30, D(2023, 10, 3)
    visits = (
        Visit(D(2022, 3, 15), "Breast cancer survivorship and bone health",
              "Right breast cancer in 2016, stage IIA: lumpectomy, radiation, and letrozole "
              "since June 2017, to finish in June. Oncology's mammogram last spring was "
              "normal. Some joint aches on letrozole.",
              "Blood pressure 128/78. Breasts: healed right lumpectomy scar, no masses. No "
              "lymph nodes.",
              "History of right breast cancer, no recurrence, on an aromatase inhibitor. Bone "
              "health on letrozole.",
              "Bone density scan (letrozole thins bone). Vitamin D and metabolic panel after "
              "the visit. Revisit in 6 months.",
              "The imaging center will call you about the bone density scan.",
              (Z85_3, Z79_811, Z92_3), ("128/78", 70, "142", "98.4", 14), revisit_months=6),
        Visit(D(2022, 9, 20), "Follow-up; letrozole finished",
              "Finished 5 years of letrozole in June, as oncology planned. Joint aches gone.",
              "Blood pressure 126/78. Bone density 29 March: osteopenia at the hip and spine. "
              "Vitamin D 24 ng/mL in March.",
              "History of right breast cancer, no recurrence, treatment finished. Osteopenia. "
              "Low vitamin D.",
              "Calcium with vitamin D daily; weight-bearing exercise. Bone density again in 2 "
              "years. Yearly mammogram with oncology. Revisit in 6 months.",
              "Take one calcium with vitamin D tablet a day. Walk most days.",
              (Z85_3, M85_89, Z92_3), ("126/78", 68, "141", "98.3", 14), revisit_months=6),
        Visit(D(2023, 3, 14), "Annual physical",
              "Feels well. Walks daily. Oncology's mammogram in February: no sign of cancer.",
              "Blood pressure 128/78. Heart regular, lungs clear, breasts unchanged.",
              "Adult physical exam. History of breast cancer, no recurrence. Osteopenia.",
              "Lipid panel and metabolic panel after the visit. Revisit in 6 months.",
              "Same medicines.",
              (Z00_00, Z85_3, M85_89), ("128/78", 68, "140", "98.4", 14), revisit_months=6),
        Visit(bleed, "Sudden headache and a drooping left eyelid",
              "At 07:30 a sudden, severe headache behind the left eye; over the next hour "
              "the left eyelid drooped and she saw double. A neighbor drove her in.",
              "Blood pressure 168/94. Left eyelid droops over the pupil; left pupil larger and "
              "slow; the left eye turned down and out. Neck stiff. Alert.",
              "Sudden headache with a painful left third nerve palsy: a burst posterior "
              "communicating artery aneurysm until shown otherwise.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for her arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 09:55.",
              "You are going to the emergency department by ambulance.",
              (R51_9, H49_02), ("168/94", 92, "140", "98.6", 16)),
        Visit(D(2023, 11, 28), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (3 to 24 October 2023). A burst left posterior communicating "
              "artery aneurysm; clipped through a craniotomy on 4 October; nimodipine for 21 "
              "days; the slightly enlarged ventricles settled without a drain or shunt. The "
              "left eyelid still droops partly and she sees double looking right and up. "
              "Tired.",
              "Blood pressure 130/80. Left eyelid droops halfway; left eye movements limited "
              "up and in. Healed left frontotemporal scar.",
              "Subarachnoid hemorrhage from a burst left posterior communicating artery "
              "aneurysm, clipped. Left third nerve palsy, improving. History of breast "
              "cancer.",
              "Neuro-ophthalmology follow-up; patch one eye for reading. No driving while she "
              "sees double. No aspirin or NSAIDs; acetaminophen for headache. Metabolic panel "
              "and blood count after the visit. Revisit in 6 months.",
              "Use acetaminophen, not ibuprofen. Call 911 for a sudden severe headache.",
              (I60_32, H49_02, Z85_3), ("130/80", 72, "136", "98.3", 14), revisit_months=6),
        Visit(D(2024, 5, 23), "Follow-up; eyelid and double vision",
              "The eyelid droop is much better. No double vision straight ahead; driving "
              "again since April, cleared by neuro-ophthalmology. Oncology's mammogram in "
              "February: no sign of cancer.",
              "Blood pressure 126/78. Slight left eyelid droop; eye movements nearly full.",
              "Left third nerve palsy after the subarachnoid hemorrhage, nearly resolved. "
              "History of breast cancer, no recurrence. Osteopenia.",
              "CT angiogram of the clip in October, a year after the bleed. Same medicines. "
              "Revisit after it.",
              "Same medicines.",
              (I69_098, H49_02, Z85_3, M85_89), ("126/78", 70, "138", "98.4", 14),
              revisit_months=5),
        Visit(D(2024, 10, 22), "One-year follow-up after the brain hemorrhage",
              "Feels well. Walks 40 minutes a day.",
              "Blood pressure 124/76. Eyelid droop barely visible. CT angiography 15 October "
              "2024: the clip in place, no remnant or new aneurysm.",
              "Left third nerve palsy, nearly gone. Clipped aneurysm, stable. History of "
              "breast cancer, 8 years without recurrence.",
              "Same medicines. Vitamin D and metabolic panel after the visit. Revisit in a "
              "year.",
              "Same medicines.",
              (I69_098, H49_02, Z85_3), ("124/76", 68, "139", "98.3", 14), revisit_months=12),
        Visit(D(2025, 10, 21), "Annual follow-up",
              "Slight left eyelid droop only when tired. Oncology discharged her to yearly "
              "mammograms.",
              "Blood pressure 124/76. Vitamin D 34 ng/mL in October 2024.",
              "History of breast cancer, no recurrence. Osteopenia. Eyelid droop after the "
              "subarachnoid hemorrhage, nearly gone.",
              "Calcium with vitamin D continues. Bone density due next spring. Revisit in "
              "6 months.",
              "Same medicines.",
              (Z85_3, M85_89, I69_098), ("124/76", 68, "138", "98.4", 14), revisit_months=6),
        Visit(-75, "Follow-up; bone health",
              "Feels well. Mammogram in February: no sign of cancer.",
              "Blood pressure 122/76. Eyelid droop barely visible.",
              "History of breast cancer, 10 years without recurrence. Osteopenia. Eyelid "
              "droop, nearly gone.",
              "Bone density scan in the spring. Same medicines. Revisit in 4 months.",
              "Same medicines.",
              (Z85_3, M85_89, I69_098), ("122/76", 68, "138", "98.3", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Joyce", "Barrett", BORN[n], "female", 2, "W", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired librarian", "Information",
                       "Example County Library (synthetic, retired)"),
        Decimal("63"), visits,
        (Lab(0, 0, "62292-8", AFTER, "Bone health on letrozole", (("62292-8", "24"),)),
         Lab(0, 0, "24321-2", AFTER, "Routine",
             _bmp(n, visits[0].day(a), "92", "15", "0.76", "4.2")),
         Lab(2, 2, "24331-1", AFTER, "Annual physical",
             results._lipids("204", "62", "120", "110")),
         Lab(2, 2, "24321-2", AFTER, "Annual physical",
             _bmp(n, visits[2].day(a), "94", "14", "0.78", "4.3")),
         Lab(4, 4, "24321-2", AFTER, "After the brain hemorrhage",
             _bmp(n, visits[4].day(a), "95", "15", "0.80", "4.1")),
         Lab(4, 4, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("5.8", "4.1", "12.7", "38", "92", "228")),
         Lab(6, 6, "62292-8", AFTER, "Osteopenia on calcium and vitamin D",
             (("62292-8", "34"),)),
         Lab(6, 6, "24321-2", AFTER, "Routine",
             _bmp(n, visits[6].day(a), "93", "16", "0.81", "4.2"))),
        problems=(
            Problem(Z85_3, "2016", "Right breast cancer, stage IIA, 2016: lumpectomy, "
                                   "radiation, letrozole June 2017 to June 2022; no "
                                   "recurrence."),
            Problem(Z92_3, "2016", "Right breast radiation, 2016."),
            Problem(M85_89, "2022-03", "Osteopenia of hip and spine after letrozole; calcium "
                                       "with vitamin D.", at=1),
            Problem(I69_098, "2023-10", "After a burst left posterior communicating artery "
                                        "aneurysm, 3 October 2023, clipped.", at=4),
            Problem(H49_02, "2023-10", "Left eyelid droop after the same bleed; nearly gone.",
                    at=4)),
        medications=(
            ListMedication(LETROZOLE_2_5, "2.5 mg (1 tablet) by mouth once daily",
                           D(2017, 6, 6), ONCOLOGY, "After right breast cancer.",
                           ended=D(2022, 6, 7), stop_reason="5-year course completed."),
            ListMedication(CALCIUM_D, "1 tablet by mouth once daily with food",
                           D(2022, 9, 20), DR_GREENE, "Osteopenia; low vitamin D."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) every 4 hours for 21 days", bleed,
                           HOSPITAL_TEAM, "After the burst aneurysm, as the FDA label gives "
                                          "it.",
                           ended=D(2023, 10, 24), stop_reason="21-day course completed."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2023, 11, 28),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed.")),
        booking=(56, "Bone health and stroke follow-up"),
        smoking=EX_SMOKER)
    scans = (
        Scan(0, DXA, (D(2022, 3, 29), T(9, 0)), dt.timedelta(hours=4),
             "Bone health after 5 years of letrozole",
             ("Technique: dual-energy X-ray absorptiometry of the lumbar spine and both hips.",
              "Findings: lowest T-score -1.8 at the left femoral neck; lumbar spine -1.4. No "
              "earlier study for comparison."),
             "Osteopenia."),
        _bleed_ct(n, 3, bleed, T(10, 35), "Sudden headache with a drooping left eyelid and "
                                          "double vision"),
        Scan(3, CTA_HEAD_NECK, (bleed, T(10, 45)), dt.timedelta(minutes=30),
             "Brain bleed with a left third nerve palsy: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm of the left posterior communicating artery, about 7 mm, "
              "pointing back and down. No other aneurysm."),
             "Left posterior communicating artery aneurysm, the likely source of the bleed.",
             HOSPITAL),
        Scan(5, CTA_HEAD_NECK, (D(2024, 10, 15), T(8, 30)), dt.timedelta(hours=6),
             "One year after a clipped left posterior communicating artery aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm clip at the left posterior communicating artery with no "
              "filling of the aneurysm. No new aneurysm."),
             "Clipped aneurysm, completely excluded; nothing new."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("7984", "penicillin V"), "allergy", "low", HIVES, "moderate",
                 "Hives as a child.", D(1965, 1, 1), "Avoid penicillins."),),
        (Relative(MOTHER, "female", C50_919, 72, True, "Breast cancer at 72; died at 84."),
         Relative(SISTER, "female", M81_0, 65, False, "Osteoporosis; living, 72.")),
        (Surgery(sct("392021009", "Lumpectomy of breast"), "2016-04", _text("Right breast"),
                 "Stage IIA; followed by radiation."),
         Surgery(sct("396487001", "Sentinel lymph node biopsy"), "2016-04",
                 sct("68171009", "Axillary lymph node"), "Right axilla; nodes clear."),
         Surgery(_text("Left craniotomy and clipping of a left posterior communicating artery "
                       "aneurysm"), "2023-10-04", _text("Left posterior communicating artery"),
                 f"At {HOSPITAL_NAME}, the day after the bleed.")),
        OCCASIONAL_DRINKER)


# ---------------------------------------------------------------------- 31 Raymond Ferrante, 71
def _raymond(a: dt.date) -> BleedPatient:
    """A burst right middle cerebral artery aneurysm on 25 June 2024, coiled; vessel spasm
    treated in intensive care; mild memory trouble since. Colon cancer in 2018, stage II: a
    right hemicolectomy, no chemotherapy, a clear colonoscopy in 2023. Hypertension, BPH."""
    n, bleed = 31, D(2024, 6, 25)
    visits = (
        Visit(D(2023, 5, 16), "Blood pressure and prostate follow-up",
              "Up twice a night to pass urine on tamsulosin, as before. Colonoscopy in April "
              "(outside gastroenterology): clear, next in 5 years. Lisinopril every morning.",
              "Blood pressure 138/84. Abdomen: healed right-sided scar, no masses.",
              "Hypertension. Benign prostatic hyperplasia with nighttime urination. History of "
              "colon cancer, no recurrence.",
              "Same medicines. CEA (oncology's last yearly one) and metabolic panel after the "
              "visit. Revisit in 6 months.",
              "Same medicines.",
              (I10, N40_1, Z85_038), ("138/84", 72, "184", "98.4", 16), revisit_months=6),
        Visit(D(2023, 11, 7), "Follow-up",
              "Feels well. Gardening every day.",
              "Blood pressure 136/82. CEA 1.8 ng/mL in May, normal.",
              "Hypertension. Benign prostatic hyperplasia. History of colon cancer, 5 years "
              "without recurrence.",
              "Same medicines. Lipid panel after the visit. Revisit in 6 months.",
              "Same medicines.",
              (I10, N40_1, Z85_038), ("136/82", 72, "185", "98.3", 16), revisit_months=6),
        Visit(bleed, "Sudden severe headache",
              "At 08:00 reading the paper, a sudden, severe headache and nausea. His wife "
              "drove him in. A little muddled.",
              "Blood pressure 184/98. Alert, slow to answer, oriented. Neck stiff. No "
              "weakness.",
              "Sudden severe headache with neck stiffness and confusion: a subarachnoid "
              "hemorrhage until shown otherwise.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              f"ordered for his arrival at the emergency department of {HOSPITAL_NAME}; "
              "transferred by ambulance at 09:50.",
              "You are going to the emergency department by ambulance.",
              (R51_9,), ("184/98", 90, "184", "98.6", 18)),
        Visit(D(2024, 8, 13), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (25 June to 19 July 2024). A burst right middle cerebral "
              "artery aneurysm, coiled the same day; vessel spasm on day 7, treated in "
              "intensive care with raised blood pressure and medicine into the artery, with "
              "no stroke after it; nimodipine for 21 days. His wife says he forgets names and "
              "what was said yesterday; he keeps a notebook.",
              "Blood pressure 128/78. Recalls 3 of 5 words at 5 minutes. Walks normally.",
              "Subarachnoid hemorrhage from a burst right middle cerebral artery aneurysm, "
              "coiled; vessel spasm, treated. Mild memory trouble after it. Hypertension.",
              "Memory clinic referral. No aspirin or NSAIDs; acetaminophen for headache. MR "
              "angiography of the coils at 6 months. Metabolic panel and blood count after "
              "the visit. Revisit in 3 months.",
              "Keep using the notebook. Use acetaminophen, not ibuprofen.",
              (I60_11, I69_011, I10), ("128/78", 74, "179", "98.3", 16)),
        Visit(D(2024, 12, 3), "Memory and blood pressure follow-up",
              "Memory clinic (outside, October): mild memory trouble, expected to improve "
              "slowly. Nighttime urination unchanged.",
              "Blood pressure 126/78. Creatinine 1.04 mg/dL in August.",
              "Mild memory trouble after the subarachnoid hemorrhage. Hypertension controlled. "
              "Benign prostatic hyperplasia.",
              "Same medicines. MR angiography in March. Revisit after it.",
              "Same medicines. The imaging center will call you.",
              (I69_011, I10, N40_1), ("126/78", 72, "180", "98.4", 16), revisit_months=4),
        Visit(D(2025, 3, 25), "Six-month aneurysm follow-up",
              "Memory a little better; still forgets names.",
              "Blood pressure 124/76. MR angiography 18 March 2025: the coils stable, no "
              "regrowth.",
              "Coiled right middle cerebral artery aneurysm, stable. Mild memory trouble after "
              "the subarachnoid hemorrhage.",
              "Next MR angiography in a year. Same medicines. Revisit in 6 months.",
              "Same medicines.",
              (I69_011, I10), ("124/76", 72, "181", "98.2", 16), revisit_months=6),
        Visit(D(2025, 9, 23), "Follow-up; colon cancer surveillance",
              "Seven years since the colon surgery; oncology has discharged him to us. Next "
              "colonoscopy due 2028. Memory steady.",
              "Blood pressure 124/76. Abdomen soft, no masses.",
              "History of colon cancer, no recurrence. Mild memory trouble after the "
              "subarachnoid hemorrhage, stable. Hypertension. Benign prostatic hyperplasia.",
              "Blood count and metabolic panel after the visit. Revisit in 6 months.",
              "Same medicines.",
              (Z85_038, I69_011, I10, N40_1), ("124/76", 72, "180", "98.4", 16),
              revisit_months=6),
        Visit(-84, "Follow-up",
              "Memory steady with the notebook. Up twice a night.",
              "Blood pressure 124/76. Hemoglobin 14.1 g/dL in September.",
              "Mild memory trouble after the subarachnoid hemorrhage, stable. Hypertension "
              "controlled. Benign prostatic hyperplasia. History of colon cancer.",
              "Same medicines; no NSAIDs or aspirin. MR angiography in March. Revisit in 5 "
              "months.",
              "Same medicines. Call 911 for a sudden severe headache.",
              (I69_011, I10, N40_1, Z85_038), ("124/76", 72, "180", "98.3", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Raymond", "Ferrante", BORN[n], "male", 2, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired machinist", "Manufacturing",
                       "Example Precision Parts (synthetic, retired)"),
        Decimal("68"), visits,
        (Lab(0, 0, "2039-6", AFTER, "History of colon cancer", (("2039-6", "1.8"),)),
         Lab(0, 0, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(n, visits[0].day(a), "96", "18", "1.02", "4.5")),
         Lab(1, 1, "24331-1", AFTER, "Cardiovascular risk",
             results._lipids("168", "50", "98", "100")),
         Lab(3, 3, "24321-2", AFTER, "After the brain hemorrhage",
             _bmp(n, visits[3].day(a), "98", "19", "1.04", "4.4")),
         Lab(3, 3, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("7.0", "4.5", "13.6", "41", "90", "232")),
         Lab(6, 6, "58410-2", AFTER, "History of colon cancer: anemia check",
             _cbc("6.6", "4.7", "14.1", "42", "90", "224")),
         Lab(6, 6, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(n, visits[6].day(a), "97", "18", "1.06", "4.5"))),
        problems=(
            Problem(I10, "2010", "On lisinopril 20 mg."),
            Problem(N40_1, "2017", "On tamsulosin 0.4 mg."),
            Problem(Z85_038, "2018", "Right colon cancer, stage II, 2018: right hemicolectomy, "
                                     "no chemotherapy; colonoscopy clear April 2023; next "
                                     "2028."),
            Problem(Z90_49, "2018", "Right hemicolectomy, 2018."),
            Problem(I69_011, "2024-06", "Mild, after a burst right middle cerebral artery "
                                        "aneurysm, 25 June 2024, coiled.", at=3)),
        medications=(
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2010, 3, 9), DR_GREENE, "For hypertension."),
            ListMedication(TAMSULOSIN_0_4, "0.4 mg (1 capsule) by mouth once daily after "
                           "supper", D(2017, 8, 15), DR_GREENE,
                           "Benign prostatic hyperplasia with nighttime urination."),
            ListMedication(NIMODIPINE_30, "60 mg (2 capsules) every 4 hours for 21 days", bleed,
                           HOSPITAL_TEAM, "After the burst aneurysm, as the FDA label gives "
                                          "it.",
                           ended=D(2024, 7, 16), stop_reason="21-day course completed."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2024, 8, 13),
                           DR_GREENE, "Headache; no NSAIDs after the brain bleed.")),
        booking=(70, "Memory and blood pressure follow-up"),
        smoking=NEVER_SMOKED)
    scans = (
        _bleed_ct(n, 2, bleed, T(10, 30), "Sudden severe headache with neck stiffness and "
                                          "confusion"),
        Scan(2, CTA_HEAD_NECK, (bleed, T(10, 40)), dt.timedelta(minutes=30),
             "Brain bleed: look for an aneurysm",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: an aneurysm at the right middle cerebral artery bifurcation, about "
              "6 mm. No other aneurysm."),
             "Right middle cerebral artery bifurcation aneurysm, the likely source of the "
             "bleed.", HOSPITAL),
        Scan(4, MRA_HEAD, (D(2025, 3, 18), T(8, 0)), dt.timedelta(hours=6),
             "Six months after a coiled right middle cerebral artery aneurysm",
             ("Technique: MR angiography of the head vessels without contrast "
              "(time-of-flight).",
              "Findings: the coil mass at the right middle cerebral artery bifurcation, with "
              "no flow into the aneurysm; both branches open. No new aneurysm."),
             "Stable coiled aneurysm."),
    )
    return BleedPatient(
        chart, scans, bleed,
        (Allergy(rx("4053", "erythromycin"), "intolerance", "low", UPSET_STOMACH, "mild",
                 "Stomach cramps and nausea on a course for bronchitis.", D(2002, 1, 1),
                 "Prefers another antibiotic."),),
        (Relative(FATHER, "male", C18_9, 70, True, "Colon cancer at 70; died at 77.",
                  contributed_to_death=True),
         Relative(MOTHER, "female", G30_9, 80, True, "Alzheimer's disease; died at 88."),
         Relative(BROTHER, "male", C61, 68, False, "Prostate cancer at 68; living, 74.")),
        (Surgery(_text("Laparoscopic right hemicolectomy"), "2018-09", _text("Right colon"),
                 "Stage II colon cancer; no chemotherapy."),
         Surgery(_text("Endovascular coiling of a right middle cerebral artery aneurysm"),
                 "2024-06-25", _text("Right middle cerebral artery"),
                 f"At {HOSPITAL_NAME}, the day of the bleed.")),
        OCCASIONAL_DRINKER)


#: Their follow-up visits with the demo doctor today, after the stroke patients and the history
#: patients on today's list (Vimal's list on #85, 29 Dec: "then the other #870 patients";
#: ``demo.TODAYS_VISITS`` books them): (visit type, provider index, reason).
TODAY = {23: ("FU", 3, "Aneurysm and blood pressure follow-up"),
         24: ("FU", 3, "Brain hemorrhage follow-up; word-finding"),
         25: ("FU", 3, "Aneurysm follow-up; memory and planning"),
         26: ("FU", 3, "Brain hemorrhage and shunt follow-up"),
         27: ("FU", 3, "Brain hemorrhage follow-up; diabetes and kidneys"),
         28: ("FU", 3, "Brain hemorrhage and shunt follow-up; fatigue"),
         29: ("FU", 3, "Brain hemorrhage follow-up; anxiety"),
         30: ("FU", 3, "Aneurysm follow-up; breast cancer survivorship"),
         31: ("FU", 3, "Aneurysm follow-up; memory")}
PATIENTS = tuple(replace(p.chart.person, visit=(dt.time(9, 0), *TODAY[p.chart.person.n][:2]),
                         reason=TODAY[p.chart.person.n][2]) for p in patients())


def lab_ids(anchor: dt.date | None = None) -> list[tuple[int, BleedPatient, Lab]]:
    """Each lab report's number k (``sid(COHORT_ORDER, k)``, ``sid(COHORT_REPORT, k)``)."""
    return [(k, p, lab) for k, (p, lab) in enumerate(
        ((p, lab) for p in patients(anchor) for lab in p.chart.labs), start=LAB_FIRST)]


def scan_ids() -> list[tuple[int, BleedPatient, Scan]]:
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


async def _history(store: fs.SqlFhirStore, db: AsyncSession, p: BleedPatient,
                   first: uuid.UUID) -> int:
    """Allergies, family history, alcohol use and surgeries, recorded at the first visit (as
    ``history.py`` reconciles them); returns the records written."""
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


async def _scans(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                 anchor: dt.date) -> int:
    """Every imaging report, text only (the head CTs' images are ``cases.py``'s studies)."""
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


async def load_bleeds(engine: AsyncEngine, now: dt.datetime | None = None,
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
            "set_config('app.correlation_id', 'seed-bleeds', true)"), {"t": str(CLINIC_A)})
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
    return written


def run(engine: Engine, now: dt.datetime | None = None) -> int:
    """The registration (synchronous, the demo layer's helpers), then ``load_bleeds``."""
    with Session(engine) as db, db.begin():
        _register(db)
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_bleeds(async_engine, now)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
