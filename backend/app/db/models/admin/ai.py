"""AI gateway records, reviewable suggestions, audio / transcripts and RAG knowledge (FRS §3.4).

Every AI output is labelled, carries a confidence band, a rationale and evidence links, and
every accept / edit / reject is recorded once with reviewer and time (DB trigger)."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.core.permissions import ROLE_PERMISSIONS
from app.db.base import (
    AdminMixin,
    Base,
    OptionalTenantMixin,
    TimestampMixin,
    UUIDPKMixin,
    enum_type,
)
from app.db.models.enums import (
    AIConfidence,
    AIDecision,
    AIFeature,
    AIRequestStatus,
    AudioMode,
    AudioStatus,
    ImagingAnalysisKind,
    ImagingAnalysisStatus,
    KnowledgeApprovalStatus,
)

EMBEDDING_DIM = 1024   # Qwen3-Embedding-0.6B
RESOURCE_TYPE = "resource_type ~ '^[A-Z][A-Za-z]{2,63}$'"


#: The staff role codes a feature can be switched on for: exactly core's (ROLE_PERMISSIONS).
#: A new role code needs a migration that rewrites ck_ai_feature_setting_roles_codes (0035).
STAFF_ROLE_CODES = tuple(sorted(ROLE_PERMISSIONS))


class AIFeatureSetting(Base, AdminMixin):
    """Feature-level kill switch (the tenant-level switch is tenant.ai_enabled). ``roles`` is the
    contract's AiFeatureSetting.roles (D125, migration 0035): the staff roles the feature is on
    for; empty means not set per role (the API applies the feature's default)."""
    __tablename__ = "ai_feature_setting"
    __table_args__ = (UniqueConstraint("tenant_id", "feature"),
                      CheckConstraint("is_enabled OR reason IS NOT NULL",
                                      name="disabled_has_reason"),
                      CheckConstraint("roles <@ ARRAY[" + ", ".join(
                          f"'{c}'" for c in STAFF_ROLE_CODES) + "]::varchar[]",
                                      name="roles_codes"))

    feature: Mapped[AIFeature] = mapped_column(enum_type(AIFeature), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String(500))
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(10)), nullable=False, default=list,
                                             server_default=text("'{}'"))


class PromptTemplate(Base, UUIDPKMixin, OptionalTenantMixin, TimestampMixin):
    """Versioned prompts (mirrors the MLflow registry); one active version per code."""
    __tablename__ = "prompt_template"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", "version", postgresql_nulls_not_distinct=True),
        Index("uq_prompt_template_one_active", "tenant_id", "code", unique=True,
              postgresql_where=text("is_active"), postgresql_nulls_not_distinct=True),
        CheckConstraint("version >= 1", name="version"),
    )

    code: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    feature: Mapped[AIFeature] = mapped_column(enum_type(AIFeature), nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)   # JSON Schema doc
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


#: An imaging analysis's findings, one set per kind (the contract's ImagingAnalysisFindings):
#: bleed_volume_ml (bleed); core_volume_ml and at_risk_volume_ml (perfusion); lesion_volume_ml
#: (ischemic, D137); nodule_count and nodules (lung, D144). Each kind has its own and none of
#: the others' (migration 0060 added ischemic and lung).
FINDINGS = ("bleed_volume_ml, core_volume_ml, at_risk_volume_ml, lesion_volume_ml, "
            "nodule_count, nodules")
FINDINGS_BY_KIND = (
    "CASE kind WHEN 'bleed' THEN bleed_volume_ml IS NOT NULL AND num_nonnulls(core_volume_ml, "
    "at_risk_volume_ml, lesion_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'perfusion' THEN core_volume_ml IS NOT NULL AND at_risk_volume_ml IS NOT NULL "
    "AND num_nonnulls(bleed_volume_ml, lesion_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'ischemic' THEN lesion_volume_ml IS NOT NULL AND num_nonnulls(bleed_volume_ml, "
    "core_volume_ml, at_risk_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'lung' THEN nodule_count IS NOT NULL AND nodules IS NOT NULL "
    "AND num_nonnulls(bleed_volume_ml, core_volume_ml, at_risk_volume_ml, lesion_volume_ml) = 0 "
    "ELSE false END")


