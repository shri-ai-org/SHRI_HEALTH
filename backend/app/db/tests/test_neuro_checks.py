"""The neuro-check interval (#635 W8, contract #668, migration 0043) against a live database: the
interval on a signed order (15, 20, 30 or 60 minutes), frozen once signed and kept in every
version of the order's history, under /fhir's restricted-chart policy like every order; and
``neuro_check_due``: due at once with no check yet, then the last NIHSS or GCS score plus the
interval, never earlier than the current order, overdue 10 minutes later, and nothing once the
order is stopped or changed. Every record is synthetic."""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.errors import db_error_detail
from app.db.models import systems
from app.db.neuro_checks import neuro_check_due
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import _rows, clinic, database, session
from app.db.tests.test_fhir_store_assessments import GCS, GCS_ITEMS, NIHSS
from app.db.tests.test_fhir_store_visits import NOW, STORE, _facility, _visit

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

SIGNED = NOW - dt.timedelta(minutes=50)
MIN = dt.timedelta(minutes=1)


async def _order(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                 visit: uuid.UUID, minutes: int, signed: dt.datetime = SIGNED) -> uuid.UUID:
    """A signed neuro-check order, as the encounters service writes it."""
    order = uuid.uuid4()
    async with session(database, clinic) as s:
        await s.execute(text(
            "INSERT INTO clinical.service_request (id, tenant_id, status, intent, priority, "
            "code_system, code_code, code_display, subject_patient_id, encounter_id, "
            "authored_on, requester_practitioner_id, ext_signed_at, "
            "ext_signed_by_practitioner_id, ext_repeat_minutes) VALUES (:i, :t, 'active', "
            "'order', 'routine', :sys, '225398001', 'Neurological observations', :p, :e, :at, "
            ":pr, :at, :pr, :m)"),
            {"i": order, "t": clinic["tenant"], "sys": systems.SNOMED, "p": patient, "e": visit,
             "at": signed, "pr": clinic["practitioner"], "m": minutes})
        await s.commit()
    return order


async def _due(database: Database, clinic: dict[str, Any], visit: uuid.UUID) -> Any:
    async with session(database, clinic) as s:
        return await neuro_check_due(s, visit)


async def _score(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                 visit: uuid.UUID, at: dt.datetime, gcs: bool = False, verified: bool = True
                 ) -> fs.Written:
    async with session(database, clinic) as s:
        w = await STORE.record_assessment(s, patient, visit, GCS if gcs else NIHSS,
                                          GCS_ITEMS if gcs else (), effective_at=at,
                                          verified=verified)
        await s.commit()
    return w


async def _refused(database: Database, clinic: dict[str, Any], sql: str, **params: Any
                   ) -> tuple[str | None, str | None]:
    with pytest.raises(DBAPIError) as caught:
        async with session(database, clinic) as s:
            await s.execute(text(sql), params)
            await s.commit()
    detail = db_error_detail(caught.value)
    cause = getattr(caught.value.orig, "__cause__", None)
    return detail.sqlstate, detail.constraint or getattr(cause, "constraint_name", None)


