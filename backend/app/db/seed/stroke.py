"""The stroke patients for the #635 demo (Anand's plan, ~/shri-notes/stroke-seed-plan.md): a
chart with a hemorrhage history and a stroke history, for the doctor-patient walkthrough (the
stroke CT analysis W7, the flowsheet W8 and the visit workspace W17). This first part is Gerald
Whitaker (n 20), Leonard Haskins (n 21) and Lorraine Harrington (n 22).

**All clinical content here is synthetic demo data** (D12, D112; Anand, 14 Dec): a story that
fits its codes, medicines, results and notes, written from public sources only (NINDS, CDC,
VA/DoD, FDA labels; D127), never AHA/ASA, and not clinical advice or a clinician's review.

- **Gerald Whitaker, 73:** hypertension and high cholesterol since 2015. A small left corona radiata
  (lacunar) infarct in March 2019, worked up from the clinic (head CT the same day, brain MRI two
  days later: a 15 mm infarct in the left centrum semiovale, at the top of the corona radiata, as on
  the MRI of his case ``gerald-mr-1``) and treated with aspirin and a higher atorvastatin dose. In
  August 2022, a hypertensive left putaminal (deep) intracerebral hemorrhage: he came to the clinic
  with sudden right-sided weakness, slurred speech and a blood pressure of 212/118; the demo doctor
  called 911 and ordered a head CT and CT angiography for his arrival at the emergency department of
  the outside hospital, which did both. Aspirin stopped for good; amlodipine raised and lisinopril
  added; right-sided weakness and slurred speech after it, with rehabilitation. A follow-up brain
  MRI in February 2024; stable since, with a cane.
- **Visits** go through the history's own helpers (``cohort._patient``, as demo data pack 2),
  by the demo doctor at the main office; the hospital stays are outside records, summarized in
  the post-discharge note ("Outside records reviewed"). **Imaging** is text only unless the
  private image folder's manifest has an image for the report (D131, ``seed/images.py``): the
  August 2022 head CT is the one meant to carry an illustrative slice, named by its
  ``studyDate`` so that the March 2019 head CT never shows it. Gerald's 14 March 2019 brain MRI
  and Leonard's outside brain MRI of 15 May 2023 (the hospital's, the day after his stroke)
  are the reports of their DICOM cases (``cases.py``). **Labs** as pack 2's, drawn
  after the visit that ordered them and never quoted by that visit's note.

As shri_migrator, in the demo clinic, as the demo doctor, after ``cohort``. Fixed IDs: the demo
layer's patient and past-visit kinds (n 20, its visits 201 to 209), pack 2's order, report,
acknowledgement and future-booking kinds (orders and reports 2001 onward for the labs and 2101
onward for the imaging; a report added later takes the next number after all the others,
``Scan.appended``, so none moves), and a fourth result organization (the outside hospital).
No new kind. A patient whose first past booking exists is skipped, so a second run changes nothing.

**Today** (Vimal's list on #85, 29 Dec): each has a follow-up visit with the demo doctor on the
demo day (``TODAY``; ``demo.TODAYS_VISITS`` books it, Lorraine first, and ``load_demo`` registers
these patients first through ``_register``), and each chart has a "no known allergies"
statement (``NO_KNOWN_ALLERGY``), written once. Gerald's visit is a separate booking from his
overnight stay (``stroke_stay``), which keeps no appointment and is still found as his only visit
without one; the stay blocks no schedule time, so the booking clashes with nothing.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import Sequence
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
from app.db.seed import cohort, demo, results, starter, stroke_stay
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
    DOCTOR,
    DOCTOR_USER,
    DR_GREENE,
    EX_SMOKER,
    _as_user,
    _exists,
    icd,
    rx,
)
from app.db.seed.images import ManifestMismatch, SeedFiles, SeedImage, manifest, seed_files
from app.db.seed.reports import SeedFhirStore
from app.db.seed.results import RADIOLOGY, RESULT_ORG
from app.db.seed.starter import sid
from app.modules.files.storage import store_generated

M = MAPPERS
D, T = dt.date, dt.time
#: The outside hospital whose emergency department did the August 2022 CT and CT angiography.
HOSPITAL = sid(RESULT_ORG, 4)
HOSPITAL_NAME = "Halvern Regional Medical Center"
#: The first order and report numbers of the labs and of the imaging (``COHORT_ORDER`` and
#: ``COHORT_REPORT``; pack 2's own are 1 to about 60). A later patient is appended after these.
LAB_FIRST, SCAN_FIRST = 2001, 2101

# --------------------------------------------------------------------------------------- codes
I10 = icd("I10", "Essential (primary) hypertension")
E78_5 = icd("E78.5", "Hyperlipidemia, unspecified")
R29_810 = icd("R29.810", "Facial weakness")
I63_81 = icd("I63.81", "Other cerebral infarction due to occlusion or stenosis of small artery")
Z86_73 = icd("Z86.73", "Personal history of transient ischemic attack (TIA), and cerebral "
                       "infarction without residual deficits")
I16_1 = icd("I16.1", "Hypertensive emergency")
R47_81 = icd("R47.81", "Slurred speech")
I61_0 = icd("I61.0", "Nontraumatic intracerebral hemorrhage in hemisphere, subcortical")
I61_1 = icd("I61.1", "Nontraumatic intracerebral hemorrhage in hemisphere, cortical")
I69_151 = icd("I69.151", "Hemiplegia and hemiparesis following nontraumatic intracerebral "
                         "hemorrhage affecting right dominant side")
I69_122 = icd("I69.122", "Dysarthria following nontraumatic intracerebral hemorrhage")
I48_91 = icd("I48.91", "Unspecified atrial fibrillation")
Z79_01 = icd("Z79.01", "Long term (current) use of anticoagulants")
Z91_81 = icd("Z91.81", "History of falling")
I63_411 = icd("I63.411", "Cerebral infarction due to embolism of right middle cerebral artery")
I69_354 = icd("I69.354", "Hemiplegia and hemiparesis following cerebral infarction affecting "
                         "left non-dominant side")
R79_1 = icd("R79.1", "Abnormal coagulation profile")
R51_9 = icd("R51.9", "Headache, unspecified")
W19 = icd("W19.XXXA", "Unspecified fall, initial encounter")
S06_5X0D = icd("S06.5X0D", "Traumatic subdural hemorrhage without loss of consciousness, "
                           "subsequent encounter")
D68_32 = icd("D68.32", "Hemorrhagic disorder due to extrinsic circulating anticoagulants")
T45_515D = icd("T45.515D", "Adverse effect of anticoagulants, subsequent encounter")
I69_114 = icd("I69.114", "Frontal lobe and executive function deficit following nontraumatic "
                         "intracerebral hemorrhage")
I69_134 = icd("I69.134", "Monoplegia of upper limb following nontraumatic intracerebral "
                         "hemorrhage affecting left non-dominant side")
F32_A = icd("F32.A", "Depression, unspecified")
F17_210 = icd("F17.210", "Nicotine dependence, cigarettes, uncomplicated")
Z87_891 = icd("Z87.891", "Personal history of nicotine dependence")
#: RxNorm SCD products (RxNorm 2 Nov 2026), with their ingredients for the history search.
AMLODIPINE_5 = rx("197361", "amlodipine 5 MG Oral Tablet")                  # ingredient 17767
AMLODIPINE_10 = rx("308135", "amlodipine 10 MG Oral Tablet")                # 17767
LISINOPRIL_20 = rx("314077", "lisinopril 20 MG Oral Tablet")                # 29046
ATORVASTATIN_20 = rx("617310", "atorvastatin 20 MG Oral Tablet")            # 83367
ATORVASTATIN_40 = rx("617311", "atorvastatin 40 MG Oral Tablet")            # 83367
ASPIRIN_81 = rx("308416", "aspirin 81 MG Delayed Release Oral Tablet")      # 1191
WARFARIN_5 = rx("855332", "warfarin sodium 5 MG Oral Tablet")              # 11289
APIXABAN_5 = rx("1364445", "apixaban 5 MG Oral Tablet")                     # 1364430
METOPROLOL_ER_50 = rx("866436", "24 HR metoprolol succinate 50 MG Extended Release Oral "
                                "Tablet")                                   # 6918
LISINOPRIL_10 = rx("314076", "lisinopril 10 MG Oral Tablet")                # 29046
SERTRALINE_50 = rx("312941", "sertraline 50 MG Oral Tablet")                # 36437
VARENICLINE_1 = rx("636676", "varenicline 1 MG Oral Tablet")                # 591622
ACETAMINOPHEN_500 = rx("198440", "acetaminophen 500 MG Oral Tablet")        # 161
CT_HEAD, CTA_HEAD_NECK, MR_BRAIN = "30799-1", "37498-3", "30657-1"
INR = "6301-6"


@dataclass(frozen=True)
class Scan:
    """One imaging study, ordered at visit ``ordered`` (its index) by the demo doctor and done
    on ``done`` by ``performer``, reported ``read_after`` later: the technique and findings as
    narrative results, the impression as the conclusion."""
    ordered: int
    code: str
    done: tuple[dt.date, dt.time]
    read_after: dt.timedelta
    reason: str
    findings: tuple[str, ...]
    impression: str
    performer: uuid.UUID = RADIOLOGY
    #: Added after the first reports were numbered: it takes the next report number after
    #: every patient's original scans (``scan_ids``), so no earlier report's ID moves.
    appended: bool = False

    def performed(self) -> dt.datetime:
        return dt.datetime.combine(self.done[0], self.done[1], tzinfo=CLINIC_ZONE)


def narratives(scans: Sequence[Scan], s: Scan) -> tuple[fs.ResultIn, ...]:
    """``s``'s narrative results in a hospital report's order (``results.report_text``),
    compared with the latest earlier of ``scans`` (the patient's own) of the same part."""
    earlier = results.earlier_study([(x.code, x.performed()) for x in scans], s.code,
                                    s.performed())
    return tuple(fs.ResultIn(results.loinc("18782-3"), text=t) for t in results.report_text(
        s.reason, s.findings, s.impression, earlier, s.performed() + s.read_after))


@dataclass(frozen=True)
class StrokePatient:
    chart: CohortPatient
    scans: tuple[Scan, ...]


BORN = {20: D(1953, 4, 22), 21: D(1946, 11, 5), 22: D(1966, 9, 12)}
FEMALE = {22}


def _bmp(n: int, day: dt.date, glucose: str, bun: str, creatinine: str, potassium: str
         ) -> tuple[tuple[str, str], ...]:
    """A basic metabolic panel whose eGFR is the CKD-EPI 2021 equation (NIDDK) at the age on
    the draw day."""
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", glucose), ("3094-0", bun), ("2160-0", creatinine), ("2951-2", "140"),
            ("2823-3", potassium), ("2075-0", "103"), ("2028-9", "25"), ("17861-6", "9.3"),
            ("98979-8", str(egfr)))


