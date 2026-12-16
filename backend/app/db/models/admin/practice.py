"""Scheduling configuration, visit flow, templates, favourites, CDS rules and the inbox."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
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
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    AdminMixin,
    Base,
    OptionalTenantMixin,
    TenantMixin,
    TimestampMixin,
    UUIDPKMixin,
    VersionedMixin,
    enum_type,
)
from app.db.models import systems
from app.db.models.enums import (
    ConsentKind,
    DaysOfWeek,
    DetectedIssueSeverity,
    FavoriteKind,
    OrderBatchStatus,
    OrderSetItemKind,
    RequestPriority,
    RuleSource,
    VisitFlowStep,
    WorkItemStatus,
    WorkItemType,
)


# =========================================================================== scheduling config
class AppointmentType(Base, AdminMixin, VersionedMixin):
    """Exposed in FHIR as Appointment.appointmentType (Shri appointment-type CodeSystem)."""
    __tablename__ = "appointment_type"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code"),
        CheckConstraint("default_duration_minutes BETWEEN 5 AND 480", name="duration"),
        CheckConstraint("color IS NULL OR color ~ '^#[0-9A-Fa-f]{6}$'", name="color_hex"),
        CheckConstraint("max_overbook >= 0", name="max_overbook"),
    )

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    default_duration_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False,
                                                          default=15)
    color: Mapped[str | None] = mapped_column(String(7))
    allow_overlap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                server_default=text("false"))
    max_overbook: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0,
                                              server_default=text("0"))
    requires_eligibility_check: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                                             default=True)
    is_telehealth: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_new_patient: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_note_template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.note_template.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ScheduleAvailabilityRule(Base, AdminMixin):
    """Weekly template for a FHIR Schedule; Slots are computed from rules + exceptions."""
    __tablename__ = "schedule_availability_rule"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        # A day ends at 23:59: drivers can't read `24:00:00` back (Vimal on #85, migration 0019).
        CheckConstraint("end_time < '24:00'", name="before_midnight"),
        CheckConstraint("slot_minutes BETWEEN 5 AND 240", name="slot_minutes"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="period"),
    )

    schedule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.schedule.id",
                                                              ondelete="CASCADE"),
                                                   nullable=False, index=True)
    day_of_week: Mapped[DaysOfWeek] = mapped_column(enum_type(DaysOfWeek), nullable=False)
    start_time: Mapped[time] = mapped_column(nullable=False)
    end_time: Mapped[time] = mapped_column(nullable=False)
    slot_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=15)
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.location.id"))
    effective_from: Mapped[date] = mapped_column(nullable=False)
    effective_to: Mapped[date | None]


class AvailabilityRuleAppointmentType(Base, TenantMixin):
    """Which appointment types a rule accepts (none listed = all)."""
    __tablename__ = "availability_rule_appointment_type"

    rule_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.schedule_availability_rule.id", ondelete="CASCADE"), primary_key=True)
    appointment_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.appointment_type.id", ondelete="CASCADE"), primary_key=True)


class ScheduleException(Base, AdminMixin):
    """Blocks (leave, meetings) or extra availability on a schedule."""
    __tablename__ = "schedule_exception"
    __table_args__ = (CheckConstraint("end_at > start_at", name="time_order"),)

    schedule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.schedule.id",
                                                              ondelete="CASCADE"),
                                                   nullable=False, index=True)
    start_at: Mapped[datetime] = mapped_column(nullable=False)
    end_at: Mapped[datetime] = mapped_column(nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String(200))


class VisitFlowEvent(Base, AdminMixin):
    """FR-SCH-02 status board: arrived -> checked in -> roomed -> with provider -> checked out.
    One row per step, insert-only (A42/issue #13: no UNIQUE(appointment_id, step) - a patient
    moved to a second room must be able to be 'roomed' again); the board reads the latest step
    per appointment from ``ix_visit_flow_event_appointment``."""
    __tablename__ = "visit_flow_event"
    __table_args__ = (
        Index("ix_visit_flow_event_appointment", "appointment_id", "created_at"),
        CheckConstraint("step <> 'roomed' OR location_id IS NOT NULL", name="roomed_has_room"),
    )

    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.appointment.id"),
                                                      nullable=False, index=True)
    step: Mapped[VisitFlowStep] = mapped_column(enum_type(VisitFlowStep), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.location.id"))


# =========================================================================== templates
class NoteTemplate(Base, AdminMixin, VersionedMixin):
    """FR-ENC-04 specialty note templates; sections in note_template_section."""
    __tablename__ = "note_template"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    code: Mapped[str] = mapped_column(String(60), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    specialty_code: Mapped[str | None] = mapped_column(String(10))    # NUCC taxonomy
    note_type_loinc: Mapped[str] = mapped_column(String(20), nullable=False, default="11506-3")
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class NoteTemplateSection(Base, AdminMixin):
    __tablename__ = "note_template_section"
    __table_args__ = (
        UniqueConstraint("template_id", "sequence"),
        UniqueConstraint("template_id", "section_code"),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.note_template.id", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    section_code: Mapped[str] = mapped_column(String(20), nullable=False)   # LOINC section
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    default_text: Mapped[str | None] = mapped_column(Text)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ConsentRequirement(Base, AdminMixin, VersionedMixin):
    """A consent the practice asks patients for, one row per kind and policy version (D59). A
    new version is a new row; the earlier one stays until it is retired (``is_active``
    false). Nothing is deleted. The kind is fixed once created (``shri_fixed_columns``).
    A patient's consent records the version they saw (``consent.ext_policy_version``)."""
    __tablename__ = "consent_requirement"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "policy_version"),
        CheckConstraint("length(trim(title)) >= 1", name="title_given"),
        CheckConstraint("length(trim(policy_version)) >= 1", name="policy_version_given"),
    )

    kind: Mapped[ConsentKind] = mapped_column(enum_type(ConsentKind), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    #: The front desk is prompted at check-in when it is missing.
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    #: The blank form or notice, for printing or e-signature.
    form_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.binary_object.id"))
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))


