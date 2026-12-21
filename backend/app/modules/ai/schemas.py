"""Data the AI module takes and returns: the gateway's plain dataclasses (service layer), then
the contract's request and response bodies (contracts/openapi/modules/ai.yaml, batch 7):
NoteDraftCreate, AiSuggestion, AiSuggestionDecision, Transcription, AiSettings and
AiSettingsUpdate."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from app.db.models.enums import AIFeature

#: The model's output for a note draft (AI-01). The same document as
#: ai/eval/data/note_draft.schema.json, which the evaluation harness scores against; a test
#: keeps the two equal. Anything outside it is dropped (output.prune).
NOTE_DRAFT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "shri-health:ai:note-draft/1",
    "title": "AI-01 note draft (model output)",
    "description": (
        "What the model must return for a note draft: the template's sections by LOINC "
        "section code, and what it could not determine (kept unknown, never invented; FRS "
        "§3.4). The gateway's NOTE_DRAFT_SCHEMA (backend/app/modules/ai/schemas.py) is the same "
        "document; a backend test compares them."),
    "type": "object",
    "additionalProperties": False,
    "required": ["sections"],
    "properties": {
        "sections": {
            "type": "array",
            "maxItems": 20,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["code", "text"],
                "properties": {
                    "code": {"type": "string", "pattern": "^[0-9]{1,7}-[0-9]$"},
                    "text": {"type": "string", "maxLength": 20000},
                },
            },
        },
        "unknowns": {
            "type": "array",
            "maxItems": 20,
            "items": {"type": "string", "minLength": 1, "maxLength": 500},
        },
    },
}

#: The prompt code a clinic's (or the platform's) active ``prompt_template`` uses for AI-01.
NOTE_DRAFT_PROMPT = "note-draft"
#: Version tag of the gateway pipeline, in ``ai_request.pipeline_version``.
PIPELINE_VERSION = "gateway/2"
#: ``ai_suggestion.target_resource_type`` of one AI-drafted note section (contract
#: ``targetType: note-section``; ``target_id`` is the section's ID).
NOTE_SECTION = "CompositionSection"
#: The source a draft section links to: a segment of the visit transcript (AiSourceLink).
TRANSCRIPTION = "Transcription"


@dataclass(frozen=True)
class TemplateSection:
    """One section of the note template the draft fills (LOINC section code)."""
    code: str
    title: str
    required: bool = False


@dataclass(frozen=True)
class SourceRef:
    """A chart record the request read (ai_request_input_ref): FHIR type, ID, version."""
    resource_type: str
    resource_id: UUID
    version: int | None = None


@dataclass(frozen=True)
class Segment:
    """One stretch of a transcript (contract TranscriptSegment): what source links point at."""
    sequence: int
    start_ms: int
    end_ms: int
    speaker: str
    text: str
    confidence: str | None = None


@dataclass(frozen=True)
class NoteDraftRequest:
    """AI-01: draft a note on an encounter from its visit transcript.

    ``transcript`` is the visit text sent to the model: the transcript, or the clinician's
    dictation (``dictated``); it goes nowhere else (never a log, never a table: ``ai_request``
    keeps its SHA-256 only). ``segments`` are a transcript's timed segments, which each drafted
    section's source links point at (the transcription ``transcription_id``); a dictation has
    none. ``patient_context`` is the minimum the note needs from the chart (age and sex, e.g.
    "41-year-old female"); ``chart`` the allergy, medication and diagnosis lines the clinician
    may read (chart_context.py)."""
    encounter_id: UUID
    patient_id: UUID
    transcript: str
    sections: tuple[TemplateSection, ...]
    note_type_loinc: str
    title: str
    template_id: UUID | None = None
    patient_context: str | None = None
    sources: tuple[SourceRef, ...] = ()
    transcription_id: UUID | None = None
    segments: tuple[Segment, ...] = ()
    dictated: bool = False
    chart: str | None = None
    #: The visit's conversation, listened to with the patient's consent: the ambient prompt, which
    #: also suggests diagnoses, prescriptions, orders and a follow-up (ambient.py).
    ambient: bool = False


@dataclass(frozen=True)
class DraftSectionIn:
    code: str
    title: str
    text: str


@dataclass(frozen=True)
class AIDraftIn:
    """What the gateway hands the encounters module: an unsigned draft whose non-empty
    sections each came from their own suggestion (``suggestions``: section code, suggestion)."""
    encounter_id: UUID
    note_type_loinc: str
    title: str
    sections: tuple[DraftSectionIn, ...]
    suggestions: tuple[tuple[str, UUID], ...]
    template_id: UUID | None = None


@dataclass(frozen=True)
class DraftWritten:
    note_id: UUID
    version: int
    sections: tuple[tuple[str, UUID], ...] = ()   # section code, section ID


@dataclass(frozen=True)
class PromptRef:
    id: UUID | None     # None: the built-in default (prompts.DEFAULT), no prompt_template row
    code: str
    version: int
    feature: AIFeature
    template: str
    output_schema: dict[str, Any] | None


@dataclass(frozen=True)
class DraftProvenance:
    """Where an AI draft came from: the model, the prompt version, when, and from what."""
    request_id: UUID
    suggestion_ids: tuple[UUID, ...]
    model: str
    prompt_template_id: UUID | None
    prompt_code: str
    prompt_version: int
    requested_at: datetime
    sources: tuple[SourceRef, ...]


@dataclass(frozen=True)
class DraftResult:
    note: DraftWritten
    provenance: DraftProvenance
    confidence: str
    unknowns: tuple[str, ...]
    dropped: tuple[str, ...] = field(default=())   # JSON pointers of model output dropped
    #: The ambient draft's suggestions as the model wrote them (terms, not codes), pruned to the
    #: schema; ambient.py finds their codes and records them.
    suggestions: tuple[dict[str, Any], ...] = field(default=())


# ===================================================================== contract bodies (Pydantic)
class Closed(BaseModel):
    """A request body the contract closes: unknown fields are refused."""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Out(BaseModel):
    """A response body."""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


Decision = Literal["pending", "accepted", "edited", "rejected"]
Confidence = Literal["low", "medium", "high"]
SourceStatus = Literal["sourced", "no-source", "conflicting"]
FeatureName = Literal["ambient-documentation", "chart-summary", "medication-assistance",
                      "order-suggestion", "history-search", "assistant"]
RoleCode = Annotated[str, StringConstraints(max_length=4, pattern=r"^[A-Z]{2,4}$")]


class NoteDraftCreate(Closed):
    transcription_id: UUID | None = None
    encounter_id: UUID | None = None
    dictation: Annotated[str, StringConstraints(min_length=1, max_length=20000)] | None = None
    template_id: UUID
    #: "Prepare today's note" (D127, #519): the patient's chart as context only.
    include_chart_history: bool = False
    #: ``ambient``: the text is the visit's conversation, listened to after the patient agreed
    #: (``recording_consent_id``, createRecordingConsent); it also suggests diagnoses,
    #: prescriptions, orders and a follow-up (#635 Stage 2, ambient.py).
    mode: Literal["dictation", "ambient"] = "dictation"
    recording_consent_id: UUID | None = None


class AiSuggestionDecision(Closed):
    decision: Literal["accepted", "edited", "rejected"]
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None


class ClinicianRef(Out):
    id: UUID
    display_name: str


class AiSourceLink(Out):
    resource_type: str
    resource_id: UUID
    segment: int | None = None
    label: str | None = None
    excerpt: str | None = None


class AiGeneratedBy(Out):
    model_name: str
    model_version: str | None = None
    prompt_code: str | None = None
    prompt_version: int | None = None
    pipeline_version: str


class AiSuggestion(Out):
    id: UUID
    feature: str
    target_type: Literal["note-section", "chart-summary"]
    target_id: UUID
    note_id: UUID | None = None
    patient_id: UUID
    encounter_id: UUID | None = None
    confidence: Confidence
    rationale: str
    suggested_text: str | None = None
    source_status: SourceStatus | None = None
    sources: list[AiSourceLink] | None = None
    unknowns: list[str] = Field(default_factory=list)
    decision: Decision
    decided_at: datetime | None = None
    decided_by: ClinicianRef | None = None
    rejection_reason: str | None = None
    generated_by: AiGeneratedBy
    created_at: datetime


class TranscriptSegment(Out):
    sequence: int
    start_ms: int
    end_ms: int
    speaker: Literal["clinician", "patient", "other", "unknown"]
    text: str
    confidence: Confidence | None = None


class Transcription(Out):
    id: UUID
    audio_recording_id: UUID
    encounter_id: UUID
    patient_id: UUID
    language: str
    segments: list[TranscriptSegment]
    generated_by: AiGeneratedBy
    created_at: datetime


class AiFeatureSetting(Out):
    feature: str
    enabled: bool
    reason: str | None = None
    updated_at: datetime | None = None
    roles: list[str] | None = None      # only for a feature set per role (D125, D128)


class AiSettings(Out):
    clinic_enabled: bool
    features: list[AiFeatureSetting]


class AiFeatureSettingUpdate(Closed):
    feature: FeatureName
    enabled: bool
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None
    roles: Annotated[list[RoleCode], Field(min_length=1, max_length=12)] | None = None


class AiSettingsUpdate(Closed):
    clinic_enabled: bool
    features: Annotated[list[AiFeatureSettingUpdate], Field(max_length=20)] | None = None


# ---------------------------------------------------------------------- chart summary (AI-02)
Topic = Literal["encounters", "diagnoses", "medications", "allergies", "results",
                "outstanding-issues"]


class ChartSummaryCreate(Closed):
    patient_id: UUID
    encounter_id: UUID | None = None


class ChartSummaryStatement(Out):
    sequence: int
    text: str
    confidence: Confidence
    source_status: SourceStatus
    sources: list[AiSourceLink]


class ChartSummarySection(Out):
    topic: Topic
    statements: list[ChartSummaryStatement]


class ChartSummaryGap(Out):
    topic: Topic
    description: str


class ChartSummary(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    sections: list[ChartSummarySection]
    missing: list[ChartSummaryGap]
    suggestion: AiSuggestion
    created_at: datetime


# ------------------------------------------------------------------- chart questions (#306)
PageType = Literal["consultation", "prescribing", "check-out", "chart", "front-desk"]


#: The Clinical Copilot's questions (D127; contract ChartQuestionIntent).
ChartQuestionIntent = Literal["free-text", "history-summary", "lab-trend", "medication-concerns",
                              "care-gaps", "investigations", "follow-up-plan"]
LabCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,7}-[0-9]$", max_length=10)]


class ChartQuestionCreate(Closed):
    question: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    page_type: PageType
    patient_id: UUID
    encounter_id: UUID | None = None
    intent: ChartQuestionIntent = "free-text"
    lab_code: LabCode | None = None


class ChartAnswerStatement(Out):
    sequence: int
    text: str
    sources: list[AiSourceLink]
    rule_id: str | None = None


class LabTrendPoint(Out):
    observation_id: UUID
    effective_at: datetime
    value: str
    unit: str
    interpretation: str | None = None
    reference_range: str | None = None
    report_id: UUID | None = None


class LabTrend(Out):
    """The series the Copilot's chart draws: read from the observations, never from the model."""
    lab_code: str
    display: str
    points: list[LabTrendPoint]