def _inr(inr: str, pt: str) -> tuple[tuple[str, str], ...]:
    """A point-of-care prothrombin time and INR (a fingerstick at the visit)."""
    return (("5902-2", pt), (INR, inr))


def _cbc(wbc: str, rbc: str, hemoglobin: str, hematocrit: str, mcv: str, platelets: str
         ) -> tuple[tuple[str, str], ...]:
    return (("6690-2", wbc), ("789-8", rbc), ("718-7", hemoglobin), ("4544-3", hematocrit),
            ("787-2", mcv), ("777-3", platelets))


def patients(anchor: dt.date | None = None) -> tuple[StrokePatient, ...]:
    """The stroke patients. ``anchor`` (the demo day when None) places the last visit and the
    age its kidney function is computed at."""
    a = anchor or cohort.demo_day()

    # --------------------------------------------------------------- 20 Gerald Whitaker, 73
    visits = (
        Visit(D(2019, 3, 12), "Weakness of the right hand and right side of the face",
              "Since yesterday morning the right hand has been clumsy and the right side of the "
              "face droops; speech is clear. No headache. Taking amlodipine 5 mg and "
              "atorvastatin 20 mg.",
              "Blood pressure 158/92. Mild right lower facial weakness and right hand grip 4/5; "
              "speech normal; heart regular.",
              "New right face and hand weakness for over 24 hours: a small stroke is likely. "
              "Hypertension.",
              "Non-contrast head CT today; brain MRI this week. Aspirin 81 mg daily once the CT "
              "shows no bleeding (the practice will call). Lipid panel, HbA1c after the visit. "
              "Revisit in 1 week.",
              "Call 911 at once for new weakness, numbness, trouble speaking or seeing, or a "
              "sudden severe headache.",
              (R29_810, I10), ("158/92", 78, "196", "98.2", 16)),
        Visit(D(2019, 3, 19), "Stroke follow-up: CT and MRI results",
              "Hand nearly back to normal; face symmetric when smiling. Started aspirin 81 mg "
              "on 12 March after the CT showed no bleeding.",
              "Blood pressure 146/88. Grip equal; no facial weakness. Head CT 12 March: no "
              "bleeding. Brain MRI 14 March: a 15 mm acute infarct in the left corona radiata. "
              "LDL 122 mg/dL, HbA1c 5.6% (12 March).",
              "Small-vessel (lacunar) infarct, left corona radiata, recovered. Hypertension. "
              "High cholesterol.",
              "Continue aspirin 81 mg daily. Increase atorvastatin from 20 to 40 mg. Home blood "
              "pressure log; revisit in 6 months.",
              "Take atorvastatin 40 mg at bedtime. Check your blood pressure at home twice a "
              "week.",
              (I63_81, I10, E78_5), ("146/88", 74, "195", "98.4", 16), revisit_months=6),
        Visit(D(2019, 9, 24), "Six-month stroke and blood pressure follow-up",
              "No new symptoms. Home blood pressures 130s to 140s over 80s.",
              "Blood pressure 138/84. Neurological exam normal.",
              "History of lacunar infarct without residual deficit. Hypertension. High "
              "cholesterol.",
              "Continue aspirin, atorvastatin 40 mg and amlodipine 5 mg. Revisit yearly.",
              "Same medicines.", (Z86_73, I10, E78_5), ("138/84", 72, "193", "98.3", 16),
              revisit_months=12),
        Visit(D(2022, 8, 9), "Sudden right-sided weakness and slurred speech",
              "His wife drove him in: at 08:45 the right arm and leg went weak and his speech "
              "became slurred. Mild headache. Last seen well at 08:30.",
              "Blood pressure 212/118. Slurred speech; right arm and leg weakness 3/5; right "
              "facial droop.",
              "Acute stroke symptoms with a hypertensive emergency: bleeding must be excluded. "
              "Aspirin held.",
              "911 called. Head CT without contrast and CT angiography of the head and neck "
              "ordered for his arrival at the emergency department of "
              f"{HOSPITAL_NAME}; transferred by ambulance at 10:05. No aspirin.",
              "You are going to the emergency department by ambulance.",
              (I16_1, R47_81), ("212/118", 88, "190", "98.6", 18)),
        Visit(D(2022, 9, 6), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (9 to 16 August 2022) and the inpatient rehabilitation summary "
              "(16 August to 2 September). Walking with a cane; speech slower but clear "
              "enough. Aspirin stopped in hospital.",
              "Blood pressure 148/88. Mild dysarthria; right arm and leg 4/5; right hand grip "
              "weaker. Head CT 9 August: a left putaminal hemorrhage, no blood "
              "in the ventricles; CT angiography without an aneurysm or malformation.",
              "Hypertensive intracerebral hemorrhage, left putamen (deep), with right-sided "
              "weakness and dysarthria. Hypertension above goal.",
              "Aspirin stopped permanently after the brain hemorrhage. Increase amlodipine to "
              "10 mg; add lisinopril 20 mg. Continue atorvastatin 40 mg. Outpatient physical, "
              "occupational and speech therapy. Metabolic panel and blood count after the "
              "visit. Revisit in 3 months.",
              "Do not take aspirin or ibuprofen. Take amlodipine 10 mg and lisinopril 20 mg "
              "every morning. Keep your blood pressure log.",
              (I61_0, I10), ("148/88", 76, "184", "98.2", 16)),
        Visit(D(2022, 12, 6), "Brain hemorrhage follow-up",
              "Therapy twice a week. Walks with a cane outdoors. Home blood pressures 125 to "
              "135 over 75 to 85.",
              "Blood pressure 136/82. Mild dysarthria; right arm and leg 4+/5.",
              "Right-sided weakness and dysarthria after the intracerebral hemorrhage, "
              "improving. Hypertension better controlled.",
              "Continue amlodipine 10 mg, lisinopril 20 mg and atorvastatin 40 mg. Finish the "
              "therapy course. Revisit in a year with a follow-up brain MRI then.",
              "Same medicines. Keep doing the home exercises.",
              (I69_151, I69_122, I10), ("136/82", 72, "185", "98.4", 16), revisit_months=12),
        Visit(D(2024, 1, 30), "Yearly stroke follow-up",
              "Stable. Cane outdoors only. No headaches or new weakness.",
              "Blood pressure 132/80. Mild right-sided weakness 4+/5; speech nearly normal.",
              "Right-sided weakness after the intracerebral hemorrhage, stable. Hypertension "
              "controlled. High cholesterol.",
              "Brain MRI without contrast in two weeks. Lipid panel after the visit. Continue "
              "the same medicines. Revisit in a year.",
              "Same medicines. The MRI center will call you.",
              (I69_151, I10, E78_5), ("132/80", 70, "187", "98.3", 16), revisit_months=12),
        Visit(D(2025, 2, 25), "Yearly stroke and blood pressure follow-up",
              "No new symptoms. Walking 20 minutes most days.",
              "Blood pressure 130/78. Mild right-sided weakness; mild dysarthria. Brain MRI "
              "13 February 2024: the old left putaminal hemorrhage and the old lacune, deep "
              "microbleeds, no new bleeding. LDL 78 mg/dL (January 2024).",
              "Right-sided weakness and dysarthria after the intracerebral hemorrhage, stable. "
              "Hypertension controlled. High cholesterol at goal on atorvastatin.",
              "Continue amlodipine 10 mg, lisinopril 20 mg and atorvastatin 40 mg. Lipid "
              "panel, metabolic panel and HbA1c after the visit. Revisit in 6 months.",
              "Same medicines.",
              (I69_151, I69_122, I10, E78_5), ("130/78", 70, "186", "98.2", 16)),
        Visit(-35, "Six-month stroke and blood pressure follow-up",
              "Feels well. Home blood pressures about 128/76.",
              "Blood pressure 128/76. Mild right-sided weakness, unchanged. LDL 74 mg/dL and "
              "creatinine 1.10 mg/dL in February 2025.",
              "Right-sided weakness after the intracerebral hemorrhage, stable. Hypertension "
              "controlled.",
              "Continue the same medicines; no aspirin. Revisit in 5 months.",
              "Same medicines. Call 911 for any new weakness, trouble speaking or a sudden "
              "severe headache.",
              (I69_151, I10), ("128/76", 68, "185", "98.4", 16), revisit_months=5),
    )
    gerald = CohortPatient(
        cohort._person(20, "Gerald", "Whitaker", BORN[20], "male", 2, "M", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired machinist", "Manufacturing",
                       "Brenwick Tool Works (retired)"),
        Decimal("70"), visits,
        (Lab(0, 0, "24331-1", AFTER, "Lacunar infarct: lipids",
             results._lipids("196", "44", "122", "150")),
         Lab(0, 0, "4548-4", AFTER, "Lacunar infarct: diabetes screen", (("4548-4", "5.6"),)),
         Lab(4, 4, "24321-2", AFTER, "After the intracerebral hemorrhage, on new medicines",
             _bmp(20, visits[4].when, "98", "16", "1.05", "4.3")),   # type: ignore[arg-type]
         Lab(4, 4, "58410-2", AFTER, "After the intracerebral hemorrhage",
             _cbc("7.2", "4.8", "14.1", "42", "88", "210")),
         Lab(6, 6, "24331-1", AFTER, "High cholesterol on atorvastatin 40 mg",
             results._lipids("158", "48", "78", "160")),
         Lab(7, 7, "24331-1", AFTER, "High cholesterol on atorvastatin 40 mg",
             results._lipids("150", "50", "74", "130")),
         Lab(7, 7, "24321-2", AFTER, "Hypertension on lisinopril",
             _bmp(20, visits[7].when, "96", "17", "1.10", "4.4")),   # type: ignore[arg-type]
         Lab(7, 7, "4548-4", AFTER, "Diabetes screen", (("4548-4", "5.7"),))),
        problems=(
            Problem(I10, "2015", "On amlodipine 10 mg and lisinopril 20 mg since September "
                                 "2022."),
            Problem(E78_5, "2015", "On atorvastatin 40 mg since March 2019."),
            Problem(Z86_73, "2019-03", "Small left corona radiata lacunar infarct, March "
                                       "2019; full recovery.", at=1),
            Problem(I69_151, "2022-08", "After a left putaminal hemorrhage, 9 August 2022. "
                                        "No aspirin since.", at=4),
            Problem(I69_122, "2022-08", "After the left putaminal hemorrhage, 9 August 2022.",
                    at=4)),
        medications=(
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily", D(2015, 6, 2),
                           DR_GREENE, "For hypertension.", ended=D(2022, 9, 6),
                           stop_reason="increased to 10 mg after the brain hemorrhage."),
            ListMedication(ATORVASTATIN_20, "20 mg (1 tablet) by mouth at bedtime",
                           D(2015, 6, 2), DR_GREENE, "For high cholesterol.",
                           ended=D(2019, 3, 19),
                           stop_reason="increased to 40 mg after the lacunar infarct."),
            ListMedication(ASPIRIN_81, "81 mg (1 tablet) by mouth once daily", D(2019, 3, 12),
                           DR_GREENE, "After the lacunar infarct, once the CT showed no "
                                      "bleeding.",
                           ended=D(2022, 8, 9),
                           stop_reason="intracerebral hemorrhage; not to be restarted."),
            ListMedication(ATORVASTATIN_40, "40 mg (1 tablet) by mouth at bedtime",
                           D(2019, 3, 19), DR_GREENE, "After the lacunar infarct."),
            ListMedication(AMLODIPINE_10, "10 mg (1 tablet) by mouth once daily",
                           D(2022, 9, 6), DR_GREENE,
                           "For hypertension after the brain hemorrhage."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2022, 9, 6), DR_GREENE,
                           "For hypertension after the brain hemorrhage.")),
        booking=(150, "Stroke and blood pressure follow-up"))
    gerald_scans = (
        Scan(0, CT_HEAD, (D(2019, 3, 12), T(11, 30)), dt.timedelta(hours=1),
             "New right face and hand weakness for over 24 hours: exclude bleeding",
             ("Technique: axial images of the head without contrast.",
              "Findings: no intracranial hemorrhage, mass or territorial infarct. Mild "
              "periventricular white-matter low density. Ventricles and sulci normal for age."),
             "No intracranial hemorrhage. A small acute infarct can't be excluded on CT; MRI "
             "recommended. Mild small-vessel disease."),
        Scan(0, MR_BRAIN, (D(2019, 3, 14), T(8, 0)), dt.timedelta(hours=6),
             "Suspected small stroke: right face and hand weakness",
             ("Technique: brain MRI without contrast, with diffusion-weighted and "
              "susceptibility-weighted images.",
              "Findings: a 15 mm focus of restricted diffusion in the left centrum "
              "semiovale, at the top of the corona radiata. No hemorrhage. Scattered "
              "periventricular white-matter signal change."),
             "Acute lacunar infarct, left corona radiata. Mild small-vessel disease."),
        Scan(3, CT_HEAD, (D(2022, 8, 9), T(10, 40)), dt.timedelta(minutes=25),
             "Sudden right-sided weakness and slurred speech, blood pressure 212/118",
             ("Technique: axial images of the head without contrast.",
              "Findings: an acute hyperdense hemorrhage in the left putamen, 4.1 x 3.2 x "
              "2.7 cm, with mild surrounding edema and 2 mm effacement of "
              "the left lateral ventricle. No intraventricular blood. No midline shift. An old "
              "lacune in the left corona radiata."),
             "Acute left putaminal (deep) intracerebral hemorrhage without "
             "intraventricular extension or midline shift.", HOSPITAL),
        Scan(3, CTA_HEAD_NECK, (D(2022, 8, 9), T(10, 50)), dt.timedelta(minutes=30),
             "Acute intracerebral hemorrhage: look for a vascular cause",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: no aneurysm, arteriovenous malformation or large-vessel occlusion. No "
              "contrast within the hematoma. Mild calcification of both carotid siphons."),
             "No vascular cause of the left putaminal hemorrhage is seen; no contrast "
             "extravasation.", HOSPITAL),
        Scan(6, MR_BRAIN, (D(2024, 2, 13), T(8, 0)), dt.timedelta(hours=6),
             "Follow-up after the 2022 intracerebral hemorrhage",
             ("Technique: brain MRI without contrast, with susceptibility-weighted images.",
              "Findings: a chronic slit-like cavity with hemosiderin in the left putamen. An "
              "old lacune in the left corona radiata. Several microbleeds in both basal "
              "ganglia. Moderate periventricular white-matter change. No new hemorrhage or "
              "infarct."),
             "Chronic left putaminal hemorrhage and an old left lacunar infarct, with deep "
             "microbleeds and moderate small-vessel disease. Nothing new."),
    )
    return (StrokePatient(gerald, gerald_scans), _leonard(a), _lorraine(a))


