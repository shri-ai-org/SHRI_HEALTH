"""Migration 0034: the care-gap rules and admin.care_gaps(), as shri_app on a live database.

A patient with type 2 diabetes gets the diabetes rules and the preventive rules of her age, each
met, due, overdue or unknown from her own records (labs filed through record_order and
record_report, vitals through record_vitals); a patient without diabetes gets only the
preventive rules of her age. Entered-in-error and preliminary results never count, and another
clinic sees nothing. Every result has a reason and typed records (contract #493), and a rule code
outside the contract's pattern is refused. Given the asker, a gap resting on a record with a
sensitivity label is left out whole unless the asker is on the care team, and always for PSY,
SUD and ETH. Synthetic data only.
"""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DataError, IntegrityError, ProgrammingError

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.care_gaps import CareGap, RecordRef, care_gaps
from app.db.models import MAPPERS, systems
from app.db.models.admin.practice import PLATFORM_CARE_GAP_RULES
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import STORE, _create, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility
from app.db.tests.test_labelled_records import care_team, user

__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name
pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

M = MAPPERS
ZONE = ZoneInfo("America/New_York")             # the test clinic's (admin.tenant's default)
NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)
TODAY = NOW.astimezone(ZONE).date()
DIABETES = fs.Coded(systems.ICD10CM, "E11.9", "Type 2 diabetes mellitus without complications")
SELF_REVIEWED = "self-reviewed from public sources on 2026-12-01; not a clinician review"
DIABETES_RULES = {"diabetes-hba1c", "diabetes-urine-acr", "diabetes-kidney-function",
                  "diabetes-eye-exam", "diabetes-foot-exam", "diabetes-lipids",
                  "diabetes-blood-pressure"}


def _loinc(code: str, display: str) -> fs.Coded:
    return fs.Coded(systems.LOINC, code, display)


HBA1C = _loinc("4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood")
LIPIDS = _loinc("57698-3", "Lipid panel with direct LDL - Serum or Plasma")
LDL = _loinc("18262-6", "Cholesterol in LDL [Mass/volume] in Serum or Plasma by Direct assay")
ACR = _loinc("9318-7", "Albumin/Creatinine [Mass Ratio] in Urine")
FIT = _loinc("29771-3", "Hemoglobin [Presence] in Stool from gastrointestinal lower by "
                        "Immunoassay")


def _obs(*ids: uuid.UUID) -> tuple[RecordRef, ...]:
    return tuple(RecordRef("Observation", i) for i in ids)


def _day(ts: dt.datetime) -> dt.date:
    return ts.astimezone(ZONE).date()


def _plus_months(day: dt.date, months: int) -> dt.date:
    """As PostgreSQL adds a month interval: the same day, or the month's last."""
    year, month = divmod(day.month - 1 + months, 12)
    for d in range(day.day, 27, -1):
        try:
            return day.replace(year=day.year + year, month=month + 1, day=d)
        except ValueError:
            continue
    return day.replace(year=day.year + year, month=month + 1)


def _organization(admin_engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    with admin_engine.connect() as c:
        org: uuid.UUID = c.execute(text("SELECT id FROM clinical.organization "
                                        "WHERE tenant_id = :t LIMIT 1"), {"t": tenant}).scalar_one()
    return org


async def _patient(database: Database, clinic: dict[str, Any], born: dt.date,
                   diabetic: bool = False) -> tuple[uuid.UUID, uuid.UUID]:
    """A patient born on ``born``, with a visit (in progress) and, if ``diabetic``, type 2
    diabetes on the problem list."""
    patient = await _create(database, clinic, birth_date=born)
    async with session(database, clinic) as s:
        enc = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient.id, facility_id=clinic["facility"], status="in-progress",
            started_at=NOW - dt.timedelta(days=400),
            participants=(fs.ParticipantIn(practitioner_id=clinic["practitioner"]),)))
        if diabetic:
            await STORE.create_problem(s, fs.ProblemIn(patient_id=patient.id, code=DIABETES))
        await s.commit()
    return patient.id, enc.id


