"""The demo layer (app.db.seed.demo): loaded as shri_migrator on top of the starter layer,
re-runnable, and what the demo screens read through the API role."""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, CLINIC_B, DEV_USERS, FACILITY_A
from app.db.models import MAPPERS, systems
from app.db.seed import demo, starter
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, open_session
from app.db.tests.test_seed import _snapshot, migrator_engine

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
M = MAPPERS
__all__ = ["migrator_engine"]       # a fixture, used by name

COUNTED = ("admin.pharmacy", "admin.payer", "admin.practice_payer", "admin.consent_requirement",
           "clinical.patient", "clinical.coverage", "clinical.appointment",
           "clinical.appointment_participant", "admin.patient_pharmacy", "clinical.identifier",
           "admin.mrn_counter", "admin.schedule_availability_rule",
           "admin.availability_rule_appointment_type", "admin.integration_endpoint",
           "clinical.patient_race_ethnicity", "admin.employer",
           "clinical.patient_general_practitioner", "clinical.coverage_class",
           "clinical.coverage_cost_to_beneficiary", "admin.portal_account",
           "admin.online_booking_setting", "admin.online_bookable_type",
           "clinical.appointment_reason", "admin.lab_provider", "admin.compendium_test",
           "admin.compendium_test_code", "admin.order_set", "admin.order_set_item")


@pytest.fixture(autouse=True)
def _test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    # Five of the 500, so each database test seeds in seconds; the full population is checked
    # without a database below, and loads in the reset.
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)


#: The tests' reset time: 06:12 in San Jose on the demo day, so today's visits start when the
#: clinic opens, at 07:30.
SJ = ZoneInfo("America/Los_Angeles")
RESET_AT = dt.datetime.combine(demo.DEMO_DAY, dt.time(6, 12), SJ)


def _seed(engine: Engine, now: dt.datetime = RESET_AT) -> None:
    with Session(engine) as db, db.begin():
        demo.load_demo(db, now)


@pytest.fixture
def front_desk(app_engine: Engine) -> Iterator[Session]:
    db = open_session(app_engine, CLINIC_A, DEV_USERS["fd"].id)
    yield db
    conn = db.bind
    db.close()
    conn.close()  # type: ignore[union-attr]