class SmartPhrase(Base, AdminMixin):
    """Reusable text phrases; owner_user_id NULL = practice-wide."""
    __tablename__ = "smart_phrase"
    __table_args__ = (
        UniqueConstraint("tenant_id", "owner_user_id", "abbreviation",
                         postgresql_nulls_not_distinct=True),
        CheckConstraint("abbreviation ~ '^[.]?[A-Za-z0-9_-]{2,40}$'", name="abbreviation_format"),
    )

    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id",
                                                                       ondelete="CASCADE"))
    abbreviation: Mapped[str] = mapped_column(String(41), nullable=False)
    expansion: Mapped[str] = mapped_column(Text, nullable=False)


class OrderSet(Base, AdminMixin):
    """A bundle of orders the clinician applies at a visit (D135, #640 W2): reference data with
    no patient, the clinic's own (``owner_user_id`` NULL) or one user's. Editing sets is P1, so
    for now they come from the seed (migration 0044)."""
    __tablename__ = "order_set"
    __table_args__ = (UniqueConstraint("tenant_id", "owner_user_id", "code",
                                       postgresql_nulls_not_distinct=True),)

    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id",
                                                                       ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    specialty: Mapped[str | None] = mapped_column(String(60))


class OrderSetItem(Base, AdminMixin):
    """One item of an order set (D135, #640 W2), by ``kind``: a laboratory or imaging test from
    the compendium, a referral to a specialty, or a nurse communication with its instruction.
    A coded order without a compendium test (``code_system``, ``code``) stays allowed for a
    laboratory or imaging item, as before migration 0044."""
    __tablename__ = "order_set_item"
    __table_args__ = (
        UniqueConstraint("order_set_id", "sequence"),
        CheckConstraint(
            "CASE kind WHEN 'referral' THEN referral_specialty IS NOT NULL "
            "AND num_nonnulls(compendium_test_id, code, instruction) = 0 "
            "WHEN 'nurse-communication' THEN instruction IS NOT NULL "
            "AND num_nonnulls(compendium_test_id, code, referral_specialty) = 0 "
            "ELSE num_nonnulls(compendium_test_id, code) = 1 "
            "AND num_nonnulls(referral_specialty, instruction) = 0 END",
            name="one_orderable"),
        CheckConstraint("(code IS NULL) = (code_system IS NULL)", name="coding_pair"),
        CheckConstraint("instruction IS NULL OR btrim(instruction) <> ''",
                        name="instruction_given"),
    )

    order_set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.order_set.id",
                                                               ondelete="CASCADE"),
                                                    nullable=False)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    compendium_test_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.compendium_test.id"))
    code_system: Mapped[str | None] = mapped_column(ForeignKey("admin.code_system.uri",
                                                               onupdate="CASCADE"))
    code: Mapped[str | None] = mapped_column(String(64))
    display: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(enum_type(OrderSetItemKind), nullable=False,
                                      default=OrderSetItemKind.LABORATORY.value,
                                      server_default=OrderSetItemKind.LABORATORY.value)
    #: The contract's ReferralSpecialty, for a referral item.
    referral_specialty: Mapped[str | None] = mapped_column(String(40))
    #: A nurse communication's text. Clinical words: never logged.
    instruction: Mapped[str | None] = mapped_column(String(1000))
    default_priority: Mapped[str] = mapped_column(enum_type(RequestPriority), nullable=False,
                                                  default=RequestPriority.ROUTINE.value,
                                                  server_default=RequestPriority.ROUTINE.value)
    default_reason: Mapped[str | None] = mapped_column(String(500))
    selected_by_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                                      server_default=text("true"))


