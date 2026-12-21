"""The compendium and lab and imaging orders against a live database, as shri_app, with nothing
replaced but the sign-in: core's tenant_db, idempotency, audit, restricted-chart check, outbox
(enqueue) and events. The practice, users and client are scheduling's live fixtures (a fresh
clinic A with a facility and synthetic patients, and a clinic B); here the md user is linked to
a practitioner with an NPI, the clinic gets a lab connection (the simulated lab), a lab and its
compendium, and Kaia401 a visit in progress.

The LabOrder is built from the real tables and checked against its JSON Schema
(contracts/partners/lab/lab-order.schema.json); the send hooks run as ``shri_integration``, the
worker's role. Synthetic data only.
"""

# ruff: noqa: F811 (scheduling's live fixtures are parameters here)
from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.db import Database
from app.core.deps import CurrentUser
from app.db import fhir_store as fs
from app.db.models import MAPPERS, systems
from app.db.tests import builders as b
from app.db.tests.conftest import TEST_DATABASE_URL, switch_to_role, sync_url
from app.modules.eligibility.tests.schema_check import errors
from app.modules.eligibility.tests.test_eligibility_live import _in_clinic
from app.modules.medications.tests.transit import without_openbao
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    setup_session,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from .. import partner_bridge
from ..order_repository import DraftIn, SqlOrderRepository

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
M = MAPPERS
STORE = fs.SqlFhirStore()
REPO_ROOT = Path(__file__).resolve().parents[5]
LAB_ORDER = json.loads((REPO_ROOT / "contracts" / "partners" / "lab" / "lab-order.schema.json"
                        ).read_text(encoding="utf-8"))
LOINC = systems.LOINC


@pytest.fixture(autouse=True)
def _transit(client: Any) -> None:
    """A retry's replay needs Transit: the real OpenBao where configured, else a stand-in."""
    without_openbao(client("md").app)


@dataclass(frozen=True)
class Lab:
    a1c: str
    chest: str
    retired: str
    encounter: str
    md: CurrentUser


def _compendium(practice: Practice) -> tuple[str, str, str]:
    """A lab with three tests: an HbA1c, a chest X-ray (imaging: SNOMED CT 363679005 among its
    codes) and a retired one, plus a test without a LOINC code, which is never orderable."""
    admin = create_engine(sync_url(), poolclass=NullPool)
    ids = {k: str(uuid.uuid4()) for k in ("org", "lab", "a1c", "chest", "retired", "nocode")}
    with admin.begin() as c:
        c.execute(text("INSERT INTO clinical.organization (id, tenant_id, name) "
                       "VALUES (:i, :t, 'Example Reference Laboratory (synthetic)')"),
                  {"i": ids["org"], "t": practice.clinic})
        c.execute(text(
            "INSERT INTO admin.lab_provider (id, tenant_id, code, name, organization_id, "
            "connection_type, supports_electronic_orders, supports_electronic_results, "
            "is_active) VALUES (:i, :t, 'SIM-LAB', 'Example Reference Laboratory (synthetic)', "
            ":o, 'direct-hl7', true, true, true)"),
            {"i": ids["lab"], "t": practice.clinic, "o": ids["org"]})
        for key, code, name, specimen, active in (
                ("a1c", "SIM-A1C", "Hemoglobin A1c", "Whole blood", True),
                ("chest", "SIM-CXR", "Chest X-ray, two views", None, True),
                ("retired", "SIM-OLD", "Hemoglobin A1c (retired method)", "Whole blood", False),
                ("nocode", "SIM-NOC", "Hemoglobin variant screen", "Whole blood", True)):
            c.execute(text(
                "INSERT INTO admin.compendium_test (id, tenant_id, lab_provider_id, test_code, "
                "test_name, specimen_type, is_panel, requires_fasting, is_active) "
                "VALUES (:i, :t, :l, :c, :n, :s, false, false, :a)"),
                {"i": ids[key], "t": practice.clinic, "l": ids["lab"], "c": code, "n": name,
                 "s": specimen, "a": active})
        for key, system, code, display in (
                ("a1c", LOINC, "4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood"),
                ("retired", LOINC, "4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood"),
                ("chest", LOINC, "36643-5", "XR Chest 2 Views"),
                ("chest", systems.SNOMED, "363679005", "Imaging")):
            c.execute(text(
                "INSERT INTO admin.compendium_test_code (id, tenant_id, compendium_test_id, "
                "code_system, code, display) VALUES (gen_random_uuid(), :t, :x, :s, :c, :d)"),
                {"t": practice.clinic, "x": ids[key], "s": system, "c": code, "d": display})
        c.execute(text(
            "INSERT INTO admin.integration_endpoint (id, tenant_id, kind, adapter, name, "
            "environment, baa_on_file, is_active) VALUES (gen_random_uuid(), :t, 'lab', "
            "'simulated-lab', 'Simulated lab', 'test', false, true)"), {"t": practice.clinic})
    admin.dispose()
    return ids["a1c"], ids["chest"], ids["retired"]