def lung_and_ischemic_checks() -> tuple[CheckConstraint, ...]:
    """The lesion volume's and the nodule count's ranges, and the nodules' shape (the contract's
    LungNodule; public.shri_lung_nodules_valid, migration 0060): a JSON array of at most 20
    objects, exactly min(count, 20) of them (empty at 0), numbered 1, 2, ... in order (1 the
    largest), each with exactly number (integer 1..20), diameterMm (0..500) and volumeMl
    (0..5000). A new set per table: a constraint belongs to one table."""
    return (
        CheckConstraint("lesion_volume_ml BETWEEN 0 AND 5000", name="lesion_volume"),
        CheckConstraint("nodule_count BETWEEN 0 AND 200", name="nodule_count"),
        CheckConstraint("nodules IS NULL OR public.shri_lung_nodules_valid(nodules, "
                        "nodule_count)", name="nodules_valid"),
    )


class ImagingAnalysis(Base, AdminMixin):
    """An imaging analysis of one study (D133 head CT, D137 brain MRI, D144 chest CT): research
    use only, never written to the chart. Queued by the API, run in the separate imaging
    container, which records the result: the model's provenance, its runtime, the findings for
    its kind and the overlay's DICOM series, or why it failed. ``precomputed`` marks a demo
    result computed ahead of time; a ``lung`` analysis is always one (D144: no live run). The
    clinician acknowledges the research-use notice once, on a result."""
    __tablename__ = "imaging_analysis"
    __table_args__ = (
        CheckConstraint(
            "(status = 'succeeded') = (model_name IS NOT NULL AND model_version IS NOT NULL "
            "AND model_license IS NOT NULL)", name="succeeded_has_model"),
        CheckConstraint("(status IN ('succeeded', 'failed')) = (completed_at IS NOT NULL)",
                        name="completed_when_final"),
        CheckConstraint("(status = 'failed') = (failure_reason IS NOT NULL)",
                        name="failed_has_reason"),
        CheckConstraint(
            "CASE WHEN status <> 'succeeded' THEN num_nonnulls(" + FINDINGS
            + ", overlay_series_uid) = 0 ELSE " + FINDINGS_BY_KIND + " END",
            name="findings_by_kind"),
        CheckConstraint("bleed_volume_ml BETWEEN 0 AND 5000 AND core_volume_ml BETWEEN 0 AND 5000 "
                        "AND at_risk_volume_ml BETWEEN 0 AND 5000", name="volumes"),
        *lung_and_ischemic_checks(),
        CheckConstraint("kind <> 'lung' OR precomputed", name="lung_precomputed"),
        CheckConstraint("runtime_seconds BETWEEN 0 AND 86400", name="runtime"),
        CheckConstraint("(acknowledged_at IS NULL) = (acknowledged_by_user_id IS NULL)",
                        name="acknowledged_with_who"),
        CheckConstraint("acknowledged_at IS NULL OR status = 'succeeded'",
                        name="acknowledged_result_only"),
        CheckConstraint("failure_reason IS NULL OR btrim(failure_reason) <> ''",
                        name="failure_reason_given"),
        Index("ix_imaging_analysis_study", "tenant_id", "imaging_study_id", "created_at"),
    )

    imaging_study_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinical.imaging_study.id"), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"),
                                                  nullable=False)
    kind: Mapped[str] = mapped_column(enum_type(ImagingAnalysisKind), nullable=False)
    status: Mapped[str] = mapped_column(enum_type(ImagingAnalysisStatus), nullable=False,
                                        default=ImagingAnalysisStatus.QUEUED.value,
                                        server_default=ImagingAnalysisStatus.QUEUED.value)
    precomputed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                              server_default=text("false"))
    #: The contract's requestedBy; requestedAt is created_at.
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.app_user.id"),
                                                            nullable=False)
    #: The 202's operation (Vimal's list on #85, 7733147568). A plain reference with no foreign
    #: key: finished operations are purged after 7 days, and the analysis outlives them.
    operation_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    completed_at: Mapped[datetime | None]
    model_name: Mapped[str | None] = mapped_column(String(120))
    model_version: Mapped[str | None] = mapped_column(String(40))
    model_license: Mapped[str | None] = mapped_column(String(60))      # SPDX
    runtime_seconds: Mapped[int | None] = mapped_column(Integer)
    bleed_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    core_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    at_risk_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    #: The contract's lesionVolumeMl (ischemic, D137), noduleCount and nodules (lung, D144).
    lesion_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    nodule_count: Mapped[int | None] = mapped_column(Integer)
    nodules: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    overlay_series_uid: Mapped[str | None] = mapped_column(String(64))
    #: Plain words, never patient data.
    failure_reason: Mapped[str | None] = mapped_column(String(200))
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.app_user.id"))


