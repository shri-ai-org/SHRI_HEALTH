"""The read-only timeline helpers (app.db.timeline) against a live database, as shri_app through
the core's tenant session: every item cites its resource, nothing of another patient or clinic
shows, restricted charts need break-glass, and entered-in-error, drafts, non-final results and
PSY-labelled records never appear; a record of any kind carrying another sensitivity label
shows to the care team only, and one labelled SUD or ETH to no one. Fixtures are
test_fhir_store's; the visit is test_fhir_store_visits'."""
from __future__ import annotations

import datetime as dt
import secrets
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import Database
from app.core.deps import CurrentUser
from app.core.errors import Forbidden, NotFound
from app.db import fhir_store as fs
from app.db import timeline as tl
from app.db.models import systems
from app.db.models.fhir.clinical import Immunization, Observation, ObservationCategory
from app.db.models.fhir.orders import (
    DiagnosticReport,
    DiagnosticReportCategory,
    DiagnosticReportResult,
)
from app.db.tests import builders as b
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant, open_session
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_fhir_store_merges import _merge, _pair
from app.db.tests.test_fhir_store_visits import NOW, WHY, _facility, _visit
from app.db.tests.test_labelled_records import care_team
from app.db.tools.gen_db_rules import PORTAL_RESULT_STATUSES

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

STORE = fs.SqlFhirStore()
LOINC = systems.LOINC
DIABETES = fs.Coded(system=systems.ICD10CM, code="E11.9",
                    display="Type 2 diabetes mellitus without complications")
AMOXICILLIN = fs.Coded(system=systems.RXNORM, code="308191",
                       display="amoxicillin 500 MG Oral Capsule")
METFORMIN = fs.Coded(system=systems.RXNORM, code="861007",
                     display="metformin hydrochloride 500 MG Oral Tablet")


def _user(clinic: dict[str, Any], roles: frozenset[str] = frozenset({"MD"})) -> CurrentUser:
    return CurrentUser(id=clinic["user"], organization_id=clinic["tenant"], roles=roles,
                       facility_ids=frozenset({clinic["facility"]}),
                       display_name="Elena401 Rivera118")


async def _timeline(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                    **kw: Any) -> tl.Timeline:
    async with session(database, clinic) as s:
        return await tl.patient_timeline(s, patient, user=kw.pop("user", _user(clinic)), **kw)


async def _series(database: Database, clinic: dict[str, Any], patient: uuid.UUID, code: str,
                  **kw: Any) -> tl.LabSeries:
    async with session(database, clinic) as s:
        return await tl.lab_series(s, patient, code, user=kw.pop("user", _user(clinic)), **kw)


def _ids(found: tl.Timeline) -> dict[uuid.UUID, tuple[str, str]]:
    return {i.resource_id: (i.kind, i.resource_type) for i in found.items}


def _label(admin: Engine, table: str, row_id: uuid.UUID, labels: list[str]) -> None:
    """Sets a row's security labels as the superuser, around the final-record guards (a label
    arrives with the record in real use; the helpers take none)."""
    with admin.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(f"UPDATE clinical.{table} SET meta_security = "  # noqa: S608 (test table)
                       "CAST(:l AS varchar[]) WHERE id = :i"), {"l": labels, "i": row_id})


def _organization(admin: Engine, clinic: dict[str, Any]) -> uuid.UUID:
    org: uuid.UUID = _rows(admin, "SELECT id FROM clinical.organization WHERE tenant_id = :t "
                           "ORDER BY created_at LIMIT 1", t=clinic["tenant"])[0].id
    return org


def _hba1c(code: str, value: str, flag: str | None) -> fs.ResultIn:
    return fs.ResultIn(code=fs.Coded(system=LOINC, code=code,
                                     display="Hemoglobin A1c/Hemoglobin.total in Blood"),
                       value=fs.Measured(Decimal(value), "%"), low=Decimal("4.0"),
                       high=Decimal("5.6"), flag=flag)


