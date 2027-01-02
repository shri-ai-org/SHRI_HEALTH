"""Demo data pack 2 (Vimal on #85, 7312485491; plan ~/shri-notes/demo-data-pack-2.md, posted as
7313637776): seven named patients for the patient search by history (D125), the demo doctor's
recent and upcoming consultations and pending items, and Robert Miller's metformin written in the
clinic. Self-reviewed from public sources on 2026-12-01 (CDC, NIH/NIDDK, USPSTF, FDA labels
only, D127); not a clinician review. Synthetic data only.

- **The patients** (``PATIENTS``, n 13 to 19, Riverbend's main office, the demo doctor's): type
  2 diabetes with an HbA1c over 9 in 2025 (Harold Foster, Yolanda Ortiz), metformin (Harold
  Foster, Walter Hughes, Diane Wallace; Yolanda Ortiz stopped it), an eGFR under 45 on a reduced
  metformin dose with a documented review (Walter Hughes), near misses (Diane Wallace), a type 1
  patient (Tyler Simmons) and two non-diabetic controls, one seen for chest pain four weeks
  before the demo day (Raymond Russell) and one with prediabetes (Sandra Coleman). Registered,
  insured and with the Demo Pharmacy, but not shown patients (no emergency contact).
- **Their visits** (``VISITS``) go through the history's own helpers (``history._visit``): the
  booking, check-in to check-out, vitals, diagnoses, a signed SOAP note and the follow-up. Sandra
  Coleman's last note is left unsigned. Problems, list medications (RxNorm SCD products) and
  results (``STUDIES``) as the history and results layers write them.
- **Results:** a result a note quotes is drawn before it (an early draw at 08:00 on the order of
  the visit before, reported 08:30, or a point-of-care HbA1c at 09:50, stored as LOINC 4548-4
  like a lab's with the practice as performer); a draw after the visit (10:00, reported 14:00) is
  never quoted that day. eGFR is the race-free CKD-EPI 2021 equation (NIDDK) on the creatinine,
  at the patient's age on the day.
- **Dates:** relative ones (the last month's visits, next month's bookings, Robert Miller's
  fill and revisit) count from the demo day, ``demo.DEMO_DAY``: the reset day, or
  ``SHRI_DEMO_DAY`` (Vimal on #85, 7368264912), so the story is current on every run (15, 17
  and 19 Dec). Nothing lands on that day, so today's visits are unchanged. A record is never
  written in the future: with ``SHRI_DEMO_DAY`` set to a later day, a visit not yet held stays a
  booked appointment.
- **Pending for the demo doctor:** the unsigned note and its ``unsigned-note`` work item; Sandra
  Coleman's HbA1c, unacknowledged, with a ``result-review`` work item. Every other seeded report
  is acknowledged ("reviewed") one business day after it was issued.
- **Robert Miller's metformin** (Vimal's yes, #85 7368264912): a prescription written at his
  15 Sep 2026 visit, 90 days, no refills, to the Demo Pharmacy, signed, the NewRx accepted and
  the first fill dispensed 87 days before the demo day (never before the day after the visit),
  so its supply ends two to seven days after the demo day and a renewal is due then. The
  history no longer records it as reported (``Medication.prescribed_in_clinic``): one active
  metformin row, as before. His revisit, a month after the demo day, is booked.

As shri_migrator, in the demo clinic, as the demo doctor, after ``linda``. Fixed IDs (kinds 73 to
82, and the demo layer's patient and past-visit kinds); a patient whose first past booking
exists is skipped, so a second run changes nothing.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A, FACILITY_A
from app.db import fhir_store as fs
from app.db.models import MAPPERS
from app.db.models.admin.medication import ErxTransaction
from app.db.models.admin.orders import ResultAcknowledgement
from app.db.models.admin.practice import WorkItem
from app.db.seed import demo, history, results, starter
from app.db.seed.demo import (
    CLINIC_ZONE,
    P_PHARMACY,
    PA_LOCATION,
    PA_PATIENT,
    PA_PROVIDER,
    PA_REASON,
    PAST_APPOINTMENT,
    PATIENT,
    PHARMACY_ID,
    DemoPatient,
)
from app.db.seed.history import (
    DOCTOR,
    DOCTOR_SCHEDULE,
    DOCTOR_USER,
    DR_BENNETT,
    DR_GREENE,
    FOLLOW_UP_TYPE,
    MAIN_OFFICE,
    NEVER_SMOKED,
    TOBACCO,
    PastVisit,
    Reading,
    _as_user,
    _exists,
    _months,
    _nurse_visit,
    _record_as_imported,
    _visit,
    icd,
    r,
    rx,
)
from app.db.seed.reports import SeedFhirStore
from app.db.seed.starter import sid

M = MAPPERS
#: Kinds of fixed ID (app/db/CLAUDE.md's table), after #479's 66-68 and #507's 69-72.
FUTURE_APPOINTMENT, FA_PATIENT, FA_PROVIDER, FA_LOCATION, FA_REASON, COHORT_ORDER, \
    COHORT_REPORT, RESULT_ACK, WORK_ITEM, RX_FILL = range(73, 83)
#: A nurse check written on its own, after the patient's visits (n = the patient; #694), after
#: #786's 95-99.
NURSE_CHECK = 100


def demo_day() -> dt.date:
    """The day the relative dates count from: the demo layer's (the reset day in the clinic's
    zone, or ``SHRI_DEMO_DAY``), read at call time."""
    return demo.DEMO_DAY

FIRST = 13                                   # the pack's patients are n 13 to 19

D = dt.date
EARLY, POC, AFTER = "early", "poc", "after"   # how a result is drawn (module docstring)
_DRAWN = {EARLY: (dt.time(8, 0), dt.timedelta(minutes=30)),
          POC: (dt.time(9, 50), dt.timedelta(minutes=10)),
          AFTER: (dt.time(10, 0), dt.timedelta(hours=4))}
#: A visit is held (and written) once its check-out, 45 minutes after its 09:30 start, is past.
HELD_AFTER = dt.timedelta(minutes=45)

# --------------------------------------------------------------------------------------- codes
E11_65 = icd("E11.65", "Type 2 diabetes mellitus with hyperglycemia")
E11_9 = icd("E11.9", "Type 2 diabetes mellitus without complications")
E11_22 = icd("E11.22", "Type 2 diabetes mellitus with diabetic chronic kidney disease")
E10_65 = icd("E10.65", "Type 1 diabetes mellitus with hyperglycemia")
I10 = icd("I10", "Essential (primary) hypertension")
I12_9 = icd("I12.9", "Hypertensive chronic kidney disease with stage 1 through stage 4 chronic "
                     "kidney disease, or unspecified chronic kidney disease")
N18_9 = icd("N18.9", "Chronic kidney disease, unspecified")
R73_03 = icd("R73.03", "Prediabetes")
R07_9 = icd("R07.9", "Chest pain, unspecified")
Z00_00 = icd("Z00.00", "Encounter for general adult medical examination without abnormal "
                       "findings")
#: RxNorm SCD products (RxNorm 2 Nov 2026), with their ingredients for the history search.
METFORMIN_500 = rx("861007", "metFORMIN HCl 500 MG Oral Tablet")            # ingredient 6809
GLIPIZIDE_5 = rx("310490", "glipiZIDE 5 MG Oral Tablet")                    # 4821
LISINOPRIL_10 = rx("314076", "lisinopril 10 MG Oral Tablet")                # 29046
LISINOPRIL_20 = rx("314077", "lisinopril 20 MG Oral Tablet")                # 29046
GLARGINE_PEN = rx("847230", "3 ML insulin glargine 100 UNT/ML Pen Injector")  # 274783
LISPRO_PEN = rx("1652639", "3 ML insulin lispro 100 UNT/ML Pen Injector")     # 86009
CALL_911 = ("Call 911 for chest discomfort that lasts more than a few minutes, or that goes "
            "away and comes back.")


def egfr_2021(creatinine: Decimal, age: int, female: bool) -> int:
    """The race-free CKD-EPI 2021 creatinine equation (NIDDK), mL/min/1.73 m2, rounded."""
    k, alpha = (0.7, -0.241) if female else (0.9, -0.302)
    ratio = float(creatinine) / k
    value = (142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.200 * 0.9938 ** age
             * (1.012 if female else 1.0))
    return int(round(value))


def age_on(born: dt.date, day: dt.date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


# ------------------------------------------------------------------------------------ the tables
@dataclass(frozen=True)
class Visit:
    """One past visit by the demo doctor: its day (a date, or days from the demo day), the SOAP
    note, the vitals and the revisit asked for. ``signed`` False leaves the note a draft."""
    when: dt.date | int
    reason: str
    subjective: str
    objective: str
    assessment: str
    plan: str
    instructions: str
    diagnoses: tuple[fs.Coded, ...]
    vitals: tuple[str, int, str, str, int]   # BP, heart rate, weight lb, temperature F, resp
    revisit_months: int | None = None
    signed: bool = True
    #: The latest day a relative ``when`` may fall on: Walter Hughes's December recheck stays
    #: within 6 months of his June HbA1c (the CDC schedule) on a reset day after 22 Dec.
    latest: dt.date | None = None

    def day(self, anchor: dt.date) -> dt.date:
        if isinstance(self.when, dt.date):
            return self.when
        day = anchor + dt.timedelta(days=self.when)
        return min(day, self.latest) if self.latest else day

    def past_visit(self, anchor: dt.date) -> PastVisit:
        return PastVisit(self.day(anchor), self.reason, self.subjective, self.objective,
                         self.assessment, self.plan, self.instructions, self.diagnoses,
                         revisit_months=self.revisit_months)

    def reading(self, anchor: dt.date) -> Reading:
        bp, hr, weight, temp, rr = self.vitals
        return r(self.day(anchor).isoformat(), bp, hr, weight, temperature=temp, rr=rr)


@dataclass(frozen=True)
class Lab:
    """One report, ordered at visit ``ordered`` (its index) and drawn on visit ``drawn``'s day
    (the same visit for a point-of-care or after-visit draw; the next for an early draw)."""
    ordered: int
    drawn: int
    code: str                                # the report's LOINC
    how: str                                 # EARLY | POC | AFTER
    reason: str
    values: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Problem:
    code: fs.Coded
    onset: str                               # PartialDate
    note: str
    at: int = 0                              # the visit it was recorded at (index)
    abatement: str | None = None             # resolved then (recoded), else active


@dataclass(frozen=True)
class ListMedication:
    product: fs.Coded
    sig: str
    started: dt.date
    prescriber: str
    why: str
    ended: dt.date | None = None
    stop_reason: str | None = None


@dataclass(frozen=True)
class CohortPatient:
    person: DemoPatient
    height_in: Decimal
    visits: tuple[Visit, ...]
    labs: tuple[Lab, ...]
    problems: tuple[Problem, ...] = ()
    medications: tuple[ListMedication, ...] = ()
    #: The revisit booked after the last visit: (days from the demo day, reason); else declined.
    booking: tuple[int, str] | None = None
    declined: str = "Will call to book."
    smoking: fs.Coded = field(default=NEVER_SMOKED)


def _person(n: int, given: str, family: str, born: dt.date, gender: str, payer: int,
            marital: str, race: tuple[str, str], ethnicity: tuple[str, str], occupation: str,
            industry: str, employer: str) -> DemoPatient:
    return DemoPatient(n, given, family, born, gender, f"+1408555{100 + n:04d}",
                       f"{n}{n} Brenwick Avenue", payer, None,
                       f"{given}.{family}@{starter.EMAIL_DOMAIN}".lower(), marital, race, ethnicity,
                       occupation, industry, employer, 3)


def _hba1c(value: str) -> tuple[tuple[str, str], ...]:
    return (("4548-4", value),)


WHITE, BLACK, ASIAN = demo.WHITE, demo.BLACK, demo.ASIAN
HISPANIC, NOT_HISPANIC = demo.HISPANIC, demo.NOT_HISPANIC
BORN = {13: D(1956, 4, 11), 14: D(1971, 9, 2), 15: D(1950, 1, 28), 16: D(1962, 6, 19),
        17: D(1968, 11, 5), 18: D(1979, 3, 23), 19: D(1992, 8, 17)}
FEMALE = {14, 16, 18}


def _bmp(n: int, visits: tuple[Visit, ...], drawn: int, glucose: str, bun: str,
         creatinine: str, potassium: str, anchor: dt.date | None = None
         ) -> tuple[tuple[str, str], ...]:
    """A basic metabolic panel whose eGFR is the CKD-EPI 2021 equation at the patient's age on
    the draw day (``anchor``, the demo day, places a relative day)."""
    day = visits[drawn].day(anchor or demo_day())
    egfr = egfr_2021(Decimal(creatinine), age_on(BORN[n], day), n in FEMALE)
    return (("2345-7", glucose), ("3094-0", bun), ("2160-0", creatinine), ("2951-2", "139"),
            ("2823-3", potassium), ("2075-0", "103"), ("2028-9", "25"), ("17861-6", "9.4"),
            ("98979-8", str(egfr)))


def _lipids(total: str, hdl: str, ldl: str, tg: str) -> tuple[tuple[str, str], ...]:
    return results._lipids(total, hdl, ldl, tg)


def patients(anchor: dt.date | None = None) -> tuple[CohortPatient, ...]:
    """The seven patients. ``anchor`` only moves the eGFR of a relative-day draw by the age on
    that day (the tests use an earlier anchor so every record is in the past)."""
    a = anchor or demo_day()

    # ------------------------------------------------------------------ 13 Harold Foster, 70
    harold_visits = (
        Visit(D(2025, 3, 11), "Diabetes follow-up",
              "Feels well. Taking metformin 500 mg twice daily and lisinopril every day. Eating "
              "out more since the winter.",
              "Heart regular, lungs clear, no edema. Point-of-care HbA1c 8.4%.",
              "Type 2 diabetes above goal on metformin 500 mg twice daily. Hypertension.",
              "Diet review. Revisit in 3 months.",
              "Same medicines. Cut down on sweet drinks.",
              (E11_65, I10), ("138/84", 76, "214", "98.4", 16), revisit_months=3),
        Visit(D(2025, 10, 14), "Diabetes follow-up, missed the summer visit",
              "Missed the summer visit. On metformin 500 mg twice daily since 2019. Thirsty in "
              "the evenings.",
              "Heart regular, lungs clear, no edema. HbA1c 9.6% (lab).",
              "Type 2 diabetes with hyperglycemia, above goal.",
              "Increase metformin by 500 mg a week to 1,000 mg twice daily. Revisit in 3 months "
              "with HbA1c that morning.",
              "Take metformin with meals: 1 tablet twice a day this week, then add 1 tablet a "
              "week up to 2 tablets twice a day.",
              (E11_65, I10), ("140/86", 80, "216", "98.3", 16)),
        Visit(D(2026, 1, 13), "Three-month diabetes check",
              "Mild loose stools in the first two weeks of the higher dose, now settled.",
              "Heart regular, lungs clear. HbA1c 8.8% (lab).",
              "Type 2 diabetes improving on metformin 1,000 mg twice daily.",
              "Continue metformin and lisinopril. Revisit in 3 months with HbA1c that morning.",
              "Same medicines.", (E11_65,), ("136/84", 78, "213", "98.2", 16)),
        Visit(D(2026, 4, 14), "Diabetes follow-up", "No new symptoms.",
              "Heart regular, lungs clear. HbA1c 8.2% (lab).", "Type 2 diabetes improving.",
              "Continue. Revisit in 3 months with HbA1c and a metabolic panel that morning.",
              "Same medicines.", (E11_65,), ("134/82", 76, "210", "98.4", 16)),
        Visit(D(2026, 7, 14), "Diabetes follow-up", "Walking most evenings.",
              "Heart regular, lungs clear. HbA1c 7.8% (lab). eGFR 82.",
              "Type 2 diabetes improving. Hypertension.",
              "Continue. Revisit in 3 months with HbA1c that morning.", "Same medicines.",
              (E11_65, I10), ("132/80", 74, "207", "98.3", 16), revisit_months=3),
        Visit(-21, "Diabetes and blood pressure follow-up", "Feels well.",
              "Heart regular, lungs clear, no edema. HbA1c 7.4% (lab).",
              "Type 2 diabetes improving. Hypertension.",
              "Continue metformin 1,000 mg twice daily and lisinopril. Revisit in 3 months.",
              "Same medicines.", (E11_65, I10), ("130/80", 74, "205", "98.4", 16)),
    )
    harold = CohortPatient(
        _person(13, "Harold", "Foster", BORN[13], "male", 2, "M", WHITE, NOT_HISPANIC,
                "Retired bus driver", "Transportation and warehousing",
                "Brenwick Transit Authority (retired)"),
        Decimal("69"), harold_visits,
        (Lab(0, 0, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("8.4")),
         Lab(0, 0, "24321-2", AFTER, "Diabetes and hypertension",
             _bmp(13, harold_visits, 0, "168", "16", "0.95", "4.4", a)),
         Lab(0, 1, "4548-4", EARLY, "Type 2 diabetes", _hba1c("9.6")),
         Lab(1, 2, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.8")),
         Lab(2, 3, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.2")),
         Lab(3, 4, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.8")),
         Lab(3, 4, "24321-2", EARLY, "Diabetes and hypertension",
             _bmp(13, harold_visits, 4, "142", "17", "0.99", "4.5", a)),
         Lab(4, 5, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.4"))),
        problems=(Problem(E11_65, "2019", "On metformin 1,000 mg twice daily since October "
                                          "2025 (500 mg twice daily from 2019)."),
                  Problem(I10, "2014", "On lisinopril 10 mg.")),
        medications=(
            ListMedication(METFORMIN_500, "1,000 mg (2 tablets) by mouth twice daily with meals",
                           D(2019, 3, 12), DR_GREENE,
                           "For type 2 diabetes; 500 mg twice daily from 2019, increased by "
                           "500 mg a week to 1,000 mg twice daily from 2025-10-14."),
            ListMedication(LISINOPRIL_10, "10 mg (1 tablet) by mouth once daily",
                           D(2014, 6, 3), DR_GREENE, "For hypertension.")),
        booking=(91, "Diabetes follow-up"))

    # ------------------------------------------------------------------ 14 Yolanda Ortiz, 55
    yolanda_visits = (
        Visit(D(2025, 6, 17), "Diabetes follow-up",
              "Off metformin since February 2024 (diarrhea). Taking glipizide 5 mg before "
              "breakfast. No low blood sugar spells.",
              "Heart regular, lungs clear. Point-of-care HbA1c 10.2%.",
              "Type 2 diabetes above goal on glipizide 5 mg.",
              "Increase glipizide from 5 mg to 10 mg before breakfast. Revisit in 3 months with "
              "HbA1c that morning.",
              "Take 2 glipizide tablets before breakfast.",
              (E11_9,), ("128/80", 78, "182", "98.4", 16), revisit_months=3),
        Visit(D(2025, 11, 18), "Diabetes follow-up",
              "Missed the September recheck. Taking glipizide 10 mg every morning.",
              "Heart regular, lungs clear. HbA1c 9.3% (lab).",
              "Type 2 diabetes above goal.",
              "Not adding a second medicine today: she prefers three more months of diet "
              "changes. Revisit in 3 months with HbA1c that morning.",
              "Same medicine. Write down what you eat for a week.",
              (E11_9,), ("126/80", 76, "180", "98.2", 16), revisit_months=3),
        Visit(D(2026, 3, 17), "Three-month diabetes check", "Fewer sweets; walking at lunch.",
              "Heart regular, lungs clear. HbA1c 8.4% (lab).", "Type 2 diabetes improving.",
              "Continue glipizide 10 mg. Revisit in 3 months with HbA1c that morning.",
              "Same medicine.", (E11_9,), ("124/78", 74, "177", "98.4", 16)),
        Visit(D(2026, 6, 16), "Diabetes follow-up", "Feels well.",
              "Heart regular, lungs clear. HbA1c 8.2% (lab).", "Type 2 diabetes improving.",
              "Continue. Revisit in 3 months with HbA1c and a metabolic panel that morning.",
              "Same medicine.", (E11_9,), ("124/78", 74, "175", "98.3", 16)),
        Visit(D(2026, 9, 15), "Diabetes follow-up", "Feels well.",
              "Heart regular, lungs clear. HbA1c 8.0% (lab).", "Type 2 diabetes improving.",
              "Continue glipizide 10 mg. Revisit in 3 months.", "Same medicine.",
              (E11_9,), ("122/78", 72, "174", "98.4", 16)),
    )
    yolanda = CohortPatient(
        _person(14, "Yolanda", "Ortiz", BORN[14], "female", 1, "M", WHITE, HISPANIC,
                "Dental office manager", "Health care and social assistance",
                "Brenwick Family Dentistry"),
        Decimal("64"), yolanda_visits,
        (Lab(0, 0, "4548-4", POC, "Type 2 diabetes: point-of-care test at the visit",
             _hba1c("10.2")),
         Lab(0, 0, "24321-2", AFTER, "Type 2 diabetes",
             _bmp(14, yolanda_visits, 0, "214", "12", "0.72", "4.1", a)),
         Lab(0, 1, "4548-4", EARLY, "Type 2 diabetes", _hba1c("9.3")),
         Lab(1, 2, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.4")),
         Lab(2, 3, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.2")),
         Lab(3, 4, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.0")),
         Lab(3, 4, "24321-2", EARLY, "Type 2 diabetes",
             _bmp(14, yolanda_visits, 4, "158", "13", "0.74", "4.2", a))),
        problems=(Problem(E11_9, "2023", "Off metformin since February 2024 (diarrhea); on "
                                         "glipizide 10 mg."),),
        medications=(
            ListMedication(METFORMIN_500, "500 mg (1 tablet) by mouth twice daily with meals",
                           D(2023, 5, 9), DR_BENNETT, "For type 2 diabetes.",
                           ended=D(2024, 2, 13),
                           stop_reason="diarrhea on every dose tried (a common reaction on the "
                                       "FDA label)."),
            ListMedication(GLIPIZIDE_5,
                           "10 mg (2 x 5 mg tablets) by mouth once daily before breakfast",
                           D(2024, 2, 13), DR_BENNETT,
                           "For type 2 diabetes; 5 mg (1 tablet) from 2024-02-13, 10 mg (2 "
                           "tablets) from 2025-06-17.")),
        booking=(14, "Diabetes follow-up"))

    # ------------------------------------------------------------------ 15 Walter Hughes, 76
    walter_visits = (
        Visit(D(2025, 9, 9), "Diabetes and blood pressure follow-up",
              "Feels well. Taking metformin 1,000 mg twice daily and lisinopril 20 mg.",
              "Blood pressure 134/80. Heart regular, lungs clear, trace ankle edema.",
              "Type 2 diabetes. Hypertension.",
              "Metabolic panel, urine albumin/creatinine ratio and HbA1c today. Revisit in 6 "
              "months.", "Same medicines.",
              (E11_9, I10), ("134/80", 70, "188", "98.2", 16)),
        Visit(D(2026, 3, 10), "Kidney function and metformin review", "No new symptoms.",
              "eGFR 44, down from 49 in September. Urine albumin/creatinine 120 mg/g in "
              "September. HbA1c 7.4% (lab).",
              "Kidney function falling: eGFR below 45 on metformin. Type 2 diabetes. "
              "Hypertension.",
              "Metformin: benefit and risk of continuing reviewed (FDA label, eGFR below 45); "
              "continue at a reduced dose, 500 mg twice daily. eGFR in 3 months. Hold metformin "
              "before any iodinated contrast.",
              "Take 1 metformin tablet twice a day with meals (was 2). Tell any imaging service "
              "that you take metformin.",
              (E11_9, I10), ("132/78", 70, "187", "98.4", 16)),
        Visit(D(2026, 6, 9), "Kidney and diabetes follow-up", "Feels well.",
              "eGFR 42, stable. Urine albumin/creatinine 140 mg/g. HbA1c 7.2% (lab).",
              "Chronic kidney disease recorded (eGFR below 60 for more than 3 months): type 2 "
              "diabetes with diabetic chronic kidney disease, and hypertensive chronic kidney "
              "disease.",
              "Continue metformin 500 mg twice daily and lisinopril 20 mg. eGFR in 6 months.",
              "Same medicines.",
              (E11_22, I12_9, N18_9), ("130/78", 68, "186", "98.3", 16)),
        Visit(-14, "Kidney and diabetes follow-up", "Feels well.",
              "eGFR 38, down from 42 in June. Potassium 4.8. HbA1c 7.3% (lab).",
              "Chronic kidney disease with diabetes and hypertension; kidney function lower.",
              "Kidney trend discussed; recheck in 3 months. Metformin reviewed again: continue "
              "500 mg twice daily; stop if eGFR falls below 30 (FDA label).",
              "Same medicines.",
              (E11_22, I12_9, N18_9), ("128/76", 68, "185", "98.4", 16),
              latest=D(2026, 12, 8)),
    )
    walter = CohortPatient(
        _person(15, "Walter", "Hughes", BORN[15], "male", 2, "W", BLACK, NOT_HISPANIC,
                "Retired postal carrier", "Transportation and warehousing",
                "Brenwick Postal Station (retired)"),
        Decimal("68"), walter_visits,
        (Lab(0, 0, "24321-2", AFTER, "Diabetes and hypertension",
             _bmp(15, walter_visits, 0, "134", "24", "1.48", "4.6", a)),
         Lab(0, 0, "9318-7", AFTER, "Diabetes: kidney screen", (("9318-7", "120"),)),
         Lab(0, 0, "4548-4", AFTER, "Type 2 diabetes", _hba1c("7.2")),
         Lab(0, 1, "24321-2", EARLY, "Kidney function on metformin",
             _bmp(15, walter_visits, 1, "131", "26", "1.61", "4.7", a)),
         Lab(0, 1, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.4")),
         Lab(1, 2, "24321-2", EARLY, "Kidney function on metformin",
             _bmp(15, walter_visits, 2, "128", "27", "1.68", "4.7", a)),
         Lab(1, 2, "9318-7", EARLY, "Diabetes: kidney screen", (("9318-7", "140"),)),
         Lab(1, 2, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.2")),
         Lab(2, 3, "24321-2", EARLY, "Kidney function on metformin",
             _bmp(15, walter_visits, 3, "130", "29", "1.82", "4.8", a)),
         Lab(2, 3, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.3"))),
        problems=(
            Problem(E11_9, "2012", "Recoded as E11.22 when chronic kidney disease was recorded "
                                   "(June 2026).", abatement="2026-06-09"),
            Problem(I10, "2008", "Recoded as I12.9, hypertensive chronic kidney disease (June "
                                 "2026).", abatement="2026-06-09"),
            Problem(E11_22, "2026-06-09", "Type 2 diabetes with chronic kidney disease; on "
                                          "metformin 500 mg twice daily since March 2026.",
                    at=2),
            Problem(I12_9, "2026-06-09", "On lisinopril 20 mg.", at=2),
            Problem(N18_9, "2026-06-09", "eGFR below 60 since September 2025; urine "
                                         "albumin/creatinine 120 to 140 mg/g.", at=2)),
        medications=(
            ListMedication(METFORMIN_500, "1,000 mg (2 tablets) by mouth twice daily with meals",
                           D(2014, 4, 8), DR_GREENE, "For type 2 diabetes.",
                           ended=D(2026, 3, 10),
                           stop_reason="reduced to 500 mg twice daily after eGFR fell below 45 "
                                       "(benefit and risk reviewed)."),
            ListMedication(METFORMIN_500, "500 mg (1 tablet) by mouth twice daily with meals",
                           D(2026, 3, 10), DR_BENNETT,
                           "For type 2 diabetes; reduced dose after the eGFR review on "
                           "2026-03-10; eGFR every 3 to 6 months."),
            ListMedication(LISINOPRIL_20, "20 mg (1 tablet) by mouth once daily",
                           D(2015, 2, 3), DR_GREENE, "For hypertension.")),
        declined="Will book the 3-month recheck in the new year.")

    # ------------------------------------------------------------------ 16 Diane Wallace, 64
    diane_visits = (
        Visit(D(2025, 1, 28), "Annual physical", "No complaints. Thirsty lately.",
              "BMI 30. Heart regular, lungs clear, no edema.", "Adult physical exam.",
              "HbA1c, metabolic panel and lipid panel today. Revisit in 2 weeks for the "
              "results.", "We will call you with the results.",
              (Z00_00,), ("132/82", 76, "178", "98.4", 16)),
        Visit(D(2025, 2, 11), "Lab results: blood sugar", "Thirst a little better.",
              "HbA1c 9.4% on 28 January and 9.2% today (lab): both 6.5% or higher, so the "
              "second test confirms diabetes. eGFR 76.",
              "Type 2 diabetes, new.",
              "Start metformin 500 mg twice daily with meals, increased by 500 mg a week to "
              "1,000 mg twice daily. Revisit in 3 months with HbA1c that morning.",
              "Take metformin with meals: 1 tablet twice a day this week, then add 1 tablet a "
              "week up to 2 tablets twice a day.",
              (E11_9,), ("130/80", 74, "177", "98.2", 16)),
        Visit(D(2025, 5, 13), "Three-month diabetes check", "No stomach upset now.",
              "Heart regular, lungs clear. HbA1c 8.6% (lab).",
              "Type 2 diabetes improving on metformin.",
              "Continue metformin 1,000 mg twice daily. Revisit in 6 months with HbA1c and "
              "kidney tests that morning.", "Same medicine.",
              (E11_9,), ("128/80", 72, "174", "98.3", 16)),
        Visit(D(2025, 11, 11), "Diabetes follow-up", "Feels well.",
              "HbA1c 8.1% (lab). eGFR 65. Urine albumin/creatinine 18 mg/g.",
              "Type 2 diabetes improving.",
              "Continue metformin. Revisit in 6 months with HbA1c and a metabolic panel that "
              "morning.", "Same medicine.",
              (E11_9,), ("126/78", 72, "171", "98.4", 16), revisit_months=6),
        Visit(D(2026, 6, 9), "Diabetes follow-up", "Missed the spring visit. Feels well.",
              "HbA1c 7.2% (lab). eGFR 56, a first value below 60.",
              "Type 2 diabetes improving. Kidney function lower.",
              "Recheck kidney function at the next visit (kidney disease needs 3 months below "
              "60). Continue metformin. Revisit in 6 months.", "Same medicine.",
              (E11_9,), ("126/78", 70, "169", "98.3", 16), revisit_months=6),
    )
    diane = CohortPatient(
        _person(16, "Diane", "Wallace", BORN[16], "female", 1, "M", WHITE, NOT_HISPANIC,
                "Bookkeeper", "Finance and insurance", "Brenwick Credit Union"),
        Decimal("65"), diane_visits,
        (Lab(0, 0, "4548-4", AFTER, "Thirst; screening", _hba1c("9.4")),
         Lab(0, 0, "24321-2", AFTER, "Annual physical",
             _bmp(16, diane_visits, 0, "196", "14", "0.86", "4.2", a)),
         Lab(0, 0, "24331-1", AFTER, "Annual physical", _lipids("212", "48", "134", "150")),
         Lab(0, 1, "4548-4", EARLY, "HbA1c 9.4%: second test to confirm", _hba1c("9.2")),
         Lab(1, 2, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.6")),
         Lab(2, 3, "4548-4", EARLY, "Type 2 diabetes", _hba1c("8.1")),
         Lab(2, 3, "24321-2", EARLY, "Type 2 diabetes",
             _bmp(16, diane_visits, 3, "152", "15", "0.98", "4.3", a)),
         Lab(2, 3, "9318-7", EARLY, "Diabetes: kidney screen", (("9318-7", "18"),)),
         Lab(3, 4, "4548-4", EARLY, "Type 2 diabetes", _hba1c("7.2")),
         Lab(3, 4, "24321-2", EARLY, "Type 2 diabetes",
             _bmp(16, diane_visits, 4, "138", "17", "1.10", "4.4", a))),
        problems=(Problem(E11_9, "2025-02-11", "Diagnosed February 2025 (HbA1c 9.4%, then "
                                               "9.2%); on metformin.", at=1),),
        medications=(
            ListMedication(METFORMIN_500, "1,000 mg (2 tablets) by mouth twice daily with meals",
                           D(2025, 2, 11), DR_BENNETT,
                           "For type 2 diabetes; started at 500 mg twice daily, increased by "
                           "500 mg a week."),),
        booking=(22, "Diabetes follow-up; kidney function recheck"))

    # ------------------------------------------------------------------ 17 Raymond Russell, 58
    raymond_visits = (
        Visit(D(2026, 3, 3), "Annual physical", "No complaints.",
              "BMI 28. Heart regular, lungs clear.", "Adult physical exam.",
              "HbA1c (screening) and a metabolic panel today. Revisit in a year.",
              "We will send you the results.",
              (Z00_00,), ("128/80", 72, "196", "98.4", 14), revisit_months=12),
        Visit(-28, "Chest pain with exertion",
              "Two weeks of chest tightness when climbing stairs, gone within minutes at rest. "
              "No pain at rest.",
              "Heart regular, lungs clear. HbA1c 5.5% in March.",
              "Chest pain with exertion.",
              "Plan discussed; follow-up visit booked. Labs today (drawn after the visit).",
              CALL_911, (R07_9,), ("134/82", 78, "197", "98.3", 16)),
    )
    raymond = CohortPatient(
        _person(17, "Raymond", "Russell", BORN[17], "male", 1, "M", WHITE, NOT_HISPANIC,
                "Warehouse forklift operator", "Transportation and warehousing",
                "Brenwick Distribution Center"),
        Decimal("70"), raymond_visits,
        (Lab(0, 0, "4548-4", AFTER, "Diabetes screening", _hba1c("5.5")),
         Lab(0, 0, "24321-2", AFTER, "Annual physical",
             _bmp(17, raymond_visits, 0, "94", "15", "0.94", "4.3", a)),
         Lab(1, 1, "24321-2", AFTER, "Chest pain",
             _bmp(17, raymond_visits, 1, "96", "16", "0.96", "4.2", a)),
         Lab(1, 1, "24331-1", AFTER, "Chest pain", _lipids("214", "44", "138", "160"))),
        booking=(7, "Chest pain follow-up"))

    # ------------------------------------------------------------------ 18 Sandra Coleman, 47
    sandra_visits = (
        Visit(D(2025, 5, 6), "Annual physical", "No complaints.",
              "BMI 31. Heart regular, lungs clear.", "Adult physical exam.",
              "HbA1c (screening) and a metabolic panel today. Revisit in 6 months.",
              "We will send you the results.",
              (Z00_00,), ("124/78", 70, "186", "98.4", 14)),
        Visit(D(2025, 11, 4), "Prediabetes follow-up", "Read about prediabetes.",
              "BMI 31. HbA1c 6.0% (lab) in May: prediabetes (5.7 to 6.4%).", "Prediabetes.",
              "Referred to a CDC-recognized National Diabetes Prevention Program. Recheck HbA1c "
              "in a year.", "The program's coach will call you.",
              (R73_03,), ("122/78", 70, "184", "98.3", 14), revisit_months=12),
        Visit(-5, "Prediabetes follow-up",
              "Finished the lifestyle program; walking most days; weight down 9 lb.",
              "BMI 29. Heart regular, lungs clear.", "Prediabetes.",
              "HbA1c drawn today.", "We will send you the result.",
              (R73_03,), ("118/76", 68, "175", "98.4", 14), signed=False),
    )
    sandra = CohortPatient(
        _person(18, "Sandra", "Coleman", BORN[18], "female", 3, "S", BLACK, NOT_HISPANIC,
                "Home health aide", "Health care and social assistance",
                "Brenwick Home Care Services"),
        Decimal("64"), sandra_visits,
        (Lab(0, 0, "4548-4", AFTER, "Diabetes screening", _hba1c("6.0")),
         Lab(0, 0, "24321-2", AFTER, "Annual physical",
             _bmp(18, sandra_visits, 0, "104", "12", "0.78", "4.1", a)),
         Lab(2, 2, "4548-4", AFTER, "Prediabetes: yearly recheck", _hba1c("5.8"))),
        problems=(Problem(R73_03, "2025-05", "HbA1c 6.0% in May 2025; finished a National "
                                             "Diabetes Prevention Program.", at=1),),
        declined="Will book after the result.")

    # ------------------------------------------------------------------ 19 Tyler Simmons, 34
    tyler_visits = (
        Visit(D(2025, 8, 12), "Type 1 diabetes follow-up",
              "Uses glargine at bedtime and lispro with meals by carbohydrate count.",
              "Heart regular, lungs clear. Point-of-care HbA1c 9.2%.",
              "Type 1 diabetes with hyperglycemia, above goal.",
              "Insulin doses reviewed. Revisit in 6 months with HbA1c that morning.",
              "Same insulins.", (E10_65,), ("122/76", 70, "172", "98.4", 14)),
        Visit(D(2026, 2, 10), "Type 1 diabetes follow-up", "Fewer high readings.",
              "Heart regular, lungs clear. HbA1c 8.3% (lab).", "Type 1 diabetes improving.",
              "Revisit in 6 months with HbA1c that morning.", "Same insulins.",
              (E10_65,), ("120/76", 68, "173", "98.3", 14)),
        Visit(D(2026, 8, 11), "Type 1 diabetes follow-up", "Feels well.",
              "Heart regular, lungs clear. HbA1c 7.9% (lab).", "Type 1 diabetes improving.",
              "Revisit in 6 months.", "Same insulins.",
              (E10_65,), ("120/74", 66, "173", "98.4", 14)),
    )
    tyler = CohortPatient(
        _person(19, "Tyler", "Simmons", BORN[19], "male", 1, "S", ASIAN, NOT_HISPANIC,
                "Software tester", "Information", "Brenwick Apps Inc."),
        Decimal("71"), tyler_visits,
        (Lab(0, 0, "4548-4", POC, "Type 1 diabetes: point-of-care test at the visit",
             _hba1c("9.2")),
         Lab(0, 0, "24321-2", AFTER, "Type 1 diabetes",
             _bmp(19, tyler_visits, 0, "188", "13", "0.92", "4.2", a)),
         Lab(0, 1, "4548-4", EARLY, "Type 1 diabetes", _hba1c("8.3")),
         Lab(1, 2, "4548-4", EARLY, "Type 1 diabetes", _hba1c("7.9"))),
        problems=(Problem(E10_65, "2004", "Since age 12; basal glargine with mealtime "
                                          "lispro."),),
        medications=(
            # Illustrative sigs only (the plan's one statement on insulin doses).
            ListMedication(GLARGINE_PEN, "22 units under the skin once daily at bedtime",
                           D(2004, 9, 1), "An outside endocrinology practice",
                           "For type 1 diabetes, with mealtime lispro."),
            ListMedication(LISPRO_PEN, "Under the skin with meals, by carbohydrate count",
                           D(2004, 9, 1), "An outside endocrinology practice",
                           "For type 1 diabetes, with bedtime glargine.")),
        declined="Will book in the new year.")
    return harold, yolanda, walter, diane, raymond, sandra, tyler


PATIENTS = tuple(p.person for p in patients())

#: Robert Miller's revisit a month after the demo day (Vimal's item 6), booked ahead by the front
#: desk two weeks before the demo day: (days from the demo day, reason; Vimal, 7368264912).
ROBERT_REVISIT = (28, "Diabetes follow-up")
ROBERT_BOOKED = -14
#: Robert Miller's metformin written at his 15 Sep 2026 visit (Vimal's item 3; his yes on #85,
#: 7368264912), replacing his reported list entry, with a renewal due on the demo day.
ROBERT = 2
RX_VISIT = D(2026, 9, 15)
RX_SIG = "1,000 mg (2 tablets) by mouth twice daily with meals"
RX_SUPPLY = (Decimal(360), "tablet", 90, 0)
RX_NOTE = (f"Started 2018-05-14. Prescriber then: {DR_GREENE}. 1,000 mg twice daily since "
           "December 2025, reached by 500 mg weekly steps. 90-day supply at the quarterly "
           "visit.")
RX_SIGNED_AFTER = dt.timedelta(minutes=40)
#: The first fill: 87 days before the demo day, so the 90 days' supply ends 2 days after it (a
#: renewal is due); never before the day after the visit (a demo day before 12 Dec ends it 3 to
#: 4 days after).
RX_FILL_BEFORE = 87


#: Harold Foster's walk-in nurse check a week before the demo day, two weeks after his last
#: visit (Anand's yes, 23 Dec; #694): blood pressure up to 146/92, so "uncontrolled
#: hypertension" (latest 140/90 or more, with I10) finds him. His visits, notes and the revisit
#: in three months stay as they are; no note is written for a nurse check.
HAROLD = 13
HAROLD_CHECK_DAYS = -7
HAROLD_CHECK = ("146/92", 78, "205")              # BP, heart rate, weight lb


def harold_check(anchor: dt.date | None = None) -> Reading:
    bp, rate, weight = HAROLD_CHECK
    day = (anchor or demo_day()) + dt.timedelta(days=HAROLD_CHECK_DAYS)
    return r(day.isoformat(), bp, rate, weight)


def rx_filled(anchor: dt.date | None = None) -> dt.datetime:
    day = max((anchor or demo_day()) - dt.timedelta(days=RX_FILL_BEFORE),
              RX_VISIT + dt.timedelta(days=1))
    return dt.datetime.combine(day, dt.time(11, 0), tzinfo=CLINIC_ZONE)


# --------------------------------------------------------------------------------------- loading
def _register(db: Session) -> None:
    """The patients' registration (the demo layer's own helpers), once each."""
    starter.require_dev_environment()
    # As the starter layer: the rule functions name tables without a schema (its comment).
    db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    starter._set_clinic(db, CLINIC_A)
    for p in patients():
        first = p.visits[0].day(demo_day())
        registered = dt.datetime.combine(first, dt.time(9, 30), tzinfo=CLINIC_ZONE) \
            - dt.timedelta(days=7)
        demo._patient(db, p.person, registered)
        demo._coverage(db, p.person)
        starter._ensure(db, "patient_pharmacy", sid(P_PHARMACY, p.person.n), tenant_id=CLINIC_A,
                        patient_id=sid(PATIENT, p.person.n), pharmacy_id=PHARMACY_ID,
                        is_default=True)
    db.flush()


def _at(day: dt.date, time: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, time, tzinfo=CLINIC_ZONE)


def drawn_at(p: CohortPatient, lab: Lab, anchor: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """When a result was collected and reported."""
    time, after = _DRAWN[lab.how]
    collected = _at(p.visits[lab.drawn].day(anchor), time)
    return collected, collected + after


def next_business_day(at: dt.datetime) -> dt.datetime:
    day = at + dt.timedelta(days=1)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


async def _doctor_free(db: AsyncSession, start: dt.datetime, end: dt.datetime) -> bool:
    """No booking of the demo doctor's overlaps (the database refuses a double booking)."""
    return not await _exists(
        db, "SELECT 1 FROM clinical.appointment_participant WHERE actor_practitioner_id = :d "
            "AND ext_blocking AND tstzrange(period_start, period_end) && tstzrange(:s, :e)",
        d=DOCTOR, s=start, e=end)


