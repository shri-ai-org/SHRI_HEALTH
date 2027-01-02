"""The demo layer (issue #85; demo 20 Nov): the starter layer plus a pharmacy and the main
practice's connections to the simulated pharmacy and lab, the lab and its tests, more payers,
the consent requirements, and synthetic patients with their coverage, preferred pharmacy and
appointments on the demo day, plus 500 more synthetic patients without appointments
(``population()``).
The same rules as the starter layer: synthetic only, fixed IDs, inserted only if missing, so a
second run changes nothing; it runs as shri_migrator with the clinic set, so forced RLS checks
every row.

Each patient's MRN comes from ``admin.next_mrn()`` when the patient is first created, as
registration takes it.

The demo users are the accounts of Thulasi's realms (#152, IDs posted on #85), with fixed
Keycloak user IDs: four staff users (an ``app_user`` each, ``keycloak_subject`` = the Keycloak
user ID, and a ``user_role`` row at the main office for its role, against migration 0017's
platform roles) and the demo patient's active portal account (``keycloak_user_id``), linked to
the patient with the demo visit. No password is stored or seeded: they live in Keycloak.

Every demo provider is also bookable all day, 00:00 to 23:59 every day of the week
(``_daily_schedules``): weekly recurring rules with no end date, so a rehearsal at any hour, the
demo or a revisit weeks ahead has free times. Today's visits (``TODAYS_VISITS``, Lorraine
Harrington first) start just after the reset, but not before the clinic opens at 07:30
(``visit_starts``), or from 09:00 when SHRI_DEMO_DAY names the day. The seed's
environment guard is unchanged.
"""
from __future__ import annotations

import datetime as dt
import importlib
import logging
import os
import random
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, FACILITY_A
from app.db.models import MAPPERS, systems
from app.db.seed import starter
from app.db.seed.starter import PAYER, PRACTICE_PAYER, SCHEDULE, SITE, VISIT, _ensure, sid
from app.modules.orders.order_repository import IMAGING_CATEGORY

M = MAPPERS
logger = logging.getLogger(__name__)

# Kinds of fixed ID, after the starter layer's.
PHARMACY, CONSENT_REQUIREMENT, PATIENT, P_NAME, P_TELECOM, P_ADDRESS, P_MRN, P_LANGUAGE, \
    COVERAGE, C_PAYOR, C_MEMBER, C_GROUP, APPOINTMENT, A_PATIENT, A_PROVIDER, \
    P_PHARMACY, A_LOCATION, DEMO_USER, DEMO_USER_ROLE, PORTAL_ACCOUNT, DAILY_RULE, \
    ERX_ENDPOINT, CLEARINGHOUSE_ENDPOINT = range(21, 44)
P_EMAIL, P_RACE, P_ETHNICITY, P_EMPLOYER, P_PCP, C_PLAN, C_COPAY, BOOKING_SETTING, \
    BOOKABLE_TYPE = range(44, 53)
#: The history's past visits (app.db.seed.history), n = patient n * 10 + the visit's number.
PAST_APPOINTMENT, PA_PATIENT, PA_PROVIDER, PA_LOCATION, PA_STEP, PA_ROOM, PA_FOLLOW_UP, \
    PA_REASON, A_REASON = range(53, 62)
AI_FEATURE = 62
#: The demo clinic's email connection (after demo data pack 2's 73-82).
NOTIFICATION_ENDPOINT = 83
#: The simulated lab (after the results seed's 63-65 and #479's 66-68 for the secure messages):
#: its connection, the lab, its tests and their codes (n = test n * 10 + the code's number).
LAB_ENDPOINT, LAB_PROVIDER, COMPENDIUM_TEST, COMPENDIUM_CODE = range(69, 73)
#: The clinic's order sets (D135) and their items (n = the set's n * 10 + the item's number).
ORDER_SET, ORDER_SET_ITEM = range(105, 107)

#: The demo clinic's zone: its main office's (San Jose, America/Los_Angeles), from the starter.
CLINIC_ZONE = ZoneInfo(starter.PRACTICES[0].facilities[0][3])
DEMO_DAY_SETTING = "SHRI_DEMO_DAY"


def _demo_day(now: dt.datetime | None = None) -> dt.date:
    """SHRI_DEMO_DAY (YYYY-MM-DD, a day in the clinic's zone) when set; otherwise the reset day
    in the clinic's zone, so a rehearsal on any day has the demo patients booked that day
    (Vimal's run check on #85). The demo itself is Friday 20 November 2026: set it for that
    reset, or reset that day. The clinic's day starts at midnight in San Jose, 13:30 IST in
    November."""
    if value := os.environ.get(DEMO_DAY_SETTING, "").strip():
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError(value)
            return dt.date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{DEMO_DAY_SETTING} must be a date as YYYY-MM-DD (for example "
                             f"2026-11-20), not {value!r}") from None
    return (now or dt.datetime.now(dt.UTC)).astimezone(CLINIC_ZONE).date()


#: The day the demo patients are booked, at the main office.
DEMO_DAY = _demo_day()


#: Today's demo visits, in booking order (Vimal's list on #85, 29 Dec): Lorraine Harrington
#: (checked in and roomed, ``visit_today``), Gerald Whitaker, Leonard Haskins, Robert Miller,
#: Patricia Davis, Linda Thompson, Maria Gonzalez, James Wilson, then the nine brain-bleed
#: patients of #870 (``bleeds``), back to back, each as long as
#: its visit type. Every patient listed has a full chart (``test_seed_todays_list``). Nobody
#: else is booked today: Hannah Price, David Nguyen, Emily Carter, Daniel Brooks and Sofia
#: Ramirez keep their charts, with no demo-day visit.
#: Each entry is (seed module, patient n): the module's ``PATIENTS`` has the patient, with its
#: ``visit`` (and ``reason``) set, and the module's ``_register(db)`` registers its patients;
#: ``load_demo`` registers each listed module's patients, then books the day in this order. A
#: later module's patients are appended in one line, as ``bleeds``' are.
TODAYS_VISITS: tuple[tuple[str, int], ...] = (
    ("stroke", 22), ("stroke", 20), ("stroke", 21),
    ("demo", 2), ("demo", 5), ("demo", 3), ("demo", 7), ("demo", 4),
    *(("bleeds", n) for n in range(23, 32)),
)
VISIT_ORDER = tuple(n for _, n in TODAYS_VISITS)
#: The first visit starts at the next 5-minute mark at least this long after the reset...
FIRST_VISIT_LEAD = dt.timedelta(minutes=10)
#: ...and never before the clinic opens, so a reset just after midnight books the day from
#: 07:30, not 00:15 (Vimal's walkthrough on dep, bug 3, #85 7995947385).
DAY_OPENS = dt.time(7, 30)
#: ...unless SHRI_DEMO_DAY names the day: then at fixed clock times from 09:00 (relative times
#: make no sense for another day).
FIXED_DAY_START = dt.time(9, 0)
#: Every visit stays on the day: the last ends by 23:55 (availability ends at 23:59).
LATEST_END = dt.time(23, 55)


