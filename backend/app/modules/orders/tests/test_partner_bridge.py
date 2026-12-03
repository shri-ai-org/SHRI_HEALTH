"""The LabOrder the orders module builds (partner_bridge.py) against its JSON Schema
(contracts/partners/lab/lab-order.schema.json), the refusals that dead-letter a message at once,
and the worker's registry entries. No database; synthetic data only."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.db.models import systems
from app.integration import outbound
from app.integration.worker import DeliveryError
from app.modules.eligibility.tests.schema_check import errors

from .. import partner_bridge as bridge
from ..order_repository import Code, LabOrderData, OrderState

SHAPES = Path(__file__).resolve().parents[5] / "contracts" / "partners" / "lab"
LAB_ORDER = json.loads((SHAPES / "lab-order.schema.json").read_text(encoding="utf-8"))
NOW = dt.datetime(2026, 11, 20, 15, 31, 4, tzinfo=dt.UTC)
DATA = LabOrderData(
    id=uuid4(), status="active", intent="order", priority="stat", category="laboratory",
    signed_at=dt.datetime(2026, 11, 20, 15, 31, tzinfo=dt.UTC),
    code=Code(systems.LOINC, "4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood"),
    code_text="Hemoglobin A1c", patient_birth_date=dt.date(1990, 3, 14), patient_gender="female",
    patient_family="Lindgren118", patient_given=("Kaia401",), orderer_npi="1234567893",
    orderer_family="Lindqvist58", orderer_given=("Avery401",), performer_code="SIM-LAB",
    performer_name="Example Reference Laboratory (synthetic)", performer_test_code="SIM-A1C",
    note_to_performer="Synthetic test order.")


def test_a_new_order_has_the_lab_order_shape() -> None:
    message = bridge.new_order(DATA, NOW)
    assert errors(LAB_ORDER, message) == []
    assert (message["orderControl"], message["correlationId"], message["createdAt"],
            message["signedAt"], message["priority"]) == (
        "NW", str(DATA.id), "2026-11-20T15:31:04Z", "2026-11-20T15:31:00Z", "stat")
    bare = bridge.new_order(replace(DATA, note_to_performer=None, patient_gender=None,
                                    priority=None, orderer_given=()), NOW)
    assert errors(LAB_ORDER, bare) == []
    assert "noteToPerformer" not in bare and bare["patient"]["sex"] == "unknown"
    assert bare["priority"] == "routine" and "given" not in bare["orderingProvider"]["name"]


@pytest.mark.parametrize(("change", "code"), [
    ({"status": "revoked"}, "order-cancelled"),
    ({"status": "draft"}, "order-not-signed"),
    ({"signed_at": None}, "order-not-signed"),
    ({"code": None}, "loinc-missing"),
    ({"code": Code(systems.SNOMED, "363679005", None)}, "loinc-missing"),
    ({"code_text": None, "code": Code(systems.LOINC, "4548-4", None)}, "test-name-missing"),
    ({"performer_code": "SIM LAB"}, "performer-missing"),
    ({"performer_test_code": None}, "performer-missing"),
    ({"orderer_npi": "123"}, "orderer-npi-missing"),
    ({"orderer_family": None}, "orderer-name-missing"),
    ({"patient_family": None}, "name-missing"),
    ({"patient_birth_date": None}, "birth-date-missing"),
])
def test_an_order_that_can_never_be_built_is_refused(change: dict[str, object],
                                                     code: str) -> None:
    with pytest.raises(bridge.MessageNotBuildable) as refused:
        bridge.new_order(replace(DATA, **change), NOW)  # type: ignore[arg-type]
    assert refused.value.code == code


def test_a_cancel_has_the_lab_order_shape() -> None:
    state = OrderState(id=uuid4(), patient_id=uuid4(), facility_id=None, status="revoked",
                       tracking="cancelled", cancel_reason="Ordered on the wrong visit.",
                       filler_order_number="SIM-L-000417")
    message = bridge.cancel_order(state, NOW)
    assert errors(LAB_ORDER, message) == []
    assert message["fillerOrderNumber"] == "SIM-L-000417"
    without = bridge.cancel_order(replace(state, filler_order_number=None), NOW)
    assert errors(LAB_ORDER, without) == [] and "fillerOrderNumber" not in without
    with pytest.raises(bridge.MessageNotBuildable) as refused:
        bridge.cancel_order(replace(state, status="active"), NOW)
    assert refused.value.code == "order-not-cancelled"


async def test_a_payload_without_an_order_is_a_permanent_failure() -> None:
    for payload in ({}, {"orderId": "nope"}, {"orderId": str(uuid4()), "orderControl": "XO"}):
        with pytest.raises(DeliveryError) as refused:
            await bridge.build_lab_order(None, payload)  # type: ignore[arg-type]
        assert (refused.value.code, refused.value.permanent) == ("invalid-payload", True)


def test_the_builder_and_hooks_are_registered_with_core() -> None:
    assert outbound._BUILDERS[("lab", "ORM^O01")] is bridge.build_lab_order
    assert outbound.hook("sent", "lab", "ORM^O01") is bridge.sent_lab_order
    assert outbound.hook("dead-letter", "lab", "ORM^O01") is bridge.dead_lab_order
