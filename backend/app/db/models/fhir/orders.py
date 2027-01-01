"""ServiceRequest (lab, imaging, procedure and referral orders), Specimen, DiagnosticReport.

One ServiceRequest per ordered test (FHIR style); tests sent together share a
``requisition`` identifier and the admin ``lab_requisition`` row. Lab workflow status
(transmitted, collected, partial, final) is ``ext_fulfillment_status`` with history in
``service_request_status_event``. Corrected reports are new versions of the same
DiagnosticReport (status corrected / amended), never silent edits of a final report.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, ClinicalResourceMixin, FhirChildMixin, enum_type
from app.db.fhir_types import (
    attachment,
    boolean,
    cc,
    children,
    code,
    date_time,
    identifier,
    instant,
    integer,
    parent,
    period,
    quantity,
    ref,
    string,
)
from app.db.models.enums import (
    DiagnosticReportStatus,
    ImagingStudyStatus,
    OrderFulfillmentStatus,
    RequestIntent,
    RequestPriority,
    RequestStatus,
    SpecimenStatus,
)

SIGNED_OR_EXEMPT = ("status IN ('draft', 'revoked', 'entered-in-error') OR "
                    "entry_source IN ('imported', 'interface') OR "
                    "(ext_signed_at IS NOT NULL AND ext_signed_by_practitioner_id IS NOT NULL)")


# =========================================================================== ServiceRequest
class ServiceRequest(Base, ClinicalResourceMixin):
    """US Core ServiceRequest. category laboratory / imaging / procedure / referral (P1)."""
    __tablename__ = "service_request"
    fhir_type = "ServiceRequest"
    __fhir_choices__ = {"occurrence": (False, ["occurrenceDateTime", "occurrencePeriod"])}
    __extra_args__ = (
        CheckConstraint(SIGNED_OR_EXEMPT, name="active_requires_signature"),
        CheckConstraint("status <> 'revoked' OR ext_cancel_reason IS NOT NULL",
                        name="revoked_has_reason"),
        CheckConstraint("ext_duplicate_override_reason IS NULL OR "
                        "length(trim(ext_duplicate_override_reason)) >= 3",
                        name="duplicate_override_reason"),
        CheckConstraint("ext_repeat_minutes IN (15, 20, 30, 60)", name="repeat_minutes"),
        UniqueConstraint("tenant_id", "ext_idempotency_key"),
        Index("ix_service_request_patient_status", "subject_patient_id", "status"),
        Index("ix_service_request_requisition", "tenant_id", "requisition_value"),
        Index("ix_service_request_pending", "tenant_id", "ext_fulfillment_status",
              "requester_practitioner_id"),
    )

    status: Mapped[str] = code("status", RequestStatus, required=True,
                               default=RequestStatus.DRAFT)
    intent: Mapped[str] = code("intent", RequestIntent, required=True,
                               default=RequestIntent.ORDER)
    priority: Mapped[str | None] = code("priority", RequestPriority,
                                        default=RequestPriority.ROUTINE)
    do_not_perform: Mapped[bool | None] = boolean("doNotPerform")
    code_system, code_code, code_display, code_text = cc("code", required=True)
    subject_patient_id: Mapped[uuid.UUID] = ref("subject", "patient", "Patient", required=True)
    encounter_id: Mapped[uuid.UUID | None] = ref("encounter", "encounter", "Encounter")
    requisition_system, requisition_value = identifier("requisition")   # placer group number
    occurrence_date_time: Mapped[datetime | None] = date_time("occurrenceDateTime")
    occurrence_period_start, occurrence_period_end = period("occurrencePeriod")
    authored_on: Mapped[datetime | None] = date_time("authoredOn")
    requester_practitioner_id: Mapped[uuid.UUID | None] = ref(
        "requester", "practitioner", "Practitioner", required=True)
    requester_practitioner_role_id: Mapped[uuid.UUID | None] = ref(
        "requester", "practitioner_role", "PractitionerRole", required=True)
    requester_organization_id: Mapped[uuid.UUID | None] = ref(
        "requester", "organization", "Organization", required=True)
    performer_type_system, performer_type_code, performer_type_display, performer_type_text = \
        cc("performerType")
    body_site_system, body_site_code, body_site_display, body_site_text = cc("bodySite",
                                                                             many=True)
    patient_instruction: Mapped[str | None] = string("patientInstruction", 2000)
    # Shri extensions: lab workflow and logistics
    ext_lab_requisition_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.lab_requisition.id"), index=True)
    ext_compendium_test_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.compendium_test.id"))
    ext_fulfillment_status: Mapped[str] = mapped_column(
        enum_type(OrderFulfillmentStatus), nullable=False,
        default=OrderFulfillmentStatus.NOT_SENT.value,
        server_default=OrderFulfillmentStatus.NOT_SENT.value)
    ext_filler_order_number: Mapped[str | None] = mapped_column(String(60))
    ext_signed_at: Mapped[datetime | None]
    ext_signed_by_practitioner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.practitioner.id"))
    ext_signed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    ext_cancel_reason: Mapped[str | None] = mapped_column(String(500))
    ext_duplicate_override_reason: Mapped[str | None] = mapped_column(String(500))
    ext_idempotency_key: Mapped[str | None] = mapped_column(String(100))
    #: A repeating order's interval in minutes: the neuro checks of a visit (#635 W8, #668).
    #: Frozen with the rest once signed; a change of interval ends the order and signs a new one.
    ext_repeat_minutes: Mapped[int | None] = mapped_column(SmallInteger)

    category = children("ServiceRequestCategory", "service_request_id", None, spread=True)
    coding = children("ServiceRequestCoding", "service_request_id", None)
    performer = children("ServiceRequestPerformer", "service_request_id", None, spread=True)
    reason = children("ServiceRequestReason", "service_request_id", None, spread=True,
                      order_by="rank")
    insurance = children("ServiceRequestInsurance", "service_request_id", None, spread=True)
    specimen = children("ServiceRequestSpecimen", "service_request_id", None, spread=True)
    note = children("Annotation", "service_request_id", "note")


class ServiceRequestCategory(Base, FhirChildMixin):
    """SNOMED 108252007 laboratory, 363679005 imaging, 387713003 procedure, 3457005 referral."""
    __tablename__ = "service_request_category"
    fhir_parent = ("service_request_id",)
    __extra_args__ = (UniqueConstraint("service_request_id", "category_system",
                                       "category_code"),)

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    category_system, category_code, category_display, category_text = cc(
        "category", required=True, many=True)


class ServiceRequestCoding(Base, FhirChildMixin):
    """Extra codings of ServiceRequest.code (lab order code + LOINC + CPT)."""
    __tablename__ = "service_request_coding"
    fhir_parent = ("service_request_id",)
    fhir_coding_of = "code"
    __extra_args__ = (UniqueConstraint("service_request_id", "system", "code"),)

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    system: Mapped[str] = mapped_column(String(300), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    display: Mapped[str | None] = mapped_column(String(500))


class ServiceRequestPerformer(Base, FhirChildMixin):
    __tablename__ = "service_request_performer"
    fhir_parent = ("service_request_id",)

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    organization_id: Mapped[uuid.UUID | None] = ref("performer", "organization",
                                                    "Organization", required=True)
    practitioner_id: Mapped[uuid.UUID | None] = ref("performer", "practitioner",
                                                    "Practitioner", required=True)
    practitioner_role_id: Mapped[uuid.UUID | None] = ref("performer", "practitioner_role",
                                                         "PractitionerRole", required=True)


class ServiceRequestReason(Base, FhirChildMixin):
    """Supporting diagnoses (sent as DG1 in rank order) - drive medical necessity / ABN."""
    __tablename__ = "service_request_reason"
    __fhir_choices__ = {"reason": (True, ["reasonCode", "reasonReference"])}
    fhir_parent = ("service_request_id",)
    __extra_args__ = (UniqueConstraint("service_request_id", "rank"),
                      CheckConstraint("rank BETWEEN 1 AND 12", name="rank_range"))

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    reason_code_system, reason_code_code, reason_code_display, reason_code_text = cc(
        "reasonCode", many=True)
    condition_id: Mapped[uuid.UUID | None] = ref("reasonReference", "condition", "Condition")
    observation_id: Mapped[uuid.UUID | None] = ref("reasonReference", "observation",
                                                   "Observation")


class ServiceRequestInsurance(Base, FhirChildMixin):
    __tablename__ = "service_request_insurance"
    fhir_parent = ("service_request_id",)
    __extra_args__ = (UniqueConstraint("service_request_id", "coverage_id"),)

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    coverage_id: Mapped[uuid.UUID] = ref("insurance", "coverage", "Coverage", required=True)


class ServiceRequestSpecimen(Base, FhirChildMixin):
    __tablename__ = "service_request_specimen"
    fhir_parent = ("service_request_id",)
    __extra_args__ = (UniqueConstraint("service_request_id", "specimen_id"),)

    service_request_id: Mapped[uuid.UUID] = parent("service_request")
    specimen_id: Mapped[uuid.UUID] = ref("specimen", "specimen", "Specimen", required=True)


# =========================================================================== Specimen
class Specimen(Base, ClinicalResourceMixin):
    """Collected specimen; label barcode unique per tenant (requisition labels)."""
    __tablename__ = "specimen"
    fhir_type = "Specimen"
    __fhir_choices__ = {"collection.collected": (False, ["collection.collectedDateTime",
                                                         "collection.collectedPeriod"])}
    __extra_args__ = (
        UniqueConstraint("tenant_id", "ext_label_barcode"),
        CheckConstraint("ext_container_count IS NULL OR ext_container_count >= 1",
                        name="container_count"),
        CheckConstraint("status IS DISTINCT FROM 'available' OR "
                        "collection_collected_date_time IS NOT NULL OR "
                        "collection_collected_period_start IS NOT NULL",
                            name="available_collected"),
    )

    accession_identifier_system, accession_identifier_value = identifier("accessionIdentifier")
    status: Mapped[str | None] = code("status", SpecimenStatus)
    type_system, type_code, type_display, type_text = cc("type")
    subject_patient_id: Mapped[uuid.UUID] = ref("subject", "patient", "Patient", required=True,
                                                index=True)
    received_time: Mapped[datetime | None] = date_time("receivedTime")
    collection_collector_practitioner_id: Mapped[uuid.UUID | None] = ref(
        "collection.collector", "practitioner", "Practitioner")
    collection_collected_date_time: Mapped[datetime | None] = date_time(
        "collection.collectedDateTime")
    (collection_collected_period_start,
     collection_collected_period_end) = period("collection.collectedPeriod")
    (collection_quantity_value, collection_quantity_unit, collection_quantity_system,
     collection_quantity_code) = quantity("collection.quantity", comparator=False,
                                          fhir_type="SimpleQuantity")
    (collection_method_system, collection_method_code, collection_method_display,
     collection_method_text) = cc("collection.method")
    (collection_body_site_system, collection_body_site_code, collection_body_site_display,
     collection_body_site_text) = cc("collection.bodySite")
    (collection_fasting_status_system, collection_fasting_status_code,
     collection_fasting_status_display, collection_fasting_status_text) = cc(
        "collection.fastingStatusCodeableConcept")
    ext_label_barcode: Mapped[str | None] = mapped_column(String(60))
    ext_container_count: Mapped[int | None] = mapped_column(SmallInteger)
    ext_manifest_number: Mapped[str | None] = mapped_column(String(40))

    note = children("Annotation", "specimen_id", "note")


# =========================================================================== DiagnosticReport
class DiagnosticReport(Base, ClinicalResourceMixin):
    """US Core DiagnosticReport (lab, imaging report). Release to the patient is always a
    human action (released_by)."""
    __tablename__ = "diagnostic_report"
    fhir_type = "DiagnosticReport"
    __fhir_choices__ = {"effective": (False, ["effectiveDateTime", "effectivePeriod"])}
    __extra_args__ = (
        CheckConstraint("ext_released_to_patient_at IS NULL OR "
                        "ext_released_by_user_id IS NOT NULL", name="release_has_releaser"),
        CheckConstraint("status NOT IN ('final', 'amended', 'corrected', 'appended') OR "
                        "issued IS NOT NULL", name="final_has_issued"),
        Index("ix_diagnostic_report_patient_issued", "subject_patient_id", "issued"),
        Index("ix_diagnostic_report_filler", "tenant_id", "ext_filler_order_number"),
        CheckConstraint("ext_accession_number IS NULL OR (ext_accession_number = "
                        "btrim(ext_accession_number) AND ext_accession_number <> '')",
                        name="accession_number_text"),
        CheckConstraint("ext_interpreter_name IS NULL OR (ext_interpreter_name = "
                        "btrim(ext_interpreter_name) AND ext_interpreter_name <> '')",
                        name="interpreter_name_text"),
    )

    status: Mapped[str] = code("status", DiagnosticReportStatus, required=True)
    code_system, code_code, code_display, code_text = cc("code", required=True)
    subject_patient_id: Mapped[uuid.UUID] = ref("subject", "patient", "Patient", required=True)
    encounter_id: Mapped[uuid.UUID | None] = ref("encounter", "encounter", "Encounter")
    effective_date_time: Mapped[datetime | None] = date_time("effectiveDateTime")
    effective_period_start, effective_period_end = period("effectivePeriod")
    issued: Mapped[datetime | None] = instant("issued")
    conclusion: Mapped[str | None] = string("conclusion", None)
    # Shri extensions
    ext_lab_provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(
        "admin.lab_provider.id"))
    ext_filler_order_number: Mapped[str | None] = mapped_column(String(60))
    ext_released_to_patient_at: Mapped[datetime | None]
    ext_released_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(
        "admin.app_user.id"))
    ext_inbound_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.integration_message.id"))
    #: The study's accession number and the radiologist who signed, as the report gives them
    #: (contract #954's accessionNumber and signedBy; migration 0062).
    ext_accession_number: Mapped[str | None] = mapped_column(String(64))
    ext_interpreter_name: Mapped[str | None] = mapped_column(String(200))

    category = children("DiagnosticReportCategory", "diagnostic_report_id", None, spread=True)
    coding = children("DiagnosticReportCoding", "diagnostic_report_id", None)
    based_on = children("DiagnosticReportBasedOn", "diagnostic_report_id", None, spread=True)
    performer = children("DiagnosticReportPerformer", "diagnostic_report_id", None,
                         spread=True)
    specimen = children("DiagnosticReportSpecimen", "diagnostic_report_id", None, spread=True)
    result = children("DiagnosticReportResult", "diagnostic_report_id", None, spread=True,
                      order_by="sequence")
    presented_form = children("DiagnosticReportPresentedForm", "diagnostic_report_id",
                              "presentedForm")


class DiagnosticReportCategory(Base, FhirChildMixin):
    """v2-0074 LAB / RAD ..., LOINC note categories."""
    __tablename__ = "diagnostic_report_category"
    fhir_parent = ("diagnostic_report_id",)
    __extra_args__ = (UniqueConstraint("diagnostic_report_id", "category_system",
                                       "category_code"),)

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    category_system, category_code, category_display, category_text = cc(
        "category", required=True, many=True)


class DiagnosticReportCoding(Base, FhirChildMixin):
    __tablename__ = "diagnostic_report_coding"
    fhir_parent = ("diagnostic_report_id",)
    fhir_coding_of = "code"
    __extra_args__ = (UniqueConstraint("diagnostic_report_id", "system", "code"),)

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    system: Mapped[str] = mapped_column(String(300), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    display: Mapped[str | None] = mapped_column(String(500))


class DiagnosticReportBasedOn(Base, FhirChildMixin):
    __tablename__ = "diagnostic_report_based_on"
    fhir_parent = ("diagnostic_report_id",)
    __extra_args__ = (UniqueConstraint("diagnostic_report_id", "service_request_id"),
                      Index("ix_diagnostic_report_based_on_sr", "service_request_id"))

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    service_request_id: Mapped[uuid.UUID] = ref("basedOn", "service_request", "ServiceRequest",
                                                required=True)


class DiagnosticReportPerformer(Base, FhirChildMixin):
    """performer and resultsInterpreter (``ext_is_interpreter``)."""
    __tablename__ = "diagnostic_report_performer"
    fhir_parent = ("diagnostic_report_id",)

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    organization_id: Mapped[uuid.UUID | None] = ref("performer", "organization",
                                                    "Organization", required=True)
    practitioner_id: Mapped[uuid.UUID | None] = ref("performer", "practitioner",
                                                    "Practitioner", required=True)
    practitioner_role_id: Mapped[uuid.UUID | None] = ref("performer", "practitioner_role",
                                                         "PractitionerRole", required=True)


class DiagnosticReportSpecimen(Base, FhirChildMixin):
    __tablename__ = "diagnostic_report_specimen"
    fhir_parent = ("diagnostic_report_id",)
    __extra_args__ = (UniqueConstraint("diagnostic_report_id", "specimen_id"),)

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    specimen_id: Mapped[uuid.UUID] = ref("specimen", "specimen", "Specimen", required=True)


class DiagnosticReportResult(Base, FhirChildMixin):
    """Result observations in report order (OBX sequence)."""
    __tablename__ = "diagnostic_report_result"
    fhir_parent = ("diagnostic_report_id",)
    __extra_args__ = (UniqueConstraint("diagnostic_report_id", "observation_id"),
                      Index("ix_diagnostic_report_result_obs", "observation_id"))

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    observation_id: Mapped[uuid.UUID] = ref("result", "observation", "Observation",
                                            required=True)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class DiagnosticReportPresentedForm(Base, FhirChildMixin):
    """The lab's PDF / rendered report."""
    __tablename__ = "diagnostic_report_presented_form"
    fhir_parent = ("diagnostic_report_id",)

    diagnostic_report_id: Mapped[uuid.UUID] = parent("diagnostic_report")
    content_type, binary_object_id, title, creation = attachment(".", required=True)