def visit_starts(now: dt.datetime, zone: ZoneInfo, minutes: Sequence[int],
                 day: dt.date | None = None) -> list[dt.datetime]:
    """Each visit's start, back to back, in ``zone`` (wall-clock arithmetic, so a DST change
    doesn't shift them). Without ``day``: on ``now``'s day there, the first at the next 5-minute
    mark at least ``FIRST_VISIT_LEAD`` after ``now`` and not before ``DAY_OPENS``; if the last
    would end after
    ``LATEST_END``, the whole run moves earlier on the same day (check-in is same-day only). With
    ``day``: from ``FIXED_DAY_START`` on that day."""
    if day is not None:
        first = dt.datetime.combine(day, FIXED_DAY_START)
    else:
        local = now.astimezone(zone).replace(tzinfo=None)
        day = local.date()
        earliest = max(local + FIRST_VISIT_LEAD, dt.datetime.combine(day, DAY_OPENS))
        first = earliest.replace(second=0, microsecond=0)
        if first < earliest:
            first += dt.timedelta(minutes=1)
        first += dt.timedelta(minutes=-first.minute % 5)    # up to the next 5-minute mark
        latest = dt.datetime.combine(day, LATEST_END)
        if first + dt.timedelta(minutes=sum(minutes)) > latest:
            first = latest - dt.timedelta(minutes=sum(minutes))
    starts, at = [], first
    for length in minutes:
        starts.append(at.replace(tzinfo=zone))
        at += dt.timedelta(minutes=length)
    return starts


def _explicit_demo_day() -> dt.date | None:
    """SHRI_DEMO_DAY's day when it is set, else None (the reset day, with relative times)."""
    return DEMO_DAY if os.environ.get(DEMO_DAY_SETTING, "").strip() else None
#: The pharmacy the prescription goes to (Thulasi's simulated pharmacy answers for it).
PHARMACY_ID = sid(PHARMACY, 1)

#: (n, name, payer type). Payer 1 is the starter layer's.
PAYERS = ((2, "Sunvale Medicare Advantage Plan", "medicare-advantage"),
          (3, "State Medicaid", "medicaid"))
#: Each payer's plan on the card, and its office-visit copay in USD (D40): the plan copay
#: (Coverage.costToBeneficiary). The front desk's copay on screen is the eligibility answer's.
PLANS = {1: ("Calvara Health Plan PPO Gold", Decimal("30.00")),
         2: ("Sunvale Medicare Advantage HMO", Decimal("20.00")),
         3: ("Sunvale Medicaid Managed Care", Decimal("4.00"))}

#: (kind, title, required). Policy version 2026-10, effective 1 Oct 2026.
CONSENTS = (
    ("treatment", "Consent to treatment", True),
    ("privacy-notice", "Notice of privacy practices", True),
    ("financial", "Financial responsibility and assignment of benefits", True),
    ("telehealth", "Telehealth consent", False),
    ("ambient-recording", "Recording of the visit for note drafting", False),
)


@dataclass(frozen=True)
class EmergencyContact:
    given: str
    family: str
    relationship: str                   # v3 RoleCode of the family relationship (WIFE, DAU, ...)
    relationship_display: str
    phone: str
    gender: str
    birth_date: dt.date
    street: str | None = None           # None: lives with the patient

    @property
    def email(self) -> str:
        return f"{self.given}.{self.family}@{starter.EMAIL_DOMAIN}".lower()


@dataclass(frozen=True)
class DemoPatient:
    n: int
    given: str
    family: str
    birth_date: dt.date
    gender: str
    phone: str                          # E.164, in the fictional 555-01xx range
    street: str
    payer: int | None                   # PAYER n, or self-pay
    #: (time at the main office, visit type, provider index), or None for no appointment
    visit: tuple[dt.time, str, int] | None
    # The registration fields the demo screens show (Vimal's order, 11 Nov). Empty for the
    # demo visit's new patient and the 500, whom the front desk completes live.
    email: str | None = None
    marital_status: str | None = None   # v3 MaritalStatus
    race: tuple[str, str] | None = None         # (OMB category code, text)
    ethnicity: tuple[str, str] | None = None    # (OMB category code, text)
    occupation: str | None = None
    industry: str | None = None
    employer: str | None = None
    pcp: int | None = None              # the primary care provider's index
    emergency: EmergencyContact | None = None
    history: bool = False               # past visits and history (app.db.seed.history)
    restricted: bool = False            # a restricted chart (D37), with its Provenance
    #: The demo-day visit's reason (else ``DEMO_DAY_REASONS``'s, if any).
    reason: str | None = None


WHITE, BLACK, ASIAN = ("2106-3", "White"), ("2054-5", "Black or African American"), \
    ("2028-9", "Asian")
HISPANIC, NOT_HISPANIC = ("2135-2", "Hispanic or Latino"), ("2186-5", "Not Hispanic or Latino")


def _shown(n: int, given: str, family: str, born: dt.date, gender: str, payer: int,
           visit: tuple[dt.time, str, int] | None, marital: str, race: tuple[str, str],
           ethnicity: tuple[str, str], occupation: str, industry: str, employer: str,
           emergency: EmergencyContact, *, history: bool = False,
           restricted: bool = False) -> DemoPatient:
    return DemoPatient(
        n, given, family, born, gender, f"+1408555{100 + n:04d}", f"{n}{n} Brenwick Avenue",
        payer, visit, f"{given}.{family}@{starter.EMAIL_DOMAIN}".lower(), marital, race, ethnicity,
        occupation, industry, employer, 3, emergency, history, restricted)