def test_the_demo_layer_loads_and_a_second_run_changes_nothing(
        migrator_engine: Engine, admin_engine: Engine,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.db.tests.test_seed.COUNTED", COUNTED)
    _seed(migrator_engine)
    first = _snapshot(admin_engine)
    _seed(migrator_engine)
    assert _snapshot(admin_engine) == first           # no MRN taken twice, no version moved


def test_the_front_desk_sees_the_demo_day(migrator_engine: Engine,
                                         front_desk: Session) -> None:
    _seed(migrator_engine)

    def rows(sql: str) -> list[Any]:
        return list(front_desk.execute(text(sql)))

    ours = {sid(demo.PATIENT, p.n) for p in demo.PATIENTS}
    assert ours <= {r.id for r in rows("SELECT id FROM clinical.patient")}
    mrns = [r.value for r in rows("SELECT patient_id, value FROM clinical.identifier "
                                  "WHERE type_code = 'MR'") if r.patient_id in ours]
    assert len(mrns) == len(ours) and all(m.startswith("RFM-") for m in mrns)
    day = rows("SELECT a.start, t.code FROM clinical.appointment a JOIN admin.appointment_type t "
               f"ON t.id = a.ext_appointment_type_id WHERE a.start::date = '{demo.DEMO_DAY}' "
               "ORDER BY a.start")
    # demo.doctor's eight, James Wilson's annual physical last (Vimal's list on #85, 29 Dec)
    assert [r.code for r in day] == ["FU"] * 7 + ["ANNUAL"] + ["FU"] * 9    # the #870 patients last
    first = dt.datetime.combine(demo.DEMO_DAY, demo.DAY_OPENS, SJ)
    assert day[0].start == first                  # 06:12 + 10 minutes, up to the next :05
    assert len(rows("SELECT 1 FROM clinical.coverage WHERE status = 'active'")) >= 4
    required = {r.kind for r in rows("SELECT kind FROM admin.consent_requirement "
                                     "WHERE is_required AND is_active")}
    assert required == {"treatment", "privacy-notice", "financial"}
    pharmacy = rows("SELECT p.name FROM admin.patient_pharmacy pp JOIN admin.pharmacy p "
                    "ON p.id = pp.pharmacy_id WHERE pp.is_default")
    assert {r.name for r in pharmacy} == {"Larkwood Pharmacy"}


def test_a_signed_prescription_has_one_connection_to_send_through(
        migrator_engine: Engine, front_desk: Session, app_engine: Engine) -> None:
    """The outbox's lookup (app.integration.api): one active erx connection, or signing is 503."""
    _seed(migrator_engine)
    erx = ("SELECT adapter, environment FROM admin.integration_endpoint "
           "WHERE kind = 'erx' AND is_active")
    assert [tuple(r) for r in front_desk.execute(text(erx))] == [("simulated-erx", "test")]
    db = open_session(app_engine, CLINIC_B)
    try:
        assert list(db.execute(text(erx))) == []        # the other clinic has none of its own
    finally:
        conn = db.bind
        db.close()
        conn.close()  # type: ignore[union-attr]


def test_an_order_has_one_lab_to_go_to(migrator_engine: Engine, front_desk: Session,
                                      app_engine: Engine) -> None:
    """Orders' send (the outbox's lookup: one active lab connection) and the lab it names
    (Thulasi on #85): the simulated lab, with no secret, linked to the lab provider, whose
    organization files the results; a second run adds nothing and keeps the IDs."""
    _seed(migrator_engine)
    _seed(migrator_engine)
    lab = ("SELECT id, adapter, environment, name, secret_ref FROM admin.integration_endpoint "
           "WHERE kind = 'lab' AND is_active")
    assert [tuple(r) for r in front_desk.execute(text(lab))] == [
        (sid(demo.LAB_ENDPOINT, 1), "simulated-lab", "test", "Reference laboratory interface",
         None)]
    provider = front_desk.execute(text(
        "SELECT p.id, p.code, p.name, p.integration_endpoint_id, p.is_active, o.name AS org "
        "FROM admin.lab_provider p JOIN clinical.organization o ON o.id = p.organization_id"
    )).one()
    assert tuple(provider) == (sid(demo.LAB_PROVIDER, 1), "ARDMOOR",
                               "Ardmoor Reference Laboratory",
                               sid(demo.LAB_ENDPOINT, 1), True,
                               "Ardmoor Reference Laboratory")
    tests = front_desk.execute(text(
        "SELECT id, test_code FROM admin.compendium_test WHERE lab_provider_id = :p "
        "ORDER BY test_code"), {"p": provider.id}).all()
    assert sorted(tests) == sorted((sid(demo.COMPENDIUM_TEST, n), code)
                                   for n, code, *_ in demo.LAB_TESTS)
    codes = front_desk.execute(text(
        "SELECT t.test_code, c.code_system, c.code FROM admin.compendium_test_code c "
        "JOIN admin.compendium_test t ON t.id = c.compendium_test_id")).all()
    assert sorted(codes) == sorted(
        [(code, systems.LOINC, loinc) for _, code, loinc, *_ in demo.LAB_TESTS]
        + [("CXR", systems.SNOMED, "363679005")])
    db = open_session(app_engine, CLINIC_B)
    try:
        for table in ("admin.lab_provider", "admin.compendium_test"):
            assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608
        assert list(db.execute(text(lab))) == []        # the other clinic has none of its own
    finally:
        conn = db.bind
        db.close()
        conn.close()  # type: ignore[union-attr]


async def test_the_lab_compendium_lists_the_seeded_tests(migrator_engine: Engine) -> None:
    """listOrderableTests' own read (orders' repository), as shri_app in the demo clinic: every
    seeded test is orderable, from the simulated lab, and the chest X-ray is the one imaging
    study (its SNOMED CT 363679005 row)."""
    from pydantic import SecretStr

    from app.core.config import Settings
    from app.core.db import Database
    from app.db.tests.conftest import TEST_DATABASE_URL, switch_to_role
    from app.modules.orders.order_repository import SqlOrderRepository
    _seed(migrator_engine)
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_app")
    try:
        async with database.system_session(CLINIC_A) as s:
            listed = await SqlOrderRepository().tests(s, query=None, category=None, limit=100,
                                                      offset=0)
    finally:
        await database.dispose()
    assert sorted((t.test_code, t.name, t.category, t.provider_name) for t in listed) == sorted(
        (code, name, "imaging" if code == "CXR" else "laboratory",
         "Ardmoor Reference Laboratory")
        for code, name in (("A1C", "Hemoglobin A1c"),
                           ("UACR", "Urine albumin/creatinine ratio"),
                           ("LIPID", "Lipid panel"), ("BMP", "Basic metabolic panel"),
                           ("CBC", "Complete blood count"), ("CXR", "XR chest, 2 views")))
    assert all(len(t.loinc) == 1 for t in listed)


def test_the_order_sets_hold_only_what_applying_a_set_can_order() -> None:
    """D135 (Vimal on #85, 8122260661): applying a set orders laboratory and imaging items with a
    compendium test only (order_batch_service), so every item is one of the simulated lab's tests,
    of its own kind; no medication, referral or nurse instruction; no test twice in a set; each
    set opens with something ticked."""
    lab = {n: code for n, code, *_ in demo.LAB_TESTS}
    assert [code for _, code, *_ in demo.ORDER_SETS] == [
        "pre-procedure-radiology", "post-procedure", "stroke-admission"]
    for _, code, _, description, _, items in demo.ORDER_SETS:
        tests = [test for test, _, _ in items]
        assert set(tests) <= set(lab) and len(tests) == len(set(tests)), code
        assert all(p in ("routine", "urgent", "asap", "stat") for _, p, _ in items), code
        assert any(ticked for *_, ticked in items), code
        assert not any(w in description.lower() for w in ("provisional", "demo")), code
    stroke = dict((test, priority) for test, priority, _ in demo.ORDER_SETS[2][5])
    assert stroke[5] == stroke[4] == "stat"                  # CBC and BMP first, STAT


async def test_the_order_sets_read_as_the_screens_read_them(migrator_engine: Engine) -> None:
    """listOrderSets' and getOrderSet's own reads (orders' order_set_repository), as shri_app in
    the demo clinic: the three sets, every item a compendium test the set can apply, each as
    laboratory or imaging, with its priority and default tick; the other clinic sees none."""
    from pydantic import SecretStr

    from app.core.config import Settings
    from app.core.db import Database
    from app.db.tests.conftest import TEST_DATABASE_URL, switch_to_role
    from app.modules.orders.order_set_repository import SqlOrderSetRepository
    _seed(migrator_engine)
    _seed(migrator_engine)                                   # a second run adds nothing
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_app")
    repo, doctor = SqlOrderSetRepository(), DEV_USERS["md"].id
    try:
        async with database.system_session(CLINIC_A) as s:
            sets = await repo.sets(s, doctor, query=None, limit=50, offset=0)
            items = {r.id: await repo.items(s, r.id) for r in sets}
        async with database.system_session(CLINIC_B) as s:
            other = await repo.sets(s, doctor, query=None, limit=50, offset=0)
    finally:
        await database.dispose()
    assert sorted((r.id, r.name, r.item_count) for r in sets) == sorted(
        (sid(demo.ORDER_SET, n), name, len(rows)) for n, _, name, _, _, rows in demo.ORDER_SETS)
    for n, _, _, _, _, rows in demo.ORDER_SETS:
        found = items[sid(demo.ORDER_SET, n)]
        assert [(i.test_id, i.kind, i.default_priority, i.selected_by_default) for i in found] == [
            (sid(demo.COMPENDIUM_TEST, test),
             "imaging" if test in demo.IMAGING_TESTS else "laboratory", priority, ticked)
            for test, priority, ticked in rows]
        assert all(i.display and i.instruction is None and i.specialty is None for i in found)
    assert other == []


def test_no_provider_is_double_booked(migrator_engine: Engine, front_desk: Session) -> None:
    """The exclusion constraint would refuse it, so loading at all proves it; this says why."""
    _seed(migrator_engine)
    blocking = front_desk.execute(text(
        "SELECT count(*) FROM clinical.appointment_participant WHERE ext_blocking")).scalar_one()
    assert blocking >= 4


def test_the_other_clinic_sees_no_demo_patient(migrator_engine: Engine,
                                               app_engine: Engine) -> None:
    _seed(migrator_engine)
    db = open_session(app_engine, CLINIC_B)
    try:
        ids = {r.id for r in db.execute(text("SELECT id FROM clinical.patient"))}
        assert not ids & {sid(demo.PATIENT, p.n) for p in demo.PATIENTS}
    finally:
        conn = db.bind
        db.close()
        conn.close()  # type: ignore[union-attr]


def test_the_demo_accounts_sign_in_with_their_roles(migrator_engine: Engine,
                                                   front_desk: Session) -> None:
    """What core's sign-in reads for each demo account (#152's Keycloak IDs)."""
    from app.core.session import _ROLES
    _seed(migrator_engine)
    for n, _username, subject, _name, role, _provider in demo.DEMO_USERS:
        user = front_desk.execute(text("SELECT * FROM admin.lookup_staff_user(:sub)"),
                                  {"sub": subject}).one()
        assert (user.user_id, user.tenant_id, user.is_active) == (sid(demo.DEMO_USER, n),
                                                                 CLINIC_A, True)
        roles = front_desk.execute(_ROLES, {"id": user.user_id}).all()
        assert [r.code for r in roles] == [role]
    account = front_desk.execute(text("SELECT * FROM admin.lookup_portal_account(:k)"),
                                 {"k": demo.DEMO_PATIENT_SUBJECT}).one()
    assert (account.tenant_id, account.patient_id, account.status) == (
        CLINIC_A, sid(demo.PATIENT, demo.DEMO_PORTAL_PATIENT), "active")
    for _n, patient, _username, subject in demo.PORTAL_USERS:   # active, no invitation
        account = front_desk.execute(text("SELECT * FROM admin.lookup_portal_account(:k)"),
                                     {"k": subject}).one()
        assert (account.tenant_id, account.patient_id, account.status) == (
            CLINIC_A, sid(demo.PATIENT, patient), "active")
    assert front_desk.execute(text("SELECT count(*) FROM admin.portal_invitation")
                              ).scalar_one() == 0


def test_online_booking_takes_a_follow_up_with_a_days_notice(migrator_engine: Engine,
                                                             front_desk: Session) -> None:
    _seed(migrator_engine)
    setting = front_desk.execute(text(
        "SELECT is_enabled, min_notice_minutes, booking_window_days, cancel_cutoff_hours, "
        "reschedule_cutoff_hours FROM admin.online_booking_setting")).one()
    assert tuple(setting) == (True, 24 * 60, 60, 24, 24)
    bookable = front_desk.execute(text(
        "SELECT b.facility_id, t.code FROM admin.online_bookable_type b "
        "JOIN admin.appointment_type t ON t.id = b.appointment_type_id ORDER BY t.code")).all()
    assert [tuple(r) for r in bookable] == [(FACILITY_A, "FU"), (FACILITY_A, "NEW"),
                                            (FACILITY_A, "TELE-FU")]


def test_a_shown_patient_has_every_registration_field(migrator_engine: Engine,
                                                      front_desk: Session) -> None:
    """What the registration and insurance screens show (the rest is history.py's)."""
    _seed(migrator_engine)
    for p in demo.SHOWN_PATIENTS:
        pid = sid(demo.PATIENT, p.n)
        row = front_desk.execute(text(
            "SELECT p.marital_status_code, p.ext_race_text, p.ext_ethnicity_text, "
            "p.ext_occupation_text, p.ext_industry_text, "
            "(SELECT count(*) FROM clinical.contact_point c WHERE c.patient_id = p.id) AS tel, "
            "(SELECT count(*) FROM clinical.patient_race_ethnicity r "
            " WHERE r.patient_id = p.id) AS omb, "
            "(SELECT count(*) FROM admin.employer e WHERE e.patient_id = p.id "
            " AND e.phone IS NOT NULL) AS employer, "
            "(SELECT count(*) FROM clinical.patient_general_practitioner g "
            " WHERE g.patient_id = p.id) AS pcp "
            "FROM clinical.patient p WHERE p.id = :p"), {"p": pid}).one()
        assert all(v for v in row[:5]) and tuple(row[5:]) == (2, 2, 1, 1), p.family
        cover = front_desk.execute(text(
            "SELECT c.subscriber_id, "
            "(SELECT k.value FROM clinical.coverage_class k WHERE k.coverage_id = c.id "
            " AND k.type = 'plan') AS plan, "
            "(SELECT m.value_money_value FROM clinical.coverage_cost_to_beneficiary m "
            " WHERE m.coverage_id = c.id) AS copay "
            "FROM clinical.coverage c WHERE c.beneficiary_patient_id = :p"), {"p": pid}).one()
        assert cover.subscriber_id and cover.plan and cover.copay is not None, p.family


def test_searching_a_named_patients_full_name_finds_only_them(
        migrator_engine: Engine, front_desk: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Patient search as the front desk types a name (the patients module's query, D117: every
    word starts one of the patient's names): each named patient's full name finds that patient
    and no other seeded one, among all 512 (patients other tests register don't count)."""
    from app.modules.patients.repository import _SEARCH

    monkeypatch.setattr(demo, "POPULATION_SIZE", 500)
    _seed(migrator_engine)
    seeded = {sid(demo.PATIENT, p.n) for p in demo.PATIENTS + demo.population()}
    for p in demo.PATIENTS:
        found = front_desk.execute(_SEARCH, {
            "include_inactive": False, "birth_date": None, "family": None, "given": None,
            "phone": None, "mrn": None, "dl": None, "member_id": None, "limit": 1000,
            "offset": 0, "words": f"{p.given} {p.family}".lower().split()}).scalars()
        assert [i for i in found if i in seeded] == [sid(demo.PATIENT, p.n)], p.family


# ============================================================== the shown patients, no database
ON_THE_DEMO_DAY = dt.date(2026, 11, 20)  # ages are the demo's, whatever day the seed books


def _age(born: dt.date) -> int:
    d = ON_THE_DEMO_DAY
    return d.year - born.year - ((d.month, d.day) < (born.month, born.day))


def test_the_shown_patients_are_vimals_list() -> None:
    """Names, ages on the demo day, history and the restricted chart (Vimal, 11 Nov)."""
    from app.db.seed import history

    shown = {f"{p.given} {p.family}": (_age(p.birth_date), p.history, p.restricted)
             for p in demo.SHOWN_PATIENTS}
    assert shown == {
        "Robert Miller": (68, True, False), "Linda Thompson": (57, True, False),
        "James Wilson": (45, True, False), "Patricia Davis": (61, True, False),
        "David Nguyen": (39, True, True), "Maria Gonzalez": (72, True, False),
        "Emily Carter": (34, False, False), "Daniel Brooks": (52, False, False),
        "Sofia Ramirez": (41, False, False), "Michael Chen": (63, False, False),
        "Aisha Johnson": (29, False, False)}
    every = [(p.given, p.family, p.birth_date) for p in demo.PATIENTS + demo.population()]
    assert len(every) == len(set(every))        # no two people share a name and birth date
    assert {p.n for p in demo.SHOWN_PATIENTS if p.history} == set(history.HISTORY)
    assert all(p.payer and p.email and p.emergency for p in demo.SHOWN_PATIENTS)


#: The demo accounts' and practitioners' realistic invented names (D112 as amended), each with
#: the sex its first name reads as: the portal patient, the four staff accounts, the providers.
ACCOUNT_NAMES = {"Hannah Price": "female", "Gloria Reyes": "female", "Kevin Tran": "male",
                 "Rachel Bennett": "female", "Laura Mitchell": "female",
                 "Thomas Greene": "male", "Grace Okafor": "female",
                 "Olivia Bradley": "female", "Maya Sullivan": "female"}


def _named_people() -> dict[str, list[str]]:
    """Every full name the seed writes but the 500's, by kind (the 500 must clash with none)."""
    return {
        "patient": [f"{p.given} {p.family}" for p in demo.PATIENTS],
        "emergency contact": [f"{p.emergency.given} {p.emergency.family}"
                              for p in demo.SHOWN_PATIENTS if p.emergency],
        "practitioner": [f"{given} {family}" for _, family, given, *_ in starter.PROVIDERS],
        "staff account": [name for _, _, _, name, _, _ in demo.DEMO_USERS],
        "dev user": [u.display_name for u in DEV_USERS.values()],
    }


def test_no_seeded_name_has_a_digit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Realistic invented names everywhere (D112 as amended, and its extension to the 500): no
    patient, contact, practitioner or account the seed names has a digit, nor any prescriber
    the history names."""
    from app.db.seed import history

    monkeypatch.setattr(demo, "POPULATION_SIZE", 500)    # the full 500, not the fixture's 5
    people = {**_named_people(),
              "population": [f"{p.given} {p.family}" for p in demo.population()]}
    for kind, names in people.items():
        assert not [n for n in names if re.search(r"\d", n)], kind
    assert not [n for n in (history.DR_BENNETT, history.DR_GREENE, history.NP_OKAFOR)
                if re.search(r"\d", n)]


def test_the_accounts_names_match_their_sex_and_no_shown_patients() -> None:
    """The renamed accounts (realistic names; usernames and IDs unchanged): each first name
    matches the person's sex where the seed records one (the portal patient), and no account
    shares a full name with a shown patient or an emergency contact."""
    from app.db.seed import history

    people = _named_people()
    accounts = [people["patient"][0], *people["practitioner"], *people["staff account"]]
    assert set(accounts) == set(ACCOUNT_NAMES)
    portal = next(p for p in demo.PATIENTS if p.n == demo.DEMO_PORTAL_PATIENT)
    assert ACCOUNT_NAMES[f"{portal.given} {portal.family}"] == portal.gender == "female"
    shown = set(people["patient"][1:]) | set(people["emergency contact"])
    assert not set(ACCOUNT_NAMES) & shown
    # Nor a shown patient's or contact's surname, so no account reads as a patient's relative.
    assert not {n.split()[-1] for n in ACCOUNT_NAMES} & {n.split()[-1] for n in shown}
    # demo.app is the NP of its own practitioner, never a dev user's (one user per practitioner).
    app = next(provider for _, u, _, _, _, provider in demo.DEMO_USERS if u == "demo.app")
    assert app is not None and starter.PROVIDERS[app - 1][0] not in DEV_USERS
    assert starter.PROVIDERS[app - 1][1:5] == ("Sullivan", "Maya", None, "NP")
    # The demo doctor is one person in the seed: account, practitioner and the history's notes.
    doctor = next(p for p in starter.PROVIDERS if p[0] == "demo")
    assert (doctor[2], doctor[1], doctor[3], doctor[4]) == ("Rachel", "Bennett", "Dr.", "MD")
    assert next(name for _, u, _, name, _, _ in demo.DEMO_USERS if u == "demo.doctor") == (
        "Rachel Bennett")
    assert history.DR_BENNETT == "Dr. Rachel Bennett (this practice)"
    assert history.DR_GREENE == "Dr. Thomas Greene (this practice)"
    assert history.NP_OKAFOR == "Grace Okafor, NP (this practice)"


def test_each_shown_patient_is_their_own_only_possible_duplicate(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Registration's duplicate check (the patients module's rule) for each named patient
    registered again, with the same name, birth date and phone, against everyone the seed makes:
    exactly one candidate, the patient (Linda's duplicate warning on the demo's registration
    step names only her chart)."""
    from app.modules.patients.matching import Person, possible_duplicates

    def person(p: demo.DemoPatient) -> Person:
        return Person(family=p.family, given=(p.given,), birth_date=p.birth_date,
                      phones=frozenset({p.phone}))

    monkeypatch.setattr(demo, "POPULATION_SIZE", 500)    # the full 500, not the fixture's 5
    pool = {str(p.n): person(p) for p in demo.PATIENTS + demo.population()}
    for p in demo.PATIENTS:
        assert [pid for pid, _ in possible_duplicates(person(p), pool)] == [str(p.n)], p.family


def test_each_history_patients_conditions() -> None:
    from app.db.seed import history

    problems = {n: {c.code.code for c in h.problems} for n, h in history.HISTORY.items()}
    assert problems == {2: {"I10", "E11.9", "E78.5", "Z87.891"}, 3: {"M54.50", "G89.29"},
                        4: {"J45.40", "J30.2"}, 5: {"C50.912", "Z92.3", "Z79.811"},
                        6: {"G43.009"}, 7: {"J44.9", "M17.0", "Z87.891"}}
    for n, h in history.HISTORY.items():     # Robert Miller: three years, from November 2023
        first, visits = ((dt.date(2023, 11, 14), (8, 8)) if n == 2
                         else (dt.date(2025, 11, 11), (3, 4)))
        assert visits[0] <= len(h.visits) <= visits[1] and h.allergies and h.medications
        assert h.family and h.surgeries
        assert len({v.day for v in h.visits}) == len(h.visits)
        assert [v.day for v in h.visits] == sorted(v.day for v in h.visits)
        assert all(first <= v.day < demo.DEMO_DAY for v in h.visits)


def test_the_portal_accounts_have_their_posted_ids() -> None:
    """The Keycloak IDs posted on #85 (UUIDv5 of each patient's first, email-style username)
    stay the same under D147's short sign-in names, Vimal's patient1 to patient4 of 31 Dec."""
    import uuid

    names = {p.n: f"{p.given}.{p.family}".lower() for p in demo.SHOWN_PATIENTS}
    for _n, patient, username, subject in demo.PORTAL_USERS:
        assert demo.POSTED_AS[username] == names[patient]
        assert subject == str(uuid.uuid5(demo.PORTAL_NAMESPACE, demo.POSTED_AS[username]))
    assert [(patient, username) for _, patient, username, _ in demo.PORTAL_USERS] == [
        (3, "patient1"), (4, "patient2"), (7, "patient3")]
    assert demo.DEMO_PORTAL_USERNAME == "patient4"


def test_the_portal_accounts_match_the_realm_script_where_it_has_them() -> None:
    """Drift against Thulasi's realm script (D112): once it creates a portal user, its ID and
    display name must be the seed's. Matched by the fixed account ID, which never changes, not
    by the sign-in name, which D147 shortens; an account with a seeded patient's name but
    another ID fails too. Skips until the script has any of them."""
    script = (Path(__file__).resolve().parents[4] / "infra" / "keycloak"
              / "reset-demo-users.sh").read_text()
    ids = dict(re.findall(r"^(\w+)_ID=([0-9a-f-]{36})$", script, re.MULTILINE))
    names = {ids.get(m[0]): f"{m[2]} {m[3]}" for m in re.findall(
        r'user "\$(\w+)_ID" (\S+) \S+ (\w+) (\w+)\)', script)}
    shown = {p.n: f"{p.given} {p.family}" for p in demo.SHOWN_PATIENTS}
    found = 0
    for _n, patient, _username, subject in demo.PORTAL_USERS:
        if subject in names:
            assert names[subject] == shown[patient], subject
            found += 1
        assert all(i == subject for i, name in names.items() if name == shown[patient]), (
            shown[patient])
    if not found:
        pytest.skip("the realm script has none of the seeded portal users yet")


def test_the_charts_and_the_patient_accounts_share_one_email_domain() -> None:
    """Vimal on #85 (2 Jan): a patient's chart and sign-in account keep the same email, so the
    seed's domain and the realm script's are one; it never says "test" or "example" (D146)."""
    script = (Path(__file__).resolve().parents[4] / "infra" / "keycloak"
              / "reset-demo-users.sh").read_text()
    [domain] = re.findall(r"^PATIENT_EMAIL_DOMAIN=(\S+)$", script, re.MULTILINE)
    assert domain == starter.EMAIL_DOMAIN == "patients.shri-ai.org"
    assert not re.search(r"(?i)test|example", starter.EMAIL_DOMAIN)


def test_the_seed_uses_the_keycloak_accounts_ids_and_names() -> None:
    """D112: Keycloak's names (#152's reset script) are the source of truth, so a person has
    one name on every screen and in sign-in. No database needed."""
    script = (Path(__file__).resolve().parents[4] / "infra" / "keycloak"
              / "reset-demo-users.sh").read_text()
    ids = dict(re.findall(r"^(\w+)_ID=([0-9a-f-]{36})$", script, re.MULTILINE))
    pattern = r'user "\$(\w+)_ID" (\S+) \S+ (\w+) (\w+)\)'
    accounts = {m[1]: (ids[m[0]], f"{m[2]} {m[3]}") for m in re.findall(pattern, script)}
    staff = {username: (subject, name)
             for _, username, subject, name, _, _ in demo.DEMO_USERS}
    # The staff realm's users are the script's `import shri-staff` block, whatever their
    # usernames look like: D147 gives patients short sign-in names without an "@" too.
    part = script[script.index("import shri-staff"):script.index("import shri-patients")]
    assert staff == {m[1]: (ids[m[0]], f"{m[2]} {m[3]}") for m in re.findall(pattern, part)}
    subject, name = next(a for a in accounts.values() if a[0] == demo.DEMO_PATIENT_SUBJECT)
    patient = next(p for p in demo.PATIENTS if p.n == demo.DEMO_PORTAL_PATIENT)
    assert f"{patient.given} {patient.family}" == name
    provider = next(p for p in starter.PROVIDERS if p[0] == "demo")
    assert f"{provider[2]} {provider[1]}" == accounts["demo.doctor"][1]


# ======================================================================= the clinic-hours schedule
ZONES = ("America/Los_Angeles", "America/New_York")
DAILY_IDS = [sid(demo.DAILY_RULE, (i * 10 + j) * 10 + d)
             for i in range(1, len(starter.PROVIDERS) + 1) for j in (1, 2)
             for d in range(1, len(demo.DAYS_OF_WEEK) + 1)]


def _daily_rules(admin_engine: Engine, zone: str) -> list[Any]:
    """The facility's demo clinic-hours rules, as the scheduling module reads availability."""
    from app.modules.scheduling.reference import AvailabilityRule, since_midnight

    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT r.schedule_id, s.id AS provider_ref, r.day_of_week, r.start_time, "
            "r.end_time, r.slot_minutes, r.location_id, r.effective_from, r.effective_to "
            "FROM admin.schedule_availability_rule r "
            "JOIN clinical.schedule s ON s.id = r.schedule_id "
            "JOIN admin.facility f ON f.id = s.ext_facility_id "
            "WHERE f.timezone = :z AND r.id = ANY(:ids)"),
            {"z": zone, "ids": DAILY_IDS}).all()
    return [AvailabilityRule(r.schedule_id, r.provider_ref, str(r.day_of_week),
                             since_midnight(r.start_time), since_midnight(r.end_time),
                             r.slot_minutes, r.location_id, r.effective_from, r.effective_to,
                             frozenset()) for r in rows]


def _free(admin_engine: Engine, zone: str, day: dt.date, now: dt.datetime) -> list[Any]:
    from app.modules.scheduling.slots import free_slots

    return free_slots(_daily_rules(admin_engine, zone), [], [], day, zone, None, None,
                      not_before=now)


def test_every_provider_has_clinic_hours_every_day_with_no_end_date(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    _seed(migrator_engine)
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT r.day_of_week, r.start_time, r.end_time, r.effective_from, r.effective_to "
            "FROM admin.schedule_availability_rule r WHERE r.id = ANY(:ids)"),
            {"ids": DAILY_IDS}).all()
    assert len(rows) == len(starter.PROVIDERS) * 2 * 7       # each provider, facility and day
    assert {(r.start_time, r.end_time, r.effective_from, r.effective_to) for r in rows} == {
        (dt.time(0, 0), dt.time(23, 59), starter.EFFECTIVE_FROM, None)}
    for zone in ZONES:                                       # weekends included
        assert {r.day_of_week for r in _daily_rules(admin_engine, zone)} == set(demo.DAYS_OF_WEEK)


@pytest.mark.parametrize("now", [
    dt.datetime(2026, 11, 20, 18, 0, tzinfo=dt.UTC),          # the demo day, midday
    dt.datetime(2026, 11, 20, 7, 59, 30, tzinfo=dt.UTC),      # 23:59:30 in San Jose
    dt.datetime(2026, 11, 20, 8, 0, 30, tzinfo=dt.UTC),       # 00:00:30 in San Jose
    dt.datetime(2026, 11, 20, 4, 59, 30, tzinfo=dt.UTC),      # 23:59:30 in New York
    dt.datetime(2026, 11, 20, 5, 0, 30, tzinfo=dt.UTC),       # 00:00:30 in New York
])
def test_a_revisit_14_days_out_has_free_times_all_day(
        migrator_engine: Engine, admin_engine: Engine, now: dt.datetime) -> None:
    _seed(migrator_engine)
    for zone in ZONES:
        today = now.astimezone(ZoneInfo(zone)).date()
        later = _free(admin_engine, zone, today + dt.timedelta(days=14), now)
        assert {s.provider_id for s in later} == {r.provider_id for r in
                                                  _daily_rules(admin_engine, zone)}
        assert len(later) >= 71 * len(starter.PROVIDERS)     # 00:00 to 23:20, every 20 min
        local = {s.start.astimezone(ZoneInfo(zone)).time() for s in later}
        assert min(local) == dt.time(0, 0) and max(local) == dt.time(23, 20)


def test_the_first_free_time_today_is_the_next_slot_weekends_too_and_none_after_23_20(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    """Open 24 hours (Vimal on #85, 17 Nov): at 05:00 in San Jose the first free time is the
    next 20-minute slot there; after 23:20 nothing is left today."""
    _seed(migrator_engine)
    sj = "America/Los_Angeles"
    now = dt.datetime(2026, 11, 20, 13, 0, tzinfo=dt.UTC)      # Friday, 05:00 in San Jose
    first = min(s.start for s in _free(admin_engine, sj, dt.date(2026, 11, 20), now))
    assert now <= first < now + dt.timedelta(minutes=20)
    late = dt.datetime(2026, 11, 21, 7, 50, tzinfo=dt.UTC)     # Friday, 23:50 in San Jose
    assert _free(admin_engine, sj, dt.date(2026, 11, 20), late) == []
    for weekend in (dt.date(2026, 11, 14), dt.date(2026, 11, 15)):    # Vimal's #347 review
        saturday_5am = dt.datetime.combine(weekend, dt.time(5), ZoneInfo(sj))
        free = _free(admin_engine, sj, weekend, saturday_5am)
        assert saturday_5am <= min(s.start for s in free) < saturday_5am + \
            dt.timedelta(minutes=20)


@pytest.mark.parametrize(("now", "day"), [
    (dt.datetime(2027, 2, 28, 18, 0, tzinfo=dt.UTC), dt.date(2027, 3, 14)),   # spring forward
    (dt.datetime(2026, 10, 18, 18, 0, tzinfo=dt.UTC), dt.date(2026, 11, 1)),  # fall back
])
def test_a_daylight_saving_day_keeps_clinic_hours_local(
        migrator_engine: Engine, admin_engine: Engine, now: dt.datetime, day: dt.date) -> None:
    """The rules are local times, so the day of a change (a Sunday) still runs 00:00 to 23:20
    there, although its last slot's UTC time moved by an hour from the week before."""
    _seed(migrator_engine)
    for zone in ZONES:
        free = _free(admin_engine, zone, day, now)
        local = [s.start.astimezone(ZoneInfo(zone)) for s in free]
        assert min(local).time() == dt.time(0, 0) and max(local).time() == dt.time(23, 20)
        week_before = _free(admin_engine, zone, day - dt.timedelta(days=7), now)
        assert max(s.start for s in free) - max(s.start for s in week_before) != \
            dt.timedelta(days=7)                                # the UTC offset changed


def test_a_database_seeded_before_moves_to_all_day_hours(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The earlier seeds' rows, 08:00 to 17:00 in an 8-day window: a rerun moves the same rows
    to 00:00 to 23:59 with no end date, adds nothing, and a second rerun changes nothing."""
    monkeypatch.setattr("app.db.tests.test_seed.COUNTED", COUNTED)
    _seed(migrator_engine)
    fresh = _snapshot(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.schedule_availability_rule SET start_time = '08:00', "
                       "end_time = '17:00', effective_from = '2026-11-04', "
                       "effective_to = '2026-11-11' WHERE id = ANY(:ids)"), {"ids": DAILY_IDS})
    _seed(migrator_engine)
    moved = _snapshot(admin_engine)
    assert {t: v[0] for t, v in moved.items()} == {t: v[0] for t, v in fresh.items()}  # counts
    with admin_engine.connect() as c:
        assert c.execute(text(
            "SELECT count(*) FROM admin.schedule_availability_rule WHERE id = ANY(:ids) AND "
            "(start_time, end_time) = ('00:00', '23:59') AND effective_to IS NULL"),
            {"ids": DAILY_IDS}).scalar_one() == len(DAILY_IDS)
    _seed(migrator_engine)
    assert _snapshot(admin_engine) == moved


def test_the_starters_office_hours_stay(migrator_engine: Engine, admin_engine: Engine) -> None:
    _seed(migrator_engine)
    ids = [sid(starter.RULE, (i * 10 + j) * 10 + d) for i in range(1, len(starter.PROVIDERS) + 1)
           for j in (1, 2) for d in range(1, len(starter.WEEKDAYS) + 1)]
    with admin_engine.connect() as c:
        hours = c.execute(text(
            "SELECT start_time, end_time, effective_to FROM admin.schedule_availability_rule "
            "WHERE id = ANY(:ids)"), {"ids": ids}).all()
    assert len(hours) == len(ids)
    assert {tuple(h) for h in hours} == {(dt.time(9, 0), dt.time(17, 0), None)}


# ======================================================================= the population
def test_the_500_are_the_same_people_every_run(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()                                  # the full 500, not the fixture's 5
    first, again = demo.population(), demo.population()
    assert first == again and len(first) == demo.POPULATION_SIZE == 500
    numbers = [p.n for p in first]
    assert len(set(numbers)) == 500 and not set(numbers) & {p.n for p in demo.PATIENTS}
    # Letters only, capitalized; at most one hyphen or apostrophe (none in today's lists).
    name = re.compile(r"^[A-Z][A-Za-z]*(?:['-][A-Z][A-Za-z]*)?$")
    assert all(name.match(p.given) and name.match(p.family) for p in first)
    assert all(re.fullmatch(r"\+14085550[12]\d\d", p.phone) for p in first)  # 555-01xx
    assert all(p.visit is None for p in first)         # the demo day is unchanged
    ages = [(dt.date(2026, 11, 20) - p.birth_date).days // 365 for p in first]
    assert min(ages) >= 6 and max(ages) <= 86
    assert {p.payer for p in first} == {1, 2, 3, None} and {p.gender for p in first} == {
        "female", "male"}


#: SHA-256 of every non-name field of the 500 (n, birth date, sex, phone, street, payer, visit)
#: as main made them with the digit names (c694d47b), with the street renamed from "Sample
#: Avenue" to "Brenwick Avenue" (D146, 31 Dec): the stream is drawn the same way, so nothing
#: but the names and that street name may change.
POPULATION_FIELDS = "bee359e497d85f9389b4de79271322241d4be07c25cc7986e49790797c09e28b"


def test_the_500_keep_every_field_but_their_names(monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib

    monkeypatch.undo()                                  # the full 500, not the fixture's 5
    rows = "\n".join(f"{p.n}|{p.birth_date.isoformat()}|{p.gender}|{p.phone}|{p.street}|"
                     f"{p.payer}|{p.visit}" for p in demo.population())
    assert hashlib.sha256(rows.encode()).hexdigest() == POPULATION_FIELDS


def test_the_500s_names_are_their_generated_names_without_the_digits(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """D112 as amended (Vimal, #85 7368264912 (a)): a background patient's name is the name it
    was generated with, digits stripped ("Avery401 Brightwater118" is "Avery Brightwater"),
    unless that name repeats or the rules refuse it; then the next one from the same invented
    pools. Replaying the random stream gives each patient's stems."""
    import random

    from app.db.seed import names

    monkeypatch.undo()                                  # the full 500, not the fixture's 5
    rng = random.Random(20261120)  # noqa: S311 (replays the seed, not a secret)
    stripped = {}
    for n in range(demo.POPULATION_FIRST, demo.POPULATION_FIRST + demo.POPULATION_SIZE):
        rng.choice(("female", "male"))
        rng.randrange(80 * 365)
        given = names.STEM_GIVEN[rng.randrange(len(names.STEM_GIVEN))]
        rng.randrange(100, 1000)
        family = names.STEM_FAMILY[rng.randrange(len(names.STEM_FAMILY))]
        rng.randrange(10, 1000)
        rng.randrange(100, 200), rng.randrange(1, 999), rng.choice((1, 2, 3, None))
        stripped[n] = (given, family)
    first = demo.population()
    kept = [p for p in first if (p.given, p.family) == stripped[p.n]]
    # 500 patients over 400 stem pairs: about 270 keep their own name, the rest repeat a pair.
    assert len(kept) >= 250
    for p in first:
        assert p.given in names.POOL_GIVEN and p.family in names.POOL_FAMILY, p.n


def test_the_500s_names_are_unique_in_the_clinic_and_follow_the_rules(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """No two patients in the clinic share a full name (the 500 among themselves and with every
    named patient); none has the full name of anyone else the seed names (contacts, providers,
    staff, dev users, so a named person added later is covered); no famous or placeholder name,
    and no team or audience first name as either part."""
    from app.db.seed import names

    monkeypatch.undo()                                  # the full 500, not the fixture's 5
    first = demo.population()
    full = [names.normalize(p.given) + names.normalize(p.family) for p in first]
    named = [names.normalize(p.given) + names.normalize(p.family) for p in demo.PATIENTS]
    assert len(set(full)) == len(full) and not set(full) & set(named)
    others = {names.normalize(n) for kind in _named_people().values() for n in kind}
    assert not set(full) & others
    assert not {f"{p.given} {p.family}".lower() for p in first} & names.FAMOUS
    team = {"vimal", "thulasi", "minalini", "sena", "anand", "rajesh"}
    assert names.TEAM == team
    assert not {part.lower() for p in first for part in (p.given, p.family)} & team
    assert all(p.given.lower() != p.family.lower() for p in first)


def test_no_background_patient_has_a_shown_persons_surname(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The 500 never take the surname of anyone the demo shows by name (names.RESERVED_SURNAMES,
    one documented constant): the demo staff and providers, the 11 shown patients and demo pack
    2's history-search patients (#517). Every seeded named person's surname is in the list, so
    a new one can't be forgotten."""
    from app.db.seed import names

    monkeypatch.undo()                                  # the full 500, not the fixture's 5
    assert {"Bennett", "Reyes", "Tran", "Mitchell", "Price", "Greene", "Okafor", "Bradley",
            "Sullivan"} | {
        "Foster", "Ortiz", "Hughes", "Wallace", "Russell", "Coleman", "Simmons"} | {
        "Miller", "Thompson", "Wilson", "Davis", "Nguyen", "Gonzalez", "Carter", "Brooks",
        "Ramirez", "Chen", "Johnson"} | {
        "Whitaker", "Haskins", "Harrington"} | {
        "Delaney", "Ashworth", "Lindqvist", "Kowalski", "Adeyemi", "Marchetti", "Hadley",
        "Barrett", "Ferrante"} | {
        "Vandermeer", "Rosenthal", "Hendricks", "Salcedo"} | {
        "Hartigan", "Pomeroy", "Brannigan", "Deshpande"} == names.RESERVED_SURNAMES
    from app.db.seed import bleeds, breast_stroke, cohort, lung, stroke

    named = {p.family for p in (*demo.PATIENTS, *cohort.PATIENTS, *stroke.PATIENTS,
                                *bleeds.PATIENTS, *breast_stroke.PATIENTS, *lung.PATIENTS)} | {
        family for _, family, *_ in starter.PROVIDERS} | {
        name.split()[-1] for _, _, _, name, _, _ in demo.DEMO_USERS}
    assert named <= names.RESERVED_SURNAMES
    assert not set(names.POOL_FAMILY) & names.RESERVED_SURNAMES
    assert not {p.family for p in demo.population()} & names.RESERVED_SURNAMES


def test_a_name_depends_only_on_the_patients_number_and_stems() -> None:
    """A SHA-256 of n, never Python's per-process hash(): the same candidates on every run.
    Attempt 0 is the stripped generated name; the rules refuse confusing or repeated names."""
    from app.db.seed import names

    assert names.candidate(1234, 0, 1, 0) == ("Avery", "Brightwater")
    assert names.candidate(1234, 0, 1, 1) == names.candidate(1234, 0, 1, 1)
    assert names.candidate(1234, 0, 1, 1) != names.candidate(1234, 0, 1, 2)
    rules = names.Rules(named=[("Linda", "Thompson"), ("Daniel", "Brooks")], reserved=[])
    assert not rules.allows("Linda", "Thomson")               # registration's possible duplicate
    assert not rules.allows("Danielle", "Brooks")             # searching "Daniel Brooks" finds it
    assert not rules.allows("Michael", "Jordan")              # famous
    assert not rules.allows("Jordan", "Jordan")
    assert not rules.allows("Avery", "Price")                 # a reserved surname
    assert rules.allows("Avery", "Brightwater")
    assert rules.take(1001, 0, 1) == ("Avery", "Brightwater")
    assert not rules.allows("Avery", "Brightwater")           # taken: unique in the clinic
    assert rules.take(1002, 0, 1) != ("Avery", "Brightwater")


def test_eligibility_has_one_connection_to_send_through(
        migrator_engine: Engine, front_desk: Session, app_engine: Engine) -> None:
    """Eligibility's 270 goes through the outbox to partner clearinghouse (demo step 3): one
    active connection, the simulated payer, or the check is 503."""
    _seed(migrator_engine)
    payer = ("SELECT adapter, environment, name FROM admin.integration_endpoint "
             "WHERE kind = 'clearinghouse' AND is_active")
    assert [tuple(r) for r in front_desk.execute(text(payer))] == [
        ("simulated-clearinghouse", "test", "Eligibility clearinghouse")]
    db = open_session(app_engine, CLINIC_B)
    try:
        assert list(db.execute(text(payer))) == []      # the other clinic has none of its own
    finally:
        conn = db.bind
        db.close()
        conn.close()  # type: ignore[union-attr]


def test_no_two_seed_kinds_share_a_number() -> None:
    """sid(kind, n) puts the kind in the ID, so two kinds on one number would give two rows
    the same ID (db/CLAUDE.md, "The demo seed's fixed IDs"). 21 is the one known overlap
    (starter USER_ROLE, demo PHARMACY), kept because renumbering would change live IDs."""
    import ast

    used: dict[int, list[str]] = {}
    from app.db.seed import (
        cases,
        cohort,
        messages,
        pre_registration,
        results,
        telehealth,
        visit_today,
    )

    for module in (starter, demo, results, cohort, messages, cases, visit_today, telehealth):
        source = Path(module.__file__ or "").read_text()
        for node in ast.parse(source).body:
            if (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple)
                    and isinstance(node.value, ast.Call)
                    and getattr(node.value.func, "id", "") == "range"):
                numbers = range(*(a.value for a in node.value.args  # type: ignore[attr-defined]
                                  ))
                for name, number in zip(node.targets[0].elts, numbers, strict=True):
                    used.setdefault(number, []).append(name.id)  # type: ignore[attr-defined]
    shared = {n: names for n, names in used.items() if len(names) > 1}
    assert shared == {21: ["USER_ROLE", "PHARMACY"]}
    assert demo.AI_FEATURE not in used                       # a single number, not a range
    assert pre_registration.PRE_REGISTRATION_KEY not in used  # a single number too
    assert pre_registration.RETENTION_SETTING not in used  # and this one


def test_the_demo_day_is_the_reset_day_in_san_jose_unless_set(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Vimal's run check on #85: rehearsals before the 20th see the demo patients that day. The
    day turns at midnight in San Jose (08:00 UTC in November, 13:30 IST), never at UTC's."""
    monkeypatch.delenv("SHRI_DEMO_DAY", raising=False)
    before = dt.datetime(2026, 11, 13, 7, 59, 59, tzinfo=dt.UTC)       # 23:59:59 in San Jose
    after = dt.datetime(2026, 11, 13, 8, 0, 0, tzinfo=dt.UTC)          # 00:00:00 there
    assert demo._demo_day(before) == dt.date(2026, 11, 12)
    assert demo._demo_day(after) == dt.date(2026, 11, 13)
    # The next daylight-saving change, Sunday 14 March 2027: that midnight is still PST (08:00
    # UTC), the next one PDT (07:00 UTC).
    assert demo._demo_day(dt.datetime(2027, 3, 14, 7, 59, 59, tzinfo=dt.UTC)) == \
        dt.date(2027, 3, 13)
    assert demo._demo_day(dt.datetime(2027, 3, 14, 8, 0, tzinfo=dt.UTC)) == dt.date(2027, 3, 14)
    assert demo._demo_day(dt.datetime(2027, 3, 15, 6, 59, 59, tzinfo=dt.UTC)) == \
        dt.date(2027, 3, 14)
    assert demo._demo_day(dt.datetime(2027, 3, 15, 7, 0, tzinfo=dt.UTC)) == dt.date(2027, 3, 15)
    monkeypatch.setenv("SHRI_DEMO_DAY", " 2026-11-20 ")
    assert demo._demo_day(before) == dt.date(2026, 11, 20)              # the setting wins
    monkeypatch.setenv("SHRI_DEMO_DAY", " ")
    assert demo._demo_day(after) == dt.date(2026, 11, 13)               # blank: the default


@pytest.mark.parametrize("value", ["20 Nov", "2026-11-31", "20261120", "2026-11-20T00:00",
                                   "2026-W47-5"])
def test_an_invalid_demo_day_is_refused_with_the_format(
        monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("SHRI_DEMO_DAY", value)
    with pytest.raises(ValueError, match=r"SHRI_DEMO_DAY must be a date as YYYY-MM-DD"):
        demo._demo_day()


def test_the_demo_clinic_has_every_ai_feature_on(migrator_engine: Engine,
                                                admin_engine: Engine) -> None:
    """A feature without a row is off (modules/ai), so a reset without these leaves the AI off.
    Every feature the demo shows is on (Vimal's D130 ask); the per-role ones (D125) store the
    clinical roles. A second run changes nothing."""
    _seed(migrator_engine)
    _seed(migrator_engine)
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT feature, is_enabled, roles FROM admin.ai_feature_setting "
                              "WHERE tenant_id = :t ORDER BY feature"), {"t": CLINIC_A}).all()
    clinical = ["MD", "APP", "RN", "MA"]
    assert [tuple(r) for r in rows] == [
        ("ambient-documentation", True, []), ("assistant", True, clinical),
        ("chart-summary", True, []), ("history-search", True, clinical),
        ("medication-assistance", True, []), ("order-suggestion", True, [])]


def test_the_demo_clinic_can_queue_email(migrator_engine: Engine, front_desk: Session,
                                        admin_engine: Engine) -> None:
    """The outbox's lookup (app.integration.api): one active notification connection, or
    enqueue() is 503 (Thulasi on #85). Only the demo clinic has it."""
    _seed(migrator_engine)
    rows = front_desk.execute(text(
        "SELECT tenant_id, adapter, environment, baa_on_file FROM admin.integration_endpoint "
        "WHERE kind = 'notification' AND is_active")).all()
    assert [tuple(r) for r in rows] == [(CLINIC_A, "email", "test", False)]
    with admin_engine.connect() as c:                   # every clinic: the demo clinic's only
        assert c.execute(text("SELECT count(*) FROM admin.integration_endpoint "
                              "WHERE kind = 'notification'")).scalar_one() == 1


def test_a_history_patient_was_registered_before_the_first_visit(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    from app.db.seed.history import HISTORY

    _seed(migrator_engine)
    with admin_engine.connect() as c:
        found = c.execute(text("SELECT id, created_at FROM clinical.patient WHERE tenant_id = :t"),
                          {"t": CLINIC_A}).all()
    created: dict[Any, dt.datetime] = {r.id: r.created_at for r in found}
    for n, h in HISTORY.items():
        assert created[sid(demo.PATIENT, n)] == h.visits[0].start - dt.timedelta(days=7)
    others = [p for p in demo.PATIENTS if not p.history]
    assert all(created[sid(demo.PATIENT, p.n)].date() >= dt.date(2026, 11, 1) for p in others)


# ================================================== an additive run (`deploy.sh up`) and a reset
def _ai(admin_engine: Engine) -> dict[str, bool]:
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT feature, is_enabled FROM admin.ai_feature_setting "
                              "WHERE tenant_id = :t"), {"t": CLINIC_A}).all()
    return {r.feature: r.is_enabled for r in rows}


def test_an_additive_run_restores_a_missing_ai_row_on_and_keeps_a_deliberate_off(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    """D118: a switch-off in the AI settings persists until switched back on or the next reset;
    `up`'s seed only fills a missing row, as ON."""
    _seed(migrator_engine)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.ai_feature_setting SET is_enabled = false, reason = :r "
                       "WHERE tenant_id = :t AND feature = 'ambient-documentation'"),
                  {"r": "Switched off for a rehearsal (synthetic)", "t": CLINIC_A})
        c.execute(text("DELETE FROM admin.ai_feature_setting WHERE tenant_id = :t "
                       "AND feature = 'chart-summary'"), {"t": CLINIC_A})
    try:
        _seed(migrator_engine)
        assert _ai(admin_engine) == {f: f != "ambient-documentation" for f in demo.AI_FEATURES_ON}
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE admin.ai_feature_setting SET is_enabled = true, reason = NULL "
                           "WHERE tenant_id = :t"), {"t": CLINIC_A})


def test_an_additive_run_keeps_a_feature_the_admin_saved(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    """A feature saved from the AI settings has a row of its own (a new ID, one per clinic and
    feature): `up`'s seed leaves it as it is and never adds a second one."""
    _seed(migrator_engine)
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM admin.ai_feature_setting WHERE tenant_id = :t "
                       "AND feature = 'history-search'"), {"t": CLINIC_A})
        c.execute(text("INSERT INTO admin.ai_feature_setting (id, tenant_id, feature, is_enabled, "
                       "reason, roles) VALUES (gen_random_uuid(), :t, 'history-search', false, "
                       ":r, ARRAY['MD']::varchar[])"),
                  {"t": CLINIC_A, "r": "Switched off for a rehearsal (synthetic)"})
    try:
        _seed(migrator_engine)
        with admin_engine.connect() as c:
            rows = c.execute(text("SELECT is_enabled, roles FROM admin.ai_feature_setting "
                                  "WHERE tenant_id = :t AND feature = 'history-search'"),
                             {"t": CLINIC_A}).all()
        assert [tuple(r) for r in rows] == [(False, ["MD"])]
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM admin.ai_feature_setting WHERE tenant_id = :t "
                           "AND feature = 'history-search'"), {"t": CLINIC_A})
        _seed(migrator_engine)


