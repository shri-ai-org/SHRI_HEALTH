"""Telehealth visits on the demo day, for testing the video calls (#635 Stage 4, D134; Anand's
item on #85, 7902634014).

Two telehealth follow-ups (visit type ``TELE-FU``) with demo.doctor on the demo day, for two
patients who sign in to the patient portal, so both sides of a call can be tested:

- **James Wilson** (asthma check), with a telehealth consent on file (permit, signed in the
  clinic), so "Start consultation" opens the call at once;
- **Maria Gonzalez** (knee pain), with none, so the consent step comes first (the API's
  ``409 consent-required``, then the patient's "I agree").

**Times:** after the day's last seeded in-person visit, so nothing overlaps: James 10 minutes
after it ends, Maria 30 minutes after James. If that would run past ``demo.LATEST_END``, they come
before the first visit instead. The slots are read from the demo-day bookings in the database, not
recomputed, so a seed run later in the day agrees with the bookings it finds. Each visit is booked
once: a rerun never moves one already booked. No video visit is seeded: "Start consultation"
creates it (``startVideoVisit``).

As shri_migrator, in the demo clinic, as the front desk (who books) and demo.ma (who records the
consent), after ``demo`` and ``history``. Synthetic data only.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A, FACILITY_A
from app.db import fhir_store as fs
from app.db.models import MAPPERS
from app.db.seed import demo
from app.db.seed.demo import APPOINTMENT, CLINIC_ZONE, LATEST_END, PATIENT
from app.db.seed.history import DOCTOR, DOCTOR_USER, FRONT_DESK_USER, MA_USER, _as_user
from app.db.seed.starter import SCHEDULE, SITE, sid

M = MAPPERS
#: Kinds of fixed ID (app/db/CLAUDE.md's table), after visit_today's 91-94: a telehealth visit's
#: booking (n = the patient), its patient, provider and location participants, and its reason.
TELE_APPOINTMENT, TELE_PATIENT, TELE_PROVIDER, TELE_LOCATION, TELE_REASON = range(95, 100)

MINUTES = 20                                  # TELE-FU's length (starter.VISIT_TYPES)
FIRST_AFTER = dt.timedelta(minutes=10)        # after the last in-person visit ends
BETWEEN = dt.timedelta(minutes=30)            # from one telehealth start to the next


@dataclass(frozen=True)
class TeleVisit:
    patient: int                              # the demo patient's n
    reason: str
    consent: bool                             # telehealth consent on file


VISITS = (TeleVisit(4, "Video follow-up: asthma check", consent=True),
          TeleVisit(7, "Video follow-up: knee pain", consent=False))


def slots(first: dt.datetime, last_end: dt.datetime, count: int = len(VISITS)
          ) -> list[dt.datetime]:
    """Each telehealth start: after the in-person run, or before it when that would pass
    LATEST_END on the day (check-in, and so a video visit's start, is same-day only)."""
    local_end = last_end.astimezone(CLINIC_ZONE)
    span = BETWEEN * (count - 1) + dt.timedelta(minutes=MINUTES)
    start = local_end + FIRST_AFTER
    latest = dt.datetime.combine(local_end.date(), LATEST_END, tzinfo=CLINIC_ZONE)
    if start + span > latest:
        start = first.astimezone(CLINIC_ZONE) - FIRST_AFTER - span
    return [start + BETWEEN * k for k in range(count)]


async def _in_person_run(db: AsyncSession) -> tuple[dt.datetime, dt.datetime] | None:
    """The first start and the last end of the demo day's seeded in-person visits, or None."""
    row = (await db.execute(text(
        "SELECT min(start) AS first, max(\"end\") AS last_end FROM clinical.appointment "
        "WHERE id = ANY(:ids)"), {"ids": [sid(APPOINTMENT, n) for n in demo.VISIT_ORDER]})).one()
    return (row.first, row.last_end) if row.first is not None else None


async def _book(db: AsyncSession, visit: TeleVisit, start: dt.datetime,
                visit_type: uuid.UUID) -> None:
    n, patient = visit.patient, sid(PATIENT, visit.patient)
    appointment = M["appointment"](
        id=sid(TELE_APPOINTMENT, n), tenant_id=CLINIC_A, status="booked",
        subject_patient_id=patient, start=start.astimezone(dt.UTC),
        end=(start + dt.timedelta(minutes=MINUTES)).astimezone(dt.UTC),
        minutes_duration=MINUTES, created=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
        ext_appointment_type_id=visit_type, ext_schedule_id=sid(SCHEDULE, 31),
        ext_facility_id=FACILITY_A)
    appointment.participant = [
        M["appointment_participant"](id=sid(TELE_PATIENT, n), actor_patient_id=patient,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(TELE_PROVIDER, n), actor_practitioner_id=DOCTOR,
                                     required="required", status="accepted"),
        M["appointment_participant"](id=sid(TELE_LOCATION, n), actor_location_id=sid(SITE, 11),
                                     required="required", status="accepted")]
    appointment.reason = [M["appointment_reason"](id=sid(TELE_REASON, n),
                                                  reason_code_text=visit.reason)]
    db.add(appointment)
    await db.flush()


async def _consent(db: AsyncSession, store: fs.SqlFhirStore, patient: uuid.UUID,
                   at: dt.datetime) -> bool:
    """The patient's telehealth consent, once: False when one is already in force."""
    if (await db.execute(text(
            "SELECT 1 FROM clinical.consent WHERE patient_id = :p AND ext_kind = 'telehealth' "
            "AND status = 'active'"), {"p": patient})).first() is not None:
        return False
    await _as_user(db, MA_USER)
    await store.create_consent(db, fs.ConsentIn(
        patient_id=patient, kind="telehealth", status="active", date_time=at,
        provision_type="permit", signature_method="written", policy_version="2026-10"))
    return True


async def write(db: AsyncSession) -> int:
    """Both visits and James's consent in the caller's transaction, in the demo clinic; returns
    how many parts it wrote."""
    db.info[TENANT_ID_INFO_KEY] = CLINIC_A
    await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    await db.execute(text(
        "SELECT set_config('app.current_tenant_id', :t, true), "
        "set_config('app.correlation_id', 'seed-telehealth', true)"), {"t": str(CLINIC_A)})
    await _as_user(db, FRONT_DESK_USER)
    run = await _in_person_run(db)
    if run is None:                            # the demo layer hasn't booked the day
        return 0
    visit_type = (await db.execute(text(
        "SELECT id FROM admin.appointment_type WHERE tenant_id = :t AND code = 'TELE-FU'"),
        {"t": CLINIC_A})).scalar_one()
    written = 0
    for visit, start in zip(VISITS, slots(*run), strict=True):
        if await db.get(M["appointment"], sid(TELE_APPOINTMENT, visit.patient)) is None:
            await _as_user(db, FRONT_DESK_USER)
            await _book(db, visit, start, visit_type)
            written += 1
        if visit.consent:
            signed = dt.datetime.combine(demo.DEMO_DAY - dt.timedelta(days=14), dt.time(10, 0),
                                         tzinfo=CLINIC_ZONE)
            written += await _consent(db, fs.SqlFhirStore(), sid(PATIENT, visit.patient), signed)
    await _as_user(db, DOCTOR_USER)
    return written


async def load_telehealth(engine: AsyncEngine) -> int:
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        return await write(db)


def run(engine: Engine) -> int:
    """``load_telehealth`` for the seed's synchronous callers, on the same database and login."""
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        try:
            return await load_telehealth(async_engine)
        finally:
            await async_engine.dispose()

    return asyncio.run(go())