class OrderBatch(Base, AdminMixin, VersionedMixin):
    """The drafts one application of an order set made (D135, #640 W2): applied all or none,
    signed all or none. ``draft`` until signed; ``entered-in-error`` withdraws it. The orders
    themselves are ServiceRequests, linked by ``order_batch_order``. ``version`` is the ETag
    that signing's ``If-Match`` checks (A41)."""
    __tablename__ = "order_batch"
    __table_args__ = (
        CheckConstraint("(status = 'signed') = (signed_at IS NOT NULL AND "
                        "signed_by_user_id IS NOT NULL)", name="signed_has_signer"),
        CheckConstraint("status <> 'entered-in-error' OR btrim(coalesce(status_reason, '')) "
                        "<> ''", name="entered_in_error_has_reason"),
        Index("ix_order_batch_patient", "patient_id", "created_at"),
    )

    order_set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.order_set.id"),
                                                    nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"),
                                                  nullable=False)
    encounter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.encounter.id"),
                                                    nullable=False)
    status: Mapped[str] = mapped_column(enum_type(OrderBatchStatus), nullable=False,
                                        default=OrderBatchStatus.DRAFT.value,
                                        server_default=OrderBatchStatus.DRAFT.value)
    signed_at: Mapped[datetime | None]
    signed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.app_user.id"))
    status_reason: Mapped[str | None] = mapped_column(String(500))


class OrderBatchOrder(Base, AdminMixin):
    """An order in a batch: one ServiceRequest belongs to at most one batch. Insert-only."""
    __tablename__ = "order_batch_order"
    __table_args__ = (UniqueConstraint("service_request_id"),)

    order_batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.order_batch.id"),
                                                      nullable=False, index=True)
    service_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinical.service_request.id"), nullable=False)
    order_set_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.order_set_item.id"), nullable=False)


class PrescriptionFavorite(Base, AdminMixin):
    """Saved prescription (drug + sig) for quick prescribing; owner NULL = practice-wide."""
    __tablename__ = "prescription_favorite"
    __table_args__ = (
        CheckConstraint("refills BETWEEN 0 AND 11", name="refills"),
        CheckConstraint("dispense_quantity IS NULL OR dispense_quantity > 0", name="quantity"),
        CheckConstraint("days_supply IS NULL OR days_supply BETWEEN 1 AND 365", name="days"),
    )

    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id",
                                                                       ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    rxnorm_code: Mapped[str] = mapped_column(String(20), nullable=False)
    medication_display: Mapped[str] = mapped_column(String(500), nullable=False)
    sig_text: Mapped[str] = mapped_column(String(1000), nullable=False)
    dispense_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    dispense_unit: Mapped[str | None] = mapped_column(String(40))
    days_supply: Mapped[int | None] = mapped_column(SmallInteger)
    refills: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class UserFavorite(Base, AdminMixin):
    """FR-ENC-04 per-provider favourites. Exactly the column matching ``kind`` is set."""
    __tablename__ = "user_favorite"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(note_template_id, diagnosis_code, compendium_test_id, order_set_id, "
            "prescription_favorite_id, smart_phrase_id) = 1", name="one_target"),
        CheckConstraint(
            "(kind = 'note-template' AND note_template_id IS NOT NULL) OR "
            "(kind = 'diagnosis' AND diagnosis_code IS NOT NULL) OR "
            "(kind = 'order' AND compendium_test_id IS NOT NULL) OR "
            "(kind = 'order-set' AND order_set_id IS NOT NULL) OR "
            "(kind = 'prescription' AND prescription_favorite_id IS NOT NULL) OR "
            "(kind = 'phrase' AND smart_phrase_id IS NOT NULL)", name="kind_matches_target"),
        CheckConstraint("(diagnosis_code IS NULL) = (diagnosis_system IS NULL)",
                        name="diagnosis_pair"),
        Index("ix_user_favorite_user_kind", "user_id", "kind", "sequence"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.app_user.id", ondelete="CASCADE"),
                                               nullable=False)
    kind: Mapped[FavoriteKind] = mapped_column(enum_type(FavoriteKind), nullable=False)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    note_template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.note_template.id", ondelete="CASCADE"))
    diagnosis_system: Mapped[str | None] = mapped_column(ForeignKey("admin.code_system.uri",
                                                                    onupdate="CASCADE"))
    diagnosis_code: Mapped[str | None] = mapped_column(String(64))
    diagnosis_display: Mapped[str | None] = mapped_column(String(500))
    compendium_test_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.compendium_test.id", ondelete="CASCADE"))
    order_set_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.order_set.id", ondelete="CASCADE"))
    prescription_favorite_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.prescription_favorite.id", ondelete="CASCADE"))
    smart_phrase_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.smart_phrase.id", ondelete="CASCADE"))