async def _lab(database: Database, clinic: dict[str, Any], admin: Engine, patient: uuid.UUID,
               encounter: uuid.UUID, at: dt.datetime, *results: fs.ResultIn
               ) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """A final lab report with its results: the report's ID and its Observations', in order."""
    async with session(database, clinic) as s:
        order = await STORE.record_order(s, fs.OrderIn(
            patient_id=patient, encounter_id=encounter, code=results[0].code,
            category="laboratory", requester_practitioner_id=clinic["practitioner"],
            signed_at=at))
        report = await STORE.record_report(s, fs.ReportIn(
            patient_id=patient, encounter_id=encounter, order_id=order.id, category="LAB",
            code=results[0].code, effective=at, issued=at + dt.timedelta(hours=4),
            performer_organization_id=_organization(admin, clinic), results=results))
        await s.commit()
    obs = [r.observation_id for r in _rows(
        admin, "SELECT observation_id FROM clinical.diagnostic_report_result WHERE "
        "diagnostic_report_id = :r ORDER BY sequence", r=report.id)]
    return report.id, obs


def _pharmacy(admin: Engine) -> uuid.UUID:
    pharmacy = uuid.uuid4()
    with admin.begin() as c:
        c.execute(text("INSERT INTO admin.pharmacy (id, ncpdp_id, name, is_mail_order, "
                       "is_active) VALUES (:i, :n, 'Test Pharmacy', false, true)"),
                  {"i": pharmacy, "n": f"{secrets.randbelow(10**7):07d}"})
    return pharmacy


def _prescription(patient: uuid.UUID, encounter: uuid.UUID, pharmacy: uuid.UUID
                  ) -> fs.PrescriptionIn:
    return fs.PrescriptionIn(
        patient_id=patient, encounter_id=encounter, medication=AMOXICILLIN,
        dosage_text="1 capsule by mouth three times daily for 10 days",
        quantity=fs.DispenseQuantity(Decimal(30), "capsule"), days_supply=10, refills=0,
        substitution_allowed=True, pharmacy_id=pharmacy)


