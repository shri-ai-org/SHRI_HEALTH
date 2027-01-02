"""Robert Miller's and Lorraine Harrington's visits today, ready for the clinician (#635 Stage 2,
"a full demo visit"; the default on #85 7908337344, Vimal's yes in 7908453007, confirmed in
7909689565; Lorraine, first on Vimal's list of 29 Dec, the same way).

- **Checked in and roomed:** his demo-day visit with demo.doctor ("Diabetes and blood pressure
  follow-up", booked by the demo layer) is checked in by the front desk and roomed by demo.ma,
  as the live screens write it (``scheduling.service.check_in``, ``encounters.service.room``):
  the appointment ``checked-in``, the visit steps ``checked-in`` and ``roomed`` (with the exam
  room), the encounter ``arrived`` then ``triaged``, with demo.doctor as its performer, the
  appointment's reason and the exam room as its active location. Vitals at rooming: blood
  pressure, pulse, weight, height (so BMI shows), temperature, oxygen saturation and breathing
  rate. He waits for the clinician: no "with provider" step and no note, so the demo starts
  "Draft with AI" live.
- **A recording consent** (``ambient-recording``, provision ``permit``, verbal, recorded by
  demo.ma) that names today's visit (migration 0050), agreed after the visit started, so the
  ambient draft may record without asking.
- **A new HbA1c:** ordered by demo.doctor at his 15 September 2026 visit (his "revisit in about
  3 months"), drawn a week before the demo day and reported that afternoon, final and not yet
  reviewed, with a ``result-review`` inbox item for demo.doctor. The latest results and the A1c
  trend show a new point (6.9%, on from the point-of-care 7.1% in September).
- **Free follow-up times:** nothing to write. demo.doctor is bookable all day, every day, with no
  end date (``demo._daily_schedules``), so 1 week, 2 weeks, 1 month and 3 months ahead are free
  (a test checks).

**Lorraine Harrington** (stroke patient 22, the first of today's visits) is checked in, roomed,
given her vitals and recording consent the same way, in the main office's second exam room
(``EXAM_ROOM_2``, added here once), 10 minutes earlier than Robert, since she is seen first.

**Also waiting after a reset** (Vimal's list of 30 Dec, item 1: several data-rich patients, each
in a room with a different wait, one with the doctor): **Linda Thompson**, just roomed in exam 3
(checked in 8 minutes before, roomed 4), and **Leonard Haskins**, with the doctor in exam 4
(checked in 40 minutes before, roomed 34, the doctor in since 14 minutes before: the step
``with-provider`` and the encounter ``in-progress``, with no note yet). Each has the same vitals
and recording consent as the others.

Not in it: draft prescriptions, orders or suggestions; the demo makes those live.

**Times:** the visit steps are just before the reset (or before the visit's start, if that is
earlier): check-in 15 minutes before, rooming 9, the consent 6. A reset in the clinic's first 15
minutes after midnight squeezes them into the time since midnight, so the visit stays on its
day. The visit is set up only when the reset is on the demo day: with ``SHRI_DEMO_DAY`` naming
another day it is left booked (a check-in is for today's visits only). Each part is skipped when
it is already there, so a second run changes nothing. As shri_migrator, in the demo clinic, after
``results`` (the September visit's encounter) and ``cohort``. Synthetic data only.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A, FACILITY_A
from app.db import fhir_store as fs
from app.db.models import MAPPERS, systems
from app.db.models.admin.practice import WorkItem
from app.db.seed import demo, results, starter
from app.db.seed.cohort import WORK_ITEM
from app.db.seed.demo import APPOINTMENT, CLINIC_ZONE, PATIENT
from app.db.seed.history import (
    DOCTOR,
    DOCTOR_USER,
    EXAM_ROOM,
    FRONT_DESK_USER,
    MA_USER,
    _as_user,
    _exists,
    bmi,
)
from app.db.seed.reports import SeedFhirStore
from app.db.seed.starter import ROOM, SITE, sid

M = MAPPERS
#: Kinds of fixed ID (app/db/CLAUDE.md's table), after #745's 88-90: today's visit steps
#: (Robert's n 1 and 2, Lorraine's 3 and 4), the exam room of each visit (n 1 and 2), and the new
#: HbA1c's order and report.
TODAY_STEP, TODAY_ROOM, TODAY_ORDER, TODAY_REPORT = range(91, 95)

ROBERT = 2
#: His history visit the HbA1c was ordered at, and its "revisit in about 3 months".
ORDERED_AT = dt.date(2026, 9, 15)
HBA1C = "4548-4"
HBA1C_VALUE = "6.9"
#: Drawn this long before the demo day, at 08:00 in the clinic, and reported four hours later.
DRAWN_BEFORE = dt.timedelta(days=7)
#: demo.doctor's inbox item for it (pack 2's 1 and 2 are Sandra Coleman's).
REVIEW_ITEM = 3
#: Minutes before the anchor (the reset, or the visit's start if earlier).
CHECKED_IN, ROOMED, CONSENTED = 15, 9, 6
HEIGHT_IN = Decimal("70")


def _vitals(bp: tuple[int, int], pulse: str, weight: str, height: Decimal, temperature: str,
            spo2: str) -> tuple[fs.VitalIn, ...]:
    def one(kind: str, value: str, unit: str) -> fs.VitalIn:
        return fs.VitalIn(type=kind, value=fs.Measured(Decimal(value), unit))

    return (fs.VitalIn(type="blood-pressure", systolic=fs.Measured(Decimal(bp[0]), "mm[Hg]"),
                       diastolic=fs.Measured(Decimal(bp[1]), "mm[Hg]")),
            one("heart-rate", pulse, "/min"),
            one("body-weight", weight, "[lb_av]"),
            one("body-height", str(height), "[in_i]"),
            one("bmi", str(bmi(Decimal(weight), height)), "kg/m2"),
            one("body-temperature", temperature, "[degF]"),
            one("oxygen-saturation", spo2, "%"),
            one("respiratory-rate", "16", "/min"))


def vitals() -> tuple[fs.VitalIn, ...]:
    """Robert's readings today, on from October's 126/76, 72 and 200 lb."""
    return _vitals((124, 76), "71", "199", HEIGHT_IN, "98.4", "97")


def lorraine_vitals() -> tuple[fs.VitalIn, ...]:
    """Lorraine's readings today, on from her last visit's 124/78, 72 and 159 lb (65 in)."""
    return _vitals((126, 78), "72", "160", Decimal("65"), "98.3", "98")


def linda_vitals() -> tuple[fs.VitalIn, ...]:
    """Linda Thompson's readings today, on from September's 128/82, 76 and 171 lb (65 in)."""
    return _vitals((126, 80), "74", "170", Decimal("65"), "98.4", "98")


def leonard_vitals() -> tuple[fs.VitalIn, ...]:
    """Leonard Haskins's readings today, on from his last visit's 128/74, 74 and 146 lb (69 in)."""
    return _vitals((130, 76), "72", "147", Decimal("69"), "98.2", "97")


#: The main office's second, third and fourth exam rooms (the starter's ``ROOM`` kind, n 111 to
#: 113: its own rooms are n = practice * 10 + facility), so no two visits share a room.
EXAM_ROOM_2, EXAM_ROOM_3, EXAM_ROOM_4 = sid(ROOM, 111), sid(ROOM, 112), sid(ROOM, 113)
EXTRA_ROOMS = {EXAM_ROOM_2: 2, EXAM_ROOM_3: 3, EXAM_ROOM_4: 4}


@dataclass(frozen=True)
class Today:
    """One visit today, checked in and roomed: the patient, its step and room rows' n, the exam
    room, the minutes before the anchor of check-in, rooming and the consent, and the vitals.
    With ``with_provider`` (its step's n and minutes before the anchor) the doctor is already in
    the room: the step ``with-provider`` and the encounter ``in-progress``, with no note yet."""
    patient: int
    steps: tuple[int, int]
    room_row: int
    room: uuid.UUID
    minutes: tuple[int, int, int]
    vitals: Callable[[], tuple[fs.VitalIn, ...]]
    with_provider: tuple[int, int] | None = None


LORRAINE, LINDA, LEONARD = 22, 3, 21
#: After a reset, four data-rich patients are already in (Vimal's list of 30 Dec, item 1):
#: Lorraine first and waiting longest, Robert, and Linda just roomed, each in a room of their
#: own; Leonard is with the doctor.
VISITS = (Today(ROBERT, (1, 2), 1, EXAM_ROOM, (CHECKED_IN, ROOMED, CONSENTED), vitals),
          Today(LORRAINE, (3, 4), 2, EXAM_ROOM_2, (CHECKED_IN + 10, ROOMED + 10, CONSENTED + 10),
                lorraine_vitals),
          Today(LINDA, (5, 6), 3, EXAM_ROOM_3, (8, 4, 2), linda_vitals),
          Today(LEONARD, (7, 8), 4, EXAM_ROOM_4, (40, 34, 30), leonard_vitals,
                with_provider=(9, 14)))


def step_times(now: dt.datetime, start: dt.datetime,
               minutes: tuple[int, ...] = (CHECKED_IN, ROOMED, CONSENTED)
               ) -> tuple[dt.datetime, ...] | None:
    """Check-in, rooming and the consent (and the doctor's arrival, when given), or None when
    the visit isn't on the reset's day. The first of ``minutes`` is the earliest."""
    day = now.astimezone(CLINIC_ZONE).date()
    if start.astimezone(CLINIC_ZONE).date() != day:
        return None
    anchor = min(now, start)
    midnight = dt.datetime.combine(day, dt.time(0, 0), tzinfo=CLINIC_ZONE)
    room = anchor - midnight
    scale = min(1.0, room / dt.timedelta(minutes=minutes[0] + 1))
    return tuple(anchor - dt.timedelta(minutes=m) * scale for m in minutes)


def drawn(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day - DRAWN_BEFORE, dt.time(8, 0), tzinfo=CLINIC_ZONE)


async def _step(db: AsyncSession, appointment: uuid.UUID, i: int, step: str, at: dt.datetime,
                user: uuid.UUID, room: uuid.UUID | None = None) -> None:
    db.add(M["visit_flow_event"](id=sid(TODAY_STEP, i), appointment_id=appointment, step=step,
                                 occurred_at=at, user_id=user, location_id=room,
                                 created_by_user_id=user, updated_by_user_id=user))
    await db.flush()


async def _exam_room(db: AsyncSession, room: uuid.UUID) -> None:
    """One of the main office's extra exam rooms, once (as the starter writes its rooms)."""
    if await db.get(M["location"], room) is None:
        site = starter.PRACTICES[0].facilities[0][2]
        db.add(M["location"](id=room, tenant_id=CLINIC_A, name=f"{site}, exam {EXTRA_ROOMS[room]}",
                             physical_type_system=systems.LOCATION_PHYSICAL_TYPE,
                             physical_type_code="ro", part_of_location_id=sid(SITE, 11)))
        await db.flush()


async def _visit(db: AsyncSession, store: fs.SqlFhirStore, now: dt.datetime,
                 today: Today) -> int:
    """Check-in, rooming, vitals and the recording consent, in this transaction; 0 when the
    visit is already checked in, or isn't today."""
    appointment = sid(APPOINTMENT, today.patient)
    found = (await db.execute(text(
        "SELECT status, start, ext_facility_id, "
        "(SELECT r.reason_code_text FROM clinical.appointment_reason r "
        " WHERE r.appointment_id = a.id ORDER BY r.id LIMIT 1) AS reason "
        "FROM clinical.appointment a WHERE id = :a"), {"a": appointment})).one_or_none()
    if found is None or found.status != "booked":
        return 0
    extra = (today.with_provider[1],) if today.with_provider else ()
    times = step_times(now, found.start, today.minutes + extra)
    if times is None:
        return 0
    checked_in, roomed, consented = times[:3]
    patient = sid(PATIENT, today.patient)
    await _as_user(db, FRONT_DESK_USER)
    await db.execute(text(
        "UPDATE clinical.appointment SET status = 'checked-in', updated_by_user_id = :u "
        "WHERE id = :a"), {"a": appointment, "u": FRONT_DESK_USER})
    await _step(db, appointment, today.steps[0], "checked-in", checked_in, FRONT_DESK_USER)
    encounter = (await store.create_encounter(db, fs.EncounterIn(
        patient_id=patient, facility_id=found.ext_facility_id, appointment_id=appointment,
        status="arrived", started_at=checked_in,
        participants=(fs.ParticipantIn(practitioner_id=DOCTOR),),
        reasons=(fs.Coded(text=found.reason),) if found.reason else ()))).id
    await _as_user(db, MA_USER)
    await store.set_encounter_status(db, encounter, "triaged", at=roomed)
    if today.room in EXTRA_ROOMS:
        await _exam_room(db, today.room)
    db.add(M["encounter_location"](id=sid(TODAY_ROOM, today.room_row), encounter_id=encounter,
                                   location_id=today.room, status="active", period_start=roomed))
    await _step(db, appointment, today.steps[1], "roomed", roomed, MA_USER, today.room)
    await store.record_vitals(db, patient, encounter, today.vitals(), effective_at=roomed)
    await store.create_consent(db, fs.ConsentIn(
        patient_id=patient, kind="ambient-recording", status="active", date_time=consented,
        provision_type="permit", signature_method="verbal", encounter_id=encounter))
    await _as_user(db, DOCTOR_USER)
    if today.with_provider is not None:
        await store.set_encounter_status(db, encounter, "in-progress", at=times[3])
        await _step(db, appointment, today.with_provider[0], "with-provider", times[3],
                    DOCTOR_USER, today.room)
    return 1


async def _result(db: AsyncSession, store: fs.SqlFhirStore, day: dt.date,
                  now: dt.datetime) -> int:
    """The HbA1c ordered in September and its report a week before the demo day, and its
    review item; 0 when already there, not reported yet as of ``now`` (a demo day more than a
    week ahead), or the September visit is missing (a reset is needed)."""
    issued = drawn(day) + dt.timedelta(hours=4)
    if issued > now or await _exists(db, "SELECT 1 FROM clinical.diagnostic_report WHERE id = :r",
                     r=sid(TODAY_REPORT, 1)):
        return 0
    encounter = await results._current_visit(db, ROBERT, ORDERED_AT)
    if encounter is None:
        return 0
    signed = (await db.execute(text(
        "SELECT a.start FROM clinical.encounter e JOIN clinical.appointment a "
        "ON a.id = e.appointment_id WHERE e.id = :e"), {"e": encounter})).scalar_one()
    await store.record_order(db, fs.OrderIn(
        id=sid(TODAY_ORDER, 1), patient_id=sid(PATIENT, ROBERT), encounter_id=encounter,
        code=results.loinc(HBA1C), category="laboratory", requester_practitioner_id=DOCTOR,
        signed_at=signed + results.SIGNED_AFTER, reason="Type 2 diabetes: 3-month recheck"))
    await store.record_report(db, fs.ReportIn(
        id=sid(TODAY_REPORT, 1), patient_id=sid(PATIENT, ROBERT), encounter_id=encounter,
        order_id=sid(TODAY_ORDER, 1), category="LAB", code=results.loinc(HBA1C),
        effective=drawn(day), issued=issued, performer_organization_id=results.LAB,
        results=(results._result(ROBERT, HBA1C, HBA1C_VALUE),)))
    if await db.get(WorkItem, sid(WORK_ITEM, REVIEW_ITEM)) is None:
        db.add(WorkItem(id=sid(WORK_ITEM, REVIEW_ITEM), item_type="result-review", status="open",
                        priority=3, title="Review the result: Robert Miller, HbA1c",
                        assigned_user_id=DOCTOR_USER, facility_id=FACILITY_A,
                        escalation_level=0, patient_id=sid(PATIENT, ROBERT),
                        encounter_id=encounter, diagnostic_report_id=sid(TODAY_REPORT, 1),
                        created_at=issued, created_by_user_id=DOCTOR_USER,
                        updated_by_user_id=DOCTOR_USER))
    await db.flush()
    return 1


async def load_visit_today(engine: AsyncEngine, now: dt.datetime | None = None) -> int:
    """Writes what is missing as of ``now`` (the reset's time; the clock when None); returns how
    many parts it wrote (the result, then each visit)."""
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        return await write(db, now or dt.datetime.now(dt.UTC))


async def write(db: AsyncSession, now: dt.datetime) -> int:
    """Every part in the caller's transaction, in the demo clinic, as the demo doctor."""
    store = SeedFhirStore()
    db.info[TENANT_ID_INFO_KEY] = CLINIC_A
    await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    await db.execute(text(
        "SELECT set_config('app.current_tenant_id', :t, true), "
        "set_config('app.correlation_id', 'seed-visit-today', true)"), {"t": str(CLINIC_A)})
    await _as_user(db, DOCTOR_USER)
    written = await _result(db, store, demo.DEMO_DAY, now)
    for today in VISITS:
        written += await _visit(db, store, now, today)
    return written


def run(engine: Engine) -> int:
    """``load_visit_today`` for the seed's synchronous callers, on the same database and login."""
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_visit_today(async_engine)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())