# =========================================================================== decision support
#: The platform's fixed prescription rules (D97, D99; migration 0013), tenant_id NULL, which the
#: safety check names by code: (code, name, alert_type, severity, requires_override_reason,
#: is_suppressible).
PLATFORM_CDS_RULES = [
    ("allergy", "Allergy to an ingredient of the drug", "allergy", "high", True, False),
    ("duplicate-medication", "Active medication with the same ingredient",
     "duplicate-medication", "moderate", False, False),
    # The stroke flowsheet's deterioration warnings (#635 W8, #670): the encounters service
    # decides when one holds (D99); an acknowledgement takes no reason.
    ("nihss-rise", "NIHSS rising from the visit's best", "neuro-deterioration", "high", False,
     False),
    ("gcs-fall", "GCS falling from the visit's best", "neuro-deterioration", "high", False,
     False),
]


class CdsRule(Base, UUIDPKMixin, OptionalTenantMixin, TimestampMixin):
    """Rule-based CDS catalogue (layer 1-2). tenant_id NULL = platform rule. High-severity
    rules can never be suppressed (FRS §3.4: override reason required instead)."""
    __tablename__ = "cds_rule"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", postgresql_nulls_not_distinct=True),
        UniqueConstraint("id", "is_suppressible"),   # target of user_alert_suppression FK
        CheckConstraint("NOT (is_suppressible AND default_severity = 'high')",
                        name="high_not_suppressible"),
    )

    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False)  # allergy, ddi, dose ...
    rule_source: Mapped[RuleSource] = mapped_column(enum_type(RuleSource), nullable=False,
                                                    default=RuleSource.DETERMINISTIC.value)
    default_severity: Mapped[DetectedIssueSeverity] = mapped_column(
        enum_type(DetectedIssueSeverity), nullable=False)
    requires_override_reason: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                                           default=False)
    is_suppressible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    knowledge_base_version: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

#: What satisfies a care-gap rule (admin.care_gap_rule.measure_kind, migration 0034):
#: ``lab``: a final, amended or corrected laboratory Observation with one of the codes, with a
#: value (no data-absent reason), not a result of a withdrawn report; ``exam``: such an
#: Observation of any category, or a completed Procedure; ``procedure``: a completed Procedure;
#: ``immunization``: a completed Immunization; ``vital-each-visit``: a final vital-signs
#: Observation at every finished visit in the last ``interval_months``.
CARE_GAP_MEASURE_KINDS = ("lab", "exam", "procedure", "immunization", "vital-each-visit")
#: Every platform rule starts here; a clinician's review is a later, reviewed migration.
CARE_GAP_REVIEW_STATUSES = ("to-be-reviewed-by-a-clinician", "reviewed-by-a-clinician")
#: A measure's codings are ``<system URI>|<code>`` tokens, matched against the record's code and
#: its extra codings.
CARE_GAP_CODE_TOKENS = r"^[^|\s]+\|[^|\s]+( [^|\s]+\|[^|\s]+)*$"
#: A rule's code is contract #493's ``ruleId``: lower-case letters, digits and hyphens, at most
#: 64 characters.
CARE_GAP_RULE_CODE = r"^[a-z0-9][a-z0-9-]{1,63}$"


def _tokens(system: str, *codes: str) -> tuple[str, ...]:
    return tuple(f"{system}|{c}" for c in codes)


@dataclass(frozen=True)
class CareGapRuleSeed:
    """One platform care-gap rule, in our own words, naming the public guideline it follows
    (never quoting it). ``interval_months`` None: once is enough."""
    code: str
    name: str
    description: str
    measure_kind: str
    measure_codes: tuple[str, ...]
    interval_months: int | None
    source_text: str
    source_citation: str
    icd10cm_prefixes: tuple[str, ...] = ()
    snomed_codes: tuple[str, ...] = ()
    min_age_years: int | None = None
    max_age_years: int | None = None
    alternative_measure_kind: str | None = None
    alternative_measure_codes: tuple[str, ...] = ()
    alternative_interval_months: int | None = None


