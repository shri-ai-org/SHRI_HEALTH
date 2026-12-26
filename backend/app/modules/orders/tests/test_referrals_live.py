"""Outbound referrals against a live database, as shri_app, with nothing replaced but the
sign-in: core's tenant_db, idempotency, audit and restricted-chart check. The practice, users
and client are scheduling's live fixtures (clinic A with facilities A1 and A2 and synthetic
patients, and a clinic B); md is linked to a practitioner of its own (Dr. Rowan310
Sorensen77), and Kaia401 has a visit in progress at A1. Synthetic data only.
"""

# ruff: noqa: F811 (scheduling's live fixtures are parameters here)
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.medications.tests.transit import without_openbao
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_orders_live import _audited, _key, _visit

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
NUCC = "http://nucc.org/provider-taxonomy"
DOCTOR = "Dr. Rowan310 Sorensen77"


@pytest.fixture(autouse=True)
def _transit(client: Any) -> None:
    """A retry's replay needs Transit: the real OpenBao where configured, else a stand-in."""
    without_openbao(client("md").app)


@pytest.fixture
def visit(practice: Practice, users: dict[str, CurrentUser]) -> str:
    return _visit(practice, users["md"])


def _create(client: Any, practice: Practice, visit: str | None, user: str = "md",
            key: dict[str, str] | None = None, **extra: Any) -> Any:
    body = {"patientId": str(practice.patients["kaia"]), "specialty": "207RE0101X",
            "reason": "Type 2 diabetes not at goal on two agents.", "urgency": "routine",
            **({"encounterId": visit} if visit else {}), **extra}
    return client(user).post(f"{API}/referrals", json=body, headers=key or _key())


def _move(client: Any, referral_id: str, status: str, etag: str | None = '"1"',
          note: str | None = None, user: str = "md", key: dict[str, str] | None = None) -> Any:
    body = {"status": status, **({"note": note} if note is not None else {})}
    headers = {**(key or _key()), **({"If-Match": etag} if etag else {})}
    return client(user).post(f"{API}/referrals/{referral_id}/status", json=body,
                             headers=headers)


def _list(client: Any, user: str = "md", **params: str) -> Any:
    return client(user).get(f"{API}/referrals", params=params)


def _count(practice: Practice) -> int:
    rows = _sql(practice, "SELECT count(*) FROM clinical.service_request WHERE tenant_id = :t",
                t=practice.clinic)
    found: int = rows[0][0]
    return found


def _care_team(practice: Practice, user: CurrentUser) -> None:
    _sql(practice, "INSERT INTO admin.care_team_member (id, tenant_id, patient_id, user_id, "
         "role_code, period_start) VALUES (gen_random_uuid(), :t, :p, :u, 'PCP', "
         "current_date - 30)", t=practice.clinic, p=practice.patients["restricted"], u=user.id)


