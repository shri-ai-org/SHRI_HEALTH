"""Request and response shapes of the clinician visit workspace (#635 W17;
contracts/openapi/modules/encounters.yaml): getVisitWorkspace, startConsultation,
wrapUpEncounter, signAndFinishEncounter, bookFollowUp and listFollowUpSlots."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from ..history.schemas import Allergy, Problem
from ..patients.schemas import PatientSummary
from ..scheduling.schemas import Appointment, Slot
from . import notes_schemas as ns
from .schemas import Closed, Encounter, FollowUpRequest, Out

VisitState = Literal["waiting", "in-consultation", "wrapping-up", "done"]
Part = Literal["appointment", "allergies", "problems", "draftNote", "followUp",
               "resultsToReview", "openCareGaps", "unsignedOrders", "draftPrescriptions"]
WrapUpKind = Literal["no-draft-note", "other-draft-open", "note-section-empty",
                     "ai-suggestion-undecided", "no-diagnosis", "unsigned-orders",
                     "draft-prescriptions", "no-instructions", "no-follow-up", "consent-missing"]


class ConsultationStart(Closed):
    ambient_dictation: bool = False
    room_location_id: UUID | None = None


class Counts(Out):
    results_to_review: int | None = None
    open_care_gaps: int | None = None
    unsigned_orders: int | None = None
    draft_prescriptions: int | None = None


class VisitWorkspace(Out):
    encounter: Encounter
    appointment: Appointment | None = None
    patient: PatientSummary
    allergies: list[Allergy] | None = None
    problems: list[Problem] | None = None
    visit_state: VisitState
    waiting_since: datetime | None = None
    consultation_started_at: datetime | None = None
    room_name: str | None = None
    telehealth: bool
    video_visit_id: UUID | None = None
    draft_note: ns.Note | None = None
    follow_up: FollowUpRequest | None = None
    counts: Counts
    unavailable: list[Part]


class WrapUpItem(Out):
    kind: WrapUpKind
    blocking: bool
    message: str
    record_id: UUID | None = None


class WrapUpChecklist(Out):
    visit_state: VisitState
    can_sign_and_finish: bool
    items: list[WrapUpItem]


class FollowUpBooking(Closed):
    start_at: AwareDatetime
    duration_minutes: Annotated[int, Field(ge=5, le=240)] | None = None
    appointment_type_id: UUID | None = None
    reason_for_visit: Annotated[str, StringConstraints(max_length=500)] | None = None


class FollowUpBooked(Out):
    appointment: Appointment
    follow_up: FollowUpRequest


IntervalUnit = Literal["day", "week", "month"]


class FollowUpSlotList(Out):
    target_date: date
    time_zone: str
    provider_id: UUID
    facility_id: UUID
    items: list[Slot]
    next_cursor: str | None = None


class SignAndFinishItem(Closed):
    id: UUID
    version: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class SignAndFinish(Closed):
    note_id: UUID
    follow_up: FollowUpBooking | None = None
    #: #635 Stage 2: signed with the note once the medications and orders services offer it
    #: (NOTE_FOR_THULASI); until then a non-empty list is refused and nothing is signed.
    prescriptions: Annotated[list[SignAndFinishItem], Field(max_length=20)] | None = None
    orders: Annotated[list[SignAndFinishItem], Field(max_length=50)] | None = None


class NextPatient(Out):
    appointment_id: UUID
    patient_id: UUID


class SignAndFinishResult(Out):
    encounter: Encounter
    note: ns.Note
    follow_up: FollowUpRequest | None = None
    next_patient: NextPatient | None = None