#: Who published each source (source_text, at most 200 characters, contract #493), and the
#: pages themselves (source_citation, at most 300): public U.S. government pages, in our own
#: words, never quoted. The rules that follow them were checked against the pages by our own
#: team, not by a clinician; each says so.
_SELF_REVIEWED = "self-reviewed from public sources on 2026-12-01; not a clinician review"
_CDC = "U.S. Centers for Disease Control and Prevention (CDC)"
_NIDDK = "NIDDK (U.S. National Institutes of Health)"
_FDA = "U.S. Food and Drug Administration (FDA)"
_CDC_SCHEDULE = ("Your diabetes care schedule, CDC, May 2024, "
                 "https://www.cdc.gov/diabetes/treatment/your-diabetes-care-schedule.html")
_NIDDK_PREVENTING = ("Preventing diabetes problems, NIDDK, "
                     "https://www.niddk.nih.gov/health-information/diabetes/overview/"
                     "preventing-problems")
_NIDDK_KIDNEY = ("Diabetic kidney disease, NIDDK, "
                 "https://www.niddk.nih.gov/health-information/diabetes/overview/"
                 "preventing-problems/diabetic-kidney-disease")
_FDA_METFORMIN = ("Metformin hydrochloride tablets label, FDA, August 2024, openFDA set id "
                  "011de1a5-1ac0-4831-9e8d-26ec79ba2205")
_ACIP_NOTES = ("Recommended Adult Immunization Schedule, United States, 2025, notes "
               "(pneumococcal), https://www.cdc.gov/vaccines/hcp/imz-schedules/adult-notes.html")


def _source(*publishers: str) -> str:
    return "; ".join((*publishers, _SELF_REVIEWED))


def _cite(*pages: str) -> str:
    return "; ".join(pages)


_ACIP = ("CDC Advisory Committee on Immunization Practices (ACIP), adult immunization "
         "schedule")
_ACIP_2025 = "Recommended Adult Immunization Schedule, United States, 2025"
_USPSTF = "U.S. Preventive Services Task Force"
_USPSTF_COLORECTAL = ("Colorectal Cancer: Screening, Final Recommendation Statement, USPSTF, "
                      "May 2021, https://www.uspreventiveservicestaskforce.org/uspstf/"
                      "recommendation/colorectal-cancer-screening")
_T2D_ICD10CM = ("E11",)            # type 2 diabetes mellitus, every E11 code
_T2D_SNOMED = ("44054006",)        # Type 2 diabetes mellitus

#: The platform's care-gap rules (migration 0034), each `to-be-reviewed-by-a-clinician`. Codes
#: were checked against NLM's LOINC table, and SNOMED CT and CVX through tx.fhir.org (1 Dec 2026).
#: The diabetes rules and the pneumococcal age follow the CDC, NIDDK and FDA pages above (read
#: 1 Dec 2026); influenza and colorectal screening name the ACIP schedule and USPSTF.
PLATFORM_CARE_GAP_RULES = [
    CareGapRuleSeed(
        "diabetes-hba1c", "HbA1c for type 2 diabetes",
        "A patient with type 2 diabetes has an HbA1c result at least every 6 months.",
        "lab", _tokens(systems.LOINC, "4548-4", "17856-6"), 6,
        _source(_CDC), _cite(_CDC_SCHEDULE),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-urine-acr", "Urine albumin-to-creatinine ratio for type 2 diabetes",
        "A patient with type 2 diabetes has a urine albumin-to-creatinine ratio every year.",
        "lab", _tokens(systems.LOINC, "9318-7", "14959-1", "32294-1"), 12,
        _source(_CDC, _NIDDK), _cite(_CDC_SCHEDULE, _NIDDK_KIDNEY),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-kidney-function", "Kidney function (eGFR or creatinine) for type 2 diabetes",
        "A patient with type 2 diabetes has an eGFR or a serum creatinine every year.",
        "lab", _tokens(systems.LOINC, "33914-3", "48642-3", "62238-1", "98979-8", "2160-0"), 12,
        _source(_NIDDK, _FDA), _cite(_NIDDK_KIDNEY, _FDA_METFORMIN),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-eye-exam", "Eye (retinal) exam for type 2 diabetes",
        "A patient with type 2 diabetes has a dilated or retinal eye exam every year, recorded "
        "as a completed eye-exam procedure or a retina finding.",
        "exam", _tokens(systems.SNOMED, "36228007", "274798009", "410451008")
        + _tokens(systems.LOINC, "100223-7", "29105-4", "29106-2", "71490-7", "71491-5"), 12,
        _source(_CDC, _NIDDK), _cite(_CDC_SCHEDULE, _NIDDK_PREVENTING),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-foot-exam", "Foot exam for type 2 diabetes",
        "A patient with type 2 diabetes has a full foot exam every year, recorded as a "
        "completed foot-exam or monofilament procedure or a foot finding.",
        "exam", _tokens(systems.SNOMED, "401191002", "134388005")
        + _tokens(systems.LOINC, "11428-0", "11397-7"), 12,
        _source(_CDC), _cite(_CDC_SCHEDULE),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-lipids", "Lipid panel for type 2 diabetes",
        "A patient with type 2 diabetes has an LDL cholesterol result (from a lipid panel or "
        "alone) every year.",
        "lab", _tokens(systems.LOINC, "13457-7", "18262-6", "2089-1"), 12,
        _source(_CDC), _cite(_CDC_SCHEDULE),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "diabetes-blood-pressure", "Blood pressure at every visit for type 2 diabetes",
        "A patient with type 2 diabetes has a blood pressure taken at every finished visit; "
        "checked over the last 6 months (visits come every 3 to 6 months).",
        "vital-each-visit", _tokens(systems.LOINC, "85354-9"), 6,
        _source(_CDC), _cite(_CDC_SCHEDULE),
        icd10cm_prefixes=_T2D_ICD10CM, snomed_codes=_T2D_SNOMED),
    CareGapRuleSeed(
        "influenza-vaccine", "Influenza vaccine every year",
        "An adult has a seasonal influenza vaccine every 12 months (the schedule starts at 6 "
        "months of age; this rule covers adults only).",
        "immunization", _tokens(systems.CVX, "88", "111", "135", "140", "141", "149", "150",
                                "153", "155", "158", "161", "168", "171", "185", "186", "197",
                                "205", "320", "333"), 12,
        _ACIP, _ACIP_2025, min_age_years=18),
    CareGapRuleSeed(
        "pneumococcal-vaccine", "Pneumococcal vaccine at 50 or older",
        "An adult aged 50 or older has had a pneumococcal vaccine; any recorded dose counts "
        "(a simplification: one PCV20 or PCV21 dose completes the series, PCV15 needs a later "
        "PPSV23).",
        "immunization", _tokens(systems.CVX, "33", "109", "133", "152", "215", "216", "327"),
        None, _source(_ACIP), _cite(_ACIP_NOTES), min_age_years=50),
    CareGapRuleSeed(
        "colorectal-cancer-screening", "Colorectal cancer screening, ages 45 to 75",
        "An adult aged 45 to 75 is screened for colorectal cancer: a colonoscopy within 10 "
        "years, or a stool immunochemical test (FIT) within 1 year.",
        "procedure", _tokens(systems.SNOMED, "73761001"), 120,
        _USPSTF, _cite(_USPSTF_COLORECTAL),
        min_age_years=45, max_age_years=75, alternative_measure_kind="lab",
        alternative_measure_codes=_tokens(systems.LOINC, "29771-3", "57905-2", "56490-6"),
        alternative_interval_months=12),
]