async def _lab(database: Database, clinic: dict[str, Any], org: uuid.UUID, patient: uuid.UUID,
               enc: uuid.UUID, report: fs.Coded, result: fs.Coded, value: str, unit: str,
               at: dt.datetime) -> uuid.UUID:
    """A final lab report with one result, collected at ``at``; returns the result's ID."""
    async with session(database, clinic) as s:
        order = await STORE.record_order(s, fs.OrderIn(
            patient_id=patient, encounter_id=enc, code=report, category="laboratory",
            requester_practitioner_id=clinic["practitioner"], signed_at=at))
        written = await STORE.record_report(s, fs.ReportIn(
            patient_id=patient, encounter_id=enc, order_id=order.id, category="LAB",
            code=report, effective=at, issued=at + dt.timedelta(hours=4),
            performer_organization_id=org,
            results=(fs.ResultIn(result, fs.Measured(Decimal(value), unit)),)))
        result_id: uuid.UUID = (await s.execute(text(
            "SELECT observation_id FROM clinical.diagnostic_report_result "
            "WHERE diagnostic_report_id = :r"), {"r": written.id})).scalar_one()
        await s.commit()
    return result_id


async def _gaps(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                as_of: dt.date | None = TODAY) -> dict[str, CareGap]:
    async with session(database, clinic) as s:
        return {g.rule_code: g for g in await care_gaps(s, patient, as_of)}


