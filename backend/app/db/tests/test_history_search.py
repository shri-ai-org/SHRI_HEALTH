"""Patient search by history (app.db.history_search, D125, #504) against a live database, as
shri_app through the core's tenant session: each filter, the ICD-10-CM hierarchy, RxNorm
ingredients, lab comparisons, windows and latest-only, age and legal sex (#577), AND, paging
and order, and the scope
(clinic, facility, restricted charts out of the count, entered-in-error never matching, and a
record carrying a sensitivity label matching for the care team only, never PSY, SUD or ETH).
Fixtures are test_fhir_store's. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import Database
from app.core.deps import CurrentUser
from app.db import fhir_store as fs
from app.db import history_search as hs
from app.db.models import MAPPERS, systems
from app.db.tests import builders as b
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant, open_session
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_fhir_store_merges import _merge, _pair
from app.db.tests.test_fhir_store_visits import _facility
from app.db.tests.test_labelled_records import care_team

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

M = MAPPERS
STORE = fs.SqlFhirStore()
C, Med, Lab = hs.ConditionCriterion, hs.MedicationCriterion, hs.LabCriterion
F = hs.HistoryFilter
NOW = dt.datetime(2026, 10, 26, 14, 0, tzinfo=dt.UTC)

#: RxNorm as the loader stores it: metformin (IN 6809), metformin hydrochloride (PIN 235743)
#: and a metformin 500 MG tablet (SCD 861007) whose ingredient is 6809.
METFORMIN_IN, METFORMIN_PIN, METFORMIN_SCD = "6809", "235743", "861007"
LISINOPRIL_SCD = "314076"
ICD = {"E11": "Type 2 diabetes mellitus", "E11.9": "Type 2 diabetes mellitus without "
       "complications", "E11.65": "Type 2 diabetes mellitus with hyperglycemia",
       "I10": "Essential (primary) hypertension"}


def icd(code: str) -> fs.Coded:
    return fs.Coded(system=systems.ICD10CM, code=code, display=ICD.get(code))


def rx(code: str) -> fs.Coded:
    return fs.Coded(system=systems.RXNORM, code=code)


@pytest.fixture(autouse=True)
def _concepts(admin_engine: Engine) -> None:
    """The few code-table rows these tests read, as the loaders store them (real codes, so a
    loaded release agrees)."""
    rows = [(systems.ICD10CM, code, name, None) for code, name in ICD.items()] + [
        (systems.RXNORM, METFORMIN_IN, "metformin", {"tty": "IN"}),
        (systems.RXNORM, METFORMIN_PIN, "metformin hydrochloride",
         {"tty": "PIN", "ingredient": METFORMIN_IN}),
        (systems.RXNORM, METFORMIN_SCD, "metformin hydrochloride 500 MG Oral Tablet",
         {"tty": "SCD", "ingredient": METFORMIN_IN, "precise_ingredient": METFORMIN_PIN})]
    with admin_engine.begin() as c:
        for system, code, name, props in rows:
            concept = c.execute(text(
                "INSERT INTO admin.concept (id, code_system_id, code, display, is_active) "
                "SELECT gen_random_uuid(), s.id, :code, :name, true FROM admin.code_system s "
                "WHERE s.uri = :system ON CONFLICT (code_system_id, code) "
                "DO UPDATE SET is_active = true RETURNING id"),
                {"code": code, "name": name, "system": system}).scalar_one()
            for prop, value in (props or {}).items():
                c.execute(text("INSERT INTO admin.concept_property (id, concept_id, property, "
                               "value) VALUES (gen_random_uuid(), :c, :p, :v) "
                               "ON CONFLICT DO NOTHING"), {"c": concept, "p": prop, "v": value})


def _user(clinic: dict[str, Any], facilities: frozenset[uuid.UUID] | None = None
          ) -> CurrentUser:
    return CurrentUser(id=clinic["user"], organization_id=clinic["tenant"],
                       roles=frozenset({"MD"}),
                       facility_ids=frozenset({clinic["facility"]}) if facilities is None
                       else facilities, display_name="Elena401 Rivera118")


async def _search(database: Database, clinic: dict[str, Any], f: hs.HistoryFilter,
                  **kw: Any) -> hs.HistoryPage:
    async with session(database, clinic) as s:
        return await hs.search_by_history(s, f, user=kw.pop("user", _user(clinic)), **kw)


async def _ids(database: Database, clinic: dict[str, Any], f: hs.HistoryFilter,
               **kw: Any) -> set[uuid.UUID]:
    page = await _search(database, clinic, f, **kw)
    assert page.count == len(page.items), "more than one page: use _search"
    return set(page.patient_ids)


async def _patient(database: Database, clinic: dict[str, Any], family: str = "Nguyen",
                   given: str = "Mai", *, facility: uuid.UUID | None = None,
                   reasons: tuple[str, ...] = ("Annual physical",),
                   at: dt.datetime = NOW, **demographics: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """A patient with one visit (at the clinic's facility unless another is given): the
    patient's and the visit's IDs. ``demographics``: ``birth_date``, ``gender``."""
    patient = await _create(database, clinic, names=(fs.Name(use="official", family=family,
                                                             given=(given,)),), **demographics)
    async with session(database, clinic) as s:
        enc = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient.id, facility_id=facility or clinic["facility"], started_at=at,
            participants=(fs.ParticipantIn(practitioner_id=clinic["practitioner"]),),
            reasons=tuple(fs.Coded(text=r) for r in reasons)))
        await s.commit()
    return patient.id, enc.id


async def _problem(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                   code: str, **kw: Any) -> uuid.UUID:
    async with session(database, clinic) as s:
        w = await STORE.create_problem(s, fs.ProblemIn(patient_id=patient, code=icd(code), **kw))
        await s.commit()
    return w.id


async def _medication(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                      code: str, status: str = "active") -> uuid.UUID:
    async with session(database, clinic) as s:
        w = await STORE.record_medication(s, fs.MedicationIn(
            patient_id=patient, medication=rx(code), dosage_text="1 tablet daily",
            status=status))
        await s.commit()
    return w.id


async def _finish(database: Database, clinic: dict[str, Any], encounter: uuid.UUID) -> None:
    async with session(database, clinic) as s:
        await STORE.set_encounter_status(s, encounter, "in-progress",
                                         at=NOW + dt.timedelta(minutes=10))
        await STORE.set_encounter_status(s, encounter, "finished",
                                         at=NOW + dt.timedelta(minutes=40))
        await s.commit()


def _organization(admin: Engine, clinic: dict[str, Any]) -> uuid.UUID:
    org: uuid.UUID = _rows(admin, "SELECT id FROM clinical.organization WHERE tenant_id = :t "
                           "ORDER BY created_at LIMIT 1", t=clinic["tenant"])[0].id
    return org


async def _lab(database: Database, clinic: dict[str, Any], admin: Engine, patient: uuid.UUID,
               encounter: uuid.UUID, at: dt.datetime, value: str, unit: str = "%",
               code: str = "4548-4") -> uuid.UUID:
    """A final lab report with one result: the result's Observation ID."""
    coded = fs.Coded(system=systems.LOINC, code=code, display="Hemoglobin A1c")
    async with session(database, clinic) as s:
        order = await STORE.record_order(s, fs.OrderIn(
            patient_id=patient, encounter_id=encounter, code=coded, category="laboratory",
            requester_practitioner_id=clinic["practitioner"], signed_at=at))
        report = await STORE.record_report(s, fs.ReportIn(
            patient_id=patient, encounter_id=encounter, order_id=order.id, category="LAB",
            code=coded, effective=at, issued=at + dt.timedelta(hours=4),
            performer_organization_id=_organization(admin, clinic),
            results=(fs.ResultIn(code=coded, value=fs.Measured(Decimal(value), unit)),)))
        await s.commit()
    obs: uuid.UUID = _rows(admin, "SELECT observation_id FROM clinical.diagnostic_report_result "
                           "WHERE diagnostic_report_id = :r", r=report.id)[0].observation_id
    return obs


def _set(admin: Engine, table: str, row_id: uuid.UUID, column: str, value: Any) -> None:
    """Changes one column as the superuser, around the final-record guards (a label or a status
    the test needs arrives with the record in real use)."""
    with admin.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(f"UPDATE clinical.{table} SET {column} = :v "  # noqa: S608 (test names)
                       "WHERE id = :i"), {"v": value, "i": row_id})