# ====================================================================== every kind
async def test_each_item_cites_its_resource(database: Database, clinic: dict[str, Any],
                                            admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    pid = patient.id
    pharmacy = _pharmacy(admin_engine)
    async with session(database, clinic) as s:
        problem = await STORE.create_problem(s, fs.ProblemIn(patient_id=pid, code=DIABETES,
                                                             onset="2019"))
        allergy = await STORE.create_allergy(s, fs.AllergyIn(
            patient_id=pid, code=fs.Coded(system=systems.RXNORM, code="7980",
                                          display="Penicillin G"),
            categories=("medication",), criticality="high",
            reactions=(fs.ReactionIn(manifestations=(fs.Coded(text="Hives"),)),)))
        reported = await STORE.record_medication(s, fs.MedicationIn(
            patient_id=pid, medication=METFORMIN, dosage_text="1 tablet twice daily"))
        vitals = await STORE.record_vitals(s, pid, enc.id, (
            fs.VitalIn("blood-pressure", systolic=fs.Measured(Decimal(128), "mm[Hg]"),
                       diastolic=fs.Measured(Decimal(82), "mm[Hg]")),
            fs.VitalIn("heart-rate", value=fs.Measured(Decimal(72), "/min"))),
            effective_at=NOW + dt.timedelta(minutes=5))
        draft = await STORE.create_prescription(s, _prescription(pid, enc.id, pharmacy))
        await STORE.record_safety_check(s, draft.id, (), if_version=draft.version)
        signed = await STORE.sign_prescription(s, draft.id, if_version=draft.version)
        shot = Immunization(status="completed", vaccine_code_system=systems.CVX,
                            vaccine_code_code="140", vaccine_code_display="Influenza, seasonal",
                            patient_id=pid, occurrence_date_time=NOW - dt.timedelta(days=30),
                            primary_source=True)
        s.add(shot)
        await s.commit()
    report, (a1c,) = await _lab(database, clinic, admin_engine, pid, enc.id,
                                NOW + dt.timedelta(minutes=20), _hba1c("4548-4", "7.2", "H"))

    found = await _timeline(database, clinic, pid)
    assert found.chart_patient_ids == (pid,) and found.left_out == ()
    assert _ids(found) == {
        enc.id: ("encounter", "Encounter"), problem.id: ("problem", "Condition"),
        allergy.id: ("allergy", "AllergyIntolerance"),
        reported.id: ("medication", "MedicationRequest"),
        signed.id: ("medication", "MedicationRequest"),
        vitals[0].id: ("vital", "Observation"), vitals[1].id: ("vital", "Observation"),
        a1c: ("result", "Observation"), shot.id: ("immunization", "Immunization")}
    dates = [i.date for i in found.items]
    assert dates == sorted(dates)
    by_id = {i.resource_id: i for i in found.items}

    visit = by_id[enc.id]
    assert isinstance(visit, tl.Visit)
    assert (visit.date, visit.status, visit.class_code, visit.reasons, visit.facility_id,
            visit.practitioner_id, visit.practitioner_name) == (
        NOW, "arrived", "AMB", ("Headache",), clinic["facility"], clinic["practitioner"],
        "Dr. Elena Rivera")
    item = by_id[problem.id]
    assert isinstance(item, tl.Problem)
    assert (item.code, item.clinical_status, item.onset, item.abatement, item.date) == (
        DIABETES, "active", "2019", None, dt.datetime(2019, 1, 1, tzinfo=dt.UTC))
    sensitivity = by_id[allergy.id]
    assert isinstance(sensitivity, tl.Allergy)
    assert (sensitivity.code.code, sensitivity.criticality, sensitivity.reactions,
            sensitivity.categories) == ("7980", "high", ("Hives",), ("medication",))
    rx, own = by_id[signed.id], by_id[reported.id]
    assert isinstance(rx, tl.Medication) and isinstance(own, tl.Medication)
    assert (rx.source, rx.status, rx.medication.code, rx.sig, rx.end_date) == (
        "prescription", "active", "308191",
        "1 capsule by mouth three times daily for 10 days", None)
    assert (own.source, own.medication.code, own.sig) == (
        "reported", "861007", "1 tablet twice daily")
    bp = by_id[vitals[0].id]
    assert isinstance(bp, tl.Vital)
    assert [(p.code.code, p.value, p.unit) for p in bp.parts] == [
        ("8480-6", Decimal(128), "mm[Hg]"), ("8462-4", Decimal(82), "mm[Hg]")]
    result = by_id[a1c]
    assert isinstance(result, tl.LabResult)
    assert (result.code.code, result.value, result.unit, result.low, result.high, result.flag,
            result.report_id, result.date) == (
        "4548-4", Decimal("7.2"), "%", Decimal("4.0"), Decimal("5.6"), "H", report,
        NOW + dt.timedelta(minutes=20))
    vaccine = by_id[shot.id]
    assert isinstance(vaccine, tl.Immunization) and vaccine.vaccine.code == "140"


async def test_a_medication_ends_when_its_history_says_it_stopped(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    async with session(database, clinic) as s:
        later = await STORE.record_medication(s, fs.MedicationIn(patient_id=patient.id,
                                                                 medication=METFORMIN))
        already = await STORE.record_medication(s, fs.MedicationIn(
            patient_id=patient.id, medication=AMOXICILLIN, status="stopped"))
        await s.commit()
    async with session(database, clinic) as s:
        await s.execute(text("UPDATE clinical.medication_request SET status = 'stopped' "
                             "WHERE id = :m"), {"m": later.id})
        await s.commit()
    stopped_at = _rows(admin_engine, "SELECT recorded_at FROM clinical.fhir_resource_history "
                       "WHERE resource_id = :m AND version_id = 2", m=later.id)[0].recorded_at
    by_id = {i.resource_id: i for i in (await _timeline(database, clinic, patient.id)).items}
    assert (by_id[later.id].end_date, by_id[later.id].date < stopped_at) == (stopped_at, True)
    assert by_id[already.id].end_date is None          # recorded already stopped: not known


# ====================================================================== who sees what
async def test_no_other_patient_or_clinic_shows(database: Database, clinic: dict[str, Any],
                                                app_engine: Engine,
                                                admin_engine: Engine) -> None:
    mine, enc = await _visit(database, clinic)
    theirs, other_enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        await STORE.create_problem(s, fs.ProblemIn(patient_id=mine.id, code=DIABETES))
        other_problem = await STORE.create_problem(s, fs.ProblemIn(patient_id=theirs.id,
                                                                   code=DIABETES))
        await s.commit()
    _, (their_lab,) = await _lab(database, clinic, admin_engine, theirs.id, other_enc.id, NOW,
                                 _hba1c("4548-4", "6.1", "H"))
    found = await _timeline(database, clinic, mine.id)
    assert {other_problem.id, other_enc.id, their_lab}.isdisjoint(_ids(found))
    assert not (await _series(database, clinic, mine.id, "4548-4")).points

    # A second clinic: nothing of the first, and its patient ID is not found.
    tenant = make_tenant(admin_engine)
    s2 = open_session(app_engine, tenant)
    ctx = b.practice(s2)
    s2.commit()
    elsewhere = {"tenant": tenant, "user": ctx["user"].id, "facility": ctx["facility"].id,
                 "practitioner": ctx["practitioner"].id}
    s2.close()
    for read in (_timeline(database, elsewhere, mine.id),
                 _series(database, elsewhere, theirs.id, "4548-4")):
        with pytest.raises(NotFound):
            await read
    async with session(database, elsewhere) as s:
        seen = (await s.execute(text("SELECT count(*) FROM clinical.observation WHERE id = :o"),
                                {"o": their_lab})).scalar_one()
    assert seen == 0


async def test_a_restricted_chart_needs_break_glass(database: Database, clinic: dict[str, Any],
                                                    admin_engine: Engine) -> None:
    patient, _ = await _visit(database, clinic)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R']::varchar[] "
                       "WHERE id = :p"), {"p": patient.id})

    def denials() -> int:
        n: int = _rows(admin_engine, "SELECT count(*) AS n FROM audit.audit_event WHERE "
                       "patient_id = :p AND action = 'access-denied'", p=patient.id)[0].n
        return n

    for read in (_timeline(database, clinic, patient.id),
                 _series(database, clinic, patient.id, "4548-4")):
        with pytest.raises(Forbidden) as refused:
            await read
        assert refused.value.code == "break-glass-required"
    assert denials() == 2                                   # core's check audits each refusal
    now = dt.datetime.now(dt.UTC)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO audit.break_glass_access (id, tenant_id, patient_id, "
                       "user_id, reason_code, granted_at, expires_at) VALUES (:i, :t, :p, :u, "
                       "'emergency-care', :g, :e)"),
                  {"i": uuid.uuid4(), "t": clinic["tenant"], "p": patient.id,
                   "u": clinic["user"], "g": now - dt.timedelta(minutes=1),
                   "e": now + dt.timedelta(hours=4)})
    found = await _timeline(database, clinic, patient.id)
    assert [i.kind for i in found.items] == ["encounter"]
    assert denials() == 2