def test_an_additive_run_leaves_live_work_alone(migrator_engine: Engine, admin_engine: Engine,
                                                app_engine: Engine) -> None:
    """A patient registered live keeps the next MRN, a visit booked live stays, and the seed
    adds no second copy of anything (no AI request or suggestion either: it writes none)."""
    _seed(migrator_engine)
    db = open_session(app_engine, CLINIC_A, DEV_USERS["fd"].id)
    try:
        mrn = db.execute(text("SELECT system, value FROM admin.next_mrn()")).one()
        live = M["patient"](gender="female", birth_date=dt.date(1990, 1, 2))
        live.identifier = [M["identifier"](system=mrn.system, value=mrn.value, use="usual",
                                           type_system=systems.V2_0203, type_code="MR")]
        live.name = [M["human_name"](family="Liveregistered77", given=["Avery402"],
                                     use="official")]
        db.add(live)
        db.flush()
        start = dt.datetime.combine(demo.DEMO_DAY, dt.time(15, 0), demo.CLINIC_ZONE)
        booked = M["appointment"](status="booked", subject_patient_id=live.id, start=start,
                                  end=start + dt.timedelta(minutes=20), minutes_duration=20,
                                  ext_facility_id=FACILITY_A)
        db.add(booked)
        db.commit()
        live_id, booked_id, live_mrn = live.id, booked.id, mrn.value
    finally:
        conn = db.bind
        db.close()
        conn.close()  # type: ignore[union-attr]

    def counts() -> tuple[int, ...]:
        with admin_engine.connect() as c:
            return tuple(c.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id = :t"),
                                   {"t": CLINIC_A}).scalar_one()
                         for t in ("clinical.patient", "clinical.appointment",
                                   "clinical.identifier", "admin.ai_request",
                                   "admin.ai_suggestion", "admin.ai_feature_setting"))
    before = counts()
    _seed(migrator_engine)
    assert counts() == before
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT status FROM clinical.appointment WHERE id = :a"),
                         {"a": booked_id}).scalar_one() == "booked"
        assert c.execute(text("SELECT value FROM clinical.identifier WHERE patient_id = :p"),
                         {"p": live_id}).scalar_one() == live_mrn
        taken = c.execute(text("SELECT value FROM clinical.identifier i JOIN clinical.patient p "
                               "ON p.id = i.patient_id WHERE p.tenant_id = :t AND i.type_code = "
                               "'MR' GROUP BY value HAVING count(*) > 1"),
                          {"t": CLINIC_A}).all()
    assert taken == []                                       # no MRN given twice