def _second_facility(app_engine: Engine, clinic: dict[str, Any]) -> uuid.UUID:
    s = open_session(app_engine, clinic["tenant"])
    try:
        site = M["location"](name="Northside office",
                             physical_type_system=systems.LOCATION_PHYSICAL_TYPE,
                             physical_type_code="si")
        s.add(site)
        s.flush()
        fac = M["facility"](location_id=site.id, code="NORTH", name="Northside office",
                            timezone="America/New_York")
        s.add(fac)
        s.commit()
        facility: uuid.UUID = fac.id
    finally:
        conn = s.bind
        s.close()
        conn.close()  # type: ignore[union-attr]
    return facility


@pytest.fixture
def clinic_b(app_engine: Engine, admin_engine: Engine) -> Iterator[dict[str, Any]]:
    """A second practice, as test_fhir_store's ``clinic``."""
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    ctx = b.practice(s)
    s.add(M["mrn_counter"](prefix="TESTB", system="urn:oid:2.16.840.1.113883.3.0000.8"))
    s.commit()
    yield {"tenant": tenant, "user": ctx["user"].id, "practitioner": ctx["practitioner"].id,
           "facility": ctx["facility"].id}
    conn = s.bind
    s.close()
    conn.close()  # type: ignore[union-attr]


# ====================================================================== each filter
async def test_each_filter_finds_its_patient_and_cites_the_records(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic, reasons=("Chest pain on exertion",))
    other, _ = await _patient(database, clinic, "Okafor", "Ada")
    problem = await _problem(database, clinic, pid, "E11.9")
    med = await _medication(database, clinic, pid, METFORMIN_SCD)
    a1c = await _lab(database, clinic, admin_engine, pid, enc, NOW + dt.timedelta(minutes=5),
                     "9.1")

    page = await _search(database, clinic, F(conditions=(C("E11.9"),)))
    assert (page.count, page.patient_ids) == (1, (pid,))
    assert page.items[0].matches == (
        hs.Match("conditions[0]", "Condition", (problem,), ("E11.9",)),)
    page = await _search(database, clinic, F(medications=(Med(METFORMIN_IN),)))
    assert page.items[0].matches == (
        hs.Match("medications[0]", "MedicationRequest", (med,)),)
    page = await _search(database, clinic, F(labs=(Lab("4548-4", "gt", Decimal("9"), "%"),)))
    assert page.items[0].matches == (hs.Match("labs[0]", "Observation", (a1c,)),)
    page = await _search(database, clinic, F(visit_reasons=("CHEST PAIN",)))  # any case
    assert page.items[0].matches == (hs.Match("visit_reasons[0]", "Encounter", (enc,)),)
    assert other not in set(page.patient_ids)


async def test_conditions_follow_the_icd10_hierarchy(database: Database,
                                                     clinic: dict[str, Any]) -> None:
    plain, enc = await _patient(database, clinic, "Abbott", "Ann")
    hyper, _ = await _patient(database, clinic, "Baker", "Ben")
    pressure, _ = await _patient(database, clinic, "Cole", "Cy")
    async with session(database, clinic) as s:            # a finished visit's diagnosis
        diagnosis = await STORE.add_encounter_diagnosis(s, enc, fs.DiagnosisIn(code=icd("E11.9")))
        await s.commit()
    await _finish(database, clinic, enc)
    await _problem(database, clinic, hyper, "E11.65")
    await _problem(database, clinic, pressure, "I10")

    assert await _ids(database, clinic, F(conditions=(C("E11"),))) == {plain, hyper}
    assert await _ids(database, clinic, F(conditions=(C("E11", False),))) == set()
    assert await _ids(database, clinic, F(conditions=(C("E11.6"),))) == {hyper}
    assert await _ids(database, clinic, F(conditions=(C("E11.9", False),))) == {plain}
    page = await _search(database, clinic, F(conditions=(C("E11"),)), limit=1)
    assert page.items[0].matches[0].resource_ids == (diagnosis.condition.id,)


async def test_one_condition_item_matches_any_of_its_codes(database: Database,
                                                           clinic: dict[str, Any]) -> None:
    """``any_of`` (#787, #788): one item, several codes, any one matches, each with its
    descendants as a single code would; a match names the codes its records met."""
    pressure, _ = await _patient(database, clinic, "Abbott", "Ann")
    sugar, _ = await _patient(database, clinic, "Baker", "Ben")
    neither, _ = await _patient(database, clinic, "Cole", "Cy")
    i10 = await _problem(database, clinic, pressure, "I10")
    e1165 = await _problem(database, clinic, sugar, "E11.65")
    await _problem(database, clinic, neither, "E11.9")

    group = C("I10", any_of=("E11.6",))
    assert await _ids(database, clinic, F(conditions=(group,))) == {pressure, sugar}
    assert await _ids(database, clinic, F(conditions=(C("I10", any_of=("E11.65",)),))
                      ) == {pressure, sugar}
    assert await _ids(database, clinic, F(conditions=(C("E11.65", any_of=("I10",)),))
                      ) == {pressure, sugar}                 # the order of the codes is free
    # Without descendants each code matches only itself.
    assert await _ids(database, clinic, F(conditions=(C("I10", False, ("E11.6",)),))
                      ) == {pressure}
    assert await _ids(database, clinic, F(conditions=(C("I10", False, ("E11.65",)),))
                      ) == {pressure, sugar}
    page = await _search(database, clinic, F(conditions=(group,)))
    assert {h.patient_id: h.matches for h in page.items} == {
        pressure: (hs.Match("conditions[0]", "Condition", (i10,), ("I10",)),),
        sugar: (hs.Match("conditions[0]", "Condition", (e1165,), ("E11.6",)),)}
    # Still one item of an AND: both patients must also meet the other item.
    assert await _ids(database, clinic, F(conditions=(group, C("E11")))) == {sugar}


