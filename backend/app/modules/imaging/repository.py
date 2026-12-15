"""Data access for imaging studies (D132), behind Protocols so the tests use fakes.

**Waiting for Anand's migration.** The `ImagingStudy` table is Anand's (`clinical.imaging_study`,
FHIR-shaped; the exact columns are asked on #85). The reads below are written against the
columns proposed there; the two writes go through his `app.db` helpers (an `ImagingStudy` with its
Provenance; entered-in-error with its Provenance), which don't exist yet, so they raise until
they land. The routes are not mounted until then (routes.py).

Proposed columns of `clinical.imaging_study` (#85): id, tenant_id, subject_patient_id,
facility_id (NOT NULL), status (`available` | `entered-in-error`), store_study_instance_uid
(NOT NULL, unique), original_study_instance_uid (NOT NULL; unique per clinic among live studies),
modalities varchar(16)[], description, started, number_of_series, number_of_instances,
diagnostic_report_id, imported_by_user_id, imported_at, mismatch_reason, attribution jsonb,
meta_version_id; and `clinical.imaging_study_source_file` (imaging_study_id, binary_object_id).

**The viewing** is proven by the audit trail itself: ``viewing_opened`` looks for this user's
successful `getImagingStudy` row for this study (core writes it from x-audit: entity
`imaging-studies`, action `read`) in the last four hours. shri_app may read `audit_event` (D23);
the query uses the `ix_audit_event_entity` index. No other table holds viewings, so nothing can
open one without its audit row.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..files import crypto as file_crypto_module
from ..files import service as files_service
from ..files import storage as file_storage
from ..files.repository import FileRecord, SqlFileRepository
from ..patients.repository import SqlPatientRepository


@dataclass(frozen=True)
class StudyRow:
    id: UUID
    patient_id: UUID
    facility_id: UUID
    status: str
    store_study_uid: str
    original_study_uid: str
    modalities: tuple[str, ...]
    description: str | None
    started_at: datetime | None
    series_count: int
    instance_count: int
    report_id: UUID | None
    imported_at: datetime | None
    imported_by_id: UUID | None
    imported_by_name: str | None
    mismatch_reason: str | None
    attribution: dict[str, Any] | None
    version: int


@dataclass(frozen=True)
class NewStudy:
    """What an import writes, with its Provenance, in the import's transaction."""

    id: UUID
    patient_id: UUID
    facility_id: UUID
    store_study_uid: str
    original_study_uid: str
    modalities: tuple[str, ...]
    description: str | None
    started_at: datetime | None
    series_count: int
    instance_count: int
    report_id: UUID | None
    mismatch_reason: str | None
    source_file_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class ReportLink:
    """One of the patient's imaging reports (DiagnosticReport, category RAD), and its facility."""

    facility_id: UUID | None


@dataclass(frozen=True)
class ChartPatient:
    """What the patient match compares. PHI: never logged."""

    family: str
    given: str | None
    birth_date: date | None
    mrn: str
    merged: bool


class ImagingRepository(Protocol):
    async def get(self, db: AsyncSession, study_id: UUID) -> StudyRow | None: ...

    async def page(self, db: AsyncSession, patient_id: UUID, facility_ids: frozenset[UUID], *,
                   report_id: UUID | None, include_entered_in_error: bool, limit: int,
                   offset: int) -> list[StudyRow]: ...

    async def live_duplicate(self, db: AsyncSession, original_uid: str) -> StudyRow | None:
        """This clinic's study (RLS) with this original UID that is not entered-in-error."""
        ...

    async def imaging_report(self, db: AsyncSession, patient_id: UUID, report_id: UUID
                             ) -> ReportLink | None: ...

    async def facility_time_zone(self, db: AsyncSession, facility_id: UUID) -> str | None: ...

    async def viewing_opened(self, db: AsyncSession, user_id: UUID, study_id: UUID,
                             since: datetime) -> datetime | None:
        """When this user last opened this study (its successful `getImagingStudy` audit
        row) after ``since``, or None."""
        ...

    async def insert(self, db: AsyncSession, new: NewStudy, user_id: UUID) -> StudyRow: ...

    async def mark_entered_in_error(self, db: AsyncSession, study_id: UUID, reason: str
                                    ) -> StudyRow: ...