def _leonard(a: dt.date) -> StrokePatient:
    """21 Leonard Haskins, 80: atrial fibrillation on warfarin; a right MCA embolic stroke in
    May 2023 at an INR of 1.6 (missed doses), with the hospital's brain MRI of 15 May on his
    chart (about 28 mL of the right MCA territory; case ``leonard-mr-1``); a traumatic left
    subdural hemorrhage after a fall in February 2025 at a high INR; warfarin stopped and
    apixaban started 9 weeks later."""
    visits = (
        Visit(D(2022, 11, 15), "Atrial fibrillation and warfarin check",
              "No palpitations or bleeding. Takes warfarin 5 mg every evening; misses a dose "
              "now and then. Metoprolol and lisinopril every morning.",
              "Irregular pulse, rate 78. Blood pressure 138/80. Point-of-care INR 2.4.",
              "Atrial fibrillation on warfarin, INR in range. Hypertension.",
              "Same warfarin dose. INR every 4 weeks at the anticoagulation clinic. Pill box "
              "and phone reminder for the evening dose. Revisit in 6 months.",
              "Take warfarin at the same time every evening. Call us about any bleeding.",
              (I48_91, Z79_01, I10), ("138/80", 78, "154", "98.2", 16), revisit_months=6),
        Visit(D(2023, 5, 30), "Hospital follow-up after a stroke",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (14 to 22 May 2023). Sudden left arm weakness and left-sided "
              "neglect on 14 May; INR 1.6 on arrival after missed doses. CT, CT angiography "
              "and MRI there: a right middle cerebral artery embolic infarct; clot removed by "
              "thrombectomy. Left arm still weak; the neglect has resolved.",
              "Irregular pulse, rate 82. Blood pressure 134/78. Left arm 4/5, grip weaker. "
              "Point-of-care INR 2.3.",
              "Embolic stroke, right MCA, from atrial fibrillation while under-anticoagulated. "
              "Atrial fibrillation on warfarin.",
              "Warfarin continues; INR every 2 weeks for 3 months. Atorvastatin 40 mg started. "
              "Outpatient physical and occupational therapy. Lipid panel and blood count "
              "after the visit. Revisit in 3 months.",
              "Never skip warfarin. Take atorvastatin 40 mg at bedtime. Call 911 for any new "
              "weakness, numbness, trouble speaking or seeing.",
              (I63_411, I48_91, Z79_01), ("134/78", 82, "152", "98.4", 16)),
        Visit(D(2024, 3, 12), "Stroke and warfarin follow-up",
              "Therapy finished in January. Uses a walker outdoors. No missed doses since the "
              "stroke.",
              "Irregular pulse, rate 76. Blood pressure 132/78. Left arm 4+/5. Point-of-care "
              "INR 2.8. LDL 96 mg/dL (May 2023) on atorvastatin.",
              "Left-sided weakness after the embolic stroke, improving. Atrial fibrillation on "
              "warfarin, INR in range.",
              "Same medicines. Balance exercises at home. Revisit in 8 months.",
              "Same medicines. Use the walker outdoors.",
              (I69_354, I48_91, Z79_01), ("132/78", 76, "153", "98.3", 16), revisit_months=8),
        Visit(D(2024, 11, 26), "Warfarin check",
              "Took a course of an antibiotic from urgent care last month. No bleeding.",
              "Irregular pulse, rate 80. Blood pressure 136/80. Point-of-care INR 3.1.",
              "INR above range, likely from the antibiotic course. Atrial fibrillation.",
              "No dose change; recheck in 2 months. Asked to tell us about any new medicine. "
              "Discussed a direct oral anticoagulant instead of warfarin; he prefers to stay "
              "on warfarin for now (cost).",
              "Tell us before starting any new medicine, including antibiotics.",
              (I48_91, Z79_01, R79_1), ("136/80", 80, "152", "98.4", 16), revisit_months=2),
        Visit(D(2025, 1, 27), "Warfarin check, easy bruising",
              "Bruises on both forearms this month. No falls, no black stools.",
              "Irregular pulse, rate 84. Blood pressure 138/82. Several small forearm "
              "bruises. Point-of-care INR 3.6.",
              "Supratherapeutic INR on warfarin, with bruising. Atrial fibrillation.",
              "Hold tonight's warfarin dose, then reduce the weekly dose by 10%. INR in 1 week "
              "at the anticoagulation clinic. Fall precautions reviewed.",
              "Skip warfarin tonight, then take the new dose on the card. Call us about any "
              "fall, headache or bleeding.",
              (R79_1, I48_91, Z79_01), ("138/82", 84, "151", "98.2", 16)),
        Visit(D(2025, 2, 3), "Headache since a fall three days ago",
              "Tripped on a rug on 31 January and hit the left side of his head. Headache "
              "every day since, worse this morning. On warfarin.",
              "Blood pressure 148/86. Alert and oriented; no new weakness beyond the old "
              "left arm weakness. Bruise over the left temple.",
              "Head injury on an anticoagulant with a worsening headache: bleeding must be "
              "excluded today.",
              "Head CT without contrast ordered for his arrival at the emergency department of "
              f"{HOSPITAL_NAME}; his daughter drives him there now. Warfarin held.",
              "Go to the emergency department now. Do not take warfarin tonight.",
              (R51_9, W19, Z79_01), ("148/86", 88, "150", "98.4", 16)),
        Visit(D(2025, 2, 18), "Hospital follow-up after a subdural hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (3 to 7 February 2025). INR 3.4 on arrival; warfarin reversed; "
              "a left convexity subdural hematoma of 8 mm without midline shift, stable on the "
              "repeat CT, no surgery. Headache gone. Warfarin not restarted.",
              "Irregular pulse, rate 78. Blood pressure 132/78. No new deficits. Left temple "
              "bruise fading.",
              "Traumatic subdural hemorrhage on warfarin, resolving. Atrial fibrillation now "
              "without anticoagulation.",
              "Warfarin stopped for good. The neurology team will advise on restarting an "
              "anticoagulant after 4 to 8 weeks. Blood count and kidney function after the "
              "visit. Home safety check and physical therapy for balance. Revisit in 7 weeks.",
              "Do not take warfarin. Remove loose rugs. Call 911 for a sudden headache, "
              "weakness or confusion.",
              (S06_5X0D, D68_32, T45_515D, I48_91), ("132/78", 78, "149", "98.3", 16)),
        Visit(D(2025, 4, 8), "Anticoagulation decision after the subdural hemorrhage",
              "Neurology letter reviewed: the follow-up CT on 1 April showed the subdural "
              "fully resolved; they advise restarting anticoagulation now with a direct oral "
              "anticoagulant. Walking with a walker; no falls since February.",
              "Irregular pulse, rate 76. Blood pressure 130/76. Weight 68 kg. Creatinine "
              "1.20 mg/dL (February 2025).",
              "Atrial fibrillation with a prior embolic stroke: anticoagulation restarted "
              "after the subdural hemorrhage. History of falls.",
              "Apixaban 5 mg twice daily started: the FDA label's dose reduction needs two of "
              "age 80 or older, weight 60 kg or less and a creatinine at or above 1.5 mg/dL, and "
              "he has none yet. No aspirin or other antiplatelet with it. Left atrial appendage "
              "closure discussed; he declines for now. Lipid panel after the visit. Revisit in "
              "3 months.",
              "Take apixaban 5 mg every morning and evening. Do not take aspirin or ibuprofen. "
              "Call us about any fall or bleeding.",
              (I48_91, I69_354, Z91_81), ("130/76", 76, "150", "98.2", 16)),
        Visit(-42, "Atrial fibrillation and stroke follow-up",
              "Turned 80 last month. No falls or bleeding. Takes apixaban twice a day.",
              "Irregular pulse, rate 74. Blood pressure 128/74. Weight 66 kg. LDL 68 mg/dL "
              "(April 2025). Creatinine 1.20 mg/dL (February 2025).",
              "Atrial fibrillation on apixaban. Left-sided weakness after the stroke, stable. "
              "Hypertension controlled.",
              "Apixaban dose reviewed against the FDA label: age 80 is now one of the three "
              "dose-reduction criteria; weight 66 kg and creatinine are not, so 5 mg twice "
              "daily continues. Kidney function and blood count after the visit. Revisit in "
              "3 months.",
              "Same medicines. Keep using the walker outdoors.",
              (I48_91, I69_354, I10), ("128/74", 74, "146", "98.4", 16), revisit_months=3),
    )
    chart = CohortPatient(
        cohort._person(21, "Leonard", "Haskins", BORN[21], "male", 2, "W", demo.WHITE,
                       demo.NOT_HISPANIC, "Retired postal carrier", "Transportation and "
                       "warehousing", "Brenwick Postal Service (retired)"),
        Decimal("69"), visits,
        (Lab(0, 0, INR, POC, "Warfarin monitoring", _inr("2.4", "27.1")),
         Lab(1, 1, "24331-1", AFTER, "After the embolic stroke: lipids",
             results._lipids("172", "42", "96", "170")),
         Lab(1, 1, "58410-2", AFTER, "After the stroke, on warfarin",
             _cbc("6.8", "4.5", "13.6", "41", "92", "182")),
         Lab(1, 1, INR, POC, "Warfarin monitoring after the stroke", _inr("2.3", "26.0")),
         Lab(2, 2, INR, POC, "Warfarin monitoring", _inr("2.8", "31.5")),
         Lab(3, 3, INR, POC, "Warfarin monitoring", _inr("3.1", "34.8")),
         Lab(4, 4, INR, POC, "Warfarin monitoring, bruising", _inr("3.6", "40.2")),
         Lab(6, 6, "58410-2", AFTER, "After the subdural hemorrhage",
             _cbc("7.4", "4.0", "11.9", "36", "93", "176")),
         Lab(6, 6, "24321-2", AFTER, "Kidney function before choosing an anticoagulant",
             _bmp(21, D(2025, 2, 18), "101", "22", "1.20", "4.6")),
         Lab(7, 7, "24331-1", AFTER, "Lipids on atorvastatin 40 mg",
             results._lipids("140", "44", "68", "140")),
         Lab(8, 8, "24321-2", AFTER, "Kidney function on apixaban",
             _bmp(21, a - dt.timedelta(days=42), "99", "24", "1.30", "4.7")),
         Lab(8, 8, "58410-2", AFTER, "Blood count on apixaban",
             _cbc("7.0", "4.3", "13.0", "39", "92", "190"))),
        problems=(
            Problem(I10, "2017", "On lisinopril 10 mg."),
            Problem(I48_91, "2020", "On apixaban 5 mg twice daily since April 2025 (warfarin "
                                    "2020 to February 2025)."),
            Problem(Z79_01, "2020", "Apixaban since April 2025."),
            Problem(I69_354, "2023-05", "After a right MCA embolic stroke, 14 May 2023.",
                    at=1),
            Problem(Z91_81, "2025-01", "A fall on 31 January 2025, then a subdural "
                                       "hemorrhage on warfarin.", at=5)),
        medications=(
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2017, 4, 4), DR_GREENE, "For hypertension."),
            ListMedication(WARFARIN_5, "5 mg by mouth every evening, dose by INR",
                           D(2020, 3, 10), DR_GREENE, "For atrial fibrillation.",
                           ended=D(2025, 2, 3),
                           stop_reason="subdural hemorrhage after a fall, INR 3.4; not to be "
                                       "restarted."),
            ListMedication(METOPROLOL_ER_50, "50 mg (1 tablet) by mouth once daily",
                           D(2020, 3, 10), DR_GREENE, "Rate control for atrial fibrillation."),
            ListMedication(ATORVASTATIN_40, "40 mg (1 tablet) by mouth at bedtime",
                           D(2023, 5, 30), DR_GREENE, "After the embolic stroke."),
            ListMedication(APIXABAN_5, "5 mg (1 tablet) by mouth twice daily",
                           D(2025, 4, 8), DR_GREENE,
                           "For atrial fibrillation after the subdural hemorrhage; full dose "
                           "per the FDA label's criteria.")),
        booking=(49, "Atrial fibrillation and stroke follow-up"))
    scans = (
        # The hospital's brain MRI the day after his stroke (Vimal's case leonard-mr-1, #85,
        # 29 Dec), an outside report filed on his chart; appended to keep the report IDs. It is
        # filed under his visit before the stroke, the last before the study, as every scan here
        # is filed under a visit on or before its day.
        Scan(0, MR_BRAIN, (D(2023, 5, 15), T(9, 0)), dt.timedelta(hours=3),
             "Sudden left arm weakness and left-sided neglect: right MCA stroke after "
             "thrombectomy",
             ("Technique: brain MRI without contrast, with diffusion-weighted images.",
              "Findings: Restricted diffusion in the right middle cerebral artery territory: "
              "the frontal lobe, the insula and the basal ganglia. The left "
              "hemisphere is normal."),
             "Acute right middle cerebral artery infarct.", HOSPITAL, appended=True),
        Scan(5, CT_HEAD, (D(2025, 2, 3), T(11, 20)), dt.timedelta(minutes=30),
             "Headache 3 days after a fall, on warfarin",
             ("Technique: axial images of the head without contrast.",
              "Findings: an acute crescent-shaped hyperdense collection over the left "
              "frontoparietal convexity, 8 mm thick, without midline shift or herniation. An "
              "old right MCA-territory infarct. No other hemorrhage."),
             "Acute left convexity subdural hematoma, 8 mm, without midline shift. Old right "
             "MCA infarct.", HOSPITAL),
        Scan(5, CT_HEAD, (D(2025, 2, 4), T(11, 0)), dt.timedelta(hours=2),
             "Repeat head CT, 24 hours after reversal of warfarin",
             ("Technique: axial images of the head without contrast.",
              "Findings: the left convexity subdural hematoma is unchanged in size, 8 mm, "
              "slightly less dense. No midline shift. No new hemorrhage."),
             "Stable left subdural hematoma, no expansion.", HOSPITAL),
    )
    return StrokePatient(chart, scans)


