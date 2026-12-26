"""Request and response shapes for notes (contracts/openapi/modules/encounters.yaml: Note,
NoteSection, NoteAddendum, CosignReturn, NoteCreate, NotePatch, NoteSectionText, AddendumCreate,
CosignDecision, NoteList, NoteVersion, NoteVersionSection, NoteVersionList). ``NoteSummary``
and the shared shapes are in schemas.py."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.modules.ai.schemas import AiSuggestion

from .schemas import ClinicianRef, Closed, CodeableConcept, NoteSummary, Out

NoteStatus = Literal["preliminary", "final", "amended", "entered-in-error"]
CosignStatus = Literal["not-required", "pending", "returned", "cosigned"]


class NoteSection(Out):
    id: UUID
    code: str
    title: str
    sequence: int
    required: bool
    text: str
    entry_source: Literal["clinician", "ai-generated", "imported"]
    ai_suggestion_id: UUID | None = None
    ai_decision: Literal["pending", "accepted", "edited", "rejected"] | None = None
    ai_suggestion: AiSuggestion | None = None


class NoteAddendum(Out):
    id: UUID
    text: str
    author: ClinicianRef
    signed_at: datetime


class CosignReturn(Out):
    comment: str
    returned_at: datetime
    returned_by: ClinicianRef


AsaClass = Literal["I", "II", "III", "IV", "V", "VI", "IE", "IIE", "IIIE", "IVE", "VE"]


class MedicationGiven(Closed):
    name: Annotated[str, StringConstraints(max_length=200)]
    dose_text: Annotated[str, StringConstraints(max_length=100)] | None = None  # as typed


class ProcedureDetails(Closed):
    """A procedure note's structured part (#635 W9; rules in procedure_notes)."""
    asa_class: AsaClass | None = None
    sedation: Literal["none", "minimal", "moderate", "deep", "general"] | None = None
    medications_given: Annotated[list[MedicationGiven], Field(max_length=30)] | None = None
    consent_id: UUID | None = None


class Note(Out):
    id: UUID
    encounter_id: UUID
    patient_id: UUID
    note_type: CodeableConcept
    title: str
    status: NoteStatus
    cosign_status: CosignStatus
    cosigner: ClinicianRef | None = None
    template_id: UUID | None = None
    author: ClinicianRef
    ai_assisted: bool
    sections: list[NoteSection]
    addenda: list[NoteAddendum]
    signed_at: datetime | None = None
    signed_by: ClinicianRef | None = None
    cosigned_at: datetime | None = None
    cosigned_by: ClinicianRef | None = None
    cosign_return: CosignReturn | None = None
    created_at: datetime
    updated_at: datetime
    procedure_details: ProcedureDetails | None = None


class NoteCreate(Closed):
    template_id: UUID | None = None
    note_type: CodeableConcept | None = None
    title: Annotated[str, StringConstraints(max_length=300)] | None = None
    prefill_from_chart: bool = False  # #635 W14: the template's history sections from the chart


class NoteSectionText(Closed):
    id: UUID
    text: Annotated[str, StringConstraints(max_length=50000)]


class NotePatch(Closed):
    title: Annotated[str, StringConstraints(max_length=300)] | None = None
    sections: Annotated[list[NoteSectionText], Field(max_length=30)] | None = None
    procedure_details: ProcedureDetails | None = None


class AddendumCreate(Closed):
    text: Annotated[str, StringConstraints(min_length=1, max_length=20000)]


class NoteEnteredInError(Closed):
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)]


class CosignDecision(Closed):
    decision: Literal["cosign", "return"]
    comment: Annotated[str, StringConstraints(min_length=1, max_length=2000)] | None = None


class NoteList(Out):
    items: list[NoteSummary]
    next_cursor: str | None = None


NoteKind = Literal["progress", "history-and-physical", "procedure", "discharge", "nursing",
                   "outside"]


class NoteSource(Out):
    type: Literal["internal", "outside"]
    name: str | None = None
    document_id: UUID | None = None


class PatientNote(Out):
    """A row of the previous-notes list (#635 W4). ``id`` is the document's for an outside record,
    whose author is given only when it names a practitioner we know."""
    id: UUID
    note_type: CodeableConcept
    title: str
    status: NoteStatus
    cosign_status: CosignStatus
    author: ClinicianRef | None = None
    ai_assisted: bool
    signed_at: datetime | None = None
    updated_at: datetime
    encounter_id: UUID | None = None
    encounter_date: date | None = None
    kind: NoteKind | None = None
    source: NoteSource


class PatientNoteList(Out):
    items: list[PatientNote]
    next_cursor: str | None = None


class NoteVersionSection(Out):
    code: str
    title: str
    text: str


class NoteVersion(Out):
    version_id: int
    recorded_at: datetime
    recorded_by: ClinicianRef | None = None
    status: NoteStatus
    cosign_status: CosignStatus
    title: str
    sections: list[NoteVersionSection]


class NoteVersionList(Out):
    items: list[NoteVersion]
    next_cursor: str | None = None
