"""The server-day database checks against the test database, as the master user."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import Engine, text

from app.core.deps import CLINIC_A
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tools import server_check as sc

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["migrator_engine"]       # a fixture, used by name


def test_the_default_patient_count_is_the_demo_seeds() -> None:
    from app.db.seed import bleeds, breast_stroke, cohort, demo, lung, stroke

    assert sc.PATIENTS == (len(demo.PATIENTS) + demo.POPULATION_SIZE + len(cohort.PATIENTS)
                           + len(stroke.PATIENTS) + len(bleeds.PATIENTS)
                           + len(breast_stroke.PATIENTS) + len(lung.PATIENTS))


def test_a_migrated_database_passes_and_a_wrong_count_fails(admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        patients = conn.execute(text("SELECT count(*) FROM clinical.patient")).scalar_one()
        vector = conn.execute(text(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar_one()
        got = {c.name: v == c.expected
               for c, v in sc.run(conn, sc.checks(patients, pgvector=vector))}
        assert all(got.values()), got
        wrong = sc.run(conn, sc.checks(patients + 1, head="9999"))
    assert {c.name for c, v in wrong if v != c.expected} >= {"migrations at head",
                                                             "demo patients loaded"}


def test_a_clinic_table_without_row_security_and_a_superuser_fail(admin_engine: Engine) -> None:
    """Thulasi on #270: row security switched off entirely, and a superuser role, both count."""
    with admin_engine.connect() as conn, conn.begin() as tx:
        conn.execute(text("CREATE TABLE clinical.server_check_probe (tenant_id uuid)"))
        conn.execute(text("CREATE ROLE shri_server_check_probe SUPERUSER NOLOGIN"))
        failed = {c.name for c, v in sc.run(conn, sc.checks(0)) if v != c.expected}
        tx.rollback()
    assert {"row security on and forced on every clinic table",
            "no service role bypasses row security"} <= failed


def test_a_service_role_or_public_able_to_create_in_a_named_schema_fails(
        admin_engine: Engine) -> None:
    """The service roles' search_path names clinical, admin, audit and public: only their owner
    may create there, never another service role or PUBLIC."""
    name = "only shri_migrator may create in clinical, admin, audit and public"
    for grant in ("GRANT CREATE ON SCHEMA admin TO shri_portal",
                  "GRANT CREATE ON SCHEMA public TO PUBLIC"):
        with admin_engine.connect() as conn, conn.begin() as tx:
            conn.execute(text(grant))
            failed = {c.name for c, v in sc.run(conn, sc.checks(0)) if v != c.expected}
            tx.rollback()
        assert name in failed, grant


@pytest.mark.parametrize("probe", [
    # a definer function with the old four-schema path (0029's)
    "CREATE FUNCTION admin.server_check_probe() RETURNS void LANGUAGE sql SECURITY DEFINER "
    "SET search_path = clinical, admin, audit, public, pg_temp AS 'SELECT NULL'",
    # a definer function with none
    "CREATE FUNCTION audit.server_check_probe() RETURNS void LANGUAGE sql SECURITY DEFINER "
    "AS 'SELECT NULL'",
    # a trigger function (invoker) with none
    "CREATE FUNCTION public.server_check_probe() RETURNS trigger LANGUAGE plpgsql "
    "AS 'BEGIN RETURN NEW; END'",
    # pg_temp first: a temporary table could shadow one in pg_catalog's place
    "CREATE FUNCTION clinical.server_check_probe() RETURNS trigger LANGUAGE plpgsql "
    "SET search_path = pg_temp, pg_catalog AS 'BEGIN RETURN NEW; END'",
])
def test_a_trigger_or_definer_function_not_pinned_fails(admin_engine: Engine,
                                                         probe: str) -> None:
    """0051: every trigger and definer function runs with search_path pg_catalog, pg_temp."""
    name = "every trigger and definer function pins search_path to pg_catalog, pg_temp"
    with admin_engine.connect() as conn, conn.begin() as tx:
        assert name not in {c.name for c, v in sc.run(conn, sc.checks(0)) if v != c.expected}
        conn.execute(text(probe))
        failed = {c.name for c, v in sc.run(conn, sc.checks(0)) if v != c.expected}
        tx.rollback()
    assert name in failed


