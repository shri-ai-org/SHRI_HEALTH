"""In-memory stand-ins for the imaging API tests: the clinic's studies, reports, files and charts
(RLS imitated by the session's clinic), and a fake Orthanc behind httpx's mock transport, which
the real client (orthanc.HttpImageStore) talks to. Synthetic data only."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import httpx

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.core.errors import Forbidden, NotFound
from app.db.imaging_studies import DuplicateImagingStudy
from app.modules.files.repository import FileRecord

from .. import config, dicom, orthanc, service
from ..repository import ChartPatient, NewStudy, ReportLink, StudyRow

ORTHANC_HOST = "orthanc:8042"
SETTINGS = config.OrthancSettings(url=f"http://{ORTHANC_HOST}", username="shri-api",
                                  password="test-only-orthanc-password")  # noqa: S106


@dataclass
class FakeSession:
    tenant_id: UUID
    commits: int = 0

    async def commit(self) -> None:
        self.commits += 1


@dataclass
class World:
    clinic_of: dict[UUID, UUID] = field(default_factory=dict)  # patient -> clinic
    charts: dict[UUID, ChartPatient] = field(default_factory=dict)
    restricted: set[UUID] = field(default_factory=set)
    studies: dict[UUID, tuple[UUID, StudyRow]] = field(default_factory=dict)  # id -> clinic, row
    reports: dict[tuple[UUID, UUID], UUID | None] = field(default_factory=dict)
    files: dict[UUID, tuple[FileRecord, bytes]] = field(default_factory=dict)
    viewings: dict[tuple[UUID, UUID], datetime] = field(default_factory=dict)
    orthanc: FakeOrthanc = field(default_factory=lambda: FakeOrthanc())
    audited_patients: list[list[UUID]] = field(default_factory=list)
    audit_reasons: list[str | None] = field(default_factory=list)

    def auditor(self) -> service.Auditor:
        """Records what core would write: the patients, and a confirmed mismatch's reason."""

        def patients(request: object, ids: list[UUID]) -> None:
            self.audited_patients.append(list(ids))

        def detail(request: object, *, action: str, reason: str | None = None) -> None:
            self.audit_reasons.append(reason)

        return service.Auditor(patients=patients, detail=detail)

    def patient(self, clinic: UUID = CLINIC_A, *, merged: bool = False) -> UUID:
        patient_id = uuid.uuid4()
        self.clinic_of[patient_id] = clinic
        self.charts[patient_id] = ChartPatient(family="Lindgren118", given="Kaia401",
                                               birth_date=date(1970, 4, 12), mrn="TEST-MRN-0042",
                                               merged=merged)
        return patient_id

    def study(self, patient_id: UUID, *, facility: UUID = FACILITY_A, status: str = "available",
              store_uid: str | None = None, original_uid: str | None = None,
              report_id: UUID | None = None) -> StudyRow:
        row = StudyRow(
            id=uuid.uuid4(), patient_id=patient_id, facility_id=facility, status=status,
            store_study_uid=store_uid or dicom.new_uid("2.25." + "1" * 39),
            original_study_uid=original_uid or dicom.new_uid("2.25." + "2" * 39),
            modalities=("CT",), description="CT chest without contrast",
            started_at=datetime(2026, 11, 20, 16, 10, tzinfo=UTC), series_count=1,
            instance_count=2, report_id=report_id, imported_at=None, imported_by_id=None,
            imported_by_name=None, mismatch_reason=None,
            attribution={"text": "LIDC-IDRI, TCIA, CC BY 3.0", "license": "CC BY 3.0"},
            version=1)
        self.studies[row.id] = (self.clinic_of[patient_id], row)
        return row

    def upload(self, data: bytes, user: CurrentUser, *, purpose: str = "dicom-import",
               state: str = "clean", clinic: UUID = CLINIC_A) -> UUID:
        file_id = uuid.uuid4()
        record = FileRecord(id=file_id, tenant_id=clinic, bucket="clean", storage_key="k",
                            content_type="application/dicom", size_bytes=len(data), sha256="0" * 64,
                            purpose=purpose, state=state, created_by_user_id=user.id)
        self.files[file_id] = (record, data)
        return file_id

    async def chart_check(self, db: FakeSession, user: CurrentUser, patient_id: UUID) -> None:
        if self.clinic_of.get(patient_id) != db.tenant_id:
            raise NotFound()
        if patient_id in self.restricted:
            raise Forbidden(code="break-glass-required")


