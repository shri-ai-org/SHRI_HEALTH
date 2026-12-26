"""The imaging API with in-memory fakes (fakes.py): every operation with a success and a
permission-denied case, and the D132 rules: the chart check (other clinic, other facility,
restricted chart), viewings, UIDs that aren't the row's, entered-in-error studies, the store's
address never leaving the API, and the import's checks and re-identification.
Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.deps import CLINIC_B, DEV_USERS, FACILITY_A, FACILITY_B
from app.core.operations import route_problems
from app.core.user_limits import imaging_viewer_limit
from app.main import create_app

from .. import api, dicom, service
from .dicom_files import Spec, build, uid
from .fakes import ORTHANC_HOST, FakeRepository, World

Client = Callable[[str], TestClient]
API = "/api/v1"
MD, RN, FD = DEV_USERS["md"], DEV_USERS["rn"], DEV_USERS["fd"]


def _open(world: World, user: str, study_id: uuid.UUID, ago: timedelta = timedelta()) -> None:
    """The viewing a getImagingStudy audit row opens (the live tests use the real row)."""
    world.viewings[(DEV_USERS[user].id, study_id)] = datetime.now(UTC) - ago


def _viewable(world: World) -> tuple[uuid.UUID, Any]:
    patient = world.patient()
    row = world.study(patient)
    world.orthanc.seed(row.store_study_uid, uid(201), uid(202))
    return patient, row


def _dicomweb(row: Any) -> str:
    return f"{API}/imaging-studies/{row.id}/dicomweb/studies"


# ----------------------------------------------------------------------------- the contract
def test_routes_match_the_contract() -> None:
    application: FastAPI = create_app(Settings(environment="test", auth_mode="dev_header"))
    assert [p for p in route_problems(application) if "imaging" in p] == []
    mounted = {r.operation_id for r in api.router.routes if isinstance(r, APIRoute)}
    assert mounted == {"listPatientImagingStudies", "createImagingStudyImport", "getImagingStudy",
                       "markImagingStudyEnteredInError", "searchDicomwebStudies",
                       "searchDicomwebSeries", "retrieveDicomwebSeriesMetadata",
                       "retrieveDicomwebFrames"}


# ------------------------------------------------------------------------------------ list
def test_list_shows_the_users_facilities_newest_first(as_user: Client, world: World) -> None:
    patient = world.patient()
    old = world.study(patient)
    new = world.study(patient)
    world.studies[new.id] = (world.clinic_of[patient],
                             replace(new, started_at=datetime(2026, 12, 1, tzinfo=UTC)))
    world.study(patient, facility=FACILITY_B)
    world.study(patient, status="entered-in-error")
    response = as_user("md").get(f"{API}/patients/{patient}/imaging-studies")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [i["id"] for i in items] == [str(new.id), str(old.id)]
    assert items[0]["facilityId"] == str(FACILITY_A) and "dicomwebRoot" not in items[0]
    everything = as_user("md").get(f"{API}/patients/{patient}/imaging-studies",
                                   params={"includeEnteredInError": "true"})
    assert len(everything.json()["items"]) == 3


def test_list_pages_and_filters_by_report(as_user: Client, world: World) -> None:
    patient = world.patient()
    report = uuid.uuid4()
    linked = world.study(patient, report_id=report)
    world.study(patient)
    first = as_user("rn").get(f"{API}/patients/{patient}/imaging-studies", params={"limit": 1})
    assert len(first.json()["items"]) == 1 and first.json()["nextCursor"]
    by_report = as_user("rn").get(f"{API}/patients/{patient}/imaging-studies",
                                  params={"reportId": str(report)})
    assert [i["id"] for i in by_report.json()["items"]] == [str(linked.id)]


@pytest.mark.parametrize("user", ["fd", "bil", "adm", "none"])
def test_list_permission_denied(as_user: Client, world: World, user: str) -> None:
    patient = world.patient()
    assert as_user(user).get(f"{API}/patients/{patient}/imaging-studies").status_code == 403


def test_list_other_clinic_and_restricted(as_user: Client, world: World) -> None:
    patient = world.patient()
    assert as_user("md-b").get(f"{API}/patients/{patient}/imaging-studies").status_code == 404
    world.restricted.add(patient)
    refused = as_user("md").get(f"{API}/patients/{patient}/imaging-studies")
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"


# ------------------------------------------------------------------------------------- get
def test_get_returns_the_viewer_root_and_attribution(as_user: Client, world: World) -> None:
    patient = world.patient()
    row = world.study(patient)
    response = as_user("ma").get(f"{API}/imaging-studies/{row.id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["dicomwebRoot"] == f"{API}/imaging-studies/{row.id}/dicomweb"
    assert body["studyInstanceUid"] == row.store_study_uid
    assert body["attribution"]["license"] == "CC BY 3.0"
    assert response.headers["ETag"] == '"1"'
    assert world.audited_patients == [[patient]]  # the audited open names the patient


def test_get_entered_in_error_has_no_viewer_root(as_user: Client, world: World) -> None:
    row = world.study(world.patient(), status="entered-in-error")
    body = as_user("md").get(f"{API}/imaging-studies/{row.id}").json()
    assert body["status"] == "entered-in-error" and "dicomwebRoot" not in body


@pytest.mark.parametrize(("user", "status"), [("fd", 403), ("bil", 403), ("md-b", 404)])
def test_get_refused(as_user: Client, world: World, user: str, status: int) -> None:
    row = world.study(world.patient())
    assert as_user(user).get(f"{API}/imaging-studies/{row.id}").status_code == status


def test_get_other_facility_unknown_and_restricted(as_user: Client, world: World) -> None:
    patient = world.patient()
    elsewhere = world.study(patient, facility=FACILITY_B)
    assert as_user("md").get(f"{API}/imaging-studies/{elsewhere.id}").status_code == 404
    assert as_user("md").get(f"{API}/imaging-studies/{uuid.uuid4()}").status_code == 404
    row = world.study(patient)
    world.restricted.add(patient)
    assert as_user("md").get(f"{API}/imaging-studies/{row.id}").status_code == 403


# -------------------------------------------------------------------------------- DICOMweb
def test_dicomweb_needs_an_open_viewing(as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    assert as_user("md").get(_dicomweb(row)).status_code == 404
    _open(world, "md", row.id, ago=timedelta(hours=4, minutes=1))
    assert as_user("md").get(_dicomweb(row)).status_code == 404
    _open(world, "rn", row.id)  # another user's viewing doesn't count
    assert as_user("md").get(_dicomweb(row)).status_code == 404
    _open(world, "md", row.id, ago=timedelta(hours=3))
    assert as_user("md").get(_dicomweb(row)).status_code == 200


def test_qido_and_wado_through_the_proxy(as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    _open(world, "md", row.id)
    client = as_user("md")
    studies = client.get(_dicomweb(row), params={"StudyInstanceUID": "1.2.3", "limit": "5"})
    assert studies.status_code == 200, studies.text
    assert studies.headers["content-type"].startswith("application/dicom+json")
    assert studies.json()[0]["0020000D"]["Value"] == [row.store_study_uid]
    assert "00081190" not in studies.json()[0]  # the store's Retrieve URL is dropped
    assert all("StudyInstanceUID=1.2.3" not in str(r.url) for r in world.orthanc.requests)

    series = client.get(f"{_dicomweb(row)}/{row.store_study_uid}/series")
    assert series.status_code == 200 and series.json()[0]["0020000E"]["Value"] == [uid(201)]

    metadata = client.get(f"{_dicomweb(row)}/{row.store_study_uid}/series/{uid(201)}/metadata")
    assert metadata.status_code == 200
    instance = metadata.json()[0]
    assert instance["7FE00010"]["BulkDataURI"] == (
        f"{API}/imaging-studies/{row.id}/dicomweb/studies/{row.store_study_uid}"
        f"/series/{uid(201)}/instances/{uid(202)}/frames/1")
    assert instance["00420011"] == {"vr": "OB"}
    for answer in (studies, series, metadata):
        assert ORTHANC_HOST.encode() not in answer.content and b"dicom-web" not in answer.content
        assert answer.headers["cache-control"] == "no-store"

    frames = client.get(f"{_dicomweb(row)}/{row.store_study_uid}/series/{uid(201)}"
                        f"/instances/{uid(202)}/frames/1",
                        headers={"Accept": 'multipart/related; type="application/octet-stream"'})
    assert frames.status_code == 200
    assert frames.headers["content-type"].startswith("multipart/related")
    assert b"\x10\x20" * 64 in frames.content
    assert frames.headers["cache-control"] == "no-store"


def test_dicomweb_uids_must_be_the_rows(as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    _open(world, "md", row.id)
    other = world.study(world.patient())
    world.orthanc.seed(other.store_study_uid, uid(301), uid(302))
    # Another study's UID through this study's row is 404, even though the store has it.
    assert as_user("md").get(f"{_dicomweb(row)}/{other.store_study_uid}/series").status_code == 404
    assert as_user("md").get(
        f"{_dicomweb(row)}/{row.store_study_uid}/series/{uid(301)}/metadata").status_code == 404
    assert as_user("md").get(f"{_dicomweb(row)}/1.2.x/series").status_code == 422


def test_dicomweb_frames_in_an_unknown_format_are_406(as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    _open(world, "md", row.id)
    response = as_user("md").get(
        f"{_dicomweb(row)}/{row.store_study_uid}/series/{uid(201)}/instances/{uid(202)}/frames/1",
        headers={"Accept": "image/png"})
    assert response.status_code == 406 and response.json()["code"] == "not-acceptable"


@pytest.mark.parametrize("user", ["fd", "bil", "adm"])
def test_dicomweb_permission_denied(as_user: Client, world: World, user: str) -> None:
    _, row = _viewable(world)
    _open(world, user, row.id)
    assert as_user(user).get(_dicomweb(row)).status_code == 403


def test_dicomweb_rechecks_the_chart_on_every_request(as_user: Client, world: World) -> None:
    patient, row = _viewable(world)
    _open(world, "md", row.id)
    assert as_user("md").get(_dicomweb(row)).status_code == 200
    world.restricted.add(patient)  # e.g. the break-glass grant ended
    assert as_user("md").get(_dicomweb(row)).status_code == 403
    assert as_user("md-b").get(_dicomweb(row)).status_code == 404


def test_dicomweb_store_down_is_503(as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    _open(world, "md", row.id)
    world.orthanc.down = True
    response = as_user("md").get(_dicomweb(row))
    assert response.status_code == 503 and ORTHANC_HOST not in response.text


# ----------------------------------------------------------------------- entered in error
def test_entered_in_error_closes_the_viewer_at_once(as_user: Client, world: World) -> None:
    patient, row = _viewable(world)
    _open(world, "md", row.id)
    assert as_user("md").get(_dicomweb(row)).status_code == 200
    marked = as_user("md").post(f"{API}/imaging-studies/{row.id}/entered-in-error",
                                json={"reason": "Imported to the wrong patient."})
    assert marked.status_code == 200, marked.text
    assert marked.json()["status"] == "entered-in-error" and marked.headers["ETag"] == '"2"'
    assert "dicomwebRoot" not in marked.json()
    assert world.audited_patients == [[patient]]
    assert as_user("md").get(_dicomweb(row)).status_code == 404
    again = as_user("md").post(f"{API}/imaging-studies/{row.id}/entered-in-error",
                               json={"reason": "Twice."})
    assert again.status_code == 409


@pytest.mark.parametrize("user", ["rn", "ma", "fd"])
def test_entered_in_error_permission_denied(as_user: Client, world: World, user: str) -> None:
    row = world.study(world.patient())
    response = as_user(user).post(f"{API}/imaging-studies/{row.id}/entered-in-error",
                                  json={"reason": "Wrong."})
    assert response.status_code == 403


def test_entered_in_error_needs_a_reason(as_user: Client, world: World) -> None:
    row = world.study(world.patient())
    response = as_user("md").post(f"{API}/imaging-studies/{row.id}/entered-in-error", json={})
    assert response.status_code == 422


# ---------------------------------------------------------------------------------- import
def _files(world: World, user: str, *specs: Spec) -> list[str]:
    return [str(world.upload(build(s), DEV_USERS[user])) for s in specs]


STUDY, SERIES = uid(401), uid(402)


def _study_files(world: World, user: str = "fd", **chart: Any) -> list[str]:
    return _files(world, user, Spec(STUDY, SERIES, uid(403), referenced_sop=uid(404), **chart),
                  Spec(STUDY, SERIES, uid(404), **chart))


def _import(as_user: Client, patient: uuid.UUID, user: str = "fd", **body: Any) -> Any:
    return as_user(user).post(f"{API}/patients/{patient}/imaging-study-imports", json=body)


def test_import_stores_the_study_under_new_uids(as_user: Client, world: World,
                                                fake_repo: FakeRepository,
                                                operations: list[Any]) -> None:
    patient = world.patient()
    report = uuid.uuid4()
    world.reports[(patient, report)] = FACILITY_A
    response = _import(as_user, patient, fileIds=_study_files(world), reportId=str(report))
    assert response.status_code == 202, response.text
    assert response.headers["Location"].startswith(f"{API}/operations/")
    body = response.json()
    assert body["kind"] == "imaging.import" and body["status"] == "succeeded"
    assert body["result"]["type"] == "imaging-study"

    new = fake_repo.inserted[0]
    assert str(new.id) == body["result"]["id"]
    assert new.original_study_uid == STUDY and new.store_study_uid != STUDY
    assert len(new.store_study_uid) == len(STUDY)
    assert (new.series_count, new.instance_count, new.modalities) == (1, 2, ("CT",))
    assert new.facility_id == FACILITY_A and new.report_id == report
    assert new.started_at == datetime(2026, 11, 20, 16, 10, tzinfo=UTC)  # 08:10 in San Jose

    stored = [dicom.read_header(f) for f in world.orthanc.stored_files]
    assert {h.study_instance_uid for h in stored} == {new.store_study_uid}
    assert not {h.series_instance_uid for h in stored} & {SERIES}
    assert not {h.sop_instance_uid for h in stored} & {uid(403), uid(404)}
    assert all(uid(404).encode() not in f for f in world.orthanc.stored_files)
    assert stored[0].patient_name == "Lindgren118^Kaia401"  # the patient data is unchanged


@pytest.mark.parametrize("user", ["bil", "adm", "co", "none"])
def test_import_permission_denied(as_user: Client, world: World, user: str) -> None:
    patient = world.patient()
    assert _import(as_user, patient, user, fileIds=[str(uuid.uuid4())]).status_code == 403


def test_import_refuses_a_mismatch_without_a_reason(as_user: Client, world: World,
                                                    fake_repo: FakeRepository,
                                                    operations: list[Any]) -> None:
    patient = world.patient()
    files = _study_files(world, patient_name="Okuneva707^Ramona980", patient_id="OUTSIDE-77")
    refused = _import(as_user, patient, fileIds=files)
    assert refused.status_code == 409
    problem = refused.json()
    assert problem["code"] == "patient-mismatch"
    assert problem["mismatchedFields"] == ["name", "identifier"]
    assert "Okuneva707" not in refused.text and "OUTSIDE-77" not in refused.text
    assert not fake_repo.inserted and not world.orthanc.stored_files

    confirmed = _import(as_user, patient, fileIds=files,
                        mismatchReason="Outside study; name and date of birth checked.")
    assert confirmed.status_code == 202 and confirmed.json()["status"] == "succeeded"
    assert world.audit_reasons == [
        "Patient mismatch confirmed: Outside study; name and date of birth checked."]
    assert (fake_repo.inserted[0].mismatch_reason or "").startswith("Outside study")


def test_import_missing_patient_fields_are_a_mismatch(as_user: Client, world: World) -> None:
    patient = world.patient()
    files = _study_files(world, patient_name=None, patient_id=None, birth_date=None)
    refused = _import(as_user, patient, fileIds=files)
    assert refused.status_code == 409
    assert refused.json()["mismatchedFields"] == ["name", "birthDate", "identifier"]


def test_import_duplicates_within_the_clinic(as_user: Client, world: World,
                                             operations: list[Any]) -> None:
    patient = world.patient()
    existing = world.study(patient, original_uid=STUDY)
    same_chart = _import(as_user, patient, fileIds=_study_files(world))
    assert same_chart.status_code == 409
    assert same_chart.json()["code"] == "duplicate-study"
    assert same_chart.json()["imagingStudyId"] == str(existing.id)

    other_patient = world.patient()
    elsewhere = _import(as_user, other_patient, fileIds=_study_files(world))
    assert elsewhere.status_code == 409 and "imagingStudyId" not in elsewhere.json()

    # Entered-in-error frees the UID for the right chart.
    world.studies[existing.id] = (world.clinic_of[patient],
                                  replace(existing, status="entered-in-error"))
    assert _import(as_user, other_patient, fileIds=_study_files(world)).status_code == 202


def test_import_duplicate_in_another_clinic_is_not_seen(as_user: Client, world: World,
                                                        operations: list[Any]) -> None:
    world.study(world.patient(clinic=CLINIC_B), original_uid=STUDY)
    patient = world.patient()
    assert _import(as_user, patient, fileIds=_study_files(world)).status_code == 202


def test_import_files_must_be_ready(as_user: Client, world: World) -> None:
    patient = world.patient()
    data = build(Spec(STUDY, SERIES, uid(403)))
    cases = [world.upload(data, MD),  # someone else's upload
             world.upload(data, FD, purpose="identity"),
             world.upload(data, FD, state="quarantined"),
             uuid.uuid4()]
    for file_id in cases:
        refused = _import(as_user, patient, fileIds=[str(file_id)])
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "file-not-ready"
        assert refused.json()["fileId"] == str(file_id)


def test_import_body_rules(as_user: Client, world: World) -> None:
    patient = world.patient()
    files = _study_files(world)
    not_dicom = str(world.upload(b"plain text, not DICOM", FD))
    assert _import(as_user, patient, fileIds=[not_dicom]).json()["errors"][0]["pointer"] == (
        "/fileIds/0")
    assert _import(as_user, patient, fileIds=files + files[:1]).status_code == 422
    unknown_report = _import(as_user, patient, fileIds=files, reportId=str(uuid.uuid4()))
    assert unknown_report.json()["errors"][0] == {
        "in": "body", "pointer": "/reportId", "code": "invalid-reference"}
    report = uuid.uuid4()
    world.reports[(patient, report)] = FACILITY_B
    other_facility = _import(as_user, patient, fileIds=files, reportId=str(report))
    assert other_facility.json()["errors"][0]["code"] == "conflicting-fields"
    assert _import(as_user, patient, fileIds=files,
                   facilityId=str(FACILITY_B)).status_code == 404
    assert _import(as_user, patient, fileIds=[]).status_code == 422
    assert _import(as_user, patient, fileIds=files, extra=1).status_code == 422


def test_import_merged_unknown_and_restricted_patients(as_user: Client, world: World) -> None:
    merged = world.patient(merged=True)
    assert _import(as_user, merged, fileIds=_study_files(world)).json()["code"] == (
        "patient-merged")
    assert _import(as_user, uuid.uuid4(), fileIds=_study_files(world)).status_code == 404
    restricted = world.patient()
    world.restricted.add(restricted)
    assert _import(as_user, restricted, fileIds=_study_files(world)).status_code == 403


def test_import_fails_its_operation_for_a_mixed_study(as_user: Client, world: World,
                                                      fake_repo: FakeRepository,
                                                      operations: list[Any]) -> None:
    patient = world.patient()
    files = _files(world, "fd", Spec(STUDY, SERIES, uid(403)), Spec(uid(499), SERIES, uid(404)))
    response = _import(as_user, patient, fileIds=files)
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "failed" and body["error"]["code"] == "business-rule-violation"
    assert "fileIds/1" in body["error"]["detail"]
    assert not fake_repo.inserted and not world.orthanc.stored_files


def test_import_store_down_fails_the_operation(as_user: Client, world: World,
                                               fake_repo: FakeRepository,
                                               operations: list[Any]) -> None:
    patient = world.patient()
    world.orthanc.down = True
    body = _import(as_user, patient, fileIds=_study_files(world)).json()
    assert body["status"] == "failed" and body["error"]["code"] == "service-unavailable"
    assert not fake_repo.inserted


def test_import_sends_files_in_batches(as_user: Client, world: World, fake_repo: FakeRepository,
                                       operations: list[Any], monkeypatch: pytest.MonkeyPatch
                                       ) -> None:
    monkeypatch.setattr(service, "BATCH_FILES", 1)
    patient = world.patient()
    assert _import(as_user, patient, fileIds=_study_files(world)).json()["status"] == "succeeded"
    posts = [r for r in world.orthanc.requests if r.method == "POST"]
    assert len(posts) == 2 and len(fake_repo.inserted) == 1


def test_import_too_large_is_refused_before_anything_is_read(
        as_user: Client, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "MAX_IMPORT_BYTES", 100)
    patient = world.patient()
    refused = _import(as_user, patient, fileIds=_study_files(world))
    assert refused.status_code == 422
    assert refused.json()["errors"][0] == {"in": "body", "pointer": "/fileIds",
                                           "code": "out-of-range"}
    assert not world.orthanc.requests


def test_import_fails_if_the_store_files_an_instance_elsewhere(
        as_user: Client, world: World, fake_repo: FakeRepository,
        operations: list[Any]) -> None:
    patient = world.patient()
    world.orthanc.loses_one = True
    body = _import(as_user, patient, fileIds=_study_files(world)).json()
    assert body["status"] == "failed" and body["error"]["code"] == "business-rule-violation"
    assert not fake_repo.inserted


def test_a_study_added_while_it_was_imported_fails_the_operation(
        as_user: Client, world: World, fake_repo: FakeRepository, operations: list[Any]) -> None:
    patient = world.patient()
    fake_repo.duplicate_meanwhile = uuid.uuid4()
    done = _import(as_user, patient, fileIds=_study_files(world))
    assert done.status_code == 202, done.text
    assert operations[-1].status == "failed"
    assert operations[-1].error["code"] == "business-rule-violation"
    assert str(fake_repo.duplicate_meanwhile) not in done.text  # it may be another chart's


def test_the_proof_of_a_viewing_is_remembered_but_never_outlives_it(
        as_user: Client, world: World) -> None:
    _, row = _viewable(world)
    _open(world, "md", row.id, ago=timedelta(hours=3, minutes=57))  # 3 minutes left
    assert as_user("md").get(_dicomweb(row)).status_code == 200
    _open(world, "md", row.id, ago=timedelta(hours=4, minutes=1))
    assert as_user("md").get(_dicomweb(row)).status_code == 404  # not from the cache
    _open(world, "md", row.id)
    assert as_user("md").get(_dicomweb(row)).status_code == 200
    world.viewings.clear()
    assert as_user("md").get(_dicomweb(row)).status_code == 200  # the cache, for 5 minutes


def test_the_viewer_has_cores_per_user_limit() -> None:
    limited = {r.operation_id for r in api.router.routes if isinstance(r, APIRoute)
               and any(d.dependency is imaging_viewer_limit for d in r.dependencies)}
    assert limited == {"searchDicomwebStudies", "searchDicomwebSeries",
                       "retrieveDicomwebSeriesMetadata", "retrieveDicomwebFrames"}