class ImagingAnalysisPrecomputed(Base, AdminMixin):
    """An imaging result computed ahead of time for one study and kind (D133: a case over 10
    minutes on the demo host; every lung result, D144), loaded by the seed. Pressing "Run" then
    makes an ordinary `imaging_analysis` from it, marked `precomputed`. Read-only for the API."""
    __tablename__ = "imaging_analysis_precomputed"
    __table_args__ = (
        UniqueConstraint("tenant_id", "imaging_study_id", "kind"),
        CheckConstraint(FINDINGS_BY_KIND, name="findings_by_kind"),
        CheckConstraint("bleed_volume_ml BETWEEN 0 AND 5000 AND core_volume_ml BETWEEN 0 AND 5000 "
                        "AND at_risk_volume_ml BETWEEN 0 AND 5000", name="volumes"),
        *lung_and_ischemic_checks(),
        CheckConstraint("runtime_seconds BETWEEN 0 AND 86400", name="runtime"),
    )

    imaging_study_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinical.imaging_study.id"), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"),
                                                  nullable=False)
    kind: Mapped[str] = mapped_column(enum_type(ImagingAnalysisKind), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    model_version: Mapped[str] = mapped_column(String(40), nullable=False)
    model_license: Mapped[str] = mapped_column(String(60), nullable=False)      # SPDX
    runtime_seconds: Mapped[int | None] = mapped_column(Integer)
    bleed_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    core_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    at_risk_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    #: The contract's lesionVolumeMl (ischemic, D137), noduleCount and nodules (lung, D144).
    lesion_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    nodule_count: Mapped[int | None] = mapped_column(Integer)
    nodules: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    overlay_series_uid: Mapped[str | None] = mapped_column(String(64))


class AIRequest(Base, AdminMixin):
    """One gateway call. Stores hashes and record references, never raw PHI payloads."""
    __tablename__ = "ai_request"
    __table_args__ = (
        Index("ix_ai_request_feature_time", "tenant_id", "feature", "created_at"),
        CheckConstraint("status <> 'failed' OR error_message IS NOT NULL", name="failed_reason"),
        CheckConstraint("input_sha256 IS NULL OR input_sha256 ~ '^[0-9a-f]{64}$'",
                        name="sha256_format"),
    )

    feature: Mapped[AIFeature] = mapped_column(enum_type(AIFeature), nullable=False)
    status: Mapped[AIRequestStatus] = mapped_column(enum_type(AIRequestStatus), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.patient.id"),
                                                         index=True)
    encounter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.encounter.id"))
    pipeline_version: Mapped[str] = mapped_column(String(40), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(120))
    model_version: Mapped[str | None] = mapped_column(String(80))
    prompt_template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.prompt_template.id"))
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(String(1000))
    correlation_id: Mapped[str | None] = mapped_column(String(64), index=True)


class AIRequestInputRef(Base, AdminMixin):
    """Which chart records (resource + version) were sent to the model."""
    __tablename__ = "ai_request_input_ref"
    __table_args__ = (UniqueConstraint("ai_request_id", "resource_type", "resource_id"),
                      CheckConstraint(RESOURCE_TYPE, name="resource_type_format"))

    ai_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.ai_request.id",
                                                                ondelete="CASCADE"),
                                                     nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    resource_version_id: Mapped[int | None] = mapped_column(Integer)