async def test_a_diabetic_patients_gaps_from_her_own_records(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    patient, enc = await _patient(database, clinic, dt.date(1955, 5, 1), diabetic=True)
    a1c_at = NOW - dt.timedelta(days=90)                   # 3 months ago: met
    a1c = await _lab(database, clinic, org, patient, enc, HBA1C, HBA1C, "7.1", "%", a1c_at)
    lipid_at = NOW - dt.timedelta(days=608)                # 20 months ago: overdue
    await _lab(database, clinic, org, patient, enc, LIPIDS, LDL, "96", "mg/dL", lipid_at)
    acr_at = NOW - dt.timedelta(days=350)                  # 11.5 months ago: due
    acr = await _lab(database, clinic, org, patient, enc, ACR, ACR, "18", "mg/g", acr_at)
    fit_at = NOW - dt.timedelta(days=100)                  # FIT, the screening's alternative
    fit = await _lab(database, clinic, org, patient, enc, FIT, FIT, "0", "{presence}", fit_at)
    foot_at = NOW - dt.timedelta(days=30)
    async with session(database, clinic) as s:
        foot = M["procedure"](status="completed", code_system=systems.SNOMED,
                              code_code="401191002", code_display="Diabetic foot examination",
                              subject_patient_id=patient, encounter_id=enc,
                              performed_date_time=foot_at)
        flu = M["immunization"](status="completed", vaccine_code_system=systems.CVX,
                                vaccine_code_code="150", patient_id=patient,
                                occurrence_date_time=NOW - dt.timedelta(days=400))
        # A pneumococcal dose the patient remembers, with no date: can't be read.
        pneumo = M["immunization"](status="completed", vaccine_code_system=systems.CVX,
                                   vaccine_code_code="33", patient_id=patient,
                                   occurrence_string="as an adult, year not known",
                                   primary_source=False)
        s.add_all([foot, flu, pneumo])
        await s.commit()

    gaps = await _gaps(database, clinic, patient)
    assert set(gaps) == DIABETES_RULES | {"influenza-vaccine", "pneumococcal-vaccine",
                                          "colorectal-cancer-screening"}
    hba1c = gaps["diabetes-hba1c"]
    assert (hba1c.status, hba1c.last_done, hba1c.next_due, hba1c.evidence) == (
        "met", _day(a1c_at), _plus_months(_day(a1c_at), 6), _obs(a1c))
    assert hba1c.status_reason == "done within the interval"         # met has a reason too
    assert hba1c.population_evidence and hba1c.review_status == "to-be-reviewed-by-a-clinician"
    assert {r.resource_type for r in hba1c.population_evidence} == {"Condition"}
    assert hba1c.source_text == ("U.S. Centers for Disease Control and Prevention (CDC); "
                                 + SELF_REVIEWED)
    lipids = gaps["diabetes-lipids"]
    assert (lipids.status, lipids.last_done) == ("overdue", _day(lipid_at))
    eye = gaps["diabetes-eye-exam"]
    assert (eye.status, eye.last_done, eye.next_due, eye.evidence, eye.status_reason) == (
        "overdue", None, None, (), "no matching record")
    urine = gaps["diabetes-urine-acr"]
    assert (urine.status, urine.last_done, urine.next_due, urine.evidence) == (
        "due", _day(acr_at), _plus_months(_day(acr_at), 12), _obs(acr))
    assert gaps["diabetes-kidney-function"].status == "overdue"          # never done
    assert (gaps["diabetes-foot-exam"].status, gaps["diabetes-foot-exam"].evidence) == (
        "met", (RecordRef("Procedure", foot.id),))
    assert (gaps["influenza-vaccine"].status, gaps["influenza-vaccine"].evidence) == (
        "overdue", (RecordRef("Immunization", flu.id),))
    assert (gaps["pneumococcal-vaccine"].status, gaps["pneumococcal-vaccine"].status_reason) == (
        "unknown", "a matching record has no readable date")
    screening = gaps["colorectal-cancer-screening"]                      # FIT, not colonoscopy
    assert (screening.status, screening.evidence, screening.next_due) == (
        "met", _obs(fit), _plus_months(_day(fit_at), 12))
    pressure = gaps["diabetes-blood-pressure"]
    assert (pressure.status, pressure.status_reason) == ("overdue", "no reading in the window")
    assert all(g.status_reason for g in gaps.values())                  # never NULL or empty

    # Blood pressure at every finished visit in the last 6 months: one visit has one, a later
    # one doesn't. A visit 7 months ago without one is outside the window.
    async with session(database, clinic) as s:
        old = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=clinic["facility"], status="in-progress",
            started_at=NOW - dt.timedelta(days=213)))
        await STORE.set_encounter_status(s, old.id, "finished",
                                         at=NOW - dt.timedelta(days=213, minutes=-30))
        visit = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=clinic["facility"], status="in-progress",
            started_at=NOW - dt.timedelta(days=20)))
        await STORE.record_vitals(s, patient, visit.id, (fs.VitalIn(
            "blood-pressure", systolic=fs.Measured(Decimal(128), "mm[Hg]"),
            diastolic=fs.Measured(Decimal(82), "mm[Hg]")),),
            effective_at=NOW - dt.timedelta(days=20))
        await STORE.set_encounter_status(s, visit.id, "finished",
                                         at=NOW - dt.timedelta(days=20, minutes=-30))
        await s.commit()
    pressure = (await _gaps(database, clinic, patient))["diabetes-blood-pressure"]
    assert (pressure.status, pressure.status_reason) == (
        "met", "a reading at every finished visit in the window")
    assert [r.resource_type for r in pressure.evidence] == ["Observation"]
    async with session(database, clinic) as s:
        second = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=clinic["facility"], status="in-progress",
            started_at=NOW - dt.timedelta(days=10)))
        await STORE.set_encounter_status(s, second.id, "finished",
                                         at=NOW - dt.timedelta(days=10))
        await s.commit()
    pressure = (await _gaps(database, clinic, patient))["diabetes-blood-pressure"]
    assert (pressure.status, pressure.status_reason) == (
        "overdue", "1 finished visit(s) without a reading")

    # Asked about an earlier day, the same records give that day's answer.
    earlier = await _gaps(database, clinic, patient, _day(acr_at) + dt.timedelta(days=1))
    assert earlier["diabetes-urine-acr"].status == "met"
    assert earlier["diabetes-hba1c"].status == "overdue"                 # not done yet then
    # No date: today in the clinic's time zone.
    assert (await _gaps(database, clinic, patient, None))["diabetes-urine-acr"].status == "due"