#: The demo patients (Vimal's direct messages, 11 Nov: realistic names; D112's amendment is
#: his). Patient 1 is the demo visit's new patient, named as Keycloak's demo.patient. Patients 2
#: to 7 have a year of history; 6 is restricted. Patients 8 to 12 have complete registration and
#: insurance and no clinical history, by design. Only 2, 3, 4, 5 and 7 have a visit today
#: (``TODAYS_VISITS``); 1, 6 and 8 to 10 had one until Vimal's list of 29 Dec. Every person,
#: address, phone and employer is fictional; the birth dates give the ages Vimal asked for on
#: the demo day.
PATIENTS = (
    DemoPatient(1, "Hannah", "Price", dt.date(1990, 3, 14), "female", "+14085550142",
                "42 Brenwick Avenue", 1, None),
    _shown(2, "Robert", "Miller", dt.date(1958, 7, 2), "male", 2, (dt.time(9, 40), "FU", 3),
           "M", WHITE, NOT_HISPANIC, "Hardware store sales associate (part time)",
           "Retail trade", "Brenwick Hardware Co.",
           EmergencyContact("Susan", "Miller", "WIFE", "wife", "+14085550152", "female",
                            dt.date(1960, 2, 19)), history=True),
    _shown(3, "Linda", "Thompson", dt.date(1969, 3, 18), "female", 1,
           (dt.time(10, 0), "FU", 3), "D", BLACK, NOT_HISPANIC, "Warehouse supervisor",
           "Transportation and warehousing", "Brenwick Logistics Inc.",
           EmergencyContact("Karen", "Thompson", "SIS", "sister", "+14085550153", "female",
                            dt.date(1972, 8, 4), "53 Brenwick Court"),
           history=True),
    _shown(4, "James", "Wilson", dt.date(1981, 8, 9), "male", 1,
           (dt.time(10, 20), "ANNUAL", 3), "M", WHITE, NOT_HISPANIC, "High school teacher",
           "Educational services", "Brenwick Unified School District",
           EmergencyContact("Megan", "Wilson", "WIFE", "wife", "+14085550154", "female",
                            dt.date(1983, 1, 27)), history=True),
    _shown(5, "Patricia", "Davis", dt.date(1965, 2, 11), "female", 1,
           (dt.time(11, 0), "FU", 3), "W", WHITE,
           NOT_HISPANIC, "Accountant", "Finance and insurance",
           "Brenwick Accounting Partners",
           EmergencyContact("Emily", "Davis", "DAU", "daughter", "+14085550155", "female",
                            dt.date(1991, 5, 6), "55 Brenwick Court"), history=True),
    _shown(6, "David", "Nguyen", dt.date(1987, 5, 27), "male", 3, None, "S", ASIAN,
           NOT_HISPANIC, "Software developer", "Information",
           "Brenwick Software Studio",
           EmergencyContact("Linh", "Nguyen", "MTH", "mother", "+14085550156", "female",
                            dt.date(1962, 11, 12), "56 Brenwick Court"), history=True,
           restricted=True),
    _shown(7, "Maria", "Gonzalez", dt.date(1954, 10, 3), "female", 2,
           (dt.time(11, 40), "FU", 3), "W", WHITE,
           HISPANIC, "Library aide (part time, retired teacher)", "Information",
           "Brenwick Community Library",
           EmergencyContact("Carlos", "Gonzalez", "SON", "son", "+14085550157", "male",
                            dt.date(1979, 7, 15), "57 Brenwick Court"), history=True),
    _shown(8, "Emily", "Carter", dt.date(1992, 6, 14), "female", 1, None, "M", WHITE,
           NOT_HISPANIC, "Registered nurse", "Health care and social assistance",
           "Brenwick Regional Hospital",
           EmergencyContact("Ryan", "Carter", "HUSB", "husband", "+14085550158", "male",
                            dt.date(1990, 10, 2))),
    _shown(9, "Daniel", "Brooks", dt.date(1974, 1, 22), "male", 1, None, "M", BLACK,
           NOT_HISPANIC, "Electrician", "Construction", "Brenwick Electric LLC",
           EmergencyContact("Angela", "Brooks", "WIFE", "wife", "+14085550159", "female",
                            dt.date(1976, 4, 23))),
    _shown(10, "Sofia", "Ramirez", dt.date(1985, 9, 30), "female", 3, None, "S", WHITE,
           HISPANIC, "Restaurant manager", "Accommodation and food services",
           "Brenwick Family Restaurant",
           EmergencyContact("Rosa", "Ramirez", "MTH", "mother", "+14085550160", "female",
                            dt.date(1961, 3, 8), "60 Brenwick Court")),
    _shown(11, "Michael", "Chen", dt.date(1963, 4, 5), "male", 1, None, "M", ASIAN,
           NOT_HISPANIC, "Civil engineer", "Professional, scientific and technical services",
           "Brenwick Engineering Group",
           EmergencyContact("Grace", "Chen", "WIFE", "wife", "+14085550161", "female",
                            dt.date(1965, 9, 14))),
    _shown(12, "Aisha", "Johnson", dt.date(1997, 3, 19), "female", 3, None, "S", BLACK,
           NOT_HISPANIC, "Graduate student", "Educational services",
           "Brenwick State University",
           EmergencyContact("Denise", "Johnson", "MTH", "mother", "+14085550162", "female",
                            dt.date(1970, 12, 1), "62 Brenwick Court")),
)
#: The reason for visit on the demo day's bookings of the history patients (the booking's note,
#: which rooming shows and the MA can change).
DEMO_DAY_REASONS = {2: "Diabetes and blood pressure follow-up",
                    3: "Back pain follow-up",
                    4: "Annual physical; asthma check",
                    5: "Breast cancer survivorship follow-up",
                    7: "COPD and knee pain follow-up"}
#: The patients the demo screens show (the completeness check's list): every patient above but
#: the demo visit's new patient, whom the front desk and rooming complete live.
SHOWN_PATIENTS = tuple(p for p in PATIENTS if p.emergency is not None)


#: The rest of the practice's synthetic patients (Vimal's order, 10 Nov): enough for a realistic
#: patient search and schedule, with no appointments, so the demo day above is unchanged. They
#: come from a fixed seed, so every run makes the same people with the same IDs (n 1001 to
#: 1500). Their names are the generated ones with the digits stripped, unique in the clinic
#: (D112 as amended; app.db.seed.names).
POPULATION_SIZE = 500
POPULATION_FIRST = 1001


#: Home towns in Santa Clara County, California (real city names and ZIP codes; the streets are
#: invented). The shown patients live in San Jose; the bulk patients take one by their number,
#: so their homes, like their names, never change.
PLACES = (("San Jose", "95112"), ("San Jose", "95125"), ("San Jose", "95126"),
          ("Santa Clara", "95050"), ("Sunnyvale", "94086"), ("Campbell", "95008"),
          ("Milpitas", "95035"), ("Cupertino", "95014"))


def home_place(n: int) -> tuple[str, str]:
    """A patient's (city, ZIP): San Jose for the shown patients, the table by number otherwise."""
    return PLACES[n % 3] if n < POPULATION_FIRST else PLACES[n % len(PLACES)]