def _visit(practice: Practice, user: CurrentUser, patient: str = "kaia") -> str:
    visit = _in_clinic(practice, lambda s: STORE.create_encounter(s, fs.EncounterIn(
        patient_id=practice.patients[patient], facility_id=practice.facility,
        status="in-progress")), user=user)
    return str(visit.id)


@pytest.fixture
def lab(practice: Practice, users: dict[str, CurrentUser]) -> Lab:
    a1c, chest, retired = _compendium(practice)
    admin = create_engine(sync_url(), poolclass=NullPool)
    db = setup_session(admin, practice.clinic)
    try:  # the md user orders: a practitioner with an NPI and a name
        doctor = M["practitioner"](tenant_id=practice.clinic)
        doctor.identifier = [M["identifier"](system=systems.NPI, value=b.npi(), use="official")]
        doctor.name = [M["human_name"](family="Lindqvist58", given=["Avery401"], use="official")]
        db.add(doctor)
        db.flush()
        db.execute(text("UPDATE admin.app_user SET practitioner_id = :p WHERE id = :u"),
                   {"p": doctor.id, "u": users["md"].id})
        db.commit()
    finally:
        db.close()
        admin.dispose()
    return Lab(a1c, chest, retired, _visit(practice, users["md"]), users["md"])


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _create(client: Any, practice: Practice, lab: Lab, user: str = "md", **extra: Any) -> Any:
    body = {"patientId": str(practice.patients["kaia"]), "encounterId": lab.encounter,
            "testId": lab.a1c, "priority": "routine",
            "reason": "Follow-up of type 2 diabetes.",
            "noteToPerformer": "Synthetic test order.", **extra}
    return client(user).post(f"{API}/orders", json=body, headers=_key())


def _sign(client: Any, order_id: str, etag: str | None = '"1"',
          key: dict[str, str] | None = None, user: str = "md") -> Any:
    headers = {**(key or _key()), **({"If-Match": etag} if etag else {})}
    return client(user).post(f"{API}/orders/{order_id}/sign-and-send", headers=headers)


def _signed(client: Any, practice: Practice, lab: Lab, **extra: Any) -> dict[str, Any]:
    draft = _create(client, practice, lab, **extra)
    assert draft.status_code == 201, draft.text
    signed = _sign(client, draft.json()["id"], draft.headers["ETag"])
    assert signed.status_code == 200, signed.text
    found: dict[str, Any] = signed.json() | {"etag": signed.headers["ETag"]}
    return found


def _outbox(practice: Practice) -> list[Any]:
    found: list[Any] = _sql(practice, "SELECT id, payload, message_type, ordering_key, status, "
                            "idempotency_key FROM admin.integration_message WHERE tenant_id = :t "
                            "AND direction = 'outbound' ORDER BY created_at, id",
                            t=practice.clinic)
    return found


def _audited(practice: Practice, category: str) -> list[Any]:
    found: list[Any] = _sql(practice, "SELECT patient_id, action, reason FROM audit.audit_event "
                            "WHERE tenant_id = :t AND category = :c ORDER BY id",
                            t=practice.clinic, c=category)
    return found


def _events(practice: Practice, order_id: str) -> list[str]:
    return [e.data["trackingStatus"] for e in _sql(
        practice, "SELECT data FROM admin.event_log WHERE subject = :s ORDER BY seq",
        s=f"order/{order_id}")]


