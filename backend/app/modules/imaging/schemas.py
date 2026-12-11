"""Request and response shapes for the imaging API (contracts/openapi/modules/imaging.yaml, D132).
Field names are the contract's camelCase (aliases); the bodies the contract closes refuse unknown
fields. The DICOMweb routes answer DICOM JSON as the image store sends it (rewritten), so they
have no models here."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from ..encounters.schemas import Closed, Out

Status = Literal["available", "entered-in-error"]
Modality = Annotated[str, StringConstraints(max_length=16, pattern=r"^[A-Z0-9]{1,16}$")]
Reason = Annotated[str, StringConstraints(min_length=1, max_length=500)]
StudyUid = Annotated[str, StringConstraints(max_length=64, pattern=r"^[0-9.]{1,64}$")]


class StaffRef(Out):
    id: UUID
    display_name: str


class Attribution(Out):
    text: str
    license: str
    license_url: str | None = None
    source_url: str | None = None
    citation: str | None = None
    changes: str | None = None


class ImagingStudySummary(Out):
    id: UUID
    patient_id: UUID
    facility_id: UUID
    status: Status
    modalities: list[Modality]
    description: str | None = None
    started_at: datetime | None = None
    series_count: int
    instance_count: int
    report_id: UUID | None = None


class ImagingStudy(ImagingStudySummary):
    study_instance_uid: StudyUid
    dicomweb_root: str | None = None
    imported_at: datetime | None = None
    imported_by: StaffRef | None = None
    mismatch_reason: str | None = None
    attribution: Attribution | None = None


class ImagingStudyList(Out):
    items: list[ImagingStudySummary]
    next_cursor: str | None = None


class ImagingStudyImportRequest(Closed):
    file_ids: Annotated[list[UUID], Field(min_length=1, max_length=2000)]
    facility_id: UUID | None = None
    report_id: UUID | None = None
    mismatch_reason: Reason | None = None


class ImagingStudyEnteredInErrorRequest(Closed):
    reason: Reason