def population() -> tuple[DemoPatient, ...]:
    """The 500 patients, the same on every run: a fixed seed, never the clock or chance. The
    random stream is drawn exactly as when the names carried digits, so birth dates, sex,
    phones, streets and payers are unchanged; a name is its stems without the digits, or the
    next name ``names.Rules`` allows when that one repeats or would confuse a demo screen."""
    from app.db.seed import names

    rng = random.Random(20261120)  # noqa: S311 (the same people every run, not a secret)
    rules = names.Rules(
        named=[(p.given, p.family) for p in PATIENTS],
        reserved=[*(f"{p.emergency.given} {p.emergency.family}" for p in PATIENTS if p.emergency),
                  *(f"{given} {family}" for _, family, given, *_ in starter.PROVIDERS),
                  *(name for _, _, _, name, _, _ in DEMO_USERS)])
    out = []
    for n in range(POPULATION_FIRST, POPULATION_FIRST + POPULATION_SIZE):
        gender = rng.choice(("female", "male"))
        born = dt.date(1940, 1, 1) + dt.timedelta(days=rng.randrange(80 * 365))
        given_stem = rng.randrange(len(names.STEM_GIVEN))
        rng.randrange(100, 1000)                 # the given name's digits, now dropped
        family_stem = rng.randrange(len(names.STEM_FAMILY))
        rng.randrange(10, 1000)                  # the family name's digits, now dropped
        given, family = rules.take(n, given_stem, family_stem)
        out.append(DemoPatient(
            n, given, family, born, gender,
            f"+1408555{rng.randrange(100, 200):04d}",     # the fictional 555-01xx range
            f"{rng.randrange(1, 999)} Brenwick Avenue", rng.choice((1, 2, 3, None)), None))
    return tuple(out)


def _payers(db: Session) -> None:
    starter._set_clinic(db, None)
    _ensure(db, "pharmacy", PHARMACY_ID, ncpdp_id="9999991", name="Larkwood Pharmacy",
            phone="+14085550190", address_line="1450 Meridian Avenue", city="San Jose",
            state="CA", postal_code="95125", is_mail_order=False, is_active=True)
    for n, name, kind in PAYERS:
        _ensure(db, "payer", sid(PAYER, n), name=name, payer_type=kind)
    starter._set_clinic(db, CLINIC_A)
    for n, _, _ in PAYERS:
        _ensure(db, "practice_payer", sid(PRACTICE_PAYER, n), tenant_id=CLINIC_A,
                payer_id=sid(PAYER, n))
    # The connection a signed prescription is sent through (D97, D99): Thulasi's simulated
    # pharmacy, which answers only where SIMULATED_PARTNERS is on (never in production). No
    # secret: the simulated adapter needs none.
    _ensure(db, "integration_endpoint", sid(ERX_ENDPOINT, 1), tenant_id=CLINIC_A, kind="erx",
            adapter="simulated-erx", name="E-prescribing network", environment="test",
            baa_on_file=False, is_active=True)
    # And the one eligibility's 270 goes through (demo step 3, Thulasi on #85): the simulated
    # payer, on the same terms. Member IDs with NOTFOUND, INACTIVE or ERROR give those answers;
    # any other an active plan with a $25.00 copay.
    _ensure(db, "integration_endpoint", sid(CLEARINGHOUSE_ENDPOINT, 1), tenant_id=CLINIC_A,
            kind="clearinghouse", adapter="simulated-clearinghouse",
            name="Eligibility clearinghouse", environment="test", baa_on_file=False,
            is_active=True)
    # And the clinic's email (Thulasi on #85, 7506002006): without a `notification` connection
    # enqueue() answers 503, so nothing can queue an email. The worker maps adapter `email`
    # (integration/mail.py): the team's addresses through Brevo, any other to Mailpit, and with
    # no mail route it sends nothing. No secret here: Brevo's key stays in OpenBao.
    _ensure(db, "integration_endpoint", sid(NOTIFICATION_ENDPOINT, 1), tenant_id=CLINIC_A,
            kind="notification", adapter="email",
            name="Patient email", environment="test",
            baa_on_file=False, is_active=True)


#: The simulated lab's orderable tests (n, the lab's test code, LOINC, specimen, panel). Each
#: name and LOINC display is the results seed's (results.SHORT, results.LOINC: the codes NLM's
#: LOINC data gives, checked there), so a new result reads like the seeded ones. The last is an
#: imaging study: it also carries SNOMED CT 363679005 (Imaging), which is how the compendium
#: marks one (it has no category column; contract_mapping.yaml, "Lab compendium").
LAB_TESTS = ((1, "A1C", "4548-4", "Whole blood", False),
             (2, "UACR", "9318-7", "Urine", False),
             (3, "LIPID", "24331-1", "Serum or plasma", True),
             (4, "BMP", "24321-2", "Serum or plasma", True),
             (5, "CBC", "58410-2", "Whole blood", True),
             (6, "CXR", "36643-5", None, False))
IMAGING_TESTS = frozenset({6})


#: The clinic's order sets (D135: editing them is P1, so they come from the seed; Vimal on #85,
#: 8122260661). **Provisional:** the items are for Vimal and the clinical advisors to confirm.
#: Only the simulated lab's tests (``LAB_TESTS`` n): applying a set makes laboratory and imaging
#: items with a compendium test only (order_batch_service), so a referral, a nurse instruction or
#: a test the lab doesn't offer would refuse the whole set; and never a medication (D97, D110).
#: (n, code, name, description, specialty, ((test n, priority, ticked by default), ...)).
ORDER_SETS = (
    (1, "pre-procedure-radiology", "Pre-procedure radiology",
     "Kidney function and blood count before a contrast or interventional radiology "
     "procedure.", "radiology",
     ((4, "routine", True), (5, "routine", True), (6, "routine", False))),
    (2, "post-procedure", "Post-procedure",
     "Blood count and kidney function after a procedure.", None,
     ((5, "routine", True), (4, "routine", True))),
    (3, "stroke-admission", "Stroke admission",
     "First blood tests for a suspected stroke, with the risk-factor tests to tick if wanted. "
     "Head imaging is ordered on its own.",
     "neurology",
     ((5, "stat", True), (4, "stat", True), (1, "routine", False), (3, "routine", False))),
)


def _order_sets(db: Session) -> None:
    """The clinic's order sets (``ORDER_SETS``), for every user of the demo clinic. Reference
    data: no patient. A set or item already there is left as it is."""
    for n, code, name, description, specialty, items in ORDER_SETS:
        _ensure(db, "order_set", sid(ORDER_SET, n), tenant_id=CLINIC_A, owner_user_id=None,
                code=code, name=name, is_active=True, description=description,
                specialty=specialty)
        for k, (test, priority, ticked) in enumerate(items, start=1):
            _ensure(db, "order_set_item", sid(ORDER_SET_ITEM, n * 10 + k), tenant_id=CLINIC_A,
                    order_set_id=sid(ORDER_SET, n), sequence=k,
                    compendium_test_id=sid(COMPENDIUM_TEST, test),
                    kind="imaging" if test in IMAGING_TESTS else "laboratory",
                    default_priority=priority, selected_by_default=ticked)


