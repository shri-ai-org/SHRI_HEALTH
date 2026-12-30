"""The lab's answers through /hooks/lab (receiveLabMessage) on a live database: core verifies and
records each message as shri_app and the orders module files it (lab_inbound.py). The order is
signed through the API (its LabOrder waits in the outbox, which is what core matches the answer
to); no worker runs here. Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI

from app.core.partner_hooks import sign
from app.db.tests.conftest import TEST_DATABASE_URL
from app.integration import patient_notifications
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from . import lab_hooks
from .lab_hooks import example, post, send, signed
from .test_orders_live import API, Lab, _events, _key, _signed, lab  # noqa: F401 (lab)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


@pytest.fixture
async def hooks() -> AsyncIterator[FastAPI]:
    async for app in lab_hooks.hook_app():
        yield app


def _reports(practice: Practice, order_id: str) -> list[Any]:
    found: list[Any] = _sql(practice, "SELECT d.id, d.status FROM clinical.diagnostic_report d "
                            "JOIN clinical.diagnostic_report_based_on b "
                            "ON b.diagnostic_report_id = d.id WHERE b.service_request_id = :o",
                            o=order_id)
    return found


def _inbound(practice: Practice, clinic: Any = None) -> list[tuple[str, str | None]]:
    return [(r.status, r.last_error) for r in _sql(
        practice, "SELECT status, last_error FROM admin.integration_message WHERE tenant_id = :t "
        "AND direction = 'inbound' ORDER BY created_at, id", t=clinic or practice.clinic)]


def _results_received(practice: Practice) -> list[Any]:
    found: list[Any] = _sql(practice, "SELECT subject, data, patient_id FROM admin.event_log "
                            "WHERE tenant_id = :t AND type = 'result.received' ORDER BY seq",
                            t=practice.clinic)
    return found


def _order(client: Any, order_id: str) -> dict[str, Any]:
    found = client("md").get(f"{API}/orders/{order_id}")
    assert found.status_code == 200, found.text
    order: dict[str, Any] = found.json()
    return order


def _lab_results(client: Any, practice: Practice, user: str = "md") -> Any:
    return client(user).get(f"{API}/patients/{practice.patients['kaia']}/lab-results")


async def _acknowledged(hooks: FastAPI, practice: Practice, order_id: str) -> str:
    ack = example("lab-status-received.json", order_id)
    assert (await send(hooks, practice.clinic, ack)).status_code == 200
    filler: str = ack["fillerOrderNumber"]
    return filler


# ------------------------------------------------------------------------ filing a result
async def test_a_result_is_filed_against_its_order_and_shown(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    filler = await _acknowledged(hooks, practice, order["id"])
    acknowledged = _order(client, order["id"])
    assert acknowledged["trackingStatus"] == "received"
    assert _sql(practice, "SELECT ext_filler_order_number FROM clinical.service_request "
                "WHERE id = :o", o=order["id"])[0][0] == filler

    answered = await send(hooks, practice.clinic, example(
        "lab-result-a1c.json", order["id"], fillerOrderNumber=filler))

    assert (answered.status_code, answered.content) == (200, b"")
    resulted = _order(client, order["id"])
    assert (resulted["status"], resulted["trackingStatus"]) == ("completed", "resulted")
    [report] = _reports(practice, order["id"])
    assert (resulted["resultId"], report.status) == (str(report.id), "final")
    assert _events(practice, order["id"]) == ["ordered", "received", "resulted"]
    [event] = _results_received(practice)
    assert event.subject == f"result/{report.id}"
    assert event.data == {"orderId": order["id"], "patientId": str(practice.patients["kaia"]),
                          "abnormal": True, "critical": False}
    assert _inbound(practice) == [("processed", None), ("processed", None)]
    audited = _sql(practice, "SELECT outcome, patient_id FROM audit.audit_event "
                   "WHERE tenant_id = :t AND actor_type = 'partner' ORDER BY id",
                   t=practice.clinic)
    assert [(a.outcome, a.patient_id) for a in audited] == [
        ("success", practice.patients["kaia"])] * 2
    events = _sql(practice, "SELECT fulfillment_status, integration_message_id IS NOT NULL AS "
                  "linked FROM admin.service_request_status_event WHERE service_request_id = :o "
                  "ORDER BY occurred_at, created_at", o=order["id"])
    assert [(e.fulfillment_status, e.linked) for e in events] == [
        ("acknowledged", True), ("completed", True)]

    listed = _lab_results(client, practice)
    assert listed.status_code == 200, listed.text
    [shown] = [r for r in listed.json()["items"] if r["id"] == str(report.id)]
    assert shown["encounterId"] == lab.encounter
    assert shown["performer"] == "Example Reference Laboratory (synthetic)"
    [analyte] = shown["observations"]
    assert (analyte["value"], analyte["interpretation"]) == ({"value": 6.1, "unit": "%"}, "H")
    assert analyte["referenceRange"]["high"] == {"value": 5.6, "unit": "%"}


async def test_with_the_setting_on_the_patients_email_is_queued_with_the_result(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Vimal on #864: the result and its "new item" email commit together (D81)."""
    monkeypatch.setattr(patient_notifications, "get_settings", lambda: SimpleNamespace(
        patient_notifications=True))
    patient = practice.patients["kaia"]
    account = uuid4()
    _sql(practice, "INSERT INTO admin.integration_endpoint (id, tenant_id, kind, adapter, name, "
         "environment, baa_on_file, is_active) VALUES (:i, :t, 'notification', 'email', "
         "'Clinic email', 'test', false, true)", i=uuid4(), t=practice.clinic)
    _sql(practice, "INSERT INTO admin.portal_account (id, tenant_id, keycloak_user_id, "
         "patient_id, status, enrolled_at) VALUES (:i, :t, :k, :p, 'active', now())",
         i=account, t=practice.clinic, k=f"kc-{account}", p=patient)
    order = _signed(client, practice, lab)
    filler = await _acknowledged(hooks, practice, order["id"])

    answered = await send(hooks, practice.clinic, example(
        "lab-result-a1c.json", order["id"], fillerOrderNumber=filler))

    assert answered.status_code == 200, answered.text
    [report] = _reports(practice, order["id"])
    queued = _sql(practice, "SELECT idempotency_key, payload FROM admin.integration_message "
                  "WHERE tenant_id = :t AND message_type = 'patient-new-item'", t=practice.clinic)
    assert [(q.idempotency_key, q.payload) for q in queued] == [(
        f"notify:result:{report.id}",
        {"patientId": str(patient), "kind": "result", "refId": str(report.id)})]