async def _booking(db: AsyncSession, patient_id: uuid.UUID, kinds: tuple[int, ...], n: int,
                   start: dt.datetime, reason: str, status: str, created: dt.datetime) -> bool:
    """A 20-minute follow-up booking with the demo doctor at the main office, as the history
    books its past visits (``kinds``: the booking's and its participants' and reason's)."""
    appointment_kind, patient_kind, provider_kind, location_kind, reason_kind = kinds
    end = start + dt.timedelta(minutes=20)
    if status == "booked" and not await _doctor_free(db, start, end):
        return False                    # a rehearsal booked today's demo visits there
    appointment = M["appointment"](
        id=sid(appointment_kind, n), status=status, subject_patient_id=patient_id,
        start=start, end=end, minutes_duration=20, created=created,
        ext_appointment_type_id=FOLLOW_UP_TYPE, ext_schedule_id=DOCTOR_SCHEDULE,
        ext_facility_id=FACILITY_A)
    appointment.reason = [M["appointment_reason"](id=sid(reason_kind, n),
                                                  reason_code_text=reason)]
    appointment.participant = [
        M["appointment_participant"](id=sid(patient_kind, n), actor_patient_id=patient_id,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(provider_kind, n), actor_practitioner_id=DOCTOR,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(location_kind, n), actor_location_id=MAIN_OFFICE,
                                     required="required", status="accepted")]
    db.add(appointment)
    await db.flush()
    return True


