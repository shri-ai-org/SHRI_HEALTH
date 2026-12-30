"""The simulated payer, pharmacy and lab for the demo (D95, D99): outbox adapters that answer the
message themselves and post the signed reply back to our own partner callbacks.

Enabled only with SIMULATED_PARTNERS=true, which settings refuse in production. An endpoint uses
them by its adapter key (admin.integration_endpoint.adapter): `simulated-clearinghouse`,
`simulated-erx` or `simulated-lab`. Sending is the same as for a real partner: the module's
builder makes the request from the IDs in the outbox row (outbound.py), then the reply goes to
{SIMULATED_PARTNER_CALLBACK_URL}/hooks/<partner>, signed with that partner's hook secret, after a
short delay so the send commits first, as a real partner's answer arrives later.

The answers are fixed rules on synthetic data, never on anything real. What a user can read in
them (plan, rejection, result and performer texts) is plain clinic wording, with no "synthetic",
"simulated" or "demo" (Vimal's wording rule, #85, 30 Dec); the code and its names keep them:
- **Payer (271):** a member ID containing `NOTFOUND` is not found, `INACTIVE` is inactive and
  `ERROR` can't be answered; any other is active with a $25.00 in-network office copay, a
  $1,500.00 deductible with $640.00 left, 20% coinsurance and a $5,000.00 out-of-pocket limit.
- **Pharmacy (RxStatus):** a medication whose description contains `REJECT` is rejected (not
  stocked); any other is accepted.
- **Lab and imaging center (LabOrder):** takes every new order (`NW`) and cancel (`CA`) built in
  the LabOrder shape and answers the send with its own message ID (`SIM-LAB-…`), which the
  orders module's send hook files as `sent`. Then it posts to /hooks/lab, each after the delay:
  for a new order a LabOrderStatus `received` with its filler order number (`SIM-L-…` for a lab
  test, `SIM-R-…` for imaging), then, once that was taken (`200`), the LabResult for the test;
  for a cancel a LabOrderStatus `cancelled`. **The result, by the test's name:** a lab test is
  one analyte under the test's LOINC code, normal (`N`) by default, high (`H`) when the name
  contains `ABNORMAL` and critical (`HH`, far above the range) when it contains `CRITICAL`; the
  HbA1c (4548-4), glucose (2345-7) and potassium (2823-3) have their usual units and ranges, any
  other test a unitless value against 0.5–1.5. An imaging study is a narrative (LOINC 18782-3)
  with an impression: normal by default, abnormal (`A`) with an urgent finding when the name
  contains `CRITICAL`. Without HOOK_SECRET_LAB the lab posts nothing (logged, no content).
"""

import asyncio
import json
import logging
import re
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.partner_hooks import sign
from app.integration.outbound import NoBuilder, build
from app.integration.worker import Delivered, DeliveryError, OutboundMessage

log = logging.getLogger(__name__)

REPLY_DELAY_SECONDS = 1.0
ADAPTERS = {"simulated-clearinghouse": "clearinghouse", "simulated-erx": "erx",
            "simulated-lab": "lab"}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value: str) -> dict[str, str]:
    return {"value": value, "currency": "USD"}


def _envelope(message_type: str, request: dict[str, Any], prefix: str) -> dict[str, Any]:
    return {"messageType": message_type, "schemaVersion": "1.0",
            "correlationId": request["correlationId"],
            "responseId": f"{prefix}-{uuid4().hex[:16].upper()}", "respondedAt": _now()}


def payer_answer(request: dict[str, Any]) -> dict[str, Any]:
    """The simulated payer's 271 for a 270."""
    reply = _envelope("271", request, "SIM-271")
    subscriber = request.get("subscriber") or {}
    member = str(subscriber.get("memberId", "")).upper()
    if "NOTFOUND" in member:
        return reply | {"result": "member-not-found",
                        "errors": [{"code": "75", "followUpAction": "C"}]}
    if "ERROR" in member:
        return reply | {"result": "error", "errors": [{"code": "42", "followUpAction": "R"}]}
    service_date = str(request.get("serviceDate", ""))[:4] or str(datetime.now(UTC).year)
    plan = {"name": "Choice PPO",
            "groupNumber": subscriber.get("groupNumber") or "SIM-G001",
            "coverageStartDate": f"{service_date}-01-01"}
    if "INACTIVE" in member:
        return reply | {"result": "inactive", "plan": plan}
    line = {"coverageLevel": "individual", "network": "in"}
    return reply | {"result": "active", "plan": plan, "benefits": [
        {"benefitType": "active-coverage", "serviceTypeCode": "30", "coverageLevel": "individual"},
        line | {"benefitType": "copay", "serviceTypeCode": "98", "timePeriod": "visit",
                "amount": _money("25.00")},
        line | {"benefitType": "deductible", "serviceTypeCode": "30",
                "timePeriod": "calendar-year", "amount": _money("1500.00")},
        line | {"benefitType": "deductible", "serviceTypeCode": "30", "timePeriod": "remaining",
                "amount": _money("640.00")},
        line | {"benefitType": "coinsurance", "serviceTypeCode": "30", "percent": "20"},
        line | {"benefitType": "out-of-pocket", "serviceTypeCode": "30",
                "timePeriod": "calendar-year", "amount": _money("5000.00")},
    ]}