async def test_the_same_result_again_changes_nothing(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    result = example("lab-result-a1c.json", order["id"])
    body, headers = signed(hooks, practice.clinic, result)
    assert (await post(hooks, body, headers)).status_code == 200

    replayed = await post(hooks, body, headers)  # the same delivery again
    resent = await post(hooks, body, sign(hooks.state.settings, "lab", "SIM-LAB-RESENT-1",
                                          practice.clinic, body))  # under another webhook-id
    ack_late = await send(hooks, practice.clinic, example("lab-status-received.json",
                                                          order["id"]))

    assert (replayed.status_code, resent.status_code, ack_late.status_code) == (200, 200, 200)
    assert len(_reports(practice, order["id"])) == 1
    assert len(_results_received(practice)) == 1
    assert _events(practice, order["id"]) == ["ordered", "resulted"]
    assert _inbound(practice) == [("processed", None)] * 3  # the first, the resend, the ack


async def test_a_critical_value_is_flagged_for_escalation(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    result = example("lab-result-a1c.json", order["id"])
    result["report"]["results"][0] |= {"value": {"value": "14.2", "unit": "%"},
                                       "interpretation": "HH"}

    assert (await send(hooks, practice.clinic, result)).status_code == 200

    [report] = _reports(practice, order["id"])
    [event] = _results_received(practice)
    assert (event.data["critical"], event.data["abnormal"]) == (True, True)
    flags = _sql(practice, "SELECT i.interpretation_code FROM clinical.diagnostic_report_result l "
                 "JOIN clinical.observation_interpretation i ON i.observation_id = "
                 "l.observation_id WHERE l.diagnostic_report_id = :r", r=report.id)
    assert [f[0] for f in flags] == ["HH"]
    [shown] = [r for r in _lab_results(client, practice).json()["items"]
               if r["id"] == str(report.id)]
    assert shown["observations"][0]["interpretation"] == "HH"


async def test_an_imaging_report_is_shown_with_its_impression(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab, testId=lab.chest)
    reply = example("lab-result-chest-xray.json", order["id"])

    assert (await send(hooks, practice.clinic, reply)).status_code == 200

    [report] = _reports(practice, order["id"])
    imaging = client("md").get(f"{API}/patients/{practice.patients['kaia']}/imaging-reports")
    assert imaging.status_code == 200, imaging.text
    [shown] = [r for r in imaging.json()["items"] if r["id"] == str(report.id)]
    assert shown["impression"] == "No acute cardiopulmonary abnormality."
    assert shown["text"].startswith("Technique: PA and lateral views.")
    assert str(report.id) not in {r["id"] for r in _lab_results(client, practice).json()["items"]}
    assert _results_received(practice)[0].data["abnormal"] is False


async def test_a_rejected_order_is_in_error(client: Any, practice: Practice, lab: Lab,
                                            hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    answered = await send(hooks, practice.clinic, example("lab-status-rejected.json",
                                                          order["id"]))
    assert answered.status_code == 200
    assert _order(client, order["id"])["trackingStatus"] == "error"
    assert _events(practice, order["id"]) == ["ordered", "error"]


# ------------------------------------------------------------------------------- refusals
async def test_a_result_for_no_order_of_ours_is_409_and_filed_nowhere(
        practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    body, headers = signed(hooks, practice.clinic,
                           example("lab-result-a1c.json", str(uuid4())))

    refused = await post(hooks, body, headers)
    again = await post(hooks, body, headers)

    assert (refused.status_code, refused.json()["code"]) == (409, "invalid-state-transition")
    assert again.status_code == 409  # every time it is sent
    assert _inbound(practice) == [("failed", "unknown-correlation")]
    assert _results_received(practice) == []


async def test_a_result_for_a_cancelled_order_is_409_and_its_cancel_is_answered(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    cancelled = client("md").post(f"{API}/orders/{order['id']}/cancel",
                                  json={"reason": "Ordered on the wrong visit."},
                                  headers={"If-Match": order["etag"], **_key()})
    assert cancelled.status_code == 200, cancelled.text

    refused = await send(hooks, practice.clinic, example("lab-result-a1c.json", order["id"]))
    ack = example("lab-status-received.json", order["id"], status="cancelled")
    del ack["fillerOrderNumber"]
    answered = await send(hooks, practice.clinic, ack)
    again = await send(hooks, practice.clinic, ack | {"responseId": "SIM-LAB-AGAIN-1"})

    assert (refused.status_code, refused.json()["code"]) == (409, "invalid-state-transition")
    assert (answered.status_code, again.status_code) == (200, 200)
    assert _reports(practice, order["id"]) == []
    assert _order(client, order["id"])["trackingStatus"] == "cancelled"
    assert _inbound(practice) == [("failed", "order-cancelled"), ("processed", None),
                                  ("processed", None)]
    assert [e[0] for e in _sql(
        practice, "SELECT fulfillment_status FROM admin.service_request_status_event "
        "WHERE service_request_id = :o AND integration_message_id IS NOT NULL",
        o=order["id"])] == ["cancelled"]


async def test_another_clinic_never_files_or_sees_the_result(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    _sql(practice, "INSERT INTO admin.integration_endpoint (id, tenant_id, kind, adapter, name, "
         "environment, baa_on_file, is_active) VALUES (gen_random_uuid(), :t, 'lab', "
         "'simulated-lab', 'Simulated lab', 'test', false, true)", t=practice.clinic_b)

    refused = await send(hooks, practice.clinic_b,  # clinic A's order, under clinic B
                         example("lab-result-a1c.json", order["id"]))

    assert refused.status_code == 409
    assert _inbound(practice, practice.clinic_b) == [("failed", "unknown-correlation")]
    assert _reports(practice, order["id"]) == []
    assert _order(client, order["id"])["trackingStatus"] == "ordered"
    assert (await send(hooks, practice.clinic, example(
        "lab-result-a1c.json", order["id"]))).status_code == 200
    assert _lab_results(client, practice, "md-b").status_code == 404


async def test_a_message_that_breaks_the_lab_schema_is_not_filed(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    order = _signed(client, practice, lab)
    empty = example("lab-result-a1c.json", order["id"])
    empty["report"] = empty["report"] | {"results": []}
    imaging = example("lab-result-chest-xray.json", order["id"])  # for a lab test

    answers = [await send(hooks, practice.clinic, m) for m in (empty, imaging)]
    malformed = await post(hooks, *signed(hooks, practice.clinic, {
        "messageType": "LabResult", "responseId": "SIM-LAB-BAD-1"}))  # no envelope

    assert [a.status_code for a in answers] == [200, 200]
    assert (malformed.status_code, malformed.json()["code"]) == (400, "malformed-request")
    assert _inbound(practice) == [("failed", "invalid-message")] * 2
    assert _reports(practice, order["id"]) == []
    assert _order(client, order["id"])["trackingStatus"] == "ordered"


async def test_an_unsigned_or_wrongly_signed_message_is_401(
        practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    body, headers = signed(hooks, practice.clinic, example("lab-result-a1c.json", str(uuid4())))
    wrong = headers | {"webhook-signature": "v1,AAAA"}
    for attempt in (wrong, {}):
        refused = await post(hooks, body, attempt)
        assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")
    assert _inbound(practice) == []