PAST = (PAST_APPOINTMENT, PA_PATIENT, PA_PROVIDER, PA_LOCATION, PA_REASON)
FUTURE = (FUTURE_APPOINTMENT, FA_PATIENT, FA_PROVIDER, FA_LOCATION, FA_REASON)


def _result(n: int, code: str, value: str) -> fs.ResultIn:
    unit, low, high = (results.RANGES.get((code, "F" if n in FEMALE else "M"))
                       or results.RANGES[(code, "")])
    v = Decimal(value)
    flag = ("H" if high is not None and v > Decimal(high)
            else "L" if low is not None and v < Decimal(low) else None)
    return fs.ResultIn(results.loinc(code), fs.Measured(v, unit),
                       low=Decimal(low) if low is not None else None,
                       high=Decimal(high) if high is not None else None, flag=flag)


def report_ids(anchor: dt.date | None = None) -> list[tuple[int, CohortPatient, Lab]]:
    """Each report's number k (its fixed IDs: ``sid(COHORT_ORDER, k)``, ``sid(COHORT_REPORT,
    k)``), in table order."""
    return [(k, p, lab) for k, (p, lab) in enumerate(
        ((p, lab) for p in patients(anchor) for lab in p.labs), start=1)]


#: The one report left for the demo doctor to acknowledge: Sandra Coleman's HbA1c on the last
#: visit (D-5), and the one note left unsigned.
PENDING_REPORT = next(k for k, p, lab in report_ids() if p.person.n == 18 and lab.ordered == 2)