async def test_a_merged_chart_reads_as_one(database: Database, clinic: dict[str, Any]) -> None:
    keep, gone, dup = await _pair(database, clinic)
    async with session(database, clinic) as s:
        old = await STORE.create_problem(s, fs.ProblemIn(patient_id=gone, code=DIABETES))
        await s.commit()
    await _merge(database, clinic, dup, keep)
    found = await _timeline(database, clinic, keep)
    assert set(found.chart_patient_ids) == {keep, gone}
    assert old.id in _ids(found)


async def test_kinds_the_user_may_not_read_are_left_out(database: Database,
                                                        clinic: dict[str, Any]) -> None:
    patient, _ = await _visit(database, clinic)
    desk = _user(clinic, frozenset({"FD"}))
    found = await _timeline(database, clinic, patient.id, user=desk)
    assert (found.items, set(found.left_out)) == ((), set(tl.KINDS))
    with pytest.raises(Forbidden):
        await _series(database, clinic, patient.id, "4548-4", user=desk)


# ====================================================================== what never shows
async def test_entered_in_error_drafts_and_psy_never_show(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    pid = patient.id
    async with session(database, clinic) as s:
        wrong = await STORE.create_problem(s, fs.ProblemIn(patient_id=pid, code=DIABETES))
        await STORE.problem_entered_in_error(s, wrong.id, WHY)
        psy_problem = await STORE.create_problem(s, fs.ProblemIn(
            patient_id=pid, code=fs.Coded(system=systems.ICD10CM, code="F32.9")))
        kept = await STORE.create_problem(s, fs.ProblemIn(
            patient_id=pid, code=DIABETES, clinical_status="resolved", onset="2015-03",
            abatement="2016"))
        bad_allergy = await STORE.create_allergy(s, fs.AllergyIn(
            patient_id=pid, code=fs.Coded(text="Peanut")))
        await STORE.allergy_entered_in_error(s, bad_allergy.id, WHY)
        (bad_vital,) = await STORE.record_vitals(s, pid, enc.id, (
            fs.VitalIn("heart-rate", value=fs.Measured(Decimal(70), "/min")),),
            effective_at=NOW + dt.timedelta(minutes=5))
        await STORE.vital_entered_in_error(s, bad_vital.id, WHY)
        draft = await STORE.create_prescription(s, _prescription(pid, enc.id,
                                                                 _pharmacy(admin_engine)))
        await s.commit()
    psy_report, (psy_lab,) = await _lab(database, clinic, admin_engine, pid, enc.id, NOW,
                                        _hba1c("4548-4", "6.0", "H"))
    _label(admin_engine, "condition", psy_problem.id, ["PSY"])
    _label(admin_engine, "diagnostic_report", psy_report, ["PSY"])
    _, (labelled,) = await _lab(database, clinic, admin_engine, pid, enc.id,
                                NOW + dt.timedelta(minutes=1), _hba1c("4548-4", "6.2", "H"))
    _label(admin_engine, "observation", labelled, ["PSY"])

    found = await _timeline(database, clinic, pid)
    assert set(_ids(found)) == {enc.id, kept.id}
    problem = next(i for i in found.items if i.resource_id == kept.id)
    assert isinstance(problem, tl.Problem)
    assert (problem.onset, problem.abatement, problem.end_date) == (
        "2015-03", "2016", dt.datetime(2016, 12, 31, tzinfo=dt.UTC))
    assert {wrong.id, psy_problem.id, bad_allergy.id, bad_vital.id, draft.id, psy_lab,
            labelled}.isdisjoint(_ids(found))
    assert not (await _series(database, clinic, pid, "4548-4")).points


async def test_a_labelled_result_shows_to_the_care_team_and_psy_sud_eth_to_no_one(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    pid = patient.id

    async def lab(minutes: int) -> tuple[uuid.UUID, uuid.UUID]:
        report, (obs,) = await _lab(database, clinic, admin_engine, pid, enc.id,
                                    NOW + dt.timedelta(minutes=minutes),
                                    _hba1c("4548-4", "6.1", "H"))
        return report, obs

    _, plain = await lab(1)
    labelled = {}
    for n, label in enumerate(("HIV", "R", "SUD", "ETH", "PSY"), start=2):
        _, labelled[label] = await lab(n)
        _label(admin_engine, "observation", labelled[label], [label])
    cel_report, labelled["CEL"] = await lab(9)            # labelled through its report
    _label(admin_engine, "diagnostic_report", cel_report, ["CEL"])

    async def seen() -> tuple[set[uuid.UUID], set[uuid.UUID]]:
        found = await _timeline(database, clinic, pid)
        series = await _series(database, clinic, pid, "4548-4")
        return ({i.resource_id for i in found.items if i.kind == "result"},
                {p.observation_id for p in series.points})

    assert await seen() == ({plain}, {plain})              # not on the care team
    care_team(admin_engine, clinic, pid)
    shown = {plain, labelled["HIV"], labelled["R"], labelled["CEL"]}
    assert await seen() == (shown, shown)                   # never SUD, ETH or PSY


async def test_a_break_glass_grant_opens_labelled_results_but_never_psy_sud_or_eth(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """D141 through core's rule (#793): a current grant on an ordinary chart opens its
    labelled records as the care team would; PSY, SUD and ETH stay closed."""
    patient, enc = await _visit(database, clinic)
    pid = patient.id

    async def lab(minutes: int) -> uuid.UUID:
        _, (obs,) = await _lab(database, clinic, admin_engine, pid, enc.id,
                               NOW + dt.timedelta(minutes=minutes), _hba1c("4548-4", "6.1", "H"))
        return obs

    plain = await lab(1)
    labelled = {}
    for n, label in enumerate(("HIV", "SEX", "SUD", "ETH", "PSY"), start=2):
        labelled[label] = await lab(n)
        _label(admin_engine, "observation", labelled[label], [label])

    async def seen() -> set[uuid.UUID]:
        found = await _timeline(database, clinic, pid)
        return {i.resource_id for i in found.items if i.kind == "result"}

    assert await seen() == {plain}                          # no grant, not on the care team
    now = dt.datetime.now(dt.UTC)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO audit.break_glass_access (id, tenant_id, patient_id, "
                       "user_id, reason_code, granted_at, expires_at) VALUES (:i, :t, :p, :u, "
                       "'emergency-care', :g, :e)"),
                  {"i": uuid.uuid4(), "t": clinic["tenant"], "p": pid, "u": clinic["user"],
                   "g": now - dt.timedelta(minutes=1), "e": now + dt.timedelta(hours=4)})
    assert await seen() == {plain, labelled["HIV"], labelled["SEX"]}


async def _visit_of(database: Database, clinic: dict[str, Any], patient: uuid.UUID
                   ) -> tuple[uuid.UUID, fs.Written]:
    """A second visit for an existing patient, an hour after the first."""
    async with session(database, clinic) as s:
        enc = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=clinic["facility"],
            started_at=NOW + dt.timedelta(hours=1),
            participants=(fs.ParticipantIn(practitioner_id=clinic["practitioner"]),),
            reasons=(fs.Coded(text="Follow-up"),)))
        await s.commit()
    return patient, enc


