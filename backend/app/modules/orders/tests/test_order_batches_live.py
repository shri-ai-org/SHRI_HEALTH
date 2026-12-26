"""applyOrderSet, getOrderBatch and signAndSendOrderBatch against a live database (D135; #635
W2): the real app as shri_app, scheduling's practice and users, and the orders tests' simulated
lab. Applying makes one draft per chosen item, all or none; signing signs and sends them all
once, all or none. Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_order_sets_live import _set
from .test_orders_live import Lab, _audited, _create, _key, _outbox, _sign, _visit
from .test_orders_live import _transit as _transit  # noqa: F401 (autouse fixture)
from .test_orders_live import lab as lab  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _item(practice: Practice, set_id: str, sequence: int, kind: str, *,
          test: str | None = None, priority: str = "routine", reason: str | None = None,
          instruction: str | None = None, specialty: str | None = None) -> str:
    item_id = str(uuid.uuid4())
    _sql(practice, """
        INSERT INTO admin.order_set_item (id, tenant_id, order_set_id, sequence, kind,
            compendium_test_id, referral_specialty, instruction, default_priority,
            default_reason, selected_by_default)
        VALUES (:id, :t, :s, :seq, :kind, :test, :specialty, :instruction, :priority,
                :reason, true)
    """, id=item_id, t=practice.clinic, s=set_id, seq=sequence, kind=kind, test=test,
         specialty=specialty, instruction=instruction, priority=priority, reason=reason)
    return item_id


class Workup:
    def __init__(self, practice: Practice, lab: Lab) -> None:
        self.set = _set(practice, "Diabetes follow-up")
        self.a1c = _item(practice, self.set, 1, "laboratory", test=lab.a1c,
                         reason="Follow-up of type 2 diabetes.")
        self.chest = _item(practice, self.set, 2, "imaging", test=lab.chest)
        self.nurse = _item(practice, self.set, 3, "nurse-communication",
                           instruction="Check blood glucose before the visit ends.")
        self.referral = _item(practice, self.set, 4, "referral", specialty="207RE0101X")


@pytest.fixture
def workup(practice: Practice, lab: Lab) -> Workup:
    return Workup(practice, lab)


def _apply(client: Any, practice: Practice, lab: Lab, set_id: str, items: list[Any], *,
           user: str = "md", patient: str = "kaia", encounter: str | None = None,
           key: dict[str, str] | None = None) -> Any:
    body = {"patientId": str(practice.patients[patient]),
            "encounterId": encounter or lab.encounter, "items": items}
    return client(user).post(f"{API}/order-sets/{set_id}/apply", json=body,
                             headers=_key() if key is None else key)


def _sign_batch(client: Any, batch_id: str, etag: str | None = '"1"', user: str = "md") -> Any:
    headers = {**_key(), **({"If-Match": etag} if etag else {})}
    return client(user).post(f"{API}/order-batches/{batch_id}/sign-and-send", headers=headers)


def _batches(practice: Practice) -> list[Any]:
    found: list[Any] = _sql(practice, "SELECT id, status FROM admin.order_batch "
                            "WHERE tenant_id = :t", t=practice.clinic)
    return found


def _drafts(practice: Practice) -> int:
    return int(_sql(practice, "SELECT count(*) FROM clinical.service_request "
                    "WHERE tenant_id = :t AND status = 'draft'", t=practice.clinic)[0][0])


# --------------------------------------------------------------------------------- apply
def test_applying_a_set_makes_one_draft_per_chosen_item(
        client: Any, practice: Practice, lab: Lab, workup: Workup) -> None:
    made = _apply(client, practice, lab, workup.set, [
        {"itemId": workup.a1c, "priority": "stat"}, {"itemId": workup.chest}])
    assert made.status_code == 201, made.text
    batch = made.json()
    assert made.headers["Location"] == f"{API}/order-batches/{batch['id']}"
    assert made.headers["ETag"] == '"1"'
    assert batch["status"] == "draft" and batch["orderSetId"] == workup.set
    assert batch["patientId"] == str(practice.patients["kaia"])
    assert batch["createdBy"]["id"] == str(lab.md.id) and "signedAt" not in batch
    a1c, chest = batch["orders"]
    assert (a1c["category"], a1c["priority"], a1c["status"]) == ("laboratory", "stat", "draft")
    assert a1c["reason"] == "Follow-up of type 2 diabetes."  # the item's default
    assert (chest["category"], chest["priority"]) == ("imaging", "routine")
    assert _sql(practice, "SELECT count(*) FROM admin.order_batch_order WHERE order_batch_id "
                "= :b", b=batch["id"])[0][0] == 2  # the nurse and referral items: not chosen
    assert (practice.patients["kaia"], "create") in [
        (r.patient_id, r.action) for r in _audited(practice, "phi-write")]
    read = client("md").get(f"{API}/order-batches/{batch['id']}")
    assert read.status_code == 200 and read.json() == batch
    assert read.headers["ETag"] == '"1"'


def test_applying_refuses_and_writes_nothing(client: Any, practice: Practice, lab: Lab,
                                             workup: Workup,
                                             users: dict[str, CurrentUser]) -> None:
    one = [{"itemId": workup.a1c}]
    assert _apply(client, practice, lab, workup.set, one, user="fd").status_code == 403
    assert _apply(client, practice, lab, workup.set, one, user="md-b").status_code == 404
    assert _apply(client, practice, lab, str(uuid.uuid4()), one).status_code == 404
    assert _apply(client, practice, lab, workup.set, one, encounter=str(uuid.uuid4())
                  ).status_code == 404
    missing = _apply(client, practice, lab, workup.set, one, key={})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    for items, pointer, code in (
            ([], None, None),
            ([{"itemId": str(uuid.uuid4())}], "/items/0/itemId", "invalid-reference"),
            ([{"itemId": workup.a1c}, {"itemId": workup.a1c}], "/items/1/itemId",
             "conflicting-fields"),
            ([{"itemId": workup.a1c}, {"itemId": workup.nurse}], "/items/1/itemId",
             "not-allowed-value"),
            ([{"itemId": workup.referral}], "/items/0/itemId", "not-allowed-value"),
            ([{"itemId": workup.a1c, "priority": "whenever"}], None, None),
            ([{"itemId": workup.a1c, "extra": 1}], None, None)):
        refused = _apply(client, practice, lab, workup.set, items)
        assert refused.status_code == 422, (items, refused.text)
        if pointer:
            assert {"in": "body", "pointer": pointer, "code": code}.items() <= \
                refused.json()["errors"][0].items()
    # A restricted chart: break-glass first (D37).
    sealed = _apply(client, practice, lab, workup.set, one, patient="restricted",
                    encounter=_visit(practice, users["md"], "restricted"))
    assert sealed.status_code == 403 and sealed.json()["code"] == "break-glass-required"
    # A closed visit (cancelled: a finished one needs its period).
    _sql(practice, "UPDATE clinical.encounter SET status = 'cancelled' WHERE id = :e",
         e=lab.encounter)
    closed = _apply(client, practice, lab, workup.set, one)
    assert closed.status_code == 409 and closed.json()["code"] == "invalid-state-transition"
    assert _batches(practice) == [] and _drafts(practice) == 0


def test_a_repeated_order_needs_a_reason_and_nothing_is_made_without_one(
        client: Any, practice: Practice, lab: Lab, workup: Workup) -> None:
    earlier = _create(client, practice, lab)  # the same HbA1c, today
    assert _sign(client, earlier.json()["id"], earlier.headers["ETag"]).status_code == 200
    both = [{"itemId": workup.chest}, {"itemId": workup.a1c}]
    refused = _apply(client, practice, lab, workup.set, both)
    assert refused.status_code == 409 and refused.json()["code"] == "duplicate-order"
    assert refused.json()["errors"][0]["pointer"] == "/items/1/itemId"
    assert _batches(practice) == [] and _drafts(practice) == 0
    both[1]["duplicateOverrideReason"] = "Repeat after a lab error."
    made = _apply(client, practice, lab, workup.set, both)
    assert made.status_code == 201, made.text
    assert "duplicate-order-override" in [r.reason for r in _audited(practice, "phi-write")]


# ---------------------------------------------------------------------- sign and send
def test_signing_the_batch_signs_and_sends_every_order_once(
        client: Any, practice: Practice, lab: Lab, workup: Workup) -> None:
    batch = _apply(client, practice, lab, workup.set, [
        {"itemId": workup.a1c}, {"itemId": workup.chest}]).json()
    assert _sign_batch(client, batch["id"], etag=None).status_code == 428
    stale = _sign_batch(client, batch["id"], '"7"')
    assert stale.status_code == 412
    assert _outbox(practice) == []
    signed = _sign_batch(client, batch["id"])
    assert signed.status_code == 200, signed.text
    body = signed.json()
    assert body["status"] == "signed" and body["signedBy"]["id"] == str(lab.md.id)
    assert signed.headers["ETag"] == '"2"'
    assert [o["status"] for o in body["orders"]] == ["active", "active"]
    assert len(_outbox(practice)) == 2  # one LabOrder each (D25)
    assert len([r for r in _audited(practice, "sign")
                if r.patient_id == practice.patients["kaia"]]) >= 1
    again = _sign_batch(client, batch["id"], '"2"')
    assert again.status_code == 409 and again.json()["code"] == "invalid-state-transition"


def test_signing_without_a_lab_connection_keeps_every_draft(
        client: Any, practice: Practice, lab: Lab, workup: Workup) -> None:
    batch = _apply(client, practice, lab, workup.set, [
        {"itemId": workup.a1c}, {"itemId": workup.chest}]).json()
    _sql(practice, "UPDATE admin.integration_endpoint SET is_active = false "
         "WHERE tenant_id = :t AND kind = 'lab'", t=practice.clinic)
    assert _sign_batch(client, batch["id"]).status_code == 503
    after = client("md").get(f"{API}/order-batches/{batch['id']}").json()
    assert after["status"] == "draft"
    assert [o["status"] for o in after["orders"]] == ["draft", "draft"]
    assert _outbox(practice) == []


def test_signing_and_reading_refuse(client: Any, practice: Practice, lab: Lab,
                                    workup: Workup) -> None:
    batch = _apply(client, practice, lab, workup.set, [{"itemId": workup.a1c}]).json()
    url = f"{API}/order-batches/{batch['id']}"
    assert _sign_batch(client, batch["id"], user="ma").status_code == 403
    assert _sign_batch(client, batch["id"], user="md-b").status_code == 404
    assert _sign_batch(client, str(uuid.uuid4())).status_code == 404
    assert client("fd").get(url).status_code == 403
    assert client("md-b").get(url).status_code == 404  # another clinic (RLS)
    assert client("md").get(f"{API}/order-batches/{uuid.uuid4()}").status_code == 404
    assert client("md").get(f"{API}/order-batches/not-a-uuid").status_code == 422
    missing = client("md").post(f"{url}/sign-and-send", headers={"If-Match": '"1"'})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    # A batch at another facility is read but not signed (D138 (2), (2a)).
    _sql(practice, "UPDATE clinical.encounter SET ext_facility_id = :f WHERE id = :e",
         f=practice.other_facility, e=lab.encounter)
    assert client("md").get(url).status_code == 200
    assert _sign_batch(client, batch["id"]).status_code == 404
    assert _batches(practice)[0].status == "draft"


def test_two_items_for_the_same_test_in_one_apply_are_a_duplicate(
        client: Any, practice: Practice, lab: Lab, workup: Workup) -> None:
    again = _item(practice, workup.set, 5, "laboratory", test=lab.a1c)
    pair = [{"itemId": workup.a1c}, {"itemId": again}]
    refused = _apply(client, practice, lab, workup.set, pair)
    assert refused.status_code == 409 and refused.json()["code"] == "duplicate-order"
    assert [e["pointer"] for e in refused.json()["errors"]] == ["/items/1/itemId"]
    assert _batches(practice) == [] and _drafts(practice) == 0
    pair[1]["duplicateOverrideReason"] = "A second sample an hour later."
    assert _apply(client, practice, lab, workup.set, pair).status_code == 201