# ------------------------------------------------------------------------------ creating
def test_a_referral_is_created_signed_and_listed(client: Any, practice: Practice,
                                                 visit: str) -> None:
    kaia = str(practice.patients["kaia"])
    key = _key()
    created = _create(client, practice, visit, key=key,
                      note="Synthetic note for the specialist.")
    assert created.status_code == 201, created.text
    referral = created.json()
    assert created.headers["ETag"] == '"1"'
    assert created.headers["Location"] == f"{API}/referrals/{referral['id']}"
    assert referral == {
        "id": referral["id"], "patientId": kaia, "encounterId": visit,
        "specialty": {"codings": [{"system": NUCC, "code": "207RE0101X",
                                   "display": "Endocrinology, Diabetes & Metabolism"}],
                      "text": "Endocrinology"},
        "reason": "Type 2 diabetes not at goal on two agents.", "urgency": "routine",
        "status": "sent", "referredAt": referral["referredAt"],
        "referredBy": {"id": referral["referredBy"]["id"], "displayName": DOCTOR},
        "note": "Synthetic note for the specialist.", "version": '"1"'}
    again = _create(client, practice, visit, key=key,
                    note="Synthetic note for the specialist.")  # the same key: stored answer
    assert again.status_code == 201 and again.json() == referral
    assert _count(practice) == 1

    [stored] = _sql(practice, "SELECT s.status, s.intent, s.priority, s.code_code, "
                    "s.performer_type_code, s.ext_fulfillment_status, c.category_code, "
                    "(SELECT a.text FROM clinical.annotation a WHERE a.service_request_id = s.id)"
                    " AS note FROM clinical.service_request s JOIN "
                    "clinical.service_request_category c ON c.service_request_id = s.id "
                    "WHERE s.id = :i", i=referral["id"])
    assert tuple(stored) == ("active", "order", "routine", "3457005", "207RE0101X", "not-sent",
                             "3457005", "Synthetic note for the specialist.")
    prov = _sql(practice, "SELECT p.activity_code, p.target_version_id, s.data_sha256 "
                "FROM clinical.provenance p LEFT JOIN clinical.provenance_signature s "
                "ON s.provenance_id = p.id WHERE p.target_id = :r", r=referral["id"])
    assert [(p.activity_code, p.target_version_id) for p in prov] == [("LA", 1)]
    assert len(prov[0].data_sha256) == 64
    assert [r.patient_id for r in _audited(practice, "sign")] == [practice.patients["kaia"]]

    by_patient = _list(client, "ma", patientId=kaia)  # MA reads (orders:read)
    assert by_patient.status_code == 200 and by_patient.json()["items"] == [referral]
    assert _list(client, patientId=kaia, status="scheduled").json()["items"] == []
    assert _list(client).json()["items"] == [referral]  # the referrals md signed
    assert _list(client, "ma").json() == {"items": []}  # MA signed none
    assert client("md").get(f"{API}/orders", params={"patientId": kaia}).json()["items"] == []
    assert {r.patient_id for r in _audited(practice, "phi-read")} == {
        practice.patients["kaia"], None}  # MA's empty list names nobody

    no_visit = _create(client, practice, None, specialty="225100000X", urgency="asap")
    assert no_visit.status_code == 201, no_visit.text
    assert "encounterId" not in no_visit.json() and "note" not in no_visit.json()
    assert no_visit.json()["specialty"]["text"] == "Physical therapy"
    first = _list(client, limit="1")
    second = _list(client, limit="1", cursor=first.json()["nextCursor"])
    assert [i["id"] for i in first.json()["items"] + second.json()["items"]] == [
        no_visit.json()["id"], referral["id"]] and "nextCursor" not in second.json()


def test_creating_a_referral_refuses(client: Any, practice: Practice, visit: str,
                                     users: dict[str, CurrentUser]) -> None:
    for user in ("rn", "ma", "fd"):  # no orders:sign-and-send
        denied = _create(client, practice, visit, user=user)
        assert denied.status_code == 403 and denied.json()["code"] == "permission-denied"
    assert _create(client, practice, visit, specialty="207Q00000X").status_code == 422
    assert _create(client, practice, visit, urgency="stat").status_code == 422
    assert _create(client, practice, visit, reason="ab").status_code == 422
    assert _create(client, practice, visit, reason="  a  ").status_code == 422  # trimmed
    assert _create(client, practice, visit, note="x" * 501).status_code == 422
    assert _create(client, practice, visit, surprise=True).status_code == 422
    missing = client("md").post(f"{API}/referrals", json={
        "patientId": str(practice.patients["kaia"]), "specialty": "207N00000X",
        "reason": "Changing mole.", "urgency": "routine"})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    assert _create(client, practice, str(uuid.uuid4())).status_code == 404
    other = _create(client, practice, visit, patientId=str(practice.patients["marcus"]))
    assert other.status_code == 422 and other.json()["errors"] == [
        {"in": "body", "pointer": "/encounterId", "code": "invalid-reference"}]
    assert _create(client, practice, visit, user="md-b").status_code == 404  # another clinic
    assert _create(client, practice, None, patientId=str(uuid.uuid4())).status_code == 404
    elsewhere = _visit(practice, users["md"], "marcus")
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.other_facility, e=elsewhere)
    assert _create(client, practice, elsewhere,  # a visit at a facility not the user's
                   patientId=str(practice.patients["marcus"])).status_code == 404
    sealed = _create(client, practice, None, patientId=str(practice.patients["restricted"]))
    assert sealed.status_code == 403 and sealed.json()["code"] == "break-glass-required"
    assert _count(practice) == 0