def _lorraine(a: dt.date) -> StrokePatient:
    """22 Lorraine Harrington, 60: a right temporal intracerebral hemorrhage in June 2021, from
    blood pressure that was high and untreated, seen here the morning it began and sent to the
    hospital; executive-function problems and mild left arm weakness afterwards; depression;
    smoking, a relapse and quitting with varenicline. No antithrombotic and no statin. Her CT is
    Vimal's case-1 (#85 7763122647): one solid clot in the right temporal region, about 4 x 6 x
    6 cm (38 mL); the report uses Vimal's wording (7766174291), which doesn't say whether it is in
    the brain tissue, and the hospital's diagnosis stays an intracerebral hemorrhage."""
    visits = (
        Visit(D(2021, 6, 21), "Sudden severe headache",
              "A sudden, severe headache an hour ago at work, with vomiting twice, and her left "
              "hand feels clumsy. Smokes 20 cigarettes a day. Not "
              "known to have high blood pressure.",
              "Blood pressure 188/104. In pain; alert and oriented. Mild left arm weakness; "
              "speech normal.",
              "Sudden severe headache with left arm weakness and very high blood pressure: a "
              "brain hemorrhage until shown otherwise.",
              "Sent by ambulance to the emergency department of "
              f"{HOSPITAL_NAME} for a head CT and CT angiography today. The practice will "
              "follow the hospital stay.",
              "Go to the hospital by ambulance now. Do not drive.",
              (R51_9,), ("188/104", 96, "158", "98.6", 18)),
        Visit(D(2021, 7, 27), "Hospital follow-up after a brain hemorrhage",
              "Outside records reviewed: the discharge summary of "
              f"{HOSPITAL_NAME} (21 June to 16 July 2021), where she was sent from here on "
              "21 June. CT showed a large hemorrhage inside the brain in the right temporal "
              "region, 5.4 x 3.3 cm across and 6.0 cm from top to bottom; CT angiography "
              "showed no aneurysm or other vascular "
              "cause. Treated in intensive care with blood pressure lowering, without surgery; "
              "put down to high blood pressure, untreated until then. Slower to plan and "
              "organize; left arm weaker.",
              "Blood pressure 142/90. Mild left arm weakness 4/5; slow on a trail-making "
              "task. Smokes 10 cigarettes a day, down from 20.",
              "Right temporal intracerebral hemorrhage from hypertension. Hypertension. "
              "Cigarette smoking.",
              "Amlodipine 5 mg started. Acetaminophen for headache, no NSAIDs. No aspirin or "
              "other blood thinner after a brain hemorrhage. Stop-smoking support "
              "offered. Outpatient rehabilitation. Kidney function and blood count after the "
              "visit. Revisit in 3 months.",
              "Take amlodipine every morning. Use acetaminophen for headaches, not ibuprofen. "
              "Call 911 for a sudden severe headache.",
              (I61_1, I10), ("142/90", 80, "158", "98.4", 16)),
        Visit(D(2021, 10, 26), "Brain hemorrhage follow-up",
              "Back at work part time. Forgets steps at work; uses lists. Has not smoked "
              "since discharge.",
              "Blood pressure 130/82. Left arm 4+/5.",
              "Executive-function problems and left arm weakness after the brain "
              "hemorrhage. Hypertension controlled.",
              "Continue amlodipine 5 mg. Occupational therapy for planning strategies. "
              "Follow-up brain MRI at one year. Revisit in 8 months.",
              "Same medicine. Keep using lists and a calendar.",
              (I69_114, I69_134, I10), ("130/82", 76, "156", "98.3", 16), revisit_months=8),
        Visit(D(2022, 6, 14), "One-year follow-up after the brain hemorrhage",
              "Working full time again. No headaches. Still not smoking.",
              "Blood pressure 128/80. Left arm normal strength.",
              "Executive-function problems after the brain hemorrhage, improving. "
              "Hypertension controlled.",
              "Brain MRI to check the healing and look for any other cause. Revisit in 9 "
              "months.",
              "Same medicine. The imaging center will call you.",
              (I69_114, I10), ("128/80", 74, "154", "98.2", 16), revisit_months=9),
        Visit(D(2023, 3, 21), "Follow-up; started smoking again",
              "Started smoking again in January, about 8 cigarettes a day, during a hard time "
              "at work. Brain MRI last June: healing, no other cause found.",
              "Blood pressure 134/84. Normal exam.",
              "Cigarette smoking again, nicotine dependence. Executive-function problems after "
              "the brain hemorrhage, stable.",
              "Smoking raises the risk of another stroke: advised to quit; she "
              "isn't ready. Quitline information given. Revisit in 11 months.",
              "Call the quitline when you are ready; we can help with medicine.",
              (F17_210, I69_114), ("134/84", 78, "155", "98.4", 16), revisit_months=11),
        Visit(D(2024, 2, 13), "Low mood and follow-up",
              "Low mood for 3 months, poor sleep, less interest in things. No thoughts of "
              "self-harm. Still smoking.",
              "Blood pressure 132/84. Depression questionnaire score in the moderate range.",
              "Depression. Cigarette smoking. Executive-function problems after the "
              "brain hemorrhage. Hypertension.",
              "Sertraline 50 mg started; counseling referral. brain MRI "
              "again. Lipid panel and HbA1c after the visit. Revisit in 6 weeks by phone, "
              "then in a year.",
              "Take sertraline every morning; it takes a few weeks to help. Call us at once "
              "if you have thoughts of harming yourself.",
              (F32_A, F17_210, I69_114, I10), ("132/84", 80, "157", "98.3", 16),
              revisit_months=12),
        Visit(D(2025, 3, 18), "Ready to quit smoking",
              "Mood much better on sertraline. Wants to quit smoking now. Brain MRI last "
              "February: stable. LDL 128 mg/dL (February 2024), untreated.",
              "Blood pressure 128/80. Normal exam.",
              "Nicotine dependence, ready to quit. Depression improving. LDL 128 mg/dL with no "
              "statin indication from the hemorrhage alone.",
              "Varenicline for 12 weeks, starting with the usual week of dose increases. Quit "
              "date in one week. Revisit in 3 months.",
              "Take varenicline after food with a full glass of water. Call us about mood "
              "changes.",
              (F17_210, F32_A, I10), ("128/80", 76, "158", "98.2", 16)),
        Visit(D(2025, 6, 24), "Stop-smoking follow-up",
              "Has not smoked for 3 months. Finished varenicline last week. Mood steady.",
              "Blood pressure 126/78. Normal exam.",
              "Former smoker, quit in March 2025. Depression in remission on sertraline.",
              "Varenicline course finished. Continue sertraline 50 mg and amlodipine 5 mg. "
              "Revisit in 4 months.",
              "Same medicines. Call us if you feel the urge to smoke again.",
              (Z87_891, F32_A), ("126/78", 74, "160", "98.4", 16), revisit_months=4),
        Visit(-63, "Follow-up; brain MRI due",
              "Still not smoking. No headaches. Working full time.",
              "Blood pressure 124/78. Normal exam.",
              "Executive-function problems after the brain hemorrhage, stable. "
              "Hypertension controlled. Depression in remission.",
              "Brain MRI due (2 years since the last); booked for next month "
              "with a revisit after it. Same medicines. Kidney function after the visit.",
              "Same medicines. The imaging center will call you.",
              (I69_114, I10, F32_A), ("124/78", 72, "159", "98.3", 16)),
    )
    chart = CohortPatient(
        cohort._person(22, "Lorraine", "Harrington", BORN[22], "female", 1, "D", demo.WHITE,
                       demo.NOT_HISPANIC, "Office manager", "Professional, scientific and "
                       "technical services", "Brenwick Engineering Group"),
        Decimal("65"), visits,
        (Lab(1, 1, "24321-2", AFTER, "After the brain hemorrhage",
             _bmp(22, D(2021, 7, 27), "94", "14", "0.78", "4.1")),
         Lab(1, 1, "58410-2", AFTER, "After the brain hemorrhage",
             _cbc("6.9", "4.4", "13.2", "40", "90", "248")),
         Lab(5, 5, "24331-1", AFTER, "Cardiovascular risk",
             results._lipids("214", "52", "128", "170")),
         Lab(5, 5, "4548-4", AFTER, "Diabetes screen", (("4548-4", "5.5"),)),
         Lab(8, 8, "24321-2", AFTER, "Hypertension on amlodipine",
             _bmp(22, a - dt.timedelta(days=63), "92", "13", "0.80", "4.2"))),
        problems=(
            Problem(I10, "2021", "On amlodipine 5 mg since July 2021."),
            Problem(I69_114, "2021-06", "After a right temporal intracerebral hemorrhage, 21 "
                                        "June 2021."),
            Problem(I69_134, "2021-06", "Left arm, after the right temporal hemorrhage, June "
                                        "2021."),
            Problem(F32_A, "2024-02", "On sertraline 50 mg since February 2024.", at=5),
            Problem(F17_210, "2023-01", "Smoked again from January 2023.", at=4,
                    abatement="2025-03"),
            Problem(Z87_891, "2025-03", "Quit in March 2025 with varenicline.", at=7)),
        medications=(
            ListMedication(AMLODIPINE_5, "5 mg (1 tablet) by mouth once daily",
                           D(2021, 7, 27), DR_GREENE, "For hypertension."),
            ListMedication(ACETAMINOPHEN_500, "500 to 1,000 mg by mouth every 6 hours as "
                           "needed for headache, at most 3,000 mg a day", D(2021, 7, 27),
                           DR_GREENE, "Headache; no NSAIDs."),
            ListMedication(SERTRALINE_50, "50 mg (1 tablet) by mouth once daily",
                           D(2024, 2, 13), DR_GREENE, "For depression."),
            ListMedication(VARENICLINE_1, "1 mg (1 tablet) by mouth twice daily after the "
                           "first week", D(2025, 3, 18), DR_GREENE, "To quit smoking.",
                           ended=D(2025, 6, 17), stop_reason="12-week course completed.")),
        booking=(35, "Follow-up after brain MRI"),
        smoking=EX_SMOKER)
    scans = (
        Scan(0, CT_HEAD, (D(2021, 6, 21), T(11, 30)), dt.timedelta(minutes=30),
             "Sudden severe headache with left arm weakness",
             ("Technique: axial images of the head without contrast.",
              "Findings: One large, solid acute blood clot in the right temporal region, "
              "5.4 × 3.3 cm in the axial plane and 6.0 cm craniocaudal, irregular in shape, "
              "on the right only; measured volume 38 mL."),
             "Large acute hematoma, right temporal region.", HOSPITAL),
        Scan(0, CTA_HEAD_NECK, (D(2021, 6, 21), T(11, 45)), dt.timedelta(minutes=30),
             "Right temporal intracerebral hemorrhage: look for a vascular cause",
             ("Technique: CT angiography of the head and neck vessels with intravenous "
              "contrast.",
              "Findings: no aneurysm, arteriovenous malformation or other vascular cause. The "
              "neck vessels are normal."),
             "No vascular cause of the right temporal hemorrhage is seen.", HOSPITAL),
        Scan(3, MR_BRAIN, (D(2022, 6, 28), T(8, 0)), dt.timedelta(hours=6),
             "One year after a right temporal intracerebral hemorrhage",
             ("Technique: brain MRI without contrast, with susceptibility-weighted images.",
              "Findings: a healed cavity with old blood products in the right temporal lobe. "
              "No other hemorrhage, no microbleeds and no mass or vascular malformation."),
             "Healed right temporal hemorrhage; no other cause found."),
        Scan(5, MR_BRAIN, (D(2024, 2, 27), T(8, 0)), dt.timedelta(hours=6),
             "Follow-up after the brain hemorrhage; smoking",
             ("Technique: brain MRI without contrast, with susceptibility-weighted images.",
              "Findings: the old right temporal hemorrhage cavity is unchanged. No new "
              "hemorrhage or infarct."),
             "Stable old right temporal hemorrhage; nothing new."),
    )
    return StrokePatient(chart, scans)