class SuggestedAction(Out):
    """ai.yaml SuggestedAction: a draft the clinician may confirm (D127); nothing is created
    until they send it through the action's own endpoint."""
    sequence: int
    kind: str
    text: str
    rule_id: str | None = None
    orderable_test_id: UUID | None = None
    referral_specialty: str | None = None
    follow_up_weeks: int | None = None
    can_create_draft: bool
    sources: list[AiSourceLink]


class ChartAnswer(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    page_type: PageType
    question: str
    statements: list[ChartAnswerStatement]
    insufficient_evidence: bool
    intent: str | None = None
    lab_trend: LabTrend | None = None
    suggested_actions: list[SuggestedAction] | None = None
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class AssistantQuestionCreate(Closed):
    """ai.yaml AssistantQuestionCreate (D128). The question is never logged."""
    question: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    intent: Annotated[str, StringConstraints(max_length=32)] | None = None
    patient_id: UUID | None = None
    encounter_id: UUID | None = None
    lab_code: Annotated[str, StringConstraints(max_length=10,
                                               pattern=r"^[0-9]{1,7}-[0-9]$")] | None = None
    date_from: Date | None = None
    date_to: Date | None = None


class AssistantAnswer(Out):
    """ai.yaml AssistantAnswer: typed blocks, already in the contract's field names."""
    id: UUID
    mode: Literal["dashboard", "patient"]
    intent: str
    patient_id: UUID | None = None
    encounter_id: UUID | None = None
    question: str
    blocks: list[dict[str, Any]]
    unavailable: list[str]
    insufficient_evidence: bool
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class SuggestedQuestion(Out):
    question: str
    intent: str


class SuggestedQuestionList(Out):
    page_type: PageType
    questions: list[str]
    suggestions: list[SuggestedQuestion] = []


# ----------------------------------------------------------- morning brief, differential (D116)
class MorningBriefCreate(Closed):
    date: Date


MorningBriefChartStatus = Literal["summarized", "nothing-recorded", "restricted"]


class MorningBriefItem(Out):
    appointment_id: UUID
    patient_id: UUID
    start_at: datetime
    chart_status: MorningBriefChartStatus
    statements: list[ChartAnswerStatement]


class MorningBrief(Out):
    id: UUID
    date: Date
    appointments: list[MorningBriefItem]
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


# ---------------------------------------------------- history-search translation (D125)
UnmappedKind = Literal["condition", "medication", "lab", "other"]


class HistorySearchTranslationCreate(Closed):
    """What the clinician typed; used for one translation only, never logged or stored."""
    text: Annotated[str, StringConstraints(min_length=3, max_length=300)]


class HistorySearchUnmapped(Out):
    term: str
    kind: UnmappedKind


class HistorySearchCorrection(Out):
    """A term read differently from how it was typed; its criterion is in the filter."""
    term: str
    understood_as: str
    kind: str
    code: str


class HistorySearchSuggestion(Out):
    """A near miss for the clinician to confirm ("Did you mean HbA1c?"); its criterion (the
    contract's HistorySearchCondition, Medication or Lab, camelCase) is not in the filter."""
    term: str
    did_you_mean: str
    kind: str
    condition: dict[str, Any] | None = None
    medication: dict[str, Any] | None = None
    lab: dict[str, Any] | None = None


class HistorySearchTranslation(Out):
    id: UUID
    #: The contract's HistorySearchFilter, already in its camelCase shape (every code from our
    #: code tables; history_translation.map_terms).
    filter: dict[str, Any]
    unmapped: list[HistorySearchUnmapped]
    corrections: list[HistorySearchCorrection] = []
    suggestions: list[HistorySearchSuggestion] = []
    #: Two or three questions that work, when part of the text couldn't be searched (#635 0.1).
    suggested_questions: list[str] = []
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class DifferentialCreate(Closed):
    encounter_id: UUID


class DifferentialCandidate(Out):
    sequence: int
    condition: str
    rationale: str
    confidence: Literal["low", "medium"]
    sources: list[AiSourceLink]


class Differential(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    candidates: list[DifferentialCandidate]
    insufficient_evidence: bool
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class VisitSummaryCreate(Closed):
    encounter_id: UUID


class VisitSummaryDecision(Closed):
    decision: Literal["accepted", "edited", "rejected"]
    note_id: UUID | None = None
    text: Annotated[str, StringConstraints(min_length=1, max_length=4000)] | None = None
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None


class VisitSummary(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    statements: list[ChartAnswerStatement]
    insufficient_evidence: bool
    decision: Literal["pending", "accepted", "edited", "rejected"] = "pending"
    decided_at: datetime | None = None
    decided_by: ClinicianRef | None = None
    rejection_reason: str | None = None
    edited_text: str | None = None
    note_id: UUID | None = None
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class FlowsheetSummaryCreate(Closed):
    encounter_id: UUID


class FlowsheetSummaryReading(Out):
    entry_id: UUID
    total: int
    effective_at: datetime
    verification: Literal["verified"]  # a pending score is never used


class FlowsheetSummaryStatement(Out):
    text: str
    readings: list[FlowsheetSummaryReading]


class FlowsheetSummary(Out):
    """The AI trend summary of the stroke flowsheet (#635 W8), with the label screens show."""
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    statements: list[FlowsheetSummaryStatement]
    insufficient_evidence: bool
    latest_verified_at: datetime | None = None
    ai_generated: Literal[True] = True
    label: Literal["AI summary — research use only"] = "AI summary — research use only"
    generated_by: AiGeneratedBy
    created_at: datetime


class CodingSuggestionCreate(Closed):
    encounter_id: UUID


class SuggestedCode(Out):
    id: UUID
    sequence: int
    system: Literal["http://hl7.org/fhir/sid/icd-10-cm"] = "http://hl7.org/fhir/sid/icd-10-cm"
    code: str
    display: str
    rationale: str
    confidence: Literal["low", "medium"]
    sources: list[AiSourceLink]
    decision: Literal["pending", "accepted", "rejected"]
    decided_at: datetime | None = None
    decided_by: ClinicianRef | None = None
    rejection_reason: str | None = None
    diagnosis_id: UUID | None = None


class CodingSuggestion(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    codes: list[SuggestedCode]
    insufficient_evidence: bool
    ai_generated: Literal[True] = True
    generated_by: AiGeneratedBy
    created_at: datetime


class SuggestedCodeDecision(Closed):
    decision: Literal["accepted", "rejected"]
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None


# ------------------------------------------------------------------ ambient drafting (#635 Stage 2)
#: ``ai_suggestion.target_resource_type`` of one ambient suggestion; ``target_id`` is the draft
#: that accepting it created.
AMBIENT_SUGGESTION = "ambient-suggestion"
AmbientKind = Literal["diagnosis", "prescription", "order", "follow-up"]
AmbientRecordType = Literal["diagnosis", "prescription", "order", "follow-up-request"]
FollowUpUnit = Literal["day", "week", "month"]


class RecordingConsentCreate(Closed):
    encounter_id: UUID
    patient_agreed: Literal[True]


class RecordingConsent(Out):
    id: UUID
    encounter_id: UUID
    patient_id: UUID
    agreed_at: datetime
    recorded_by: ClinicianRef
    withdrawn_at: datetime | None = None


class AiProposalCode(Out):
    system: str
    code: str
    display: str


class ProposalInterval(Out):
    value: int
    unit: FollowUpUnit


class AiProposal(Out):
    code: AiProposalCode | None = None
    dosage_text: str | None = None
    order_kind: Literal["lab", "imaging", "referral"] | None = None
    interval: ProposalInterval | None = None


class AmbientCreatedRecord(Out):
    type: AmbientRecordType
    id: UUID


class AmbientSuggestion(Out):
    id: UUID
    encounter_id: UUID
    patient_id: UUID
    note_id: UUID | None = None
    kind: AmbientKind
    proposal: AiProposal
    confidence: str
    rationale: str
    decision: str
    decided_at: datetime | None = None
    decided_by: ClinicianRef | None = None
    rejection_reason: str | None = None
    created_record: AmbientCreatedRecord | None = None
    generated_by: AiGeneratedBy
    created_at: datetime


class AmbientSuggestionList(Out):
    items: list[AmbientSuggestion]
    next_cursor: str | None = None


class AmbientSuggestionDecision(Closed):
    decision: Literal["accepted", "rejected"]
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None


#: The model's ambient suggestions, as terms: the server finds every code in our own code tables
#: (ambient.py), never one the model writes (D125's rule, D127 rule 2).
AMBIENT_SUGGESTIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "maxItems": 12,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "term", "rationale"],
        "properties": {
            "kind": {"type": "string", "enum": ["diagnosis", "prescription", "order",
                                                "follow-up"]},
            "term": {"type": "string", "minLength": 1, "maxLength": 200},
            "dosageText": {"type": "string", "maxLength": 500},
            "orderKind": {"type": "string", "enum": ["lab", "imaging"]},
            "intervalValue": {"type": "integer", "minimum": 1, "maximum": 365},
            "intervalUnit": {"type": "string", "enum": ["day", "week", "month"]},
            "confidence": {"type": "string", "enum": ["low", "medium"]},
            "rationale": {"type": "string", "minLength": 1, "maxLength": 1000},
        },
    },
}
#: The ambient draft: the note draft's sections and unknowns, plus the suggestions.
AMBIENT_DRAFT_SCHEMA: dict[str, Any] = {
    **{k: v for k, v in NOTE_DRAFT_SCHEMA.items() if k not in ("$id", "title", "description")},
    "$id": "shri-health:ai:ambient-draft/1",
    "title": "Ambient note draft (model output)",
    "properties": {**NOTE_DRAFT_SCHEMA["properties"],
                   "suggestions": AMBIENT_SUGGESTIONS_SCHEMA},
}
