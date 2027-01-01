"""Therapy plans (#635 W10) against a live database, as shri_app: the routes, core's tenant_db,
audit and chart checks, and Anand's care-plan helpers (``app.db.care_plans``, migration 0056),
with nothing replaced but the sign-in. The practice and users are scheduling's live fixtures and
the visit and prescriber are the medications live fixtures (``rx``). Synthetic data only.
"""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.db.models import MAPPERS
from app.db.tests import builders as b
from app.db.tests.conftest import TEST_DATABASE_URL, sync_url
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    setup_session,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_medications_live import AMOXICILLIN, Rx, _draft, rx  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
M = MAPPERS
MEDICINE = {"kind": "medication", "medication": AMOXICILLIN, "dose": "500 mg",
            "route": "by mouth", "frequency": "three times daily"}
SESSION = {"kind": "session", "description": "Physiotherapy, gait and balance (synthetic)",
           "sessionCount": 12, "repeatEvery": {"value": 1, "unit": "week"}}


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _body(rx: Rx, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"title": "Secondary prevention (synthetic)", "start": "2026-12-28",
                            "end": "2027-03-28", "encounterId": rx.encounter,
                            "activities": [MEDICINE, SESSION]}
    body.update(over)
    return body


def _create(client: Any, practice: Practice, rx: Rx, **over: Any) -> Any:
    return client("md").post(f"{API}/patients/{practice.patients['kaia']}/therapy-plans",
                             json=_body(rx, **over), headers=_key())


def _provenance(practice: Practice, plan_id: str) -> list[str]:
    rows = _sql(practice, "SELECT activity_code FROM clinical.provenance "
                "WHERE target_id = :id ORDER BY created_at", id=uuid.UUID(plan_id))
    return [r[0] for r in rows]


def test_a_plan_is_drafted_edited_and_carried_through(client: Any, practice: Practice,
                                                      rx: Rx) -> None:
    prescription = _draft(client, practice, rx).json()
    linked = {**MEDICINE, "prescriptionId": prescription["id"]}
    made = _create(client, practice, rx, activities=[linked, SESSION])
    assert made.status_code == 201, made.text
    plan = made.json()
    assert plan["status"] == "draft" and made.headers["ETag"] == '"1"'
    assert [a["kind"] for a in plan["activities"]] == ["medication", "session"]
    assert plan["activities"][0]["prescriptionId"] == prescription["id"]
    assert plan["activities"][1]["repeatEvery"] == {"value": 1, "unit": "week"}
    url = f"{API}/therapy-plans/{plan['id']}"

    read = client("md").get(url)
    assert read.status_code == 200 and read.json()["title"] == plan["title"]
    listed = client("md").get(f"{API}/patients/{practice.patients['kaia']}/therapy-plans")
    assert [p["id"] for p in listed.json()["items"]] == [plan["id"]]

    edited = client("md").patch(url, json={"title": "Edited (synthetic)", "end": None,
                                           "activities": [SESSION]},
                                headers={"If-Match": '"1"'})
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "Edited (synthetic)" and "end" not in edited.json()
    assert len(edited.json()["activities"]) == 1
    etag = edited.headers["ETag"]
    stale = client("md").patch(url, json={"title": "Stale"}, headers={"If-Match": '"1"'})
    assert stale.status_code == 412 and stale.headers["ETag"] == etag

    active = client("md").post(f"{url}/activate", headers={"If-Match": etag, **_key()})
    assert active.status_code == 200 and active.json()["status"] == "active", active.text
    assert client("md").patch(url, json={"title": "No"}, headers={
        "If-Match": active.headers["ETag"]}).status_code == 409
    no_reason = client("md").post(f"{url}/hold", json={},
                                  headers={"If-Match": active.headers["ETag"], **_key()})
    assert no_reason.status_code == 422
    held = client("md").post(f"{url}/hold", json={"reason": "Patient travelling (synthetic)."},
                             headers={"If-Match": active.headers["ETag"], **_key()})
    assert held.status_code == 200 and held.json()["status"] == "on-hold", held.text
    assert held.json()["statusReason"] == "Patient travelling (synthetic)."
    wrong = client("md").post(f"{url}/entered-in-error", json={"reason": "Wrong chart."},
                              headers={"If-Match": held.headers["ETag"], **_key()})
    assert wrong.status_code == 200 and wrong.json()["status"] == "entered-in-error", wrong.text
    assert client("md").get(
        f"{API}/patients/{practice.patients['kaia']}/therapy-plans").json()["items"] == []
    assert _provenance(practice, plan["id"]) == [
        "CREATE", "UPDATE", "UPDATE", "UPDATE", "NULLIFY"]


def test_plans_refuse(client: Any, practice: Practice, rx: Rx) -> None:
    patient = practice.patients["kaia"]
    assert client("fd").post(f"{API}/patients/{patient}/therapy-plans", json=_body(rx),
                             headers=_key()).status_code == 403
    bad_dates = _create(client, practice, rx, start="2027-01-02", end="2027-01-01")
    assert bad_dates.status_code == 422
    other = _draft(client, practice, rx).json()
    someone_else = practice.patients["marcus"]
    r = client("md").post(f"{API}/patients/{someone_else}/therapy-plans", json=_body(
        rx, encounterId=None, activities=[{**MEDICINE, "prescriptionId": other["id"]}]),
        headers=_key())
    assert r.status_code == 422 and r.json()["errors"][0]["pointer"] == \
        "/activities/0/prescriptionId"
    plan = _create(client, practice, rx).json()
    assert client("fd").get(f"{API}/therapy-plans/{plan['id']}").status_code == 403


def test_another_clinics_plan_is_never_found(client: Any, practice: Practice, rx: Rx) -> None:
    admin = create_engine(sync_url(), poolclass=NullPool)
    db = setup_session(admin, practice.clinic_b)
    try:  # clinic B's own plan, written by its setup session
        theirs = b.patient(db, "Halvorsen204", "Rowan77").id
        plan = M["care_plan"](tenant_id=practice.clinic_b, status="draft", intent="plan",
                              title="Clinic B (synthetic)", subject_patient_id=theirs,
                              period_start=dt.date(2026, 12, 28))
        db.add(plan)
        db.flush()
        plan_id = plan.id
        db.commit()
    finally:
        db.close()
        admin.dispose()
    url = f"{API}/therapy-plans/{plan_id}"
    assert client("md").get(url).status_code == 404
    assert client("md").post(f"{url}/activate",
                             headers={"If-Match": '"1"', **_key()}).status_code == 404