def _as_worker[T](practice: Practice, work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """``work`` in the clinic's system session as shri_integration (the outbox worker's role),
    committed."""
    async def go() -> T:
        database = Database(Settings(environment="test", database_url=TEST_DATABASE_URL))
        switch_to_role(database.engine.sync_engine, "shri_integration")
        try:
            async with database.system_session(practice.clinic) as session:
                result = await work(session)
                await session.commit()
                return result
        finally:
            await database.dispose()
    return asyncio.run(go())


# ------------------------------------------------------------------------- the compendium
def test_the_compendium_lists_orderable_tests_by_name(client: Any, practice: Practice,
                                                      lab: Lab) -> None:
    listed = client("md").get(f"{API}/lab-compendium")
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [i["name"] for i in items] == ["Chest X-ray, two views", "Hemoglobin A1c"]
    a1c = items[1]
    assert a1c == {"id": lab.a1c, "name": "Hemoglobin A1c", "category": "laboratory",
                   "providerName": "Example Reference Laboratory (synthetic)",
                   "specimenType": "Whole blood", "requiresFasting": False,
                   "code": {"codings": [{"system": LOINC, "code": "4548-4",
                                         "display": "Hemoglobin A1c/Hemoglobin.total in Blood"}]}}
    assert items[0]["category"] == "imaging" and "specimenType" not in items[0]
    assert items[0]["code"]["codings"] == [{"system": LOINC, "code": "36643-5",
                                            "display": "XR Chest 2 Views"}]

    def names(**params: str) -> list[str]:
        found = client("md").get(f"{API}/lab-compendium", params=params)
        assert found.status_code == 200, found.text
        return [i["name"] for i in found.json()["items"]]

    assert names(q="a1c") == ["Hemoglobin A1c"]  # the start of a word
    assert names(q="ray") == ["Chest X-ray, two views"]  # after a hyphen
    assert names(q="lobin") == []  # not inside a word
    assert names(q="SIM-C") == ["Chest X-ray, two views"]  # the lab's code
    assert names(q="4548") == ["Hemoglobin A1c"]  # the LOINC code
    assert names(q="(") == [] and names(q="%") == []  # literal text, never a pattern
    assert names(category="imaging") == ["Chest X-ray, two views"]
    first = client("md").get(f"{API}/lab-compendium", params={"limit": 1}).json()
    second = client("md").get(f"{API}/lab-compendium",
                              params={"limit": 1, "cursor": first["nextCursor"]}).json()
    assert [i["name"] for i in first["items"] + second["items"]] == [
        "Chest X-ray, two views", "Hemoglobin A1c"] and "nextCursor" not in second
    assert _audited(practice, "none") == []  # reference data: never audited


def test_the_compendium_refuses(client: Any, practice: Practice, lab: Lab) -> None:
    assert client("fd").get(f"{API}/lab-compendium").status_code == 403
    assert client("none").get(f"{API}/lab-compendium").status_code == 403
    assert client("md").get(f"{API}/lab-compendium", params={"q": "x" * 101}).status_code == 422
    assert client("md").get(f"{API}/lab-compendium",
                            params={"category": "referral"}).status_code == 422
    bad = client("md").get(f"{API}/lab-compendium", params={"cursor": "bm9wZQ"})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid-cursor"
    assert client("md-b").get(f"{API}/lab-compendium").json()["items"] == []  # another clinic


# ------------------------------------------------------------------------------- drafts
def test_a_draft_is_created_read_and_listed(client: Any, practice: Practice, lab: Lab) -> None:
    kaia = practice.patients["kaia"]
    created = _create(client, practice, lab)
    assert created.status_code == 201, created.text
    draft = created.json()
    assert created.headers["ETag"] == '"1"'
    assert created.headers["Location"] == f"{API}/orders/{draft['id']}"
    assert draft == {
        "id": draft["id"], "patientId": str(kaia), "encounterId": lab.encounter,
        "category": "laboratory", "display": "Hemoglobin A1c", "priority": "routine",
        "status": "draft", "trackingStatus": "draft",
        "code": {"codings": [{"system": LOINC, "code": "4548-4",
                              "display": "Hemoglobin A1c/Hemoglobin.total in Blood"}]},
        "performerName": "Example Reference Laboratory (synthetic)",
        "reason": "Follow-up of type 2 diabetes."}
    read = client("ma").get(f"{API}/orders/{draft['id']}")  # MA reads orders (orders:read)
    assert read.status_code == 200 and read.json() == draft and read.headers["ETag"] == '"1"'
    listed = client("md").get(f"{API}/orders", params={"patientId": str(kaia)})
    assert listed.status_code == 200 and listed.json()["items"] == [draft]
    assert client("md").get(f"{API}/orders", params={
        "patientId": str(kaia), "status": "sent"}).json()["items"] == []
    assert client("md").get(f"{API}/orders", params={
        "patientId": str(kaia), "encounterId": lab.encounter}).json()["items"] == [draft]
    assert [r.patient_id for r in _audited(practice, "phi-write")] == [kaia]
    assert {r.patient_id for r in _audited(practice, "phi-read")} == {kaia}
    stored = _sql(practice, "SELECT s.intent, s.requester_practitioner_id, c.category_code, "
                  "(SELECT a.text FROM clinical.annotation a WHERE a.service_request_id = s.id) "
                  "AS note FROM clinical.service_request s JOIN clinical.service_request_category "
                  "c ON c.service_request_id = s.id WHERE s.id = :i", i=draft["id"])
    assert [(r.intent, r.category_code, r.note) for r in stored] == [
        ("order", "108252007", "Synthetic test order.")]
    assert stored[0].requester_practitioner_id is not None
    imaging = _create(client, practice, lab, testId=lab.chest).json()
    assert (imaging["category"], imaging["display"]) == ("imaging", "Chest X-ray, two views")


def test_a_duplicate_order_needs_a_reason(client: Any, practice: Practice, lab: Lab) -> None:
    _signed(client, practice, lab)
    again = _create(client, practice, lab)
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "duplicate-order"
    assert again.json()["errors"] == [{"in": "body", "pointer": "/testId",
                                       "code": "duplicate-order"}]
    # A draft is not active: a second draft of the chest X-ray is no duplicate.
    assert _create(client, practice, lab, testId=lab.chest).status_code == 201
    assert _create(client, practice, lab, testId=lab.chest).status_code == 201
    override = _create(client, practice, lab,
                       duplicateOverrideReason="The earlier specimen was hemolyzed.")
    assert override.status_code == 201, override.text
    stored = _sql(practice, "SELECT ext_duplicate_override_reason FROM clinical.service_request "
                  "WHERE id = :i", i=override.json()["id"])
    assert stored[0][0] == "The earlier specimen was hemolyzed."
    reasons = [r.reason for r in _audited(practice, "phi-write")]
    assert reasons.count("duplicate-order-override") == 1
    short = _create(client, practice, lab, duplicateOverrideReason="no")
    assert short.status_code == 422


def test_creating_refuses(client: Any, practice: Practice, lab: Lab) -> None:
    assert _create(client, practice, lab, user="ma").status_code == 403  # orders:read only
    assert _create(client, practice, lab, user="fd").status_code == 403
    assert _create(client, practice, lab, priority="whenever").status_code == 422
    assert _create(client, practice, lab, surprise=True).status_code == 422
    assert _create(client, practice, lab, reason="ab").status_code == 422
    missing = client("md").post(f"{API}/orders", json={
        "patientId": str(practice.patients["kaia"]), "encounterId": lab.encounter,
        "testId": lab.a1c, "priority": "routine"})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    assert _create(client, practice, lab, testId=lab.retired).status_code == 404
    assert _create(client, practice, lab, testId=str(uuid.uuid4())).status_code == 404
    assert _create(client, practice, lab, encounterId=str(uuid.uuid4())).status_code == 404
    other = _create(client, practice, lab, patientId=str(practice.patients["marcus"]))
    assert other.status_code == 422 and other.json()["errors"] == [
        {"in": "body", "pointer": "/encounterId", "code": "invalid-reference"}]
    assert _create(client, practice, lab, user="md-b").status_code == 404  # another clinic
    sealed = _create(client, practice, lab, patientId=str(practice.patients["restricted"]))
    assert sealed.status_code == 403 and sealed.json()["code"] == "break-glass-required"
    _sql(practice, "UPDATE clinical.encounter SET status = 'finished', period_end = now() "
         "WHERE id = :e", e=lab.encounter)
    closed = _create(client, practice, lab)
    assert closed.status_code == 422 and closed.json()["errors"] == [
        {"in": "body", "pointer": "/encounterId", "code": "not-allowed-value"}]
    count = _sql(practice, "SELECT count(*) FROM clinical.service_request WHERE tenant_id = :t",
                 t=practice.clinic)
    assert count[0][0] == 0


def test_reading_refuses(client: Any, practice: Practice, lab: Lab,
                         users: dict[str, CurrentUser]) -> None:
    draft = _create(client, practice, lab).json()
    url = f"{API}/orders/{draft['id']}"
    assert client("fd").get(url).status_code == 403
    assert client("md-b").get(url).status_code == 404  # another clinic (RLS)
    assert client("md").get(f"{API}/orders/{uuid.uuid4()}").status_code == 404
    assert client("md").get(f"{API}/orders/not-a-uuid").status_code == 422
    kaia = str(practice.patients["kaia"])
    assert client("fd").get(f"{API}/orders", params={"patientId": kaia}).status_code == 403
    assert client("md-b").get(f"{API}/orders", params={"patientId": kaia}).status_code == 404
    assert client("md").get(f"{API}/orders").status_code == 422  # patientId is required
    assert client("md").get(f"{API}/orders", params={
        "patientId": kaia, "status": "lost"}).status_code == 422
    # A restricted chart's order: break-glass first (D37).
    sealed_visit = _visit(practice, users["md"], "restricted")
    [test] = _in_clinic(practice, lambda s: SqlOrderRepository().tests(
        s, query=None, category=None, limit=1, offset=0, test_id=UUID(lab.a1c)), user=lab.md)
    practitioner = _sql(practice, "SELECT practitioner_id FROM admin.app_user WHERE id = :u",
                        u=lab.md.id)[0][0]
    sealed_id = _in_clinic(practice, lambda s: SqlOrderRepository().create_draft(s, DraftIn(
        patient_id=practice.patients["restricted"], encounter_id=UUID(sealed_visit), test=test,
        priority="routine", requester_practitioner_id=practitioner, reason=None,
        note_to_performer=None, duplicate_override_reason=None), lab.md.id), user=lab.md)
    for response in (client("md").get(f"{API}/orders/{sealed_id}"),
                     client("md").get(f"{API}/orders", params={
                         "patientId": str(practice.patients["restricted"])}),
                     _sign(client, str(sealed_id))):
        assert response.status_code == 403 and response.json()["code"] == "break-glass-required"


def test_an_order_from_another_facility_is_read_but_not_changed(
        client: Any, practice: Practice, lab: Lab) -> None:
    """D138: the whole chart is read at any facility of the clinic (2); changes stay with the
    user's own facilities (2a)."""
    draft = _create(client, practice, lab).json()
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.other_facility, e=lab.encounter)
    url = f"{API}/orders/{draft['id']}"
    assert client("md").get(url).status_code == 200
    kaia = str(practice.patients["kaia"])
    listed = client("md").get(f"{API}/orders", params={"patientId": kaia,
                                                       "encounterId": lab.encounter})
    assert listed.status_code == 200, listed.text
    assert [o["id"] for o in listed.json()["items"]] == [draft["id"]]
    assert _sign(client, draft["id"]).status_code == 404
    assert client("md").post(f"{url}/entered-in-error", json={"reason": "Wrong patient."},
                             headers={"If-Match": '"1"', **_key()}).status_code == 404
    assert _sql(practice, "SELECT status FROM clinical.service_request WHERE id = :o",
                o=draft["id"])[0][0] == "draft"