async def _patient(store: fs.SqlFhirStore, db: AsyncSession, p: CohortPatient, now: dt.datetime,
                   anchor: dt.date) -> int:
    """One patient's visits, problems, medications and results; returns the records written."""
    n, patient_id = p.person.n, sid(PATIENT, p.person.n)
    visits = [v.past_visit(anchor) for v in p.visits]
    held = [v.start + HELD_AFTER <= now for v in visits]
    written = 0
    # The revisit after the last visit, booked at that visit (if the doctor is free then).
    future = None
    if p.booking is not None:
        last = visits[-1]
        start = _at(anchor + dt.timedelta(days=p.booking[0]), dt.time(9, 30))
        if await _booking(db, patient_id, FUTURE, n, start, p.booking[1], "booked",
                          last.start + dt.timedelta(minutes=35)):
            future = sid(FUTURE_APPOINTMENT, n)
    # Each held visit's booking (fulfilled); a visit not held yet stays booked.
    booked: list[uuid.UUID | None] = []
    for i, (v, done) in enumerate(zip(visits, held, strict=True), start=1):
        ok = await _booking(db, patient_id, PAST, n * 10 + i, v.start, v.reason,
                            "fulfilled" if done else "booked",
                            v.start - dt.timedelta(days=21))
        booked.append(sid(PAST_APPOINTMENT, n * 10 + i) if ok else None)
    encounters: dict[int, uuid.UUID] = {}
    for i, (v, raw, done) in enumerate(zip(visits, p.visits, held, strict=True)):
        if not done:
            continue
        if i + 1 < len(visits):          # booked as the next visit
            months = v.revisit_months or _months(v.day, visits[i + 1].day)
            follow_up: tuple[int, uuid.UUID | None, str | None] = (
                (months, booked[i + 1], None) if booked[i + 1] is not None
                else (months, None, p.declined))
        elif future is not None and p.booking is not None:
            revisit = anchor + dt.timedelta(days=p.booking[0])
            follow_up = (v.revisit_months or _months(v.day, revisit), future, None)
        else:
            follow_up = (v.revisit_months or 3, None, p.declined)
        appointment = booked[i]
        if appointment is None:          # a fulfilled booking never blocks, so never None here
            continue
        encounters[i] = await _visit(store, db, patient_id, n * 10 + i + 1, v,
                                     raw.reading(anchor), p.height_in, appointment, follow_up,
                                     sign=raw.signed)
        written += 1
    if not encounters:
        return written
    first = encounters[min(encounters)]
    for problem in p.problems:
        if problem.at not in encounters:
            continue
        await store.create_problem(db, fs.ProblemIn(
            patient_id=patient_id, code=problem.code, onset=problem.onset, note=problem.note,
            clinical_status="resolved" if problem.abatement else "active",
            abatement=problem.abatement, encounter_id=encounters[problem.at]))
    started = {v.day: (encounters[i], v.start) for i, v in enumerate(visits) if i in encounters}
    for m in p.medications:
        if m.started > now.date():
            continue
        encounter, at = started.get(m.started, (first, visits[min(encounters)].start))
        note = (f"Started {m.started.isoformat()}. Prescriber: {m.prescriber}. {m.why}"
                + (f" Stopped {m.ended.isoformat()}: {m.stop_reason}" if m.ended else ""))
        await _record_as_imported(db, fs.MedicationIn(
            patient_id=patient_id, medication=m.product, dosage_text=m.sig,
            status="stopped" if m.ended else "active", note=note, encounter_id=encounter),
            at, m.stop_reason)
    await store.record_social_history(db, fs.SocialHistoryIn(
        patient_id=patient_id, code=TOBACCO, value=p.smoking,
        effective=visits[min(encounters)].day.isoformat(), encounter_id=first))
    return written