def pharmacy_answer(request: dict[str, Any]) -> dict[str, Any]:
    """The simulated pharmacy's RxStatus for a NewRx."""
    reply = _envelope("RxStatus", request, "SIM-RX")
    medication = request.get("medication") or {}
    if "REJECT" in str(medication.get("description", "")).upper():
        return reply | {"status": "rejected", "rejection": {
            "code": "900", "descriptionCode": "1000",
            "message": "Drug not stocked at this pharmacy."}}
    return reply | {"status": "accepted"}


ANSWERS = {"clearinghouse": payer_answer, "erx": pharmacy_answer}


def lab_accepts(request: dict[str, Any]) -> str:
    """The simulated lab and imaging center takes a LabOrder (NW or CA) and returns its own
    message ID. Anything not in the LabOrder shape can never be taken: a permanent failure."""
    control = request.get("orderControl")
    if request.get("messageType") != "LabOrder" or control not in ("NW", "CA"):
        raise DeliveryError("invalid-message", permanent=True)
    return f"SIM-LAB-{uuid4().hex[:16].upper()}"


#: Known analytes: unit, reference range (low, high), and the normal, abnormal (H) and critical
#: (HH) values. Synthetic, fixed values; any other test uses DEFAULT_ANALYTE.
ANALYTES: dict[str, tuple[str, str, str, str, str, str]] = {
    "4548-4": ("%", "4.0", "5.6", "5.4", "6.4", "14.2"),  # HbA1c
    "2345-7": ("mg/dL", "70", "99", "92", "128", "512"),  # glucose
    "2823-3": ("mmol/L", "3.5", "5.1", "4.2", "5.4", "6.8"),  # potassium
}
DEFAULT_ANALYTE = ("1", "0.5", "1.5", "1.0", "1.8", "9.9")
NARRATIVE_LOINC = "18782-3"
LOINC_CODE = re.compile(r"^[0-9]{1,7}-[0-9]$")


def _imaging(request: dict[str, Any]) -> bool:
    return request.get("category") == "imaging"


def lab_filler_number(request: dict[str, Any]) -> str:
    """The center's own order number for a new order (ORC-3)."""
    return f"SIM-{'R' if _imaging(request) else 'L'}-{uuid4().hex[:12].upper()}"


def lab_status(request: dict[str, Any], status: str, filler: str | None = None
               ) -> dict[str, Any]:
    """The simulated center's LabOrderStatus: `received` (with its filler order number) or
    `cancelled` (the answer to a cancel)."""
    reply = _envelope("LabOrderStatus", request, "SIM-LAB") | {"status": status}
    return reply | ({"fillerOrderNumber": filler} if filler else {})


