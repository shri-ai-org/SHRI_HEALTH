"""The patient's home facility (D138 (1a), migration 0047) against a live database: the
backfill's rule for existing patients, run as the owner clinic by clinic as the migration runs it
(in a transaction rolled back after, so no other test's rows change), and the registration
helper. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import importlib
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant, open_session
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility
from app.db.tests.test_history_search import _second_facility

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

STORE = fs.SqlFhirStore()
NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)
M0047 = importlib.import_module("app.db.alembic.versions.0047_patient_home_facility")


async def _visit(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                 facility: uuid.UUID, days_ago: int, status: str | None = None) -> uuid.UUID:
    async with session(database, clinic) as s:
        enc = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=facility,
            started_at=NOW - dt.timedelta(days=days_ago)))
        if status:
            await STORE.set_encounter_status(s, enc.id, status, reason=fs.Reason("Wrong chart"))
        await s.commit()
    return enc.id


def _appointment(app_engine: Engine, clinic: dict[str, Any], patient: uuid.UUID,
                 facility: uuid.UUID, days_ago: int) -> None:
    start = NOW - dt.timedelta(days=days_ago)
    s = open_session(app_engine, clinic["tenant"])
    try:
        s.execute(text(
            "INSERT INTO clinical.appointment (id, tenant_id, status, start, \"end\", "
            "subject_patient_id, ext_facility_id) VALUES (:i, :t, 'fulfilled', :s, :e, :p, :f)"),
            {"i": uuid.uuid4(), "t": clinic["tenant"], "s": start,
             "e": start + dt.timedelta(minutes=20), "p": patient, "f": facility})
        s.commit()
    finally:
        conn = s.bind
        s.close()
        conn.close()  # type: ignore[union-attr]


def _backfilled(admin_engine: Engine, patients: list[uuid.UUID]
                ) -> dict[uuid.UUID, tuple[uuid.UUID | None, int, Any]]:
    """Runs 0047's backfill as the owner, the way upgrade() does, with every home facility
    cleared first; returns each patient's (home facility, versions gained, latest snapshot's
    facility), then rolls everything back."""
    with admin_engine.connect() as c:
        tx = c.begin()
        try:
            before: dict[uuid.UUID, int] = dict(c.execute(text(
                "SELECT id, meta_version_id FROM clinical.patient WHERE id = ANY(:p)"),
                {"p": patients}).all())
            # One version per patient per transaction, so the clearing and the backfill below
            # make one new version together, as the migration's single transaction does.
            # 0047 ran before 0049's lock, which refuses clearing it: off until the rollback.
            c.execute(text("ALTER TABLE clinical.patient DISABLE TRIGGER "
                           "trg_patient_home_facility"))
            c.execute(text("UPDATE clinical.patient SET ext_home_facility_id = NULL "
                           "WHERE id = ANY(:p)"), {"p": patients})
            c.execute(text("SET LOCAL ROLE shri_migrator"))
            c.execute(text("ALTER TABLE admin.tenant NO FORCE ROW LEVEL SECURITY"))
            c.execute(text(M0047.BACKFILL))
            c.execute(text("ALTER TABLE admin.tenant FORCE ROW LEVEL SECURITY"))
            c.execute(text("RESET ROLE"))
            rows = c.execute(text(
                "SELECT p.id, p.ext_home_facility_id, p.meta_version_id, "
                "(SELECT h.snapshot ->> 'ext_home_facility_id' "
                " FROM clinical.fhir_resource_history h "
                " WHERE h.resource_type = 'Patient' AND h.resource_id = p.id "
                " ORDER BY h.version_id DESC LIMIT 1) AS snap "
                "FROM clinical.patient p WHERE p.id = ANY(:p)"), {"p": patients}).all()
            return {r.id: (r.ext_home_facility_id, r.meta_version_id - before[r.id], r.snap)
                    for r in rows}
        finally:
            tx.rollback()


async def test_the_backfill_takes_the_earliest_visit_or_appointment_else_the_main_facility(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    main, north = clinic["facility"], _second_facility(app_engine, clinic)
    booked_north = (await _create(database, clinic)).id     # booked at north before main visit
    _appointment(app_engine, clinic, booked_north, north, 90)
    await _visit(database, clinic, booked_north, main, 30)
    seen_main = (await _create(database, clinic)).id        # an earlier visit there is void
    await _visit(database, clinic, seen_main, north, 200, status="entered-in-error")
    await _visit(database, clinic, seen_main, main, 10)
    never_seen = (await _create(database, clinic)).id
    found = _backfilled(admin_engine, [booked_north, seen_main, never_seen])
    assert found[booked_north][0] == north
    assert found[seen_main][0] == main
    assert found[never_seen][0] == main                     # the busiest: 2 visits to 1 booking
    for facility, gained, snap in found.values():           # one version each, in the history
        assert gained == 1 and snap == str(facility)


async def test_the_main_facility_is_the_first_active_one_and_never_another_clinics(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    with admin_engine.begin() as c:                         # the first facility closed
        c.execute(text("UPDATE admin.facility SET is_active = false WHERE id = :f"),
                  {"f": clinic["facility"]})
    try:
        never_seen = (await _create(database, clinic)).id
        other = {**clinic, "tenant": make_tenant(admin_engine)}
        assert _rows(admin_engine, "SELECT count(*) AS n FROM admin.facility "
                     "WHERE tenant_id = :t", t=other["tenant"])[0].n == 0
        found = _backfilled(admin_engine, [never_seen])
        assert found[never_seen][0] == north
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE admin.facility SET is_active = true WHERE id = :f"),
                      {"f": clinic["facility"]})


async def test_the_main_facility_is_the_busiest_not_the_first_created(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    """The demo's two facilities were created in one transaction, so the first created is no
    guide: where the clinic sees its patients is."""
    north = _second_facility(app_engine, clinic)
    seen_north = (await _create(database, clinic)).id
    await _visit(database, clinic, seen_north, north, 5)
    _appointment(app_engine, clinic, seen_north, north, 40)
    never_seen = (await _create(database, clinic)).id
    found = _backfilled(admin_engine, [seen_north, never_seen])
    assert found[seen_north][0] == north and found[never_seen][0] == north


async def test_a_patient_with_a_home_facility_keeps_it(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    async with session(database, clinic) as s:
        w = await STORE.create_patient(s, fs.PatientIn(
            names=(fs.Name(use="official", family="Okafor", given=("Adaeze",)),),
            birth_date=dt.date(1979, 6, 2), gender="female", home_facility_id=north))
        await s.commit()
    with admin_engine.connect() as c:
        tx = c.begin()
        c.execute(text("SET LOCAL ROLE shri_migrator"))
        c.execute(text("ALTER TABLE admin.tenant NO FORCE ROW LEVEL SECURITY"))
        c.execute(text(M0047.BACKFILL))
        c.execute(text("RESET ROLE"))
        row = c.execute(text("SELECT ext_home_facility_id, meta_version_id "
                             "FROM clinical.patient WHERE id = :p"), {"p": w.id}).one()
        tx.rollback()
    assert (row.ext_home_facility_id, row.meta_version_id) == (north, w.version)


# ====================================================================== registration
async def test_registration_records_the_home_facility(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    name = (fs.Name(use="official", family="Delgado", given=("Ines",)),)
    async with session(database, clinic) as s:
        w = await STORE.create_patient(s, fs.PatientIn(
            names=name, birth_date=dt.date(1988, 2, 11), gender="female",
            home_facility_id=north))
        none = await STORE.create_patient(s, fs.PatientIn(
            names=name, birth_date=dt.date(1988, 2, 11), gender="female"))
        await s.commit()
    rows = dict(_rows(admin_engine, "SELECT id, ext_home_facility_id FROM clinical.patient "
                      "WHERE id IN (:a, :b)", a=w.id, b=none.id))
    assert rows == {w.id: north, none.id: None}


async def test_registration_refuses_another_clinics_or_a_closed_facility(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    other = make_tenant(admin_engine)
    theirs = _second_facility(app_engine, {**clinic, "tenant": other})
    closed = _second_facility(app_engine, clinic)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.facility SET is_active = false WHERE id = :f"),
                  {"f": closed})
    for facility in (theirs, closed, uuid.uuid4()):
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput) as refused:
                await STORE.create_patient(s, fs.PatientIn(
                    names=(fs.Name(use="official", family="Brennan", given=("Tom",)),),
                    birth_date=dt.date(1970, 1, 5), gender="male",
                    home_facility_id=facility))
            assert refused.value.field == "homeFacilityId"


# ====================================================================== the lock (0049)
async def _registered(database: Database, clinic: dict[str, Any],
                      facility: uuid.UUID | None) -> fs.Written:
    async with session(database, clinic) as s:
        w = await STORE.create_patient(s, fs.PatientIn(
            names=(fs.Name(use="official", family="Moreau", given=("Lena",)),),
            birth_date=dt.date(1991, 4, 23), gender="female", home_facility_id=facility))
        await s.commit()
    return w


async def test_a_home_facility_never_changes_directly(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    w = await _registered(database, clinic, clinic["facility"])
    for value in (north, None):
        async with session(database, clinic) as s:
            with pytest.raises(DBAPIError) as refused:
                await s.execute(text("UPDATE clinical.patient SET ext_home_facility_id = :f "
                                     "WHERE id = :p"), {"f": value, "p": w.id})
            assert "moves only through admin.move_patient_home_facility" in str(refused.value)
    unset = await _registered(database, clinic, None)       # the first value, once
    async with session(database, clinic) as s:
        await s.execute(text("UPDATE clinical.patient SET ext_home_facility_id = :f "
                             "WHERE id = :p"), {"f": north, "p": unset.id})
        await s.commit()
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError):                     # the API can't write a move itself
            await s.execute(text(
                "INSERT INTO admin.patient_home_facility_move (id, tenant_id, patient_id, "
                "from_facility_id, to_facility_id, reason, moved_by_user_id) VALUES "
                "(:i, :t, :p, :a, :b, 'x', :u)"),
                {"i": uuid.uuid4(), "t": clinic["tenant"], "p": w.id, "a": clinic["facility"],
                 "b": north, "u": clinic["user"]})


async def test_a_move_records_who_from_where_to_where_and_why(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    w = await _registered(database, clinic, clinic["facility"])
    async with session(database, clinic) as s:
        moved = await STORE.move_home_facility(
            s, w.id, north, fs.Reason("  Moved to the north side of town  "), if_version=w.version)
        await s.commit()
    assert moved.version == w.version + 1
    [move] = _rows(admin_engine, "SELECT from_facility_id, to_facility_id, reason, "
                   "moved_by_user_id FROM admin.patient_home_facility_move WHERE patient_id = :p",
                   p=w.id)
    assert tuple(move) == (clinic["facility"], north, "Moved to the north side of town",
                           clinic["user"])
    [prov] = _rows(admin_engine, "SELECT activity_code, reason_text FROM clinical.provenance "
                   "WHERE target_id = :p AND target_version_id = :v", p=w.id, v=moved.version)
    assert prov.activity_code == "UPDATE"
    assert "Moved to the north side of town" in str(prov.reason_text)
    [snap] = _rows(admin_engine, "SELECT h.snapshot ->> 'ext_home_facility_id' AS f FROM "
                   "clinical.fhir_resource_history h WHERE h.resource_type = 'Patient' AND "
                   "h.resource_id = :p ORDER BY h.version_id DESC LIMIT 1", p=w.id)
    assert snap.f == str(north)


async def test_a_move_needs_another_active_facility_and_a_reason(
        database: Database, clinic: dict[str, Any], app_engine: Engine,
        admin_engine: Engine) -> None:
    theirs = _second_facility(app_engine, {**clinic, "tenant": make_tenant(admin_engine)})
    w = await _registered(database, clinic, clinic["facility"])
    for facility, reason, field in ((clinic["facility"], "Same place", "homeFacilityId"),
                                    (theirs, "Another clinic", "homeFacilityId"),
                                    (uuid.uuid4(), "Unknown", "homeFacilityId"),
                                    (clinic["facility"], "   ", "reason")):
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput) as refused:
                await STORE.move_home_facility(s, w.id, facility, fs.Reason(reason))
            assert refused.value.field == field
    assert _rows(admin_engine, "SELECT count(*) AS n FROM admin.patient_home_facility_move "
                 "WHERE patient_id = :p", p=w.id)[0].n == 0