class AIRequestRetrievedChunk(Base, AdminMixin):
    __tablename__ = "ai_request_retrieved_chunk"
    __table_args__ = (UniqueConstraint("ai_request_id", "rank"),)

    ai_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.ai_request.id",
                                                                ondelete="CASCADE"),
                                                     nullable=False)
    knowledge_chunk_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.knowledge_chunk.id"),
                                                          nullable=False)
    rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    score: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))


class AISuggestion(Base, AdminMixin):
    """A reviewable AI output (note draft, summary, code, order, alert, extraction).
    ``content`` is the model's structured output document (validated against the prompt's
    output schema); it is immutable, and the review decision is recorded once."""
    __tablename__ = "ai_suggestion"
    __table_args__ = (
        Index("ix_ai_suggestion_pending", "tenant_id", "decision", "feature"),
        Index("ix_ai_suggestion_target", "target_resource_type", "target_id"),
        CheckConstraint("decision = 'pending' OR decided_at IS NOT NULL",
                        name="decision_recorded"),
        CheckConstraint("decision NOT IN ('accepted', 'edited', 'rejected') "
                        "OR decided_by_user_id IS NOT NULL", name="decision_has_reviewer"),
        CheckConstraint("decision <> 'edited' OR edited_content IS NOT NULL",
                        name="edit_has_content"),
        CheckConstraint("decision <> 'rejected' OR rejection_reason IS NOT NULL",
                        name="rejection_has_reason"),
        CheckConstraint("jsonb_typeof(content) = 'object'", name="content_is_object"),
    )

    ai_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.ai_request.id"),
                                                     nullable=False)
    feature: Mapped[AIFeature] = mapped_column(enum_type(AIFeature), nullable=False)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.patient.id"),
                                                         index=True)
    encounter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.encounter.id"))
    target_resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[uuid.UUID | None]
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[AIConfidence] = mapped_column(enum_type(AIConfidence), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[AIDecision] = mapped_column(enum_type(AIDecision), nullable=False,
                                                 default=AIDecision.PENDING.value,
                                                 server_default=AIDecision.PENDING.value)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    decided_at: Mapped[datetime | None]
    edited_content: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    rejection_reason: Mapped[str | None] = mapped_column(String(500))


class AISuggestionEvidence(Base, AdminMixin):
    """Links from a suggestion to the chart records that support it (§3.4 rationale)."""
    __tablename__ = "ai_suggestion_evidence"
    __table_args__ = (UniqueConstraint("ai_suggestion_id", "sequence"),
                      CheckConstraint(RESOURCE_TYPE, name="resource_type_format"))

    ai_suggestion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.ai_suggestion.id", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    excerpt: Mapped[str | None] = mapped_column(String(1000))


class AISuggestionUnknown(Base, AdminMixin):
    """Facts the model could not determine; kept unknown, never invented (§3.4)."""
    __tablename__ = "ai_suggestion_unknown"

    ai_suggestion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.ai_suggestion.id", ondelete="CASCADE"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(500), nullable=False)


class AudioRecording(Base, AdminMixin):
    """AI-01 audio (ambient, dictation or uploaded). The composite FK on (consent, kind)
    means it can only reference an *ambient-recording* consent of the same patient."""
    __tablename__ = "audio_recording"
    __table_args__ = (
        ForeignKeyConstraint(["consent_id", "consent_kind"], ["clinical.consent.id",
                                                              "clinical.consent.ext_kind"],
                             name="fk_audio_recording_consent_kind"),
        CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="duration"),
        CheckConstraint("(status = 'purged') = (purged_at IS NOT NULL)", name="purged_at"),
    )

    encounter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.encounter.id"),
                                                    nullable=False,
                                                    index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"), nullable=False)
    consent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.consent.id"), nullable=False)
    consent_kind: Mapped[str] = mapped_column(String(40),
                                              Computed("'ambient-recording'", persisted=True))
    mode: Mapped[AudioMode] = mapped_column(enum_type(AudioMode), nullable=False)
    binary_object_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.binary_object.id"))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[AudioStatus] = mapped_column(enum_type(AudioStatus), nullable=False,
                                                default=AudioStatus.UPLOADED.value)
    retention_until: Mapped[date | None]
    purged_at: Mapped[datetime | None]


