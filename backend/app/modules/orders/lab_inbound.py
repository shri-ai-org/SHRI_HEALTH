"""The lab's answers to our orders (receiveLabMessage, POST /hooks/lab; contracts/partners/lab),
filed by the handlers partner_bridge.py registers with core's receiver (app/integration/inbound.py).
Core has already verified the signature, recorded the message (once per ``webhook-id``) and matched
its ``correlationId`` to our outbound LabOrder of this clinic; it runs the handler as ``shri_app``
in the clinic's system session, in one transaction, with the order locked here
(order_repository.result_target). Core turns ``NotFound`` into ``unknown-correlation`` and
``ValidationFailed`` into ``invalid-message``; ``unknown-correlation`` and ``order-cancelled``
answer the lab ``409`` (the contract), every other outcome ``200``.

- **LabOrderStatus** (the whole message checked against lab-order-status.schema.json):
  ``received`` keeps the filler order number and moves the order to ``received``; ``rejected``
  moves it to ``error``, the lab's reason (clinical text) kept on the status event only;
  ``cancelled`` answers our cancel and is recorded on the revoked order. An acknowledgement for
  a cancelled order is refused (``order-cancelled``).
- **LabResult** (checked against lab-result.schema.json): the report is filed through
  ``app.db.fhir_store.record_report`` (a ``DiagnosticReport``, category LAB or RAD, based on the
  order, performed by the test's lab, with one ``Observation`` per result: its quantity and
  reference range, or its narrative, and the interpretation), the order becomes FHIR
  ``completed`` (tracking ``resulted``), and ``order.status-changed`` and ``result.received``
  (``orderId``, ``patientId``, ``abnormal``, ``critical``; EVENTS.md §4) are published, all in
  the receiver's transaction. **Critical** (D78): an ``HH`` or ``LL`` interpretation is stored as
  the Observation's interpretation, which the critical-result index reads
  (``ix_observation_interpretation_critical``), and the event carries ``critical: true``; the
  inbox item and its escalation are not built here.
- **Filed once:** core files each ``webhook-id`` once; a second answer for an order already past
  that step (a repeat under another ID) changes nothing (``duplicate``). A ``corrected`` report
  is refused (``correction-not-supported``) until amending a filed report is built.

Nothing here logs or keeps a message: codes and IDs only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationFailed
from app.core.events import publish
from app.db import fhir_store as fs
from app.db.models import systems
from app.integration.inbound import Rejected, inbound_message_id
from app.integration.patient_notifications import notify_patient

from . import order_repository as orders
from .partner import announce

PARTNER_ID = r"^[A-Za-z0-9._:-]{1,60}$"
LOINC = r"^[0-9]{1,7}-[0-9]$"
DECIMAL = r"^-?[0-9]{1,9}(\.[0-9]{1,6})?$"
TIMESTAMP = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$"
RESULT_RECEIVED = "result.received"
CRITICAL = frozenset({"HH", "LL"})
ABNORMAL = frozenset({"H", "L", "A", "HH", "LL"})
#: The order's tracking statuses an acknowledgement may move on from (to ``received``).
NOT_YET_RECEIVED = frozenset({"ordered", "sent", "error"})
REPORT_CATEGORY = {"laboratory": "LAB", "imaging": "RAD"}
STORE = fs.SqlFhirStore()


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ----------------------------------------------------------------------- LabOrderStatus
class Rejection(_Closed):
    code: Literal["AE", "AR"]
    message: str | None = Field(default=None, min_length=1, max_length=500)


class LabOrderStatus(_Closed):
    message_type: Literal["LabOrderStatus"] = Field(alias="messageType")
    schema_version: Literal["1.0"] = Field(alias="schemaVersion")
    correlation_id: UUID = Field(alias="correlationId")
    response_id: str = Field(alias="responseId", pattern=PARTNER_ID)
    responded_at: str = Field(alias="respondedAt", pattern=TIMESTAMP, max_length=35)
    status: Literal["received", "rejected", "cancelled"]
    filler_order_number: str | None = Field(default=None, alias="fillerOrderNumber",
                                            pattern=PARTNER_ID)
    rejection: Rejection | None = None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.status == "received" and self.filler_order_number is None:
            raise ValueError("received needs fillerOrderNumber")
        if (self.status == "rejected") != (self.rejection is not None):
            raise ValueError("rejection goes with rejected only")
        return self


# ---------------------------------------------------------------------------- LabResult
class Quantity(_Closed):
    value: str = Field(pattern=DECIMAL, max_length=17)
    unit: str = Field(min_length=1, max_length=32)


class ReferenceRange(_Closed):
    low: str | None = Field(default=None, pattern=DECIMAL, max_length=17)
    high: str | None = Field(default=None, pattern=DECIMAL, max_length=17)
    unit: str | None = Field(default=None, min_length=1, max_length=32)
    text: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _some(self) -> Self:
        if self.low is None and self.high is None and self.text is None:
            raise ValueError("a range has low, high or text")
        return self


class Result(_Closed):
    loinc: str = Field(pattern=LOINC, max_length=9)
    name: str = Field(min_length=1, max_length=200)
    value: Quantity | None = None
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    reference_range: ReferenceRange | None = Field(default=None, alias="referenceRange")
    interpretation: Literal["H", "L", "N", "A", "HH", "LL"] | None = None
    status: Literal["final", "corrected"]

    @model_validator(mode="after")
    def _one_value(self) -> Self:
        if (self.value is None) == (self.text is None):
            raise ValueError("a result has a value or a text")
        return self


class Report(_Closed):
    loinc: str = Field(pattern=LOINC, max_length=9)
    name: str = Field(min_length=1, max_length=200)
    status: Literal["final", "corrected"]
    collected_at: str | None = Field(default=None, alias="collectedAt", pattern=TIMESTAMP,
                                     max_length=35)
    issued_at: str = Field(alias="issuedAt", pattern=TIMESTAMP, max_length=35)
    performer_name: str = Field(alias="performerName", min_length=1, max_length=200)
    results: list[Result] = Field(min_length=1, max_length=100)
    conclusion: str | None = Field(default=None, min_length=1, max_length=2000)


class LabResult(_Closed):
    message_type: Literal["LabResult"] = Field(alias="messageType")
    schema_version: Literal["1.0"] = Field(alias="schemaVersion")
    correlation_id: UUID = Field(alias="correlationId")
    response_id: str = Field(alias="responseId", pattern=PARTNER_ID)
    responded_at: str = Field(alias="respondedAt", pattern=TIMESTAMP, max_length=35)
    filler_order_number: str = Field(alias="fillerOrderNumber", pattern=PARTNER_ID)
    category: Literal["laboratory", "imaging"]
    report: Report


def _parse[T: BaseModel](model: type[T], message: dict[str, Any]) -> T:
    try:
        return model.model_validate(message)
    except ValidationError:  # its text may quote the message: never kept
        raise ValidationFailed() from None


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ------------------------------------------------------------------------------- filing
@dataclass(frozen=True)
class Filed:
    """What filing a lab answer did; ``patient_id`` goes on core's audit row."""

    order_id: UUID
    outcome: str  # received | error | cancelled | resulted | duplicate
    patient_id: UUID | None
    report_id: UUID | None = None
    abnormal: bool = False
    critical: bool = False