class CareGapRule(Base, UUIDPKMixin, OptionalTenantMixin, TimestampMixin):
    """A care-gap rule (FRS §3.4 care gaps; migration 0034): who it applies to and what record
    closes it, for how long. tenant_id NULL is a platform rule: every clinic reads it, no role
    writes it (shri_app SELECT only). ``admin.care_gaps(patient, as_of)`` evaluates the active
    ones. Every rule is in our own words, naming the public guideline it follows."""
    __tablename__ = "care_gap_rule"
    __table_args__ = (
        UniqueConstraint("code"),
        CheckConstraint("cardinality(population_icd10cm_prefixes) + "
                        "cardinality(population_snomed_codes) > 0 "
                        "OR population_min_age_years IS NOT NULL", name="population"),
        CheckConstraint("population_min_age_years IS NULL OR population_max_age_years IS NULL "
                        "OR population_min_age_years <= population_max_age_years",
                        name="age_range"),
        CheckConstraint("measure_kind IN ("
                        + ", ".join(f"'{k}'" for k in CARE_GAP_MEASURE_KINDS) + ")",
                        name="measure_kind_codes"),
        CheckConstraint(f"array_to_string(measure_codes, ' ') ~ '{CARE_GAP_CODE_TOKENS}'",
                        name="measure_codes"),
        CheckConstraint("interval_months > 0 AND alternative_interval_months > 0",
                        name="intervals_positive"),
        CheckConstraint("measure_kind <> 'vital-each-visit' OR interval_months IS NOT NULL",
                        name="visit_window"),
        # An alternative (CRC: colonoscopy or FIT) is a whole second measure, or none.
        CheckConstraint(
            "(alternative_measure_kind IS NULL AND alternative_interval_months IS NULL "
            "AND cardinality(alternative_measure_codes) = 0) OR "
            "(alternative_measure_kind IN ('lab', 'exam', 'procedure', 'immunization') "
            f"AND array_to_string(alternative_measure_codes, ' ') ~ '{CARE_GAP_CODE_TOKENS}')",
            name="alternative"),
        CheckConstraint("population_sex IN ('female', 'male')", name="population_sex_codes"),
        CheckConstraint("review_status IN ("
                        + ", ".join(f"'{k}'" for k in CARE_GAP_REVIEW_STATUSES) + ")",
                        name="review_status_codes"),
        CheckConstraint("source_text ~ '[^[:space:]]' AND source_citation ~ '[^[:space:]]'",
                        name="source"),
        CheckConstraint(f"code ~ '{CARE_GAP_RULE_CODE}'", name="code_format"),
    )

    #: Contract #493's ``ruleId`` (CARE_GAP_RULE_CODE).
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    #: ICD-10-CM code prefixes (``E11`` covers ``E11.9``) or SNOMED CT codes of an active
    #: Condition (problem or diagnosis) that puts a patient in scope; and/or an age range on
    #: the day asked (inclusive) and an administrative sex.
    population_icd10cm_prefixes: Mapped[list[str]] = mapped_column(
        ARRAY(String(10)), nullable=False, default=list, server_default=text("'{}'"))
    population_snomed_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), nullable=False, default=list, server_default=text("'{}'"))
    population_min_age_years: Mapped[int | None] = mapped_column(SmallInteger)
    population_max_age_years: Mapped[int | None] = mapped_column(SmallInteger)
    population_sex: Mapped[str | None] = mapped_column(String(10))
    measure_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    measure_codes: Mapped[list[str]] = mapped_column(ARRAY(String(120)), nullable=False)
    #: NULL: once is enough. For ``vital-each-visit``, the window looked back over.
    interval_months: Mapped[int | None] = mapped_column(SmallInteger)
    alternative_measure_kind: Mapped[str | None] = mapped_column(String(30))
    alternative_measure_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(120)), nullable=False, default=list, server_default=text("'{}'"))
    alternative_interval_months: Mapped[int | None] = mapped_column(SmallInteger)
    #: Contract #493's ``GuidanceSource``: text at most 200 characters, citation at most 300.
    source_text: Mapped[str] = mapped_column(String(200), nullable=False)
    source_citation: Mapped[str] = mapped_column(String(300), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default=CARE_GAP_REVIEW_STATUSES[0],
        server_default=text(f"'{CARE_GAP_REVIEW_STATUSES[0]}'"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))