class Transcript(Base, AdminMixin):
    """Original transcript, preserved; clinician edits live in the note (Composition)."""
    __tablename__ = "transcript"

    audio_recording_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.audio_recording.id"),
                                                          nullable=False, unique=True)
    encounter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.encounter.id"),
                                                    nullable=False)
    ai_request_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.ai_request.id"))
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en-US")
    binary_object_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.binary_object.id"),
                                                        nullable=False)
    segment_count: Mapped[int | None] = mapped_column(Integer)
    asr_model: Mapped[str | None] = mapped_column(String(80))
    retention_until: Mapped[date | None]
    purged_at: Mapped[datetime | None]


class KnowledgeSource(Base, UUIDPKMixin, OptionalTenantMixin, TimestampMixin):
    """Approved RAG content with governance. tenant_id NULL = shared guideline."""
    __tablename__ = "knowledge_source"
    __table_args__ = (
        CheckConstraint("approval_status <> 'approved' OR "
                        "(approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL)",
                        name="approved_has_approver"),
    )

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)  # guideline, protocol
    publisher: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    binary_object_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.binary_object.id"))
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    approval_status: Mapped[KnowledgeApprovalStatus] = mapped_column(
        enum_type(KnowledgeApprovalStatus), nullable=False,
        default=KnowledgeApprovalStatus.DRAFT.value)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    approved_at: Mapped[datetime | None]
    effective_date: Mapped[date | None]
    withdrawn_at: Mapped[datetime | None]
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(
        "admin.knowledge_source.id"))
    last_indexed_at: Mapped[datetime | None]


class KnowledgeSourceRole(Base, OptionalTenantMixin):
    """Roles allowed to retrieve a source (none listed = all clinical roles)."""
    __tablename__ = "knowledge_source_role"

    knowledge_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.knowledge_source.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.role.id", ondelete="CASCADE"),
                                               primary_key=True)


class KnowledgeChunk(Base, UUIDPKMixin, OptionalTenantMixin, TimestampMixin):
    """Hybrid retrieval: pgvector HNSW + PostgreSQL full-text (generated tsvector)."""
    __tablename__ = "knowledge_chunk"
    __table_args__ = (
        UniqueConstraint("knowledge_source_id", "chunk_index"),
        Index("ix_knowledge_chunk_embedding", "embedding", postgresql_using="hnsw",
              postgresql_with={"m": 16, "ef_construction": 64},
              postgresql_ops={"embedding": "vector_cosine_ops"}),
        Index("ix_knowledge_chunk_tsv", "content_tsv", postgresql_using="gin"),
    )

    knowledge_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.knowledge_source.id", ondelete="CASCADE"), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_tsv = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)",
                                                   persisted=True))
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(80))
    section_path: Mapped[str | None] = mapped_column(String(500))
    page_number: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