# ------------------------------------------------------------------------ sign and send
def test_sign_and_send_queues_the_lab_order_in_the_same_transaction(
        client: Any, practice: Practice, lab: Lab) -> None:
    kaia = practice.patients["kaia"]
    draft = _create(client, practice, lab).json()
    assert _sign(client, draft["id"], etag=None).status_code == 428
    stale = _sign(client, draft["id"], '"7"')
    assert stale.status_code == 412 and stale.headers["ETag"] == '"1"'
    assert _outbox(practice) == []  # a refused signature queues nothing

    key = _key()
    signed = _sign(client, draft["id"], '"1"', key)
    assert signed.status_code == 200, signed.text
    body = signed.json()
    assert signed.headers["ETag"] == '"2"'
    assert (body["status"], body["trackingStatus"]) == ("active", "ordered")
    assert body["orderedBy"]["displayName"] == "Avery401 Lindqvist58"
    assert body["orderedAt"] and body["trackingUpdatedAt"] == body["orderedAt"]
    again = _sign(client, draft["id"], '"1"', key)  # the same key: the stored answer, once
    assert again.status_code == 200 and again.json() == body

    [message] = _outbox(practice)
    assert (message.payload, message.message_type, message.ordering_key, message.status) == (
        {"orderId": draft["id"], "orderControl": "NW"}, "ORM^O01", f"order:{draft['id']}",
        "queued")
    prov = _sql(practice, "SELECT p.activity_code, s.data_sha256 FROM clinical.provenance p "
                "LEFT JOIN clinical.provenance_signature s ON s.provenance_id = p.id "
                "WHERE p.target_id = :r", r=draft["id"])
    assert [p.activity_code for p in prov] == ["LA"] and len(prov[0].data_sha256) == 64
    assert _events(practice, draft["id"]) == ["ordered"]
    assert {r.patient_id for r in _audited(practice, "sign")} == {kaia}
    refused = _sign(client, draft["id"], '"2"')
    assert refused.status_code == 409 and refused.json()["currentState"] == "active"

    # Built from the tables at send time, in the LabOrder shape (as shri_app here; the worker's
    # own role needs Anand's grants, see test_the_whole_loop_through_the_worker).
    message_body = _in_clinic(practice, lambda s: partner_bridge.build(
        s, UUID(draft["id"]), "NW", now=dt.datetime.now(dt.UTC)))
    assert errors(LAB_ORDER, message_body) == []
    assert message_body["patient"] == {"name": {"family": "Lindgren118", "given": ["Kaia401"]},
                                       "birthDate": "1984-03-09", "sex": "female"}
    assert message_body["test"] == {"loinc": "4548-4", "name": "Hemoglobin A1c",
                                    "performerTestCode": "SIM-A1C"}
    assert message_body["performer"] == {"code": "SIM-LAB",
                                         "name": "Example Reference Laboratory (synthetic)"}
    assert message_body["orderingProvider"]["name"] == {"family": "Lindqvist58",
                                                        "given": ["Avery401"]}
    assert message_body["noteToPerformer"] == "Synthetic test order."