async def _target(db: AsyncSession, order_id: UUID, correlation_id: UUID
                  ) -> orders.ResultTarget:
    if correlation_id != order_id:
        raise NotFound()
    target = await orders.result_target(db, order_id)
    if target is None:
        raise NotFound()
    return target


async def file_status(db: AsyncSession, message: dict[str, Any], order_id: UUID) -> Filed:
    """Files the lab's acknowledgement of the order our LabOrder named (no commit)."""
    reply = _parse(LabOrderStatus, message)
    target = await _target(db, order_id, reply.correlation_id)
    duplicate = Filed(order_id, "duplicate", target.patient_id)
    inbound = inbound_message_id(db)
    if reply.status == "cancelled":  # the answer to our cancel (CA)
        if target.status != "revoked":
            raise Rejected("order-not-cancelled")
        if target.lab_cancelled:
            return duplicate
        await orders.add_status_event(db, order_id, "cancelled", message_id=inbound)
        return Filed(order_id, "cancelled", target.patient_id)
    if target.status == "revoked":
        raise Rejected("order-cancelled")
    if target.status == "completed":
        return duplicate
    if target.status != "active":
        raise NotFound()
    if reply.status == "received" and reply.filler_order_number is not None:  # the model's rule
        if target.tracking not in NOT_YET_RECEIVED:
            return duplicate
        await orders.acknowledge(db, order_id, reply.filler_order_number, message_id=inbound)
        tracking = "received"
    elif reply.status == "rejected" and reply.rejection is not None:  # the model's rule
        if target.latest_event == "error":
            return duplicate
        note = reply.rejection.message or "The lab rejected the order."
        await orders.add_status_event(db, order_id, "error", message_id=inbound, note=note)
        tracking = "error"
    else:  # never: the model refuses these
        raise ValidationFailed()
    await announce(db, order_id, tracking, patient_id=target.patient_id,
                   facility_id=target.facility_id)
    return Filed(order_id, tracking, target.patient_id)