# ---------------------------------------------------------------------------- moving on
def test_a_referral_moves_from_sent_to_scheduled_to_completed(
        client: Any, practice: Practice, visit: str) -> None:
    referral = _create(client, practice, visit, note="Synthetic first note.").json()
    rid = referral["id"]
    assert _move(client, rid, "scheduled", etag=None).status_code == 428
    stale = _move(client, rid, "scheduled", etag='"9"')
    assert stale.status_code == 412 and stale.headers["ETag"] == '"1"'
    early = _move(client, rid, "completed")
    assert early.status_code == 409 and early.json()["code"] == "invalid-state-transition"
    assert early.json()["currentState"] == "sent"

    key = _key()
    scheduled = _move(client, rid, "scheduled", note="Seen on 2 December.", key=key)
    assert scheduled.status_code == 200, scheduled.text
    body = scheduled.json()
    assert scheduled.headers["ETag"] == '"2"' and body["version"] == '"2"'
    assert (body["status"], body["note"]) == ("scheduled", "Seen on 2 December.")
    assert body["statusUpdatedAt"] and body["referredAt"] == referral["referredAt"]
    replay = _move(client, rid, "scheduled", note="Seen on 2 December.", key=key)
    assert replay.status_code == 200 and replay.json() == body
    twice = _move(client, rid, "scheduled", etag='"2"')
    assert twice.status_code == 409 and twice.json()["currentState"] == "scheduled"

    completed = _move(client, rid, "completed", etag='"2"')
    assert completed.status_code == 200, completed.text
    done = completed.json()
    assert (done["status"], done["note"], done["version"]) == (
        "completed", "Seen on 2 December.", '"3"')  # the latest note stays
    late = _move(client, rid, "cancelled", etag='"3"', note="Too late to cancel.")
    assert late.status_code == 409 and late.json()["currentState"] == "completed"
    assert _list(client, patientId=str(practice.patients["kaia"]),
                 status="completed").json()["items"] == [done]

    events = _sql(practice, "SELECT fulfillment_status, note, user_id FROM "
                  "admin.service_request_status_event WHERE service_request_id = :r "
                  "ORDER BY occurred_at, created_at", r=rid)
    assert [(e.fulfillment_status, e.note) for e in events] == [
        ("acknowledged", "Seen on 2 December."), ("completed", None)]  # acknowledged: stand-in
    assert all(e.user_id is not None for e in events)
    prov = _sql(practice, "SELECT activity_code, target_version_id FROM clinical.provenance "
                "WHERE target_id = :r ORDER BY recorded, target_version_id", r=rid)
    assert [(p.activity_code, p.target_version_id) for p in prov] == [
        ("LA", 1), ("UPDATE", 2), ("UPDATE", 3)]
    assert [r.patient_id for r in _audited(practice, "phi-write")] == [
        practice.patients["kaia"]] * 2


def test_cancelling_a_referral_needs_a_note(client: Any, practice: Practice,
                                            visit: str) -> None:
    rid = _create(client, practice, visit).json()["id"]
    for note in (None, "   "):
        unexplained = _move(client, rid, "cancelled", note=note)
        assert unexplained.status_code == 422, unexplained.text
        assert unexplained.json()["errors"] == [
            {"in": "body", "pointer": "/note", "code": "required"}]
    cancelled = _move(client, rid, "cancelled", note="The patient chose to wait.")
    assert cancelled.status_code == 200, cancelled.text
    assert (cancelled.json()["status"], cancelled.json()["note"]) == (
        "cancelled", "The patient chose to wait.")
    [stored] = _sql(practice, "SELECT status, ext_cancel_reason FROM clinical.service_request "
                    "WHERE id = :r", r=rid)
    assert tuple(stored) == ("revoked", "The patient chose to wait.")
    prov = _sql(practice, "SELECT activity_code, reason_text FROM clinical.provenance "
                "WHERE target_id = :r ORDER BY target_version_id", r=rid)
    assert [(p.activity_code, p.reason_text) for p in prov] == [
        ("LA", None), ("ABORT", "The patient chose to wait.")]
    again = _move(client, rid, "scheduled", etag='"2"')
    assert again.status_code == 409 and again.json()["currentState"] == "cancelled"
    # A scheduled referral may be cancelled too.
    other = _create(client, practice, visit, specialty="207RC0000X").json()["id"]
    assert _move(client, other, "scheduled").status_code == 200
    assert _move(client, other, "cancelled", etag='"2"',
                 note="Seen elsewhere.").json()["status"] == "cancelled"
    assert _count(practice) == 2  # nothing deleted (D14)


