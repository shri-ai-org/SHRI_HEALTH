"""listOrderSets and getOrderSet against a live database (D135; #635 W2): the real app as
shri_app, scheduling's practice and users. Order sets are reference data with no patient;
synthetic data only."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _set(practice: Practice, name: str, *, owner: uuid.UUID | None = None, active: bool = True,
         clinic: uuid.UUID | None = None) -> str:
    set_id = str(uuid.uuid4())
    _sql(replace(practice, clinic=clinic) if clinic else practice, """
        INSERT INTO admin.order_set (id, tenant_id, code, name, is_active, description,
                                     specialty, owner_user_id)
        VALUES (:id, :t, :code, :name, :active, 'Synthetic test set.', 'neurology', :owner)
    """, id=set_id, t=clinic or practice.clinic, code=f"T-{set_id[:8]}", name=name,
         active=active, owner=owner)
    return set_id


def _item(practice: Practice, set_id: str, sequence: int, kind: str, **values: Any) -> str:
    item_id = str(uuid.uuid4())
    _sql(practice, """
        INSERT INTO admin.order_set_item (id, tenant_id, order_set_id, sequence, kind,
            referral_specialty, instruction, display, default_priority, default_reason,
            selected_by_default)
        VALUES (:id, :t, :s, :seq, :kind, :specialty, :instruction, :display, :priority,
                :reason, :selected)
    """, id=item_id, t=practice.clinic, s=set_id, seq=sequence, kind=kind,
         specialty=values.get("specialty"), instruction=values.get("instruction"),
         display=values.get("display"), priority=values.get("priority", "routine"),
         reason=values.get("reason"), selected=values.get("selected", True))
    return item_id


def _names(r: Any) -> list[str]:
    assert r.status_code == 200, r.text
    return [s["name"] for s in r.json()["items"]]


def test_the_practices_and_my_own_active_sets_are_listed(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    _set(practice, "Acute stroke workup")
    _set(practice, "Headache follow-up")
    _set(practice, "Retired set", active=False)
    _set(practice, "My own seizure set", owner=users["md"].id)
    _set(practice, "Someone else's set", owner=users["rn"].id)
    listed = _names(client("md").get(f"{API}/order-sets"))
    assert listed == ["Acute stroke workup", "Headache follow-up", "My own seizure set"]
    assert _names(client("md").get(f"{API}/order-sets", params={"q": "STRO"})) == \
        ["Acute stroke workup"]
    assert _names(client("md").get(f"{API}/order-sets", params={"q": "roke"})) == []
    page = client("md").get(f"{API}/order-sets", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["nextCursor"]
    rest = client("md").get(f"{API}/order-sets", params={"cursor": page["nextCursor"]})
    assert _names(rest) == ["My own seizure set"] and "nextCursor" not in rest.json()


def test_one_set_shows_its_items_in_order(client: Any, practice: Practice) -> None:
    set_id = _set(practice, "Acute stroke workup")
    nurse = _item(practice, set_id, 2, "nurse-communication",
                  instruction="Neuro checks every hour.", priority="stat")
    referral = _item(practice, set_id, 1, "referral", specialty="2084N0400X",
                     display="Neurology referral", reason="Suspected stroke.", selected=False)
    shown = client("rn").get(f"{API}/order-sets/{set_id}")
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert (body["name"], body["itemCount"], body["specialty"]) == \
        ("Acute stroke workup", 2, "neurology")
    assert [i["id"] for i in body["items"]] == [referral, nurse]
    first, second = body["items"]
    assert (first["kind"], first["specialty"], first["selectedByDefault"]) == \
        ("referral", "2084N0400X", False)
    assert (second["display"], second["defaultPriority"]) == ("Neuro checks every hour.", "stat")


def test_roles_without_order_sets_read_are_refused(client: Any, practice: Practice) -> None:
    set_id = _set(practice, "Acute stroke workup")
    for role in ("fd", "bil", "dsp"):
        assert client(role).get(f"{API}/order-sets").status_code == 403
        assert client(role).get(f"{API}/order-sets/{set_id}").status_code == 403


@pytest.mark.parametrize("params", [{"q": ""}, {"q": "x" * 101}, {"limit": 0},
                                    {"limit": 101}])
def test_bad_parameters_are_refused(client: Any, params: dict[str, Any]) -> None:
    assert client("md").get(f"{API}/order-sets", params=params).status_code == 422


def test_hidden_sets_are_not_found(client: Any, practice: Practice,
                                   users: dict[str, CurrentUser]) -> None:
    hidden = [_set(practice, "Retired set", active=False),
              _set(practice, "Someone else's set", owner=users["rn"].id),
              _set(practice, "Other clinic's set", clinic=practice.clinic_b),
              str(uuid.uuid4())]
    for set_id in hidden:
        assert client("md").get(f"{API}/order-sets/{set_id}").status_code == 404
    assert client("md").get(f"{API}/order-sets/not-a-uuid").status_code == 422
    assert _names(client("md-b").get(f"{API}/order-sets")) == ["Other clinic's set"]
