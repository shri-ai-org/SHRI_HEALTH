"""searchOrderables against a live database (#635 W2, contract #733): tests, referral
specialties, nurse-communication templates and order sets in one list, ordered by kind, then
name. Reference data; synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice

from .test_order_sets_live import _item, _set
from .test_orders_live import _compendium

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

URL = "/api/v1/orderables"


def _setup(practice: Practice, users: dict[str, CurrentUser]) -> dict[str, str]:
    a1c, chest, _ = _compendium(practice)
    stroke = _set(practice, "Acute stroke workup")
    _set(practice, "Chest pain pathway")
    _set(practice, "Someone else's chest set", owner=users["rn"].id)
    checks = _item(practice, stroke, 1, "nurse-communication",
                   instruction="Neuro checks every hour.")
    _item(practice, stroke, 2, "nurse-communication", instruction="neuro checks every hour.")
    return {"a1c": a1c, "chest": chest, "stroke": stroke, "checks": checks}


def _kinds(r: Any) -> list[tuple[str, str]]:
    assert r.status_code == 200, r.text
    return [(i["kind"], i["display"]) for i in r.json()["items"]]


def test_one_search_finds_every_kind_in_order(client: Any, practice: Practice,
                                              users: dict[str, CurrentUser]) -> None:
    ids = _setup(practice, users)
    found = client("md").get(URL, params={"q": "chest"})
    assert _kinds(found) == [("imaging", "Chest X-ray, two views"),
                             ("order-set", "Chest pain pathway")]
    assert found.json()["items"][0]["id"] == ids["chest"]
    assert found.json()["items"][0]["code"] == "36643-5"
    neuro = client("md").get(URL, params={"q": "neuro"}).json()["items"]
    assert [(i["kind"], i.get("id"), i.get("code")) for i in neuro] == [
        ("referral", None, "2084N0400X"),
        ("nurse-communication", ids["checks"], None)]  # one per instruction, ignoring case
    by_code = _kinds(client("md").get(URL, params={"q": "2084"}))
    assert by_code == [("referral", "Neurology")]
    assert _kinds(client("md").get(URL, params={"q": "a1c", "kind": "laboratory"})) == [
        ("laboratory", "Hemoglobin A1c")]
    assert _kinds(client("md").get(URL, params={"q": "chest", "kind": "order-set"})) == [
        ("order-set", "Chest pain pathway")]


def test_pages_follow_the_cursor(client: Any, practice: Practice,
                                 users: dict[str, CurrentUser]) -> None:
    _setup(practice, users)
    first = client("md").get(URL, params={"q": "chest", "limit": 1}).json()
    assert len(first["items"]) == 1 and first["nextCursor"]
    rest = client("md").get(URL, params={"q": "chest", "cursor": first["nextCursor"]}).json()
    assert [i["display"] for i in rest["items"]] == ["Chest pain pathway"]
    assert "nextCursor" not in rest


def test_it_needs_lab_compendium_read(client: Any, practice: Practice,
                                      users: dict[str, CurrentUser]) -> None:
    _setup(practice, users)
    for role in ("fd", "dsp"):
        assert client(role).get(URL, params={"q": "chest"}).status_code == 403


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": "x" * 101}, {"q": "a", "kind": "drug"},
                                    {"q": "a", "limit": 0}])
def test_bad_parameters_are_refused(client: Any, params: dict[str, Any]) -> None:
    assert client("md").get(URL, params=params).status_code == 422


def test_another_clinics_sets_and_tests_are_never_found(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    _setup(practice, users)
    assert client("md-b").get(URL, params={"q": "chest"}).json()["items"] == []