def _simulated_lab(db: Session) -> None:
    """The demo clinic's lab (Thulasi on #85): the connection a signed order is sent through,
    Thulasi's simulated lab and imaging center (adapter ``simulated-lab``, which answers only
    where SIMULATED_PARTNERS is on, never in production; no secret: it needs none), the lab with
    the results seed's organization as its performer, and its tests. Setup data only: no
    patient, order or result."""
    from app.db.seed.results import LAB, LOINC, PERFORMERS, SHORT  # results imports this module
    starter._set_clinic(db, CLINIC_A)
    endpoint = _ensure(db, "integration_endpoint", sid(LAB_ENDPOINT, 1), tenant_id=CLINIC_A,
                       kind="lab", adapter="simulated-lab", name="Reference laboratory interface",
                       environment="test", baa_on_file=False, is_active=True)
    lab_name = dict(PERFORMERS)[LAB]
    # As the results seed writes it (it skips one that exists), so a filed result names it.
    _ensure(db, "organization", LAB, tenant_id=CLINIC_A, name=lab_name,
            type_system=systems.ORGANIZATION_TYPE, type_code="prov")
    lab = _ensure(db, "lab_provider", sid(LAB_PROVIDER, 1), tenant_id=CLINIC_A, code="ARDMOOR",
                  name=lab_name, organization_id=LAB, connection_type="direct-hl7",
                  integration_endpoint_id=endpoint.id, supports_electronic_orders=True,
                  supports_electronic_results=True, is_active=True)
    for n, code, loinc, specimen, panel in LAB_TESTS:
        _ensure(db, "compendium_test", sid(COMPENDIUM_TEST, n), tenant_id=CLINIC_A,
                lab_provider_id=lab.id, test_code=code, test_name=SHORT[loinc],
                specimen_type=specimen, is_panel=panel, requires_fasting=False, is_active=True)
        codes = [(systems.LOINC, loinc, LOINC[loinc])]
        if n in IMAGING_TESTS:
            codes.append((systems.SNOMED, *IMAGING_CATEGORY))
        for k, (system, value, display) in enumerate(codes, start=1):
            _ensure(db, "compendium_test_code", sid(COMPENDIUM_CODE, n * 10 + k),
                    tenant_id=CLINIC_A, compendium_test_id=sid(COMPENDIUM_TEST, n),
                    code_system=system, code=value, display=display)


def _consent_requirements(db: Session) -> None:
    for i, (kind, title, required) in enumerate(CONSENTS, start=1):
        _ensure(db, "consent_requirement", sid(CONSENT_REQUIREMENT, i), tenant_id=CLINIC_A,
                kind=kind, title=title, policy_version="2026-10", is_required=required,
                effective_date=dt.date(2026, 10, 1))


def _patient(db: Session, p: DemoPatient, registered: dt.datetime | None = None) -> Any:
    """``registered``: when the patient was registered, if not now (the history's patients: a
    week before their first past visit)."""
    row = db.get(M["patient"], sid(PATIENT, p.n))
    if row is not None:
        return row
    mrn = db.execute(text("SELECT system, value FROM admin.next_mrn()")).one()
    pt = M["patient"](id=sid(PATIENT, p.n), tenant_id=CLINIC_A, gender=p.gender,
                      birth_date=p.birth_date, ext_birthsex="F" if p.gender == "female" else "M",
                      ext_home_facility_id=FACILITY_A)    # every demo visit is there (D138)
    if registered is not None:
        pt.created_at = registered
    elif p.history:                     # registered a week before the first past visit
        from app.db.seed.history import HISTORY  # history imports this module
        pt.created_at = HISTORY[p.n].visits[0].start - dt.timedelta(days=7)
    pt.identifier = [M["identifier"](id=sid(P_MRN, p.n), system=mrn.system, value=mrn.value,
                                     type_system=systems.V2_0203, type_code="MR", use="usual")]
    pt.name = [M["human_name"](id=sid(P_NAME, p.n), family=p.family, given=[p.given],
                               use="official")]
    pt.telecom = [M["contact_point"](id=sid(P_TELECOM, p.n), system="phone", value=p.phone,
                                     use="mobile", rank=1)]
    if p.email:
        pt.telecom.append(M["contact_point"](id=sid(P_EMAIL, p.n), system="email",
                                             value=p.email, use="home", rank=2))
    if p.marital_status:
        pt.marital_status_system, pt.marital_status_code = systems.MARITAL_STATUS, \
            p.marital_status
    pt.ext_race_text = p.race[1] if p.race else None
    pt.ext_ethnicity_text = p.ethnicity[1] if p.ethnicity else None
    pt.ext_occupation_text, pt.ext_industry_text = p.occupation, p.industry
    city, zip_code = home_place(p.n)
    pt.address = [M["address"](id=sid(P_ADDRESS, p.n), line=[p.street], city=city, state="CA",
                               postal_code=zip_code, country="US", use="home")]
    pt.communication = [M["patient_communication"](id=sid(P_LANGUAGE, p.n),
                                                   language_system=systems.LANGUAGE,
                                                   language_code="en-US", preferred=True)]
    db.add(pt)
    db.flush()
    for kind, value, n in (("race", p.race, P_RACE), ("ethnicity", p.ethnicity, P_ETHNICITY)):
        if value:
            db.add(M["patient_race_ethnicity"](id=sid(n, p.n), patient_id=pt.id, kind=kind,
                                               level="ombCategory", code=value[0]))
    if p.employer:
        db.add(M["employer"](id=sid(P_EMPLOYER, p.n), patient_id=pt.id, name=p.employer,
                             phone=f"+1408555{170 + p.n:04d}",
                             address_lines=[f"{p.n * 100} Brenwick Business Park"],
                             address_city="San Jose", address_state="CA",
                             address_postal_code="95134", address_country="US"))
    if p.pcp:
        db.add(M["patient_general_practitioner"](
            id=sid(P_PCP, p.n), patient_id=pt.id,
            practitioner_id=starter.sid(starter.PRACTITIONER, p.pcp)))
    db.flush()
    return pt


def _coverage(db: Session, p: DemoPatient) -> None:
    if p.payer is None or db.get(M["coverage"], sid(COVERAGE, p.n)) is not None:
        return
    cov = M["coverage"](id=sid(COVERAGE, p.n), tenant_id=CLINIC_A, status="active",
                        beneficiary_patient_id=sid(PATIENT, p.n),
                        subscriber_patient_id=sid(PATIENT, p.n), relationship_code="self",
                        order=1, period_start=dt.date(2026, 1, 1))
    db.add(cov)
    db.flush()
    db.add_all([
        M["coverage_payor"](id=sid(C_PAYOR, p.n), coverage_id=cov.id,
                            payer_id=sid(PAYER, p.payer)),
        M["identifier"](id=sid(C_MEMBER, p.n), coverage_id=cov.id, type_system=systems.V2_0203,
                        type_code="MB", value=f"CHP{p.n:06d}"),
        M["coverage_class"](id=sid(C_GROUP, p.n), coverage_id=cov.id, type="group",
                            value=f"GRP{p.payer:04d}", name="Employer group")])
    if p.emergency is not None:         # a shown patient: the card's plan, and its copay
        plan, copay = PLANS[p.payer]
        cov.subscriber_id = f"CHP{p.n:06d}"   # the patient is the subscriber
        db.add_all([
            M["coverage_class"](id=sid(C_PLAN, p.n), coverage_id=cov.id, type="plan",
                                value=plan, name=plan),
            M["coverage_cost_to_beneficiary"](
                id=sid(C_COPAY, p.n), coverage_id=cov.id,
                type_system=systems.COVERAGE_COPAY_TYPE, type_code="gpvisit",
                type_display="GP Office Visit", value_money_value=copay,
                value_money_currency="USD")])
    db.flush()