async def test_entered_in_error_and_preliminary_results_never_count(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    patient, enc = await _patient(database, clinic, dt.date(1960, 1, 15), diabetic=True)
    kept_at = NOW - dt.timedelta(days=250)                  # past 6 months: overdue
    kept = await _lab(database, clinic, org, patient, enc, HBA1C, HBA1C, "7.4", "%", kept_at)
    wrong = await _lab(database, clinic, org, patient, enc, HBA1C, HBA1C, "6.2", "%",
                       NOW - dt.timedelta(days=10))
    async with session(database, clinic) as s:
        await s.execute(text("UPDATE clinical.observation SET status = 'entered-in-error' "
                             "WHERE id = :i"), {"i": wrong})
        pending = M["observation"](status="preliminary", code_system=systems.LOINC,
                                   code_code=HBA1C.code, code_display=HBA1C.display,
                                   subject_patient_id=patient, encounter_id=enc,
                                   effective_date_time=NOW - dt.timedelta(days=5),
                                   value_quantity_value=Decimal("6.0"),
                                   value_quantity_unit="%", value_quantity_code="%",
                                   value_quantity_system=systems.UCUM)
        pending.category = [M["observation_category"](
            category_system=systems.OBSERVATION_CATEGORY, category_code="laboratory")]
        s.add(pending)
        await s.commit()
    hba1c = (await _gaps(database, clinic, patient))["diabetes-hba1c"]
    assert (hba1c.status, hba1c.last_done, hba1c.evidence) == (
        "overdue", _day(kept_at), _obs(kept))


async def test_without_diabetes_only_the_preventive_rules_of_her_age(
        database: Database, clinic: dict[str, Any]) -> None:
    patient, _ = await _patient(database, clinic, dt.date(1984, 3, 9))      # 42
    async with session(database, clinic) as s:                # a diabetes entry made in error
        wrong = await STORE.create_problem(s, fs.ProblemIn(patient_id=patient, code=DIABETES))
        await STORE.problem_entered_in_error(s, wrong.id, fs.Reason(text="wrong chart"))
        await s.commit()
    gaps = await _gaps(database, clinic, patient)
    assert set(gaps) == {"influenza-vaccine"}
    assert (gaps["influenza-vaccine"].status, gaps["influenza-vaccine"].population_evidence) == (
        "overdue", ())
    older, _ = await _patient(database, clinic, dt.date(1958, 6, 1))        # 68
    assert set(await _gaps(database, clinic, older)) == {
        "influenza-vaccine", "pneumococcal-vaccine", "colorectal-cancer-screening"}
    # Pneumococcal from 50 (CDC adult schedule notes, 2025): not at 49, yes at 55.
    under, _ = await _patient(database, clinic, TODAY - dt.timedelta(days=18080))  # 49.5
    assert set(await _gaps(database, clinic, under)) == {
        "influenza-vaccine", "colorectal-cancer-screening"}
    fifty_five, _ = await _patient(database, clinic, TODAY - dt.timedelta(days=20272))  # 55.5
    assert set(await _gaps(database, clinic, fifty_five)) == {
        "influenza-vaccine", "pneumococcal-vaccine", "colorectal-cancer-screening"}


def _label(admin: Engine, table: str, row_id: uuid.UUID, labels: list[str]) -> None:
    """A record's security labels, set as the superuser around the final-record guards (a label
    arrives with the record in real use)."""
    with admin.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(f"UPDATE clinical.{table} SET meta_security = "  # noqa: S608 (test table)
                       "CAST(:l AS varchar[]) WHERE id = :i"), {"l": labels, "i": row_id})


async def _report_of(database: Database, clinic: dict[str, Any], result: uuid.UUID
                     ) -> uuid.UUID:
    """The report a result is in."""
    async with session(database, clinic) as s:
        report: uuid.UUID = (await s.execute(text(
            "SELECT diagnostic_report_id FROM clinical.diagnostic_report_result "
            "WHERE observation_id = :o"), {"o": result})).scalar_one()
    return report