#: Their follow-up visits with the demo doctor today (Vimal's list on #85, 29 Dec;
#: ``demo.TODAYS_VISITS`` books them, Lorraine first): (visit type, provider index, reason).
TODAY = {22: ("FU", 3, "Blood pressure, mood and brain hemorrhage follow-up"),
         20: ("FU", 3, "Stroke and blood pressure follow-up"),
         21: ("FU", 3, "Atrial fibrillation and stroke follow-up")}
PATIENTS = tuple(replace(p.chart.person, visit=(dt.time(9, 0), *TODAY[p.chart.person.n][:2]),
                         reason=TODAY[p.chart.person.n][2]) for p in patients())
#: SNOMED CT 716186003, the contract's "no known allergies" statement (``AllergyCreate.code``),
#: exactly as rooming records it (RoomingPage's ``NO_KNOWN_ALLERGY``): none of the three has a
#: known allergy, so the chart says so rather than "not recorded".
NO_KNOWN_ALLERGY = fs.Coded(system=systems.SNOMED, code="716186003", display="No known allergy",
                            text="No known allergies")


def lab_ids(anchor: dt.date | None = None) -> list[tuple[int, StrokePatient, Lab]]:
    """Each lab report's number k (``sid(COHORT_ORDER, k)``, ``sid(COHORT_REPORT, k)``)."""
    return [(k, p, lab) for k, (p, lab) in enumerate(
        ((p, lab) for p in patients(anchor) for lab in p.chart.labs), start=LAB_FIRST)]