class FakeRepository:
    def __init__(self, world: World) -> None:
        self.world = world
        self.inserted: list[NewStudy] = []
        self.duplicate_meanwhile: UUID | None = None  # another import of it got there first

    def _mine(self, db: FakeSession) -> list[StudyRow]:
        return [row for clinic, row in self.world.studies.values() if clinic == db.tenant_id]

    async def get(self, db: FakeSession, study_id: UUID) -> StudyRow | None:
        return next((r for r in self._mine(db) if r.id == study_id), None)

    async def page(self, db: FakeSession, patient_id: UUID, facility_ids: frozenset[UUID], *,
                   report_id: UUID | None, include_entered_in_error: bool, limit: int,
                   offset: int) -> list[StudyRow]:
        rows = [r for r in self._mine(db) if r.patient_id == patient_id
                and r.facility_id in facility_ids
                and (report_id is None or r.report_id == report_id)
                and (include_entered_in_error or r.status != "entered-in-error")]
        rows.sort(key=lambda r: (-(r.started_at or datetime.min.replace(tzinfo=UTC)).timestamp(),
                                 str(r.id)))
        return rows[offset:offset + limit]

    async def live_duplicate(self, db: FakeSession, original_uid: str) -> StudyRow | None:
        return next((r for r in self._mine(db) if r.original_study_uid == original_uid
                     and r.status != "entered-in-error"), None)

    async def imaging_report(self, db: FakeSession, patient_id: UUID, report_id: UUID
                             ) -> ReportLink | None:
        if (patient_id, report_id) not in self.world.reports:
            return None
        return ReportLink(facility_id=self.world.reports[(patient_id, report_id)])

    async def facility_time_zone(self, db: FakeSession, facility_id: UUID) -> str | None:
        return "America/Los_Angeles"

    async def viewing_open(self, db: FakeSession, user: CurrentUser, study_id: UUID,
                           within_s: int) -> bool:
        opened = self.world.viewings.get((user.id, study_id))
        return opened is not None and opened > datetime.now(UTC) - timedelta(seconds=within_s)

    async def insert(self, db: FakeSession, new: NewStudy) -> StudyRow:
        if self.duplicate_meanwhile is not None:
            raise DuplicateImagingStudy(self.duplicate_meanwhile)
        self.inserted.append(new)
        row = StudyRow(
            id=new.id, patient_id=new.patient_id, facility_id=new.facility_id,
            status="available", store_study_uid=new.store_study_uid,
            original_study_uid=new.original_study_uid, modalities=new.modalities,
            description=new.description, started_at=new.started_at,
            series_count=new.series_count, instance_count=new.instance_count,
            report_id=new.report_id, imported_at=datetime.now(UTC),
            imported_by_id=DEV_USERS["md"].id, imported_by_name="Dev MD",
            mismatch_reason=new.mismatch_reason, attribution=None, version=1)
        self.world.studies[row.id] = (db.tenant_id, row)
        return row

    async def mark_entered_in_error(self, db: FakeSession, study_id: UUID, reason: str
                                    ) -> StudyRow:
        clinic, row = self.world.studies[study_id]
        updated = replace(row, status="entered-in-error", version=row.version + 1)
        self.world.studies[study_id] = (clinic, updated)
        return updated


class FakeFiles:
    def __init__(self, world: World) -> None:
        self.world = world

    async def get(self, db: FakeSession, file_id: UUID) -> FileRecord | None:
        found = self.world.files.get(file_id)
        return found[0] if found and found[0].tenant_id == db.tenant_id else None

    async def read(self, record: FileRecord) -> bytes:
        return self.world.files[record.id][1]


class FakeCharts:
    def __init__(self, world: World) -> None:
        self.world = world

    async def patient(self, db: FakeSession, patient_id: UUID) -> ChartPatient:
        if self.world.clinic_of.get(patient_id) != db.tenant_id:
            raise NotFound()
        return self.world.charts[patient_id]