class FileSource(Protocol):
    """The file service's view the import needs (Anand's module)."""

    async def get(self, db: AsyncSession, file_id: UUID) -> FileRecord | None: ...

    async def read(self, record: FileRecord) -> bytes:
        """The clean file's plaintext, decrypted and verified."""
        ...


class ChartReader(Protocol):
    async def patient(self, db: AsyncSession, patient_id: UUID) -> ChartPatient:
        """404 for a patient this clinic doesn't have."""
        ...


# ----------------------------------------------------------------------------------- SQL
_COLUMNS = """
s.id, s.subject_patient_id, s.facility_id, s.status::text AS status,
s.store_study_instance_uid, s.original_study_instance_uid, s.modalities, s.description,
s.started, s.number_of_series, s.number_of_instances, s.diagnostic_report_id, s.imported_at,
s.imported_by_user_id, u.display_name AS imported_by_name, s.mismatch_reason, s.attribution,
s.meta_version_id
"""
_FROM = """
FROM clinical.imaging_study s
LEFT JOIN admin.app_user u ON u.id = s.imported_by_user_id
"""
_GET = text(f"SELECT {_COLUMNS} {_FROM} WHERE s.id = :id")  # noqa: S608 (fixed text only)
_PAGE = text(f"""
SELECT {_COLUMNS} {_FROM}
WHERE s.subject_patient_id = :patient AND s.facility_id = ANY(:facilities)
  AND (CAST(:report AS uuid) IS NULL OR s.diagnostic_report_id = :report)
  AND (CAST(:include_eie AS boolean) OR s.status::text <> 'entered-in-error')
ORDER BY s.started DESC NULLS LAST, s.id
LIMIT :limit OFFSET :offset
""")  # noqa: S608
_DUPLICATE = text(f"""
SELECT {_COLUMNS} {_FROM}
WHERE s.original_study_instance_uid = :uid AND s.status::text <> 'entered-in-error'
ORDER BY s.id LIMIT 1
""")  # noqa: S608
_REPORT = text("""
SELECT e.ext_facility_id AS facility_id
FROM clinical.diagnostic_report r
LEFT JOIN clinical.encounter e ON e.id = r.encounter_id
WHERE r.id = :report AND r.subject_patient_id = :patient
  AND EXISTS (SELECT 1 FROM clinical.diagnostic_report_category c
               WHERE c.diagnostic_report_id = r.id AND c.category_system = :system
                 AND c.category_code = 'RAD')
""")
_TIME_ZONE = text("SELECT timezone FROM admin.facility WHERE id = :id")
_VIEWING = text("""
SELECT max(recorded_at) FROM audit.audit_event
WHERE entity_type = 'imaging-studies' AND entity_id = :study
  AND actor_user_id = :user AND action::text = 'read' AND outcome::text = 'success'
  AND recorded_at > :since
""")
V2_0074 = "http://terminology.hl7.org/CodeSystem/v2-0074"


def _row(r: Any) -> StudyRow:
    m = r._mapping
    return StudyRow(
        id=m["id"], patient_id=m["subject_patient_id"], facility_id=m["facility_id"],
        status=m["status"], store_study_uid=m["store_study_instance_uid"],
        original_study_uid=m["original_study_instance_uid"],
        modalities=tuple(m["modalities"] or ()), description=m["description"],
        started_at=m["started"], series_count=m["number_of_series"] or 0,
        instance_count=m["number_of_instances"] or 0, report_id=m["diagnostic_report_id"],
        imported_at=m["imported_at"], imported_by_id=m["imported_by_user_id"],
        imported_by_name=m["imported_by_name"], mismatch_reason=m["mismatch_reason"],
        attribution=m["attribution"], version=m["meta_version_id"] or 1)