class UserAlertSuppression(Base, AdminMixin):
    """Per-user suppression of low-value alerts. The composite FK on (rule, true) makes it
    impossible to suppress a rule that is not suppressible."""
    __tablename__ = "user_alert_suppression"
    __table_args__ = (
        UniqueConstraint("user_id", "cds_rule_id"),
        ForeignKeyConstraint(["cds_rule_id", "rule_is_suppressible"],
                             ["admin.cds_rule.id", "admin.cds_rule.is_suppressible"],
                             name="fk_user_alert_suppression_rule_suppressible"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.app_user.id", ondelete="CASCADE"),
                                               nullable=False)
    cds_rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.cds_rule.id"), nullable=False)
    rule_is_suppressible: Mapped[bool] = mapped_column(Boolean, Computed("true", persisted=True))
    reason: Mapped[str | None] = mapped_column(String(500))


# =========================================================================== inbox / queues
class WorkItem(Base, AdminMixin):
    """FR-ENC-05 clinician inbox and front-office / billing queues. At most one subject."""
    __tablename__ = "work_item"
    __table_args__ = (
        CheckConstraint("priority BETWEEN 1 AND 5", name="priority"),
        CheckConstraint("escalation_level >= 0", name="escalation_level"),
        CheckConstraint(
            "num_nonnulls(diagnostic_report_id, composition_id, document_reference_id, "
            "medication_request_id, service_request_id, appointment_id, unmatched_result_id, "
            "claim_id, fax_transmission_id) <= 1", name="one_subject"),
        CheckConstraint("(status = 'completed') = (completed_at IS NOT NULL)",
                        name="completed_has_time"),
        CheckConstraint("num_nonnulls(assigned_user_id, assigned_role_id) <= 1",
                        name="one_assignee"),
        # A portal thread (0039): the patient's, its subject as the title, its text in
        # work_item_reply (never changed), about no other record.
        CheckConstraint(
            "item_type <> 'patient-message' OR (patient_id IS NOT NULL AND body IS NULL "
            "AND char_length(title) >= 3 AND title ~ '[^[:space:]]' AND encounter_id IS NULL "
            "AND num_nonnulls("
            "diagnostic_report_id, composition_id, document_reference_id, medication_request_id, "
            "service_request_id, appointment_id, unmatched_result_id, claim_id, "
            "fax_transmission_id) = 0)", name="patient_message"),
        Index("ix_work_item_open", "tenant_id", "assigned_user_id", "status", "priority",
              postgresql_where=text("status IN ('open', 'in-progress', 'on-hold')")),
        Index("ix_work_item_role_open", "tenant_id", "assigned_role_id", "status",
              postgresql_where=text("status IN ('open', 'in-progress', 'on-hold')")),
    )

    item_type: Mapped[WorkItemType] = mapped_column(enum_type(WorkItemType), nullable=False)
    status: Mapped[WorkItemStatus] = mapped_column(enum_type(WorkItemStatus), nullable=False,
                                                   default=WorkItemStatus.OPEN.value,
                                                   server_default=WorkItemStatus.OPEN.value)
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    assigned_role_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.role.id"))
    facility_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.facility.id"))
    due_at: Mapped[datetime | None]
    escalation_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    escalated_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    completed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.patient.id"),
                                                         index=True)
    encounter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.encounter.id"))
    diagnostic_report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.diagnostic_report.id"))
    composition_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.composition.id"))
    document_reference_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.document_reference.id"))
    medication_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.medication_request.id"))
    service_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.service_request.id"))
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.appointment.id"))
    unmatched_result_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.unmatched_result.id"))
    claim_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.claim.id"))
    fax_transmission_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.fax_transmission.id"))