async def test_the_interval_is_one_of_four_frozen_once_signed_and_kept_in_history(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    with pytest.raises(DBAPIError) as caught:                         # 15, 20, 30 or 60 only
        await _order(database, clinic, patient.id, visit.id, 25)
    cause = getattr(caught.value.orig, "__cause__", None)
    assert getattr(cause, "constraint_name", None) == "ck_service_request_repeat_minutes"
    order = await _order(database, clinic, patient.id, visit.id, 20)
    state, _ = await _refused(database, clinic, "UPDATE clinical.service_request SET "
                              "ext_repeat_minutes = 30 WHERE id = :o", o=order)
    assert state == "P0001"                          # a signed order keeps its interval
    async with session(database, clinic) as s:       # stopping it: revoked, with its reason
        await s.execute(text("UPDATE clinical.service_request SET status = 'revoked', "
                             "ext_cancel_reason = 'Patient transferred' WHERE id = :o"),
                        {"o": order})
        await s.commit()
    history = _rows(admin_engine, "SELECT version_id, snapshot->>'ext_repeat_minutes' AS m, "
                    "snapshot->>'status' AS status FROM clinical.fhir_resource_history WHERE "
                    "resource_type = 'ServiceRequest' AND resource_id = :o ORDER BY version_id",
                    o=order)
    assert [(h.m, h.status) for h in history] == [("20", "active"), ("20", "revoked")]
    policies = _rows(admin_engine, "SELECT policyname FROM pg_policies WHERE schemaname = "
                     "'clinical' AND tablename = 'service_request'")
    assert "fhir_hide_restricted" in {p.policyname for p in policies}   # 0006, by patient


async def test_the_next_check_is_due_from_the_last_score_and_never_before_the_order(
        database: Database, clinic: dict[str, Any]) -> None:
    patient, visit = await _visit(database, clinic)
    assert await _due(database, clinic, visit.id) is None              # not ordered
    early = await _score(database, clinic, patient.id, visit.id, SIGNED - 30 * MIN)
    order = await _order(database, clinic, patient.id, visit.id, 15)
    due = await _due(database, clinic, visit.id)
    # The only check is before the order, so it's due when the order was signed (at once).
    assert (due.order_id, due.interval_minutes, due.next_due_at) == (order, 15, SIGNED)
    assert due.last_check_at is not None and due.overdue_at == SIGNED + 10 * MIN
    await _score(database, clinic, patient.id, visit.id, SIGNED + 5 * MIN, gcs=True)
    await _score(database, clinic, patient.id, visit.id, SIGNED + 20 * MIN)
    due = await _due(database, clinic, visit.id)
    assert (due.last_check_at, due.next_due_at, due.overdue_at) == (
        SIGNED + 20 * MIN, SIGNED + 35 * MIN, SIGNED + 45 * MIN)
    async with session(database, clinic) as s:        # an entered-in-error score isn't a check
        last = (await s.execute(text(
            "SELECT id, meta_version_id FROM clinical.observation WHERE encounter_id = :e "
            "AND effective_date_time = :t"), {"e": visit.id, "t": SIGNED + 20 * MIN})).one()
        await STORE.vital_entered_in_error(s, last.id, fs.Reason(text="Wrong patient"),
                                           if_version=last.meta_version_id)
        await s.commit()
    assert (await _due(database, clinic, visit.id)).next_due_at == SIGNED + 20 * MIN
    assert early.id != last.id
    # A medical assistant's pending score is a check too (#670).
    await _score(database, clinic, patient.id, visit.id, SIGNED + 25 * MIN, verified=False)
    assert (await _due(database, clinic, visit.id)).next_due_at == SIGNED + 40 * MIN


async def test_a_change_of_interval_uses_the_new_order_and_a_stop_ends_the_checks(
        database: Database, clinic: dict[str, Any]) -> None:
    patient, visit = await _visit(database, clinic)
    first = await _order(database, clinic, patient.id, visit.id, 30)
    await _score(database, clinic, patient.id, visit.id, SIGNED + 10 * MIN)
    async with session(database, clinic) as s:        # the change ends the first order
        await s.execute(text("UPDATE clinical.service_request SET status = 'revoked', "
                             "ext_cancel_reason = 'Interval changed to 15 minutes' "
                             "WHERE id = :o"), {"o": first})
        await s.commit()
    second = await _order(database, clinic, patient.id, visit.id, 15, SIGNED + 12 * MIN)
    due = await _due(database, clinic, visit.id)
    assert (due.order_id, due.next_due_at) == (second, SIGNED + 25 * MIN)
    async with session(database, clinic) as s:
        await s.execute(text("UPDATE clinical.service_request SET status = 'revoked', "
                             "ext_cancel_reason = 'Stable for 24 hours' WHERE id = :o"),
                        {"o": second})
        await s.commit()
    assert await _due(database, clinic, visit.id) is None
