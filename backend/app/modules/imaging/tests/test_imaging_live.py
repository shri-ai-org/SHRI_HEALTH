"""Imaging studies against a live database, as shri_app (D132): the import's row with its source
files, Provenance and audit; the viewing that only an audited open gives; row security between
clinics; and a study entered in error. Orthanc and the uploaded bytes are the in-memory ones
(fakes.py); the table, its helpers, core's chart check, audit and limits run for real. Uses
scheduling's live practice. Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.files.repository import FileRecord
from app.modules.scheduling.tests.conftest import Practice, make_client, practice, users
from app.modules.scheduling.tests.test_check_in_live import _sql

from .. import api
from .dicom_files import Spec, build, uid
from .fakes import World, image_store

__all__ = ["practice", "users"]  # fixtures, used by name
pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
API = "/api/v1"
STUDY, SERIES = uid(501), uid(502)


class Uploads:
    """The file service's view over files the test put in the database, with their bytes here. The
    purpose `dicom-import` isn't in the database's list yet (Anand), so the rows say `document`."""

    def __init__(self) -> None:
        self.held: dict[UUID, tuple[FileRecord, bytes]] = {}

    def add(self, practice: Practice, user: CurrentUser, data: bytes) -> str:
        file_id = uuid.uuid4()
        _sql(practice, "INSERT INTO admin.binary_object (id, tenant_id, bucket, storage_key, "
             "content_type, size_bytes, sha256, purpose, state, scan_status, scanned_at, "
             "wrapped_data_key) VALUES (:i, :t, 'clean', :k, 'application/dicom', :n, :h, "
             "'document', 'clean', 'clean', now(), 'vault:v1:test')", i=file_id,
             t=practice.clinic, k=f"{practice.clinic}/{file_id}", n=len(data), h="c" * 64)
        self.held[file_id] = (FileRecord(
            id=file_id, tenant_id=practice.clinic, bucket="clean", storage_key="k",
            content_type="application/dicom", size_bytes=len(data), sha256="c" * 64,
            purpose="dicom-import", state="clean", created_by_user_id=user.id), data)
        return str(file_id)

    async def get(self, db: AsyncSession, file_id: UUID) -> FileRecord | None:
        return self.held[file_id][0] if file_id in self.held else None

    async def read(self, record: FileRecord) -> bytes:
        return self.held[record.id][1]


@pytest.fixture
def uploads() -> Uploads:
    return Uploads()


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def client(users: dict[str, CurrentUser], uploads: Uploads, world: World) -> Iterator[Any]:
    store = image_store(world)
    yield from make_client(users, pending=False, overrides={
        api.image_store: lambda: store, api.file_source: lambda: uploads})


def _chart(practice: Practice, patient: str) -> dict[str, Any]:
    """The DICOM header that names this patient as the chart does."""
    row = _sql(practice, "SELECT n.family, n.given[1], to_char(p.birth_date, 'YYYYMMDD'), i.value "
               "FROM clinical.patient p JOIN clinical.human_name n ON n.patient_id = p.id "
               "JOIN clinical.identifier i ON i.patient_id = p.id AND i.type_code = 'MR' "
               "WHERE p.id = :p", p=practice.patients[patient])[0]
    return {"patient_name": f"{row[0]}^{row[1]}", "birth_date": row[2], "patient_id": row[3]}


def _import(client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads,
            patient: str = "kaia", who: str = "md", study: str = STUDY, **body: Any) -> Any:
    chart = _chart(practice, patient)
    files = [uploads.add(practice, users[who], build(Spec(study, SERIES, uid(n), **chart)))
             for n in (503, 504)]
    return client(who).post(
        f"{API}/patients/{practice.patients[patient]}/imaging-study-imports",
        json={"fileIds": files, "facilityId": str(practice.facility), **body})


def _imported(response: Any) -> str:
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "succeeded", body
    study: str = body["result"]["id"]
    return study


def _frames(study: dict[str, Any]) -> str:
    return f"{study['dicomwebRoot']}/studies"


def test_an_import_is_a_study_with_its_files_provenance_and_audit(
        client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads,
        world: World) -> None:
    study = _imported(_import(client, practice, users, uploads))
    row = _sql(practice, "SELECT subject_patient_id, facility_id, status, "
               "original_study_instance_uid, store_study_instance_uid, number_of_instances, "
               "imported_by_user_id, modalities FROM clinical.imaging_study WHERE id = :i",
               i=study)[0]
    assert tuple(row[:4]) == (practice.patients["kaia"], practice.facility, "available", STUDY)
    assert row[4] != STUDY and row[5] == 2 and row[6] == users["md"].id and row[7] == ["CT"]
    assert {h.study_instance_uid for h in world.orthanc.instances} == {row[4]}
    files = _sql(practice, "SELECT binary_object_id FROM clinical.imaging_study_source_file "
                 "WHERE imaging_study_id = :i", i=study)
    assert {r[0] for r in files} == set(uploads.held)
    assert _sql(practice, "SELECT activity_code FROM clinical.provenance WHERE target_id = :i "
                "AND target_resource_type = 'ImagingStudy'", i=study)[0][0] == "CREATE"
    assert _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE patient_id = :p AND "
                "action = 'create' AND outcome = 'success'", p=practice.patients["kaia"])[0][0] == 1
    listed = client("rn").get(f"{API}/patients/{practice.patients['kaia']}/imaging-studies")
    assert [s["id"] for s in listed.json()["items"]] == [study]


def test_images_open_only_after_this_users_own_audited_read(
        client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads) -> None:
    study = _imported(_import(client, practice, users, uploads))
    root = f"{API}/imaging-studies/{study}/dicomweb/studies"
    assert client("rn").get(root).status_code == 404  # nobody opened it
    opened = client("rn").get(f"{API}/imaging-studies/{study}")
    assert opened.status_code == 200, opened.text
    assert _frames(opened.json()) == root
    assert _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE entity_id = :s AND "
                "action = 'read' AND category = 'phi-read' AND patient_id = :p AND "
                "actor_user_id = :u", s=study, p=practice.patients["kaia"],
                u=users["rn"].id)[0][0] == 1
    found = client("rn").get(root)
    assert found.status_code == 200, found.text
    uid_in_store = opened.json()["studyInstanceUid"]
    assert [d["0020000D"]["Value"] for d in found.json()] == [[uid_in_store]]
    assert client("rn").get(f"{root}/{uid_in_store}/series").status_code == 200
    assert client("rn").get(f"{root}/{STUDY}/series").status_code == 404  # the original UID
    assert client("ma").get(root).status_code == 404  # another user's viewing doesn't count


def test_other_clinics_roles_and_restricted_charts(
        client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads) -> None:
    study = _imported(_import(client, practice, users, uploads))
    one = f"{API}/imaging-studies/{study}"
    assert client("md-b").get(one).status_code == 404
    assert client("md-b").get(f"{one}/dicomweb/studies").status_code == 404
    for who in ("fd", "bil", "adm"):
        assert client(who).get(one).status_code == 403, who
    refused = _import(client, practice, users, uploads, patient="restricted")
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"
    assert _sql(practice, "SELECT count(*) FROM clinical.imaging_study")[0][0] >= 1
    _sql(practice, "UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :p",
         p=practice.patients["kaia"])
    closed = client("md").get(one)
    assert closed.status_code == 403 and closed.json()["code"] == "break-glass-required"


def test_the_same_study_twice_and_a_mismatch(
        client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads) -> None:
    study = _imported(_import(client, practice, users, uploads))
    again = _import(client, practice, users, uploads)
    assert again.status_code == 409 and again.json()["code"] == "duplicate-study"
    assert again.json()["imagingStudyId"] == study
    files = [uploads.add(practice, users["md"], build(Spec(uid(601), SERIES, uid(602))))]
    body = {"fileIds": files, "facilityId": str(practice.facility)}
    path = f"{API}/patients/{practice.patients['marcus']}/imaging-study-imports"
    mismatch = client("md").post(path, json=body)
    assert mismatch.status_code == 409 and mismatch.json()["code"] == "patient-mismatch"
    confirmed = client("md").post(path, json={**body, "mismatchReason": "Outside clinic's ID."})
    made = _imported(confirmed)
    assert _sql(practice, "SELECT mismatch_reason FROM clinical.imaging_study WHERE id = :i",
                i=made)[0][0] == "Outside clinic's ID."


def test_entered_in_error_closes_the_images_and_keeps_the_study(
        client: Any, practice: Practice, users: dict[str, CurrentUser], uploads: Uploads) -> None:
    study = _imported(_import(client, practice, users, uploads))
    one = f"{API}/imaging-studies/{study}"
    client("md").get(one)
    assert client("md").get(f"{one}/dicomweb/studies").status_code == 200
    assert client("rn").post(f"{one}/entered-in-error", json={"reason": "Wrong chart."}
                             ).status_code == 403
    done = client("md").post(f"{one}/entered-in-error", json={"reason": "Wrong chart."})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "entered-in-error" and "dicomwebRoot" not in done.json()
    assert client("md").get(f"{one}/dicomweb/studies").status_code == 404
    assert _sql(practice, "SELECT reason_text FROM clinical.provenance WHERE target_id = :i AND "
                "activity_code = 'NULLIFY'", i=study)[0][0] == "Wrong chart."
    assert client("md").post(f"{one}/entered-in-error", json={"reason": "Again."}
                             ).status_code == 409
    listed = client("md").get(f"{API}/patients/{practice.patients['kaia']}/imaging-studies")
    assert listed.json()["items"] == []
    _imported(_import(client, practice, users, uploads))  # it may be imported again