async def _results(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                   anchor: dt.date) -> int:
    """Every report whose order's visit was held and which was issued before ``now``."""
    written = 0
    for k, p, lab in report_ids(anchor):
        if await _exists(db, "SELECT 1 FROM clinical.diagnostic_report WHERE id = :r",
                         r=sid(COHORT_REPORT, k)):
            continue
        n = p.person.n
        order_visit = p.visits[lab.ordered].past_visit(anchor)
        encounter = (await db.execute(text(
            "SELECT id FROM clinical.encounter WHERE appointment_id = :a "
            "AND status <> 'entered-in-error'"),
            {"a": sid(PAST_APPOINTMENT, n * 10 + lab.ordered + 1)})).scalar_one_or_none()
        collected, issued = drawn_at(p, lab, anchor)
        if encounter is None or issued > now:
            continue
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


async def _robert(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                  anchor: dt.date) -> int:
    """Robert Miller's metformin written in the clinic, and his revisit a month after the demo
    day. Skipped when already there."""
    written = await _robert_prescription(store, db, now, anchor)
    days, reason = ROBERT_REVISIT
    if await db.get(M["appointment"], sid(FUTURE_APPOINTMENT, ROBERT)) is None and \
            await _booking(db, sid(PATIENT, ROBERT), FUTURE, ROBERT,
                           _at(anchor + dt.timedelta(days=days), dt.time(9, 30)), reason,
                           "booked", min(now, _at(anchor + dt.timedelta(days=ROBERT_BOOKED),
                                                  dt.time(10, 0)))):
        written += 1
    return written