class SqlImagingRepository:
    async def get(self, db: AsyncSession, study_id: UUID) -> StudyRow | None:
        r = (await db.execute(_GET, {"id": study_id})).one_or_none()
        return _row(r) if r else None

    async def page(self, db: AsyncSession, patient_id: UUID, facility_ids: frozenset[UUID], *,
                   report_id: UUID | None, include_entered_in_error: bool, limit: int,
                   offset: int) -> list[StudyRow]:
        rows = (await db.execute(_PAGE, {
            "patient": patient_id, "facilities": sorted(facility_ids), "report": report_id,
            "include_eie": include_entered_in_error, "limit": limit, "offset": offset})).all()
        return [_row(r) for r in rows]

    async def live_duplicate(self, db: AsyncSession, original_uid: str) -> StudyRow | None:
        r = (await db.execute(_DUPLICATE, {"uid": original_uid})).one_or_none()
        return _row(r) if r else None

    async def imaging_report(self, db: AsyncSession, patient_id: UUID, report_id: UUID
                             ) -> ReportLink | None:
        r = (await db.execute(_REPORT, {"report": report_id, "patient": patient_id,
                                        "system": V2_0074})).one_or_none()
        return ReportLink(facility_id=r.facility_id) if r else None

    async def facility_time_zone(self, db: AsyncSession, facility_id: UUID) -> str | None:
        value = (await db.execute(_TIME_ZONE, {"id": facility_id})).scalar_one_or_none()
        return str(value) if value else None

    async def viewing_opened(self, db: AsyncSession, user_id: UUID, study_id: UUID,
                             since: datetime) -> datetime | None:
        opened = (await db.execute(_VIEWING, {"study": str(study_id), "user": user_id,
                                              "since": since})).scalar_one()
        return opened if isinstance(opened, datetime) else None

    async def insert(self, db: AsyncSession, new: NewStudy, user_id: UUID) -> StudyRow:
        raise NotImplementedError("Needs Anand's ImagingStudy migration and write helper (#85)")

    async def mark_entered_in_error(self, db: AsyncSession, study_id: UUID, reason: str
                                    ) -> StudyRow:
        raise NotImplementedError("Needs Anand's ImagingStudy migration and write helper (#85)")


class ViewingCache:
    """This process's recent proofs of an open viewing, so a viewer's hundreds of frame requests
    don't each read the audit table. Positive answers only, for at most ``seconds``, and never
    past the viewing's own end; the chart check still runs on every request."""

    def __init__(self, seconds: float = 300.0, size: int = 10_000) -> None:
        self.seconds, self.size = seconds, size
        self._until: dict[tuple[UUID, UUID], float] = {}

    def known(self, user_id: UUID, study_id: UUID) -> bool:
        until = self._until.get((user_id, study_id))
        if until is None:
            return False
        if until < time.monotonic():
            del self._until[(user_id, study_id)]
            return False
        return True

    def remember(self, user_id: UUID, study_id: UUID, viewing_left_seconds: float) -> None:
        if viewing_left_seconds <= 0:
            return
        if len(self._until) >= self.size:
            self._until.clear()
        self._until[(user_id, study_id)] = time.monotonic() + min(self.seconds,
                                                                   viewing_left_seconds)

    def forget_study(self, study_id: UUID) -> None:
        for key in [k for k in self._until if k[1] == study_id]:
            del self._until[key]


class FileServiceSource:
    """Reads uploaded files through the file service (purpose, state, uploader, decryption)."""

    def __init__(self, request: Request) -> None:
        self._store = file_storage.file_store(request)
        self._crypto = file_crypto_module.file_crypto(request)
        self._repo = SqlFileRepository()

    async def get(self, db: AsyncSession, file_id: UUID) -> FileRecord | None:
        return await self._repo.get(db, file_id)

    async def read(self, record: FileRecord) -> bytes:
        return await files_service.decrypted(self._store, self._crypto, record.id,
                                             record.storage_key, record.wrapped_data_key)


class PatientsChartReader:
    """The patients module's read of the chart: name, date of birth, MRN, merged or not."""

    async def patient(self, db: AsyncSession, patient_id: UUID) -> ChartPatient:
        found = (await SqlPatientRepository().get_patient(db, patient_id)).value
        return ChartPatient(family=found.name.family,
                            given=found.name.given[0] if found.name.given else None,
                            birth_date=found.birth_date, mrn=found.mrn,
                            merged=found.merged_into_id is not None)