def scan_ids() -> list[tuple[int, StrokePatient, Scan]]:
    """Each imaging report's number k, after the labs' range: every patient's original scans
    in order (2101 to 2111), then the appended ones (``Scan.appended``: Leonard's outside brain
    MRI, 2112), so adding one never renumbers an existing report."""
    ps = patients()
    ordered = [(p, s) for p in ps for s in p.scans if not s.appended]
    ordered += [(p, s) for p in ps for s in p.scans if s.appended]
    return [(k, p, s) for k, (p, s) in enumerate(ordered, start=SCAN_FIRST)]


def has_report_for(image: SeedImage) -> bool:
    """Whether a manifest entry names one of these patients' imaging reports (``results``
    checks every entry against its own reports and these)."""
    return any(image.fits(p.chart.person.n, s.code, s.done[0]) for _, p, s in scan_ids())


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


def _result(n: int, code: str, value: str) -> fs.ResultIn:
    unit, low, high = (results.RANGES.get((code, "F" if n in FEMALE else "M"))
                       or results.RANGES[(code, "")])
    v = Decimal(value)
    flag = ("H" if high is not None and v > Decimal(high)
            else "L" if low is not None and v < Decimal(low) else None)
    return fs.ResultIn(results.loinc(code), fs.Measured(v, unit),
                       low=Decimal(low) if low is not None else None,
                       high=Decimal(high) if high is not None else None, flag=flag)


