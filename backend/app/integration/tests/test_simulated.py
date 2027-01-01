"""The simulated payer, pharmacy and lab (integration/simulated.py): their fixed answers, and that
a send builds through the module's builder and posts a reply our receivers accept. No database;
synthetic data only (the names follow the seed's digits rule)."""

import json
import secrets
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from starlette.datastructures import Headers

from app.core.config import Settings
from app.core.partner_hooks import verify
from app.integration import outbound
from app.integration.inbound import PartnerMessage
from app.integration.simulated import (
    SimulatedPartner,
    lab_result,
    lab_status,
    payer_answer,
    pharmacy_answer,
    simulated_adapters,
)
from app.integration.worker import DeliveryError, OutboundMessage
from app.modules.eligibility.tests.schema_check import errors

CORRELATION = str(uuid4())


def _270(member: str) -> dict[str, Any]:
    return {"messageType": "270", "schemaVersion": "1.0", "correlationId": CORRELATION,
            "serviceDate": "2026-11-20",
            "subscriber": {"memberId": member, "groupNumber": "TEST-G778",
                           "name": {"family": "Lindgren118", "given": ["Kaia401"]}}}


def _new_rx(description: str) -> dict[str, Any]:
    return {"messageType": "NewRx", "schemaVersion": "1.0", "correlationId": CORRELATION,
            "medication": {"description": description}}


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test", "simulated_partners": True,
        "simulated_partner_callback_url": "http://api.test",
        "hook_secret_clearinghouse": SecretStr(secrets.token_hex(32)),
        "hook_secret_erx": SecretStr(secrets.token_hex(32)),
        "hook_secret_lab": SecretStr(secrets.token_hex(32))}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


LAB_SCHEMAS = Path(__file__).resolve().parents[4] / "contracts" / "partners" / "lab"