# =========================================================================== ImagingStudy
#: A DICOM UID: digits and dots, at most 64 characters (DICOM PS3.5 §9.1).
DICOM_UID = "^[0-9]+(\\.[0-9]+)*$"


class ImagingStudy(Base, ClinicalResourceMixin):
    """A DICOM study imported into the clinic's image store, for the viewer (D132; #629/#630;
    migration 0042). The store keeps the study under its own Study Instance UID
    (``store_study_instance_uid``, unique everywhere); ``original_study_instance_uid`` is the
    UID the files came with, unique per clinic among studies that aren't entered-in-error, so
    the same study can't be imported twice while a live copy exists. Not part of FHIR's
    element set: the facility it was imported at, who imported it and when, the reason given
    for importing it despite a patient mismatch, and the image's attribution (D131). Written
    once by an import and then only marked entered-in-error (NULLIFY, with its Provenance)."""
    __tablename__ = "imaging_study"
    fhir_type = "ImagingStudy"
    __extra_args__ = (
        CheckConstraint(f"store_study_instance_uid ~ '{DICOM_UID}' AND "
                        "length(store_study_instance_uid) <= 64", name="store_uid_format"),
        CheckConstraint(f"original_study_instance_uid ~ '{DICOM_UID}' AND "
                        "length(original_study_instance_uid) <= 64", name="original_uid_format"),
        CheckConstraint("array_position(modalities, NULL) IS NULL AND "
                        "array_to_string(modalities, ',') ~ '^[A-Z0-9]*(,[A-Z0-9]+)*$'",
                        name="modalities_upper"),
        CheckConstraint("number_of_series IS NULL OR number_of_series >= 0",
                        name="series_count_not_negative"),
        CheckConstraint("number_of_instances IS NULL OR number_of_instances >= 0",
                        name="instance_count_not_negative"),
        CheckConstraint("mismatch_reason IS NULL OR btrim(mismatch_reason) <> ''",
                        name="mismatch_reason_given"),
        CheckConstraint("attribution IS NULL OR jsonb_typeof(attribution) = 'object'",
                        name="attribution_is_object"),
        UniqueConstraint("store_study_instance_uid", name="uq_imaging_study_store_uid"),
        Index("uq_imaging_study_live_original_uid", "tenant_id", "original_study_instance_uid",
              unique=True, postgresql_where=text("status <> 'entered-in-error'")),
        Index("ix_imaging_study_patient_started", "subject_patient_id", "started"),
    )

    status: Mapped[str] = code("status", ImagingStudyStatus, required=True)
    subject_patient_id: Mapped[uuid.UUID] = ref("subject", "patient", "Patient", required=True)
    started: Mapped[datetime | None] = date_time("started")
    number_of_series: Mapped[int | None] = integer("numberOfSeries", fhir_type="unsignedInt")
    number_of_instances: Mapped[int | None] = integer("numberOfInstances",
                                                      fhir_type="unsignedInt")
    description: Mapped[str | None] = string("description", 200)
    # Shri extensions (D132)
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.facility.id"),
                                                   nullable=False)
    store_study_instance_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    original_study_instance_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    #: DICOM modality codes (CT, MR, ...), upper case.
    modalities: Mapped[list[str]] = mapped_column(ARRAY(String(16)), nullable=False,
                                                  default=list, server_default=text("'{}'"))
    #: The imaging report this study illustrates: the same patient's (a same-patient key).
    diagnostic_report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.diagnostic_report.id"))
    imported_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.app_user.id"))
    imported_at: Mapped[datetime | None]
    mismatch_reason: Mapped[str | None] = mapped_column(String(500))
    #: The image's source, licence and attribution text (D131), as the import gives it. None is
    #: SQL NULL, not JSON null, which ck_imaging_study_attribution_is_object would refuse.
    attribution: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))

    source_file = children("ImagingStudySourceFile", "imaging_study_id", None, spread=True)


class ImagingStudySourceFile(Base, FhirChildMixin):
    """The uploaded files an import read (D132): written with the study, never changed."""
    __tablename__ = "imaging_study_source_file"
    fhir_parent = ("imaging_study_id",)
    __extra_args__ = (
        UniqueConstraint("imaging_study_id", "binary_object_id",
                         name="uq_imaging_study_source_file"),
    )

    imaging_study_id: Mapped[uuid.UUID] = parent("imaging_study")
    binary_object_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.binary_object.id"),
                                                        nullable=False, index=True)