def lab_result(request: dict[str, Any], filler: str, now: datetime | None = None
               ) -> dict[str, Any]:
    """The simulated center's LabResult for a new order (the rules in the module docstring)."""
    issued = (now or datetime.now(UTC)).replace(microsecond=0)
    test = request.get("test") or {}
    name = str(test.get("name") or "Laboratory test")[:200]
    loinc = str(test.get("loinc") or "")
    loinc = loinc if LOINC_CODE.fullmatch(loinc) else "11502-2"
    performer = str((request.get("performer") or {}).get("name") or "Outside laboratory")
    critical = "CRITICAL" in name.upper()
    report: dict[str, Any] = {
        "loinc": loinc, "name": name, "status": "final",
        "collectedAt": _utc(issued - timedelta(minutes=1)), "issuedAt": _utc(issued),
        "performerName": performer[:200]}
    if _imaging(request):
        finding = ("A finding that needs urgent attention." if critical
                   else "No acute abnormality.")
        result: dict[str, Any] = {"loinc": NARRATIVE_LOINC,
                                  "name": "Radiology Study observation (narrative)",
                                  "text": f"Technique: standard views. Findings: {finding}",
                                  "status": "final"}
        if critical:
            result["interpretation"] = "A"
        report |= {"results": [result], "conclusion": (
            "Critical finding: call the ordering clinician." if critical
            else "No acute abnormality.")}
    else:
        unit, low, high, normal, abnormal, very_high = ANALYTES.get(loinc, DEFAULT_ANALYTE)
        value, flag = ((very_high, "HH") if critical
                       else (abnormal, "H") if "ABNORMAL" in name.upper() else (normal, "N"))
        report["results"] = [{"loinc": loinc, "name": name,
                              "value": {"value": value, "unit": unit},
                              "referenceRange": {"low": low, "high": high, "unit": unit},
                              "interpretation": flag, "status": "final"}]
    return _envelope("LabResult", request, "SIM-LAB") | {
        "fillerOrderNumber": filler, "category": "imaging" if _imaging(request) else "laboratory",
        "report": report}


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SimulatedPartner:
    """An outbox adapter that is also the partner (see the module docstring)."""

    def __init__(self, settings: Settings, partner: str, *,
                 client: httpx.AsyncClient | None = None,
                 delay: float = REPLY_DELAY_SECONDS) -> None:
        if not settings.simulated_partners or not settings.simulated_partner_callback_url:
            raise RuntimeError("The simulated partners are not enabled")
        self._settings = settings
        self._partner = partner
        self._url = f"{settings.simulated_partner_callback_url.rstrip('/')}/hooks/{partner}"
        self._client = client or httpx.AsyncClient(timeout=10.0)
        self._delay = delay
        self._pending: set[asyncio.Task[None]] = set()

    async def send(self, message: OutboundMessage, session: AsyncSession) -> Delivered:
        try:
            request = await build(session, self._partner, message.message_type,
                                  dict(message.payload))
        except NoBuilder:
            raise DeliveryError("no-builder", permanent=True) from None
        if self._partner == "lab":
            control_id = lab_accepts(request)
            self._later(self._answer_lab(request, message))
            return Delivered(control_id=control_id)
        reply = ANSWERS[self._partner](request)
        body = json.dumps(reply, separators=(",", ":")).encode()
        headers = sign(self._settings, self._partner, reply["responseId"], message.tenant_id, body)
        self._later(self._post(body, headers, message))
        return Delivered(control_id=reply["responseId"])

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _post(self, body: bytes, headers: dict[str, str], message: OutboundMessage) -> None:
        await asyncio.sleep(self._delay)
        await self._deliver(body, headers, message)

    async def _deliver(self, body: bytes, headers: dict[str, str], message: OutboundMessage
                       ) -> int | None:
        """Posts one signed reply; its status code, or None when it never arrived."""
        try:
            response = await self._client.post(self._url, content=body, headers=headers)
        except httpx.HTTPError as error:
            log.warning("Simulated %s reply to message %s failed: %s", self._partner,
                        message.id, type(error).__name__)
            return None
        if response.status_code != 200:
            log.warning("Simulated %s reply to message %s answered %s", self._partner,
                        message.id, response.status_code)
        status: int = response.status_code
        return status

    async def _answer_lab(self, request: dict[str, Any], message: OutboundMessage) -> None:
        """The center's answers to a LabOrder, one after the other (module docstring); a result
        follows only an acknowledgement our receiver took."""
        if request.get("orderControl") == "CA":
            steps: list[Callable[[], dict[str, Any]]] = [lambda: lab_status(request, "cancelled")]
        else:
            filler = lab_filler_number(request)
            steps = [lambda: lab_status(request, "received", filler),
                     lambda: lab_result(request, filler)]
        for step in steps:
            await asyncio.sleep(self._delay)
            reply = step()  # made now, so its times are after the delay
            body = json.dumps(reply, separators=(",", ":")).encode()
            try:
                headers = sign(self._settings, "lab", reply["responseId"], message.tenant_id,
                               body)
            except ServiceUnavailable:
                log.warning("Simulated lab reply to message %s not posted: no HOOK_SECRET_LAB",
                            message.id)
                return
            if await self._deliver(body, headers, message) != 200:
                return

    async def drain(self) -> None:
        """Waits for the replies still to be posted (tests, shutdown)."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    async def aclose(self) -> None:
        await self.drain()
        await self._client.aclose()


def simulated_adapters(settings: Settings) -> dict[str, SimulatedPartner]:
    if not settings.simulated_partners:
        return {}
    return {key: SimulatedPartner(settings, partner) for key, partner in ADAPTERS.items()}
