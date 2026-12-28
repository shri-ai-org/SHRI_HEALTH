"""The Media tab and scan cover sheets (documents.yaml, #635 W11) against a live database, as
shri_app, through the API: core's tenant_db, idempotency, audit and chart checks, the file
service with a LocalFileStore in a temporary folder, and app.db.cover_sheets. Only the sign-in,
the scanner and the encryption are fakes (the file service's). Synthetic data only.

What it proves: a sheet is made with its code and PDF (a clean cover-sheet file) and its
patient's summary; the typed code finds it in either case, and a malformed one is 422 before
any lookup; an uploaded scan is filed once, then the sheet is used (409); the filed document is
in the patient's list; each operation refuses a role without its permission; a restricted chart
needs a grant to make or file a sheet, and its sheet is a 404 to the lookup; another clinic's
sheet is unknown; every call is audited naming the patient.
"""
from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.deps import CLINIC_A, CLINIC_B, DEV_USER_HEADER, DEV_USERS, CurrentUser, current_user
from app.db.tests import builders as b
from app.db.tests.audit_coverage import audit_problems
from app.db.tests.conftest import (
    TEST_DATABASE_URL,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.main import create_app
from app.modules.files import crypto, scanner, storage
from app.modules.files.tests.fakes import FakeFileCrypto, FakeScanner

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
USERS = {"fd": CLINIC_A, "none": CLINIC_A, "fd-b": CLINIC_B}
PDF = b"%PDF-1.4\n" + b"synthetic scanned page " * 20
API = "/api/v1"


@pytest.fixture
def admin() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def clinics(admin: Engine) -> dict[UUID, UUID]:
    return {CLINIC_A: make_tenant(admin), CLINIC_B: make_tenant(admin)}


@pytest.fixture
def app_engine() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_app")
    yield engine
    engine.dispose()


@pytest.fixture
def chart(app_engine: Engine, clinics: dict[UUID, UUID]) -> Iterator[Callable[[UUID], Session]]:
    opened: list[Session] = []

    def open_in(clinic: UUID) -> Session:
        session = open_session(app_engine, clinics[clinic])
        opened.append(session)
        return session
    yield open_in
    for session in opened:
        session.close()
        session.bind.close()  # type: ignore[union-attr]


@pytest.fixture
def users(chart: Callable[[UUID], Session], clinics: dict[UUID, UUID]
          ) -> dict[str, CurrentUser]:
    signed: dict[str, CurrentUser] = {}
    for name, clinic in USERS.items():
        session = chart(clinic)
        made = b.practitioner(session, "Okafor31", name.replace("-", ""))
        session.commit()
        dev = DEV_USERS[name.removesuffix("-b")]
        signed[name] = CurrentUser(id=made["user"].id, organization_id=clinics[clinic],
                                   roles=dev.roles, facility_ids=dev.facility_ids,
                                   display_name=dev.display_name)
    return signed


@pytest.fixture
def patient(chart: Callable[[UUID], Session]) -> UUID:
    session = chart(CLINIC_A)
    made = b.patient(session, "Delgado38", "Margaret512")
    session.commit()
    patient_id: UUID = made.id
    return patient_id


@pytest.fixture
def app(users: dict[str, CurrentUser], tmp_path: Path) -> Iterator[FastAPI]:
    application = create_app(Settings(environment="test", auth_mode="dev_header",
                                      database_url=TEST_DATABASE_URL))
    switch_to_role(application.state.db.engine.sync_engine, "shri_app")

    def signed_in(request: Request) -> CurrentUser:
        return users[request.headers[DEV_USER_HEADER]]

    application.dependency_overrides[current_user] = signed_in
    application.dependency_overrides[storage.file_store] = (
        lambda: storage.LocalFileStore(tmp_path / "files"))
    application.dependency_overrides[scanner.scanner] = lambda: FakeScanner()
    fake_crypto = FakeFileCrypto()
    application.dependency_overrides[crypto.file_crypto] = lambda: fake_crypto
    yield application


@pytest.fixture
def client(app: FastAPI) -> Iterator[Callable[[str], TestClient]]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        def as_user(name: str) -> TestClient:
            test_client.headers[DEV_USER_HEADER] = name
            return test_client
        yield as_user
        assert test_client.portal is not None
        test_client.portal.call(app.state.db.dispose)


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _upload_scan(client: TestClient) -> str:
    """Upload a PDF as a document and complete it (the fake scanner passes it)."""
    asked = client.post(f"{API}/files/upload-url", headers=_key(), json={
        "purpose": "document", "contentType": "application/pdf", "sizeBytes": len(PDF),
        "sha256": hashlib.sha256(PDF).hexdigest()})
    assert asked.status_code == 201, asked.text
    ticket = asked.json()
    target = Path(url2pathname(urlsplit(ticket["uploadUrl"]).path))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(PDF)
    done = client.post(f"{API}/files/{ticket['fileId']}/complete")
    assert done.status_code == 202 and done.json()["status"] == "succeeded", done.text
    file_id: str = ticket["fileId"]
    return file_id


def _audit(admin: Engine, tenant: UUID) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(
            "SELECT action, category, patient_id, entity_type FROM audit.audit_event "
            "WHERE tenant_id = :t AND category IN ('phi-read', 'phi-write') ORDER BY id"),
            {"t": tenant}))


