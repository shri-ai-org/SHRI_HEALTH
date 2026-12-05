"""Migration 0036: the referral status ``scheduled`` (#501). As shri_app, a referral order stores
``ext_fulfillment_status`` 'scheduled' and its status event the same; a value outside
OrderFulfillmentStatus is still refused by the database. Synthetic data only."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import MAPPERS, systems
from app.db.models.enums import OrderFulfillmentStatus
from app.db.tests import builders as b
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

M = MAPPERS
CHECKS = ("ck_service_request_ext_fulfillment_status_codes",
          "ck_service_request_status_event_fulfillment_status_codes",
          "ck_lab_requisition_fulfillment_status_codes")


def _referral(db: Session, ctx: dict[str, Any], status: str) -> Any:
    pt = b.patient(db)
    sr = M["service_request"](status="draft", intent="order", subject_patient_id=pt.id,
                              code_system=systems.SNOMED, code_code="3457005",
                              code_display="Patient referral",
                              requester_practitioner_id=ctx["practitioner"].id,
                              ext_fulfillment_status=status)
    db.add(sr)
    db.flush()
    return sr


def _refused(db: Session, sql: str, params: dict[str, Any], constraint: str) -> None:
    sp = db.begin_nested()
    with pytest.raises(IntegrityError) as caught:
        db.execute(text(sql), params)
    sp.rollback()
    assert caught.value.orig is not None
    assert caught.value.orig.diag.constraint_name == constraint    # type: ignore[attr-defined]


def test_the_enum_has_scheduled_after_acknowledged() -> None:
    values = [s.value for s in OrderFulfillmentStatus]
    assert values.index("scheduled") == values.index("acknowledged") + 1


def test_every_check_built_from_the_enum_takes_scheduled(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        defs: dict[str, str] = dict(c.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = ANY(:names)"), {"names": list(CHECKS)}).all())
    assert set(defs) == set(CHECKS)
    for name, definition in defs.items():
        for value in OrderFulfillmentStatus:
            assert f"'{value.value}'" in definition, (name, value)


def test_the_api_role_stores_a_scheduled_referral_and_its_event(db: Session) -> None:
    ctx = b.practice(db)
    sr = _referral(db, ctx, "acknowledged")
    db.execute(text("UPDATE clinical.service_request SET ext_fulfillment_status = 'scheduled' "
                    "WHERE id = :id"), {"id": sr.id})
    db.add(M["service_request_status_event"](
        service_request_id=sr.id, fulfillment_status="scheduled",
        occurred_at=dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.UTC),
        note="Booked with the receiving clinic"))
    db.flush()
    assert db.execute(text("SELECT current_user")).scalar() == "shri_app"
    assert db.execute(text(
        "SELECT ext_fulfillment_status FROM clinical.service_request WHERE id = :id"),
        {"id": sr.id}).scalar() == "scheduled"
    assert db.execute(text(
        "SELECT fulfillment_status FROM admin.service_request_status_event "
        "WHERE service_request_id = :id"), {"id": sr.id}).scalar() == "scheduled"
    # Written as scheduled from the start, too.
    assert _referral(db, ctx, "scheduled").ext_fulfillment_status == "scheduled"


def test_an_unknown_status_is_still_refused(db: Session) -> None:
    sr = _referral(db, b.practice(db), "scheduled")
    _refused(db, "UPDATE clinical.service_request SET ext_fulfillment_status = 'booked' "
                 "WHERE id = :id", {"id": sr.id}, CHECKS[0])
    _refused(db, "INSERT INTO admin.service_request_status_event (id, tenant_id, "
                 "service_request_id, fulfillment_status, occurred_at) VALUES "
                 "(gen_random_uuid(), :t, :id, 'booked', now())",
             {"t": db.info["tenant_id"], "id": sr.id}, CHECKS[1])
