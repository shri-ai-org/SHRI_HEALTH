"""The demo day's telehealth visits (app.db.seed.telehealth, #635 Stage 4): two telehealth
follow-ups with demo.doctor after the in-person run, one patient with a telehealth consent on file
and one without. Database tests write in one transaction and roll it back, so the shared test
database is left as it was. Synthetic data only."""
from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed import demo, telehealth
from app.db.seed.history import DOCTOR
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_cohort import seed_all
from app.db.tests.test_seed_history import _as_migrator

__all__ = ["migrator_engine"]       # a fixture, used by name
ZONE = demo.CLINIC_ZONE


def _at(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ZONE)


def test_the_visits_come_after_the_in_person_run() -> None:
    day = dt.date(2026, 12, 23)
    starts = telehealth.slots(_at(day, 9), _at(day, 13, 20))
    assert starts == [_at(day, 13, 30), _at(day, 14, 0)]


def test_late_in_the_day_they_come_before_it_instead() -> None:
    day = dt.date(2026, 12, 23)
    starts = telehealth.slots(_at(day, 21, 0), _at(day, 23, 40))
    assert starts == [_at(day, 20, 0), _at(day, 20, 30)]
    end = starts[-1] + dt.timedelta(minutes=telehealth.MINUTES)
    assert end <= _at(day, 21, 0) - telehealth.FIRST_AFTER


@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    seed_all(migrator_engine, monkeypatch)
    yield


def _rolled_back[T](body: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """``body`` after the layer's writes, in one transaction that is then rolled back."""
    async def go() -> T:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                async with db.begin() as tx:
                    await telehealth.write(db)
                    found = await body(db)
                    await tx.rollback()
                    return found
        finally:
            await engine.dispose()
    return asyncio.run(go())


async def _rows(db: AsyncSession, sql: str, **params: Any) -> list[Any]:
    return list((await db.execute(text(sql), params)).all())


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_two_telehealth_visits_with_the_doctor_after_the_day_s_visits(seeded: None) -> None:
    async def body(db: AsyncSession) -> dict[str, Any]:
        return {
            "tele": await _rows(
                db, "SELECT a.id, a.subject_patient_id, a.status, a.start, a.\"end\", t.code, "
                "t.is_telehealth, (SELECT r.reason_code_text FROM clinical.appointment_reason r "
                "WHERE r.appointment_id = a.id) AS reason, (SELECT p.actor_practitioner_id FROM "
                "clinical.appointment_participant p WHERE p.appointment_id = a.id AND "
                "p.actor_practitioner_id IS NOT NULL) AS doctor FROM clinical.appointment a "
                "JOIN admin.appointment_type t ON t.id = a.ext_appointment_type_id "
                "WHERE a.id = ANY(:ids) ORDER BY a.start",
                ids=[sid(telehealth.TELE_APPOINTMENT, v.patient) for v in telehealth.VISITS]),
            "last_end": (await _rows(db, "SELECT max(\"end\") FROM clinical.appointment WHERE "
                                     "id = ANY(:ids)",
                                     ids=[sid(demo.APPOINTMENT, n) for n in demo.VISIT_ORDER]))
                        [0][0]}

    found = _rolled_back(body)
    tele = found["tele"]
    assert [r.subject_patient_id for r in tele] == [sid(demo.PATIENT, v.patient)
                                                    for v in telehealth.VISITS]
    assert {(r.status, r.code, r.is_telehealth, r.doctor) for r in tele} == {
        ("booked", "TELE-FU", True, DOCTOR)}
    assert [r.reason for r in tele] == [v.reason for v in telehealth.VISITS]
    assert tele[0].start >= found["last_end"]                 # nothing overlaps the run
    assert tele[0].end <= tele[1].start
    assert {r.start.astimezone(ZONE).date() for r in tele} == {
        found["last_end"].astimezone(ZONE).date()}            # the demo day


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_one_patient_has_a_telehealth_consent_and_the_other_has_none(seeded: None) -> None:
    async def body(db: AsyncSession) -> list[Any]:
        return await _rows(
            db, "SELECT p.n, count(c.id) AS consents, bool_and(c.provision_type = 'permit') "
            "AS permit FROM unnest(CAST(:patients AS uuid[])) WITH ORDINALITY AS p(id, n) "
            "LEFT JOIN clinical.consent c ON c.patient_id = p.id AND c.ext_kind = 'telehealth' "
            "AND c.status = 'active' GROUP BY p.n ORDER BY p.n",
            patients=[sid(demo.PATIENT, v.patient) for v in telehealth.VISITS])

    rows = _rolled_back(body)
    assert [(r.consents, r.permit) for r in rows] == [(1, True), (0, None)]
    assert [v.consent for v in telehealth.VISITS] == [True, False]


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_second_run_writes_nothing(seeded: None) -> None:
    async def body(db: AsyncSession) -> int:
        return await telehealth.write(db)

    assert _rolled_back(body) == 0
