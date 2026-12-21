"""The previous-notes list (listPatientNotes, #635 W4) against a live database, as shri_app: the
notes of two visits with their kinds, author, visit and date, each filter, the outside records
(which documents count, their label and their author), signed notes only for BIL, notes entered in
error, paging and the restricted chart. The facility scope is in test_facility_scope_live.py.
Synthetic data only."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.models import systems
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_notes_live import API, _note, _sign, _template, _write
from .test_rooming_live import _visit

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


def _list(client: Any, patient: uuid.UUID, user: str = "md", **params: Any) -> list[dict[str, Any]]:
    response = client(user).get(f"{API}/patients/{patient}/notes", params=params)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def _ids(items: list[dict[str, Any]]) -> list[str]:
    return [n["id"] for n in items]


def _document(practice: Practice, patient: uuid.UUID, *, origin: str = "ccda",
              category: str = "clinical-note", status: str = "current",
              indexing: str = "indexed", date: str = "2026-01-10T17:00:00Z",
              custodian: uuid.UUID | None = None, by_organization: uuid.UUID | None = None,
              by_practitioner: uuid.UUID | None = None) -> str:
    document = uuid.uuid4()
    _sql(practice, "INSERT INTO clinical.document_reference (id, tenant_id, status, type_system, "
         "type_code, type_display, subject_patient_id, date, description, "
         "custodian_organization_id, ext_origin, ext_indexing_status) VALUES (:id, :t, :status, "
         ":loinc, '18842-5', 'Discharge summary', :p, :date, 'Discharge summary (synthetic)', "
         ":custodian, :origin, :indexing)", id=document, t=practice.clinic, status=status,
         loinc=systems.LOINC, p=patient, date=date, custodian=custodian, origin=origin,
         indexing=indexing)
    _sql(practice, "INSERT INTO clinical.document_reference_category (id, tenant_id, "
         "document_reference_id, category_code, category_system) VALUES (gen_random_uuid(), :t, "
         ":d, :code, :system)", t=practice.clinic, d=document, code=category,
         system="http://hl7.org/fhir/us/core/CodeSystem/us-core-documentreference-category")
    for column, author in (("organization_id", by_organization),
                           ("practitioner_id", by_practitioner)):
        if author is not None:
            _sql(practice, "INSERT INTO clinical.document_reference_author (id, tenant_id, "
                 f"document_reference_id, {column}) VALUES (gen_random_uuid(), :t, :d, :a)",
                 t=practice.clinic, d=document, a=author)
    return str(document)


def _organization(practice: Practice, name: str) -> uuid.UUID:
    organization = uuid.uuid4()
    _sql(practice, "INSERT INTO clinical.organization (id, tenant_id, name) VALUES (:id, :t, :n)",
         id=organization, t=practice.clinic, n=name)
    return organization


def test_the_list_and_its_filters(client: Any, practice: Practice,
                                  users: dict[str, CurrentUser]) -> None:
    kaia = practice.patients["kaia"]
    encounter = _visit(client, practice)
    progress = _note(client, encounter, templateId=_template(practice)).json()
    written = _write(client, progress, {"10154-3": "Headache.", "51847-2": "Rest."})
    assert written.status_code == 200, written.text
    assert _sign(client, progress["id"]).status_code == 200
    physical = _note(client, encounter, templateId=_template(practice, loinc="34117-2")).json()
    other = _note(client, encounter, templateId=_template(practice, loinc="11488-4")).json()

    items = {n["id"]: n for n in _list(client, kaia)}
    assert set(items) == {progress["id"], physical["id"], other["id"]}
    first = items[progress["id"]]
    assert first["kind"] == "progress" and first["status"] == "final" and first["signedAt"]
    assert first["encounterId"] == encounter and first["source"] == {"type": "internal"}
    assert first["author"]["displayName"] == "Dr. Rowan310 Sorensen77"
    day = _sql(practice, "SELECT (coalesce(e.period_start, e.created_at) AT TIME ZONE "
               "f.timezone)::date FROM clinical.encounter e JOIN admin.facility f ON "
               "f.id = e.ext_facility_id WHERE e.id = :e", e=encounter)[0][0]
    assert first["encounterDate"] == day.isoformat()
    assert items[physical["id"]]["kind"] == "history-and-physical"
    assert "kind" not in items[other["id"]]  # a type outside the six filters

    assert _ids(_list(client, kaia, kind="progress")) == [progress["id"]]
    assert _list(client, kaia, kind="procedure") == []
    assert _ids(_list(client, kaia, status="final")) == [progress["id"]]
    author = first["author"]["id"]
    assert len(_list(client, kaia, authorId=author, encounterId=encounter)) == 3
    assert _list(client, kaia, authorId=str(uuid.uuid4())) == []
    assert _list(client, kaia, encounterId=str(uuid.uuid4())) == []
    assert _ids(_list(client, kaia, "bil")) == [progress["id"]]  # signed notes only

    page = client("md").get(f"{API}/patients/{kaia}/notes", params={"limit": 2}).json()
    rest = client("md").get(f"{API}/patients/{kaia}/notes",
                            params={"limit": 2, "cursor": page["nextCursor"]}).json()
    assert len(page["items"]) == 2 and "nextCursor" not in rest
    assert set(_ids(page["items"] + rest["items"])) == set(items)

    wrong = client("md").post(f"{API}/notes/{physical['id']}/entered-in-error",
                              json={"reason": "Wrong chart."})
    assert wrong.status_code == 200, wrong.text
    assert physical["id"] not in _ids(_list(client, kaia))
    assert _ids(_list(client, kaia, status="entered-in-error")) == [physical["id"]]


def test_outside_records(client: Any, practice: Practice,
                         users: dict[str, CurrentUser]) -> None:
    kaia, p = practice.patients["kaia"], practice
    hospital = _organization(p, "Example Valley Hospital")
    lab = _organization(p, "Example Imaging Center")
    doctor = _sql(p, "SELECT practitioner_id FROM admin.app_user WHERE id = :u",
                  u=users["md"].id)[0][0]
    newest = _document(p, kaia, custodian=hospital, by_organization=lab,
                       by_practitioner=doctor, date="2026-03-01T17:00:00Z")
    faxed = _document(p, kaia, origin="fax", by_organization=lab, date="2026-02-01T17:00:00Z")
    unnamed = _document(p, kaia, origin="scan", indexing="not-required")
    # None of these is an outside record: our own summary, the portal's, another category, one
    # replaced, one still in the fax queue, and another patient's.
    others: tuple[dict[str, Any], ...] = (
        {"origin": "generated"}, {"origin": "portal"}, {"category": "imaging"},
        {"status": "superseded"}, {"status": "entered-in-error"}, {"indexing": "pending"})
    for other in others:
        _document(p, kaia, **other)
    _document(p, p.patients["restricted"])

    items = _list(client, kaia)
    assert _ids(items) == [newest, faxed, unnamed]
    first = items[0]
    assert first["kind"] == "outside" and first["title"] == "Discharge summary (synthetic)"
    assert first["source"] == {"type": "outside", "name": "Example Valley Hospital",
                               "documentId": newest}
    assert first["author"]["id"] == str(doctor)
    assert (first["status"], first["cosignStatus"], first["aiAssisted"]) == (
        "final", "not-required", False)
    assert not {"encounterId", "encounterDate", "signedAt"} & set(first)
    assert items[1]["source"]["name"] == "Example Imaging Center" and "author" not in items[1]
    assert "name" not in items[2]["source"]

    assert _ids(_list(client, kaia, kind="outside")) == [newest, faxed, unnamed]
    assert _list(client, kaia, kind="discharge") == []  # ours only
    assert _ids(_list(client, kaia, authorId=str(doctor))) == [newest]
    assert _list(client, kaia, status="preliminary") == []
    assert _list(client, kaia, "bil") == []  # no outside records (D71)


def test_the_chart_rules_and_the_audit(client: Any, practice: Practice) -> None:
    kaia = practice.patients["kaia"]
    restricted = client("md").get(f"{API}/patients/{practice.patients['restricted']}/notes")
    assert restricted.status_code == 403
    assert restricted.json()["code"] == "break-glass-required"
    assert client("md").get(f"{API}/patients/{uuid.uuid4()}/notes").status_code == 404
    assert client("fd").get(f"{API}/patients/{kaia}/notes").status_code == 403
    before = _reads(practice, kaia)
    _list(client, kaia)
    assert _reads(practice, kaia) == before + 1


def _reads(practice: Practice, patient: uuid.UUID) -> int:
    count: int = _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE "
                      "category = 'phi-read' AND action = 'read' AND patient_id = :p",
                      p=patient)[0][0]
    return count