#: (n, username, Keycloak user ID, display name, role, provider index or None). The IDs and
#: names are #152's (infra/keycloak/reset-demo-users.sh): Keycloak's names are the source of
#: truth, so a person has one name on every screen and in sign-in (D112).
DEMO_USERS = (
    (1, "demo.frontdesk", "bfb3e893-5380-4260-b1b9-420ee3a9e6e4", "Gloria Reyes", "FD",
     None),
    (2, "demo.ma", "8474b553-c2bb-4a7b-a098-cc4bfdf5f4ac", "Kevin Tran", "MA", None),
    (3, "demo.doctor", "490ef6d1-2e36-40ed-88eb-132538695ad9", "Rachel Bennett", "MD", 3),
    (4, "demo.admin", "9a805285-df36-4ce9-abcc-3844ab784dfa", "Laura Mitchell", "ADM", None),
    # demo.rn and demo.app (Vimal, #85 7312486435; the Keycloak IDs are Thulasi's, #513). demo.app
    # is the NP of its own practitioner (the starter's provider 4), so it can create drafts.
    (5, "demo.rn", "d8a2e2bc-cd5f-4f30-9869-91c0089c4918", "Olivia Bradley", "RN", None),
    (6, "demo.app", "06d3f1e1-3f3e-4c07-93a3-79c73a1579bf", "Maya Sullivan", "APP", 4),
)
#: The patient realm's demo account, and the demo patient whose chart it opens (the visit), with
#: its short sign-in name (D147: a username or the email, each with the password; Vimal's names
#: of 31 Dec, as the realm script gives them).
DEMO_PATIENT_SUBJECT = "8e477695-3ea5-4082-8765-2b8edee9123c"
DEMO_PORTAL_PATIENT = 1
DEMO_PORTAL_USERNAME = "patient4"
#: Three more portal accounts, active with no invitation (Vimal, 11 Nov): (account n, patient n,
#: patient realm username, Keycloak user ID). The IDs are fixed and fictional: UUIDv5, under
#: PORTAL_NAMESPACE, of the email-style usernames they were first posted with on #85
#: (``POSTED_AS``). D147 gives the accounts short sign-in names; the IDs never change, so the
#: portal accounts stay linked.
PORTAL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL,
                              "https://company-domain.invalid/shri-health/demo/portal")
PORTAL_USERS = ((2, 3, "patient1", "0c68d15e-31b0-5304-a9cd-45249750cd9f"),
                (3, 4, "patient2", "feaa8ff7-9d2e-5daf-b8e3-f3cc17cf4884"),
                (4, 7, "patient3", "34cc0a76-1f26-52fd-b018-999c7099a876"))
POSTED_AS = {"patient1": "linda.thompson", "patient2": "james.wilson",
             "patient3": "maria.gonzalez"}


def _demo_users(db: Session) -> None:
    starter._set_clinic(db, CLINIC_A)
    roles = {r.code: r.id for r in db.execute(text(
        "SELECT code, id FROM admin.role WHERE tenant_id IS NULL AND is_system"))}
    for n, username, subject, name, role, provider in DEMO_USERS:
        practitioner = starter.sid(starter.PRACTITIONER, provider) if provider else None
        _ensure(db, "app_user", sid(DEMO_USER, n), tenant_id=CLINIC_A, keycloak_subject=subject,
                username=username, display_name=name, practitioner_id=practitioner)
        _ensure(db, "user_role", sid(DEMO_USER_ROLE, n), tenant_id=CLINIC_A,
                user_id=sid(DEMO_USER, n), role_id=roles[role], facility_id=FACILITY_A)
    _ensure(db, "portal_account", sid(PORTAL_ACCOUNT, 1), tenant_id=CLINIC_A,
            keycloak_user_id=DEMO_PATIENT_SUBJECT,
            patient_id=sid(PATIENT, DEMO_PORTAL_PATIENT), status="active",
            enrolled_at=dt.datetime(2026, 10, 29, tzinfo=dt.UTC))
    for n, patient, _username, subject in PORTAL_USERS:
        _ensure(db, "portal_account", sid(PORTAL_ACCOUNT, n), tenant_id=CLINIC_A,
                keycloak_user_id=subject, patient_id=sid(PATIENT, patient), status="active",
                enrolled_at=dt.datetime(2026, 11, 11, tzinfo=dt.UTC))


#: Online booking (A50 (3)) for the portal's booking rehearsal (Vimal on #85, 11 Nov): on, at
#: least 24 hours' notice, up to 60 days ahead, cancel and reschedule up to 24 hours before, and
#: the follow-up visit types bookable at the main office, and the new-patient visit, so the portal
#: offers "New patient visit" too (Minalini's bug 5, #85 7610015916). NEW comes last, so the
#: rows already seeded keep their IDs.
MIN_NOTICE_MINUTES = 24 * 60
BOOKING_WINDOW_DAYS = 60
CUTOFF_HOURS = 24
ONLINE_TYPES = ("FU", "TELE-FU", "NEW")


def _online_booking(db: Session, visits: dict[str, uuid.UUID]) -> None:
    starter._set_clinic(db, CLINIC_A)
    _ensure(db, "online_booking_setting", sid(BOOKING_SETTING, 1), tenant_id=CLINIC_A,
            is_enabled=True, min_notice_minutes=MIN_NOTICE_MINUTES,
            booking_window_days=BOOKING_WINDOW_DAYS, cancel_cutoff_hours=CUTOFF_HOURS,
            reschedule_cutoff_hours=CUTOFF_HOURS)
    for i, code in enumerate(ONLINE_TYPES, start=1):
        _ensure(db, "online_bookable_type", sid(BOOKABLE_TYPE, i), tenant_id=CLINIC_A,
                facility_id=FACILITY_A, appointment_type_id=visits[code])


def _visit_minutes(p: DemoPatient) -> int:
    code = p.visit[1] if p.visit is not None else None
    return next(m for c, _, m, _, _, _ in starter.VISIT_TYPES if c == code)


def _today_modules() -> list[str]:
    """The seed modules with a patient on today's list, in order of first mention."""
    return list(dict.fromkeys(module for module, _ in TODAYS_VISITS))


def todays_patients() -> dict[int, DemoPatient]:
    """Today's patients by number, each from its module's ``PATIENTS`` (``TODAYS_VISITS``)."""
    found: dict[int, DemoPatient] = {}
    for module in _today_modules():
        source = PATIENTS if module == "demo" else importlib.import_module(
            f"app.db.seed.{module}").PATIENTS
        found |= {p.n: p for p in source if (module, p.n) in TODAYS_VISITS}
    if missing := [n for n in VISIT_ORDER if n not in found or found[n].visit is None]:
        raise ValueError(f"today's patients {missing} have no visit in their module's PATIENTS")
    return found