def test_signing_without_a_lab_connection_changes_nothing(client: Any, practice: Practice,
                                                          lab: Lab) -> None:
    """No lab connection: 503, and the order stays a draft (one transaction)."""
    _sql(practice, "UPDATE admin.integration_endpoint SET is_active = false "
         "WHERE tenant_id = :t AND kind = 'lab'", t=practice.clinic)
    draft = _create(client, practice, lab).json()
    refused = _sign(client, draft["id"])
    assert refused.status_code == 503
    after = client("md").get(f"{API}/orders/{draft['id']}")
    assert after.json()["status"] == "draft" and after.headers["ETag"] == '"1"'
    assert _events(practice, draft["id"]) == []


def test_signing_refuses(client: Any, practice: Practice, lab: Lab) -> None:
    draft = _create(client, practice, lab).json()
    assert _sign(client, draft["id"], user="ma").status_code == 403
    assert _sign(client, draft["id"], user="md-b").status_code == 404
    assert _sign(client, str(uuid.uuid4())).status_code == 404
    assert client("md").post(f"{API}/orders/x/sign-and-send", headers={
        "If-Match": '"1"', **_key()}).status_code == 422
    missing = client("md").post(f"{API}/orders/{draft['id']}/sign-and-send",
                                headers={"If-Match": '"1"'})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"