async def _robert_prescription(store: fs.SqlFhirStore, db: AsyncSession,
                               now: dt.datetime, anchor: dt.date) -> int:
    """Robert Miller's metformin, written, signed and sent at his 15 Sep 2026 visit and first
    filled ``RX_FILL_BEFORE`` days before the demo day. Skipped when already there."""
    from app.db.seed.linda import _sign_as_imported

    patient, written = sid(PATIENT, ROBERT), 0
    MR = M["medication_request"]
    order = (await db.execute(select(MR.id).where(
        MR.subject_patient_id == patient, MR.intent == "order",
        MR.medication_codeable_concept_code == METFORMIN_500.code))).scalar_one_or_none()
    encounter = await results._current_visit(db, ROBERT, RX_VISIT)
    if order is None and encounter is not None:
        start = _at(RX_VISIT, dt.time(9, 30))
        quantity, unit, days, refills = RX_SUPPLY
        draft = await store.create_prescription(db, fs.PrescriptionIn(
            patient_id=patient, medication=METFORMIN_500, encounter_id=encounter,
            dosage_text=RX_SIG, quantity=fs.DispenseQuantity(quantity, unit), days_supply=days,
            refills=refills, substitution_allowed=True, pharmacy_id=PHARMACY_ID))
        db.add(M["annotation"](medication_request_id=draft.id, text=RX_NOTE,
                               time=start + RX_SIGNED_AFTER))
        await db.flush()
        version = (await db.execute(select(MR.meta_version_id).where(MR.id == draft.id))
                   ).scalar_one()
        await store.record_safety_check(db, draft.id, (), if_version=version)
        await _sign_as_imported(db, draft.id, version, start + RX_SIGNED_AFTER)
        order = draft.id
        written += 1
    filled = rx_filled(anchor)
    if order is not None and filled <= now and await db.get(ErxTransaction,
                                                            sid(RX_FILL, 1)) is None:
        db.add(ErxTransaction(id=sid(RX_FILL, 1), medication_request_id=order,
                              patient_id=patient, pharmacy_id=PHARMACY_ID, message_type="RxFill",
                              direction="inbound", status="received", occurred_at=filled,
                              created_by_user_id=DOCTOR_USER, updated_by_user_id=DOCTOR_USER))
        await db.flush()
        written += 1
    return written