def _register_todays_patients(db: Session) -> None:
    """Each other listed module's patients, registered as that module registers them (its own
    ``_register``, which skips a patient already there), so today's visits can be booked."""
    for module in _today_modules():
        if module != "demo":
            importlib.import_module(f"app.db.seed.{module}")._register(db)
    starter._set_clinic(db, CLINIC_A)


def _todays_starts(now: dt.datetime | None) -> dict[int, dt.datetime]:
    """Each listed patient's visit start today, by patient number (``visit_starts``)."""
    booked = todays_patients()
    order = [booked[n] for n in VISIT_ORDER]
    explicit = _explicit_demo_day()
    now = now or dt.datetime.now(dt.UTC)
    if explicit is None and now.astimezone(CLINIC_ZONE).date() != DEMO_DAY:
        explicit = DEMO_DAY                     # the day turned since import: keep DEMO_DAY
    starts = visit_starts(now, CLINIC_ZONE, [_visit_minutes(p) for p in order], explicit)
    return {p.n: start for p, start in zip(order, starts, strict=True)}


def _appointment(db: Session, p: DemoPatient, visits: dict[str, uuid.UUID],
                 starts: dict[int, dt.datetime]) -> None:
    """Today's visit, once: a rerun never moves an appointment already booked. A visit whose
    time its provider or patient already has (a release that changed today's list without a
    reset, over an earlier seed's or a rehearsal's visits; Vimal on #85, 8189300965) is left
    out with one log line, so the rest of the seed goes on; server_check reports the reset."""
    if p.visit is None or db.get(M["appointment"], sid(APPOINTMENT, p.n)) is not None:
        return
    start = starts[p.n]
    if _taken(db, p, start):
        logger.warning("Today's visit %d left out: its time is taken. A reset is needed.", p.n)
        return
    _book(db, p, visits, p.n, start)


def _book(db: Session, p: DemoPatient, visits: dict[str, uuid.UUID], n: int,
          start: dt.datetime) -> None:
    """``p``'s demo visit at ``start``, booked, under the fixed IDs of number ``n``."""
    if p.visit is None:
        raise ValueError(f"demo patient {p.n} has no visit to book")
    _, code, provider = p.visit
    minutes = _visit_minutes(p)
    start = start.astimezone(dt.UTC)
    schedule = provider * 10 + 1                        # the provider's main-office schedule
    appt = M["appointment"](
        id=sid(APPOINTMENT, n), tenant_id=CLINIC_A, status="booked",
        subject_patient_id=sid(PATIENT, p.n), start=start,
        end=start + dt.timedelta(minutes=minutes), minutes_duration=minutes,
        created=dt.datetime(2026, 10, 27, tzinfo=dt.UTC), ext_appointment_type_id=visits[code],
        ext_schedule_id=sid(SCHEDULE, schedule), ext_facility_id=FACILITY_A)
    appt.participant = [
        M["appointment_participant"](id=sid(A_PATIENT, n), actor_patient_id=sid(PATIENT, p.n),
                                     required="required", status="accepted"),
        # One actor per participant (FHIR's choice): the provider, then the room's site.
        M["appointment_participant"](id=sid(A_PROVIDER, n),
                                     actor_practitioner_id=starter.sid(starter.PRACTITIONER,
                                                                       provider),
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(A_LOCATION, n), actor_location_id=sid(SITE, 11),
                                     required="required", status="accepted")]
    if reason := p.reason or DEMO_DAY_REASONS.get(p.n):
        appt.reason = [M["appointment_reason"](id=sid(A_REASON, n), reason_code_text=reason)]
    db.add(appt)
    db.flush()


#: Today's visits (``TODAYS_VISITS``) are booked on the demo day and on each of the next 13
#: working days (Vimal on #85, 7888143872), so "today's visits" are there whenever dep is
#: deployed in those weeks, without a reset at San Jose's midnight or a daily job. Working days
#: only (#85 8019148512, agreed by Vimal in 8019173763): no Saturday, Sunday or ``CLOSED_DAYS``,
#: so Linda Thompson's portal shows no visit on a weekend, Christmas or New Year's Day. Thirteen
#: working days rather than the old two calendar weeks without their weekends, so every working
#: day the old window covered is still covered and each patient still has 13 copies.
WINDOW_WORKING_DAYS = 13
#: The clinic's closed days besides weekends, as (month, day) in San Jose, every year.
CLOSED_DAYS = ((12, 25), (1, 1))
_ACTIVE = ("booked", "arrived", "checked-in", "pending")
_TAKEN = text(
    "SELECT EXISTS (SELECT 1 FROM clinical.appointment a JOIN "
    "clinical.appointment_participant x ON x.appointment_id = a.id WHERE a.status = ANY(:s) "
    "AND a.start < :end AND a.\"end\" > :start AND (x.actor_practitioner_id = :provider "
    "OR x.actor_patient_id = :patient))")


def _taken(db: Session, p: DemoPatient, start: dt.datetime) -> bool:
    """Whether ``p``'s provider or ``p`` has an active visit overlapping one starting then."""
    if p.visit is None:
        raise ValueError(f"demo patient {p.n} has no visit to book")
    end = start + dt.timedelta(minutes=_visit_minutes(p))
    return bool(db.execute(_TAKEN, {"s": list(_ACTIVE), "start": start, "end": end,
                                    "provider": starter.sid(starter.PRACTITIONER, p.visit[2]),
                                    "patient": sid(PATIENT, p.n)}).scalar_one())


def is_working_day(day: dt.date) -> bool:
    """Monday to Friday and not one of ``CLOSED_DAYS`` (a day in the clinic's zone)."""
    return day.weekday() < 5 and (day.month, day.day) not in CLOSED_DAYS


def window_days(demo_day: dt.date) -> list[dt.date]:
    """The ``WINDOW_WORKING_DAYS`` working days after ``demo_day``, in order (the demo day itself
    is booked whatever day it is: the reset's day, or SHRI_DEMO_DAY's)."""
    days: list[dt.date] = []
    day = demo_day
    while len(days) < WINDOW_WORKING_DAYS:
        day += dt.timedelta(days=1)
        if is_working_day(day):
            days.append(day)
    return days


def window_n(day: dt.date, patient: int) -> int:
    """A copy's number: its day (YYYYMMDD) and its patient, so each has its own fixed IDs."""
    return int(day.strftime("%Y%m%d")) * 100 + patient


#: James Wilson (``patient2`` in the portal) keeps only his visit on the demo day, with no copies
#: on the days after it: at most one upcoming visit, under the portal's limit of 2, so booking and
#: moving a visit online can be shown (Minalini and Vimal on #85, 2 Jan).
BOOKS_ONLINE = 4