def _result_in(r: Result) -> fs.ResultIn:
    code = fs.Coded(system=systems.LOINC, code=r.loinc, display=r.name)
    if r.value is None:
        return fs.ResultIn(code=code, text=r.text, flag=r.interpretation)
    low = high = None
    rng = r.reference_range
    if rng is not None and (rng.unit is None or rng.unit == r.value.unit):
        # a range in another unit than the value is left out rather than mislabelled
        low = Decimal(rng.low) if rng.low is not None else None
        high = Decimal(rng.high) if rng.high is not None else None
    return fs.ResultIn(code=code, value=fs.Measured(Decimal(r.value.value), r.value.unit),
                       low=low, high=high, flag=r.interpretation)


async def file_result(db: AsyncSession, message: dict[str, Any], order_id: UUID) -> Filed:
    """Files the lab's report for the order our LabOrder named (no commit)."""
    reply = _parse(LabResult, message)
    target = await _target(db, order_id, reply.correlation_id)
    report = reply.report
    if target.status == "revoked":
        raise Rejected("order-cancelled")
    if report.status == "corrected":
        raise Rejected("correction-not-supported")
    if target.status == "completed":
        return Filed(order_id, "duplicate", target.patient_id)
    if target.status != "active":
        raise NotFound()
    if reply.category != target.category:
        raise ValidationFailed()
    if target.filler_order_number not in (None, reply.filler_order_number):
        raise Rejected("filler-order-number-mismatch")
    if target.encounter_id is None:
        raise Rejected("encounter-missing")
    if target.performer_organization_id is None:
        raise Rejected("performer-missing")
    issued = _instant(report.issued_at)
    flags = {r.interpretation for r in report.results if r.interpretation}
    try:
        written = await STORE.record_report(db, fs.ReportIn(
            patient_id=target.patient_id, encounter_id=target.encounter_id, order_id=order_id,
            category=REPORT_CATEGORY[reply.category],
            code=fs.Coded(system=systems.LOINC, code=report.loinc, display=report.name),
            effective=_instant(report.collected_at) if report.collected_at else issued,
            issued=issued, performer_organization_id=target.performer_organization_id,
            results=tuple(_result_in(r) for r in report.results),
            conclusion=report.conclusion))
    except fs.PatientMerged:
        raise Rejected("patient-merged") from None
    except fs.InvalidInput:  # its reason may name a code: not kept
        raise ValidationFailed() from None
    inbound = inbound_message_id(db)
    await orders.complete(db, order_id, reply.filler_order_number, message_id=inbound)
    filed = Filed(order_id, "resulted", target.patient_id, report_id=written.id,
                  abnormal=bool(flags & ABNORMAL), critical=bool(flags & CRITICAL))
    await announce(db, order_id, "resulted", patient_id=target.patient_id,
                   facility_id=target.facility_id)
    await publish(db, RESULT_RECEIVED, f"result/{written.id}",
                  {"orderId": str(order_id), "patientId": str(target.patient_id),
                   "abnormal": filed.abnormal, "critical": filed.critical},
                  facility_id=target.facility_id, patient_id=target.patient_id)
    # The patient's "new item" email (D81), queued with the result or not at all; it never fails
    # the filing (no setting, connection or portal account: nothing is queued).
    await notify_patient(db, target.patient_id, "result", written.id)
    return filed
