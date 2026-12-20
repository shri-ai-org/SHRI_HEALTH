"""Sign & finish with the visit's draft prescriptions and orders (#635 Stage 2; the medications
and orders services' ``sign_and_send_for_visit``, #714) against a live database: one transaction
signs the note, the drafts and the visit, and a refusal of any draft keeps nothing. Synthetic
data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

from typing import Any

import pytest

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from ...medications.tests.test_medications_live import Rx, _allergy, _draft
from ...medications.tests.test_medications_live import _transit as _transit  # noqa: F401
from ...medications.tests.test_medications_live import rx as rx  # noqa: F401 (fixture)
from ...orders.tests.test_orders_live import Lab, _create
from ...orders.tests.test_orders_live import lab as lab  # noqa: F401 (fixture)
from .test_workspace_live import _finish, _note_status, _ready

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _item(client: Any, kind: str, record: str) -> dict[str, str]:
    """A draft as the screen sends it: its ID and the ETag last read."""
    return {"id": record, "version": client("md").get(f"{API}/{kind}/{record}").headers["ETag"]}


def _prescription(client: Any, practice: Practice, rx: Rx) -> str:
    made: str = _draft(client, practice, rx).json()["id"]
    assert client("md").post(f"{API}/prescriptions/{made}/safety-check").status_code == 200
    return made


def _order(client: Any, practice: Practice, lab: Lab, rx: Rx) -> str:
    made = _create(client, practice, lab, encounterId=rx.encounter)  # the same visit
    assert made.status_code == 201, made.text
    found: str = made.json()["id"]
    return found


def _rx_status(practice: Practice, record: str) -> str:
    found: str = _sql(practice, "SELECT status FROM clinical.medication_request WHERE id = :r",
                      r=record)[0][0]
    return found


def _order_status(practice: Practice, record: str) -> str:
    found: str = _sql(practice, "SELECT status FROM clinical.service_request WHERE id = :o",
                      o=record)[0][0]
    return found


def _visit_status(client: Any, encounter: str) -> str:
    found: str = client("md").get(f"{API}/encounters/{encounter}").json()["status"]
    return found


def test_the_note_the_drafts_and_the_visit_are_signed_together(
        client: Any, practice: Practice, rx: Rx, lab: Lab) -> None:
    prescription, order = _prescription(client, practice, rx), _order(client, practice, lab, rx)
    note = _ready(client, practice, rx.encounter)
    done = _finish(client, rx.encounter, note,
                   prescriptions=[_item(client, "prescriptions", prescription)],
                   orders=[_item(client, "orders", order)])
    assert done.status_code == 200, done.text
    body = done.json()
    assert [p["id"] for p in body["prescriptions"]] == [prescription]
    assert body["prescriptions"][0]["transmission"]["status"] == "queued"  # through the outbox
    assert [o["id"] for o in body["orders"]] == [order]
    assert body["note"]["status"] == "final" and body["encounter"]["status"] == "finished"
    assert _rx_status(practice, prescription) == "active"
    assert _order_status(practice, order) == "active"


def test_a_stale_draft_keeps_nothing(client: Any, practice: Practice, rx: Rx, lab: Lab) -> None:
    prescription, order = _prescription(client, practice, rx), _order(client, practice, lab, rx)
    note = _ready(client, practice, rx.encounter)
    refused = _finish(client, rx.encounter, note,
                      prescriptions=[_item(client, "prescriptions", prescription)],
                      orders=[{"id": order, "version": '"7"'}])
    assert refused.status_code == 412, refused.text
    assert refused.json()["recordId"] == order  # names the draft the clinician hadn't seen
    assert _note_status(client, note) == "preliminary"
    assert _rx_status(practice, prescription) == "draft"
    assert _order_status(practice, order) == "draft"
    assert _visit_status(client, rx.encounter) == "in-progress"
    plain = _finish(client, rx.encounter, note)  # without the drafts, the visit still finishes
    assert plain.status_code == 200, plain.text
    assert "prescriptions" not in plain.json() and "orders" not in plain.json()
    assert _rx_status(practice, prescription) == "draft"


def test_an_unoverridden_alert_names_its_prescription(
        client: Any, practice: Practice, rx: Rx) -> None:
    _allergy(practice, rx)  # amoxicillin: the draft below raises a high allergy alert (D97)
    prescription = _prescription(client, practice, rx)
    note = _ready(client, practice, rx.encounter)
    refused = _finish(client, rx.encounter, note,
                      prescriptions=[_item(client, "prescriptions", prescription)])
    assert refused.status_code == 422, refused.text
    assert refused.json()["recordId"] == prescription
    assert refused.json()["errors"] == [
        {"in": "body", "pointer": "/prescriptions/0/alerts/0", "code": "override-required"}]
    assert _note_status(client, note) == "preliminary"
    assert _visit_status(client, rx.encounter) == "in-progress"