def test_make_look_up_file_and_list(client: Callable[[str], TestClient], admin: Engine,
                                    clinics: dict[UUID, UUID], patient: UUID) -> None:
    fd = client("fd")
    made = fd.post(f"{API}/patients/{patient}/cover-sheets", headers=_key(),
                   json={"category": "consent"})
    assert made.status_code == 201, made.text
    sheet = made.json()
    assert sheet["status"] == "active" and made.headers["ETag"] == '"1"'
    assert sheet["patient"]["name"]["family"] == "Delgado38"
    assert sheet["patient"]["restricted"] is False and sheet["category"] == "consent"
    with admin.connect() as c:
        pdf_file = c.execute(text("SELECT purpose, state, content_type FROM admin.binary_object "
                                  "WHERE id = :f"), {"f": sheet["fileId"]}).one()
    assert tuple(pdf_file) == ("cover-sheet", "clean", "application/pdf")

    typed = f"{sheet['code'][:4]}-{sheet['code'][4:]}".lower()
    found = fd.post(f"{API}/cover-sheets/lookup", json={"code": typed})
    assert found.status_code == 200 and found.json()["id"] == sheet["id"], found.text
    wrong = sheet["code"][:7] + ("2" if sheet["code"][7] != "2" else "3")
    refused = fd.post(f"{API}/cover-sheets/lookup", json={"code": wrong})
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["pointer"] == "/code"

    scan = _upload_scan(fd)
    filed = fd.post(f"{API}/cover-sheets/{sheet['id']}/file", headers=_key(),
                    json={"fileId": scan, "title": "Signed consent"})
    assert filed.status_code == 201, filed.text
    document = filed.json()
    assert (document["category"], document["title"], document["origin"],
            document["coverSheetId"], document["fileId"]) == (
        "consent", "Signed consent", "scan", sheet["id"], scan)
    again = fd.post(f"{API}/cover-sheets/{sheet['id']}/file", headers=_key(),
                    json={"fileId": _upload_scan(fd)})
    assert again.status_code == 409 and again.json()["currentState"] == "used", again.text

    listed = fd.get(f"{API}/patients/{patient}/documents", params={"category": "consent"})
    assert listed.status_code == 200, listed.text
    assert [d["id"] for d in listed.json()["items"]] == [document["id"]]
    assert fd.get(f"{API}/patients/{patient}/documents",
                  params={"category": "referral"}).json()["items"] == []
    bad_window = fd.get(f"{API}/patients/{patient}/documents",
                        params={"dateFrom": "2026-12-10", "dateTo": "2026-12-01"})
    assert bad_window.status_code == 422, bad_window.text

    named = {(r.category, r.patient_id) for r in _audit(admin, clinics[CLINIC_A])}
    assert {("phi-write", patient), ("phi-read", patient)} <= named


