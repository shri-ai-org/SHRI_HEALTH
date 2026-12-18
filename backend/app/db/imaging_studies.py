"""Imaging studies for the DICOM viewer (D132; #629's contract, #630's API; migration 0042).

The write helpers #630's repository calls, on the same rules as ``app.db.fhir_store``: they take
the request's session (``tenant_db``, as shri_app), never commit, record who wrote the row and
write its Provenance in the same transaction.

- ``create_imaging_study(db, ImagingStudyIn) -> Written``: an import. The study is
  ``available``, imported by ``app.current_user_id`` at the transaction's time, with its source
  files (``imaging_study_source_file``) and a Provenance (CREATE, by the current user).
  - ``DuplicateImagingStudy(existing_id)`` (an ``InvalidTransition``, the contract's
    ``409 duplicate-study``) when the clinic already has a live study with the files' original
    Study Instance UID; the database's partial unique index is the backstop.
  - ``InvalidInput`` (``field`` names the input) for a UID that isn't a DICOM UID (digits and
    dots, at most 64), a modality that isn't upper case, negative counts, a blank mismatch
    reason, no source files, or a source file that isn't a clean file of the clinic;
    ``ResourceNotFound`` for a patient or report the session can't see; ``PatientMerged`` for
    a merged chart. The report must be the same patient's imaging report (``InvalidInput`` at
    ``reportId``).
- ``imaging_study_entered_in_error(db, study_id, reason, *, if_version=None) -> Written``: the
  study becomes ``entered-in-error`` (final), with its Provenance (NULLIFY and the reason);
  ``InvalidTransition`` when it already is, ``StaleVersion`` on a version mismatch.

Nothing here reads Orthanc, the files' bytes or the patient match: the imaging service does
that before calling, and passes the reason the clinician gave when the files name another
patient.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import fhir_store as fs
from app.db.models import systems
from app.db.models.fhir.directory import Patient
from app.db.models.fhir.orders import ImagingStudy, ImagingStudySourceFile

DICOM_UID = re.compile(r"^[0-9]+(\.[0-9]+)*$")
MODALITY = re.compile(r"^[A-Z0-9]{1,16}$")
_CREATED = (systems.V3_DATA_OPERATION, "CREATE", "create")


class DuplicateImagingStudy(fs.InvalidTransition):
    """The clinic already has a live study with these files' original Study Instance UID."""

    def __init__(self, existing_id: uuid.UUID) -> None:
        super().__init__("duplicate-study")
        self.existing_id = existing_id


@dataclass(frozen=True)
class ImagingStudyIn:
    patient_id: uuid.UUID
    facility_id: uuid.UUID
    store_study_uid: str
    original_study_uid: str
    source_file_ids: Sequence[uuid.UUID]
    modalities: Sequence[str] = ()
    description: str | None = None
    started_at: datetime | None = None
    series_count: int | None = None
    instance_count: int | None = None
    report_id: uuid.UUID | None = None
    mismatch_reason: str | None = None
    attribution: Mapping[str, Any] | None = field(default=None)
    id: uuid.UUID | None = None


def _check(data: ImagingStudyIn) -> None:
    for name, uid in (("studyInstanceUid", data.store_study_uid),
                      ("originalStudyInstanceUid", data.original_study_uid)):
        if len(uid) > 64 or not DICOM_UID.match(uid):
            raise fs.InvalidInput("a DICOM UID is digits and dots, at most 64", field=name)
    if any(not MODALITY.match(m) for m in data.modalities):
        raise fs.InvalidInput("a modality is a DICOM code in upper case", field="modalities")
    for name, count in (("numberOfSeries", data.series_count),
                        ("numberOfInstances", data.instance_count)):
        if count is not None and count < 0:
            raise fs.InvalidInput("a count is never negative", field=name)
    if data.mismatch_reason is not None and not data.mismatch_reason.strip():
        raise fs.InvalidInput("a mismatch reason is never blank", field="mismatchReason")
    if not data.source_file_ids:
        raise fs.InvalidInput("an import reads at least one file", field="fileIds")
    if len(set(data.source_file_ids)) != len(data.source_file_ids):
        raise fs.InvalidInput("a file is listed once", field="fileIds")


async def create_imaging_study(db: AsyncSession, data: ImagingStudyIn) -> fs.Written:
    _check(data)
    await fs._not_merged(db, data.patient_id)
    if await db.get(Patient, data.patient_id) is None:
        raise fs.ResourceNotFound
    if data.report_id is not None:
        same = (await db.execute(text(
            "SELECT 1 FROM clinical.diagnostic_report r WHERE r.id = :r "
            "AND r.subject_patient_id = :p AND EXISTS (SELECT 1 FROM "
            "clinical.diagnostic_report_category c WHERE c.diagnostic_report_id = r.id "
            "AND c.category_code = 'RAD')"),
            {"r": data.report_id, "p": data.patient_id})).first()
        if same is None:
            raise fs.InvalidInput("the report is this patient's imaging report",
                                  field="reportId")
    clean = set((await db.execute(text(
        "SELECT id FROM admin.binary_object WHERE id = ANY(:ids) AND state = 'clean'"),
        {"ids": list(data.source_file_ids)})).scalars())
    if clean != set(data.source_file_ids):
        raise fs.InvalidInput("every file is a clean file of this clinic", field="fileIds")
    live = (await db.execute(select(ImagingStudy.id).where(
        ImagingStudy.original_study_instance_uid == data.original_study_uid,
        ImagingStudy.status != "entered-in-error").order_by(ImagingStudy.id).limit(1))
    ).scalar_one_or_none()
    if live is not None:
        raise DuplicateImagingStudy(live)
    study = ImagingStudy(
        status="available", subject_patient_id=data.patient_id, facility_id=data.facility_id,
        store_study_instance_uid=data.store_study_uid,
        original_study_instance_uid=data.original_study_uid,
        modalities=list(data.modalities), description=data.description,
        started=data.started_at, number_of_series=data.series_count,
        number_of_instances=data.instance_count, diagnostic_report_id=data.report_id,
        imported_by_user_id=await fs._user_id(db), imported_at=await fs._db_now(db),
        mismatch_reason=data.mismatch_reason.strip() if data.mismatch_reason else None,
        attribution=dict(data.attribution) if data.attribution is not None else None)
    if data.id is not None:
        study.id = data.id
    db.add(await fs._new(db, study))
    await db.flush()
    for file_id in data.source_file_ids:
        db.add(ImagingStudySourceFile(imaging_study_id=study.id, binary_object_id=file_id))
    await db.flush()
    written = await fs._written(db, study)
    await fs._provenance(db, "ImagingStudy", written, _CREATED)
    return written


async def imaging_study_entered_in_error(db: AsyncSession, study_id: uuid.UUID,
                                         reason: fs.Reason, *, if_version: int | None = None
                                         ) -> fs.Written:
    reason = fs._require_reason(reason)
    study = await fs._locked(db, ImagingStudy, study_id, if_version)
    if study.status == "entered-in-error":
        raise fs.InvalidTransition(study.status)
    study.status = "entered-in-error"
    written = await fs._written(db, study)
    await fs._nullify_provenance(db, "ImagingStudy", written, reason)
    return written