async def _harold_check(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime,
                        anchor: dt.date) -> int:
    """Harold Foster's nurse check (``harold_check``), once, by its fixed ID; never before his
    visits are written, nor in the future."""
    reading = harold_check(anchor)
    if (await db.get(M["encounter"], sid(NURSE_CHECK, HAROLD)) is not None
            or not await _exists(db, "SELECT 1 FROM clinical.patient WHERE id = :p",
                                 p=sid(PATIENT, HAROLD))
            or history._at(reading.day) + dt.timedelta(minutes=15) > now):
        return 0
    await _nurse_visit(store, db, sid(PATIENT, HAROLD), reading, sid(NURSE_CHECK, HAROLD))
    return 1


async def _acknowledge(db: AsyncSession, now: dt.datetime) -> int:
    """Every seeded report reviewed by the demo doctor one business day after it was issued,
    but the one left to acknowledge; insert-only, once."""
    reports = [(sid(results.LAB_REPORT, k), sid(RESULT_ACK, k))
               for k in range(1, len(results.STUDIES) + 1)]
    reports += [(sid(COHORT_REPORT, k), sid(RESULT_ACK, 1000 + k))
                for k, _, _ in report_ids() if k != PENDING_REPORT]
    written = 0
    for report_id, ack_id in reports:
        if await db.get(ResultAcknowledgement, ack_id) is not None:
            continue
        found = (await db.execute(text(
            "SELECT meta_version_id, issued FROM clinical.diagnostic_report WHERE id = :r"),
            {"r": report_id})).one_or_none()
        if found is None:
            continue
        at = next_business_day(found.issued.astimezone(CLINIC_ZONE))
        if at > now:
            continue
        db.add(ResultAcknowledgement(id=ack_id, diagnostic_report_id=report_id,
                                     report_version_id=found.meta_version_id,
                                     user_id=DOCTOR_USER, action="reviewed", acknowledged_at=at,
                                     created_by_user_id=DOCTOR_USER,
                                     updated_by_user_id=DOCTOR_USER))
        written += 1
    await db.flush()
    return written