def _lab_schema(name: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((LAB_SCHEMAS / name).read_text(encoding="utf-8"))
    return found


def _lab_order(name: str, category: str = "laboratory", loinc: str = "4548-4",
               control: str = "NW") -> dict[str, Any]:
    return {"messageType": "LabOrder", "schemaVersion": "1.0", "orderControl": control,
            "correlationId": CORRELATION, "category": category,
            "performer": {"code": "SIM-LAB", "name": "Example Reference Laboratory (synthetic)"},
            "test": {"loinc": loinc, "name": name, "performerTestCode": "SIM-T1"}}


def _amounts(reply: dict[str, Any]) -> dict[tuple[str, str], str]:
    return {(b["benefitType"], b.get("timePeriod", "")): b["amount"]["value"]
            for b in reply.get("benefits", []) if "amount" in b}


def test_the_payer_answers_active_with_the_demo_copay() -> None:
    reply = payer_answer(_270("TEST-M0012345"))
    PartnerMessage.model_validate(reply)
    assert (reply["messageType"], reply["correlationId"], reply["result"]) == (
        "271", CORRELATION, "active")
    assert _amounts(reply) == {("copay", "visit"): "25.00",
                               ("deductible", "calendar-year"): "1500.00",
                               ("deductible", "remaining"): "640.00",
                               ("out-of-pocket", "calendar-year"): "5000.00"}
    assert reply["plan"]["groupNumber"] == "TEST-G778"


@pytest.mark.parametrize(("member", "result", "code"), [
    ("TEST-INACTIVE-01", "inactive", None),
    ("TEST-NOTFOUND-01", "member-not-found", "75"),
    ("TEST-ERROR-01", "error", "42"),
])
def test_the_payer_answers_the_other_cases_by_member_id(member: str, result: str,
                                                       code: str | None) -> None:
    reply = payer_answer(_270(member))
    PartnerMessage.model_validate(reply)
    assert reply["result"] == result
    assert "benefits" not in reply
    assert [e["code"] for e in reply.get("errors", [])] == ([code] if code else [])


def test_the_pharmacy_accepts_or_rejects() -> None:
    accepted = pharmacy_answer(_new_rx("amoxicillin 500 MG Oral Capsule"))
    rejected = pharmacy_answer(_new_rx("REJECT test drug 10 MG Oral Tablet"))
    for reply in (accepted, rejected):
        PartnerMessage.model_validate(reply)
    assert (accepted["status"], rejected["status"]) == ("accepted", "rejected")
    assert rejected["rejection"]["code"] == "900"
    assert "rejection" not in accepted


def test_adapters_exist_only_when_enabled() -> None:
    assert simulated_adapters(Settings(environment="test")) == {}
    assert set(simulated_adapters(_settings())) == {"simulated-clearinghouse", "simulated-erx",
                                                    "simulated-lab"}


@pytest.mark.parametrize(("name", "value", "flag"), [
    ("Hemoglobin A1c", "5.4", "N"),
    ("Hemoglobin A1c ABNORMAL (synthetic)", "6.4", "H"),
    ("Hemoglobin A1c CRITICAL (synthetic)", "14.2", "HH"),
])
def test_the_lab_answers_a_lab_test_by_its_name(name: str, value: str, flag: str) -> None:
    request = _lab_order(name)
    reply = lab_result(request, "SIM-L-0001")
    assert errors(_lab_schema("lab-result.schema.json"), reply) == []
    PartnerMessage.model_validate(reply)
    [result] = reply["report"]["results"]
    assert (reply["correlationId"], reply["category"], reply["fillerOrderNumber"]) == (
        CORRELATION, "laboratory", "SIM-L-0001")
    assert (result["loinc"], result["value"], result["interpretation"]) == (
        "4548-4", {"value": value, "unit": "%"}, flag)
    assert result["referenceRange"] == {"low": "4.0", "high": "5.6", "unit": "%"}
    assert reply["report"]["collectedAt"] < reply["report"]["issuedAt"]


def test_an_unknown_test_gets_the_default_analyte() -> None:
    [result] = lab_result(_lab_order("Ferritin", loinc="2276-4"), "SIM-L-2")["report"]["results"]
    assert (result["value"], result["interpretation"]) == ({"value": "1.0", "unit": "1"}, "N")


@pytest.mark.parametrize("critical", [False, True])
def test_the_lab_answers_an_imaging_study_with_a_narrative(critical: bool) -> None:
    name = "Chest X-ray CRITICAL (synthetic)" if critical else "Chest X-ray, two views"
    reply = lab_result(_lab_order(name, "imaging", "36643-5"), "SIM-R-0001")
    assert errors(_lab_schema("lab-result.schema.json"), reply) == []
    [result] = reply["report"]["results"]
    assert (reply["category"], result["loinc"], "value" in result) == (
        "imaging", "18782-3", False)
    assert result.get("interpretation") == ("A" if critical else None)
    assert reply["report"]["conclusion"].startswith("Critical" if critical else "No acute")


#: Words a user never reads in what the partners say (Vimal's wording rule, #85, 30 Dec).
HIDDEN_WORDS = ("synthetic", "simulated", "demo", "sample", "example", "illustrative")


def _shown(reply: dict[str, Any]) -> str:
    """Everything a screen can show from a reply, the IDs and the request's own echo left out."""
    report = reply.get("report") or {}
    texts = [(reply.get("plan") or {}).get("name"), (reply.get("rejection") or {}).get("message"),
             report.get("name"), report.get("performerName"), report.get("conclusion"),
             *[r.get("text") for r in report.get("results") or []]]
    return " ".join(t for t in texts if isinstance(t, str)).lower()


def test_what_a_user_reads_from_the_partners_has_no_demo_words() -> None:
    bare = {"messageType": "LabOrder", "schemaVersion": "1.0", "orderControl": "NW",
            "correlationId": CORRELATION, "category": "imaging", "test": {"loinc": "36643-5"}}
    replies = [payer_answer(_270("TEST-M0012345")), payer_answer(_270("INACTIVE-1")),
               pharmacy_answer(_new_rx("REJECT test drug 10 MG Oral Tablet")),
               lab_result(bare, "SIM-R-1"),
               lab_result(bare | {"category": "laboratory"}, "SIM-L-1"),
               lab_result(bare | {"test": {"loinc": "30799-1", "name": "Head CT CRITICAL"}},
                          "SIM-R-2")]
    shown = [_shown(r) for r in replies]
    assert all(shown)
    assert [w for text in shown for w in HIDDEN_WORDS if w in text] == []
    assert replies[3]["report"]["performerName"] == "Outside laboratory"
    assert replies[4]["report"]["name"] == "Laboratory test"


def test_the_lab_acknowledges_and_answers_cancels() -> None:
    received = lab_status(_lab_order("Hemoglobin A1c"), "received", "SIM-L-0001")
    cancelled = lab_status(_lab_order("Hemoglobin A1c", control="CA"), "cancelled")
    for reply in (received, cancelled):
        assert errors(_lab_schema("lab-order-status.schema.json"), reply) == []
        PartnerMessage.model_validate(reply)
    assert "fillerOrderNumber" not in cancelled


def _lab_message(control: str = "NW") -> OutboundMessage:
    return OutboundMessage(id=uuid4(), tenant_id=uuid4(), endpoint_id=uuid4(),
                           adapter="simulated-lab", message_type="ORM^O01",
                           payload={"orderId": CORRELATION, "orderControl": control},
                           idempotency_key=None, ordering_key=None, attempts=1,
                           max_attempts=8, correlation_id=None, partner="lab")


async def _lab_send(monkeypatch: pytest.MonkeyPatch, built: dict[str, Any], settings: Settings,
                    status: int = 200) -> tuple[Any, list[httpx.Request], OutboundMessage]:
    posted: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        posted.append(request)
        return httpx.Response(status)

    async def build_order(db: Any, payload: dict[str, Any]) -> dict[str, Any]:
        assert payload["orderId"] == CORRELATION
        return built

    monkeypatch.setitem(outbound._BUILDERS, ("lab", "ORM^O01"), build_order)
    lab = SimulatedPartner(settings, "lab", delay=0,
                           client=httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    message = _lab_message(built["orderControl"])
    try:
        delivered = await lab.send(message, session=None)  # type: ignore[arg-type]
    finally:
        await lab.aclose()  # waits for the replies
    return delivered, posted, message


async def test_the_lab_acknowledges_a_new_order_then_posts_its_result(
        monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings()
    delivered, posted, message = await _lab_send(monkeypatch, _lab_order("Hemoglobin A1c"),
                                                 settings)
    assert delivered.control_id is not None and delivered.control_id.startswith("SIM-LAB-")
    ack, result = (json.loads(p.read()) for p in posted)
    assert (ack["status"], result["messageType"]) == ("received", "LabResult")
    assert result["fillerOrderNumber"] == ack["fillerOrderNumber"]
    assert ack["fillerOrderNumber"].startswith("SIM-L-")
    for request, reply in zip(posted, (ack, result), strict=True):
        assert str(request.url) == "http://api.test/hooks/lab"
        hook = verify(settings, "lab", Headers(dict(request.headers)), request.read())
        assert (hook.clinic_id, hook.message_id) == (message.tenant_id, reply["responseId"])


async def test_the_lab_answers_a_cancel_with_cancelled_only(
        monkeypatch: pytest.MonkeyPatch) -> None:
    _, posted, _ = await _lab_send(monkeypatch, _lab_order("Hemoglobin A1c", control="CA"),
                                   _settings())
    assert [json.loads(p.read())["status"] for p in posted] == ["cancelled"]


async def test_no_result_follows_an_acknowledgement_we_refused(
        monkeypatch: pytest.MonkeyPatch) -> None:
    _, posted, _ = await _lab_send(monkeypatch, _lab_order("Hemoglobin A1c"), _settings(),
                                   status=409)
    assert [json.loads(p.read())["messageType"] for p in posted] == ["LabOrderStatus"]


async def test_the_lab_posts_nothing_without_its_hook_secret(
        monkeypatch: pytest.MonkeyPatch) -> None:
    delivered, posted, _ = await _lab_send(monkeypatch, _lab_order("Hemoglobin A1c"),
                                           _settings(hook_secret_lab=None))
    assert delivered.control_id is not None  # the order itself is still sent
    assert posted == []


async def test_anything_not_a_lab_order_is_a_permanent_failure(
        monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(DeliveryError) as refused:
        await _lab_send(monkeypatch, _lab_order("x") | {"messageType": "NewRx"}, _settings())
    assert (refused.value.code, refused.value.permanent) == ("invalid-message", True)


def _message(message_type: str) -> OutboundMessage:
    return OutboundMessage(id=uuid4(), tenant_id=uuid4(), endpoint_id=uuid4(),
                           adapter="simulated-clearinghouse", message_type=message_type,
                           payload={"eligibilityCheckId": CORRELATION}, idempotency_key=None,
                           ordering_key=None, attempts=1, max_attempts=8, correlation_id=None)


async def test_a_send_builds_through_the_module_and_posts_a_signed_reply(
        monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings()
    posted: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        posted.append(request)
        return httpx.Response(200)

    async def build_270(db: Any, payload: dict[str, Any]) -> dict[str, Any]:
        assert payload == {"eligibilityCheckId": CORRELATION}
        return _270("TEST-M0012345")

    monkeypatch.setitem(outbound._BUILDERS, ("clearinghouse", "270"), build_270)
    partner = SimulatedPartner(settings, "clearinghouse", delay=0,
                               client=httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    message = _message("270")

    delivered = await partner.send(message, session=None)  # type: ignore[arg-type]
    await partner.aclose()

    (request,) = posted
    assert str(request.url) == "http://api.test/hooks/clearinghouse"
    body = request.read()
    reply = json.loads(body)
    assert delivered.control_id == reply["responseId"]
    hook = verify(settings, "clearinghouse", Headers(dict(request.headers)), body)
    assert (hook.clinic_id, hook.message_id) == (message.tenant_id, reply["responseId"])


async def test_a_message_no_module_builds_is_a_permanent_failure() -> None:
    partner = SimulatedPartner(_settings(), "erx", delay=0)
    with pytest.raises(DeliveryError) as refused:
        await partner.send(_message("NoSuchType"), session=None)  # type: ignore[arg-type]
    assert (refused.value.code, refused.value.permanent) == ("no-builder", True)
    await partner.aclose()
