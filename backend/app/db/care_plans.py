"""Therapy plans (D142; #635 W10; contract #827; migration 0056).

The write helpers the medications service's repository calls, on the same rules as
``app.db.fhir_store``: they take the request's session (``tenant_db``, as shri_app), never
commit, record who wrote the row and write its Provenance in the same transaction.

- ``create_care_plan(db, CarePlanIn) -> Written``: a new plan, always a ``draft``, with its
  activities in the order given and a Provenance (CREATE).
- ``update_care_plan(db, plan_id, *, title, start, end, note, activities, if_version)``: a
  draft's title, dates, note and activities; a field left ``UNSET`` stays, ``activities``
  replaces the whole list (#827). Provenance UPDATE. ``InvalidTransition`` for a plan that
  isn't a draft.
- ``change_care_plan_status(db, plan_id, status, reason, *, if_version)``: the contract's
  actions (activate, hold, complete, revoke). The reason is required to hold or revoke;
  ``InvalidTransition`` for a move the contract doesn't allow. Provenance UPDATE, with the
  reason when one is given.
- ``care_plan_entered_in_error(db, plan_id, reason, *, if_version)``: from any status but
  entered-in-error, with its Provenance (NULLIFY and the reason).
- ``care_plan_labels(db, plan_ids) -> dict[id, frozenset[str]]``: each plan's sensitivity
  labels, its own and its visit's (D142). The service decides with core's rules who may see a
  labelled plan, and the AI never reads one (D86, D142).

All of them raise ``InvalidInput`` (``field`` names the input) for what the contract refuses
with 422, ``ResourceNotFound`` for a patient, visit or plan the session can't see, and
``PatientMerged`` for a merged chart. A linked prescription must be the plan's patient's
(here and in the database); that it is also the plan's visit's, when the plan has one, is the
medications service's rule. The database's guards (``shri_care_plan_guard``,
``shri_care_plan_activity_guard``) are the backstop for every rule here.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import fhir_store as fs
from app.db.models import systems
from app.db.models.fhir.clinical import CarePlan, CarePlanActivity
from app.db.models.fhir.directory import Patient
from app.db.models.fhir.workflow import Encounter

_CREATED = (systems.V3_DATA_OPERATION, "CREATE", "create")
_UPDATED = (systems.V3_DATA_OPERATION, "UPDATE", None)
MAX_ACTIVITIES = 50
#: The contract's actions, as (from statuses, to status).
MOVES: dict[str, tuple[str, ...]] = {
    "active": ("draft", "on-hold"),
    "on-hold": ("active",),
    "completed": ("active", "on-hold"),
    "revoked": ("draft", "active", "on-hold"),
}
#: The actions that need a reason (#827: hold and revoke).
NEEDS_REASON = frozenset({"on-hold", "revoked"})
_UNITS = {"day": "d", "week": "wk"}

type ActivityKind = Literal["medication", "session"]
type RepeatUnit = Literal["day", "week"]
type Action = Literal["active", "on-hold", "completed", "revoked"]


@dataclass(frozen=True)
class CarePlanActivityIn:
    """One activity, as the contract's ``TherapyPlanActivity``: a medicine (``medication``,
    with ``dose``, ``route``, ``frequency`` and ``prescription_id``) or a course of sessions
    (``description``, ``session_count``, ``repeat_value`` and ``repeat_unit``)."""
    kind: ActivityKind
    medication: fs.Coded | None = None
    dose: str | None = None
    route: str | None = None
    frequency: str | None = None
    prescription_id: uuid.UUID | None = None
    description: str | None = None
    session_count: int | None = None
    repeat_value: int | None = None
    repeat_unit: RepeatUnit | None = None


@dataclass(frozen=True)
class CarePlanIn:
    patient_id: uuid.UUID
    title: str
    start: date
    activities: Sequence[CarePlanActivityIn]
    encounter_id: uuid.UUID | None = None
    end: date | None = None
    note: str | None = None
    author_practitioner_id: uuid.UUID | None = None
    #: Sensitivity labels the plan itself carries (meta_security), e.g. ("HIV",).
    labels: Sequence[str] = ()
    id: uuid.UUID | None = None


def _text(value: str | None, name: str, limit: int, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise fs.InvalidInput(f"{name} is required", field=name)
        return None
    trimmed = value.strip()
    if not trimmed:
        raise fs.InvalidInput(f"{name} is never blank", field=name)
    if len(trimmed) > limit:
        raise fs.InvalidInput(f"{name} is at most {limit} characters", field=name)
    return trimmed


def _dates(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise fs.InvalidInput("the end is on or after the start", field="end")


def _activity_rows(activities: Sequence[CarePlanActivityIn]) -> list[CarePlanActivity]:
    if not activities:
        raise fs.InvalidInput("a plan has at least one activity", field="activities")
    if len(activities) > MAX_ACTIVITIES:
        raise fs.InvalidInput(f"a plan has at most {MAX_ACTIVITIES} activities",
                              field="activities")
    rows = []
    for i, a in enumerate(activities):
        where = f"activities/{i}"
        if a.kind == "medication":
            if (a.description, a.session_count, a.repeat_value, a.repeat_unit) != (None,) * 4:
                raise fs.InvalidInput("a medicine has no session fields", field=where)
            if a.medication is None or a.medication.code is None:
                raise fs.InvalidInput("a medicine is coded", field=f"{where}/medication")
            rows.append(CarePlanActivity(
                sequence=i, detail_kind="MedicationRequest",
                detail_product_code_system=a.medication.system,
                detail_product_code_code=a.medication.code,
                detail_product_code_display=a.medication.display,
                detail_product_code_text=a.medication.text,
                ext_dose=_text(a.dose, f"{where}/dose", 100),
                ext_route=_text(a.route, f"{where}/route", 100),
                ext_frequency=_text(a.frequency, f"{where}/frequency", 100),
                medication_request_id=a.prescription_id))
        elif a.kind == "session":
            if (a.medication, a.dose, a.route, a.frequency, a.prescription_id) != (None,) * 5:
                raise fs.InvalidInput("a session has no medicine fields", field=where)
            if a.session_count is not None and not 1 <= a.session_count <= 365:
                raise fs.InvalidInput("1 to 365 sessions", field=f"{where}/sessionCount")
            if (a.repeat_value is None) != (a.repeat_unit is None):
                raise fs.InvalidInput("a repeat has a value and a unit",
                                      field=f"{where}/repeatEvery")
            if a.repeat_value is not None and not 1 <= a.repeat_value <= 52:
                raise fs.InvalidInput("a repeat is 1 to 52", field=f"{where}/repeatEvery")
            rows.append(CarePlanActivity(
                sequence=i, detail_kind="ServiceRequest",
                detail_description=_text(a.description, f"{where}/description", 500,
                                         required=True),
                detail_scheduled_count=a.session_count,
                detail_scheduled_period=a.repeat_value,
                detail_scheduled_period_unit=(_UNITS[a.repeat_unit]
                                              if a.repeat_unit is not None else None)))
        else:
            raise fs.InvalidInput("an activity is a medication or a session", field=where)
    return rows


async def _prescriptions_are_patients(db: AsyncSession, patient_id: uuid.UUID,
                                      activities: Sequence[CarePlanActivityIn]) -> None:
    linked = {a.prescription_id for a in activities if a.prescription_id is not None}
    if not linked:
        return
    found = set((await db.execute(text(
        "SELECT id FROM clinical.medication_request WHERE id = ANY(:ids) "
        "AND subject_patient_id = :p"), {"ids": list(linked), "p": patient_id})).scalars())
    for i, a in enumerate(activities):
        if a.prescription_id is not None and a.prescription_id not in found:
            raise fs.InvalidInput("the prescription is this patient's",
                                  field=f"activities/{i}/prescriptionId")


async def _replace_activities(db: AsyncSession, plan: CarePlan,
                              activities: Sequence[CarePlanActivityIn]) -> None:
    rows = _activity_rows(activities)
    await _prescriptions_are_patients(db, plan.subject_patient_id, activities)
    await db.execute(delete(CarePlanActivity).where(CarePlanActivity.care_plan_id == plan.id))
    await db.flush()
    for row in rows:
        row.care_plan_id = plan.id
        db.add(row)
    await db.flush()


async def create_care_plan(db: AsyncSession, data: CarePlanIn) -> fs.Written:
    title = _text(data.title, "title", 200, required=True)
    note = _text(data.note, "note", 2000)
    _dates(data.start, data.end)
    _activity_rows(data.activities)
    await fs._not_merged(db, data.patient_id)
    if await db.get(Patient, data.patient_id) is None:
        raise fs.ResourceNotFound
    if data.encounter_id is not None:
        visit = await db.get(Encounter, data.encounter_id)
        if visit is None or visit.subject_patient_id != data.patient_id:
            raise fs.InvalidInput("the visit is this patient's", field="encounterId")
    plan = CarePlan(
        status="draft", intent="plan", title=title, description=note,
        subject_patient_id=data.patient_id, encounter_id=data.encounter_id,
        period_start=data.start, period_end=data.end, created=await fs._db_now(db),
        author_practitioner_id=data.author_practitioner_id,
        meta_security=list(dict.fromkeys(data.labels)))
    if data.id is not None:
        plan.id = data.id
    db.add(await fs._new(db, plan))
    await db.flush()
    await _replace_activities(db, plan, data.activities)
    written = await fs._written(db, plan)
    await fs._provenance(db, "CarePlan", written, _CREATED)
    return written


async def update_care_plan(db: AsyncSession, plan_id: uuid.UUID, *,
                           title: str | fs._Unset = fs.UNSET,
                           start: date | fs._Unset = fs.UNSET,
                           end: date | None | fs._Unset = fs.UNSET,
                           note: str | None | fs._Unset = fs.UNSET,
                           activities: Sequence[CarePlanActivityIn] | fs._Unset = fs.UNSET,
                           if_version: int | None = None) -> fs.Written:
    plan = await fs._locked(db, CarePlan, plan_id, if_version)
    if plan.status != "draft":
        raise fs.InvalidTransition(plan.status)
    await fs._not_merged(db, plan.subject_patient_id)
    new_start = start if fs._given(start) else plan.period_start
    new_end = end if fs._given(end) else plan.period_end
    if new_start is None:       # never: ck_care_plan_has_start
        raise fs.InvalidInput("a plan has a start", field="start")
    _dates(new_start, new_end)
    if fs._given(title):
        plan.title = _text(title, "title", 200, required=True) or plan.title
    if fs._given(note):
        plan.description = _text(note, "note", 2000)
    plan.period_start, plan.period_end = new_start, new_end
    if fs._given(activities):
        await _replace_activities(db, plan, activities)
    plan.updated_by_user_id = await fs._user_id(db)
    await db.flush()
    written = await fs._written(db, plan)
    await fs._provenance(db, "CarePlan", written, _UPDATED)
    return written


async def change_care_plan_status(db: AsyncSession, plan_id: uuid.UUID,
                                  status: Action,
                                  reason: fs.Reason | None = None, *,
                                  if_version: int | None = None) -> fs.Written:
    if status not in MOVES:
        raise fs.InvalidInput("not a therapy plan action", field="status")
    if status in NEEDS_REASON and reason is None:
        raise fs.InvalidInput("a reason is required", field="reason")
    reason = fs._require_reason(reason) if reason is not None else None
    plan = await fs._locked(db, CarePlan, plan_id, if_version)
    if plan.status not in MOVES[status]:
        raise fs.InvalidTransition(plan.status)
    plan.status = status
    plan.ext_status_reason = reason.text if reason is not None else None
    plan.updated_by_user_id = await fs._user_id(db)
    await db.flush()
    written = await fs._written(db, plan)
    await fs._provenance(db, "CarePlan", written, _UPDATED, reason=reason)
    return written


async def care_plan_entered_in_error(db: AsyncSession, plan_id: uuid.UUID, reason: fs.Reason,
                                     *, if_version: int | None = None) -> fs.Written:
    reason = fs._require_reason(reason)
    plan = await fs._locked(db, CarePlan, plan_id, if_version)
    if plan.status == "entered-in-error":
        raise fs.InvalidTransition(plan.status)
    plan.status = "entered-in-error"
    plan.ext_status_reason = reason.text
    plan.updated_by_user_id = await fs._user_id(db)
    await db.flush()
    written = await fs._written(db, plan)
    await fs._nullify_provenance(db, "CarePlan", written, reason)
    return written


_LABELS = text("""
SELECT p.id, array_cat(p.meta_security, coalesce(e.meta_security, ARRAY[]::varchar[]))
  FROM clinical.care_plan p
  LEFT JOIN clinical.encounter e ON e.id = p.encounter_id
 WHERE p.id = ANY(:ids)""")


async def care_plan_labels(db: AsyncSession, plan_ids: Sequence[uuid.UUID]
                           ) -> dict[uuid.UUID, frozenset[str]]:
    """Each plan's sensitivity labels: its own ``meta_security`` and its visit's (D142). A plan
    the session can't see is absent from the result."""
    if not plan_ids:
        return {}
    rows = (await db.execute(_LABELS, {"ids": list(plan_ids)})).all()
    return {row[0]: frozenset(row[1]) for row in rows}


async def list_care_plan_ids(db: AsyncSession, patient_id: uuid.UUID) -> list[uuid.UUID]:
    """The patient's plans, newest start first, then the newest written, then ``id``; plans
    entered in error are left out (#827's list)."""
    return list((await db.execute(
        select(CarePlan.id).where(CarePlan.subject_patient_id == patient_id,
                                  CarePlan.status != "entered-in-error")
        .order_by(CarePlan.period_start.desc(), CarePlan.created_at.desc(), CarePlan.id))
    ).scalars())