async def test_a_gap_resting_on_a_labelled_record_is_left_out_whole(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    patient, enc = await _patient(database, clinic, dt.date(1955, 5, 1), diabetic=True)
    a1c = await _lab(database, clinic, org, patient, enc, HBA1C, HBA1C, "7.1", "%",
                     NOW - dt.timedelta(days=90))
    acr = await _lab(database, clinic, org, patient, enc, ACR, ACR, "18", "mg/g",
                     NOW - dt.timedelta(days=350))
    async with session(database, clinic) as s:
        flu = M["immunization"](status="completed", vaccine_code_system=systems.CVX,
                                vaccine_code_code="150", patient_id=patient,
                                occurrence_date_time=NOW - dt.timedelta(days=400))
        s.add(flu)
        await s.commit()
    acr_report = await _report_of(database, clinic, acr)
    every = await _gaps(database, clinic, patient)

    async def asked() -> dict[str, CareGap]:
        async with session(database, clinic) as s:
            return {g.rule_code: g for g in await care_gaps(s, patient, TODAY,
                                                            user=user(clinic))}

    assert await asked() == every                             # nothing labelled yet
    _label(admin_engine, "observation", a1c, ["HIV"])
    _label(admin_engine, "diagnostic_report", acr_report, ["SOC"])   # the result's report
    _label(admin_engine, "immunization", flu.id, ["R"])
    assert await _gaps(database, clinic, patient) == every    # without the asker: unchanged
    hidden = {"diabetes-hba1c", "diabetes-urine-acr", "influenza-vaccine"}
    assert await asked() == {k: g for k, g in every.items() if k not in hidden}
    care_team(admin_engine, clinic, patient)
    assert await asked() == every                             # the care team sees them all

    (condition,) = {r.resource_id for r in every["diabetes-hba1c"].population_evidence}
    for label in ("PSY", "SUD", "ETH"):                       # never, care team included
        _label(admin_engine, "observation", a1c, [label])
        _label(admin_engine, "condition", condition, [])
        assert set(await asked()) == set(every) - {"diabetes-hba1c"}, label
        _label(admin_engine, "observation", a1c, [])
        _label(admin_engine, "condition", condition, [label])  # the diabetes problem itself
        assert set(await asked()) == set(every) - DIABETES_RULES, label


async def test_another_clinic_sees_nothing(database: Database, clinic: dict[str, Any],
                                           admin_engine: Engine) -> None:
    patient, _ = await _patient(database, clinic, dt.date(1955, 5, 1), diabetic=True)
    assert await _gaps(database, clinic, patient)
    other = make_tenant(admin_engine)
    async with database.tenant_session(other, uuid.uuid4()) as s:
        assert await care_gaps(s, patient, TODAY) == []
    async with session(database, clinic) as s:                 # a patient that doesn't exist
        assert await care_gaps(s, uuid.uuid4(), TODAY) == []


async def test_typed_evidence_for_each_measure_kind(
        database: Database, clinic: dict[str, Any]) -> None:
    """Contract #493's CareGapRecordRef: each record comes back with its FHIR resource type, and
    every status, met included, with a reason."""
    patient, enc = await _patient(database, clinic, dt.date(1960, 2, 10), diabetic=True)
    colonoscopy_at = NOW - dt.timedelta(days=730)              # procedure, 10-year interval
    eye_at = NOW - dt.timedelta(days=60)                       # exam, recorded as a finding
    async with session(database, clinic) as s:
        colonoscopy = M["procedure"](status="completed", code_system=systems.SNOMED,
                                     code_code="73761001", code_display="Colonoscopy",
                                     subject_patient_id=patient, encounter_id=enc,
                                     performed_date_time=colonoscopy_at)
        eye = M["observation"](status="final", code_system=systems.LOINC, code_code="71490-7",
                               code_display="Diabetic retinopathy finding",
                               subject_patient_id=patient, encounter_id=enc,
                               effective_date_time=eye_at, value_string="no retinopathy")
        pneumo = M["immunization"](status="completed", vaccine_code_system=systems.CVX,
                                   vaccine_code_code="215", patient_id=patient,
                                   occurrence_date_time=NOW - dt.timedelta(days=300))
        s.add_all([colonoscopy, eye, pneumo])
        visit = await STORE.create_encounter(s, fs.EncounterIn(
            patient_id=patient, facility_id=clinic["facility"], status="in-progress",
            started_at=NOW - dt.timedelta(days=15)))
        await STORE.record_vitals(s, patient, visit.id, (fs.VitalIn(
            "blood-pressure", systolic=fs.Measured(Decimal(124), "mm[Hg]"),
            diastolic=fs.Measured(Decimal(80), "mm[Hg]")),),
            effective_at=NOW - dt.timedelta(days=15))
        await STORE.set_encounter_status(s, visit.id, "finished",
                                         at=NOW - dt.timedelta(days=15, minutes=-30))
        condition: uuid.UUID = (await s.execute(text(
            "SELECT id FROM clinical.condition WHERE subject_patient_id = :p"),
            {"p": patient})).scalar_one()
        await s.commit()

    gaps = await _gaps(database, clinic, patient)
    screening = gaps["colorectal-cancer-screening"]                   # procedure
    assert (screening.status, screening.status_reason, screening.evidence) == (
        "met", "done within the interval", (RecordRef("Procedure", colonoscopy.id),))
    assert screening.population_evidence == ()                        # an age-only rule
    eye_exam = gaps["diabetes-eye-exam"]                              # exam, as an Observation
    assert (eye_exam.status, eye_exam.status_reason, eye_exam.evidence) == (
        "met", "done within the interval", _obs(eye.id))
    assert eye_exam.population_evidence == (RecordRef("Condition", condition),)
    pneumococcal = gaps["pneumococcal-vaccine"]                       # immunization, once
    assert (pneumococcal.status, pneumococcal.status_reason, pneumococcal.evidence) == (
        "met", "done once; no repeat is needed", (RecordRef("Immunization", pneumo.id),))
    pressure = gaps["diabetes-blood-pressure"]                        # vital-each-visit
    assert pressure.status == "met" and len(pressure.evidence) == 1
    assert pressure.evidence[0].resource_type == "Observation"
    hba1c = gaps["diabetes-hba1c"]                                    # lab, never done
    assert (hba1c.status, hba1c.status_reason, hba1c.evidence) == (
        "overdue", "no matching record", ())
    for gap in gaps.values():
        assert gap.status_reason, gap.rule_code
        assert {r.resource_type for r in gap.evidence} <= {
            "Observation", "Procedure", "Immunization"}, gap.rule_code
        assert {r.resource_type for r in gap.population_evidence} <= {"Condition"}, gap.rule_code


async def test_a_chart_without_a_date_of_birth_is_unknown_with_a_reason(
        database: Database, clinic: dict[str, Any]) -> None:
    patient = await _create(database, clinic, birth_date=None)   # an imported chart, say
    async with session(database, clinic) as s:
        await STORE.create_problem(s, fs.ProblemIn(patient_id=patient.id, code=DIABETES))
        await s.commit()
    gaps = await _gaps(database, clinic, patient.id)
    assert gaps["influenza-vaccine"].status == "unknown"
    assert gaps["influenza-vaccine"].status_reason == "the chart has no date of birth"
    assert gaps["influenza-vaccine"].evidence == ()
    assert all(g.status_reason for g in gaps.values())


_INSERT_RULE = text(
    "INSERT INTO admin.care_gap_rule (id, code, name, description, population_min_age_years, "
    "measure_kind, measure_codes, interval_months, source_text, source_citation) VALUES "
    "(gen_random_uuid(), :code, 'Synthetic rule', 'A synthetic rule for a test.', 18, 'lab', "
    "ARRAY['http://loinc.org|4548-4'], 12, :text, :citation)")


@pytest.mark.parametrize("code", ["Diabetes-hba1c", "-diabetes", "d", "diabetes_hba1c",
                                  "diabetes hba1c", "a" * 65])
def test_a_rule_code_outside_the_contracts_pattern_is_refused(
        admin_engine: Engine, code: str) -> None:
    """Contract #493's ruleId: ^[a-z0-9][a-z0-9-]{1,63}$, at most 64 characters. Inserted as the
    database owner (no application role may write a rule at all)."""
    with admin_engine.connect() as c, pytest.raises((IntegrityError, DataError)) as refused:
        c.execute(_INSERT_RULE, {"code": code, "text": "Synthetic source",
                                 "citation": "Synthetic citation"})
    assert ("ck_care_gap_rule_code_format" in str(refused.value)
            or "value too long" in str(refused.value))


def test_source_lengths_and_a_good_code_fit_the_contract(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        c.execute(_INSERT_RULE, {"code": "a" * 64, "text": "s" * 200, "citation": "c" * 300})
        c.execute(_INSERT_RULE, {"code": "0-synthetic", "text": "Synthetic source",
                                 "citation": "Synthetic citation"})
        c.rollback()
        for too_long in ({"text": "s" * 201, "citation": "c"},
                         {"text": "s", "citation": "c" * 301}):
            with pytest.raises(DataError, match="value too long"):
                c.execute(_INSERT_RULE, {"code": "synthetic-rule", **too_long})
            c.rollback()


def test_the_function_runs_as_its_caller_with_a_pinned_path(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        row = c.execute(text(
            "SELECT p.prosecdef, p.proconfig, p.provolatile, pg_get_userbyid(p.proowner) AS owner, "
            "p.proacl::text[] AS acl FROM pg_proc p "
            "WHERE p.oid = 'admin.care_gaps(uuid, date)'::regprocedure")).one()
        can = {role: c.execute(text("SELECT has_function_privilege(:r, "
                                    "'admin.care_gaps(uuid, date)', 'EXECUTE')"),
                               {"r": role}).scalar()
               for role in ("shri_app", "shri_portal", "shri_fhir_reader", "shri_integration",
                            "shri_reporting", "shri_public", "shri_maintenance")}
    assert row.prosecdef is False                                   # SECURITY INVOKER
    assert row.proconfig == ["search_path=pg_catalog, pg_temp"]
    assert (row.provolatile, row.owner) == ("s", "shri_migrator")
    assert not any(entry.startswith("=") for entry in row.acl)     # nothing for PUBLIC
    assert can == {"shri_app": True, "shri_portal": False, "shri_fhir_reader": False,
                   "shri_integration": False, "shri_reporting": False, "shri_public": False,
                   "shri_maintenance": False}


def test_no_role_writes_a_rule(admin_engine: Engine, app_engine: Engine) -> None:
    with admin_engine.connect() as c:
        privileges = {(role, p): c.execute(text(
            "SELECT has_table_privilege(:r, 'admin.care_gap_rule', :p)"),
            {"r": role, "p": p}).scalar()
            for role in ("shri_app", "shri_portal", "shri_integration", "shri_fhir_reader")
            for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")}
    assert {k for k, v in privileges.items() if v} == {("shri_app", "SELECT")}
    with app_engine.connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        c.execute(text("UPDATE admin.care_gap_rule SET is_active = false"))


def test_every_platform_rule_is_to_be_reviewed_and_names_its_source(
        app_engine: Engine) -> None:
    with app_engine.connect() as c:                  # read as shri_app, with no clinic set
        rows = c.execute(text("SELECT code, tenant_id, review_status, source_text, "
                              "source_citation, is_active FROM admin.care_gap_rule")).all()
    assert sorted(r.code for r in rows) == sorted(r.code for r in PLATFORM_CARE_GAP_RULES)
    for r in rows:
        assert (r.tenant_id, r.review_status, r.is_active) == (
            None, "to-be-reviewed-by-a-clinician", True), r.code
        assert r.source_text.strip() and r.source_citation.strip(), r.code
        # Contract #493: source text at most 200 characters, citation at most 300.
        assert len(r.source_text) <= 200 and len(r.source_citation) <= 300, r.code
        assert "Diabetes Association" not in r.source_text + r.source_citation, r.code
        assert "pending source" not in r.source_citation, r.code
    sources = {r.code: r.source_text for r in rows}
    cdc = "U.S. Centers for Disease Control and Prevention (CDC)"
    niddk = "NIDDK (U.S. National Institutes of Health)"
    acip = "CDC Advisory Committee on Immunization Practices (ACIP), adult immunization schedule"
    assert sources == {
        "diabetes-hba1c": f"{cdc}; {SELF_REVIEWED}",
        "diabetes-urine-acr": f"{cdc}; {niddk}; {SELF_REVIEWED}",
        "diabetes-kidney-function":
            f"{niddk}; U.S. Food and Drug Administration (FDA); {SELF_REVIEWED}",
        "diabetes-eye-exam": f"{cdc}; {niddk}; {SELF_REVIEWED}",
        "diabetes-foot-exam": f"{cdc}; {SELF_REVIEWED}",
        "diabetes-lipids": f"{cdc}; {SELF_REVIEWED}",
        "diabetes-blood-pressure": f"{cdc}; {SELF_REVIEWED}",
        "influenza-vaccine": acip,
        "pneumococcal-vaccine": f"{acip}; {SELF_REVIEWED}",
        "colorectal-cancer-screening": "U.S. Preventive Services Task Force"}