def test_the_send_hooks_move_the_order_as_the_worker(client: Any, practice: Practice,
                                                     lab: Lab) -> None:
    """The worker's hooks, as shri_integration: the lab took it (sent); a second delivery or a
    cancel's delivery changes nothing; a new order given up on is error."""
    order = _signed(client, practice, lab)
    payload = {"orderId": order["id"], "orderControl": "NW"}
    assert _as_worker(practice, lambda s: partner_bridge.sent_lab_order(s, payload, "SIM-LAB-1"))
    assert not _as_worker(practice,
                          lambda s: partner_bridge.sent_lab_order(s, payload, "SIM-LAB-2"))
    shown = client("md").get(f"{API}/orders/{order['id']}")
    assert shown.json()["trackingStatus"] == "sent"
    assert shown.headers["ETag"] == order["etag"]  # the order itself didn't change
    assert _events(practice, order["id"]) == ["ordered", "sent"]

    other = _signed(client, practice, lab, testId=lab.chest)
    dead = {"orderId": other["id"], "orderControl": "NW"}
    assert _as_worker(practice, lambda s: partner_bridge.dead_lab_order(s, dead, "timeout"))
    assert client("md").get(f"{API}/orders/{other['id']}").json()["trackingStatus"] == "error"
    assert _events(practice, other["id"]) == ["ordered", "error"]
    listed = client("md").get(f"{API}/orders", params={
        "patientId": str(practice.patients["kaia"]), "status": "error"}).json()["items"]
    assert [i["id"] for i in listed] == [other["id"]]