async def test_every_kind_follows_the_label_list(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """Visits (with their reasons), problems, medications, allergies and vaccines follow the
    same list as lab results: a label shows to the care team, SUD and ETH to no one."""
    patient, plain_visit = await _visit(database, clinic)
    pid = patient.id
    _, labelled_visit = await _visit_of(database, clinic, pid)
    async with session(database, clinic) as s:
        rows = {}
        for n, label in enumerate(("HIV", "SUD", "ETH")):
            rows[("problem", label)] = (await STORE.create_problem(s, fs.ProblemIn(
                patient_id=pid, code=DIABETES, onset=f"201{n}"))).id
            rows[("medication", label)] = (await STORE.record_medication(s, fs.MedicationIn(
                patient_id=pid, medication=METFORMIN))).id
            rows[("allergy", label)] = (await STORE.create_allergy(s, fs.AllergyIn(
                patient_id=pid, code=fs.Coded(text=f"Synthetic allergen {n}")))).id
            shot = Immunization(status="completed", vaccine_code_system=systems.CVX,
                                vaccine_code_code="140", vaccine_code_display="Influenza",
                                patient_id=pid, primary_source=True,
                                occurrence_date_time=NOW - dt.timedelta(days=30 + n))
            s.add(shot)
            await s.flush()
            rows[("immunization", label)] = shot.id
        await s.commit()
    tables = {"problem": "condition", "medication": "medication_request",
              "allergy": "allergy_intolerance", "immunization": "immunization"}
    for (kind, label), row_id in rows.items():
        _label(admin_engine, tables[kind], row_id, [label])
    _label(admin_engine, "encounter", labelled_visit.id, ["HIV"])

    async def seen() -> set[uuid.UUID]:
        return set(_ids(await _timeline(database, clinic, pid)))

    hiv = {row_id for (_, label), row_id in rows.items() if label == "HIV"}
    closed = {row_id for (_, label), row_id in rows.items() if label != "HIV"}
    first = await seen()
    assert plain_visit.id in first
    assert first.isdisjoint(hiv | closed | {labelled_visit.id})    # not on the care team
    care_team(admin_engine, clinic, pid)
    second = await seen()
    assert hiv | {labelled_visit.id, plain_visit.id} <= second
    assert second.isdisjoint(closed)                                # never SUD or ETH


async def test_a_preliminary_result_shows_only_once_final(
        database: Database, clinic: dict[str, Any]) -> None:
    patient, enc = await _visit(database, clinic)
    at = NOW + dt.timedelta(minutes=30)
    async with session(database, clinic) as s:
        obs = Observation(status="preliminary", code_system=LOINC, code_code="2345-7",
                          code_display="Glucose [Mass/volume] in Serum or Plasma",
                          subject_patient_id=patient.id, encounter_id=enc.id,
                          effective_date_time=at, value_quantity_value=Decimal(180),
                          value_quantity_unit="mg/dL", value_quantity_system=systems.UCUM,
                          value_quantity_code="mg/dL")
        obs.category = [ObservationCategory(category_system=systems.OBSERVATION_CATEGORY,
                                            category_code="laboratory")]
        s.add(obs)
        await s.flush()
        report = DiagnosticReport(status="preliminary", code_system=LOINC, code_code="2345-7",
                                  subject_patient_id=patient.id, encounter_id=enc.id,
                                  effective_date_time=at)
        report.category = [DiagnosticReportCategory(category_system=systems.V2_0074,
                                                     category_code="LAB")]
        report.result = [DiagnosticReportResult(observation_id=obs.id, sequence=1)]
        s.add(report)
        await s.commit()

    async def results() -> list[uuid.UUID]:
        found = await _timeline(database, clinic, patient.id)
        return [i.resource_id for i in found.items if i.kind == "result"]

    assert await results() == []
    async with session(database, clinic) as s:                 # final, in a preliminary report
        await s.execute(text("UPDATE clinical.observation SET status = 'final', issued = now() "
                             "WHERE id = :o"), {"o": obs.id})
        await s.commit()
    assert await results() == []
    async with session(database, clinic) as s:
        await s.execute(text("UPDATE clinical.diagnostic_report SET status = 'final', "
                             "issued = now() WHERE id = :r"), {"r": report.id})
        await s.commit()
    assert await results() == [obs.id]
    (point,) = (await _series(database, clinic, patient.id, "2345-7")).points
    assert (point.observation_id, point.report_id, point.value) == (obs.id, report.id,
                                                                    Decimal(180))


def test_results_shown_are_the_portals() -> None:
    assert tl.RESULT_STATUSES == tuple(s.strip(" '") for s in PORTAL_RESULT_STATUSES.split(","))


# ====================================================================== lab series, window
async def test_a_series_is_oldest_first_with_ranges_flags_and_aliases(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    pid = patient.id
    days = [NOW - dt.timedelta(days=d) for d in (200, 100, 10)]
    _, (newest,) = await _lab(database, clinic, admin_engine, pid, enc.id, days[2],
                              _hba1c("4548-4", "6.8", "H"))
    _, (oldest, glucose) = await _lab(
        database, clinic, admin_engine, pid, enc.id, days[0], _hba1c("4548-4", "8.1", "H"),
        fs.ResultIn(code=fs.Coded(system=LOINC, code="2345-7", display="Glucose"),
                    value=fs.Measured(Decimal(99), "mg/dL"), low=Decimal(70),
                    high=Decimal(99), flag="N"))
    report, (middle,) = await _lab(database, clinic, admin_engine, pid, enc.id, days[1],
                                   _hba1c("17856-6", "5.4", "N"))

    series = await _series(database, clinic, pid, "17856-6")
    assert (series.codes, series.display) == (
        ("17856-6", "4548-4", "4549-2"), "Hemoglobin A1c/Hemoglobin.total in Blood")
    assert [(p.observation_id, p.code, p.value, p.unit, p.low, p.high, p.flag, p.date)
            for p in series.points] == [
        (oldest, "4548-4", Decimal("8.1"), "%", Decimal("4.0"), Decimal("5.6"), "H", days[0]),
        (middle, "17856-6", Decimal("5.4"), "%", Decimal("4.0"), Decimal("5.6"), "N", days[1]),
        (newest, "4548-4", Decimal("6.8"), "%", Decimal("4.0"), Decimal("5.6"), "H", days[2])]
    assert series.points[1].report_id == report
    recent = await _series(database, clinic, pid, "4548-4", since=days[1].date())
    assert [p.observation_id for p in recent.points] == [middle, newest]
    (only,) = (await _series(database, clinic, pid, "2345-7")).points
    assert (only.observation_id, only.low, only.high) == (glucose, Decimal(70), Decimal(99))


async def test_the_window_keeps_what_overlaps_it(database: Database, clinic: dict[str, Any],
                                                 admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        ongoing = await STORE.create_problem(s, fs.ProblemIn(patient_id=patient.id,
                                                             code=DIABETES, onset="2019"))
        over = await STORE.create_problem(s, fs.ProblemIn(
            patient_id=patient.id, code=fs.Coded(system=systems.ICD10CM, code="J45.909"),
            clinical_status="resolved", onset="2010", abatement="2012"))
        await s.commit()
    _, (lab,) = await _lab(database, clinic, admin_engine, patient.id, enc.id,
                           NOW - dt.timedelta(days=60), _hba1c("4548-4", "6.0", "H"))
    window = await _timeline(database, clinic, patient.id, since=NOW - dt.timedelta(days=30),
                             until=NOW.date() + dt.timedelta(days=1))
    assert set(_ids(window)) == {enc.id, ongoing.id}
    before = await _timeline(database, clinic, patient.id, until=dt.date(2015, 1, 1))
    assert set(_ids(before)) == {over.id}
    assert lab in _ids(await _timeline(database, clinic, patient.id))
