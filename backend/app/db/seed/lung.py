"""The first four lung cancer patients of Vimal's chart spec (PR #870,
``ai/docs/demo-cases/PATIENTS.md`` sections 2 and 7, D144): Yvonne Hartigan, Estelle Pomeroy,
Desmond Brannigan and Anita Deshpande, each with the outside chest CT that found the cancer,
whose images are a DICOM case (``cases.py``, folders ``lung-0163``, ``lung-0267``,
``lung-0610`` and ``lung-0905``) with TotalSegmentator's lung nodule result, computed ahead of
time (D144: no live run). The other four follow.

**All clinical content here is synthetic demo data** (D12, D112): invented people with invented
stories that fit their codes, medicines, results and notes, written from public sources only
(NCI, CDC, USPSTF, VA/DoD, FDA labels; D127), never ASCO or NCCN text, and not clinical advice
or a clinician's review. The names are realistic and invented, and pass the seed's name rules
(``names.py``). **The diagnosis comes from an invented biopsy,** never from the scan's report and
never from the AI: the collection doesn't say whether a nodule was cancer (section 7).

Two rules that never bend here (Anand, 29 Dec; section 7), as in ``bleeds.py``:

1. **No size or volume in any chart text:** no note, report, problem, reason or instruction
   quotes a size or a volume, the radiologists' included, so nothing on screen contradicts the
   findings card, whose numbers are the model's and often too small.
2. **No real image, manifest or analysis file in the repository**, not even as a test fixture.
   The scans stay in Vimal's private cases folder on each demo server, which ``cases.py`` reads
   only at run time through ``SEED_CASES_DIR``. These charts are text only; the tests build
   synthetic DICOM files of their own.

- **The outside CT** is the outside hospital's (``stroke.HOSPITAL``), read 3 hours after it was
  done, in the spec's words: what the scan shows, where, and every nodule the radiologists
  marked, also one the model missed, so a gap on the page is the model's and not the chart's.
  The scans are whole, so the report says nothing was removed (section 2's rule, changed for
  these scans). Codes (Vimal, LOINC 2.83): ``24628-0`` with contrast (0163, 0905),
  ``106845-1`` without (0267, 0610).
- **Later scans are text only** and say what changed in words ("unchanged", "smaller"):
  Yvonne's and Estelle's chest CT every 6 months after surgery (Estelle's yearly after the
  second year), Desmond's at 3 and 9 months after his radiation.
- **Yvonne Hartigan, 57** (0163): a former smoker offered lung cancer screening at her 2024
  physical; a cough of six weeks found a mass in the lingula in March 2025; adenocarcinoma on
  biopsy, the left upper lobe removed in April 2025, lymph nodes clear, stage IB, no
  chemotherapy. No sign of it coming back. High blood pressure, hypothyroidism, a mild ache at
  the scar.
- **Estelle Pomeroy, 71** (0267): COPD, a heavy smoker who declined screening; weight loss found
  a mass in the right lower lobe in August 2024; squamous cell carcinoma, the lobe removed in
  September 2024, lymph nodes clear, stage IIB, four rounds of chemotherapy to January 2025.
  Stopped smoking at diagnosis. Mild hearing loss after chemotherapy; osteoporosis.
- **Desmond Brannigan, 68** (0610): severe COPD and coronary artery disease; a COPD flare's
  chest X-ray found a nodule at the top of the right lung in January 2026; adenocarcinoma,
  stage IA; his lungs too weak for surgery, so five sessions of focused radiation in March
  2026. The treated spot has shrunk to a scar; a very small nodule on the left side is
  unchanged on two later scans. Still smoking a little, working on quitting.
- **Anita Deshpande, 62** (0905): never smoked; a cough of seven weeks found a nodule in the
  right lower lobe in October 2026; adenocarcinoma with an EGFR change, the lobe removed on 4
  November 2026, one lymph node inside the lung positive, stage IIB. Her last visit, 5 days
  after surgery (the last that the server check's 30 days allow on every reset day the tests
  use), records the oncology team's plan: chemotherapy every 3 weeks from 16 December, then a
  daily tablet (osimertinib). We follow her type 2 diabetes, blood pressure and mood.
- **To check with a clinician before the demo** (section 7): which lobe Yvonne's and Anita's
  cancers were in, the four stages, Anita's treatment dates, and "No enlarged lymph nodes" on
  the CT reports of Yvonne, Desmond and Anita (not in section 7; Vimal can't judge it from the
  scans, #1002). Estelle's and Desmond's reports say nothing of emphysema: the scans don't show
  it (Vimal's measurement, #1002), and their COPD stands without it. Yvonne's diagnosis code before
  surgery is C34.12 (left upper lobe, which holds the lingula) and Estelle's C34.31, Anand's
  choice on #870, as the spec gives only their history codes.
- **Visits** go through the history's own helpers (``cohort._patient``), by the demo doctor at
  the main office. Yvonne's and Estelle's last visits count back from the demo day; Desmond's
  and Anita's are fixed, so each scan is ordered at a visit before it is done. Every last visit
  is more than 30 days before the demo day and the revisit booked after it more than 30 days
  ahead, so the server check's "4 and 4" (demo.doctor's visits 30 days either side) is
  unchanged. None is booked in the coming week, none is on today's list
  (``demo.TODAYS_VISITS``), and no visit shares a day with another seeded visit except Anita's
  of 9 November 2026, which on some reset days falls on another patient's relative visit (every
  weekday between her surgery and the 30-day limit does); a fulfilled visit doesn't block the
  calendar, so both are written, as Theresa's two in ``breast_stroke.py``.
  **Allergies, family history, alcohol use and surgeries** go through ``fhir_store``, as
  ``breast_stroke.py`` writes them. **Labs** as pack 2's, never quoted by the visit that ordered
  them.
- **Codes:** ICD-10-CM FY2026 and RxNorm (2 Nov 2026) as pinned, each checked against the CMS
  and NLM release files on 1 Jan 2027; the spec's ICD-10 codes (C34.11, C34.31, C77.1, Z85.118,
  Z90.2, Z92.3) are all in the table. SNOMED CT isn't loaded (Q8), so the surgeries are text
  only or reuse ``history.py``'s codes.

As shri_migrator, in the demo clinic, as the demo doctor, after ``breast_stroke``. Fixed IDs:
the demo layer's patient and past-visit kinds (n 36 to 39, their visits 361 to 399), pack 2's
order, report, acknowledgement and future-booking kinds (5001 onward for the labs, 5501 onward
for the imaging; the booking's n is the patient's), and the outside hospital of ``stroke.py``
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
    ALBUTEROL_HFA,
    BROTHER,
    CALCIUM_D,
    E03_9,
    FATHER,
    HIVES,
    LEVOTHYROXINE_75,
    MOTHER,
    NAUSEA,
    ONCOLOGY,
    RASH,
    SISTER,
    _text,
)
from app.db.seed.breast_stroke import (
    ALENDRONATE_70,
    CHEST_XR,
    E11_9,
    F43_23,
    I21_9,
    M81_0,
    ONDANSETRON_8,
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
    J44_9,
    NEVER_SMOKED,
    NON_DRINKER,
    OCCASIONAL_DRINKER,
    Z92_3,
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
from app.db.seed.reports import SeedFhirStore
from app.db.seed.starter import sid
from app.db.seed.stroke import (
    ACETAMINOPHEN_500,
    AMLODIPINE_5,
    ASPIRIN_81,
    ATORVASTATIN_20,
    ATORVASTATIN_40,
    E78_5,
    F17_210,
    HOSPITAL,
    HOSPITAL_NAME,
    I10,
    LISINOPRIL_10,
    LISINOPRIL_20,
    METOPROLOL_ER_50,
    SERTRALINE_50,
    VARENICLINE_1,
    Z87_891,
    Scan,
    _cbc,
    _encounter,
    narratives,
)

M = MAPPERS
D, T = dt.date, dt.time
#: The first order and report numbers of the labs and of the imaging (``COHORT_ORDER`` and
#: ``COHORT_REPORT``): after the breast and stroke patients' (4001 onward); acknowledgements
#: take the same numbers.
LAB_FIRST, SCAN_FIRST = 5001, 5501
#: The chest CTs (Vimal on #870 section 7, LOINC 2.83): with contrast, and without.
CT_CHEST_CONTRAST, CT_CHEST = "24628-0", "106845-1"
SPIROMETRY = "81459-0"

# --------------------------------------------------------------------------------------- codes
C34_11 = icd("C34.11", "Malignant neoplasm of upper lobe, right bronchus or lung")
C34_12 = icd("C34.12", "Malignant neoplasm of upper lobe, left bronchus or lung")
C34_31 = icd("C34.31", "Malignant neoplasm of lower lobe, right bronchus or lung")
C34_90 = icd("C34.90", "Malignant neoplasm of unspecified part of unspecified bronchus or "
                       "lung")
C77_1 = icd("C77.1", "Secondary and unspecified malignant neoplasm of intrathoracic lymph "
                     "nodes")
Z85_118 = icd("Z85.118", "Personal history of other malignant neoplasm of bronchus and lung")
Z90_2 = icd("Z90.2", "Acquired absence of lung [part of]")
Z92_21 = icd("Z92.21", "Personal history of antineoplastic chemotherapy")
I25_10 = icd("I25.10", "Atherosclerotic heart disease of native coronary artery without angina "
                       "pectoris")
J44_1 = icd("J44.1", "Chronic obstructive pulmonary disease with (acute) exacerbation")
R05_2 = icd("R05.2", "Subacute cough")
R63_4 = icd("R63.4", "Abnormal weight loss")
R91_8 = icd("R91.8", "Other nonspecific abnormal finding of lung field")
H91_93 = icd("H91.93", "Unspecified hearing loss, bilateral")
Z00_00 = icd("Z00.00", "Encounter for general adult medical examination without abnormal "
                       "findings")
#: RxNorm SCD products (RxNorm 2 Nov 2026), with their ingredients, each checked in the
#: release's RXNCONSO on 1 Jan 2027; the rest are ``stroke.py``'s, ``bleeds.py``'s,
#: ``breast_stroke.py``'s and ``cohort.py``'s.
METFORMIN_500 = cohort.METFORMIN_500                                          # ingredient 6809
UMECLIDINIUM_VILANTEROL = rx("1487527", "30 ACTUAT umeclidinium 0.0625 MG/ACTUAT / vilanterol "
                                        "0.025 MG/ACTUAT Dry Powder Inhaler")  # 1487514, 1424884
BUDESONIDE_FORMOTEROL = rx("1246304", "120 ACTUAT budesonide 0.16 MG/ACTUAT / formoterol "
                                      "fumarate 0.0045 MG/ACTUAT Metered Dose Inhaler")
#                                                                             # 19831, 25255
TIOTROPIUM_SPRAY = rx("1552002", "60 ACTUAT tiotropium 0.0025 MG/ACTUAT Inhalation Spray")
#                                                                             # 69120
NICOTINE_PATCH_14 = rx("198029", "24 HR nicotine 0.583 MG/HR Transdermal System")  # 7407
#: Ingredients an allergy names (RxNorm IN).
PENICILLIN_G, AMOXICILLIN = rx("7980", "penicillin G"), rx("723", "amoxicillin")
SULFAMETHOXAZOLE, CLARITHROMYCIN = rx("10180", "sulfamethoxazole"), rx("21212", "clarithromycin")
#: A current smoker of fewer than 10 cigarettes a day (the US Core smoking status value set).
LIGHT_SMOKER = sct("428061000124105", "Light tobacco smoker")
APPENDIX = sct("66754008", "Appendix")
GALLBLADDER = sct("28231008", "Gallbladder")
UTERUS = sct("35039007", "Uterus")
OUTSIDE_SURGERY = f"Thoracic surgery, {HOSPITAL_NAME}"
RADIATION_ONCOLOGY = f"Radiation oncology, {HOSPITAL_NAME}"


@dataclass(frozen=True)
class ChartPatient:
    chart: CohortPatient
    scans: tuple[Scan, ...]
    allergies: tuple[Allergy, ...]
    family: tuple[Relative, ...]
    surgeries: tuple[Surgery, ...]
    #: The alcohol answer: a SNOMED CT code, or the patient's own words.
    alcohol: fs.Coded | str


#: Birth dates: each spec age holds on the demo day (December 2026 into the spring).
BORN = {36: D(1969, 7, 9), 37: D(1955, 8, 21), 38: D(1958, 6, 30), 39: D(1964, 9, 12)}
FEMALE = {36, 37, 39}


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
    return (("2345-7", "94"), ("3094-0", "14"), ("2160-0", creatinine), ("2951-2", "140"),
            ("2823-3", "4.2"), ("2075-0", "102"), ("2028-9", "26"), ("17861-6", "9.5"),
            ("2885-2", "7.0"), ("1751-7", albumin), ("1975-2", "0.6"), ("6768-6", "78"),
            ("1742-6", alt), ("1920-8", ast), ("98979-8", str(egfr)))


def _hba1c(value: str) -> tuple[tuple[str, str], ...]:
    return (("4548-4", value),)


def _tsh(value: str) -> tuple[tuple[str, str], ...]:
    return (("3016-3", value),)


def _spirometry(ratio: str, fev1_predicted: str) -> tuple[tuple[str, str], ...]:
    """In the office after a bronchodilator: FEV1/FVC and FEV1 % predicted."""
    return (("19926-5", ratio), ("20152-5", fev1_predicted))


def _outside_ct(ordered: int, day: dt.date, contrast: bool, reason: str, shows: str,
                impression: str) -> Scan:
    """The case's chest CT: the outside hospital's, in the spec's words (section 7), read 3
    hours after it was done; the whole scan, so nothing was removed, and no size."""
    return Scan(ordered, CT_CHEST_CONTRAST if contrast else CT_CHEST, (day, T(9, 0)),
                dt.timedelta(hours=3), reason,
                ("Technique: the outside hospital's axial CT of the chest "
                 f"{'with intravenous contrast' if contrast else 'without contrast'}, received "
                 "as a DICOM series.",
                 f"Findings: {shows}"),
                impression, HOSPITAL)


def _follow_up_ct(ordered: int, code: str, day: dt.date, reason: str, findings: str,
                  impression: str) -> Scan:
    """A later chest CT, text only: what changed, in words."""
    contrast = "with intravenous contrast" if code == CT_CHEST_CONTRAST else "without contrast"
    return Scan(ordered, code, (day, T(10, 0)), dt.timedelta(hours=4), reason,
                (f"Technique: axial CT of the chest {contrast}.", f"Findings: {findings}"),
                impression)


def patients(anchor: dt.date | None = None) -> tuple[ChartPatient, ...]:
    """The four patients, in the spec's order. ``anchor`` (the demo day when None) places
    Yvonne's and Estelle's last visits and the age each kidney function is computed at."""
    a = anchor or cohort.demo_day()
    return (_yvonne(a), _estelle(a), _desmond(a), _anita(a))


# ------------------------------------------------------------------- 36 Yvonne Hartigan, 57
def _yvonne(a: dt.date) -> ChartPatient:
    """Lung adenocarcinoma found in March 2025 after six weeks of cough (case ``lung-0163``):
    a mass in the lingula, the left upper lobe removed in April 2025, lymph nodes clear, stage
    IB, no chemotherapy; no sign of it coming back. Former smoker (quit 2011), high blood
    pressure, hypothyroidism, a mild ache at the scar."""
    n = 36
    visits = (
        Visit(D(2024, 9, 17), "Yearly physical",
              "Feels well. Takes lisinopril 10 mg and levothyroxine 75 mcg every morning. "
              "Smoked about a pack a day from 18 until she quit in 2011, about 22 pack-years. "
              "Walks the dog every day.",
              "Blood pressure 128/80. Lungs clear. Thyroid not enlarged. Normal exam.",
              "Well adult. Hypertension controlled. Hypothyroidism on replacement. Former "
              "smoker who meets the USPSTF criteria for yearly lung cancer screening.",
              "Lipid panel, metabolic panel and TSH after the visit. Offered a low-dose CT for "
              "lung cancer screening; she wants to think about it. Revisit in a year.",
              "Call us if you decide on the screening CT.",
              (Z00_00, I10, E03_9, Z87_891), ("128/80", 72, "148", "98.2", 14),
              revisit_months=12),
        Visit(D(2025, 3, 12), "Cough for six weeks",
              "A dry cough for six weeks, worse at night, after a cold in late January. No "
              "fever, no blood, no weight loss. Mild ache in the left side of the chest when "
              "she coughs.",
              "Blood pressure 130/82. Oxygen saturation 97% on room air. Lungs clear; no "
              "wheezing. No enlarged lymph nodes in the neck.",
              "Cough for six weeks in a former smoker: needs imaging of the chest.",
              f"CT of the chest with contrast at {HOSPITAL_NAME}, this week. Revisit after "
              "the result.",
              "The hospital will call you to book the CT.",
              (R05_2, Z87_891), ("130/82", 76, "147", "98.4", 16)),
        Visit(D(2025, 4, 2), "New lung cancer",
              "Outside records reviewed: CT-guided needle biopsy of the left lung mass on 24 "
              f"March 2025 at {HOSPITAL_NAME}: adenocarcinoma. PET scan and brain MRI: no "
              "spread. The thoracic surgeon plans to remove the left upper lobe on 15 April. "
              "Frightened but has her sister with her. Cough unchanged.",
              "Blood pressure 134/84. Lungs clear. Small healed puncture mark on the left "
              "chest.",
              "Lung adenocarcinoma in the left upper lobe (the lingula), no spread on staging; "
              "surgery planned. Hypertension slightly above goal (stress).",
              "Blood count and comprehensive metabolic panel after the visit, for the surgeon. "
              "Same medicines. Revisit after surgery.",
              "Take your usual medicines the morning of surgery with a sip of water, except as "
              "the surgeon tells you.",
              (C34_12, I10, E03_9), ("134/84", 80, "146", "98.3", 16)),
        Visit(D(2025, 5, 14), "After lung surgery",
              "Left upper lobe removed on 15 April 2025 (the mass was in its lowest part, the "
              "lingula); home after 4 days. Pathology: adenocarcinoma, margins clear, all "
              "lymph nodes clear, stage IB. The oncology team advised no chemotherapy, and a "
              "chest CT every 6 months. Aching at the scar when she turns; cough nearly gone.",
              "Blood pressure 126/80. Oxygen saturation 96% on room air. Healed left chest "
              "incisions; breath sounds reduced at the left upper chest, as expected.",
              "Lung adenocarcinoma, stage IB, completely removed; no treatment needed now. "
              "Pain at the surgical scar.",
              "Acetaminophen as needed for the scar; gentle stretching. Chest CT in 6 months. "
              "Revisit after the CT.",
              "Acetaminophen up to 1,000 mg three times a day as needed; not more than 3,000 "
              "mg a day.",
              (Z85_118, Z90_2, I10), ("126/80", 74, "142", "98.2", 14)),
        Visit(D(2025, 10, 28), "Lung cancer follow-up",
              "Chest CT on 14 October: no sign of it coming back. Walking 3 miles again. The "
              "scar aches only in cold weather.",
              "Blood pressure 132/84. Lungs clear. Healed scars.",
              "Lung adenocarcinoma, stage IB, no recurrence. Hypertension a little above goal. "
              "Hypothyroidism.",
              "TSH and metabolic panel after the visit. Home blood pressure readings for a "
              "month. Chest CT in April. Revisit after it.",
              "Send us your home blood pressure readings in a month.",
              (Z85_118, I10, E03_9), ("132/84", 74, "144", "98.3", 14)),
        Visit(D(2026, 4, 28), "Lung cancer and blood pressure follow-up",
              "Chest CT on 14 April: no sign of recurrence. Home blood pressure readings in the "
              "140s over 80s. Takes lisinopril every day.",
              "Blood pressure 142/86. Lungs clear.",
              "Lung adenocarcinoma, no recurrence at one year. Hypertension above goal on "
              "lisinopril 10 mg.",
              "Lisinopril up to 20 mg daily; metabolic panel in 2 weeks. Chest CT at the end "
              "of September. Revisit after it.",
              "Take lisinopril 20 mg every morning from tomorrow.",
              (Z85_118, I10), ("142/86", 76, "145", "98.2", 14)),
        Visit(-57, "Lung cancer survivorship follow-up",
              "Chest CT on 29 September: no sign of recurrence. Home readings in the 120s over "
              "70s on the higher dose. The scar ache is mild and rare.",
              "Blood pressure 124/78. Lungs clear.",
              "Lung adenocarcinoma, stage IB, no recurrence at 18 months. Hypertension "
              "controlled. Hypothyroidism.",
              "Same medicines. Lipid panel and comprehensive metabolic panel after the visit. "
              "Chest CT every 6 months to 2 years after surgery, then yearly (the oncology "
              "team). Revisit in 4 months.",
              "Same medicines. Next chest CT in March.",
              (Z85_118, Z90_2, I10), ("124/78", 72, "146", "98.2", 14)),
    )
    chart = CohortPatient(
        cohort._person(n, "Yvonne", "Hartigan", BORN[n], "female", 1, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Office manager", "Real estate and rental and "
                       "leasing", "Brenwick Property Group"),
        Decimal("65"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Yearly physical",
             cohort._lipids("204", "56", "124", "118")),
         Lab(0, 0, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(n, visits[0].day(a), "92", "14", "0.78", "4.3")),
         Lab(0, 0, "3016-3", AFTER, "Hypothyroidism on levothyroxine", _tsh("2.2")),
         Lab(2, 2, "58410-2", AFTER, "Before lung surgery",
             _cbc("7.1", "4.5", "13.5", "41", "91", "254")),
         Lab(2, 2, "24323-8", AFTER, "Before lung surgery",
             _cmp(n, visits[2].day(a), "0.80", "4.2", "21", "23")),
         Lab(4, 4, "3016-3", AFTER, "Hypothyroidism on levothyroxine", _tsh("2.6")),
         Lab(4, 4, "24321-2", AFTER, "Hypertension",
             _bmp(n, visits[4].day(a), "90", "15", "0.82", "4.4")),
         Lab(6, 6, "24331-1", AFTER, "Hyperlipidemia check",
             cohort._lipids("198", "58", "118", "110")),
         Lab(6, 6, "24323-8", AFTER, "Hypertension on lisinopril 20 mg",
             _cmp(n, visits[6].day(a), "0.84", "4.3", "19", "22"))),
        problems=(
            Problem(Z85_118, "2025-03", "Lung adenocarcinoma in the left upper lobe (the "
                                        "lingula), found after six weeks of cough; biopsy 24 "
                                        "March 2025; left upper lobe removed 15 April 2025, "
                                        "margins and lymph nodes clear, stage IB; no "
                                        "chemotherapy. Chest CT every 6 months.", at=3),
            Problem(Z90_2, "2025-04", "Left upper lobe removed 15 April 2025.", at=3),
            Problem(I10, "2017", "High blood pressure; lisinopril 20 mg since April 2026."),
            Problem(E03_9, "2015", "Hypothyroidism on levothyroxine 75 mcg."),
            Problem(Z87_891, "2011", "Smoked about a pack a day for 22 years; quit in 2011.")),
        medications=(
            ListMedication(LEVOTHYROXINE_75, "75 mcg (1 tablet) by mouth once daily before "
                           "breakfast", D(2015, 6, 1), DR_GREENE, "Hypothyroidism."),
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2017, 3, 1), DR_GREENE, "High blood pressure.",
                           ended=D(2026, 4, 28),
                           stop_reason="dose raised to 20 mg, blood pressure above goal."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2026, 4, 28), DR_GREENE, "High blood pressure."),
            ListMedication(ACETAMINOPHEN_500, "1,000 mg (2 tablets) by mouth up to three "
                           "times daily as needed for scar pain", D(2025, 5, 14), DR_GREENE,
                           "Ache at the surgical scar.")),
        booking=(38, "Lung cancer survivorship and blood pressure follow-up"),
        smoking=EX_SMOKER)
    scans = (
        _outside_ct(1, D(2025, 3, 18), True, "Cough for six weeks in a former smoker",
                    "A solid mass at the base of the left lung, toward the front, against the "
                    "outer chest wall. No other nodule. No enlarged lymph nodes. No fluid "
                    "around the lung.",
                    "Solid mass in the lower part of the left upper lobe (the lingula), "
                    "suspicious for lung cancer. Tissue diagnosis recommended."),
        _follow_up_ct(3, CT_CHEST_CONTRAST, D(2025, 10, 14),
                      "Lung cancer: 6 months after removal of the left upper lobe",
                      "Expected changes after removal of the left upper lobe; the rest of the "
                      "left lung has expanded to fill the space. No new nodule or mass. No "
                      "enlarged lymph nodes.",
                      "Expected changes after surgery. No sign of recurrence."),
        _follow_up_ct(4, CT_CHEST_CONTRAST, D(2026, 4, 14),
                      "Lung cancer: 1 year after surgery",
                      "Expected changes after removal of the left upper lobe, unchanged. No "
                      "new nodule or mass. No enlarged lymph nodes.",
                      "No sign of recurrence; unchanged."),
        _follow_up_ct(5, CT_CHEST_CONTRAST, D(2026, 9, 29),
                      "Lung cancer: 18 months after surgery",
                      "Expected changes after removal of the left upper lobe, unchanged. No "
                      "new nodule or mass. No enlarged lymph nodes.",
                      "No sign of recurrence; unchanged."),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(PENICILLIN_G, "allergy", "low", HIVES, "moderate",
                 "Hives after a penicillin injection as a child.", D(1978, 5, 1),
                 "Avoid penicillins."),),
        (Relative(FATHER, "male", C34_90, 68, True, "Lung cancer at 68; died at 70. Smoker.",
                  contributed_to_death=True),
         Relative(MOTHER, "female", E03_9, 50, False, "Hypothyroidism; living, 84."),
         Relative(SISTER, "female", I10, 52, False, "High blood pressure; living, 60.")),
        (Surgery(_text("Lobectomy of the left upper lobe of the lung"), "2025-04-15",
                 _text("Left upper lobe of the lung"),
                 f"At {HOSPITAL_NAME}; adenocarcinoma, margins and lymph nodes clear, stage "
                 "IB."),
         Surgery(_text("CT-guided needle biopsy of the left lung"), "2025-03-24",
                 _text("Left lung"), f"At {HOSPITAL_NAME}."),
         Surgery(sct("80146002", "Appendectomy"), "1988", APPENDIX, "Age 19.")),
        OCCASIONAL_DRINKER)


# -------------------------------------------------------------------- 37 Estelle Pomeroy, 71
def _estelle(a: dt.date) -> ChartPatient:
    """Squamous cell lung cancer found in August 2024 on a CT for weight loss (case
    ``lung-0267``): a mass in the right lower lobe, the lobe removed in September 2024, lymph
    nodes clear, stage IIB, four rounds of chemotherapy to January 2025; no sign of it coming
    back. COPD, stopped smoking at diagnosis, mild hearing loss after chemotherapy,
    osteoporosis."""
    n = 37
    visits = (
        Visit(D(2023, 10, 18), "COPD and bone health",
              "Short of breath on one flight of stairs; uses albuterol two or three times a "
              "week. Takes her daily inhaler. Smokes a pack a day, about 50 pack-years; not "
              "ready to quit. One flare last winter.",
              "Blood pressure 128/78. Oxygen saturation 94% on room air. Prolonged breathing "
              "out, scattered wheezes. Spirometry in the office after albuterol.",
              "COPD, moderate, stable. Nicotine dependence. Osteoporosis on alendronate. "
              "Meets the USPSTF criteria for yearly lung cancer screening.",
              "Same inhalers; inhaler technique checked. Advised to stop smoking and offered "
              "help; offered a low-dose CT for lung cancer screening, which she declined. "
              "Flu vaccine today. Metabolic panel after the visit. Revisit in 6 months.",
              "Call us the day you want help to stop smoking.",
              (J44_9, F17_210, M81_0), ("128/78", 84, "131", "98.2", 18), revisit_months=6),
        Visit(D(2024, 7, 24), "Weight loss",
              "Lost weight over four months without trying; less appetite, more tired. A "
              "cough most mornings, as always. No blood in the sputum. Still smoking.",
              "Blood pressure 122/76. Weight 119 lb, down from 131 in October. Oxygen "
              "saturation 94% on room air. Wheezes as before. No enlarged lymph nodes.",
              "Unexplained weight loss in a heavy smoker with COPD: cancer must be looked "
              "for first.",
              "Blood count, comprehensive metabolic panel and TSH after the visit. CT of the "
              f"chest at {HOSPITAL_NAME}. Revisit after the results.",
              "The hospital will call you to book the CT.",
              (R63_4, J44_9, F17_210), ("122/76", 88, "119", "98.4", 18)),
        Visit(D(2024, 8, 27), "New lung cancer",
              "Outside records reviewed: bronchoscopy with biopsy on 13 August 2024 at "
              f"{HOSPITAL_NAME}: squamous cell carcinoma. PET scan: no spread beyond the "
              "chest. Breathing tests: fit for removal of the right lower lobe, planned for 10 "
              "September. Stopped smoking on 14 August, the day she heard; wants help to stay "
              "stopped.",
              "Blood pressure 126/78. Oxygen saturation 95% on room air. Wheezes as before.",
              "Squamous cell lung cancer in the right lower lobe; surgery planned. COPD. "
              "Stopped smoking.",
              "Nicotine patch 14 mg daily. Same inhalers. Revisit after surgery.",
              "Put on a new patch each morning on a different patch of skin.",
              (C34_31, J44_9, F17_210), ("126/78", 86, "118", "98.3", 18)),
        Visit(D(2024, 10, 23), "After lung surgery",
              "Right lower lobe removed on 10 September 2024; home after 6 days. Pathology: "
              "squamous cell carcinoma, margins clear, lymph nodes clear, stage IIB. The "
              "oncology team plans four rounds of chemotherapy (cisplatin and vinorelbine), "
              "every 3 weeks from 5 November. Still not smoking, with the patch. Breathless on "
              "stairs as before.",
              "Blood pressure 124/76. Oxygen saturation 94% on room air. Healed right chest "
              "incisions; breath sounds reduced at the right base, as expected.",
              "Squamous cell lung cancer, stage IIB, removed; chemotherapy next. COPD. Not "
              "smoking.",
              "Blood count and comprehensive metabolic panel after the visit, for oncology. "
              "Call the oncology team for a fever of 100.4 F or higher during chemotherapy. "
              "Revisit after chemotherapy.",
              "Call the oncology team for a fever of 100.4 F or higher.",
              (C34_31, Z90_2, J44_9), ("124/76", 84, "117", "98.2", 18)),
        Visit(D(2025, 2, 19), "After chemotherapy",
              "Chemotherapy finished on 14 January (four rounds). Her daughter says she turns "
              "the television up; hard to follow talk in a group, and ringing in both ears "
              "since the third round. Audiology on 6 February: mild hearing loss in the high "
              "pitches, both ears. Not smoking since 14 August; no longer uses the patch.",
              "Blood pressure 126/78. Weight 121 lb. Ear canals and eardrums normal. Whispered "
              "voice heard poorly on both sides.",
              "Squamous cell lung cancer, stage IIB, treatment completed. Hearing loss in both "
              "ears after cisplatin. COPD. Stopped smoking.",
              "Hearing aids through audiology. Chest CT in March. Blood count and metabolic "
              "panel after the visit. Revisit after the CT.",
              "Sit facing the person you talk with, away from noise.",
              (Z85_118, Z92_21, H91_93, J44_9), ("126/78", 82, "121", "98.3", 18)),
        Visit(D(2025, 9, 10), "Lung cancer and COPD follow-up",
              "Chest CT on 11 March: no sign of recurrence. Hearing aids help. One chest cold "
              "in June, no flare. Still not smoking.",
              "Blood pressure 128/78. Weight 124 lb. Oxygen saturation 95% on room air. Fewer "
              "wheezes. Spirometry in the office after albuterol.",
              "Lung cancer, no recurrence. COPD, better since stopping smoking. Osteoporosis "
              "on alendronate for 3 years.",
              "Same inhalers. Chest CT this month. Bone density scan next year. Revisit after "
              "the CT.",
              "Same medicines.",
              (Z85_118, J44_9, M81_0), ("128/78", 80, "124", "98.2", 16)),
        Visit(D(2026, 3, 4), "Lung cancer follow-up",
              "Chest CT on 23 September: no sign of recurrence. Walks to the shops; stairs "
              "still make her stop once. Taking calcium and vitamin D with alendronate.",
              "Blood pressure 126/76. Weight 126 lb. Oxygen saturation 95% on room air.",
              "Lung cancer, no recurrence at 18 months. COPD stable. Osteoporosis.",
              "Chest CT this month. Metabolic panel after the visit. Revisit after the CT.",
              "Same medicines.",
              (Z85_118, J44_9, M81_0), ("126/76", 80, "126", "98.3", 16)),
        Visit(-50, "Lung cancer survivorship and COPD follow-up",
              "Chest CT on 17 March: no sign of recurrence. Hearing aids every day. No flare "
              "this year. Has not smoked for two years.",
              "Blood pressure 124/76. Weight 127 lb. Oxygen saturation 95% on room air. Few "
              "wheezes.",
              "Squamous cell lung cancer, stage IIB, no recurrence at two years. COPD, "
              "moderate, stable. Hearing loss after chemotherapy. Osteoporosis.",
              "Chest CT yearly from now (the oncology team); next in March. Same inhalers. "
              "Comprehensive metabolic panel after the visit. Revisit in 4 months.",
              "Same medicines. Keep up the walking.",
              (Z85_118, Z90_2, J44_9, H91_93), ("124/76", 78, "127", "98.2", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Estelle", "Pomeroy", BORN[n], "female", 2, "W", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired school cook", "Educational services",
                       "Brenwick Unified School District"),
        Decimal("62"), visits,
        (Lab(0, 0, SPIROMETRY, POC, "COPD review", _spirometry("58", "64")),
         Lab(0, 0, "24321-2", AFTER, "Osteoporosis on alendronate",
             _bmp(n, visits[0].day(a), "88", "16", "0.74", "4.2")),
         Lab(1, 1, "58410-2", AFTER, "Weight loss",
             _cbc("8.2", "4.3", "12.6", "38", "89", "362")),
         Lab(1, 1, "24323-8", AFTER, "Weight loss",
             _cmp(n, visits[1].day(a), "0.76", "3.6", "18", "21")),
         Lab(1, 1, "3016-3", AFTER, "Weight loss", _tsh("1.8")),
         Lab(3, 3, "58410-2", AFTER, "Before chemotherapy, for oncology",
             _cbc("7.4", "4.2", "12.4", "37", "90", "298")),
         Lab(3, 3, "24323-8", AFTER, "Before chemotherapy, for oncology",
             _cmp(n, visits[3].day(a), "0.78", "3.8", "20", "22")),
         Lab(4, 4, "58410-2", AFTER, "After chemotherapy",
             _cbc("4.9", "3.8", "11.2", "34", "93", "188")),
         Lab(4, 4, "24321-2", AFTER, "After cisplatin: kidney function",
             _bmp(n, visits[4].day(a), "90", "18", "0.92", "4.1")),
         Lab(5, 5, SPIROMETRY, POC, "COPD review", _spirometry("60", "66")),
         Lab(6, 6, "24321-2", AFTER, "Kidney function after cisplatin",
             _bmp(n, visits[6].day(a), "89", "17", "0.88", "4.2")),
         Lab(7, 7, "24323-8", AFTER, "Survivorship",
             _cmp(n, visits[7].day(a), "0.86", "4.0", "17", "20"))),
        problems=(
            Problem(Z85_118, "2024-08", "Squamous cell lung cancer in the right lower lobe, "
                                        "found on a CT for weight loss; biopsy 13 August "
                                        "2024; right lower lobe removed 10 September 2024, "
                                        "margins and lymph nodes clear, stage IIB; four "
                                        "rounds of chemotherapy, November 2024 to January "
                                        "2025. Chest CT yearly from 2026.", at=4),
            Problem(Z90_2, "2024-09", "Right lower lobe removed 10 September 2024.", at=3),
            Problem(J44_9, "2015", "COPD, moderate; short of breath on stairs."),
            Problem(H91_93, "2025-01", "Mild high-pitch hearing loss in both ears after "
                                       "cisplatin; hearing aids.", at=4),
            Problem(M81_0, "2022", "Osteoporosis; alendronate since 2022 with calcium and "
                                   "vitamin D."),
            Problem(Z87_891, "2024-08", "Smoked a pack a day for about 50 years; stopped on "
                                        "14 August 2024, at diagnosis.", at=2)),
        medications=(
            ListMedication(UMECLIDINIUM_VILANTEROL, "1 inhalation by mouth once daily",
                           D(2021, 2, 1), DR_GREENE, "COPD."),
            ListMedication(ALBUTEROL_HFA, "2 puffs by mouth every 4 to 6 hours as needed for "
                           "shortness of breath", D(2015, 3, 1), DR_GREENE, "COPD."),
            ListMedication(ALENDRONATE_70, "70 mg (1 tablet) by mouth once weekly with a full "
                           "glass of water, 30 minutes before breakfast", D(2022, 5, 1),
                           DR_GREENE, "Osteoporosis."),
            ListMedication(CALCIUM_D, "1 tablet by mouth twice daily with food",
                           D(2022, 5, 1), DR_GREENE, "Osteoporosis."),
            ListMedication(NICOTINE_PATCH_14, "1 patch on the skin once daily",
                           D(2024, 8, 27), DR_GREENE, "To stay stopped smoking.",
                           ended=D(2025, 2, 19),
                           stop_reason="not smoking since 14 August 2024; no longer needed."),
            ListMedication(ONDANSETRON_8, "8 mg (1 tablet) by mouth every 8 hours as needed "
                           "for nausea on chemotherapy days", D(2024, 10, 23), ONCOLOGY,
                           "Nausea with chemotherapy.", ended=D(2025, 2, 19),
                           stop_reason="chemotherapy completed.")),
        booking=(59, "Lung cancer survivorship and COPD follow-up"),
        smoking=EX_SMOKER)
    scans = (
        _outside_ct(1, D(2024, 8, 6), False, "Unexplained weight loss in a heavy smoker",
                    "A large solid mass in the right lower lobe, at the back, against the "
                    "chest wall. A tiny, hardened (calcified) nodule in the right upper lobe. "
                    "No fluid around the lungs.",
                    "Solid mass in the right lower lobe, suspicious for lung cancer; tissue "
                    "diagnosis recommended. Tiny calcified nodule in the right upper lobe, "
                    "most likely an old scar."),
        _follow_up_ct(4, CT_CHEST, D(2025, 3, 11),
                      "Lung cancer: 6 months after removal of the right lower lobe",
                      "Expected changes after removal of the right lower lobe. The tiny "
                      "calcified nodule in the right upper lobe is unchanged. No new nodule or "
                      "mass. No enlarged lymph nodes.",
                      "Expected changes after surgery. No sign of recurrence."),
        _follow_up_ct(5, CT_CHEST, D(2025, 9, 23),
                      "Lung cancer: 1 year after surgery",
                      "Expected changes after removal of the right lower lobe, unchanged. The "
                      "tiny calcified nodule in the right upper lobe is unchanged. No new "
                      "nodule or mass.",
                      "No sign of recurrence; unchanged."),
        _follow_up_ct(6, CT_CHEST, D(2026, 3, 17),
                      "Lung cancer: 18 months after surgery",
                      "Expected changes after removal of the right lower lobe, unchanged. The "
                      "tiny calcified nodule in the right upper lobe is unchanged. No new "
                      "nodule or mass.",
                      "No sign of recurrence; unchanged."),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(SULFAMETHOXAZOLE, "allergy", "low", RASH, "moderate",
                 "An itchy rash over the trunk a week into a course for a urine infection.",
                 D(2009, 4, 1), "Avoid sulfa antibiotics."),),
        (Relative(BROTHER, "male", J44_9, 60, True, "COPD; died at 72. Smoker.",
                  contributed_to_death=True),
         Relative(MOTHER, "female", M81_0, 70, True, "Osteoporosis, hip fracture at 80; died "
                                                     "at 86."),
         Relative(FATHER, "male", I21_9, 64, True, "Heart attack; died at 64.",
                  contributed_to_death=True)),
        (Surgery(_text("Lobectomy of the right lower lobe of the lung"), "2024-09-10",
                 _text("Right lower lobe of the lung"),
                 f"At {HOSPITAL_NAME}; squamous cell carcinoma, margins and lymph nodes clear, "
                 "stage IIB."),
         Surgery(_text("Bronchoscopy with biopsy"), "2024-08-13", _text("Right lower lobe "
                                                                         "of the lung"),
                 f"At {HOSPITAL_NAME}."),
         Surgery(sct("38102005", "Cholecystectomy"), "1994", GALLBLADDER, "Gallstones.")),
        NON_DRINKER)


# ----------------------------------------------------------------- 38 Desmond Brannigan, 68
def _desmond(a: dt.date) -> ChartPatient:
    """Lung adenocarcinoma found in February 2026 after a COPD flare's chest X-ray (case
    ``lung-0610``): a nodule at the top of the right lung, stage IA; lungs too weak for
    surgery, so five sessions of focused radiation in March 2026. The treated spot has shrunk to
    a scar; a very small nodule on the left is unchanged on two later scans. Severe COPD,
    coronary artery disease, still smoking a little."""
    n = 38
    visits = (
        Visit(D(2024, 10, 8), "COPD and heart follow-up",
              "Short of breath walking half a block; uses albuterol most days. Two inhalers "
              "every day. No chest pain since his stent in 2019. Smokes about 15 cigarettes a "
              "day, over 50 pack-years. Tried to stop twice.",
              "Blood pressure 134/80. Oxygen saturation 92% on room air. Barrel chest, quiet "
              "breath sounds, wheezes. Regular heart rhythm. Spirometry in the office after "
              "albuterol.",
              "COPD, severe. Coronary artery disease, stable. Nicotine dependence. Meets the "
              "USPSTF criteria for yearly lung cancer screening.",
              "Same inhalers and heart medicines. Advised to stop smoking; he will think about "
              "varenicline. Offered a low-dose CT for lung cancer screening; he will decide "
              "at the next visit. Lipid panel and metabolic panel after the visit. Revisit in "
              "6 months.",
              "Use the albuterol before walks.",
              (J44_9, I25_10, F17_210), ("134/80", 78, "164", "98.2", 20), revisit_months=6),
        Visit(D(2025, 4, 15), "Ready to stop smoking",
              "Wants to stop smoking before his grandson is born in the summer. Still about 10 "
              "cigarettes a day. No flare this winter. Declines the screening CT for now.",
              "Blood pressure 130/78. Oxygen saturation 92% on room air. Wheezes as before.",
              "Nicotine dependence, ready to stop. COPD, severe, stable. Coronary artery "
              "disease.",
              "Varenicline, starting at 0.5 mg and rising to 1 mg twice daily over a week; "
              "quit date 22 April. The state quit line. Revisit in 5 months.",
              "Stop smoking on 22 April. Take varenicline after food with a full glass of "
              "water.",
              (F17_210, J44_9, I25_10), ("130/78", 76, "165", "98.3", 20)),
        Visit(D(2025, 9, 24), "Smoking and COPD follow-up",
              "Stopped varenicline after 10 weeks: vivid dreams and poor sleep. Smoked nothing "
              "for 6 weeks, then started again; now about 5 cigarettes a day. Wants another "
              "try.",
              "Blood pressure 132/80. Oxygen saturation 92% on room air. Wheezes as before.",
              "Nicotine dependence, cut down. Varenicline stopped for vivid dreams. COPD, "
              "severe. Coronary artery disease.",
              "Nicotine patch 14 mg daily. Lipid panel after the visit. Revisit in 4 months.",
              "Put on a new patch each morning; take it off at night if it gives you dreams.",
              (F17_210, J44_9, I25_10), ("132/80", 76, "166", "98.2", 20)),
        Visit(D(2026, 1, 20), "COPD flare",
              "Five days of more cough, green sputum and more breathless. Seen at urgent care "
              "on 18 January: prednisone 40 mg daily for 5 days and doxycycline, both nearly "
              "finished. Better, not back to usual. Smoking 3 or 4 a day.",
              "Blood pressure 136/82. Oxygen saturation 91% on room air. Wheezes in both "
              "lungs, no crackles.",
              "COPD flare, improving on treatment. Severe COPD. Nicotine dependence.",
              "Finish the courses. Chest X-ray. Revisit in 4 weeks, sooner if worse.",
              "Go to urgent care if you can't speak in full sentences or your lips turn blue.",
              (J44_1, F17_210), ("136/82", 90, "162", "98.6", 22)),
        Visit(D(2026, 2, 25), "New lung cancer",
              "Outside records reviewed: CT of the chest on 10 February, then a needle biopsy "
              f"of the right upper lobe nodule on 16 February at {HOSPITAL_NAME}: "
              "adenocarcinoma. PET scan: no spread. Stage IA. His breathing tests are too poor "
              "for surgery; the radiation oncologist plans five sessions of focused radiation "
              "(stereotactic body radiation therapy) from 2 March. Flare over. Smoking 3 or 4 "
              "a day; wants to stop for good.",
              "Blood pressure 132/80. Oxygen saturation 92% on room air. Wheezes as before.",
              "Lung adenocarcinoma in the right upper lobe, stage IA, not fit for surgery; "
              "radiation planned. A very small nodule in the left lung to be watched. Severe "
              "COPD. Nicotine dependence.",
              "Patch continues. Blood count and metabolic panel after the visit. Revisit after "
              "radiation.",
              "Stopping smoking helps the radiation work and your breathing.",
              (C34_11, R91_8, J44_9, F17_210), ("132/80", 80, "161", "98.3", 20)),
        Visit(D(2026, 5, 20), "After radiation",
              "Five sessions of radiation from 2 to 10 March. Tired for two weeks after, now "
              "back to his usual. Dry cough a little worse in April, now settling. Smoking 2 or "
              "3 a day with the patch.",
              "Blood pressure 130/78. Oxygen saturation 92% on room air. Wheezes as before.",
              "Lung adenocarcinoma, stage IA, after radiation. Severe COPD. Coronary artery "
              "disease. Nicotine dependence.",
              "Chest CT in June, 3 months after radiation. Lipid panel after the visit. Revisit "
              "after the CT.",
              "Tell us if the cough gets worse or you cough blood.",
              (Z85_118, Z92_3, J44_9, I25_10), ("130/78", 78, "160", "98.2", 20)),
        Visit(D(2026, 9, 16), "Lung cancer and COPD follow-up",
              "Chest CT on 9 June: the treated spot is smaller and scarring, and the small "
              "left nodule unchanged. Breathing as usual. Smoking 2 cigarettes some days; "
              "chose a quit date of 1 October.",
              "Blood pressure 128/78. Oxygen saturation 92% on room air. Spirometry in the "
              "office after albuterol.",
              "Lung adenocarcinoma, stage IA, treated with radiation; no sign of it growing. A "
              "very small left lung nodule, unchanged. Severe COPD. Coronary artery disease. "
              "Nicotine dependence, nearly stopped.",
              "Chest CT at the start of December, 9 months after radiation. Patch continues. "
              "Metabolic panel after the visit. Revisit in 4 months.",
              "Your quit date is 1 October. Call the quit line if you slip.",
              (Z85_118, Z92_3, R91_8, J44_9, F17_210), ("128/78", 76, "161", "98.2", 20)),
    )
    chart = CohortPatient(
        cohort._person(n, "Desmond", "Brannigan", BORN[n], "male", 2, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired electrician", "Construction",
                       "Brenwick Electrical Contractors"),
        Decimal("70"), visits,
        (Lab(0, 0, SPIROMETRY, POC, "COPD review", _spirometry("45", "38")),
         Lab(0, 0, "24331-1", AFTER, "Coronary artery disease on atorvastatin",
             cohort._lipids("152", "42", "78", "160")),
         Lab(0, 0, "24321-2", AFTER, "Coronary artery disease",
             _bmp(n, visits[0].day(a), "96", "17", "1.04", "4.4")),
         Lab(2, 2, "24331-1", AFTER, "Coronary artery disease on atorvastatin",
             cohort._lipids("148", "44", "74", "150")),
         Lab(4, 4, "58410-2", AFTER, "Before radiation",
             _cbc("9.1", "4.9", "15.6", "47", "92", "276")),
         Lab(4, 4, "24321-2", AFTER, "Before radiation",
             _bmp(n, visits[4].day(a), "104", "18", "1.06", "4.3")),
         Lab(5, 5, "24331-1", AFTER, "Coronary artery disease on atorvastatin",
             cohort._lipids("150", "43", "76", "156")),
         Lab(6, 6, SPIROMETRY, POC, "COPD review after radiation", _spirometry("44", "36")),
         Lab(6, 6, "24321-2", AFTER, "Coronary artery disease",
             _bmp(n, visits[6].day(a), "98", "18", "1.08", "4.4"))),
        problems=(
            Problem(Z85_118, "2026-02", "Lung adenocarcinoma at the top of the right lung, "
                                        "found on a chest X-ray during a COPD flare; biopsy "
                                        "16 February 2026, stage IA. Not fit for surgery: "
                                        "five sessions of focused radiation, 2 to 10 March "
                                        "2026. The treated spot is shrinking to a scar.",
                    at=5),
            Problem(Z92_3, "2026-03", "Stereotactic body radiation therapy to the right upper "
                                      "lobe, five sessions, March 2026.", at=5),
            Problem(R91_8, "2026-02", "A very small nodule in the left lung, seen on the CT "
                                      "of February 2026; unchanged in June. Watched with the "
                                      "follow-up CTs.", at=4),
            Problem(J44_9, "2012", "COPD, severe; short of breath walking half a block."),
            Problem(I25_10, "2019", "Coronary artery disease; a stent in 2019. No chest pain "
                                    "since."),
            Problem(F17_210, "1974", "Smoking since 16, over 50 pack-years; down to a few "
                                     "cigarettes a day, with a nicotine patch.")),
        medications=(
            ListMedication(BUDESONIDE_FORMOTEROL, "2 puffs by mouth twice daily; rinse the "
                           "mouth after", D(2018, 1, 1), DR_GREENE, "Severe COPD."),
            ListMedication(TIOTROPIUM_SPRAY, "2 puffs by mouth once daily", D(2018, 1, 1),
                           DR_GREENE, "Severe COPD."),
            ListMedication(ALBUTEROL_HFA, "2 puffs by mouth every 4 to 6 hours as needed for "
                           "shortness of breath", D(2012, 6, 1), DR_GREENE, "COPD."),
            ListMedication(ASPIRIN_81, "81 mg (1 tablet) by mouth once daily", D(2019, 8, 1),
                           "Cardiology, " + HOSPITAL_NAME, "Coronary artery stent."),
            ListMedication(ATORVASTATIN_40, "40 mg (1 tablet) by mouth once daily",
                           D(2019, 8, 1), "Cardiology, " + HOSPITAL_NAME,
                           "Coronary artery disease."),
            ListMedication(METOPROLOL_ER_50, "50 mg (1 tablet) by mouth once daily",
                           D(2019, 8, 1), "Cardiology, " + HOSPITAL_NAME,
                           "Coronary artery disease."),
            ListMedication(VARENICLINE_1, "0.5 mg daily for 3 days, then 0.5 mg twice daily "
                           "for 4 days, then 1 mg twice daily", D(2025, 4, 15), DR_GREENE,
                           "To stop smoking.", ended=D(2025, 9, 24),
                           stop_reason="vivid dreams and poor sleep after 10 weeks."),
            ListMedication(NICOTINE_PATCH_14, "1 patch on the skin once daily",
                           D(2025, 9, 24), DR_GREENE, "To stop smoking.")),
        booking=(73, "Lung cancer, COPD and smoking follow-up"),
        smoking=LIGHT_SMOKER)
    scans = (
        Scan(3, CHEST_XR, (D(2026, 1, 21), T(9, 0)), dt.timedelta(hours=3),
             "COPD flare; a long-term smoker",
             ("Technique: chest X-ray, front and side views.",
              "Findings: overinflated lungs. A small rounded shadow at the top "
              "of the right lung, at the back. No pneumonia. No fluid around the lungs. Normal "
              "heart size."),
             "Possible nodule at the top of the right lung. CT of the chest recommended."),
        _outside_ct(3, D(2026, 2, 10), False, "Possible nodule on the chest X-ray",
                    "A small solid nodule at the top of the right lung, at the back. A very "
                    "small nodule on the left side. No enlarged lymph nodes.",
                    "Solid nodule at the top of the right lung, suspicious for lung cancer; "
                    "tissue diagnosis recommended. Very small nodule on the left, to be "
                    "watched."),
        _follow_up_ct(5, CT_CHEST, D(2026, 6, 9),
                      "Lung cancer: 3 months after focused radiation",
                      "The treated nodule at the top of the right lung is smaller, with a band "
                      "of scarring around it, as expected after radiation. The very small "
                      "nodule on the left side is unchanged. No new nodule.",
                      "Expected changes after radiation. Left nodule unchanged."),
        _follow_up_ct(6, CT_CHEST, D(2026, 12, 1),
                      "Lung cancer: 9 months after focused radiation",
                      "At the top of the right lung, the treated spot is now a thin scar. The "
                      "very small nodule on the left side is unchanged. No new nodule.",
                      "Expected scarring after radiation; no sign of recurrence. Left nodule "
                      "unchanged on two later scans."),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(AMOXICILLIN, "allergy", "low", RASH, "mild",
                 "A blotchy rash on the arms after a course for a tooth abscess.",
                 D(2003, 9, 1), "Avoid penicillins."),),
        (Relative(FATHER, "male", I21_9, 58, True, "Heart attack; died at 58.",
                  contributed_to_death=True),
         Relative(BROTHER, "male", J44_9, 62, False, "COPD; living, 71.")),
        (Surgery(_text("Coronary artery stent placement"), "2019-07",
                 _text("Right coronary artery"), f"At {HOSPITAL_NAME}, after chest pain."),
         Surgery(_text("CT-guided needle biopsy of the right lung"), "2026-02-16",
                 _text("Right upper lobe of the lung"), f"At {HOSPITAL_NAME}."),
         Surgery(sct("44558001", "Repair of inguinal hernia"), "2008",
                 sct("85119005", "Right inguinal region"), "Right side.")),
        OCCASIONAL_DRINKER)


# ----------------------------------------------------------------- 39 Anita Deshpande, 62
def _anita(a: dt.date) -> ChartPatient:
    """Lung adenocarcinoma with an EGFR change in a woman who never smoked, found in October
    2026 after seven weeks of cough (case ``lung-0905``): a nodule in the right lower lobe,
    the lobe removed on 4 November 2026, one lymph node inside the lung positive, stage IIB;
    chemotherapy planned from 16 December, then osimertinib. Type 2 diabetes, high blood
    pressure, low mood after the diagnosis."""
    n = 39
    visits = (
        Visit(D(2023, 6, 14), "Diabetes and blood pressure",
              "Takes metformin twice daily. Ankles swell by evening on amlodipine. Walks after "
              "dinner. Never smoked.",
              "Blood pressure 136/84. Mild ankle swelling. Feet: normal sensation and pulses.",
              "Type 2 diabetes. Hypertension; ankle swelling from amlodipine.",
              "Amlodipine changed to lisinopril 10 mg. HbA1c, lipid panel and metabolic panel "
              "after the visit. Revisit in 6 months.",
              "Stop amlodipine; start lisinopril 10 mg tomorrow morning.",
              (E11_9, I10), ("136/84", 76, "158", "98.3", 14), revisit_months=6),
        Visit(D(2024, 1, 17), "Diabetes follow-up",
              "No more ankle swelling. Home readings in the 120s over 70s. Diet a little "
              "looser over the holidays.",
              "Blood pressure 126/78. Feet normal.",
              "Type 2 diabetes. Hypertension controlled. LDL above goal for a person with "
              "diabetes.",
              "Atorvastatin 20 mg. HbA1c and metabolic panel after the visit. Revisit in 6 "
              "months.",
              "Take atorvastatin in the evening.",
              (E11_9, I10, E78_5), ("126/78", 74, "160", "98.2", 14), revisit_months=6),
        Visit(D(2024, 7, 16), "Diabetes follow-up",
              "Takes all three medicines. No muscle aches on atorvastatin. Walking 30 minutes "
              "most days.",
              "Blood pressure 124/76. Feet normal.",
              "Type 2 diabetes. Hypertension controlled. Hyperlipidemia on atorvastatin.",
              "HbA1c and lipid panel after the visit. Eye exam due. Revisit in 10 months.",
              "Book your eye exam.",
              (E11_9, I10, E78_5), ("124/76", 72, "156", "98.2", 14)),
        Visit(D(2025, 5, 21), "Yearly physical and diabetes",
              "Feels well. Eye exam in August: no retinopathy. Works full time.",
              "Blood pressure 126/78. Feet normal. Lungs clear.",
              "Type 2 diabetes. Hypertension. Hyperlipidemia.",
              "HbA1c and comprehensive metabolic panel after the visit. Revisit in a year.",
              "Same medicines.",
              (E11_9, I10, E78_5), ("126/78", 72, "155", "98.3", 14), revisit_months=12),
        Visit(D(2026, 9, 9), "Cough for seven weeks",
              "A dry cough for seven weeks, no cold before it. Slight ache in the right back "
              "when she coughs. No fever, no weight loss. Never smoked; no one smokes at home.",
              "Blood pressure 128/80. Oxygen saturation 97% on room air. Lungs clear.",
              "Cough for seven weeks, no clear cause: needs a chest X-ray.",
              "Chest X-ray. If it shows anything, CT of the chest with contrast at "
              f"{HOSPITAL_NAME}. Revisit after the results.",
              "Tell us if you cough blood or get short of breath.",
              (R05_2, E11_9, I10), ("128/80", 76, "154", "98.4", 16)),
        Visit(D(2026, 10, 16), "New lung cancer",
              "Outside records reviewed: CT of the chest on 6 October, then a CT-guided needle "
              f"biopsy on 9 October at {HOSPITAL_NAME}: adenocarcinoma, with an EGFR change "
              "(exon 19 deletion) on the tissue. PET scan: no spread. The thoracic surgeon "
              "plans to remove the right lower lobe on 4 November. Can't sleep; keeps asking "
              "how she got it without ever smoking.",
              "Blood pressure 138/86. Oxygen saturation 97% on room air. PHQ-9 score 9. "
              "Tearful; no thoughts of self-harm.",
              "Lung adenocarcinoma in the right lower lobe, EGFR change, in a woman who never "
              "smoked; surgery planned. Type 2 diabetes. Hypertension above goal (stress). "
              "Adjustment disorder with anxiety and low mood.",
              "HbA1c and metabolic panel after the visit, for the surgeon. Referral to the "
              "cancer center's counselor. Revisit after surgery.",
              "Many people who never smoked get lung cancer; nothing you did caused it. "
              "Call us or 988 if you feel hopeless.",
              (C34_31, E11_9, I10, F43_23), ("138/86", 84, "152", "98.3", 16)),
        Visit(D(2026, 11, 9), "After lung surgery",
              "Right lower lobe removed on 4 November; home on 7 November. Pathology: "
              "adenocarcinoma, margins clear; one lymph node inside the lung has cancer, so "
              "stage IIB. The oncology team plans four rounds of chemotherapy every 3 weeks "
              "from 16 December, then osimertinib daily for 3 years, and blood counts before "
              "each round. Sore at the incisions; walking the corridor at home. Low mood, "
              "waking at 3 every night.",
              "Blood pressure 130/82. Oxygen saturation 95% on room air. Incisions healing, no "
              "redness. PHQ-9 score 12.",
              "Lung adenocarcinoma, stage IIB, EGFR change, removed; chemotherapy next "
              "(oncology). Type 2 diabetes: sugars may rise with the steroid given with "
              "chemotherapy. Adjustment disorder, worse.",
              "Oncology leads the cancer care; we follow her diabetes, blood pressure and mood. "
              "Sertraline 50 mg daily; counselor continues. Home glucose checks on "
              "chemotherapy days. Blood count and metabolic panel after the visit. Revisit in "
              "3 months, sooner if needed.",
              "Take sertraline 50 mg every morning. Call the oncology team for a fever of "
              "100.4 F or higher.",
              (C34_31, C77_1, E11_9, F43_23), ("130/82", 86, "149", "98.6", 16)),
    )
    chart = CohortPatient(
        cohort._person(n, "Anita", "Deshpande", BORN[n], "female", 1, "M", demo.ASIAN,
                       demo.NOT_HISPANIC, "Accountant", "Finance and insurance",
                       "Brenwick Credit Union"),
        Decimal("62"), visits,
        (Lab(0, 0, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.2")),
         Lab(0, 0, "24331-1", AFTER, "Type 2 diabetes",
             cohort._lipids("214", "48", "136", "150")),
         Lab(0, 0, "24321-2", AFTER, "Starting lisinopril",
             _bmp(n, visits[0].day(a), "138", "14", "0.70", "4.2")),
         Lab(1, 1, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.0")),
         Lab(1, 1, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(n, visits[1].day(a), "132", "15", "0.72", "4.4")),
         Lab(2, 2, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.8")),
         Lab(2, 2, "24331-1", AFTER, "Hyperlipidemia on atorvastatin",
             cohort._lipids("162", "50", "88", "122")),
         Lab(3, 3, "4548-4", AFTER, "Type 2 diabetes", _hba1c("6.9")),
         Lab(3, 3, "24323-8", AFTER, "Yearly physical",
             _cmp(n, visits[3].day(a), "0.74", "4.3", "24", "22")),
         Lab(5, 5, "4548-4", AFTER, "Before lung surgery", _hba1c("7.1")),
         Lab(5, 5, "24321-2", AFTER, "Before lung surgery",
             _bmp(n, visits[5].day(a), "142", "14", "0.73", "4.3")),
         Lab(6, 6, "58410-2", AFTER, "After lung surgery, before chemotherapy",
             _cbc("9.6", "4.0", "11.8", "36", "90", "388")),
         Lab(6, 6, "24321-2", AFTER, "After lung surgery",
             _bmp(n, visits[6].day(a), "156", "16", "0.76", "4.2"))),
        problems=(
            Problem(C34_31, "2026-10", "Lung adenocarcinoma in the right lower lobe, EGFR exon "
                                       "19 deletion, never smoked; biopsy 9 October 2026; "
                                       "right lower lobe removed 4 November 2026, margins "
                                       "clear, one lymph node inside the lung positive, "
                                       "stage IIB. Chemotherapy from 16 December, then "
                                       "osimertinib (oncology).", at=5),
            Problem(C77_1, "2026-11", "One lymph node inside the right lung with cancer, "
                                      "found at surgery.", at=6),
            Problem(E11_9, "2019", "Type 2 diabetes on metformin."),
            Problem(I10, "2020", "High blood pressure; lisinopril since June 2023 (ankle "
                                 "swelling on amlodipine)."),
            Problem(F43_23, "2026-10", "Anxiety and low mood since the lung cancer diagnosis; "
                                       "counselor, sertraline from November 2026.", at=5)),
        medications=(
            ListMedication(METFORMIN_500, "500 mg (1 tablet) by mouth twice daily with meals",
                           D(2019, 4, 1), DR_GREENE, "Type 2 diabetes."),
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily",
                           D(2020, 9, 1), DR_GREENE, "High blood pressure.",
                           ended=D(2023, 6, 14),
                           stop_reason="ankle swelling; changed to lisinopril."),
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2023, 6, 14), DR_GREENE, "High blood pressure and diabetes."),
            ListMedication(ATORVASTATIN_20, "20 mg (1 tablet) by mouth once daily in the "
                           "evening", D(2024, 1, 17), DR_GREENE,
                           "Hyperlipidemia with diabetes."),
            ListMedication(SERTRALINE_50, "50 mg (1 tablet) by mouth once daily",
                           D(2026, 11, 9), DR_GREENE, "Anxiety and low mood since the "
                           "diagnosis.")),
        booking=(88, "Diabetes, blood pressure and mood during chemotherapy"),
        smoking=NEVER_SMOKED)
    scans = (
        Scan(4, CHEST_XR, (D(2026, 9, 10), T(9, 0)), dt.timedelta(hours=3),
             "Cough for seven weeks",
             ("Technique: chest X-ray, front and side views.",
              "Findings: a rounded shadow in the right lower lung, at the back. No pneumonia. "
              "No fluid around the lungs. Normal heart size."),
             "Rounded shadow in the right lower lung. CT of the chest recommended."),
        _outside_ct(4, D(2026, 10, 6), True, "Rounded shadow on the chest X-ray",
                    "A solid nodule at the back of the right lung, beside the spine. No other "
                    "nodule. No enlarged lymph nodes. No fluid around the lungs.",
                    "Solid nodule in the right lower lobe, suspicious for lung cancer. Tissue "
                    "diagnosis recommended."),
    )
    return ChartPatient(
        chart, scans,
        (Allergy(CLARITHROMYCIN, "intolerance", "low", NAUSEA, "moderate",
                 "Nausea and vomiting on the second day of a course for bronchitis.",
                 D(2012, 2, 1), "Prefers doxycycline."),),
        (Relative(MOTHER, "female", E11_9, 50, False, "Type 2 diabetes; living, 85."),
         Relative(FATHER, "male", I10, 45, True, "High blood pressure; died at 79 of a "
                                                 "stroke.")),
        (Surgery(_text("Lobectomy of the right lower lobe of the lung"), "2026-11-04",
                 _text("Right lower lobe of the lung"),
                 f"At {HOSPITAL_NAME}; adenocarcinoma, margins clear, one lymph node inside "
                 "the lung positive, stage IIB."),
         Surgery(_text("CT-guided needle biopsy of the right lung"), "2026-10-09",
                 _text("Right lower lobe of the lung"), f"At {HOSPITAL_NAME}."),
         Surgery(sct("11466000", "Cesarean section"), "1996", UTERUS, "Her son's birth.")),
        NON_DRINKER)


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
    ``breast_stroke.py``); returns the records written."""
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
    """Every imaging report, text only (the outside CTs' images are ``cases.py``'s studies)."""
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
            results=narratives(p.scans, s), conclusion=s.impression))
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


async def load_lung(engine: AsyncEngine, now: dt.datetime | None = None,
                    anchor: dt.date | None = None) -> int:
    """Writes what is missing as of ``now`` (the clock when None); returns how many records it
    wrote."""
    now = now or dt.datetime.now(dt.UTC)
    anchor = anchor or cohort.demo_day()
    store, written = SeedFhirStore(), 0
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-lung', true)"),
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
    return written


def run(engine: Engine, now: dt.datetime | None = None) -> int:
    """The registration (synchronous, the demo layer's helpers), then ``load_lung``."""
    with Session(engine) as db, db.begin():
        _register(db)
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_lung(async_engine, now)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