def book_window(db: Session, now: dt.datetime | None = None) -> int:
    """Each listed patient's visit (``TODAYS_VISITS``) on each of the 13 working days after the
    demo day (``window_days``): a booked copy of the demo day's (same type, provider, room and
    reason) at the same clock time in San Jose, except James Wilson's (``BOOKS_ONLINE``). The
    demo day's own visits are unchanged. Runs after
    every other layer, so a copy that would overlap a visit its provider or patient already has
    (pack 2's revisits, the stroke patients' bookings, a rehearsal's) is left out instead of
    failing the reset. A copy already booked is kept, and none starts before ``now``. Returns
    how many it booked."""
    now = now or dt.datetime.now(dt.UTC)
    # As load_starter: the rule functions name tables without a schema. This transaction only.
    db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    starter._set_clinic(db, CLINIC_A)
    visits = {code: sid(VISIT, i) for i, (code, *_) in enumerate(starter.VISIT_TYPES, start=1)}
    booked = todays_patients()
    written = 0
    for n in VISIT_ORDER:
        first = db.get(M["appointment"], sid(APPOINTMENT, n))
        p = booked[n]
        if first is None or p.visit is None or n == BOOKS_ONLINE:
            continue
        local = first.start.astimezone(CLINIC_ZONE)
        for day in window_days(local.date()):
            start = dt.datetime.combine(day, local.time(), tzinfo=CLINIC_ZONE)
            if start <= now or db.get(M["appointment"], sid(APPOINTMENT, window_n(day, n))):
                continue
            if _taken(db, p, start):
                continue
            _book(db, p, visits, window_n(day, n), start)
            written += 1
    return written


#: Every demo provider is bookable all day, 00:00 to 23:59 every day of the week, in each
#: facility's own time zone (Vimal on #85, 17 Nov: the clinic is open 24 hours for the demo, so a
#: reset, rehearsal or call at any hour has free times; the column is a time, so 23:59 is the
#: latest end and, with 20-minute slots, 23:20 the last free time). One weekly rule per day, on
#: top of the starter's weekday 09:00 to 17:00 (free times are keyed by start and provider, so the
#: two never double up). The rules start with the starter's and have no end date, so a revisit
#: weeks ahead has free times. They keep their IDs, so a database seeded before is moved to the new
#: hours by a reset (the additive seed never changes a row it finds).
CLINIC_HOURS = (dt.time(0, 0), dt.time(23, 59))
DAILY_SLOT_MINUTES = 20
DAYS_OF_WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _daily_schedules(db: Session, visits: dict[str, uuid.UUID]) -> None:
    starter._set_clinic(db, CLINIC_A)
    link = M["availability_rule_appointment_type"]
    for i in range(1, len(starter.PROVIDERS) + 1):
        for j in range(1, 3):                   # each provider's schedule at each facility
            n = i * 10 + j
            schedule = db.get_one(M["schedule"], sid(SCHEDULE, n))  # the starter layer's
            facility = db.get_one(M["facility"], schedule.ext_facility_id)
            values = {"tenant_id": CLINIC_A, "schedule_id": schedule.id,
                      "start_time": CLINIC_HOURS[0], "end_time": CLINIC_HOURS[1],
                      "slot_minutes": DAILY_SLOT_MINUTES, "location_id": facility.location_id,
                      "effective_from": starter.EFFECTIVE_FROM, "effective_to": None}
            for d, day in enumerate(DAYS_OF_WEEK, start=1):
                rule = db.get(M["schedule_availability_rule"], sid(DAILY_RULE, n * 10 + d))
                if rule is None:
                    rule = M["schedule_availability_rule"](
                        id=sid(DAILY_RULE, n * 10 + d), day_of_week=day, **values)
                    db.add(rule)
                else:                           # only what differs, so a rerun is a no-op
                    for name, value in values.items():
                        if getattr(rule, name) != value:
                            setattr(rule, name, value)
                db.flush()
                have = set(db.execute(select(link.appointment_type_id)
                                      .where(link.rule_id == rule.id)).scalars())
                db.add_all(link(tenant_id=CLINIC_A, rule_id=rule.id, appointment_type_id=v)
                           for v in visits.values() if v not in have)
    db.flush()


#: The demo's AI switches (FRS §3.4, D116; every feature on for the demo, Vimal's D130 ask on #85,
#: 7516499175): each on for the demo clinic, so the admin's screen shows every switch on after a
#: reset, not "never set". The per-role features (D125, migration 0035) store the clinical roles.
#: The clinic switch (tenant.ai_enabled) defaults to true; the kill switch stays the admin's
#: PUT /ai-settings, and every demo step still works with them off (D108).
AI_FEATURES_ON = ("ambient-documentation", "chart-summary", "medication-assistance",
                  "order-suggestion", "history-search", "assistant")
CLINICAL_ROLES = ("MD", "APP", "RN", "MA")
PER_ROLE = frozenset({"history-search", "assistant"})


def _ai_features(db: Session) -> None:
    """Adds a feature's row only when the clinic has none for it (`deploy.sh up` never changes a
    switch the admin set, D118, and never meets the one-row-per-feature rule)."""
    starter._set_clinic(db, CLINIC_A)
    have = set(db.execute(text("SELECT feature FROM admin.ai_feature_setting "
                               "WHERE tenant_id = :t"), {"t": CLINIC_A}).scalars())
    for i, feature in enumerate(AI_FEATURES_ON, start=1):
        if feature not in have:
            _ensure(db, "ai_feature_setting", sid(AI_FEATURE, i), tenant_id=CLINIC_A,
                    feature=feature, is_enabled=True,
                    roles=list(CLINICAL_ROLES) if feature in PER_ROLE else [])


def load_demo(db: Session, now: dt.datetime | None = None) -> None:
    """Loads the starter layer, then the demo layer, in the session's transaction. ``now`` (the
    reset's time; the clock when None) places today's visits."""
    starter.load_starter(db)                    # checks the environment first
    _payers(db)
    _simulated_lab(db)
    _order_sets(db)                             # after the lab: their items are its tests
    _consent_requirements(db)
    visits = {code: sid(VISIT, i) for i, (code, *_) in enumerate(starter.VISIT_TYPES, start=1)}
    starts = _todays_starts(now)
    for p in PATIENTS + population():
        _patient(db, p)
        _coverage(db, p)
        _ensure(db, "patient_pharmacy", sid(P_PHARMACY, p.n), tenant_id=CLINIC_A,
                patient_id=sid(PATIENT, p.n), pharmacy_id=PHARMACY_ID, is_default=True)
    _register_todays_patients(db)               # the stroke patients, before their visits
    booked = todays_patients()
    for n in VISIT_ORDER:
        _appointment(db, booked[n], visits, starts)
    _demo_users(db)
    _online_booking(db, visits)
    _ai_features(db)
    _daily_schedules(db, visits)
    db.flush()