async def _pending(db: AsyncSession, anchor: dt.date) -> int:
    """The demo doctor's inbox items: the unsigned note and the result to acknowledge."""
    sandra = next(p for p in patients(anchor) if p.person.n == 18)
    i = len(sandra.visits)
    found = (await db.execute(text(
        "SELECT e.id AS encounter, e.period_end, c.id AS note FROM clinical.encounter e "
        "JOIN clinical.composition c ON c.encounter_id = e.id AND c.status = 'preliminary' "
        "WHERE e.appointment_id = :a"), {"a": sid(PAST_APPOINTMENT, 18 * 10 + i)})).one_or_none()
    written = 0
    if found is not None and await db.get(WorkItem, sid(WORK_ITEM, 1)) is None:
        db.add(WorkItem(id=sid(WORK_ITEM, 1), item_type="unsigned-note", status="open",
                        priority=3, title="Sign the note: Sandra Coleman, prediabetes follow-up",
                        assigned_user_id=DOCTOR_USER, facility_id=FACILITY_A,
                        escalation_level=0, patient_id=sid(PATIENT, 18),
                        encounter_id=found.encounter, composition_id=found.note,
                        created_at=found.period_end, created_by_user_id=DOCTOR_USER,
                        updated_by_user_id=DOCTOR_USER))
        written += 1
    report = (await db.execute(text(
        "SELECT encounter_id, issued FROM clinical.diagnostic_report WHERE id = :r"),
        {"r": sid(COHORT_REPORT, PENDING_REPORT)})).one_or_none()
    if report is not None and await db.get(WorkItem, sid(WORK_ITEM, 2)) is None:
        db.add(WorkItem(id=sid(WORK_ITEM, 2), item_type="result-review", status="open",
                        priority=3, title="Review the result: Sandra Coleman, HbA1c",
                        assigned_user_id=DOCTOR_USER, facility_id=FACILITY_A,
                        escalation_level=0, patient_id=sid(PATIENT, 18),
                        encounter_id=report.encounter_id,
                        diagnostic_report_id=sid(COHORT_REPORT, PENDING_REPORT),
                        created_at=report.issued, created_by_user_id=DOCTOR_USER,
                        updated_by_user_id=DOCTOR_USER))
        written += 1
    await db.flush()
    return written


async def load_cohort(engine: AsyncEngine, now: dt.datetime | None = None,
                      anchor: dt.date | None = None) -> int:
    """Writes what is missing as of ``now`` (the reset's time; the clock when None); returns how
    many records it wrote. ``anchor``: the day the relative dates count from (the demo day,
    ``demo.DEMO_DAY``, when None)."""
    now = now or dt.datetime.now(dt.UTC)
    anchor = anchor or demo_day()
    store, written = SeedFhirStore(), 0
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-cohort', true)"), {"t": str(CLINIC_A)})
        await _as_user(db, DOCTOR_USER)
        for p in patients(anchor):
            if not await _exists(db, "SELECT 1 FROM clinical.appointment WHERE id = :a",
                                 a=sid(PAST_APPOINTMENT, p.person.n * 10 + 1)):
                written += await _patient(store, db, p, now, anchor)
        written += await _results(store, db, now, anchor)
        written += await _robert(store, db, now, anchor)
        written += await _harold_check(store, db, now, anchor)
        written += await _acknowledge(db, now)
        written += await _pending(db, anchor)
    return written


def run(engine: Engine, now: dt.datetime | None = None) -> int:
    """The registration (synchronous, the demo layer's helpers), then ``load_cohort``, on the
    same database and login."""
    with Session(engine) as db, db.begin():
        _register(db)
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_cohort(async_engine, now)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