async def test_medications_match_by_ingredient_and_active_only(
        database: Database, clinic: dict[str, Any]) -> None:
    product, _ = await _patient(database, clinic, "Abbott", "Ann")    # coded as the tablet
    ingredient, _ = await _patient(database, clinic, "Baker", "Ben")  # coded as metformin
    stopped, _ = await _patient(database, clinic, "Cole", "Cy")
    other, _ = await _patient(database, clinic, "Diaz", "Dee")
    await _medication(database, clinic, product, METFORMIN_SCD)
    await _medication(database, clinic, ingredient, METFORMIN_IN)
    await _medication(database, clinic, stopped, METFORMIN_SCD, status="stopped")
    await _medication(database, clinic, other, LISINOPRIL_SCD)

    assert await _ids(database, clinic, F(medications=(Med(METFORMIN_IN),))) == {
        product, ingredient, stopped}
    assert await _ids(database, clinic, F(medications=(Med(METFORMIN_IN, True),))) == {
        product, ingredient}
    assert await _ids(database, clinic, F(medications=(Med(METFORMIN_PIN),))) == {
        product, stopped}                          # the tablet's precise ingredient
    assert await _ids(database, clinic, F(medications=(Med("999999"),))) == set()


# ====================================================================== labs
async def test_lab_comparisons_and_their_window(database: Database, clinic: dict[str, Any],
                                                admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic)
    await _lab(database, clinic, admin_engine, pid, enc, NOW, "9.0")

    def found(comparator: str, value: str, **kw: Any) -> hs.HistoryFilter:
        return F(labs=(Lab("4548-4", comparator, Decimal(value), "%", **kw),))

    for comparator, value, hit in (("gt", "9", False), ("ge", "9", True), ("eq", "9.00", True),
                                   ("lt", "9", False), ("le", "9", True), ("gt", "8.99", True)):
        assert (await _ids(database, clinic, found(comparator, value)) == {pid}) is hit, (
            comparator, value)
    assert await _ids(database, clinic, F(labs=(Lab("4548-4"),))) == {pid}   # any result
    day = NOW.date()
    assert await _ids(database, clinic, found("ge", "9", date_from=day, date_to=day)) == {pid}
    assert await _ids(database, clinic, found("ge", "9", date_to=day - dt.timedelta(1))) == set()
    assert await _ids(database, clinic, found("ge", "9", date_from=day + dt.timedelta(1))) == set()


async def test_the_window_is_the_clinics_local_dates(database: Database,
                                                    clinic: dict[str, Any],
                                                    admin_engine: Engine) -> None:
    """3:00 on 1 January UTC is still 31 December in New York (the clinic's zone). The clinic's
    own zone is put back afterwards, so later tests in any order see it (Thulasi on #85)."""
    with admin_engine.begin() as c:
        zone = c.execute(text("SELECT timezone FROM admin.tenant WHERE id = :t"),
                         {"t": clinic["tenant"]}).scalar_one()
        c.execute(text("UPDATE admin.tenant SET timezone = 'America/New_York' WHERE id = :t"),
                  {"t": clinic["tenant"]})
    try:
        pid, enc = await _patient(database, clinic,
                                  at=dt.datetime(2025, 12, 31, 20, tzinfo=dt.UTC))
        await _lab(database, clinic, admin_engine, pid, enc,
                   dt.datetime(2026, 1, 1, 3, tzinfo=dt.UTC), "8.0")
        in_2025 = Lab("4548-4", date_from=dt.date(2025, 1, 1), date_to=dt.date(2025, 12, 31))
        in_2026 = Lab("4548-4", date_from=dt.date(2026, 1, 1), date_to=dt.date(2026, 12, 31))
        assert await _ids(database, clinic, F(labs=(in_2025,))) == {pid}
        assert await _ids(database, clinic, F(labs=(in_2026,))) == set()
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE admin.tenant SET timezone = :z WHERE id = :t"),
                      {"z": zone, "t": clinic["tenant"]})