async def _encounter(db: AsyncSession, n: int, i: int) -> uuid.UUID | None:
    found: uuid.UUID | None = (await db.execute(text(
        "SELECT id FROM clinical.encounter WHERE appointment_id = :a "
        "AND status <> 'entered-in-error'"),
        {"a": sid(PAST_APPOINTMENT, n * 10 + i + 1)})).scalar_one_or_none()
    return found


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


async def _scans(store: fs.SqlFhirStore, db: AsyncSession, files: SeedFiles | None,
                 listed: tuple[SeedImage, ...], now: dt.datetime, anchor: dt.date) -> int:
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
        images = []
        for image in listed:
            if image.fits(n, s.code, s.done[0]) and files is not None:
                file_id = await store_generated(db, files.store, files.crypto,
                                                purpose="imaging", data=image.data,
                                                content_type=image.content_type)
                images.append(fs.ImageIn(file_id, image.content_type, image.title))
        await store.record_order(db, fs.OrderIn(
            id=sid(COHORT_ORDER, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            code=results.loinc(s.code), category="imaging", requester_practitioner_id=DOCTOR,
            signed_at=order_visit.start + results.SIGNED_AFTER, reason=s.reason))
        await store.record_report(db, fs.ReportIn(
            id=sid(COHORT_REPORT, k), patient_id=sid(PATIENT, n), encounter_id=encounter,
            order_id=sid(COHORT_ORDER, k), category="RAD", code=results.loinc(s.code),
            effective=s.performed(), issued=issued, performer_organization_id=s.performer,
            results=narratives(p.scans, s), conclusion=s.impression, images=tuple(images)))
        written += 1
    return written


async def _no_known_allergies(store: fs.SqlFhirStore, db: AsyncSession, anchor: dt.date) -> int:
    """Each patient's "no known allergies" statement, active and confirmed, recorded at the last
    past visit (as rooming records it); skipped for a patient with any allergy entry already,
    or whose last visit isn't written yet, so a second run writes nothing."""
    written = 0
    for p in patients(anchor):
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


async def load_stroke(engine: AsyncEngine, files: SeedFiles | None = None,
                      now: dt.datetime | None = None, anchor: dt.date | None = None) -> int:
    """Writes what is missing as of ``now`` (the clock when None); returns how many records it
    wrote. ``files``: where a manifest image is stored (none: every report text only). The
    manifest's entries for these patients are checked before anything is written."""
    now = now or dt.datetime.now(dt.UTC)
    anchor = anchor or cohort.demo_day()
    ours = {p.chart.person.n for p in patients()}
    listed = tuple(i for i in manifest() if i.patient in ours)
    for i in listed:
        if not has_report_for(i):
            raise ManifestMismatch(f"{i.file}: no imaging report of patient {i.patient} with "
                                   f"LOINC {i.study_loinc} on {i.study_date}")
    store, written = SeedFhirStore(), 0
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-stroke', true)"), {"t": str(CLINIC_A)})
        await _as_user(db, DOCTOR_USER)
        if await db.get(M["organization"], HOSPITAL) is None:
            db.add(M["organization"](id=HOSPITAL, tenant_id=CLINIC_A, name=HOSPITAL_NAME,
                                     type_system=systems.ORGANIZATION_TYPE, type_code="prov"))
            await db.flush()
        for p in patients(anchor):
            if not await _exists(db, "SELECT 1 FROM clinical.appointment WHERE id = :a",
                                 a=sid(PAST_APPOINTMENT, p.chart.person.n * 10 + 1)):
                written += await cohort._patient(store, db, p.chart, now, anchor)
        written += await _labs(store, db, now, anchor)
        written += await _scans(store, db, files, listed, now, anchor)
        written += await _acknowledge(db, now)
        written += await _no_known_allergies(store, db, anchor)
        written += await stroke_stay.load_stay(store, db, now)   # Gerald's stay (W8 flowsheet)
    return written


def run(engine: Engine, now: dt.datetime | None = None) -> int:
    """The registration (synchronous, the demo layer's helpers), then ``load_stroke``, with the
    file store and key service the environment configures when the manifest has an image for
    these patients (``seed_files``)."""
    with Session(engine) as db, db.begin():
        _register(db)
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)
    ours = {p.chart.person.n for p in patients()}

    async def go() -> int:
        keys = None
        try:
            files = None
            if any(i.patient in ours for i in manifest()):
                files, keys = seed_files()
            return await load_stroke(async_engine, files, now)
        finally:
            if keys is not None:
                await keys.aclose()
            await async_engine.dispose()

    return asyncio.run(go())
