"""The demo patients' clinical history and emergency contacts (Vimal's orders, 11 Nov): what the
front desk and the doctor's screens read before the visit.

- Every shown patient (``demo.SHOWN_PATIENTS``) gets an emergency contact (a RelatedPerson).
- The six history patients get a year of care: three or four past visits, each with vitals,
  diagnoses and a signed SOAP note (Robert Miller, the clinician AI workspace's demo patient,
  three years: eight visits from November 2023, Vimal on #85, 1 Dec); problems with onset
  dates; allergies with their reactions; current medications with dose, route, frequency, start
  date and prescriber; and family, social and surgical history. Patient 1, the demo visit's new
  patient, gets none: rooming and the doctor record it live. Patients 8 to 12 have no clinical
  history, by design.
- Vitals trends (``VITALS``): six to eight readings over the year for each history patient,
  the visits' own and short walk-in nurse visits between them (by demo.ma, with no booking or
  note) (blood pressure, heart rate and weight; oxygen
  saturation for asthma and COPD), with values that fit each condition. No A1c: there is no
  lab-result helper yet.
- Robert Miller's coded exams and procedures (a foot exam, a dilated eye exam, a colonoscopy) and
  immunizations (``History.exams``, ``History.vaccines``): what the care-gap rules read. Neither
  has a store helper yet, so they are written here as the rows the API reads, each with a
  Provenance "imported from earlier records".
- Patient 6's chart is restricted at the end (D37), with the change's Provenance, as the
  demo admin.
- Each past note is signed at its visit's end, with a Provenance whose reason is "synthetic demo
  import" (``_sign_as_imported``; the store's helpers can't sign at another time).
- Each medication on the list is recorded at the start of the visit it started at (the first
  visit for one that predates the history), with the same reason (``_record_as_imported``).

The clinical content is synthetic and needs a clinician's review before it is shown as
realistic; it lives in the tables below so that review can change it in one place.

Every record goes through ``app.db.fhir_store``, the same helpers the API uses, so provenance,
versions and history rows are as the screens expect. It runs after the demo layer, as
shri_migrator with the demo clinic and the demo doctor (demo.doctor) as the current user, in
one transaction. Fictional data only, the same every run: a patient whose emergency contact, or
whose first past visit (its booking's fixed ID), already exists is skipped, so a second run
changes nothing, even on a database seeded before the visit times moved (the San Jose move,
#329); a reset starts from an empty database. New rows get the helpers' own IDs; no
existing ID changes.

ICD-10-CM (FY2026) and RxNorm (2 Nov 2026) codes are the pinned releases' and were checked
against them; the helpers don't look them up, so this runs before the code load. SNOMED CT isn't
loaded (no UMLS licence yet, Q8), so the SNOMED codes here (reactions, procedures, body sites,
social history answers) are unverified.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A, FACILITY_A
from app.db import fhir_store as fs
from app.db.models import MAPPERS as M
from app.db.models import systems
from app.db.models.fhir.documents import Composition
from app.db.seed.demo import (
    APPOINTMENT,
    CLINIC_ZONE,
    DEMO_DAY,
    DEMO_USER,
    PA_FOLLOW_UP,
    PA_LOCATION,
    PA_PATIENT,
    PA_PROVIDER,
    PA_REASON,
    PA_ROOM,
    PA_STEP,
    PAST_APPOINTMENT,
    PATIENT,
    SHOWN_PATIENTS,
    DemoPatient,
    home_place,
)
from app.db.seed.starter import PRACTITIONER, ROOM, SCHEDULE, SITE, TEMPLATE, VISIT, sid

ICD10 = "http://hl7.org/fhir/sid/icd-10-cm"
RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"
SNOMED = "http://snomed.info/sct"
ROLE_CODE = "http://terminology.hl7.org/CodeSystem/v3-RoleCode"
#: The SOAP progress note template (the starter layer's fourth) and its note type.
SOAP_TEMPLATE = sid(TEMPLATE, 4)
PROGRESS_NOTE = fs.Coded(system=systems.LOINC, code="11506-3", display="Progress note",
                         text="SOAP progress note")
TOBACCO = fs.Coded(system=systems.LOINC, code="72166-2", display="Tobacco smoking status",
                   text="Tobacco use")
ALCOHOL = fs.Coded(system=systems.LOINC, code="11331-6", display="History of Alcohol use",
                   text="Alcohol use")
EMERGENCY_CONTACT = fs.Coded(system=ROLE_CODE, code="EMC", display="emergency contact",
                             text="Emergency contact")
#: The demo doctor (demo.doctor, provider 3): every past visit is theirs, and they sign its note.
DOCTOR_USER = sid(DEMO_USER, 3)
DOCTOR = sid(PRACTITIONER, 3)
FRONT_DESK_USER, MA_USER = sid(DEMO_USER, 1), sid(DEMO_USER, 2)
#: Where past visits happened: the main office, the demo doctor's schedule there, exam 1.
MAIN_OFFICE, DOCTOR_SCHEDULE, EXAM_ROOM = sid(SITE, 11), sid(SCHEDULE, 31), sid(ROOM, 11)
FOLLOW_UP_TYPE = sid(VISIT, 2)              # the starter's FU visit type
#: The demo admin (demo.admin), who restricts a chart.
ADMIN_USER = sid(DEMO_USER, 4)
#: The practice's prescribers, as the medication notes name them (the starter's providers).
DR_BENNETT = "Dr. Rachel Bennett (this practice)"
DR_GREENE = "Dr. Thomas Greene (this practice)"
NP_OKAFOR = "Grace Okafor, NP (this practice)"
RESTRICT_REASON = "Restricted at the patient's request"


def icd(code: str, display: str) -> fs.Coded:
    return fs.Coded(system=ICD10, code=code, display=display, text=display)


def rx(code: str, display: str) -> fs.Coded:
    return fs.Coded(system=RXNORM, code=code, display=display, text=display)


def sct(code: str, display: str) -> fs.Coded:
    return fs.Coded(system=SNOMED, code=code, display=display, text=display)


def cvx(code: str, display: str) -> fs.Coded:
    return fs.Coded(system=systems.CVX, code=code, display=display, text=display)


def role(code: str, display: str) -> fs.Coded:
    return fs.Coded(system=ROLE_CODE, code=code, display=display, text=display)


# ------------------------------------------------------------------------- the codes, once each
I10 = icd("I10", "Essential (primary) hypertension")
E11_9 = icd("E11.9", "Type 2 diabetes mellitus without complications")
E78_5 = icd("E78.5", "Hyperlipidemia, unspecified")
Z87_891 = icd("Z87.891", "Personal history of nicotine dependence")
M54_50 = icd("M54.50", "Low back pain, unspecified")
G89_29 = icd("G89.29", "Other chronic pain")
J45_40 = icd("J45.40", "Moderate persistent asthma, uncomplicated")
J30_2 = icd("J30.2", "Other seasonal allergic rhinitis")
C50_912 = icd("C50.912", "Malignant neoplasm of unspecified site of left female breast")
Z92_3 = icd("Z92.3", "Personal history of irradiation")
Z79_811 = icd("Z79.811", "Long term (current) use of aromatase inhibitors")
G43_009 = icd("G43.009", "Migraine without aura, not intractable, without status "
                        "migrainosus")
J44_9 = icd("J44.9", "Chronic obstructive pulmonary disease, unspecified")
J44_1 = icd("J44.1", "Chronic obstructive pulmonary disease with (acute) exacerbation")
M17_0 = icd("M17.0", "Bilateral primary osteoarthritis of knee")
NEVER_SMOKED = sct("266919005", "Never smoked tobacco")
EX_SMOKER = sct("8517006", "Ex-smoker")
OCCASIONAL_DRINKER = sct("228276006", "Occasional drinker")
NON_DRINKER = sct("105542008", "Non-drinker")


@dataclass(frozen=True)
class PastVisit:
    day: dt.date
    reason: str                               # the chief complaint
    subjective: str
    objective: str
    assessment: str
    plan: str
    instructions: str
    diagnoses: tuple[fs.Coded, ...]
    #: The revisit the doctor asks for, in months, when it isn't the time to the next visit,
    #: rounded (Robert Miller's November 2024 "6 months", seen in 7; his June 2025 recheck in 3
    #: months, which he missed: the next visit is in December). It is booked as the next visit,
    #: or, on the last visit, as the demo day's (his September 2026 "about 3 months", whatever
    #: the reset day).
    revisit_months: int | None = None

    @property
    def start(self) -> dt.datetime:           # 09:30 at the clinic (San Jose), all year
        return dt.datetime.combine(self.day, dt.time(9, 30), tzinfo=CLINIC_ZONE)


@dataclass(frozen=True)
class Problem:
    code: fs.Coded
    onset: str                                # PartialDate
    note: str


@dataclass(frozen=True)
class Allergy:
    code: fs.Coded                            # an RxNorm ingredient
    type: str                                 # allergy | intolerance
    criticality: str
    manifestation: fs.Coded
    severity: str
    description: str
    onset: dt.date
    note: str


@dataclass(frozen=True)
class Medication:
    product: fs.Coded                         # an RxNorm product
    sig: str                                  # dose, route and frequency
    started: dt.date
    prescriber: str
    why: str
    ended: dt.date | None = None              # stopped at that visit, for stop_reason
    stop_reason: str | None = None
    #: Written in the clinic as a signed prescription (``cohort.py``: Robert Miller's metformin,
    #: demo data pack 2), so the history doesn't record it as reported: nothing is on the list
    #: twice, as for Linda's (``History.prescribed``).
    prescribed_in_clinic: bool = False

    @property
    def reported(self) -> bool:
        """Recorded by the history as a reported list entry (not written in the clinic)."""
        return not self.prescribed_in_clinic

    @property
    def status(self) -> str:
        return "stopped" if self.ended else "active"

    @property
    def note(self) -> str:
        stopped = f" Stopped {self.ended.isoformat()}: {self.stop_reason}" if self.ended else ""
        return (f"Started {self.started.isoformat()}. Prescriber: {self.prescriber}. "
                f"{self.why}{stopped}")


@dataclass(frozen=True)
class Relative:
    relationship: fs.Coded
    sex: str
    condition: fs.Coded
    onset_age: int
    deceased: bool
    note: str
    contributed_to_death: bool = False        # the condition, to this relative's death


@dataclass(frozen=True)
class Surgery:
    code: fs.Coded
    performed: str                            # PartialDate
    body_site: fs.Coded
    note: str


@dataclass(frozen=True)
class Exam:
    """A coded exam or procedure (a Procedure, not surgical history): at the past visit of its
    day, by the demo doctor, or, with no visit that day, at an outside practice."""
    code: fs.Coded                            # SNOMED CT
    day: dt.date
    note: str
    outcome: str
    text: str | None = None                   # the name the screens show, if not the display


@dataclass(frozen=True)
class Vaccine:
    """A completed Immunization: given at the past visit of its day, or, with no visit that
    day, outside the practice (not a primary source)."""
    code: fs.Coded                            # CVX
    day: dt.date
    note: str


@dataclass(frozen=True)
class History:
    visits: tuple[PastVisit, ...]
    problems: tuple[Problem, ...]
    allergies: tuple[Allergy, ...]
    medications: tuple[Medication, ...]
    family: tuple[Relative, ...]
    smoking: fs.Coded
    alcohol: fs.Coded
    surgeries: tuple[Surgery, ...]
    height_in: Decimal
    #: Each visit asks for a revisit, booked as the next visit. After the last one it is the
    #: demo-day appointment, or, for a patient with none, declined: (months, the reason).
    last_follow_up: tuple[int, str] | None = None
    #: The medications are signed prescriptions (``linda.py``), not reported list entries, so
    #: the history records none of them and nothing is on the list twice (Minalini, #85).
    prescribed: bool = False
    #: Coded exams and procedures, and immunizations: what the care-gap rules read.
    exams: tuple[Exam, ...] = ()
    vaccines: tuple[Vaccine, ...] = ()


# ---------------------------------------------------------------- the vitals trends, one table
@dataclass(frozen=True)
class Reading:
    """One set of vitals: at a past visit (the visit's day), or at a nurse check between visits,
    recorded on its own. Blood pressure is one Observation with two components."""
    day: dt.date
    bp: tuple[int, int]                       # systolic, diastolic mm[Hg]
    heart_rate: int                           # /min
    weight_lb: Decimal                        # [lb_av] (D69: as entered)
    spo2: int | None = None                   # % at rest; asthma and COPD only
    temperature_f: Decimal | None = None      # [degF]; taken at visits only
    respiratory_rate: int | None = None       # /min; taken at visits only


def r(day: str, bp: str, heart_rate: int, weight: str, spo2: int | None = None,
      temperature: str | None = None, rr: int | None = None) -> Reading:
    systolic, diastolic = bp.split("/")
    return Reading(dt.date.fromisoformat(day), (int(systolic), int(diastolic)), heart_rate,
                   Decimal(weight), spo2, Decimal(temperature) if temperature else None, rr)


#: Six to eight readings in the year before the demo for each history patient, oldest first, so the
#: trend screens have a line to draw. Synthetic, fitted to each condition for the clinical review to
#: adjust: Robert Miller's blood pressure falls to goal and his weight with it; Linda Thompson's
#: weight drifts down; James Wilson's oxygen saturation rises on his controller; Patricia Davis's
#: weight creeps up on anastrozole; David Nguyen's heart rate and blood pressure fall on
#: propranolol; Maria Gonzalez's saturation dips with her February exacerbation and recovers after
#: rehabilitation. A visit's day must have a reading (a test checks). Robert Miller's also start
#: two years earlier, at his 2023 to 2025 visits: blood pressure and weight drift up after he
#: retires, then fall on treatment from December 2025.
VITALS: dict[int, tuple[Reading, ...]] = {
    2: (r("2023-11-14", "132/82", 74, "204", temperature="98.4", rr=16),
        r("2024-05-21", "134/84", 75, "207", temperature="98.2", rr=16),
        r("2024-11-19", "138/86", 76, "210", temperature="98.4", rr=16),
        r("2025-06-10", "144/88", 77, "213", temperature="98.3", rr=16),
        r("2025-12-09", "148/90", 78, "212", temperature="98.4", rr=16),
        r("2026-01-20", "144/88", 77, "211"),
        r("2026-03-10", "140/86", 76, "208", temperature="98.2", rr=16),
        r("2026-04-28", "136/84", 75, "206"),
        r("2026-06-16", "132/82", 74, "204", temperature="98.4", rr=16),
        r("2026-08-04", "130/80", 73, "202"),
        r("2026-09-15", "128/78", 72, "201", temperature="98.3", rr=16),
        r("2026-10-27", "126/76", 72, "200")),
    3: (r("2025-11-18", "126/80", 74, "176", temperature="98.4", rr=16),
        r("2026-01-06", "125/79", 73, "175"),
        r("2026-02-24", "124/78", 72, "174", temperature="98.2", rr=16),
        r("2026-04-07", "123/78", 71, "173"),
        r("2026-06-02", "122/78", 70, "172", temperature="98.5", rr=16),
        r("2026-07-21", "124/79", 71, "171"),
        r("2026-09-29", "128/82", 76, "171", temperature="98.4", rr=16)),
    4: (r("2025-12-02", "122/78", 76, "186", spo2=95, temperature="98.6", rr=18),
        r("2026-01-13", "120/76", 74, "186", spo2=97),
        r("2026-03-31", "120/76", 72, "185", spo2=97, temperature="98.4", rr=18),
        r("2026-05-12", "118/74", 70, "184", spo2=98),
        r("2026-08-11", "118/76", 70, "184", spo2=98, temperature="98.3", rr=18),
        r("2026-10-06", "118/76", 68, "183", spo2=98)),
    5: (r("2026-01-13", "130/82", 72, "148", temperature="98.4", rr=16),
        r("2026-03-03", "126/80", 70, "149"),
        r("2026-04-21", "128/80", 70, "149", temperature="98.2", rr=16),
        r("2026-07-28", "126/80", 68, "150", temperature="98.4", rr=16),
        r("2026-09-01", "124/78", 68, "150"),
        r("2026-10-20", "128/78", 70, "151", temperature="98.3", rr=16)),
    6: (r("2025-12-16", "124/80", 74, "165", temperature="98.4", rr=16),
        r("2026-01-20", "120/78", 66, "166"),
        r("2026-04-14", "116/74", 62, "166", temperature="98.2", rr=16),
        r("2026-06-09", "116/74", 61, "165"),
        r("2026-08-25", "114/72", 60, "165", temperature="98.5", rr=16),
        r("2026-10-13", "114/72", 60, "164")),
    7: (r("2025-11-25", "124/76", 82, "158", spo2=94, temperature="98.4", rr=18),
        r("2026-01-08", "122/74", 80, "157", spo2=93),
        r("2026-02-17", "132/80", 96, "156", spo2=89, temperature="99.1", rr=24),
        r("2026-03-03", "124/76", 84, "156", spo2=92),
        r("2026-05-19", "122/74", 80, "157", spo2=94, temperature="98.2", rr=18),
        r("2026-07-14", "120/72", 76, "158", spo2=95),
        r("2026-09-08", "122/74", 78, "158", spo2=94, temperature="98.4", rr=18)),
}


# ------------------------------------------------------------------ the history, one per patient
HISTORY: dict[int, History] = {
    2: History(  # Robert Miller, 68: type 2 diabetes and hypertension, improving on treatment
        # Three years, the clinician AI workspace's story (~/shri-notes/robert-miller-story.md,
        # Vimal on #85, 1 Dec 2026; self-reviewed from public sources, not a clinician review).
        visits=(
            PastVisit(dt.date(2023, 11, 14), "Annual diabetes review",
                      "Feels well. Taking metformin, lisinopril and atorvastatin every day. No "
                      "chest pain, no foot numbness or sores.",
                      "Heart regular, lungs clear, no edema. Comprehensive diabetic foot exam: "
                      "skin intact, pedal pulses present, monofilament sensation normal in both "
                      "feet.",
                      "Type 2 diabetes on metformin. Hypertension. Hyperlipidemia on "
                      "atorvastatin 20 mg. Foot exam normal.",
                      "Continue metformin 500 mg twice daily, lisinopril 10 mg and atorvastatin "
                      "20 mg. HbA1c, lipid panel, basic metabolic panel, urine albumin/creatinine "
                      "ratio and blood count today. Revisit in 6 months.",
                      "Same medicines. Look at your feet every day and call about any sore.",
                      (E11_9, I10, E78_5)),
            PastVisit(dt.date(2024, 5, 21), "Six-month diabetes check",
                      "No new symptoms. Taking his medicines every day.",
                      "Heart regular, lungs clear, no edema.",
                      "Type 2 diabetes, stable. Hypertension, stable.",
                      "Continue metformin, lisinopril and atorvastatin. HbA1c today. Diabetic "
                      "eye exam referral. Revisit in 6 months.",
                      "Same medicines.",
                      (E11_9, I10)),
            PastVisit(dt.date(2024, 11, 19), "Annual diabetes review",
                      "Retired from full-time work in the summer and now works part time; less "
                      "active, and his weight is up. Dilated eye exam 24 Sep 2024: no "
                      "retinopathy.",
                      "Weight 210 lb, up from 207 in May. Heart regular, lungs clear, no edema.",
                      "Type 2 diabetes. Hypertension. Hyperlipidemia on atorvastatin 20 mg. "
                      "Weight gain after retirement.",
                      "Pneumococcal conjugate vaccine (PCV20) given. HbA1c, lipid panel, basic "
                      "metabolic panel, urine albumin/creatinine ratio and blood count today. "
                      "Diet and activity reviewed. Kidney ultrasound (diabetes and "
                      "hypertension). Revisit in 6 months, with HbA1c, basic metabolic panel and "
                      "urine albumin/creatinine ratio that morning.",
                      "Same medicines. Walk most days.",
                      (E11_9, I10, E78_5), revisit_months=6),
            PastVisit(dt.date(2025, 6, 10), "Six-month diabetes check",
                      "Feels well. Snacking more since retiring. Taking his medicines every "
                      "day. Right forefoot ache after long walks for a month; no numbness or "
                      "sores.",
                      "Heart regular, lungs clear, no edema.",
                      "Type 2 diabetes. HbA1c 7.6%, slightly above goal: diet, recheck in 3 "
                      "months. Hypertension.",
                      "Continue metformin, lisinopril and atorvastatin. Diet review. Right foot "
                      "X-ray. Revisit in 3 months, with HbA1c, lipid panel, metabolic panel and "
                      "blood count that morning.",
                      "Cut down on snacks between meals. Same medicines.",
                      (E11_9, I10), revisit_months=3),
            PastVisit(dt.date(2025, 12, 9), "Diabetes and blood pressure follow-up",
                      "Home blood pressure not checked recently. Missed the September recheck. "
                      "Misses atorvastatin some evenings. Eating out more over the holidays. No "
                      "chest pain, no foot numbness. Taking metformin and lisinopril every day.",
                      "Alert, no distress. Heart regular, lungs clear. HbA1c 7.9% (lab).",
                      "Type 2 diabetes above goal. Hypertension above goal. Hyperlipidemia on "
                      "atorvastatin.",
                      "Increase metformin by 500 mg a week to 1,000 mg twice daily. GLP-1 RA or "
                      "SGLT2 inhibitor discussed; he prefers to titrate metformin first. Diet "
                      "review; walk 30 minutes five days a week. Home blood pressure log. "
                      "Revisit in 3 months.",
                      "Take metformin 2 tablets twice a day with meals. Write down your blood "
                      "pressure each morning and bring the log.",
                      (E11_9, I10, E78_5)),
            PastVisit(dt.date(2026, 3, 10), "Three-month diabetes and blood pressure check",
                      "Log averages 142/88. Mild stomach upset on the higher metformin dose, "
                      "now settled. Walking three days a week. Now taking atorvastatin every "
                      "day.",
                      "Heart regular, lungs clear, no edema. Point-of-care A1c 7.4%.",
                      "Diabetes improving. Hypertension still above goal.",
                      "Increase lisinopril to 20 mg once daily. Basic metabolic panel in two "
                      "weeks at the outside lab. Revisit in 3 months.",
                      "Take lisinopril 2 tablets once a day. Keep the blood pressure log.",
                      (E11_9, I10)),
            PastVisit(dt.date(2026, 6, 16), "Diabetes and blood pressure follow-up",
                      "Log averages 132/82. Potassium and creatinine normal after the dose "
                      "change. Walking most days.",
                      "Heart regular, lungs clear, no edema. HbA1c 7.2% (lab). LDL 92 mg/dL.",
                      "Diabetes near goal. Hypertension improving. LDL 92 on 20 mg.",
                      "Increase atorvastatin to 40 mg at bedtime (high intensity). Diabetic eye "
                      "exam referral. Revisit in 3 months.",
                      "Take atorvastatin 40 mg at bedtime. Book the eye exam.",
                      (E11_9, I10, E78_5)),
            PastVisit(dt.date(2026, 9, 15), "Quarterly diabetes and blood pressure visit",
                      "Log averages 126/78. Eye exam not booked yet; last one September 2024. "
                      "Feels well.",
                      "Heart regular, lungs clear. Point-of-care A1c 7.1%. LDL 81 mg/dL.",
                      "Type 2 diabetes at goal (under 7.5% for age). Hypertension at goal. LDL "
                      "improved on atorvastatin 40 mg.",
                      "Continue metformin, lisinopril and atorvastatin. Not yet vaccinated this "
                      "season. Revisit in about 3 months.",
                      "Same medicines. Next visit in about three months.",
                      (E11_9, I10), revisit_months=3),
        ),
        problems=(
            Problem(I10, "2015", "Home readings 120s to 130s over 70s to 80s since lisinopril "
                                 "20 mg (March 2026)."),
            Problem(E11_9, "2018", "Point-of-care A1c 7.1% in September 2026; goal under 7.5%. "
                                   "No retinopathy at the last eye exam (September 2024)."),
            Problem(E78_5, "2016", "LDL 81 mg/dL in September 2026 on atorvastatin 40 mg; 92 on "
                                   "20 mg in June."),
            Problem(Z87_891, "2005", "Quit smoking in 2005 after about 25 pack-years."),
        ),
        allergies=(
            Allergy(rx("723", "amoxicillin"), "allergy", "low",
                    sct("247472004", "Hives"), "moderate",
                    "Itchy hives over the trunk within hours of the first dose.",
                    dt.date(1979, 6, 1),
                    "Given for strep throat at age 20. Treat as a penicillin allergy. Has taken "
                    "cephalexin since without a reaction."),
        ),
        medications=(
            Medication(rx("861007", "metFORMIN HCl 500 MG Oral Tablet"),
                       "1,000 mg (2 tablets) by mouth twice daily with meals",
                       dt.date(2018, 5, 14), DR_GREENE,
                       "For type 2 diabetes; increased to 1,000 mg twice daily on 2025-12-09.",
                       prescribed_in_clinic=True),
            Medication(rx("314076", "lisinopril 10 MG Oral Tablet"),
                       "20 mg (2 tablets) by mouth once daily",
                       dt.date(2015, 9, 3), DR_GREENE,
                       "For hypertension; increased to 20 mg on 2026-03-10 by "
                       f"{DR_BENNETT}."),
            Medication(rx("617310", "atorvastatin calcium 20 MG Oral Tablet"),
                       "20 mg (1 tablet) by mouth at bedtime",
                       dt.date(2016, 11, 8), DR_GREENE, "For hyperlipidemia.",
                       ended=dt.date(2026, 6, 16),
                       stop_reason=f"increased to 40 mg by {DR_BENNETT} (LDL 92 on 20 mg)."),
            Medication(rx("617311", "atorvastatin calcium 40 MG Oral Tablet"),
                       "40 mg (1 tablet) by mouth at bedtime",
                       dt.date(2026, 6, 16), DR_BENNETT,
                       "For hyperlipidemia; increased from 20 mg (LDL 92 on 20 mg)."),
        ),
        family=(
            Relative(role("FTH", "father"), "male",
                     icd("I21.9", "Acute myocardial infarction, unspecified"), 62, True,
                     "Died of a heart attack at 62.", contributed_to_death=True),
            Relative(role("MTH", "mother"), "female", E11_9, 55, False,
                     "Living, 88, diet-controlled diabetes."),
        ),
        smoking=EX_SMOKER, alcohol=OCCASIONAL_DRINKER,
        surgeries=(
            Surgery(sct("80146002", "Appendectomy"), "1985", sct("66754008", "Appendix"),
                    "Open appendectomy for appendicitis; no complications."),
        ),
        height_in=Decimal("70"),
        exams=(
            Exam(sct("401191002", "Diabetic foot examination"), dt.date(2023, 11, 14),
                 "Comprehensive foot exam: skin intact, pedal pulses present, monofilament "
                 "sensation normal in both feet.", "Normal foot exam"),
            Exam(sct("36228007", "Ophthalmic examination and evaluation"), dt.date(2024, 9, 24),
                 "Dilated eye exam at an outside eye practice: no diabetic retinopathy in "
                 "either eye.", "No diabetic retinopathy", text="Dilated eye exam"),
            Exam(sct("73761001", "Colonoscopy"), dt.date(2019, 4, 16),
                 "Screening colonoscopy at an outside gastroenterology practice: normal. Next "
                 "in 2029.", "Normal colonoscopy"),
        ),
        vaccines=(
            Vaccine(cvx("135", "Influenza, high-dose, trivalent, PF"), dt.date(2025, 10, 7),
                    "High-dose influenza vaccine (a product for 65 and older), 2025-26 "
                    "season; given outside the practice."),
            Vaccine(cvx("216", "Pneumococcal conjugate PCV20, polysaccharide CRM197 "
                               "conjugate, adjuvant, PF"), dt.date(2024, 11, 19),
                    "PCV20: one dose completes the pneumococcal series."),
        ),
    ),
    3: History(  # Linda Thompson, 57: chronic low back pain
        visits=(
            PastVisit(dt.date(2025, 11, 18), "Low back pain, worse after lifting at work",
                      "Two weeks of aching lower back pain after lifting pallets, worse when "
                      "bending, no leg pain, numbness, weakness, or bladder or bowel change.",
                      "Tender lumbar paraspinal muscles. Straight-leg raise negative both "
                      "sides. Strength, reflexes and sensation normal in both legs.",
                      "Acute on chronic mechanical low back pain; no red flags.",
                      "Naproxen 500 mg twice daily with food for two weeks, then as needed. "
                      "Physical therapy referral. Work note: no lifting over 20 lb for two "
                      "weeks.",
                      "Take naproxen with food. Heat and gentle stretching. Come back sooner "
                      "for leg weakness, numbness, or bladder or bowel changes.",
                      (M54_50,)),
            PastVisit(dt.date(2026, 2, 24), "Back pain follow-up",
                      "Six physical therapy sessions helped by about half. Night muscle spasm "
                      "wakes her twice a week.",
                      "Mild paraspinal tenderness, full strength, straight-leg raise negative.",
                      "Chronic low back pain, improving with therapy; nocturnal muscle spasm.",
                      "Cyclobenzaprine 10 mg at bedtime as needed. Continue the home exercise "
                      "program.",
                      "Cyclobenzaprine can make you drowsy: take it at bedtime only, and don't "
                      "drive after taking it.",
                      (M54_50, G89_29)),
            PastVisit(dt.date(2026, 6, 2), "Back pain recheck",
                      "Pain 3 out of 10 most days. Using cyclobenzaprine about once a week. "
                      "Back at full duty.",
                      "Normal gait, full range of motion with mild discomfort at the end of "
                      "flexion. Neurological exam normal.",
                      "Chronic low back pain, stable and functional.",
                      "Continue the home exercises and naproxen as needed. Acetaminophen "
                      "first for mild pain.",
                      "Try acetaminophen first; keep naproxen for worse days.",
                      (G89_29, M54_50)),
            PastVisit(dt.date(2026, 9, 29), "Back pain flare after moving house",
                      "Flare for five days after moving boxes; no leg symptoms. Improving with "
                      "heat and rest.",
                      "Paraspinal spasm on the right; straight-leg raise negative; neurological "
                      "exam normal.",
                      "Flare of chronic low back pain; no red flags.",
                      "Naproxen twice daily for one week, cyclobenzaprine at night as needed, "
                      "restart the therapy exercises. Omeprazole 20 mg once daily to protect "
                      "the stomach while she uses naproxen; 60 days, two refills, sent to her "
                      "pharmacy. Revisit in November.",
                      "Short course of naproxen with food. Take omeprazole every morning "
                      "before breakfast. Restart your exercises when the spasm settles.",
                      (M54_50, G89_29)),
        ),
        problems=(
            Problem(M54_50, "2023", "Mechanical low back pain since a lifting injury at work; "
                                    "no radicular symptoms."),
            Problem(G89_29, "2024", "Chronic low back pain managed with exercise, naproxen "
                                    "and cyclobenzaprine; avoids opioids."),
        ),
        allergies=(
            Allergy(rx("2670", "codeine"), "intolerance", "low",
                    sct("422587007", "Nausea"), "moderate",
                    "Nausea and vomiting within an hour of each dose.",
                    dt.date(2018, 4, 10),
                    "After codeine for dental pain. Prefers to avoid opioids."),
        ),
        medications=(
            Medication(rx("198014", "naproxen 500 MG Oral Tablet"),
                       "500 mg (1 tablet) by mouth twice daily with food as needed for back pain",
                       dt.date(2025, 11, 18), DR_BENNETT, "For low back pain."),
            Medication(rx("828348", "cyclobenzaprine HCl 10 MG Oral Tablet"),
                       "10 mg (1 tablet) by mouth at bedtime as needed for muscle spasm",
                       dt.date(2026, 2, 24), DR_BENNETT, "For night muscle spasm."),
            Medication(rx("198440", "acetaminophen 500 MG Oral Tablet"),
                       "1,000 mg (2 tablets) by mouth every 8 hours as needed for pain; no more "
                       "than 3,000 mg a day",
                       dt.date(2024, 3, 5), NP_OKAFOR, "First choice for mild back pain."),
        ),
        family=(
            Relative(role("MTH", "mother"), "female",
                     icd("M17.9", "Osteoarthritis of knee, unspecified"), 60, False,
                     "Living, 81; knee replacement at 70."),
            Relative(role("FTH", "father"), "male", I10, 45, True,
                     "Died at 74 of pneumonia; hypertension from his 40s."),
        ),
        smoking=NEVER_SMOKED, alcohol=NON_DRINKER,
        surgeries=(
            Surgery(sct("11466000", "Cesarean section"), "1996-05", sct("35039007", "Uterus"),
                    "Low transverse cesarean delivery; no complications."),
        ),
        height_in=Decimal("65"),
        prescribed=True,
    ),
    4: History(  # James Wilson, 45: asthma
        visits=(
            PastVisit(dt.date(2025, 12, 2), "Asthma follow-up, cough at night",
                      "Night cough three times a week and albuterol use most days since a "
                      "cold in October. No fever.",
                      "Scattered expiratory wheeze, no distress, speaking full sentences. "
                      "Peak flow 410 L/min (predicted 560).",
                      "Moderate persistent asthma, not well controlled.",
                      "Start fluticasone/salmeterol 250/50 one inhalation twice daily. "
                      "Albuterol as needed. Inhaler technique reviewed. Revisit in 4 months.",
                      "Use the purple inhaler twice every day, even when well, and rinse your "
                      "mouth after. Use albuterol only for symptoms.",
                      (J45_40,)),
            PastVisit(dt.date(2026, 3, 31), "Asthma and spring allergies",
                      "Night cough gone. Sneezing and itchy eyes since mid-March; mild "
                      "wheeze with pollen.",
                      "Pale swollen nasal turbinates, clear lungs. Peak flow 500 L/min.",
                      "Moderate persistent asthma, improved; seasonal allergic rhinitis.",
                      "Add montelukast 10 mg each evening for the season. Continue "
                      "fluticasone/salmeterol.",
                      "Take montelukast each evening. Tell us about any mood or sleep changes.",
                      (J45_40, J30_2)),
            PastVisit(dt.date(2026, 8, 11), "Asthma check",
                      "No night symptoms, albuterol about once a month. Asthma Control Test "
                      "score 22.",
                      "Lungs clear. Peak flow 530 L/min.",
                      "Moderate persistent asthma, well controlled.",
                      "Continue the controller and montelukast. Influenza vaccine in the fall. "
                      "Annual physical in November.",
                      "Keep using your daily inhaler. Get your flu shot this fall.",
                      (J45_40,)),
        ),
        problems=(
            Problem(J45_40, "1990", "Childhood asthma, mild intermittent for years; moderate "
                                    "persistent since late 2025, on a daily controller from "
                                    "December 2025. Aspirin causes wheezing: avoid NSAIDs."),
            Problem(J30_2, "2000", "Spring pollen allergy; montelukast in season."),
        ),
        allergies=(
            Allergy(rx("1191", "aspirin"), "allergy", "high",
                    sct("56018004", "Wheezing"), "severe",
                    "Wheezing and chest tightness within an hour; needed a nebulizer in the "
                    "emergency department.",
                    dt.date(2012, 8, 20),
                    "Avoid aspirin and other NSAIDs (aspirin-exacerbated respiratory disease "
                    "suspected)."),
        ),
        medications=(
            Medication(rx("896209", "fluticasone propionate/salmeterol 250/50 MCG/INHAL Dry "
                                    "Powder Inhaler, 60 Blisters"),
                       "1 inhalation by mouth twice daily; rinse the mouth after use",
                       dt.date(2025, 12, 2), DR_BENNETT, "Asthma controller."),
            Medication(rx("801092", "albuterol 90 MCG/INHAL Metered Dose Inhaler, 60 ACTUAT, "
                                    "generic for Ventolin"),
                       "2 puffs by mouth every 4 to 6 hours as needed for wheeze or shortness "
                       "of breath",
                       dt.date(2010, 4, 1), "outside prescriber (previous practice)",
                       "Asthma reliever."),
            Medication(rx("200224", "montelukast sodium 10 MG Oral Tablet"),
                       "10 mg (1 tablet) by mouth every evening",
                       dt.date(2026, 3, 31), DR_BENNETT,
                       "For seasonal allergic rhinitis with asthma."),
        ),
        family=(
            Relative(role("MTH", "mother"), "female",
                     icd("J45.909", "Unspecified asthma, uncomplicated"), 10, False,
                     "Living, 72; asthma since childhood."),
            Relative(role("FTH", "father"), "male", I10, 50, False, "Living, 76."),
        ),
        smoking=NEVER_SMOKED, alcohol=OCCASIONAL_DRINKER,
        surgeries=(
            Surgery(sct("173422009", "Tonsillectomy"), "1989",
                    sct("75573002", "Palatine tonsil"), "For recurrent tonsillitis, age 8."),
        ),
        height_in=Decimal("71"),
    ),
    5: History(  # Patricia Davis, 61: breast cancer survivor, oncology follow-up
        visits=(
            PastVisit(dt.date(2026, 1, 13), "Survivorship visit, joint aches",
                      "Aching hands and knees in the morning for three months, about 20 "
                      "minutes. Taking anastrozole daily. No breast changes, no bone pain, no "
                      "weight loss.",
                      "Breasts: healed left lumpectomy scar, no masses, no axillary nodes. "
                      "Joints: no swelling or redness.",
                      "History of left breast cancer on adjuvant anastrozole; arthralgia from "
                      "the aromatase inhibitor.",
                      "Acetaminophen as needed, daily walking. Continue anastrozole as oncology "
                      "advised. Mammogram due in April.",
                      "Acetaminophen up to 2 tablets three times a day for aches. Keep taking "
                      "anastrozole every day.",
                      (C50_912, Z79_811)),
            PastVisit(dt.date(2026, 4, 21), "Follow-up after mammogram",
                      "Diagnostic mammogram on 7 April 2026 (outside imaging): BI-RADS 2, no "
                      "evidence of malignancy. Joint aches better with walking.",
                      "No breast masses or nodes. No edema of the left arm.",
                      "No recurrence. Aromatase-inhibitor arthralgia, improving.",
                      "Bone density scan ordered (on anastrozole). Continue current plan.",
                      "Book the bone density scan.",
                      (C50_912, Z79_811)),
            PastVisit(dt.date(2026, 7, 28), "Bone density results",
                      "Bone density scan on 9 July 2026: osteopenia, lowest T-score -1.8 at "
                      "the left hip. No fractures. Little dairy in her diet.",
                      "Normal exam; no spinal tenderness.",
                      "Osteopenia on anastrozole; history of breast cancer, no recurrence.",
                      "Calcium 600 mg with vitamin D3 400 units twice daily, weight-bearing "
                      "exercise. Repeat the scan in two years.",
                      "Take calcium with vitamin D twice a day with meals.",
                      (C50_912, Z79_811)),
            PastVisit(dt.date(2026, 10, 20), "Review of the oncology follow-up",
                      "Seen by her oncologist on 6 October 2026: no evidence of disease; "
                      "anastrozole extended to seven years in total (to September 2028).",
                      "Normal breast and lymph node exam.",
                      "Breast cancer survivor, no evidence of recurrence, on extended "
                      "anastrozole.",
                      "Continue anastrozole, calcium and vitamin D. Mammogram April 2027. "
                      "Oncology every 6 months.",
                      "Same medicines. Next mammogram in April.",
                      (C50_912, Z79_811)),
        ),
        problems=(
            Problem(C50_912, "2021-03", "Left breast invasive ductal carcinoma, stage IA, ER and "
                                      "PR positive, HER2 negative. Lumpectomy and sentinel node "
                                      "biopsy April 2021, then radiation. No recurrence."),
            Problem(Z92_3, "2021-06", "Whole-breast radiation to the left breast, completed "
                                      "July 2021."),
            Problem(Z79_811, "2021-09", "Anastrozole since September 2021, extended to seven "
                                        "years by oncology (to September 2028)."),
        ),
        allergies=(
            Allergy(rx("10180", "sulfamethoxazole"), "allergy", "low",
                    sct("271807003", "Skin rash"), "moderate",
                    "Itchy red rash over the trunk and arms on day five.",
                    dt.date(2014, 9, 15),
                    "With trimethoprim-sulfamethoxazole for a urinary tract infection."),
        ),
        medications=(
            Medication(rx("199224", "anastrozole 1 MG Oral Tablet"),
                       "1 mg (1 tablet) by mouth once daily",
                       dt.date(2021, 9, 1), "outside oncology practice",
                       "Adjuvant therapy after breast cancer; planned to September 2028."),
            Medication(rx("198440", "acetaminophen 500 MG Oral Tablet"),
                       "1,000 mg (2 tablets) by mouth every 8 hours as needed for joint aches; "
                       "no more than 3,000 mg a day",
                       dt.date(2026, 1, 13), DR_BENNETT, "For aromatase-inhibitor joint aches."),
            Medication(rx("428485", "calcium 600 MG / vitamin D3 10 MCG (400 UNT) Oral Tablet, "
                                    "as calcium carbonate"),
                       "1 tablet by mouth twice daily with meals",
                       dt.date(2026, 7, 28), DR_BENNETT, "For osteopenia on anastrozole."),
        ),
        family=(
            Relative(role("MTH", "mother"), "female",
                     icd("C50.919", "Malignant neoplasm of unspecified site of unspecified "
                                    "female breast"), 58, True,
                     "Breast cancer at 58; died at 66.", contributed_to_death=True),
            Relative(role("SIS", "sister"), "female",
                     icd("C50.919", "Malignant neoplasm of unspecified site of unspecified "
                                    "female breast"), 52, False,
                     "Breast cancer at 52, living; genetic testing negative."),
        ),
        smoking=NEVER_SMOKED, alcohol=OCCASIONAL_DRINKER,
        surgeries=(
            Surgery(sct("392021009", "Lumpectomy of breast"), "2021-04",
                    sct("80248007", "Left breast"),
                    "Lumpectomy with clear margins, for stage IA breast cancer."),
            Surgery(sct("396487001", "Sentinel lymph node biopsy"), "2021-04",
                    sct("68171009", "Axillary lymph node"),
                    "Left axilla, same operation; nodes negative."),
        ),
        height_in=Decimal("64"),
        last_follow_up=(6, "Will book after her next oncology visit, in April 2027."),
    ),
    6: History(  # David Nguyen, 39: migraine (restricted chart)
        visits=(
            PastVisit(dt.date(2025, 12, 16), "Migraine follow-up",
                      "Four to five migraines a month, each lasting most of a day, with "
                      "nausea and light sensitivity; no aura. Sumatriptan works within two "
                      "hours. Missed three workdays last month.",
                      "Neurological exam normal, fundi normal.",
                      "Migraine without aura, frequent enough for prevention.",
                      "Start propranolol 20 mg twice daily. Headache diary. Limit sumatriptan "
                      "to 9 days a month.",
                      "Take propranolol twice a day, every day. Keep the headache diary.",
                      (G43_009,)),
            PastVisit(dt.date(2026, 4, 14), "Migraine prevention check",
                      "Two migraines a month by the diary; no missed work. Slight tiredness on "
                      "propranolol in the first weeks, now gone.",
                      "Neurological exam normal.",
                      "Migraine without aura, improved on propranolol.",
                      "Continue propranolol and sumatriptan as needed. Sleep and caffeine "
                      "habits reviewed.",
                      "Keep regular sleep and meals; they help prevent attacks.",
                      (G43_009,)),
            PastVisit(dt.date(2026, 8, 25), "Migraine follow-up",
                      "One to two mild migraines a month. Sumatriptan used three times since "
                      "the last visit.",
                      "Neurological exam normal.",
                      "Migraine without aura, well controlled.",
                      "No changes. Revisit in 6 months or sooner if attacks increase.",
                      "Same medicines. Call if your headaches change pattern.",
                      (G43_009,)),
        ),
        problems=(
            Problem(G43_009, "2010", "Migraine without aura since college; propranolol "
                                     "prevention since December 2025."),
        ),
        allergies=(
            Allergy(rx("5640", "ibuprofen"), "intolerance", "low",
                    sct("162059005", "Upset stomach"), "mild",
                    "Stomach pain and heartburn after two or three doses.",
                    dt.date(2019, 2, 4), "Tolerates acetaminophen."),
        ),
        medications=(
            Medication(rx("313161", "SUMAtriptan succinate 50 MG Oral Tablet"),
                       "50 mg (1 tablet) by mouth at migraine onset; may repeat once after 2 "
                       "hours; no more than 200 mg a day",
                       dt.date(2016, 6, 20), "outside prescriber (previous practice)",
                       "Migraine treatment."),
            Medication(rx("856457", "propranolol HCl 20 MG Oral Tablet"),
                       "20 mg (1 tablet) by mouth twice daily",
                       dt.date(2025, 12, 16), DR_BENNETT, "Migraine prevention."),
        ),
        family=(
            Relative(role("MTH", "mother"), "female",
                     icd("G43.909", "Migraine, unspecified, not intractable, without status "
                                    "migrainosus"), 20, False, "Living, 64; migraine since 20."),
            Relative(role("FTH", "father"), "male", E11_9, 50, False, "Living, 68."),
        ),
        smoking=NEVER_SMOKED, alcohol=OCCASIONAL_DRINKER,
        surgeries=(
            Surgery(sct("44558001", "Repair of inguinal hernia"), "2015",
                    sct("85119005", "Right inguinal region"),
                    "Laparoscopic repair with mesh; no recurrence."),
        ),
        height_in=Decimal("69"),
        last_follow_up=(6, "Will call to book when the next appointment is due."),
    ),
    7: History(  # Maria Gonzalez, 72: COPD and osteoarthritis
        visits=(
            PastVisit(dt.date(2025, 11, 25), "COPD follow-up and knee pain",
                      "Short of breath climbing one flight of stairs, stable. Uses albuterol "
                      "two or three times a week. Both knees ache after walking, worse in the "
                      "cold.",
                      "Mildly prolonged expiration, no wheeze. Both knees: crepitus, no "
                      "effusion.",
                      "COPD, stable on tiotropium. Bilateral knee osteoarthritis.",
                      "Continue tiotropium and albuterol. Acetaminophen for the knees. "
                      "Pneumococcal vaccine given.",
                      "Use tiotropium every day. Take acetaminophen for knee pain, not "
                      "ibuprofen.",
                      (J44_9, M17_0)),
            PastVisit(dt.date(2026, 2, 17), "Cough and breathlessness after a cold",
                      "Five days of more cough, green sputum and breathlessness after her "
                      "grandson's cold. No chest pain.",
                      "Temperature 99.1 F. Diffuse wheeze, no crackles.",
                      "COPD exacerbation, moderate.",
                      "Prednisone 40 mg daily for 5 days and doxycycline for 5 days (completed). "
                      "Step up from tiotropium to tiotropium/olodaterol 2.5/2.5 mcg, 2 puffs "
                      "once daily (LAMA + LABA after an exacerbation). Albuterol every 4 hours "
                      "while symptomatic. Revisit in 2 weeks if not better.",
                      "Finish the prednisone and antibiotic. Go to the emergency department if "
                      "your breathing gets worse.",
                      (J44_1,)),
            PastVisit(dt.date(2026, 5, 19), "COPD follow-up",
                      "Back to her usual breathing two weeks after the exacerbation. Albuterol "
                      "twice a week.",
                      "Lungs: mildly prolonged expiration, no wheeze.",
                      "COPD, back to baseline. Knee osteoarthritis, stable.",
                      "Continue tiotropium/olodaterol. Pulmonary rehabilitation referral.",
                      "Book pulmonary rehabilitation. Keep walking daily.",
                      (J44_9, M17_0)),
            PastVisit(dt.date(2026, 9, 8), "Knee pain follow-up and flu vaccine",
                      "Finished pulmonary rehabilitation; walks 20 minutes a day. Knees ache "
                      "after longer walks.",
                      "Both knees: crepitus, mild medial joint-line tenderness, no effusion.",
                      "Bilateral knee osteoarthritis, stable. COPD, stable.",
                      "Influenza vaccine given. Physical therapy for the knees. Continue "
                      "acetaminophen. Low-dose CT chest for lung cancer screening.",
                      "Book knee physical therapy. Acetaminophen for knee pain.",
                      (M17_0, J44_9)),
        ),
        problems=(
            Problem(J44_9, "2016", "GOLD 2; FEV1 62% of predicted (2024). One moderate "
                                   "exacerbation in February 2026."),
            Problem(M17_0, "2019", "Both knees; acetaminophen and physical therapy. Avoids "
                                   "NSAIDs."),
            Problem(Z87_891, "2012", "Quit in 2012 after about 40 pack-years."),
        ),
        allergies=(
            Allergy(rx("29046", "lisinopril"), "allergy", "high",
                    sct("41291007", "Angioedema"), "severe",
                    "Swelling of the lips and tongue; treated in the emergency department.",
                    dt.date(2017, 3, 2), "No ACE inhibitors."),
        ),
        medications=(
            Medication(rx("1651274", "tiotropium bromide 2.5 MCG / olodaterol 2.5 MCG per INHAL "
                                     "Metered Dose Inhalation Spray, 60 ACTUAT"),
                       "2 inhalations by mouth once daily",
                       dt.date(2026, 2, 17), DR_BENNETT,
                       "COPD maintenance, stepped up from tiotropium 18 mcg (since 2016-10-04) "
                       "after the February exacerbation."),
            Medication(rx("801092", "albuterol 90 MCG/INHAL Metered Dose Inhaler, 60 ACTUAT, "
                                    "generic for Ventolin"),
                       "2 puffs by mouth every 4 to 6 hours as needed for shortness of breath",
                       dt.date(2016, 10, 4), DR_GREENE, "COPD reliever."),
            Medication(rx("198440", "acetaminophen 500 MG Oral Tablet"),
                       "1,000 mg (2 tablets) by mouth every 8 hours as needed for knee pain; no "
                       "more than 3,000 mg a day",
                       dt.date(2019, 5, 21), NP_OKAFOR, "For knee osteoarthritis."),
        ),
        family=(
            Relative(role("FTH", "father"), "male",
                     icd("C34.90", "Malignant neoplasm of unspecified part of unspecified "
                                   "bronchus or lung"), 65, True,
                     "Lung cancer at 65; died at 67. Smoked.", contributed_to_death=True),
            Relative(role("SIS", "sister"), "female", E11_9, 60, False, "Living, 75."),
        ),
        smoking=EX_SMOKER, alcohol=NON_DRINKER,
        surgeries=(
            Surgery(sct("38102005", "Cholecystectomy"), "2008", sct("28231008", "Gallbladder"),
                    "Laparoscopic, for gallstones."),
        ),
        height_in=Decimal("62"),
        last_follow_up=(3, "Will book after finishing knee physical therapy."),
    ),
}


async def _exists(db: AsyncSession, sql: str, **params: object) -> bool:
    return bool((await db.execute(text(f"SELECT EXISTS ({sql})"), params)).scalar_one())


async def _emergency_contact(store: fs.SqlFhirStore, db: AsyncSession, p: DemoPatient) -> None:
    c = p.emergency
    if c is None:
        return
    await store.create_related_person(db, fs.RelatedPersonIn(
        patient_id=sid(PATIENT, p.n),
        relationships=(EMERGENCY_CONTACT, role(c.relationship, c.relationship_display)),
        names=(fs.Name(use="official", family=c.family, given=(c.given,)),),
        gender=c.gender, birth_date=c.birth_date,
        telecoms=(fs.Telecom(system="phone", value=c.phone, use="mobile", rank=1),
                  fs.Telecom(system="email", value=c.email, use="home", rank=2)),
        addresses=(fs.PostalAddress(lines=(c.street or p.street,), city=home_place(p.n)[0],
                                    state="CA", postal_code=home_place(p.n)[1], use="home"),)))


async def _appointment(db: AsyncSession, patient_id: uuid.UUID, n: int,
                       visit: PastVisit) -> uuid.UUID:
    """The past visit's booking, fulfilled, as check-in and check-out leave one."""
    appointment = M["appointment"](
        id=sid(PAST_APPOINTMENT, n), status="fulfilled", subject_patient_id=patient_id,
        start=visit.start, end=visit.start + dt.timedelta(minutes=20), minutes_duration=20,
        created=visit.start - dt.timedelta(days=21), ext_appointment_type_id=FOLLOW_UP_TYPE,
        ext_schedule_id=DOCTOR_SCHEDULE, ext_facility_id=FACILITY_A)
    appointment.reason = [M["appointment_reason"](id=sid(PA_REASON, n),
                                                  reason_code_text=visit.reason)]
    appointment.participant = [
        M["appointment_participant"](id=sid(PA_PATIENT, n), actor_patient_id=patient_id,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(PA_PROVIDER, n), actor_practitioner_id=DOCTOR,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(PA_LOCATION, n), actor_location_id=MAIN_OFFICE,
                                     required="required", status="accepted")]
    db.add(appointment)
    await db.flush()
    return sid(PAST_APPOINTMENT, n)


async def _step(db: AsyncSession, appointment: uuid.UUID, n: int, i: int, step: str,
                at: dt.datetime, user: uuid.UUID, room: uuid.UUID | None = None) -> None:
    """One visit step, as the front desk, the MA and the doctor record them (insert-only)."""
    db.add(M["visit_flow_event"](id=sid(PA_STEP, n * 10 + i), appointment_id=appointment,
                                 step=step, occurred_at=at, user_id=user, location_id=room,
                                 created_by_user_id=user, updated_by_user_id=user))
    await db.flush()


#: Exact conversions: the international avoirdupois pound and inch.
KG_PER_LB, M_PER_IN = Decimal("0.45359237"), Decimal("0.0254")


def bmi(weight_lb: Decimal, height_in: Decimal) -> Decimal:
    """Body mass index in kg/m2, to one decimal (half up), from the weight and height the MA
    entered (#694): recorded with them, as an MA records it, never computed by the API (D73)."""
    kg, m = weight_lb * KG_PER_LB, height_in * M_PER_IN
    return (kg / (m * m)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _vitals(reading: Reading, height_in: Decimal | None) -> tuple[fs.VitalIn, ...]:
    def measured(kind: str, value: Decimal | int | None, unit: str) -> tuple[fs.VitalIn, ...]:
        return () if value is None else (
            fs.VitalIn(type=kind, value=fs.Measured(Decimal(value), unit)),)

    return ((fs.VitalIn(type="blood-pressure",
                        systolic=fs.Measured(Decimal(reading.bp[0]), "mm[Hg]"),
                        diastolic=fs.Measured(Decimal(reading.bp[1]), "mm[Hg]")),)
            + measured("heart-rate", reading.heart_rate, "/min")
            + measured("body-weight", reading.weight_lb, "[lb_av]")
            + measured("body-height", height_in, "[in_i]")
            + measured("bmi", None if height_in is None else bmi(reading.weight_lb, height_in),
                       "kg/m2")
            + measured("body-temperature", reading.temperature_f, "[degF]")
            + measured("oxygen-saturation", reading.spo2, "%")
            + measured("respiratory-rate", reading.respiratory_rate, "/min"))


async def _visit(store: fs.SqlFhirStore, db: AsyncSession, patient_id: uuid.UUID, n: int,
                 visit: PastVisit, reading: Reading, height_in: Decimal, appointment: uuid.UUID,
                 follow_up: tuple[int, uuid.UUID | None, str | None], *,
                 sign: bool = True) -> uuid.UUID:
    """Check-in to check-out, as the live visit writes it: the encounter, the steps, the room,
    vitals, diagnoses, the signed SOAP note and the follow-up request (booked, or declined).
    ``sign`` False leaves the note a draft, as a doctor who hasn't signed it yet (demo data pack
    2's one unsigned note)."""
    start = visit.start
    await _step(db, appointment, n, 1, "checked-in", start, FRONT_DESK_USER)
    written = await store.create_encounter(db, fs.EncounterIn(
        patient_id=patient_id, facility_id=FACILITY_A, status="arrived", started_at=start,
        appointment_id=appointment, participants=(fs.ParticipantIn(practitioner_id=DOCTOR),),
        reasons=(fs.Coded(text=visit.reason),)))
    encounter = written.id
    roomed = start + dt.timedelta(minutes=10)
    await store.set_encounter_status(db, encounter, "in-progress", at=roomed)
    db.add(M["encounter_location"](id=sid(PA_ROOM, n), encounter_id=encounter,
                                   location_id=EXAM_ROOM, status="completed",
                                   period_start=roomed,
                                   period_end=start + dt.timedelta(minutes=40)))
    await _step(db, appointment, n, 2, "roomed", roomed, MA_USER, EXAM_ROOM)
    await store.record_vitals(db, patient_id, encounter, _vitals(reading, height_in),
                              effective_at=roomed)
    await _step(db, appointment, n, 3, "with-provider", start + dt.timedelta(minutes=15),
                DOCTOR_USER)
    for code in visit.diagnoses:
        await store.add_encounter_diagnosis(db, encounter, fs.DiagnosisIn(code=code))
    note = await store.create_note(db, fs.NoteIn(
        encounter_id=encounter, note_type=PROGRESS_NOTE, title="SOAP progress note",
        template_id=SOAP_TEMPLATE,
        sections=(fs.SectionIn(code="61150-9", title="Subjective",
                               text=f"{visit.reason}. {visit.subjective}"),
                  fs.SectionIn(code="61149-1", title="Objective", text=visit.objective),
                  fs.SectionIn(code="51848-0", title="Assessment", text=visit.assessment),
                  fs.SectionIn(code="18776-5", title="Plan", text=visit.plan),
                  fs.SectionIn(code="69730-0", title="Patient instructions",
                               text=visit.instructions))))
    if sign:
        await _sign_as_imported(db, note.id, note.version, start + dt.timedelta(minutes=40))
    months, booked, declined = follow_up
    db.add(M["encounter_follow_up"](
        id=sid(PA_FOLLOW_UP, n), encounter_id=encounter, patient_id=patient_id,
        interval_value=months, interval_unit="month", appointment_type_id=FOLLOW_UP_TYPE,
        practitioner_id=DOCTOR, note=f"Revisit in {months} months: {visit.reason}.",
        status=follow_up_status(booked, declined), booked_appointment_id=booked,
        status_reason=declined, requested_by_user_id=DOCTOR_USER,
        requested_at=start + dt.timedelta(minutes=35)))
    await db.flush()
    await store.set_encounter_status(db, encounter, "finished",
                                     at=start + dt.timedelta(minutes=40))
    await _step(db, appointment, n, 4, "checked-out", start + dt.timedelta(minutes=45),
                FRONT_DESK_USER)
    return encounter


async def _nurse_visit(store: fs.SqlFhirStore, db: AsyncSession, patient_id: uuid.UUID,
                       reading: Reading, visit_id: uuid.UUID | None = None) -> None:
    """A walk-in nurse check at the main office, as the MA records it under the demo doctor's
    supervision: a short unscheduled visit (D16) with its vitals, no booking and no note.
    Vitals are listed through a visit at the user's facilities, so a reading always has one.
    ``visit_id``: a fixed ID for a check written on its own, found again by a rerun (#694)."""
    await _as_user(db, MA_USER)
    start = _at(reading.day)
    checks = "blood pressure, pulse, weight" + (" and oxygen saturation" if reading.spo2 else "")
    written = await store.create_encounter(db, fs.EncounterIn(
        patient_id=patient_id, facility_id=FACILITY_A, status="arrived", started_at=start,
        participants=(fs.ParticipantIn(practitioner_id=DOCTOR),),   # supervising (incident-to)
        reasons=(fs.Coded(text=f"Nurse visit: {checks} check"),)), _seed_id=visit_id)
    await store.set_encounter_status(db, written.id, "in-progress",
                                     at=start + dt.timedelta(minutes=5))
    await store.record_vitals(db, patient_id, written.id, _vitals(reading, None),
                              effective_at=start + dt.timedelta(minutes=5))
    await store.set_encounter_status(db, written.id, "finished",
                                     at=start + dt.timedelta(minutes=15))
    await _as_user(db, DOCTOR_USER)


def _at(day: dt.date) -> dt.datetime:
    """A nurse check's time: 09:30 at the clinic (San Jose), as the visits."""
    return dt.datetime.combine(day, dt.time(9, 30), tzinfo=CLINIC_ZONE)


def _noon(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(12, 0), tzinfo=CLINIC_ZONE)


IMPORT_REASON = "imported from earlier records"


async def _sign_as_imported(db: AsyncSession, note_id: uuid.UUID, version: int,
                            signed_at: dt.datetime) -> None:
    """A past visit's note, signed at the visit's end (Anand's decision, 12 Nov). The seed's own
    signing, as the migrator behind the seed's environment guard: the store's sign_note always
    signs at the database's now() and offers no other time to any caller. The attester carries
    the content's digest as sign_note's does, and the Provenance is recorded at the real load
    time with the reason "imported from earlier records", so the record says where the time
    came from."""
    note = await fs._locked(db, Composition, note_id, version)
    signer = await fs._practitioner(db)
    note.status, note.date = "final", signed_at
    written = await fs._attest(db, note, signer, "legal", signed_at)
    activity, agent_type, signature_type = fs._SIGNED
    await fs._provenance(db, "Composition", written, activity, agent_type=agent_type,
                         reason=fs.Reason(IMPORT_REASON),
                         signature=(signature_type, await fs._note_digest(db, note)))


async def _record_as_imported(db: AsyncSession, data: fs.MedicationIn, at: dt.datetime,
                              stop_reason: str | None = None) -> None:
    """A medication on the list, recorded at the start of the visit it is linked to (Vimal, #305),
    so its ``recordedAt`` is that visit's, not the load time. The seed's own, as
    ``_sign_as_imported`` is: the store's record_medication always records at the database's
    now(), and a list entry's ``authored_on`` can't change once written
    (``shri_medication_request_guard``), so it is set at the insert. A Provenance, recorded at
    the real load time, says "imported from earlier records". A stopped one (a dose change)
    carries why it stopped in its status reason; the list has no end-date field, so its note
    says when."""
    written = await fs._record_medication(db, data, at, status_reason=stop_reason)
    await fs._provenance(db, "MedicationRequest", written,
                         (systems.V3_DATA_OPERATION, "CREATE", None),
                         reason=fs.Reason(IMPORT_REASON))


def _months(after: dt.date, until: dt.date) -> int:
    return max(1, round((until - after).days / 30.4))


def follow_up_status(booked: uuid.UUID | None, declined: str | None) -> str:
    """A past visit's follow-up request: booked (it names the appointment), declined (with the
    patient's reason), or still open when neither, as the front desk would find it."""
    return "booked" if booked else "declined" if declined else "open"


def last_follow_up(h: History, last: PastVisit, n: int,
                   today_booked: bool) -> tuple[int, uuid.UUID | None, str | None]:
    """The last past visit's follow-up: the history's own (declined, with its reason), else the
    demo-day appointment that books it. When that appointment isn't there (a release added the
    patient to today's list without a reset, and ``demo._appointment`` left the visit out because
    its time was taken; Vimal on #940), the request stays open, so nothing points at a visit that
    doesn't exist."""
    if h.last_follow_up is not None:
        return (h.last_follow_up[0], None, h.last_follow_up[1])
    return (last.revisit_months or _months(last.day, DEMO_DAY),
            sid(APPOINTMENT, n) if today_booked else None, None)


async def _patient_history(store: fs.SqlFhirStore, db: AsyncSession, p: DemoPatient,
                           h: History) -> None:
    patient_id = sid(PATIENT, p.n)
    booked = [await _appointment(db, patient_id, p.n * 10 + i, v)
              for i, v in enumerate(h.visits, start=1)]
    today_booked = await _exists(db, "SELECT 1 FROM clinical.appointment WHERE id = :a",
                                 a=sid(APPOINTMENT, p.n))
    visits = []
    for i, v in enumerate(h.visits, start=1):
        follow_up: tuple[int, uuid.UUID | None, str | None]
        if i < len(h.visits):               # booked as the next past visit
            follow_up = (v.revisit_months or _months(v.day, h.visits[i].day), booked[i], None)
        else:
            follow_up = last_follow_up(h, v, p.n, today_booked)
        reading = next(x for x in VITALS[p.n] if x.day == v.day)
        visits.append(await _visit(store, db, patient_id, p.n * 10 + i, v, reading, h.height_in,
                                   booked[i - 1], follow_up))
    visit_days = {v.day for v in h.visits}
    for reading in VITALS[p.n]:     # the nurse checks between the doctor's visits
        if reading.day not in visit_days:
            await _nurse_visit(store, db, patient_id, reading)
    first = visits[0]           # where the history was taken and the lists reconciled
    for problem in h.problems:
        await store.create_problem(db, fs.ProblemIn(
            patient_id=patient_id, code=problem.code, onset=problem.onset, note=problem.note,
            encounter_id=first))
    for a in h.allergies:
        await store.create_allergy(db, fs.AllergyIn(
            patient_id=patient_id, code=a.code, type=a.type, categories=("medication",),
            criticality=a.criticality, onset_date_time=_noon(a.onset), encounter_id=first,
            note=a.note,
            reactions=(fs.ReactionIn(manifestations=(a.manifestation,), severity=a.severity,
                                     description=a.description, onset=_noon(a.onset)),)))
    started_at = {v.day: (e, v.start) for v, e in zip(h.visits, visits, strict=True)}
    listed = () if h.prescribed else tuple(m for m in h.medications if m.reported)
    for m in listed:                    # at the visit it started at, or the first
        encounter, at = started_at.get(m.started, (first, h.visits[0].start))
        await _record_as_imported(db, fs.MedicationIn(
            patient_id=patient_id, medication=m.product, dosage_text=m.sig, status=m.status,
            note=m.note, encounter_id=encounter), at, m.stop_reason)
    for r in h.family:
        await store.create_family_history(db, fs.FamilyHistoryIn(
            patient_id=patient_id, relationship=r.relationship, sex=r.sex,
            deceased=r.deceased, note=r.note,
            conditions=(fs.FamilyConditionIn(code=r.condition, onset_age=r.onset_age,
                                             contributed_to_death=r.contributed_to_death),)))
    effective = h.visits[0].day.isoformat()
    for question, answer in ((TOBACCO, h.smoking), (ALCOHOL, h.alcohol)):
        await store.record_social_history(db, fs.SocialHistoryIn(
            patient_id=patient_id, code=question, value=answer, effective=effective,
            encounter_id=first))
    for s in h.surgeries:
        await store.create_surgical_history(db, fs.SurgicalHistoryIn(
            patient_id=patient_id, code=s.code, performed=s.performed, body_site=s.body_site,
            note=s.note, encounter_id=first))
    for e in h.exams:
        await _exam(db, patient_id, e, started_at.get(e.day))
    for shot in h.vaccines:
        await _vaccine(db, patient_id, shot, started_at.get(shot.day))


async def _exam(db: AsyncSession, patient_id: uuid.UUID, e: Exam,
                visit: tuple[uuid.UUID, dt.datetime] | None) -> None:
    """A completed Procedure with its outcome and note: at the visit (the demo doctor
    performing it, 20 minutes in), or at an outside practice at noon, linked to no visit. No
    store helper writes one yet (only surgical history), so the seed writes the rows, as it
    does a booking, with its Provenance."""
    user = await fs._current_user(db)
    at = visit[1] + dt.timedelta(minutes=20) if visit else _noon(e.day)
    proc = M["procedure"](
        status="completed", code_system=e.code.system, code_code=e.code.code,
        code_display=e.code.display, code_text=e.text or e.code.text,
        subject_patient_id=patient_id, encounter_id=visit[0] if visit else None,
        performed_date_time=at, outcome_text=e.outcome, created_by_user_id=user.id,
        updated_by_user_id=user.id)
    if visit:
        proc.performer = [M["procedure_performer"](actor_practitioner_id=DOCTOR)]
    db.add(proc)
    await db.flush()
    db.add(M["annotation"](procedure_id=proc.id, text=e.note, time=at))
    await _imported(db, "Procedure", proc)


async def _vaccine(db: AsyncSession, patient_id: uuid.UUID, v: Vaccine,
                   visit: tuple[uuid.UUID, dt.datetime] | None) -> None:
    """A completed Immunization: given at the visit (30 minutes in), or outside the practice
    at noon and recorded as not from a primary source. No store helper writes one yet."""
    user = await fs._current_user(db)
    at = visit[1] + dt.timedelta(minutes=30) if visit else _noon(v.day)
    shot = M["immunization"](
        status="completed", vaccine_code_system=v.code.system, vaccine_code_code=v.code.code,
        vaccine_code_display=v.code.display, vaccine_code_text=v.code.text,
        patient_id=patient_id, encounter_id=visit[0] if visit else None,
        occurrence_date_time=at, recorded=at, primary_source=visit is not None,
        created_by_user_id=user.id, updated_by_user_id=user.id)
    db.add(shot)
    await db.flush()
    db.add(M["annotation"](immunization_id=shot.id, text=v.note, time=at))
    await _imported(db, "Immunization", shot)


async def _imported(db: AsyncSession, resource_type: str, row: Any) -> None:
    """The row's version, and its Provenance: created by the current user, "synthetic demo
    import"."""
    await db.flush()
    await db.refresh(row, attribute_names=["meta_version_id", "meta_last_updated"])
    await fs._provenance(db, resource_type,
                         fs.Written(row.id, row.meta_version_id, row.meta_last_updated),
                         (systems.V3_DATA_OPERATION, "CREATE", None),
                         reason=fs.Reason(IMPORT_REASON))


async def _as_user(db: AsyncSession, user: uuid.UUID) -> None:
    await db.execute(text("SELECT set_config('app.current_user_id', :u, true)"),
                     {"u": str(user)})


async def load_history(engine: AsyncEngine) -> int:
    """Writes the emergency contacts, the history and the restriction of every shown patient
    who doesn't have them yet; returns how many patients it wrote to. The engine connects as
    shri_migrator, as the rest of the seed does."""
    store, written = fs.SqlFhirStore(), set()
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        # As the starter layer: the rule functions name tables without a schema, and a role's
        # search_path applies only at login (the tests use SET ROLE). This transaction only.
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-history', true)"), {"t": str(CLINIC_A)})
        await _as_user(db, DOCTOR_USER)
        for p in SHOWN_PATIENTS:
            patient_id = sid(PATIENT, p.n)
            if not await _exists(db, "SELECT 1 FROM clinical.related_person "
                                     "WHERE patient_id = :p", p=patient_id):
                await _emergency_contact(store, db, p)
                written.add(p.n)
            h = HISTORY.get(p.n)
            if h is not None and not await _exists(       # the first past visit's fixed ID
                    db, "SELECT 1 FROM clinical.appointment WHERE id = :a",
                    a=sid(PAST_APPOINTMENT, p.n * 10 + 1)):
                await _patient_history(store, db, p, h)
                written.add(p.n)
        await _as_user(db, ADMIN_USER)       # who restricts a chart (ADM)
        for p in SHOWN_PATIENTS:
            if p.restricted and not await _exists(
                    db, "SELECT 1 FROM clinical.patient WHERE id = :p "
                        "AND 'R' = ANY(meta_security)", p=sid(PATIENT, p.n)):
                await store.set_patient_security(db, sid(PATIENT, p.n), frozenset({"R"}),
                                                 reason=fs.Reason(RESTRICT_REASON))
                written.add(p.n)
    return len(written)


def run(engine: Engine) -> int:
    """`load_history` for the seed's synchronous callers, on the same database and login."""
    url = engine.url.set(drivername="postgresql+psycopg")
    async_engine = create_async_engine(url, poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_history(async_engine)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