BOUNDARY = "fake-orthanc-boundary"
_STUDY_PATH = re.compile(r"^/dicom-web/studies/([0-9.]+)/series$")
_META_PATH = re.compile(r"^/dicom-web/studies/([0-9.]+)/series/([0-9.]+)/metadata$")
_FRAMES_PATH = re.compile(
    r"^/dicom-web/studies/([0-9.]+)/series/([0-9.]+)/instances/([0-9.]+)/frames/([0-9,]+)$")


@dataclass
class FakeOrthanc:
    """Orthanc's DICOMweb as the proxy sees it: it answers with absolute URLs to itself, as the
    real one does, so the tests show the proxy strips them."""

    instances: list[dicom.Header] = field(default_factory=list)
    stored_files: list[bytes] = field(default_factory=list)
    down: bool = False
    loses_one: bool = False  # files one stored instance somewhere else (the post-store check)
    requests: list[httpx.Request] = field(default_factory=list)

    def seed(self, study_uid: str, series_uid: str, sop_uid: str) -> None:
        self.instances.append(dicom.Header(study_instance_uid=study_uid,
                                           series_instance_uid=series_uid,
                                           sop_instance_uid=sop_uid, modality="CT"))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def _in(self, study: str) -> list[dicom.Header]:
        return [h for h in self.instances if h.study_instance_uid == study]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("refused")
        path, base = request.url.path, f"http://{ORTHANC_HOST}/dicom-web"
        if request.method == "POST" and path == "/dicom-web/studies":
            boundary = request.headers["content-type"].rsplit("boundary=", 1)[1]
            for part in request.content.split(f"--{boundary}".encode())[1:-1]:
                data = part.split(b"\r\n\r\n", 1)[1][:-2]
                self.stored_files.append(data)
                header = dicom.read_header(data)
                if self.loses_one:
                    self.loses_one = False
                    header = replace(header, study_instance_uid="2.25.1")
                self.instances.append(header)
            return httpx.Response(200, json={"00081199": {"vr": "SQ", "Value": [{}]}})
        if path == "/dicom-web/studies":
            study = request.url.params.get("StudyInstanceUID", "")
            found = self._in(study)
            if not found:
                return httpx.Response(204)
            return httpx.Response(200, json=[{
                "0020000D": {"vr": "UI", "Value": [study]},
                "00080061": {"vr": "CS", "Value": ["CT"]},
                "00081190": {"vr": "UR", "Value": [f"{base}/studies/{study}"]},
                "00201208": {"vr": "IS", "Value": [len(found)]}}])
        if m := _STUDY_PATH.match(path):
            found = self._in(m[1])
            if not found:
                return httpx.Response(404)
            series = sorted({h.series_instance_uid for h in found if h.series_instance_uid})
            return httpx.Response(200, json=[{
                "0020000E": {"vr": "UI", "Value": [s]},
                "00081190": {"vr": "UR", "Value": [f"{base}/studies/{m[1]}/series/{s}"]}}
                for s in series])
        if m := _META_PATH.match(path):
            found = [h for h in self._in(m[1]) if h.series_instance_uid == m[2]]
            if not found:
                return httpx.Response(404)
            return httpx.Response(200, json=[{
                "00080018": {"vr": "UI", "Value": [h.sop_instance_uid]},
                "7FE00010": {"vr": "OW", "BulkDataURI":
                             f"{base}/studies/{m[1]}/series/{m[2]}/instances/"
                             f"{h.sop_instance_uid}/frames/1"},
                "00420011": {"vr": "OB", "BulkDataURI":
                             f"{base}/studies/{m[1]}/bulk/00420011"}} for h in found])
        if m := _FRAMES_PATH.match(path):
            if not any(h.sop_instance_uid == m[3] and h.series_instance_uid == m[2]
                       for h in self._in(m[1])):
                return httpx.Response(404)
            if "multipart/related" not in request.headers.get("accept", ""):
                return httpx.Response(406)
            body = (f"--{BOUNDARY}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
                    + b"\x10\x20" * 64 + f"\r\n--{BOUNDARY}--\r\n".encode())
            return httpx.Response(200, content=body, headers={
                "Content-Type": f'multipart/related; type="application/octet-stream"; '
                                f"boundary={BOUNDARY}"})
        return httpx.Response(404)


def image_store(world: World) -> orthanc.HttpImageStore:
    return orthanc.HttpImageStore(SETTINGS, transport=world.orthanc.transport())