def test_a_query_that_fails_is_a_failed_check_not_a_crash(admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        [(_, got)] = sc.run(conn, [sc.Check("missing", "SELECT x FROM no_such_table", "1")])
        assert got is None
        assert conn.execute(text("SELECT 1")).scalar_one() == 1   # the connection still works


def test_it_needs_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERVER_CHECK_DATABASE_URL", raising=False)
    assert sc.main([]) == 2


IMAGES = "real images on the demo patients' reports (D131; patient:count)"


def test_the_image_line_expects_the_demo_manifests_counts() -> None:
    [line] = [c for c in sc.demo_checks(dt.date(2026, 12, 15)) if c.name == IMAGES]
    assert line.expected == "2:6 3:0 4:2 5:2 6:1 7:3 22:3" and "SHRI_SEED_IMAGES" in line.fix
    assert not line.passes("2:0 3:0 4:1 5:0 6:0 7:0")      # the synthetic test folder's
    assert not line.passes("2:6 3:1 4:2 5:2 6:1 7:6 22:3")  # before 29 Dec: Linda's, Maria's


def test_the_demo_checks_pass_on_the_seed_and_name_what_is_missing(
        admin_engine: Engine, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the demo seed, its history, its results, Linda's extras and messages and demo data
    pack 2, every demo check passes but the code lists (the test database has none loaded); an
    AI feature switched off fails its own line."""
    from app.db.seed import demo, messages
    from app.db.tests.test_seed_cohort import seed_all

    seed_all(migrator_engine, monkeypatch)      # every layer, demo data pack 2 included
    messages.run(migrator_engine)               # Linda's message threads (#479)
    with admin_engine.connect() as conn:
        failed = {c.name for c, v in sc.run(conn, sc.demo_checks(demo.DEMO_DAY)) if not c.passes(v)}
        # The test image folder holds two synthetic images, not the demo server's 17 (D131).
        # seed_all leaves out Robert Miller's visit today (its own tests write it and roll it
        # back), so his ninth HbA1c is missing here; the test above checks that line's FAIL.
        assert failed <= {"ICD-10-CM codes loaded", "RxNorm codes loaded", IMAGES,
                          "Robert Miller has 9 HbA1c values"}, failed
        conn.rollback()
        conn.execute(text("UPDATE admin.ai_feature_setting SET is_enabled = false, "
                          "reason = 'rehearsal (synthetic)' WHERE feature = 'chart-summary' "
                          "AND tenant_id = :t"), {"t": CLINIC_A})
        off = {c.name for c, v in sc.run(conn, sc.demo_checks(demo.DEMO_DAY)) if not c.passes(v)}
        conn.rollback()                                     # nothing is kept
    assert "both AI features on in the demo clinic" in off
    with admin_engine.connect() as conn:                    # no requirements: registration's
        conn.execute(text("UPDATE admin.consent_requirement SET is_active = false "  # checkbox
                          "WHERE tenant_id = :t"), {"t": CLINIC_A})       # would be empty
        none = {c.name for c, v in sc.run(conn, sc.demo_checks(demo.DEMO_DAY)) if not c.passes(v)}
        conn.rollback()                                     # nothing is kept
    assert "the demo clinic's active consent requirements" in none


def test_lindas_prescriptions_fail_when_they_are_the_old_reported_ones(
        admin_engine: Engine, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """A server seeded before #403 has Linda's medications as reported ones (intent plan, never
    signed): her prescriptions line fails there and passes on today's seed."""
    from sqlalchemy.orm import Session

    from app.db.seed import demo
    from app.db.seed.starter import sid
    from app.db.tests.test_seed_linda import load_linda
    from app.db.tests.test_seed_results import _load

    monkeypatch.setenv("ENVIRONMENT", "test")
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    load_linda()
    [line] = [c for c in sc.demo_checks(demo.DEMO_DAY)
              if c.name == "Linda Thompson has at least 4 signed prescriptions"]
    with admin_engine.connect() as conn:
        [(_, got)] = sc.run(conn, [line])
        assert line.passes(got), got
        # As the history recorded them before #403. Triggers off: a signed prescription can't
        # be changed, and this only rewinds the data, inside a transaction that is rolled back.
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE clinical.medication_request SET intent = 'plan', "
                          "reported_boolean = true, ext_signed_at = NULL "
                          "WHERE subject_patient_id = :p AND intent = 'order'"),
                     {"p": sid(demo.PATIENT, 3)})
        [(_, old)] = sc.run(conn, [line])
        conn.rollback()                                     # nothing is kept
    assert old == "0" and not line.passes(old)
    assert sc.line(line, old).startswith(
        "FAIL  Linda Thompson has at least 4 signed prescriptions: 0 (expected at least 4); "
        "reset needed")


