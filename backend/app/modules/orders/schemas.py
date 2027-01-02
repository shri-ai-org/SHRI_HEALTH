"""Pydantic shapes for the orders module (contracts/openapi/modules/orders.yaml): the doctor's
reads of results and reports, the compendium, and orders. Request bodies the contract closes
(`additionalProperties: false`) forbid unknown fields."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from ..encounters.schemas import ClinicianRef, Closed, CodeableConcept, Coding, Out, Quantity

ReportStatus = Literal["final", "amended", "corrected", "appended"]
ObservationStatus = Literal["final", "amended", "corrected"]
Interpretation = Literal["H", "L", "N", "A", "HH", "LL"]


class ReferenceRange(Out):
    low: Quantity | None = None
    high: Quantity | None = None
    text: str | None = None


class LabObservation(Out):
    id: UUID
    code: CodeableConcept
    status: ObservationStatus
    value: Quantity | None = None
    value_text: str | None = None
    reference_range: ReferenceRange | None = None
    interpretation: Interpretation | None = None


class ReportAddress(Out):
    """The contract's U.S. Address, for a report's letterhead (an organization's)."""
    lines: Annotated[list[Annotated[str, StringConstraints(max_length=100)]],
                     Field(min_length=1, max_length=3)]
    city: Annotated[str, StringConstraints(max_length=60)]
    state: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    postal_code: Annotated[str, StringConstraints(pattern=r"^\d{5}(-\d{4})?$")]
    country: Literal["US"] = "US"


class ReportFacility(Out):
    """ReportFacility (#954): the lab's or radiology group's letterhead."""
    name: Annotated[str, StringConstraints(max_length=200)]
    address: ReportAddress | None = None
    phone: Annotated[str, StringConstraints(pattern=r"^\+[1-9]\d{6,14}$")] | None = None


class LabResult(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    code: CodeableConcept
    status: ReportStatus
    collected_at: datetime | None = None
    issued_at: datetime | None = None
    performer: str | None = None
    facility: ReportFacility | None = None
    accession_number: Annotated[str, StringConstraints(max_length=60)] | None = None
    ordering_provider: Annotated[str, StringConstraints(max_length=200)] | None = None
    conclusion: str | None = None
    observations: Annotated[list[LabObservation], Field(max_length=200)] = []


class LabResultList(Out):
    items: list[LabResult]
    next_cursor: str | None = None


class ImagingReportImage(Out):
    """An illustrative image on an imaging report (#386), read through ``createDownloadUrl``
    with its file ID (purpose ``imaging``)."""
    id: UUID
    caption: str = Field(max_length=200)
    label: Literal["Illustrative image"] = "Illustrative image"
    content_type: Literal["image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1, le=524288)


class ImagingReport(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    code: CodeableConcept
    status: ReportStatus
    studied_at: datetime | None = None
    issued_at: datetime | None = None
    performer: str | None = None
    facility: ReportFacility | None = None
    accession_number: Annotated[str, StringConstraints(max_length=60)] | None = None
    ordering_provider: Annotated[str, StringConstraints(max_length=200)] | None = None
    signed_by: Annotated[str, StringConstraints(max_length=200)] | None = None
    impression: str | None = None
    text: str | None = None
    images: Annotated[list[ImagingReportImage], Field(max_length=3)] | None = None


class ImagingReportList(Out):
    items: list[ImagingReport]
    next_cursor: str | None = None


# ------------------------------------------------------------------------ orders (#132-139)
OrderCategory = Literal["laboratory", "imaging"]
OrderPriority = Literal["routine", "urgent", "asap", "stat"]
OrderStatus = Literal["draft", "active", "completed", "revoked", "entered-in-error"]
OrderTrackingStatus = Literal["draft", "ordered", "sent", "received", "resulted", "cancelled",
                              "error"]
Reason = Annotated[str, StringConstraints(min_length=3, max_length=500)]


class OrderableTest(Out):
    id: UUID
    code: CodeableConcept
    name: str = Field(max_length=200)
    category: OrderCategory
    provider_name: str = Field(max_length=200)
    specimen_type: str | None = Field(default=None, max_length=100)
    requires_fasting: bool


class OrderableTestList(Out):
    items: Annotated[list[OrderableTest], Field(max_length=100)]
    next_cursor: str | None = None


class Order(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    category: OrderCategory
    code: CodeableConcept
    display: str = Field(max_length=200)
    priority: OrderPriority
    status: OrderStatus
    tracking_status: OrderTrackingStatus
    ordered_at: datetime | None = None
    ordered_by: ClinicianRef | None = None
    performer_name: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=500)
    result_id: UUID | None = None
    tracking_updated_at: datetime | None = None
    cancel_reason: str | None = Field(default=None, max_length=500)


class OrderList(Out):
    items: Annotated[list[Order], Field(max_length=100)]
    next_cursor: str | None = None


class OrderCreate(Closed):
    patient_id: UUID
    encounter_id: UUID
    test_id: UUID
    priority: OrderPriority
    reason: Reason | None = None
    note_to_performer: Annotated[str, StringConstraints(max_length=500)] | None = None
    duplicate_override_reason: Reason | None = None
    ai_chart_answer_id: UUID | None = None  # D127: MD and APP only (ai_answer.py)


class OrderCancel(Closed):
    reason: Reason


class OrderEnteredInError(Closed):
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)]


# ------------------------------------------------------------------------------- referrals
ReferralSpecialty = Literal["207RC0000X", "207N00000X", "207RE0101X", "207RG0100X",
                            "2084N0400X", "207X00000X", "225100000X", "207RP1001X",
                            "207RR0500X", "208800000X"]
ReferralUrgency = Literal["routine", "urgent", "asap"]
ReferralStatus = Literal["sent", "scheduled", "completed", "cancelled"]
Note = Annotated[str, StringConstraints(max_length=500)]


class Referral(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    specialty: CodeableConcept
    reason: str = Field(max_length=500)
    urgency: ReferralUrgency
    status: ReferralStatus
    referred_at: datetime
    referred_by: ClinicianRef
    status_updated_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)
    version: str = Field(max_length=128, pattern=r'^"[^"]{1,126}"$')


class ReferralList(Out):
    items: Annotated[list[Referral], Field(max_length=100)]
    next_cursor: str | None = None


class ReferralCreate(Closed):
    patient_id: UUID
    encounter_id: UUID | None = None
    specialty: ReferralSpecialty
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]
    urgency: ReferralUrgency
    note: Note | None = None
    ai_chart_answer_id: UUID | None = None  # D127: MD and APP only (ai_answer.py)


class ReferralStatusUpdate(Closed):
    status: Literal["scheduled", "completed", "cancelled"]
    note: Note | None = None


# ------------------------------------------------------------------ results comparison (W5)
ResultGroupKind = Literal["hematology", "chemistry", "other-lab", "imaging"]


class ResultColumn(Out):
    key: Annotated[str, Field(max_length=40)]
    collected_on: date
    collected_at: datetime


class ResultCell(Out):
    column_key: Annotated[str, Field(max_length=40)]
    report_id: UUID
    observation_id: UUID | None = None
    value: Quantity | None = None
    value_text: Annotated[str, Field(max_length=200)] | None = None
    interpretation: Interpretation | None = None
    status: ReportStatus | None = None
    unit_differs: bool | None = None
    more_on_day: Annotated[int, Field(ge=1, le=50)] | None = None
    impression: Annotated[str, Field(max_length=200)] | None = None
    imaging_study_id: UUID | None = None
    image_count: Annotated[int, Field(ge=0, le=3)] | None = None


class ResultRow(Out):
    code: Coding
    unit: Annotated[str, Field(max_length=40)] | None = None
    reference_range: ReferenceRange | None = None
    cells: Annotated[list[ResultCell], Field(max_length=12)]


class ResultGroup(Out):
    group: ResultGroupKind
    label: Annotated[str, Field(max_length=60)]
    rows: Annotated[list[ResultRow], Field(max_length=500)]


class ResultsComparison(Out):
    patient_id: UUID
    columns: Annotated[list[ResultColumn], Field(max_length=12)]
    groups: Annotated[list[ResultGroup], Field(max_length=4)]
    next_columns: str | None = None


# ------------------------------------------------------------------ order sets (#635 W2, D135)
OrderSetItemKind = Literal["laboratory", "imaging", "referral", "nurse-communication"]


class OrderSetSummary(Out):
    id: UUID
    name: str
    description: str | None = None
    specialty: str | None = None
    item_count: int
    active: bool


class OrderSetList(Out):
    items: list[OrderSetSummary]
    next_cursor: str | None = None


class OrderSetItem(Out):
    id: UUID
    kind: OrderSetItemKind
    test_id: UUID | None = None
    specialty: ReferralSpecialty | None = None
    instruction: str | None = None
    display: str
    default_priority: OrderPriority
    default_reason: str | None = None
    selected_by_default: bool


class OrderSet(OrderSetSummary):
    items: list[OrderSetItem]


# --------------------------------------------------------- one search (#635 W2, contract #733)
OrderableKind = Literal["laboratory", "imaging", "referral", "nurse-communication", "order-set"]


class Orderable(Out):
    kind: OrderableKind
    id: UUID | None = None  # absent for a referral, which ``code`` names (#733)
    display: str
    code: str | None = None
    category: str | None = None


class OrderableList(Out):
    items: list[Orderable]
    next_cursor: str | None = None


# ---------------------------------------------------------------- order batches (D135, W2)
OrderBatchStatus = Literal["draft", "signed", "entered-in-error"]


class StaffRef(Out):
    """A staff user, for display (inbox.yaml StaffRef: the user's ID, never a practitioner's)."""
    id: UUID
    display_name: str = Field(max_length=200)


class OrderSetApplyItem(Closed):
    item_id: UUID
    priority: OrderPriority | None = None
    reason: Note | None = None
    duplicate_override_reason: Note | None = None


class OrderSetApply(Closed):
    patient_id: UUID
    encounter_id: UUID
    items: Annotated[list[OrderSetApplyItem], Field(min_length=1, max_length=50)]


class OrderBatch(Out):
    id: UUID
    order_set_id: UUID
    patient_id: UUID
    encounter_id: UUID
    status: OrderBatchStatus
    orders: Annotated[list[Order], Field(max_length=50)]
    created_at: datetime
    created_by: StaffRef
    signed_at: datetime | None = None
    signed_by: StaffRef | None = None


# ---------------------------------------------------------- nurse communications (D135, W3)
NurseCommunicationStatus = Literal["active", "completed", "revoked", "entered-in-error"]


class NurseCommunicationAssigneeInput(Closed):
    """A user by `id`; the RN or MA role by `code` or by `id`, exactly one (#848: a screen has
    no role IDs, they differ on every database)."""
    type: Literal["user", "role"]
    id: UUID | None = None
    code: Literal["RN", "MA"] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> NurseCommunicationAssigneeInput:
        if self.type == "user" and (self.id is None or self.code is not None):
            raise ValueError("a user assignee takes its id only")
        if self.type == "role" and (self.id is None) == (self.code is None):
            raise ValueError("a role assignee takes its id or its code, exactly one")
        return self


class NurseCommunicationAssignee(Out):
    type: Literal["user", "role"]
    id: UUID
    code: Literal["RN", "MA"] | None = None  # set for a role assignee


class NurseCommunicationCreate(Closed):
    patient_id: UUID
    encounter_id: UUID
    instruction: Annotated[str, StringConstraints(min_length=3, max_length=1000)]
    priority: OrderPriority = "routine"
    assignee: NurseCommunicationAssigneeInput
    due_at: datetime | None = None


class NurseCommunication(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    instruction: str = Field(max_length=1000)
    priority: OrderPriority
    assignee: NurseCommunicationAssignee
    due_at: datetime | None = None
    status: NurseCommunicationStatus
    ordered_at: datetime
    ordered_by: StaffRef
    completed_at: datetime | None = None
    completed_by: StaffRef | None = None
    completion_note: str | None = Field(default=None, max_length=500)
    cancelled_at: datetime | None = None
    cancelled_by: StaffRef | None = None
    cancel_reason: str | None = Field(default=None, max_length=500)
    inbox_item_id: UUID


class NurseCommunicationList(Out):
    items: Annotated[list[NurseCommunication], Field(max_length=100)]
    next_cursor: str | None = None


class NurseCommunicationComplete(Closed):
    note: Note | None = None


class NurseCommunicationCancel(Closed):
    reason: Reason


class NurseCommunicationEnteredInError(Closed):
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)]