def test_the_reset_check_passes_on_the_demo_data_and_names_what_is_wrong(
        migrator_engine: Engine) -> None:
    """reset.verify (the reset's last step): nothing to report on a fresh seed; an AI feature
    switched off, a lost portal account and too few visits each give their own phrase (Linda's
    message threads: test_seed_messages)."""
    from app.db.seed import messages, reset

    _seed(migrator_engine)
    messages.run(migrator_engine)
    with Session(migrator_engine) as db, db.begin():
        db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))  # as the seed
        found = reset.summary(db)
        assert reset.verify(db, found) == []
        db.execute(text("UPDATE admin.ai_feature_setting SET is_enabled = false, reason = 'x' "
                        "WHERE feature = 'chart-summary'"))
        db.execute(text("UPDATE admin.portal_account SET status = 'disabled', "
                        "disabled_at = now(), disabled_reason = 'x' WHERE keycloak_user_id = :s"),
                   {"s": demo.PORTAL_USERS[0][3]})
        db.execute(text("UPDATE clinical.appointment SET status = 'cancelled', "
                        "ext_cancelled_at = now() WHERE status = 'booked' "
                        "AND (start AT TIME ZONE 'America/Los_Angeles')::date = :d"),
                   {"d": demo.DEMO_DAY})                      # every visit that day
        problems = reset.verify(db, found)
        db.rollback()
    assert problems == [
        "AI feature not on: chart-summary",
        f"0 visits booked on the demo day {demo.DEMO_DAY}, expected at least 6",
        f"portal account missing or on another chart: {demo.PORTAL_USERS[0][3]}"]