async def test_latest_only_compares_each_patients_latest_result(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    better, enc = await _patient(database, clinic, "Abbott", "Ann")
    worse, enc2 = await _patient(database, clinic, "Baker", "Ben")
    await _lab(database, clinic, admin_engine, better, enc, NOW - dt.timedelta(days=200), "9.5")
    await _lab(database, clinic, admin_engine, better, enc, NOW - dt.timedelta(days=20), "6.8")
    await _lab(database, clinic, admin_engine, worse, enc2, NOW - dt.timedelta(days=200), "6.9")
    newest = await _lab(database, clinic, admin_engine, worse, enc2,
                        NOW - dt.timedelta(days=20), "9.4")

    anytime = Lab("4548-4", "gt", Decimal("9"), "%")
    latest = Lab("4548-4", "gt", Decimal("9"), "%", latest_only=True)
    assert await _ids(database, clinic, F(labs=(anytime,))) == {better, worse}
    page = await _search(database, clinic, F(labs=(latest,)))
    assert page.patient_ids == (worse,) and page.items[0].matches[0].resource_ids == (newest,)
    # Within a window that ends before the newer results, the older ones are the latest.
    early = Lab("4548-4", "gt", Decimal("9"), "%", date_to=(NOW - dt.timedelta(days=100)).date(),
                latest_only=True)
    assert await _ids(database, clinic, F(labs=(early,))) == {better}


async def test_a_result_in_another_unit_does_not_match(database: Database,
                                                       clinic: dict[str, Any],
                                                       admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic)
    await _lab(database, clinic, admin_engine, pid, enc, NOW - dt.timedelta(days=30), "9.5")
    await _lab(database, clinic, admin_engine, pid, enc, NOW, "64", unit="mmol/mol")
    percent = Lab("4548-4", "gt", Decimal("9"), "%")
    assert await _ids(database, clinic, F(labs=(percent,))) == {pid}
    assert await _ids(database, clinic, F(labs=(Lab("4548-4", "gt", Decimal("9"), "mmol/mol"),
                                                 ))) == {pid}     # 64 mmol/mol > 9
    assert await _ids(database, clinic, F(labs=(Lab("4548-4", "gt", Decimal("70"),
                                                    "mmol/mol"),))) == set()
    # The latest result is in mmol/mol: a latest-only search in % doesn't fall back to 9.5 %.
    assert await _ids(database, clinic, F(labs=(Lab("4548-4", "gt", Decimal("9"), "%",
                                                    latest_only=True),))) == set()
    assert await _ids(database, clinic, F(labs=(Lab("4548-4", unit="mmol/mol"),))) == {pid}


async def test_a_bounded_result_matches_only_what_its_bound_guarantees(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """An eGFR reported as ">60": more than 59 for certain, never "less than 30" or "= 60"."""
    pid, enc = await _patient(database, clinic)
    obs = await _lab(database, clinic, admin_engine, pid, enc, NOW, "60",
                     unit="mL/min/{1.73_m2}", code="98979-8")
    _set(admin_engine, "observation", obs, "value_quantity_comparator", ">")

    def lab(comparator: str, value: str) -> hs.HistoryFilter:
        return F(labs=(Lab("98979-8", comparator, Decimal(value), "mL/min/{1.73_m2}"),))

    assert await _ids(database, clinic, lab("gt", "59")) == {pid}
    assert await _ids(database, clinic, lab("gt", "60")) == {pid}
    assert await _ids(database, clinic, lab("ge", "60")) == {pid}
    assert await _ids(database, clinic, lab("gt", "61")) == set()
    assert await _ids(database, clinic, lab("eq", "60")) == set()
    assert await _ids(database, clinic, lab("lt", "30")) == set()


async def test_preliminary_and_unfinished_report_results_never_match(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    final, enc = await _patient(database, clinic, "Abbott", "Ann")
    early, enc2 = await _patient(database, clinic, "Baker", "Ben")
    partial, enc3 = await _patient(database, clinic, "Cole", "Cy")
    await _lab(database, clinic, admin_engine, final, enc, NOW, "9.5")
    _set(admin_engine, "observation",
         await _lab(database, clinic, admin_engine, early, enc2, NOW, "9.5"),
         "status", "preliminary")
    obs = await _lab(database, clinic, admin_engine, partial, enc3, NOW, "9.5")
    report = _rows(admin_engine, "SELECT diagnostic_report_id FROM clinical."
                   "diagnostic_report_result WHERE observation_id = :o", o=obs)[0]
    _set(admin_engine, "diagnostic_report", report.diagnostic_report_id, "status", "partial")
    assert await _ids(database, clinic, F(labs=(Lab("4548-4"),))) == {final}


# ====================================================================== vital signs (#694)
BMI, SYSTOLIC, DIASTOLIC = "39156-5", "8480-6", "8462-4"


async def _vitals(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                  encounter: uuid.UUID, at: dt.datetime, *, bmi: str | None = None,
                  bp: tuple[int, int] | None = None) -> dict[str, uuid.UUID]:
    """Vitals as the MA records them at the visit: each kind's Observation ID."""
    vitals = (() if bmi is None else (
        fs.VitalIn(type="bmi", value=fs.Measured(Decimal(bmi), "kg/m2")),)) + (
        () if bp is None else (fs.VitalIn(
            type="blood-pressure", systolic=fs.Measured(Decimal(bp[0]), "mm[Hg]"),
            diastolic=fs.Measured(Decimal(bp[1]), "mm[Hg]")),))
    async with session(database, clinic) as s:
        written = await STORE.record_vitals(s, patient, encounter, vitals, effective_at=at)
        await s.commit()
    return {v.type: w.id for v, w in zip(vitals, written, strict=True)}


async def test_bmi_is_read_from_the_vital_signs(database: Database, clinic: dict[str, Any]
                                               ) -> None:
    """"Obese patients": a latest BMI of 30 or more, a vital sign, not a lab result."""
    obese, enc = await _patient(database, clinic, "Abbott", "Ann")
    was_obese, enc2 = await _patient(database, clinic, "Baker", "Ben")
    await _vitals(database, clinic, obese, enc, NOW - dt.timedelta(days=200), bmi="29.4")
    latest = (await _vitals(database, clinic, obese, enc, NOW - dt.timedelta(days=20),
                            bmi="30.0"))["bmi"]
    await _vitals(database, clinic, was_obese, enc2, NOW - dt.timedelta(days=200), bmi="31.2")
    await _vitals(database, clinic, was_obese, enc2, NOW - dt.timedelta(days=20), bmi="29.9")

    page = await _search(database, clinic, F(labs=(
        Lab(BMI, "ge", Decimal("30"), "kg/m2", latest_only=True),)))
    assert page.patient_ids == (obese,)
    assert page.items[0].matches == (hs.Match("labs[0]", "Observation", (latest,)),)
    assert await _ids(database, clinic, F(labs=(Lab(BMI, "ge", Decimal("30"), "kg/m2"),))) == {
        obese, was_obese}                                  # any reading, not only the latest


async def test_blood_pressure_by_its_systolic_and_diastolic_components(
        database: Database, clinic: dict[str, Any]) -> None:
    """"Uncontrolled hypertension": the latest panel with systolic 140 or more, or diastolic 90
    or more. Each component is its own search; the record cited is the panel."""
    systolic, enc = await _patient(database, clinic, "Abbott", "Ann")      # 150/85
    diastolic, enc2 = await _patient(database, clinic, "Baker", "Ben")     # 132/94
    controlled, enc3 = await _patient(database, clinic, "Cole", "Cy")      # was 160/100
    await _vitals(database, clinic, systolic, enc, NOW - dt.timedelta(days=90), bp=(128, 80))
    panel = (await _vitals(database, clinic, systolic, enc, NOW - dt.timedelta(days=10),
                           bp=(150, 85)))["blood-pressure"]
    await _vitals(database, clinic, diastolic, enc2, NOW - dt.timedelta(days=10), bp=(132, 94))
    await _vitals(database, clinic, controlled, enc3, NOW - dt.timedelta(days=90), bp=(160, 100))
    await _vitals(database, clinic, controlled, enc3, NOW - dt.timedelta(days=10), bp=(126, 78))

    high_systolic = Lab(SYSTOLIC, "ge", Decimal("140"), "mm[Hg]", latest_only=True)
    high_diastolic = Lab(DIASTOLIC, "ge", Decimal("90"), "mm[Hg]", latest_only=True)
    page = await _search(database, clinic, F(labs=(high_systolic,)))
    assert page.patient_ids == (systolic,)
    assert page.items[0].matches == (hs.Match("labs[0]", "Observation", (panel,)),)
    assert await _ids(database, clinic, F(labs=(high_diastolic,))) == {diastolic}
    either = (await _ids(database, clinic, F(labs=(high_systolic,)))
              | await _ids(database, clinic, F(labs=(high_diastolic,))))
    assert either == {systolic, diastolic}
    # Any reading, not only the latest: the controlled patient's old 160/100 counts too.
    assert await _ids(database, clinic, F(labs=(Lab(SYSTOLIC, "ge", Decimal("140"),
                                                    "mm[Hg]"),))) == {systolic, controlled}
    # Both in one filter are AND, on the same patient (not necessarily the same panel).
    assert await _ids(database, clinic, F(labs=(high_systolic, Lab(
        DIASTOLIC, "ge", Decimal("80"), "mm[Hg]", latest_only=True)))) == {systolic}


async def test_entered_in_error_and_psy_vitals_never_match(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic)
    every = (Lab(BMI), Lab(SYSTOLIC), Lab(DIASTOLIC))
    wrong = await _vitals(database, clinic, pid, enc, NOW - dt.timedelta(days=10), bmi="33.0",
                          bp=(170, 100))
    for lab in every:
        assert await _ids(database, clinic, F(labs=(lab,))) == {pid}, lab
    async with session(database, clinic) as s:
        for vital in wrong.values():
            await STORE.vital_entered_in_error(s, vital, fs.Reason(text="Wrong patient"))
        await s.commit()
    for lab in every:
        assert await _ids(database, clinic, F(labs=(lab,))) == set(), lab
    labelled = await _vitals(database, clinic, pid, enc, NOW - dt.timedelta(days=5), bmi="33.0",
                             bp=(170, 100))
    for vital in labelled.values():
        _set(admin_engine, "observation", vital, "meta_security", ["PSY"])
    for lab in every:
        assert await _ids(database, clinic, F(labs=(lab,))) == set(), lab


# ====================================================================== never match
async def test_entered_in_error_refuted_and_psy_records_never_match(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic, reasons=("Chest pain",))
    problem = await _problem(database, clinic, pid, "E11.9")
    refuted = await _problem(database, clinic, pid, "I10", verification_status="refuted")
    med = await _medication(database, clinic, pid, METFORMIN_SCD)
    obs = await _lab(database, clinic, admin_engine, pid, enc, NOW + dt.timedelta(minutes=5),
                     "9.5")
    for f in (F(conditions=(C("E11"),)), F(medications=(Med(METFORMIN_IN),)),
              F(labs=(Lab("4548-4"),)), F(visit_reasons=("chest",))):
        assert await _ids(database, clinic, f) == {pid}, f
    assert await _ids(database, clinic, F(conditions=(C("I10"),))) == set()
    assert refuted

    async with session(database, clinic) as s:
        await STORE.problem_entered_in_error(s, problem, fs.Reason(text="Wrong patient"))
        await s.commit()
    _set(admin_engine, "medication_request", med, "meta_security", ["PSY"])
    _set(admin_engine, "observation", obs, "meta_security", ["PSY"])
    _set(admin_engine, "encounter", enc, "meta_security", ["PSY"])
    for f in (F(conditions=(C("E11"),)), F(medications=(Med(METFORMIN_IN),)),
              F(labs=(Lab("4548-4"),)), F(visit_reasons=("chest",))):
        assert await _ids(database, clinic, f) == set(), f
    _set(admin_engine, "medication_request", med, "meta_security", [])
    _set(admin_engine, "medication_request", med, "status", "entered-in-error")
    _set(admin_engine, "encounter", enc, "meta_security", [])
    _set(admin_engine, "encounter", enc, "status", "entered-in-error")
    assert await _ids(database, clinic, F(medications=(Med(METFORMIN_IN),))) == set()
    assert await _ids(database, clinic, F(visit_reasons=("chest",))) == set()


async def test_a_labelled_record_matches_for_the_care_team_only(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic, "Abbott", "Ann", reasons=("Chest pain",))
    other, _ = await _patient(database, clinic, "Baker", "Ben")
    problem = await _problem(database, clinic, pid, "E11.9")
    theirs = await _problem(database, clinic, other, "E11.9")
    med = await _medication(database, clinic, pid, METFORMIN_SCD)
    obs = await _lab(database, clinic, admin_engine, pid, enc, NOW + dt.timedelta(minutes=5),
                     "9.5")
    report = _rows(admin_engine, "SELECT diagnostic_report_id FROM clinical."
                   "diagnostic_report_result WHERE observation_id = :o",
                   o=obs)[0].diagnostic_report_id
    records = {"conditions": problem, "medications": med, "labs": obs, "visit_reasons": enc}
    every = {"conditions": F(conditions=(C("E11"),)), "medications": F(medications=(
        Med(METFORMIN_IN),)), "labs": F(labs=(Lab("4548-4"),)),
        "visit_reasons": F(visit_reasons=("chest",))}
    _set(admin_engine, "condition", problem, "meta_security", ["HIV"])
    _set(admin_engine, "condition", theirs, "meta_security", ["HIV"])
    _set(admin_engine, "medication_request", med, "meta_security", ["SOC"])
    _set(admin_engine, "diagnostic_report", report, "meta_security", ["CEL"])   # the report's
    _set(admin_engine, "encounter", enc, "meta_security", ["R"])
    for f in every.values():                                # not on the care team
        page = await _search(database, clinic, f)
        assert (page.count, page.patient_ids) == (0, ()), f

    care_team(admin_engine, clinic, pid)                     # on Ann's, not Ben's
    for kind, f in every.items():
        page = await _search(database, clinic, f)
        assert (page.count, page.patient_ids) == (1, (pid,)), f
        assert page.items[0].matches[0].resource_ids == (records[kind],)
    for label in ("PSY", "SUD", "ETH"):                      # never, care team included
        _set(admin_engine, "condition", problem, "meta_security", [label])
        _set(admin_engine, "medication_request", med, "meta_security", [label])
        _set(admin_engine, "diagnostic_report", report, "meta_security", [label])
        _set(admin_engine, "encounter", enc, "meta_security", [label])
        for f in every.values():
            assert await _ids(database, clinic, f) == set(), (label, f)


async def test_latest_only_reads_the_latest_result_the_user_may_see(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    pid, enc = await _patient(database, clinic)
    older = await _lab(database, clinic, admin_engine, pid, enc, NOW - dt.timedelta(days=30),
                       "9.5")
    newer = await _lab(database, clinic, admin_engine, pid, enc, NOW - dt.timedelta(days=1),
                       "6.5")
    _set(admin_engine, "observation", newer, "meta_security", ["HIV"])
    high = F(labs=(Lab("4548-4", comparator="gt", value=Decimal(9), unit="%",
                       latest_only=True),))
    page = await _search(database, clinic, high)
    assert (page.patient_ids, page.items[0].matches[0].resource_ids) == ((pid,), (older,))
    care_team(admin_engine, clinic, pid)
    assert await _ids(database, clinic, high) == set()      # the newer one, 6.5, decides


async def test_only_active_problems_and_diagnoses_of_finished_visits_match(
        database: Database, clinic: dict[str, Any]) -> None:
    active, _ = await _patient(database, clinic, "Abbott", "Ann")
    inactive, _ = await _patient(database, clinic, "Baker", "Ben")
    finished, done = await _patient(database, clinic, "Cole", "Cy")
    open_visit, ongoing = await _patient(database, clinic, "Diaz", "Dee")
    await _problem(database, clinic, active, "E11.9")
    await _problem(database, clinic, inactive, "E11.9", clinical_status="inactive")
    async with session(database, clinic) as s:
        for enc in (done, ongoing):
            await STORE.add_encounter_diagnosis(s, enc, fs.DiagnosisIn(code=icd("E11.9")))
        await s.commit()
    await _finish(database, clinic, done)
    assert await _ids(database, clinic, F(conditions=(C("E11"),))) == {active, finished}
    await _finish(database, clinic, ongoing)               # the visit ends: now it counts
    assert await _ids(database, clinic, F(conditions=(C("E11"),))) == {
        active, finished, open_visit}


async def test_visit_reasons_within_the_visit_window_in_the_facilitys_zone(
        database: Database, clinic: dict[str, Any]) -> None:
    """The facility is in New York: 03:00 UTC on 27 October is still 26 October there."""
    late, _ = await _patient(database, clinic, "Abbott", "Ann", reasons=("Knee pain",),
                             at=dt.datetime(2026, 10, 27, 3, tzinfo=dt.UTC))
    early, _ = await _patient(database, clinic, "Baker", "Ben", reasons=("Knee pain",),
                              at=dt.datetime(2026, 9, 1, 15, tzinfo=dt.UTC))
    day = dt.date(2026, 10, 26)

    def visits(**kw: Any) -> hs.HistoryFilter:
        return F(visit_reasons=("knee",), **kw)

    assert await _ids(database, clinic, visits()) == {late, early}
    assert await _ids(database, clinic, visits(visit_reasons_from=day,
                                               visit_reasons_to=day)) == {late}
    assert await _ids(database, clinic, visits(visit_reasons_to=day - dt.timedelta(1))) == {
        early}
    assert await _ids(database, clinic, visits(visit_reasons_from=day + dt.timedelta(1))) == set()
    page = await _search(database, clinic, visits(visit_reasons_from=day))
    assert page.audit_criteria["visitReasonsFrom"] == "2026-10-26"


async def test_a_visit_with_no_facility_matches_in_the_clinics_zone(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """D16's unscheduled visits have no facility (Thulasi's and Vimal's review of #529): their
    reasons still match, with the window in the clinic's zone. 05:00 UTC on 27 October is still
    26 October in Los Angeles; the chart stays scoped by its visit at the user's facility."""
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.tenant SET timezone = 'America/Los_Angeles' WHERE id = :t"),
                  {"t": clinic["tenant"]})
    pid, _ = await _patient(database, clinic, "Abbott", "Ann")
    async with session(database, clinic) as s:
        call = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=pid, facility_id=clinic["facility"], class_code="VR",
            started_at=dt.datetime(2026, 10, 27, 5, tzinfo=dt.UTC),
            participants=(fs.ParticipantIn(practitioner_id=clinic["practitioner"]),),
            reasons=(fs.Coded(text="Knee pain"),)))
        await s.commit()
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.encounter SET ext_facility_id = NULL WHERE id = :e"),
                  {"e": call.id})
    day = dt.date(2026, 10, 26)
    assert await _ids(database, clinic, F(visit_reasons=("knee",))) == {pid}
    assert await _ids(database, clinic, F(visit_reasons=("knee",), visit_reasons_from=day,
                                          visit_reasons_to=day)) == {pid}
    assert await _ids(database, clinic, F(visit_reasons=("knee",),
                                          visit_reasons_from=day + dt.timedelta(1))) == set()


# ====================================================================== scope
def _clinic_today(admin_engine: Engine, clinic: dict[str, Any]) -> dt.date:
    """Today's date in the clinic's time zone, as the search reads it."""
    with admin_engine.connect() as c:
        day: dt.date = c.execute(text(
            "SELECT (now() AT TIME ZONE t.timezone)::date FROM admin.tenant t WHERE t.id = :t"),
            {"t": clinic["tenant"]}).scalar_one()
    return day


def _years_before(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:                                  # 29 February
        return day.replace(year=day.year - years, day=28)


async def test_age_and_legal_sex_narrow_the_other_items(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """Whole years on the clinic's date, both bounds inclusive: 40 on the 40th birthday, 39 the
    day before it. Legal sex is ``patient.gender``; ``unknown`` matches only ``unknown``."""
    today = _clinic_today(admin_engine, clinic)
    forty, _ = await _patient(database, clinic, "Abbott", "Ann",
                              birth_date=_years_before(today, 40), gender="female")
    almost, _ = await _patient(database, clinic, "Baker", "Ben", gender="male",
                               birth_date=_years_before(today, 40) + dt.timedelta(days=1))
    older, _ = await _patient(database, clinic, "Clark", "Cora",
                              birth_date=_years_before(today, 61), gender="female")
    unknown, _ = await _patient(database, clinic, "Dunn", "Dee",
                                birth_date=_years_before(today, 50), gender="unknown")
    for pid in (forty, almost, older, unknown):
        await _problem(database, clinic, pid, "E11.9")
    e11 = (C("E11"),)
    assert await _ids(database, clinic, F(conditions=e11, age_from=40)) == {forty, older, unknown}
    assert await _ids(database, clinic, F(conditions=e11, age_to=39)) == {almost}
    assert await _ids(database, clinic, F(conditions=e11, age_from=40, age_to=60)) == {
        forty, unknown}
    assert await _ids(database, clinic, F(conditions=e11, age_from=41, age_to=49)) == set()
    assert await _ids(database, clinic, F(conditions=e11, gender="female")) == {forty, older}
    assert await _ids(database, clinic, F(conditions=e11, gender="unknown")) == {unknown}
    assert await _ids(database, clinic, F(conditions=e11, gender="male", age_to=39)) == {almost}
    assert await _ids(database, clinic, F(conditions=(C("I10"),), gender="female")) == set()
    page = await _search(database, clinic, F(conditions=e11, age_from=40, gender="female"))
    assert (page.count, set(page.patient_ids)) == (2, {forty, older})
    assert (page.audit_criteria["ageFrom"], page.audit_criteria["ageTo"],
            page.audit_criteria["gender"]) == (40, None, "female")


async def test_age_counts_on_the_clinics_date(database: Database, clinic: dict[str, Any],
                                              admin_engine: Engine) -> None:
    """Kiritimati (UTC+14) and Pago Pago (UTC-11) are 25 hours apart, so never on the same
    date: born on Kiritimati's date 40 years ago is 40 there and still 39 in Pago Pago."""
    def zone(name: str) -> None:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE admin.tenant SET timezone = :z WHERE id = :t"),
                      {"z": name, "t": clinic["tenant"]})

    zone("Pacific/Kiritimati")
    pid, _ = await _patient(database, clinic,
                            birth_date=_years_before(_clinic_today(admin_engine, clinic), 40))
    await _problem(database, clinic, pid, "E11.9")
    forty = F(conditions=(C("E11"),), age_from=40)
    assert await _ids(database, clinic, forty) == {pid}
    zone("Pacific/Pago_Pago")
    assert await _ids(database, clinic, forty) == set()
    assert await _ids(database, clinic, F(conditions=(C("E11"),), age_to=39)) == {pid}


async def test_a_restricted_chart_is_neither_listed_nor_counted(
        database: Database, clinic: dict[str, Any]) -> None:
    open_, _ = await _patient(database, clinic, "Abbott", "Ann")
    sealed, _ = await _patient(database, clinic, "Baker", "Ben")
    for pid in (open_, sealed):
        await _problem(database, clinic, pid, "E11.9")
    async with session(database, clinic) as s:
        await STORE.set_patient_security(s, sealed, frozenset({"R"}))
        await s.commit()
    page = await _search(database, clinic, F(conditions=(C("E11"),)))
    assert (page.count, page.patient_ids) == (1, (open_,))


async def test_only_patients_at_the_users_facilities(database: Database, clinic: dict[str, Any],
                                                     app_engine: Engine) -> None:
    north = _second_facility(app_engine, clinic)
    here, _ = await _patient(database, clinic, "Abbott", "Ann", reasons=("Back pain",))
    there, there_visit = await _patient(database, clinic, "Baker", "Ben", facility=north,
                                        reasons=("Back pain",))
    for pid in (here, there):
        await _problem(database, clinic, pid, "E11.9")
    both = frozenset({clinic["facility"], north})
    assert await _ids(database, clinic, F(conditions=(C("E11"),))) == {here}
    assert await _ids(database, clinic, F(conditions=(C("E11"),)),
                      user=_user(clinic, both)) == {here, there}
    assert await _ids(database, clinic, F(conditions=(C("E11"),)),
                      user=_user(clinic, frozenset())) == set()
    # A patient in scope through one visit: a reason given at another facility counts too,
    # since a chart the user may open is read whole (D138 (2)).
    async with session(database, clinic) as s:
        await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=there, facility_id=clinic["facility"], started_at=NOW,
            reasons=(fs.Coded(text="Annual physical"),)))
        await s.commit()
    page = await _search(database, clinic, F(visit_reasons=("back pain",)))
    assert set(page.patient_ids) == {here, there}
    assert dict((h.patient_id, h.matches[0].resource_ids) for h in page.items)[there] == (
        there_visit,)
    page = await _search(database, clinic, F(visit_reasons=("back pain",)),
                         user=_user(clinic, both))
    assert dict((h.patient_id, h.matches[0].resource_ids) for h in page.items)[there] == (
        there_visit,)


