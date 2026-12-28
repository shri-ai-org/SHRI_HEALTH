"""Object storage records, communication preferences, templates, outbound messages and eFax.

Bytes (documents, card images, audio, HL7/X12/fax payloads) live encrypted in SeaweedFS;
PostgreSQL keeps only the key, version, size and SHA-256 (Tech Arch §6)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import AdminMixin, Base, VersionedMixin, enum_type
from app.db.models.enums import (
    CommunicationChannel,
    CommunicationPurpose,
    DeliveryStatus,
    DocumentCategory,
    FaxDirection,
    FaxStatus,
    FilePurpose,
    FileState,
    ScanStatus,
    VideoVisitStatus,
)

SHA256 = "{col} ~ '^[0-9a-f]{{64}}$'"


class BinaryObject(Base, AdminMixin):
    """A stored file. Uploads stay unusable until the malware scan marks them clean.

    ``state`` follows the upload flow (API_STANDARDS §15): ``pending-upload`` → ``quarantined``
    → ``clean`` or ``rejected``. Only a clean file is attached or downloaded. A file the server
    makes itself (a receipt, an after-visit summary, an imaging report's illustrative image from
    the demo seed, a patient's "My records" export, a scan cover sheet) is never uploaded, so it
    is clean from the start (0023, 0053, 0057). ``wrapped_data_key``
    is the file's data key, encrypted by core (envelope encryption); it is set once the file is
    clean, never before. A file that is not clean 24 hours after its
    last change (an upload never completed, a stuck scan, a rejected file) goes, row and stored
    bytes, through ``admin.list_unusable_files`` and ``admin.delete_unusable_files`` (migration
    0014; a row still referenced is kept), and an export 24 hours after it expired through
    ``admin.list_expired_exports`` and ``admin.delete_expired_exports`` (0053): the only ways a
    row leaves this table."""
    __tablename__ = "binary_object"
    __table_args__ = (
        # per tenant: a global unique would leak other tenants' keys through 23505 errors
        UniqueConstraint("tenant_id", "bucket", "storage_key", "storage_version_id",
                         postgresql_nulls_not_distinct=True),
        CheckConstraint(SHA256.format(col="sha256"), name="sha256_format"),
        CheckConstraint("size_bytes >= 0", name="size"),
        CheckConstraint("(scan_status = 'pending') = (scanned_at IS NULL)", name="scanned_at"),
        CheckConstraint("purpose NOT IN ('receipt', 'after-visit-summary', 'imaging', 'export', "
                        "'cover-sheet') OR state = 'clean'",
                        name="generated_clean"),
        CheckConstraint("state = 'clean' OR wrapped_data_key IS NULL", name="key_when_clean"),
        CheckConstraint("state <> 'clean' OR scan_status = 'clean' "
                        "OR purpose IN ('receipt', 'after-visit-summary', 'imaging', 'export', "
                        "'cover-sheet')",
                        name="clean_when_scanned"),
        # The purge's listing (0014): files that are not clean, oldest change first.
        Index("ix_binary_object_unusable", "updated_at", "id",
              postgresql_where=text("state <> 'clean'")),
    )

    bucket: Mapped[str] = mapped_column(String(100), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_version_id: Mapped[str | None] = mapped_column(String(100))
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    scan_status: Mapped[ScanStatus] = mapped_column(enum_type(ScanStatus), nullable=False,
                                                    default=ScanStatus.PENDING.value,
                                                    server_default=ScanStatus.PENDING.value)
    scanned_at: Mapped[datetime | None]
    retention_until: Mapped[datetime | None]
    purpose: Mapped[FilePurpose] = mapped_column(enum_type(FilePurpose), nullable=False)
    state: Mapped[FileState] = mapped_column(enum_type(FileState), nullable=False,
                                             default=FileState.PENDING_UPLOAD.value,
                                             server_default=FileState.PENDING_UPLOAD.value)
    wrapped_data_key: Mapped[str | None] = mapped_column(Text)


class CommunicationPreference(Base, AdminMixin):
    """Consent to be contacted per channel and purpose (SMS STOP lands here)."""
    __tablename__ = "communication_preference"
    __table_args__ = (UniqueConstraint("patient_id", "channel", "purpose"),)

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id",
                                                             ondelete="CASCADE"),
                                                  nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(enum_type(CommunicationChannel),
                                                          nullable=False)
    purpose: Mapped[CommunicationPurpose] = mapped_column(enum_type(CommunicationPurpose),
                                                          nullable=False)
    opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False)
    changed_at: Mapped[datetime] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="front-desk")


class MessageTemplate(Base, AdminMixin):
    __tablename__ = "message_template"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", "channel", "language", "version"),
        CheckConstraint("channel <> 'email' OR subject IS NOT NULL", name="email_subject"),
    )

    code: Mapped[str] = mapped_column(String(60), nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(enum_type(CommunicationChannel),
                                                          nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    contains_phi: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class OutboundCommunication(Base, AdminMixin):
    """Delivery record. The rendered body is not stored: template + params reproduce it."""
    __tablename__ = "outbound_communication"
    __table_args__ = (
        Index("ix_outbound_communication_patient_time", "patient_id", "created_at"),
        CheckConstraint("status <> 'delivered' OR delivered_at IS NOT NULL",
                        name="delivered_at"),
    )

    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.patient.id"))
    channel: Mapped[CommunicationChannel] = mapped_column(enum_type(CommunicationChannel),
                                                          nullable=False)
    purpose: Mapped[CommunicationPurpose] = mapped_column(enum_type(CommunicationPurpose),
                                                          nullable=False)
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.message_template.id"))
    recipient_masked: Mapped[str] = mapped_column(String(100), nullable=False)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.appointment.id"))
    status: Mapped[DeliveryStatus] = mapped_column(enum_type(DeliveryStatus), nullable=False,
                                                   default=DeliveryStatus.QUEUED.value)
    provider: Mapped[str | None] = mapped_column(String(40))
    provider_message_id: Mapped[str | None] = mapped_column(String(100))
    sent_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    error_message: Mapped[str | None] = mapped_column(String(500))


class OutboundCommunicationParam(Base, AdminMixin):
    __tablename__ = "outbound_communication_param"
    __table_args__ = (UniqueConstraint("communication_id", "name"),)

    communication_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin.outbound_communication.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[str] = mapped_column(String(1000), nullable=False)


class FaxTransmission(Base, AdminMixin):
    """Inbound / outbound eFax (vendor under a BAA). Inbound faxes become a quarantined
    DocumentReference with indexing_status 'pending' until staff file them."""
    __tablename__ = "fax_transmission"
    __table_args__ = (
        UniqueConstraint("tenant_id", "vendor_fax_id"),
        CheckConstraint("page_count IS NULL OR page_count >= 0", name="page_count"),
        CheckConstraint("direction = 'outbound' OR status IN ('received', 'failed')",
                        name="inbound_status"),
        CheckConstraint("direction = 'inbound' OR status <> 'received'", name="outbound_status"),
        CheckConstraint("status <> 'failed' OR error_message IS NOT NULL", name="failed_reason"),
    )

    direction: Mapped[FaxDirection] = mapped_column(enum_type(FaxDirection), nullable=False)
    status: Mapped[FaxStatus] = mapped_column(enum_type(FaxStatus), nullable=False)
    remote_number_masked: Mapped[str] = mapped_column(String(30), nullable=False)
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    vendor_fax_id: Mapped[str | None] = mapped_column(String(100))
    document_reference_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.document_reference.id"))
    sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    integration_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin.integration_message.id"))
    error_message: Mapped[str | None] = mapped_column(String(500))


class VideoVisit(Base, AdminMixin, VersionedMixin):
    """One video visit of a telehealth appointment (D134, #635 W1; Thulasi's columns, #85
    7884654718): started by the clinician in the same transaction as the check-in, joined by
    the patient from the portal, then ended. ``room_name`` is the Jitsi room: random, 32
    lowercase hex characters, so it can never hold a name or any identifier. Nothing here is a
    clinical record: the visit's clinical content is its encounter. ``version`` is the ETag,
    bumped by the database (A41)."""
    __tablename__ = "video_visit"
    __table_args__ = (
        UniqueConstraint("appointment_id"),
        UniqueConstraint("room_name"),
        CheckConstraint("room_name ~ '^[0-9a-f]{32}$'", name="room_name_random"),
        CheckConstraint("(status = 'ended') = (ended_at IS NOT NULL)", name="ended_when_ended"),
        CheckConstraint("ended_by_user_id IS NULL OR ended_at IS NOT NULL",
                        name="ended_by_when_ended"),
        CheckConstraint("(status = 'in-progress') <= (patient_joined_at IS NOT NULL)",
                        name="in_progress_has_joined"),
        CheckConstraint("patient_joined_at IS NULL OR patient_joined_at >= started_at",
                        name="joined_after_start"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ended_after_start"),
    )

    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.appointment.id"),
                                                      nullable=False)
    encounter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.encounter.id"),
                                                    nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"),
                                                  nullable=False)
    room_name: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(enum_type(VideoVisitStatus), nullable=False,
                                        default=VideoVisitStatus.WAITING.value,
                                        server_default=VideoVisitStatus.WAITING.value)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    started_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.app_user.id"),
                                                          nullable=False)
    patient_joined_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    #: None when the call ended without a staff user (the patient left last, or a timeout).
    ended_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin.app_user.id"))


#: The cover-sheet code's alphabet (documents.yaml, #635 W11): no 0, 1, I, L, O or U, so
#: nothing is read two ways. Seven random characters and a Luhn mod 30 check character.
COVER_SHEET_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"


class CoverSheet(Base, AdminMixin, VersionedMixin):
    """A scan cover sheet (#635 W11, contract #839; migration 0057): a short code that files
    one scan to one patient, and optionally to one visit, one order and one category. Staff
    type the code from the paper; the server never decodes a barcode. ``expires_at`` is 30
    days after it was made; a sheet is ``active`` until it files its scan (``used_at`` and
    ``document_reference_id``, set together and never again) or expires, which is read, not
    stored. The visit, order and document are the patient's (same-patient keys). What it was
    made for never changes (``shri_cover_sheet_guard``). ``version`` is the ETag, bumped by the
    database (A41)."""
    __tablename__ = "cover_sheet"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code"),
        UniqueConstraint("document_reference_id"),
        CheckConstraint(f"code ~ '^[{COVER_SHEET_ALPHABET}]{{8}}$'", name="code_format"),
        CheckConstraint("category IS DISTINCT FROM 'after-visit-summary'",
                        name="not_generated_category"),
        CheckConstraint("expires_at > created_at", name="expires_after_made"),
        CheckConstraint("(used_at IS NULL) = (document_reference_id IS NULL)",
                        name="used_with_document"),
        CheckConstraint("used_at IS NULL OR used_at <= expires_at", name="used_before_expiry"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinical.patient.id"),
                                                  nullable=False, index=True)
    encounter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical.encounter.id"))
    service_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.service_request.id"))
    category: Mapped[str | None] = mapped_column(enum_type(DocumentCategory))
    code: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The printable PDF (purpose ``cover-sheet``), made by the server.
    binary_object_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin.binary_object.id"),
                                                        nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    used_at: Mapped[datetime | None]
    document_reference_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clinical.document_reference.id"))