def test_each_operation_refuses_a_role_without_its_permission(
        client: Callable[[str], TestClient], patient: UUID) -> None:
    nobody = client("none")
    assert nobody.get(f"{API}/patients/{patient}/documents").status_code == 403
    assert nobody.post(f"{API}/patients/{patient}/cover-sheets", headers=_key(),
                       json={}).status_code == 403
    assert nobody.post(f"{API}/cover-sheets/lookup",
                       json={"code": "K7PM-4XR7"}).status_code == 403
    assert nobody.post(f"{API}/cover-sheets/{uuid.uuid4()}/file", headers=_key(),
                       json={"fileId": str(uuid.uuid4())}).status_code == 403


def test_a_restricted_chart_needs_a_grant_and_another_clinic_sees_nothing(
        client: Callable[[str], TestClient], admin: Engine, patient: UUID) -> None:
    fd = client("fd")
    sheet = fd.post(f"{API}/patients/{patient}/cover-sheets", headers=_key(), json={}).json()
    other = client("fd-b").post(f"{API}/cover-sheets/lookup", json={"code": sheet["code"]})
    assert other.status_code == 404, other.text
    with admin.begin() as c:
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :p"),
                  {"p": patient})
    fd = client("fd")
    made = fd.post(f"{API}/patients/{patient}/cover-sheets", headers=_key(), json={})
    assert made.status_code == 403 and made.json()["code"] == "break-glass-required", made.text
    assert fd.post(f"{API}/cover-sheets/lookup",
                   json={"code": sheet["code"]}).status_code == 404
    filed = fd.post(f"{API}/cover-sheets/{sheet['id']}/file", headers=_key(),
                    json={"fileId": _upload_scan(fd)})
    assert filed.status_code == 403 and filed.json()["code"] == "break-glass-required"


def test_a_visit_of_another_patient_is_refused(
        client: Callable[[str], TestClient], chart: Callable[[UUID], Session],
        patient: UUID) -> None:
    session = chart(CLINIC_A)
    other = b.patient(session, "Whitfield72", "Arlo455")
    visit = b.encounter(session, other, b.practice(session))
    session.commit()
    refused = client("fd").post(f"{API}/patients/{patient}/cover-sheets", headers=_key(),
                                json={"encounterId": str(visit.id)})
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["pointer"] == "/encounterId"


def test_the_cover_sheet_writes_are_audited_with_their_patient(
        client: Callable[[str], TestClient], admin: Engine, clinics: dict[UUID, UUID],
        patient: UUID) -> None:
    """createCoverSheet, lookUpCoverSheet and fileCoverSheetScan each write one success row
    with the contract's action and category, naming the clinic and the sheet's patient."""
    fd = client("fd")
    made = fd.post(f"{API}/patients/{patient}/cover-sheets", headers=_key(), json={})
    assert made.status_code == 201, made.text
    sheet = made.json()
    found = fd.post(f"{API}/cover-sheets/lookup", json={"code": sheet["code"]})
    assert found.status_code == 200, found.text
    filed = fd.post(f"{API}/cover-sheets/{sheet['id']}/file", headers=_key(),
                    json={"fileId": _upload_scan(fd)})
    assert filed.status_code == 201, filed.text
    tenant = clinics[CLINIC_A]
    assert audit_problems(admin, made, "createCoverSheet", tenant=tenant, patient=patient) == []
    assert audit_problems(admin, found, "lookUpCoverSheet", tenant=tenant, patient=patient) == []
    assert audit_problems(admin, filed, "fileCoverSheetScan", tenant=tenant,
                          patient=patient) == []
