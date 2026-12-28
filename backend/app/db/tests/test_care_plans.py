"""Therapy plans (D142, migration 0056) against a live database: the helpers in
``app.db.care_plans`` and the tables' own rules, as shri_app through the core's tenant session.

What it proves: a new plan is a draft with its activities in order, a first version and a
CREATE Provenance; a draft's edit replaces the whole list of activities; the status moves only
by the contract's actions, hold and revoke need a reason, and entered-in-error is final with
its NULLIFY Provenance; nothing but the status changes after the draft, in the helpers and in
the database; each kind of activity carries only its own fields; a linked prescription and the
visit must be the plan's patient's; a plan's labels are its own and its visit's; nothing is
deleted; shri_portal reads nothing; /fhir hides a restricted patient's plans; and one clinic
never sees another's. Every name and drug is synthetic.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.core.db import Database
from app.db import care_plans as cp
from app.db import fhir_store as fs
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_fhir_store_prescriptions import LISINOPRIL
from app.db.tests.test_fhir_store_visits import _facility, _visit

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

STORE = fs.SqlFhirStore()
START = dt.date(2026, 12, 28)
WHY = fs.Reason(text="Written for the wrong patient")
MEDICINE = cp.CarePlanActivityIn(kind="medication", medication=LISINOPRIL, dose="10 mg",
                                 route="By mouth", frequency="Once a day")
PHYSIO = cp.CarePlanActivityIn(kind="session", description="Physiotherapy, gait and balance",
                               session_count=12, repeat_value=1, repeat_unit="week")


def _plan(patient: uuid.UUID, **kw: Any) -> cp.CarePlanIn:
    return cp.CarePlanIn(**{"patient_id": patient,
                            "title": "Secondary stroke prevention and physiotherapy",
                            "start": START, "activities": (MEDICINE, PHYSIO), **kw})


async def _write(database: Database, clinic: dict[str, Any], data: cp.CarePlanIn
                 ) -> fs.Written:
    async with session(database, clinic) as s:
        written = await cp.create_care_plan(s, data)
        await s.commit()
    return written


async def _prescription(database: Database, clinic: dict[str, Any],
                        patient: uuid.UUID) -> uuid.UUID:
    async with session(database, clinic) as s:
        written = await STORE.record_medication(s, fs.MedicationIn(patient, LISINOPRIL))
        await s.commit()
    return written.id


def _activities(admin_engine: Engine, plan: uuid.UUID) -> list[Any]:
    return _rows(admin_engine, "SELECT sequence, detail_kind, detail_status, "
                 "detail_product_code_code, ext_dose, detail_description, detail_scheduled_count, "
                 "detail_scheduled_period, detail_scheduled_period_unit, medication_request_id "
                 "FROM clinical.care_plan_activity WHERE care_plan_id = :p ORDER BY sequence",
                 p=plan)


def _provenance(admin_engine: Engine, plan: uuid.UUID) -> list[str]:
    return [r[0] for r in _rows(
        admin_engine, "SELECT activity_code FROM clinical.provenance WHERE target_id = :p "
        "AND target_resource_type = 'CarePlan' ORDER BY recorded, target_version_id", p=plan)]


async def test_a_new_plan_is_a_draft_with_its_activities_and_a_create_provenance(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id, note="Reviewed with the patient"))
    row = _rows(admin_engine, "SELECT status, intent, title, description, period_start, "
                "period_end, subject_patient_id, meta_version_id, created_by_user_id "
                "FROM clinical.care_plan WHERE id = :i", i=w.id)[0]
    assert tuple(row) == ("draft", "plan", "Secondary stroke prevention and physiotherapy",
                          "Reviewed with the patient", START, None, patient.id, 1,
                          clinic["user"])
    assert [tuple(a) for a in _activities(admin_engine, w.id)] == [
        (0, "MedicationRequest", "not-started", "314076", "10 mg", None, None, None, None,
         None),
        (1, "ServiceRequest", "not-started", None, None, "Physiotherapy, gait and balance", 12,
         1, "wk", None)]
    assert _provenance(admin_engine, w.id) == ["CREATE"]
    history = _rows(admin_engine, "SELECT count(*) FROM clinical.fhir_resource_history "
                    "WHERE resource_type = 'CarePlan' AND resource_id = :i", i=w.id)[0][0]
    assert history == 1


async def test_a_draft_edit_replaces_the_whole_list_and_keeps_the_rest(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id))
    async with session(database, clinic) as s:
        w2 = await cp.update_care_plan(s, w.id, activities=(PHYSIO,),
                                       end=START + dt.timedelta(days=84), if_version=w.version)
        await s.commit()
    assert w2.version > w.version
    assert [a.detail_kind for a in _activities(admin_engine, w.id)] == ["ServiceRequest"]
    row = _rows(admin_engine, "SELECT title, period_end FROM clinical.care_plan WHERE id = :i",
                i=w.id)[0]
    assert tuple(row) == ("Secondary stroke prevention and physiotherapy",
                          START + dt.timedelta(days=84))
    async with session(database, clinic) as s:
        with pytest.raises(fs.StaleVersion):
            await cp.update_care_plan(s, w.id, title="Stale", if_version=w.version)
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidInput, match="end is on or after"):
            await cp.update_care_plan(s, w.id, end=START - dt.timedelta(days=1))
    assert _provenance(admin_engine, w.id) == ["CREATE", "UPDATE"]


async def test_the_status_moves_only_by_the_contracts_actions(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id))
    pause = fs.Reason(text="Admitted to hospital")
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition):
            await cp.change_care_plan_status(s, w.id, "completed")
        with pytest.raises(fs.InvalidInput, match="reason is required"):
            await cp.change_care_plan_status(s, w.id, "on-hold")
    steps: tuple[tuple[cp.Action, fs.Reason | None], ...] = (
        ("active", None), ("on-hold", pause), ("active", None), ("completed", None))
    for status, reason in steps:
        async with session(database, clinic) as s:
            await cp.change_care_plan_status(s, w.id, status, reason)
            await s.commit()
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition):
            await cp.change_care_plan_status(s, w.id, "active")
        with pytest.raises(fs.InvalidTransition):
            await cp.update_care_plan(s, w.id, title="Too late")
    # The database is the backstop: completed never goes back, and only a draft is edited.
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="cannot go from completed to active"):
            await s.execute(text("UPDATE clinical.care_plan SET status = 'active' "
                                 "WHERE id = :i"), {"i": w.id})
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="only a draft therapy plan is edited"):
            await s.execute(text("UPDATE clinical.care_plan SET title = 'Changed' "
                                 "WHERE id = :i"), {"i": w.id})
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="draft therapy plan's activities change"):
            await s.execute(text("DELETE FROM clinical.care_plan_activity "
                                 "WHERE care_plan_id = :i"), {"i": w.id})
    async with session(database, clinic) as s:
        await cp.care_plan_entered_in_error(s, w.id, WHY)
        await s.commit()
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition):
            await cp.care_plan_entered_in_error(s, w.id, WHY)
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="cannot go from entered-in-error"):
            await s.execute(text("UPDATE clinical.care_plan SET status = 'revoked', "
                                 "ext_status_reason = 'x' WHERE id = :i"), {"i": w.id})
    assert _provenance(admin_engine, w.id)[-1] == "NULLIFY"
    async with session(database, clinic) as s:
        assert w.id not in await cp.list_care_plan_ids(s, patient.id)


async def test_hold_and_revoke_need_a_reason_in_the_database_too(
        database: Database, clinic: dict[str, Any]) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id))
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="reason_for_hold_or_stop"):
            await s.execute(text("UPDATE clinical.care_plan SET status = 'revoked' "
                                 "WHERE id = :i"), {"i": w.id})


async def test_each_kind_of_activity_carries_only_its_own_fields(
        database: Database, clinic: dict[str, Any]) -> None:
    patient = await _create(database, clinic)
    bad = (cp.CarePlanActivityIn(kind="medication", medication=LISINOPRIL,
                                 description="Also a session"),
           cp.CarePlanActivityIn(kind="session", description="Walking", dose="10 mg"),
           cp.CarePlanActivityIn(kind="session", description="Walking", repeat_value=2),
           cp.CarePlanActivityIn(kind="session", description="Walking", session_count=400),
           cp.CarePlanActivityIn(kind="medication"))
    for activity in bad:
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput):
                await cp.create_care_plan(s, _plan(patient.id, activities=(activity,)))
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidInput, match="at least one activity"):
            await cp.create_care_plan(s, _plan(patient.id, activities=()))
    w = await _write(database, clinic, _plan(patient.id))
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="fields_of_kind"):
            await s.execute(text(
                "INSERT INTO clinical.care_plan_activity (id, tenant_id, care_plan_id, sequence, "
                "detail_kind, detail_description, ext_dose) VALUES (gen_random_uuid(), :t, :p, "
                "5, 'ServiceRequest', 'Walking', '10 mg')"),
                {"t": clinic["tenant"], "p": w.id})


async def test_a_linked_prescription_and_the_visit_are_the_plans_patients(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    other = await _create(database, clinic)
    mine = await _prescription(database, clinic, patient.id)
    theirs = await _prescription(database, clinic, other.id)
    linked = cp.CarePlanActivityIn(kind="medication", medication=LISINOPRIL, prescription_id=mine)
    w = await _write(database, clinic, _plan(patient.id, encounter_id=visit.id,
                                             activities=(linked,)))
    assert _activities(admin_engine, w.id)[0].medication_request_id == mine
    wrong = cp.CarePlanActivityIn(kind="medication", medication=LISINOPRIL,
                                  prescription_id=theirs)
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidInput, match="this patient's") as e:
            await cp.update_care_plan(s, w.id, activities=(wrong,))
        assert e.value.field == "activities/0/prescriptionId"
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidInput, match="visit is this patient's"):
            await cp.create_care_plan(s, _plan(other.id, encounter_id=visit.id))
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="only its own patient's prescription"):
            await s.execute(text("UPDATE clinical.care_plan_activity "
                                 "SET medication_request_id = :m WHERE care_plan_id = :p"),
                            {"m": theirs, "p": w.id})
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="keeps its patient"):
            await s.execute(text("UPDATE clinical.care_plan SET encounter_id = NULL "
                                 "WHERE id = :i"), {"i": w.id})


async def test_a_plans_labels_are_its_own_and_its_visits(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    own = await _write(database, clinic, _plan(patient.id, labels=("HIV",)))
    through_visit = await _write(database, clinic, _plan(patient.id, encounter_id=visit.id))
    plain = await _write(database, clinic, _plan(patient.id))
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.encounter SET meta_security = ARRAY['PSY'] "
                       "WHERE id = :e"), {"e": visit.id})
    async with session(database, clinic) as s:
        labels = await cp.care_plan_labels(s, [own.id, through_visit.id, plain.id])
    assert labels == {own.id: frozenset({"HIV"}), through_visit.id: frozenset({"PSY"}),
                      plain.id: frozenset()}


async def test_nothing_is_deleted_the_portal_reads_nothing_and_clinics_stay_apart(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id))
    async with session(database, clinic) as s:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await s.execute(text("DELETE FROM clinical.care_plan WHERE id = :i"), {"i": w.id})
    with admin_engine.connect() as c:
        for table in ("care_plan", "care_plan_activity"):
            privileges = c.execute(text(
                "SELECT has_table_privilege('shri_portal', :t, 'SELECT')"),
                {"t": f"clinical.{table}"}).scalar_one()
            assert privileges is False
    other = {**clinic, "tenant": make_tenant(admin_engine)}
    async with session(database, other) as s:
        assert await cp.list_care_plan_ids(s, patient.id) == []
        with pytest.raises(fs.ResourceNotFound):
            await cp.change_care_plan_status(s, w.id, "active")


async def test_fhir_hides_a_restricted_patients_plans(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    w = await _write(database, clinic, _plan(patient.id))
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :p"),
                  {"p": patient.id})
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL ROLE shri_fhir_reader"))
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                  {"t": str(clinic["tenant"])})
        for table, column in (("care_plan", "id"), ("care_plan_activity", "care_plan_id")):
            seen = c.execute(text(f"SELECT count(*) FROM clinical.{table} "
                                  f"WHERE {column} = :i"), {"i": w.id}).scalar_one()
            assert seen == 0