# ================================================== today's visits: just after the reset
LENGTHS = [20, 40, 20, 40, 20, 20, 20]       # visits of mixed lengths, back to back


@pytest.mark.parametrize(("at", "first", "last"), [
    (dt.time(0, 10), dt.time(7, 30), dt.time(10, 10)),    # a reset after midnight: at opening
    (dt.time(0, 1), dt.time(7, 30), dt.time(10, 10)),
    (dt.time(6, 12), dt.time(7, 30), dt.time(10, 10)),    # still before opening
    (dt.time(7, 25), dt.time(7, 35), dt.time(10, 15)),    # + 10 passes opening: the next mark
    (dt.time(10, 0), dt.time(10, 10), dt.time(12, 50)),   # a morning reset: + 10
    (dt.time(12, 15), dt.time(12, 25), dt.time(15, 5)),   # exactly on a mark: + 10 is a mark
    (dt.time(23, 50), dt.time(20, 55), dt.time(23, 35)),  # late: moved earlier, same day
])
def test_todays_visits_start_after_the_reset_and_opening_and_stay_on_its_day(
        at: dt.time, first: dt.time, last: dt.time) -> None:
    day = dt.date(2026, 11, 17)
    now = dt.datetime.combine(day, at, SJ)
    starts = demo.visit_starts(now, SJ, LENGTHS)
    assert (starts[0].time(), starts[-1].time()) == (first, last)
    assert {s.date() for s in starts} == {day}                 # check-in is same-day only
    assert all(s.minute % 5 == 0 for s in starts)
    assert all(b - a == dt.timedelta(minutes=m)
               for a, b, m in zip(starts[:-1], starts[1:], LENGTHS[:-1], strict=True))
    end = starts[-1] + dt.timedelta(minutes=LENGTHS[-1])
    assert end.time() <= demo.LATEST_END and end.date() == day
    if at < dt.time(20):
        assert starts[0] >= now + demo.FIRST_VISIT_LEAD
        assert starts[0].time() >= demo.DAY_OPENS                 # never before the clinic opens