async def test_another_clinic_never_shows_even_with_its_facility_and_codes(
        database: Database, clinic: dict[str, Any], clinic_b: dict[str, Any]) -> None:
    mine, _ = await _patient(database, clinic, "Abbott", "Ann", reasons=("Knee pain",))
    theirs, _ = await _patient(database, clinic_b, "Baker", "Ben", reasons=("Knee pain",))
    for c, pid in ((clinic, mine), (clinic_b, theirs)):
        await _problem(database, c, pid, "E11.9")
        await _medication(database, c, pid, METFORMIN_SCD)
    crafted = _user(clinic, frozenset({clinic["facility"], clinic_b["facility"]}))
    f = F(conditions=(C("E11"),), medications=(Med(METFORMIN_IN),), visit_reasons=("knee",))
    page = await _search(database, clinic, f, user=crafted)
    assert (page.count, page.patient_ids) == (1, (mine,))
    page = await _search(database, clinic_b, f, user=_user(clinic_b))
    assert (page.count, page.patient_ids) == (1, (theirs,))


async def test_inactive_patients_are_left_out_and_a_merged_chart_reads_as_one(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    keep, _ = await _patient(database, clinic, "Abbott", "Ann")
    gone, _ = await _patient(database, clinic, "Abbott", "Anne")
    retired, _ = await _patient(database, clinic, "Cole", "Cy")
    await _problem(database, clinic, gone, "E11.9")         # only on the merged-away chart
    await _medication(database, clinic, keep, METFORMIN_SCD)
    await _problem(database, clinic, retired, "E11.9")
    _set(admin_engine, "patient", retired, "active", False)
    _, _, dup = await _pair(database, clinic, keep, gone)
    await _merge(database, clinic, dup, keep)
    page = await _search(database, clinic, F(conditions=(C("E11"),),
                                             medications=(Med(METFORMIN_IN),)))
    assert (page.count, page.patient_ids) == (1, (keep,))
    assert len(page.items[0].matches[0].resource_ids) == 1   # the merged chart's problem


# ====================================================================== and, paging, order
async def test_every_item_must_match(database: Database, clinic: dict[str, Any],
                                     admin_engine: Engine) -> None:
    all_, enc = await _patient(database, clinic, "Abbott", "Ann", reasons=("Diabetes visit",))
    some, enc2 = await _patient(database, clinic, "Baker", "Ben", reasons=("Diabetes visit",))
    for pid, e, value in ((all_, enc, "9.6"), (some, enc2, "7.0")):
        await _problem(database, clinic, pid, "E11.9")
        await _problem(database, clinic, pid, "I10")
        await _medication(database, clinic, pid, METFORMIN_SCD)
        await _lab(database, clinic, admin_engine, pid, e, NOW + dt.timedelta(minutes=5), value)
    f = F(conditions=(C("E11"), C("I10")), medications=(Med(METFORMIN_IN, True),),
          labs=(Lab("4548-4", "gt", Decimal("9"), "%"),), visit_reasons=("diabetes", "visit"))
    page = await _search(database, clinic, f)
    assert (page.count, page.patient_ids) == (1, (all_,))
    assert [m.criterion for m in page.items[0].matches] == [
        "conditions[0]", "conditions[1]", "medications[0]", "labs[0]", "visit_reasons[0]",
        "visit_reasons[1]"]
    assert all(m.resource_ids for m in page.items[0].matches)
    assert page.audit_criteria["labs"] == [{
        "code": "4548-4", "comparator": "gt", "value": "9", "unit": "%", "from": None,
        "to": None, "latestOnly": False}]


async def test_pages_of_matches_by_family_then_given_name_with_the_count(
        database: Database, clinic: dict[str, Any]) -> None:
    names = [("Young", "Al"), ("Adams", "Zoe"), ("adams", "Bea"), ("Moreno", "Cy"),
             ("Adams", "Abe")]
    ids = {}
    for family, given in names:
        ids[(family, given)], _ = await _patient(database, clinic, family, given)
        await _problem(database, clinic, ids[(family, given)], "E11.9")
    expected = [ids[n] for n in (("Adams", "Abe"), ("adams", "Bea"), ("Adams", "Zoe"),
                                 ("Moreno", "Cy"), ("Young", "Al"))]
    f = F(conditions=(C("E11"),))
    pages = [await _search(database, clinic, f, limit=2, offset=o) for o in (0, 2, 4, 6)]
    assert [p.count for p in pages] == [5, 5, 5, 5]
    assert [list(p.patient_ids) for p in pages] == [expected[:2], expected[2:4], expected[4:], []]
    assert [p.next_offset for p in pages] == [2, 4, None, None]


async def test_visit_words_are_literal_text(database: Database, clinic: dict[str, Any]) -> None:
    percent, _ = await _patient(database, clinic, "Abbott", "Ann", reasons=("100% better",))
    under, _ = await _patient(database, clinic, "Baker", "Ben", reasons=("follow_up visit",))
    quote, _ = await _patient(database, clinic, "Cole", "Cy", reasons=("O'Brien's knee",))
    slash, _ = await _patient(database, clinic, "Diaz", "Dee", reasons=("left\\right ear",))
    plain, _ = await _patient(database, clinic, "Ezra", "Eve", reasons=("follow up visit",))
    assert await _ids(database, clinic, F(visit_reasons=("0%",))) == {percent}
    assert await _ids(database, clinic, F(visit_reasons=("w_u",))) == {under}
    assert await _ids(database, clinic, F(visit_reasons=("'brien",))) == {quote}
    assert await _ids(database, clinic, F(visit_reasons=("t\\r",))) == {slash}
    assert await _ids(database, clinic, F(visit_reasons=("%%",))) == set()
    assert await _ids(database, clinic, F(visit_reasons=("__",))) == set()
    assert await _ids(database, clinic, F(visit_reasons=("'); DROP TABLE x; --",))) == set()
    assert await _ids(database, clinic, F(visit_reasons=("follow up",))) == {plain}


async def test_a_crafted_code_is_refused_before_any_sql(database: Database,
                                                        clinic: dict[str, Any]) -> None:
    for f in (F(conditions=(C("E11' OR '1'='1"),)), F(conditions=(C("E11%"),)),
              F(conditions=(C("E11", any_of=("I10') OR ('1'='1",)),)),
              F(medications=(Med("6809 OR 1=1"),)), F(labs=(Lab("4548-4; --"),))):
        with pytest.raises(hs.InvalidHistoryFilter):
            await _search(database, clinic, f)


# ====================================================================== the code tables
async def test_unknown_codes_names_codes_missing_from_our_tables(
        database: Database, clinic: dict[str, Any]) -> None:
    f = F(conditions=(C("E11"), C("Z99.89")), medications=(Med(METFORMIN_IN),
                                                           Med(METFORMIN_SCD)),
          labs=(Lab("99999-9"),))
    async with session(database, clinic) as s:
        missing = await hs.unknown_codes(s, f)
    assert {(m.kind, m.code) for m in missing} >= {
        ("medication", METFORMIN_SCD),                   # a product, not an ingredient
        ("lab", "99999-9")}
    assert ("condition", "E11") not in {(m.kind, m.code) for m in missing}
    assert ("medication", METFORMIN_IN) not in {(m.kind, m.code) for m in missing}
    # An item's other codes are checked too (no release has E11.ZZZZ).
    async with session(database, clinic) as s:
        missing = await hs.unknown_codes(s, F(conditions=(C("E11", any_of=("I10", "E11.ZZZZ")),)))
    assert [(m.kind, m.code) for m in missing] == [("condition", "E11.ZZZZ")]


# ====================================================================== validation (no SQL)
@pytest.mark.parametrize("f", [
    F(),
    F(conditions=tuple(C("E11") for _ in range(11))),
    F(visit_reasons=("a",)),
    F(visit_reasons=tuple("word" for _ in range(6))),
    F(conditions=(C("e11"),)),
    F(conditions=(C("U07.1"),)),                     # U is not an ICD-10-CM chapter letter
    F(conditions=(C("A00", any_of=tuple(f"E{n}" for n in range(10, 22))),)),   # 13 codes
    F(conditions=(C("I10", any_of=("I10",)),)),      # a code twice
    F(conditions=(C("I10", any_of=("I11", "I11")),)),
    F(conditions=(C("I10", any_of=("i11",)),)),
    F(conditions=(C("I10", any_of=("",)),)),
    F(conditions=(C("I10", any_of=("I11%",)),)),
    F(medications=(Med("12345678901"),)),
    F(labs=(Lab("4548"),)),
    F(labs=(Lab("4548-4", "gt"),)),
    F(labs=(Lab("4548-4", "gt", Decimal(9)),)),                  # a value needs its unit
    F(labs=(Lab("4548-4", value=Decimal(9), unit="%"),)),
    F(visit_reasons=("pain",), visit_reasons_from=dt.date(2026, 2, 1),
      visit_reasons_to=dt.date(2026, 1, 1)),
    F(labs=(Lab("4548-4", value=Decimal(9)),)),
    F(labs=(Lab("4548-4", "gte", Decimal(9)),)),
    F(labs=(Lab("4548-4", "gt", Decimal("NaN")),)),
    F(labs=(Lab("4548-4", "gt", Decimal("1e12")),)),
    F(labs=(Lab("4548-4", unit="x" * 33),)),
    F(labs=(Lab("4548-4", date_from=dt.date(2026, 2, 1), date_to=dt.date(2026, 1, 1)),)),
    F(age_from=40),                                  # age and legal sex never stand alone
    F(age_to=60, gender="female"),
    F(conditions=(C("E11"),), age_from=61, age_to=60),
    F(conditions=(C("E11"),), age_from=-1),
    F(conditions=(C("E11"),), age_to=131),
    F(conditions=(C("E11"),), age_from=True),
    F(conditions=(C("E11"),), gender="F"),
])
def test_the_contracts_rules_are_checked_again(f: hs.HistoryFilter) -> None:
    with pytest.raises(hs.InvalidHistoryFilter):
        hs.validate(f)


def test_a_condition_item_takes_up_to_twelve_codes() -> None:
    hs.validate(F(conditions=(C("E10", any_of=tuple(f"E{n}" for n in range(11, 22))),)))
    hs.validate(F(conditions=(C("I10", any_of=("I11", "I12", "I13", "I15", "I16")),)))


def test_the_audit_criteria_hold_codes_and_parameters() -> None:
    f = F(conditions=(C("E11"),), medications=(Med("6809", True),),
          labs=(Lab("4548-4", "ge", Decimal("9.0"), "%", dt.date(2025, 1, 1), None, True),),
          visit_reasons=("chest pain",))
    assert hs.audit_criteria(f) == {
        "conditions": [{"code": "E11", "includeDescendants": True}],
        "medications": [{"code": "6809", "activeOnly": True}],
        "labs": [{"code": "4548-4", "comparator": "ge", "value": "9.0", "unit": "%",
                  "from": "2025-01-01", "to": None, "latestOnly": True}],
        "visitReasons": ["chest pain"], "visitReasonsFrom": None, "visitReasonsTo": None,
        "ageFrom": None, "ageTo": None, "gender": None}
    assert hs.escape_like("a%b_c\\d") == "%a\\%b\\_c\\\\d%"
    group = F(conditions=(C("I10", any_of=("I11", "I12")), C("E11", False)))
    assert hs.audit_criteria(group)["conditions"] == [
        {"code": "I10", "includeDescendants": True, "anyOf": ["I10", "I11", "I12"]},
        {"code": "E11", "includeDescendants": False}]
