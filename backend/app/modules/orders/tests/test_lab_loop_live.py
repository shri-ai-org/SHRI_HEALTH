"""The whole order loop on a live database: sign-and-send through the API queues the LabOrder; the
outbox worker (shri_integration) builds it through the orders module's builder, sends it to the
simulated lab and records it ``sent``, and the send hook moves the order to ``sent``; the
simulated lab then posts its signed acknowledgement and result to /hooks/lab on an API app
(shri_app), which files them, and the doctor's reads show the result. Skipped until
shri_integration may read what the builder reads (D23, Anand). Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.eligibility.tests import partner_loop as loop
from app.modules.eligibility.tests.schema_check import errors
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)

from . import lab_hooks
from .test_orders_live import API, Lab, _events, _outbox, _signed, lab  # noqa: F401 (lab)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
#: What the LabOrder builder reads (order_repository._LAB_ORDER) beyond the order's own tables.
READS = ("clinical.service_request", "clinical.service_request_category", "clinical.patient",
         "clinical.human_name", "clinical.identifier", "clinical.annotation",
         "admin.compendium_test", "admin.lab_provider")


@pytest.fixture
async def hooks() -> AsyncIterator[FastAPI]:
    async for app in lab_hooks.hook_app():  # with the lab's hook secret
        yield app


async def test_a_signed_order_goes_to_the_simulated_lab_and_its_result_comes_back(
        client: Any, practice: Practice, lab: Lab, hooks: FastAPI) -> None:
    loop.require_worker_grants(*READS)
    order = _signed(client, practice, lab)
    [message] = _outbox(practice)

    posted = await loop.deliver(hooks, "lab", "simulated-lab", message.id, delay=0.2)

    sent = loop.outbound(message.id)
    assert (sent.status, sent.last_error) == ("sent", None), sent
    assert sent.control_id.startswith("SIM-LAB-")
    # The worker's claim is cross-clinic, so this round may also send orders that earlier tests
    # left queued, and the simulated lab answers those too: keep this order's replies only.
    replies = [r for r in (json.loads(p.body) for p in posted) if r["correlationId"] == order["id"]]
    assert [(r["messageType"], r.get("status")) for r in replies] == [
        ("LabOrderStatus", "received"), ("LabResult", None)]
    assert errors(lab_hooks.schema("lab-order-status.schema.json"), replies[0]) == []
    assert errors(lab_hooks.schema("lab-result.schema.json"), replies[1]) == []
    assert loop.inbound(practice.clinic) == [("processed", None)] * 2
    found = client("md").get(f"{API}/orders/{order['id']}").json()
    assert found["trackingStatus"] == "resulted" and found["resultId"]
    assert _events(practice, order["id"]) == ["ordered", "sent", "received", "resulted"]
    listed = client("md").get(f"{API}/patients/{practice.patients['kaia']}/lab-results")
    [shown] = [r for r in listed.json()["items"] if r["id"] == found["resultId"]]
    assert shown["observations"][0]["interpretation"] == "N"
    assert shown["observations"][0]["value"] == {"value": 5.4, "unit": "%"}