def test_an_explicit_demo_day_books_from_09_00() -> None:
    now = dt.datetime(2026, 11, 17, 6, 12, tzinfo=SJ)
    starts = demo.visit_starts(now, SJ, LENGTHS, dt.date(2026, 11, 20))
    assert starts[0] == dt.datetime(2026, 11, 20, 9, 0, tzinfo=SJ)
    assert starts[-1] == dt.datetime(2026, 11, 20, 11, 40, tzinfo=SJ)


def test_lorraine_is_first_and_a_rerun_never_moves_a_booked_visit(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    _seed(migrator_engine)
    _seed(migrator_engine, RESET_AT + dt.timedelta(hours=3))    # the additive rerun, later
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT a.subject_patient_id, a.start FROM clinical.appointment a "
            "WHERE a.id = ANY(:ids) ORDER BY a.start"),
            {"ids": [sid(demo.APPOINTMENT, n) for n in demo.VISIT_ORDER]}).all()
    assert [r.subject_patient_id for r in rows] == [sid(demo.PATIENT, n)
                                                    for n in demo.VISIT_ORDER]
    assert rows[0].start == dt.datetime.combine(demo.DEMO_DAY, demo.DAY_OPENS, SJ)  # unmoved


def test_demo_doctor_sees_everyone_on_todays_list_and_no_one_else_is_booked(
        migrator_engine: Engine, admin_engine: Engine) -> None:
    """Rachel Bennett (demo.doctor, provider 3) sees all eight of Vimal's list (#85, 29 Dec);
    the patients taken off it (Hannah Price, David Nguyen, Emily Carter, Daniel Brooks, Sofia
    Ramirez) keep their charts and have no demo-day visit."""
    _seed(migrator_engine)
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT x.actor_practitioner_id, a.subject_patient_id FROM clinical.appointment a "
            "JOIN clinical.appointment_participant x ON x.appointment_id = a.id "
            "WHERE a.id = ANY(:ids) AND x.actor_practitioner_id IS NOT NULL"),
            {"ids": [sid(demo.APPOINTMENT, n) for n in demo.VISIT_ORDER]}).all()
        off = [1, 6, 8, 9, 10]
        kept = c.execute(text("SELECT count(*) FROM clinical.patient WHERE id = ANY(:ps)"),
                         {"ps": [sid(demo.PATIENT, n) for n in off]}).scalar_one()
        booked = c.execute(text("SELECT count(*) FROM clinical.appointment WHERE id = ANY(:a)"),
                           {"a": [sid(demo.APPOINTMENT, n) for n in off]}).scalar_one()
    assert {(r.actor_practitioner_id, r.subject_patient_id) for r in rows} == {
        (starter.sid(starter.PRACTITIONER, 3), sid(demo.PATIENT, n)) for n in demo.VISIT_ORDER}
    assert (kept, booked) == (len(off), 0)