def test_moving_a_referral_refuses(client: Any, practice: Practice, visit: str) -> None:
    rid = _create(client, practice, visit).json()["id"]
    for user in ("rn", "ma", "fd"):
        denied = _move(client, rid, "scheduled", user=user)
        assert denied.status_code == 403 and denied.json()["code"] == "permission-denied"
    assert _move(client, rid, "scheduled", user="md-b").status_code == 404  # another clinic
    assert _move(client, str(uuid.uuid4()), "scheduled").status_code == 404
    assert _move(client, rid, "sent").status_code == 422
    assert client("md").post(f"{API}/referrals/{rid}/status", json={
        "status": "scheduled", "surprise": 1}, headers={"If-Match": '"1"', **_key()}
    ).status_code == 422
    assert client("md").post(f"{API}/referrals/not-a-uuid/status", json={
        "status": "scheduled"}, headers={"If-Match": '"1"', **_key()}).status_code == 422
    missing = client("md").post(f"{API}/referrals/{rid}/status", json={"status": "scheduled"},
                                headers={"If-Match": '"1"'})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    # A referral made in a visit at a facility that is not the user's: not moved (writes stay
    # with the user's facilities, D138 (2a)) and not on their sent list across patients, but
    # shown in the patient's own list (the whole chart, D138 (2)).
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.other_facility, e=visit)
    assert _move(client, rid, "scheduled").status_code == 404
    assert _list(client).json()["items"] == []
    assert [i["id"] for i in _list(client, patientId=str(practice.patients["kaia"])).json()[
        "items"]] == [rid]
    # None of the refusals changed it.
    assert _sql(practice, "SELECT status FROM clinical.service_request WHERE id = :r",
                r=rid)[0][0] == "active"


def test_listing_refuses(client: Any, practice: Practice) -> None:
    kaia = str(practice.patients["kaia"])
    assert _list(client, "fd").status_code == 403
    assert _list(client, "none").status_code == 403
    assert _list(client, "md-b", patientId=kaia).status_code == 404  # another clinic
    assert _list(client, patientId=str(uuid.uuid4())).status_code == 404
    assert _list(client, status="lost").status_code == 422
    assert _list(client, patientId="not-a-uuid").status_code == 422
    bad = _list(client, cursor="bm9wZQ")
    assert bad.status_code == 400 and bad.json()["code"] == "invalid-cursor"


# --------------------------------------------------------------------- restricted charts
def test_restricted_charts_need_the_care_team_or_a_grant(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    sealed = str(practice.patients["restricted"])
    _care_team(practice, users["md"])  # on the care team: no break-glass (D37)
    created = _create(client, practice, None, patientId=sealed)
    assert created.status_code == 201, created.text
    rid = created.json()["id"]
    assert [i["id"] for i in _list(client, patientId=sealed).json()["items"]] == [rid]
    assert [i["id"] for i in _list(client).json()["items"]] == [rid]

    _sql(practice, "UPDATE admin.care_team_member SET period_start = current_date - 30, "
         "period_end = current_date - 1 WHERE patient_id = :p", p=sealed)
    for refused in (_list(client, patientId=sealed), _move(client, rid, "scheduled"),
                    _create(client, practice, None, patientId=sealed)):
        assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"
    assert _list(client).json()["items"] == []  # left out of the user's own list

    now = dt.datetime.now(dt.UTC)
    _sql(practice, "INSERT INTO audit.break_glass_access (id, tenant_id, patient_id, user_id, "
         "reason_code, granted_at, expires_at) VALUES (gen_random_uuid(), :t, :p, :u, "
         "'emergency-care', :g, :e)", t=practice.clinic, p=sealed, u=users["md"].id,
         g=now - dt.timedelta(minutes=1), e=now + dt.timedelta(hours=4))
    assert [i["id"] for i in _list(client).json()["items"]] == [rid]
    assert _move(client, rid, "scheduled").status_code == 200
    rows = _sql(practice, "SELECT purpose_of_use FROM audit.audit_event WHERE tenant_id = :t "
                "AND category = 'phi-read' AND patient_id = :p ORDER BY id DESC LIMIT 1",
                t=practice.clinic, p=sealed)
    assert rows[0][0] == "ETREAT"  # shown through the grant