DIGITS = "no seeded patient or practitioner name contains a digit"


def test_a_digit_in_a_seeded_name_fails_its_line(
        admin_engine: Engine, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Realistic invented names: the line passes on today's seed, and a digit in a named
    patient's, one of the 500's, a provider's or a staff account's name (as a server seeded
    before the rename has them) fails it."""
    from sqlalchemy.orm import Session

    from app.db.seed import demo
    from app.db.seed.starter import NAME, sid

    monkeypatch.setenv("ENVIRONMENT", "test")
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    [line] = [c for c in sc.demo_checks(demo.DEMO_DAY) if c.name == DIGITS]
    with admin_engine.connect() as conn:
        [(_, got)] = sc.run(conn, [line])
        assert got == "0" and line.passes(got)
        for sql, row in (
                ("UPDATE clinical.human_name SET family = 'Lindgren118'", sid(demo.P_NAME, 1)),
                ("UPDATE clinical.human_name SET given = ARRAY['Avery123']",
                 sid(demo.P_NAME, demo.POPULATION_FIRST)),
                ("UPDATE clinical.human_name SET given = ARRAY['Rowan318']", sid(NAME, 3)),
                ("UPDATE admin.app_user SET display_name = 'Tobias289 Lindqvist45'",
                 sid(demo.DEMO_USER, 2))):
            # As a server seeded before the rename has them; rolled back, nothing is kept.
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text(sql + " WHERE id = :id"), {"id": row})
            [(_, old)] = sc.run(conn, [line])
            conn.rollback()
            assert old == "1" and sc.line(line, old).endswith(sc.RESET), sql


def test_roberts_hba1c_and_care_gap_lines(
        admin_engine: Engine, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Robert Miller's HbA1c line expects 9: the 8 seed/results.py writes, which this test
    loads, and the new one seed/visit_today.py adds, so a server without it fails and is told to
    reset. His care-gap line counts 4 open gaps
    on 15 Dec 2026 once admin.care_gaps() exists (#484, migration 0034); before that, it says
    so and is not a failure."""
    from sqlalchemy.orm import Session

    from app.db.seed import demo
    from app.db.tests.test_seed_results import _load

    monkeypatch.setenv("ENVIRONMENT", "test")
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    lines = {c.name: c for c in sc.demo_checks(demo.DEMO_DAY)}
    a1c = lines["Robert Miller has 9 HbA1c values"]
    gaps = lines["Robert Miller has 4 open care gaps as of the demo day"]
    assert "DATE '2026-12-15'" in gaps.sql and "('due', 'overdue')" in gaps.sql
    with admin_engine.connect() as conn:
        installed = conn.execute(text(sc.CARE_GAPS[0])).scalar_one()
        got = dict((c.name, v) for c, v in sc.run(conn, [a1c, gaps]))
    assert got[a1c.name] == "8" and a1c.passes("9") and not a1c.passes("8")
    assert sc.line(a1c, "8").startswith(
        "FAIL  Robert Miller has 9 HbA1c values: 8 (expected 9); reset")
    if installed:
        assert got[gaps.name] == "4" and sc.line(gaps, "4") == (
            "PASS  Robert Miller has 4 open care gaps as of the demo day: 4")
    else:
        assert got[gaps.name] == "n/a: care_gaps not installed (#484)"
        assert gaps.passes(got[gaps.name])
        assert sc.line(gaps, got[gaps.name]) == (
            "SKIP  Robert Miller has 4 open care gaps as of the demo day: n/a: care_gaps not "
            "installed (#484)")
    assert sc.line(gaps, "5").startswith(
        "FAIL  Robert Miller has 4 open care gaps as of the demo day: 5 (expected 4); reset")


def test_a_check_that_needs_a_later_migration_is_skipped_until_it_lands(
        admin_engine: Engine) -> None:
    later = sc.Check("later", "SELECT count(*) FROM no_such_table", "1",
                     requires=("SELECT to_regclass('no_such_table') IS NOT NULL", "n/a: later"))
    present = sc.Check("present", "SELECT 1", "1",
                       requires=("SELECT to_regclass('admin.tenant') IS NOT NULL", "n/a"))
    with admin_engine.connect() as conn:
        got = sc.run(conn, [later, present])
    assert got == [(later, "n/a: later"), (present, "1")]
    assert later.passes("n/a: later") and sc.line(later, "n/a: later") == "SKIP  later: n/a: later"
    assert sc.line(present, "1") == "PASS  present: 1"
    assert not sc.Check("x", "SELECT 1", "1").skipped("n/a")


def test_lindas_message_threads_fail_when_one_is_closed(
        admin_engine: Engine, migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The seed's three threads, open, pass; one closed in a rehearsal fails and asks for a
    reset. The line carries a count only, never a subject or a message."""
    from sqlalchemy.orm import Session

    from app.db.seed import demo, messages

    monkeypatch.setenv("ENVIRONMENT", "test")
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    messages.run(migrator_engine)
    [line] = [c for c in sc.demo_checks(demo.DEMO_DAY)
              if c.name == "Linda Thompson's seeded message threads, open"]
    with admin_engine.connect() as conn:
        [(_, got)] = sc.run(conn, [line])
        assert (got, line.passes(got)) == ("3", True)
        conn.execute(text("UPDATE admin.work_item SET status = 'cancelled' WHERE id = :t"),
                     {"t": messages.thread_ids()[0]})
        [(_, closed)] = sc.run(conn, [line])
        conn.rollback()                                     # nothing is kept
    failed = sc.line(line, closed)
    assert failed == ("FAIL  Linda Thompson's seeded message threads, open: 2 (expected 3); "
                      + sc.RESET)
    assert not any(t.subject in failed or any(m.body in failed for m in t.messages)
                   for t in messages.THREADS)


def test_an_at_least_check_takes_more_but_not_fewer() -> None:
    check = sc.Check("visits", "SELECT 1", "6", at_least=True)
    assert check.passes("7") and check.passes("6")
    assert not check.passes("5") and not check.passes(None) and not check.passes("x")


def test_a_failed_seed_line_says_a_reset_is_needed() -> None:
    """After an additive `up` over a database seeded before the San Jose move, the zone lines
    fail and say what fixes them; a passing line says nothing more."""
    zone = next(c for c in sc.demo_checks() if c.name == "the demo clinic's time zone")
    assert sc.line(zone, "America/Los_Angeles") == (
        "PASS  the demo clinic's time zone: America/Los_Angeles")
    assert sc.line(zone, "America/Denver") == (
        "FAIL  the demo clinic's time zone: America/Denver (expected America/Los_Angeles); "
        "reset needed: deploy.sh reset, after 13:30 IST (up only adds missing rows; Anand's seed)")
    visits = next(c for c in sc.demo_checks() if c.name.startswith("visits today"))
    none_today = sc.line(visits, "0")
    assert "(expected at least 6); reset needed" in none_today
    assert sc.line(sc.Check("x", "SELECT 1", "1"), "2") == "FAIL  x: 2 (expected 1)"


def test_visits_today_counts_the_day_it_is_given_or_the_clinics_today() -> None:
    """A test passes the seed's own demo day, so a run past midnight in San Jose counts the day
    the seed booked; the server's check, given none, counts the clinic's today."""
    import datetime as dt

    def visits(day: dt.date | None) -> str:
        return next(c for c in sc.demo_checks(day) if c.name.startswith("visits today")).sql

    assert "DATE '2026-11-20'" in visits(dt.date(2026, 11, 20))
    assert "now() AT TIME ZONE 'America/Los_Angeles'" in visits(None)