# ------------------------------------------------------------------- cancel, mistakes
def test_cancelling_a_sent_order_queues_a_cancel_to_the_lab(client: Any, practice: Practice,
                                                            lab: Lab) -> None:
    order = _signed(client, practice, lab)
    payload = {"orderId": order["id"], "orderControl": "NW"}
    _as_worker(practice, lambda s: partner_bridge.sent_lab_order(s, payload, "SIM-LAB-1"))
    url = f"{API}/orders/{order['id']}/cancel"
    reason = {"reason": "Result already available from an outside lab."}
    assert client("md").post(url, json=reason, headers=_key()).status_code == 428
    assert client("ma").post(url, json=reason, headers={
        "If-Match": order["etag"], **_key()}).status_code == 403
    assert client("md-b").post(url, json=reason, headers={
        "If-Match": order["etag"], **_key()}).status_code == 404
    assert client("md").post(url, json={"reason": "no"}, headers={
        "If-Match": order["etag"], **_key()}).status_code == 422
    stale = client("md").post(url, json=reason, headers={"If-Match": '"9"', **_key()})
    assert stale.status_code == 412 and stale.headers["ETag"] == order["etag"]

    cancelled = client("md").post(url, json=reason, headers={"If-Match": order["etag"],
                                                             **_key()})
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert (body["status"], body["trackingStatus"], body["cancelReason"]) == (
        "revoked", "cancelled", "Result already available from an outside lab.")
    outbox = _outbox(practice)
    assert [(m.payload["orderControl"], m.ordering_key) for m in outbox] == [
        ("NW", f"order:{order['id']}"), ("CA", f"order:{order['id']}")]
    message = _in_clinic(practice, lambda s: partner_bridge.build(
        s, UUID(order["id"]), "CA", now=dt.datetime.now(dt.UTC)))
    assert errors(LAB_ORDER, message) == []
    assert message["cancelReason"] == "Result already available from an outside lab."
    # Its delivery changes nothing: the order is already cancelled.
    ca = {"orderId": order["id"], "orderControl": "CA"}
    assert not _as_worker(practice, lambda s: partner_bridge.sent_lab_order(s, ca, "SIM-LAB-3"))
    assert _events(practice, order["id"]) == ["ordered", "sent", "cancelled"]
    again = client("md").post(url, json=reason, headers={"If-Match": cancelled.headers["ETag"],
                                                         **_key()})
    assert again.status_code == 409 and again.json()["currentState"] == "revoked"
    assert client("md").get(f"{API}/orders", params={
        "patientId": str(practice.patients["kaia"]),
        "status": "cancelled"}).json()["items"][0]["id"] == order["id"]
    prov = _sql(practice, "SELECT activity_code, reason_text FROM clinical.provenance "
                "WHERE target_id = :r ORDER BY recorded", r=order["id"])
    assert [(p.activity_code, p.reason_text) for p in prov] == [
        ("LA", None), ("ABORT", "Result already available from an outside lab.")]


def test_an_order_cancelled_before_it_is_sent_never_reaches_the_lab(
        client: Any, practice: Practice, lab: Lab) -> None:
    order = _signed(client, practice, lab)
    cancelled = client("md").post(f"{API}/orders/{order['id']}/cancel",
                                  json={"reason": "Ordered on the wrong visit."},
                                  headers={"If-Match": order["etag"], **_key()})
    assert cancelled.status_code == 200, cancelled.text
    assert [m.payload["orderControl"] for m in _outbox(practice)] == ["NW"]  # no CA
    with pytest.raises(partner_bridge.MessageNotBuildable) as refused:
        _in_clinic(practice, lambda s: partner_bridge.build(
            s, UUID(order["id"]), "NW", now=dt.datetime.now(dt.UTC)))
    assert refused.value.code == "order-cancelled"