class WorkItemReply(Base, AdminMixin):
    """A reply on an inbox item's thread (#254, D38; 0039): a staff member's, or on a
    `patient-message` item the patient's own from the portal. Insert-only; no service role
    holds a privilege on it: the portal's and the staff's SECURITY DEFINER functions write and
    read it (0039). Only `to_patient` replies, and the patient's own, reach the portal."""
    __tablename__ = "work_item_reply"
    __table_args__ = (
        CheckConstraint("num_nonnulls(author_user_id, author_patient_id) = 1", name="one_author"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 4000 AND body ~ '[^[:space:]]'",
                        name="body"),
        CheckConstraint("author_patient_id IS NULL OR to_patient", name="patient_sees_own"),
        # The same clinic's item; a patient's reply only on her own item.
        ForeignKeyConstraint(["tenant_id", "work_item_id"],
                             ["admin.work_item.tenant_id", "admin.work_item.id"],
                             name="fk_work_item_reply_item_same_tenant"),
        ForeignKeyConstraint(["author_patient_id", "work_item_id"],
                             ["admin.work_item.patient_id", "admin.work_item.id"],
                             name="fk_work_item_reply_patient_own_item"),
        Index("ix_work_item_reply_thread", "tenant_id", "work_item_id", "created_at"),
        Index("ix_work_item_reply_patient_recent", "tenant_id", "author_patient_id",
              "created_at", postgresql_where=text("author_patient_id IS NOT NULL")),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    author_patient_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.patient.id"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    to_patient: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                             server_default=text("false"))


class WorkItemEvent(Base, AdminMixin):
    """Assignment, escalation and status history of a work item (insert-only)."""
    __tablename__ = "work_item_event"
    __table_args__ = (CheckConstraint(
        "event IN ('created', 'assigned', 'escalated', 'status-change', 'comment')",
        name="event_code"),)

    work_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.work_item.id"),
                                                    nullable=False,
                                                    index=True)
    event: Mapped[str] = mapped_column(String(20), nullable=False)
    from_status: Mapped[WorkItemStatus | None] = mapped_column(enum_type(WorkItemStatus))
    to_status: Mapped[WorkItemStatus | None] = mapped_column(enum_type(WorkItemStatus))
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    comment: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))


#: ``text`` is a column name in TodoNote, so its class body can't call sqlalchemy's text().
_FALSE = text("false")


class TodoNote(Base, UUIDPKMixin, TenantMixin, TimestampMixin, VersionedMixin):
    """A signed-in user's own to-do note (D128; #508's listTodoNotes, createTodoNote,
    updateTodoNote; migration 0037). Free text that may hold clinical words: only its owner
    reads or writes it, through the RESTRICTIVE policy ``owner_only`` for shri_app
    (``gen_db_rules.OWNER_ONLY``), so no other user, ADM included, sees it. Never logged.
    Nothing is deleted (no DELETE privilege): a done note leaves the open list. ``done_at`` is
    when it was ticked off, set exactly while ``done``; ``version`` is the ETag for ``If-Match``,
    bumped by the database on every update (A41). The owner never changes."""
    __tablename__ = "todo_note"
    __table_args__ = (
        CheckConstraint("length(trim(text)) >= 1", name="text_given"),
        CheckConstraint("done = (done_at IS NOT NULL)", name="done_has_time"),
        Index("ix_todo_note_user_id_done_due_date", "user_id", "done", "due_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.app_user.id"), nullable=False)
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    due_date: Mapped[date | None]
    done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                       server_default=_FALSE)
    done_at: Mapped[datetime | None]