def test_drafts_are_cancelled_by_entered_in_error(client: Any, practice: Practice,
                                                  lab: Lab) -> None:
    draft = _create(client, practice, lab).json()
    cancel = client("md").post(f"{API}/orders/{draft['id']}/cancel",
                               json={"reason": "Not needed."},
                               headers={"If-Match": '"1"', **_key()})
    assert cancel.status_code == 409 and cancel.json()["currentState"] == "draft"
    url = f"{API}/orders/{draft['id']}/entered-in-error"
    wrong = {"reason": "Picked the wrong test."}
    assert client("fd").post(url, json=wrong, headers={
        "If-Match": '"1"', **_key()}).status_code == 403
    assert client("md-b").post(url, json=wrong, headers={
        "If-Match": '"1"', **_key()}).status_code == 404
    assert client("md").post(url, json={"reason": ""}, headers={
        "If-Match": '"1"', **_key()}).status_code == 422
    assert client("md").post(url, json=wrong, headers=_key()).status_code == 428
    marked = client("md").post(url, json=wrong, headers={"If-Match": '"1"', **_key()})
    assert marked.status_code == 200, marked.text
    assert (marked.json()["status"], marked.json()["trackingStatus"]) == ("entered-in-error",
                                                                          "draft")
    assert client("md").get(f"{API}/orders", params={
        "patientId": str(practice.patients["kaia"])}).json()["items"] == []  # left out
    prov = _sql(practice, "SELECT activity_code, reason_text FROM clinical.provenance "
                "WHERE target_id = :r", r=draft["id"])
    assert [(p.activity_code, p.reason_text) for p in prov] == [("NULLIFY",
                                                                 "Picked the wrong test.")]
    signed = _signed(client, practice, lab, testId=lab.chest)
    refused = client("md").post(f"{API}/orders/{signed['id']}/entered-in-error", json=wrong,
                                headers={"If-Match": signed["etag"], **_key()})
    assert refused.status_code == 409 and refused.json()["currentState"] == "active"
    rows = _sql(practice, "SELECT count(*) FROM clinical.service_request WHERE tenant_id = :t",
                t=practice.clinic)
    assert rows[0][0] == 2  # nothing deleted (D14)


# ------------------------------------------------------------- aiChartAnswerId (D127, #492)
def _answer(practice: Practice, user: CurrentUser, patient: UUID) -> str:
    """A synthetic Copilot answer by `user` about `patient`."""
    request, suggestion = uuid.uuid4(), uuid.uuid4()
    _sql(practice, "INSERT INTO admin.ai_request (id, tenant_id, feature, status, user_id, "
         "patient_id, pipeline_version) VALUES (:r, :t, 'chart-summary', 'completed', :u, :p, "
         "'gateway/2')", r=request, t=practice.clinic, u=user.id, p=patient)
    _sql(practice, "INSERT INTO admin.ai_suggestion (id, tenant_id, ai_request_id, feature, "
         "patient_id, target_resource_type, content, confidence, rationale) VALUES (:s, :t, :r, "
         "'chart-summary', :p, 'ChartAnswer', '{}'::jsonb, 'medium', 'Synthetic answer.')",
         s=suggestion, t=practice.clinic, r=request, p=patient)
    return str(suggestion)


def test_a_suggested_order_is_a_draft_only_md_or_app_confirms(
        client: Any, practice: Practice, lab: Lab, users: dict[str, CurrentUser]) -> None:
    kaia = practice.patients["kaia"]
    answer = _answer(practice, users["md"], kaia)
    created = _create(client, practice, lab, aiChartAnswerId=answer)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "draft"  # never signed or sent on its own
    reasons = [r.reason for r in _audited(practice, "phi-write")]
    assert "confirms-ai-suggestion" in reasons
    refused = _create(client, practice, lab, user="rn", aiChartAnswerId=answer)
    assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"


def test_a_suggested_order_needs_the_callers_own_answer_about_the_patient(
        client: Any, practice: Practice, lab: Lab, users: dict[str, CurrentUser]) -> None:
    kaia = practice.patients["kaia"]
    others = [_answer(practice, users["rn"], kaia), str(uuid.uuid4()),
              _answer(practice, users["md"], next(p for n, p in practice.patients.items()
                                                  if n != "kaia"))]
    for answer in others:  # another clinician's, an unknown one, another patient's
        refused = _create(client, practice, lab, aiChartAnswerId=answer)
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"][0] == {"in": "body", "pointer": "/aiChartAnswerId",
                                               "code": "invalid-reference"}
