"""searchPatientsByHistory on the fakes (D125): the route against the contract, the permission and
the per-role switch, the clinic's switch, the contract's 422s, 50 per page with the count and a
cursor, no export, and the audit (``phi-read``: the patients returned and the coded criteria;
nothing of the filter in the logs).

The router (history_search_api.py) is not mounted yet: core's ``patients:history-search`` row is
stood in for here, the database search (Anand's #512/#529) is a fake backend and the clinic's
switch a fake, so these run on main today. Synthetic data only."""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import permissions, role_features
from app.core.errors import Conflict
from app.core.operations import route_problems
from app.core.routing import API_PREFIX

from .. import schemas
from ..history_search_repository import HistoryFound, InvalidFilter, UnknownCode
from .fakes import World
from .test_patients_api import problem_code, register

URL = "/api/v1/patients/history-search"
PERMISSION = "patients:history-search"
CLINICAL = ("MD", "APP", "RN", "MA")
Client = Callable[[str], TestClient]
E11 = {"filter": {"conditions": [{"code": "E11", "display": "Type 2 diabetes mellitus"}]}}


def _registered(client: Client, n: int) -> UUID:
    """A synthetic patient in the fakes, distinct enough not to look like a duplicate."""
    return UUID(register(client, name={"family": f"Testfamily{n}04", "given": [f"Given{n}17"]},
                         birthDate=f"19{50 + n}-0{1 + n % 9}-1{n % 10}",
                         phones=[{"number": f"+1217555{1000 + n}", "use": "mobile"}])["id"])


@dataclass
class FakeBackend:
    """Anand's helper, faked: every patient it is given matches, in the given order."""
    patients: list[UUID] = field(default_factory=list)
    unknown: list[UnknownCode] = field(default_factory=list)
    refuse: bool = False
    calls: list[tuple[int, int]] = field(default_factory=list)

    async def unknown_codes(self, db: Any, f: schemas.HistorySearchFilter
                            ) -> list[UnknownCode]:
        return list(self.unknown)

    async def search(self, db: Any, f: schemas.HistorySearchFilter, *, user: Any, limit: int,
                     offset: int) -> HistoryFound:
        if self.refuse:
            raise InvalidFilter("refused")
        self.calls.append((limit, offset))
        page = tuple(self.patients[offset:offset + limit])
        return HistoryFound(len(self.patients), page,
                            {"conditions": [{"code": c.code,
                                             "includeDescendants": c.include_descendants}
                                            for c in f.conditions],
                             "visitReasons": list(f.visit_reasons)})


@dataclass
class Switch:
    on: bool = True

    async def __call__(self, db: Any) -> None:
        if not self.on:
            raise Conflict("AI is switched off for this feature", code="feature-disabled",
                           feature="history-search")


@pytest.fixture
def fake_backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def switch() -> Switch:
    return Switch()


@pytest.fixture
def mounted(app: FastAPI, fake_backend: FakeBackend, switch: Switch,
            monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    if not permissions.is_known_permission(PERMISSION):
        monkeypatch.setattr(permissions, "CATALOGUE", permissions.CATALOGUE | {PERMISSION})
        for role in CLINICAL:
            monkeypatch.setitem(permissions.ROLE_PERMISSIONS, role,
                                permissions.ROLE_PERMISSIONS[role] | {PERMISSION})
    role_features.reset_limits()
    module = importlib.import_module("app.modules.patients.history_search_api")
    app.include_router(module.router, prefix=API_PREFIX)
    app.dependency_overrides[module.backend] = lambda: fake_backend
    app.dependency_overrides[module.clinic_switch] = lambda: switch
    yield app
    role_features.reset_limits()


@pytest.fixture
def client(mounted: FastAPI, as_user: Client) -> Client:
    return as_user


def test_the_route_matches_the_contract(mounted: FastAPI) -> None:
    assert [p for p in route_problems(mounted) if "searchPatientsByHistory" in p] == []


def test_a_search_returns_summaries_with_the_count_and_audits_them(
        client: Client, fake_backend: FakeBackend, world: World,
        caplog: pytest.LogCaptureFixture) -> None:
    first, second = (_registered(client, n) for n in range(2))
    fake_backend.patients = [first, second]
    body = {"filter": {"conditions": [{"code": "E11"}],
                       "visitReasons": ["Quillfeather foot check"]}}
    with caplog.at_level(logging.DEBUG):
        found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    page = found.json()
    assert page["count"] == 2 and "nextCursor" not in page
    assert [i["id"] for i in page["items"]] == [str(first), str(second)]
    assert set(page["items"][0]) <= {"id", "name", "birthDate", "gender", "mrn", "phoneLast4",
                                     "restricted", "active"}
    # phi-read: the patients returned, and the coded criteria (not the display names).
    assert world.audited[-1] == [first, second]
    action, reason = world.details[-1]
    assert action == "read" and reason is not None
    assert '"code":"E11"' in reason and "Quillfeather" in reason
    # The filter's values never reach the logs.
    assert "Quillfeather" not in caplog.text and "E11" not in caplog.text
    # The default page is 50.
    assert fake_backend.calls[-1] == (50, 0)


def test_fifty_per_page_with_a_cursor_and_no_more(client: Client,
                                                  fake_backend: FakeBackend) -> None:
    patients = [_registered(client, n) for n in range(3)]
    fake_backend.patients = patients
    first = client("rn").post(URL, json=E11 | {"limit": 2})
    assert first.status_code == 200, first.text
    assert first.json()["count"] == 3 and len(first.json()["items"]) == 2
    rest = client("rn").post(URL, json=E11 | {"limit": 2, "cursor": first.json()["nextCursor"]})
    assert rest.status_code == 200 and [i["id"] for i in rest.json()["items"]] == [
        str(patients[2])]
    assert "nextCursor" not in rest.json()
    assert client("rn").post(URL, json=E11 | {"limit": 51}).status_code == 422
    assert client("rn").post(URL, json=E11 | {"cursor": "bm90LWEtY3Vyc29y"}).status_code == 400


def test_roles_without_the_permission_or_the_switch_are_refused(
        client: Client, fake_backend: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    for user in ("fd", "bil", "adm", "none"):
        denied = client(user).post(URL, json=E11)
        assert denied.status_code == 403 and problem_code(denied) == "permission-denied", user
    # FD given the permission is still refused: its role's switch is off by default (D125).
    monkeypatch.setitem(permissions.ROLE_PERMISSIONS, "FD",
                        permissions.ROLE_PERMISSIONS["FD"] | {PERMISSION})
    off = client("fd").post(URL, json=E11)
    assert off.status_code == 403 and problem_code(off) == "permission-denied"
    assert fake_backend.calls == []


def test_the_clinics_switch_off_is_feature_disabled(client: Client, switch: Switch,
                                                    fake_backend: FakeBackend) -> None:
    switch.on = False
    off = client("md").post(URL, json=E11)
    assert off.status_code == 409 and problem_code(off) == "feature-disabled"
    assert off.json()["feature"] == "history-search" and fake_backend.calls == []


@pytest.mark.parametrize("body", [
    {},                                                               # no filter
    {"filter": {"conditions": [{"code": "e11"}]}},                    # not ICD-10-CM
    {"filter": {"medications": [{"code": "metformin"}]}},             # not an RxCUI
    {"filter": {"labs": [{"code": "4548"}]}},                         # not LOINC
    {"filter": {"labs": [{"code": "4548-4", "comparator": "over", "value": "9"}]}},
    {"filter": {"labs": [{"code": "4548-4", "comparator": "gt", "value": "nine"}]}},
    {"filter": {"visitReasons": ["x"]}},                              # too short
    {"filter": {"conditions": [{"code": "E11"}] * 11}},               # more than 10
    {"filter": {"conditions": [{"code": "E11"}]}, "export": True},    # no export
    {"filter": {"conditions": [{"code": "E11", "extra": 1}]}},
])
def test_the_schema_refuses_a_bad_body(client: Client, body: dict[str, Any]) -> None:
    refused = client("md").post(URL, json=body)
    assert refused.status_code == 422 and problem_code(refused) == "validation-failed", body


@pytest.mark.parametrize(("body", "pointer"), [
    ({"filter": {}}, "/filter"),
    ({"filter": {"labs": [{"code": "4548-4", "comparator": "gt"}]}}, "/filter/labs/0/value"),
    ({"filter": {"labs": [{"code": "4548-4", "comparator": "gt", "value": "9"}]}},
     "/filter/labs/0/unit"),
    ({"filter": {"labs": [{"code": "4548-4", "from": "2025-12-31", "to": "2025-01-01"}]}},
     "/filter/labs/0/to"),
    ({"filter": {"visitReasons": ["foot"], "visitReasonsFrom": "2026-02-01",
                 "visitReasonsTo": "2026-01-01"}}, "/filter/visitReasonsTo"),
])
def test_the_rules_the_schema_cant_say_are_business_rules(
        client: Client, body: dict[str, Any], pointer: str) -> None:
    refused = client("md").post(URL, json=body)
    assert refused.status_code == 422, refused.text
    assert problem_code(refused) == "business-rule-violation"
    assert refused.json()["errors"][0]["pointer"] == pointer


def test_a_code_not_in_our_tables_is_refused(client: Client, fake_backend: FakeBackend) -> None:
    fake_backend.unknown = [UnknownCode("lab", "4548-4")]
    body = {"filter": {"conditions": [{"code": "E11"}],
                       "labs": [{"code": "2345-7"}, {"code": "4548-4"}]}}
    refused = client("md").post(URL, json=body)
    assert refused.status_code == 422 and problem_code(refused) == "business-rule-violation"
    assert refused.json()["errors"] == [{"in": "body", "pointer": "/filter/labs/1/code",
                                         "code": "invalid-reference"}]
    assert fake_backend.calls == []


def test_a_filter_the_database_refuses_is_a_business_rule(client: Client,
                                                          fake_backend: FakeBackend) -> None:
    fake_backend.refuse = True
    refused = client("md").post(URL, json=E11)
    assert refused.status_code == 422 and problem_code(refused) == "business-rule-violation"


def test_the_audit_reason_stays_within_the_row(client: Client) -> None:
    from ..history_search import AUDIT_REASON, audit_reason
    long = audit_reason({"visitReasons": ["word " * 30] * 5, "conditions": [{"code": "E11"}]})
    assert len(long) <= AUDIT_REASON and long.endswith("[truncated]")
    assert audit_reason({"conditions": [{"code": "E11"}], "labs": []}) == (
        '{"conditions":[{"code":"E11"}]}')


@dataclass
class ByMedicine(FakeBackend):
    """Each ingredient's own matches (a medicine class runs one search per ingredient)."""
    on: dict[str, list[UUID]] = field(default_factory=dict)

    async def search(self, db: Any, f: schemas.HistorySearchFilter, *, user: Any, limit: int,
                     offset: int) -> HistoryFound:
        self.calls.append((limit, offset))
        found = self.on.get(f.medications[0].code, [])
        return HistoryFound(len(found), tuple(found[offset:offset + limit]),
                            {"medications": [{"code": m.code} for m in f.medications]})


def test_a_medicine_class_matches_any_of_its_ingredients_in_name_order(
        client: Client, mounted: FastAPI, world: World) -> None:
    module = importlib.import_module("app.modules.patients.history_search_api")
    a, b, c = (_registered(client, n) for n in (3, 1, 2))   # Testfamily304, 104, 204
    backend = ByMedicine(on={"83367": [a, b], "301542": [b, c], "36567": []})
    mounted.dependency_overrides[module.backend] = lambda: backend
    statins = {"filter": {"medications": [{
        "code": "83367", "display": "statins", "activeOnly": True,
        "anyOf": [{"code": "83367", "display": "atorvastatin"},
                  {"code": "301542", "display": "rosuvastatin"},
                  {"code": "36567", "display": "simvastatin"}]}]}}
    found = client("md").post(URL, json=statins | {"limit": 2})
    assert found.status_code == 200, found.text
    page = found.json()
    # Each patient once, by family name (104, 204, 304), counted once.
    assert page["count"] == 3 and [i["id"] for i in page["items"]] == [str(b), str(c)]
    rest = client("md").post(URL, json=statins | {"limit": 2, "cursor": page["nextCursor"]})
    assert [i["id"] for i in rest.json()["items"]] == [str(a)]
    # The audit names the page's patients and every ingredient searched.
    assert world.audited[-1] == [a]
    assert "\"medicationAnyOf\":[\"301542\",\"36567\",\"83367\"]" in str(world.details[-1][1])


def test_too_many_class_combinations_are_refused(client: Client) -> None:
    def cls(base: int) -> dict[str, Any]:
        return {"code": str(base), "anyOf": [{"code": str(base + i)} for i in range(5)]}
    many = {"filter": {"medications": [cls(100), cls(200)]}}   # 25 searches > 24
    refused = client("md").post(URL, json=many)
    assert refused.status_code == 422 and problem_code(refused) == "business-rule-violation"
    one = {"filter": {"medications": [{"code": "100", "anyOf": [{"code": "100"}]}]}}
    assert client("md").post(URL, json=one).status_code == 422   # a class has two or more


@dataclass
class ByCondition(FakeBackend):
    """Each filter's first condition's own matches."""
    on: dict[str, list[UUID]] = field(default_factory=dict)
    seen: list[tuple[list[str], int | None]] = field(default_factory=list)

    labs: list[list[str]] = field(default_factory=list)
    groups: list[list[str]] = field(default_factory=list)

    async def search(self, db: Any, f: schemas.HistorySearchFilter, *, user: Any, limit: int,
                     offset: int) -> HistoryFound:
        self.seen.append(([c.code for c in f.conditions], f.age_from))
        self.labs.append([lab.code for lab in f.labs])
        self.groups.append([f.conditions[0].code, *f.conditions[0].other_codes()])
        found = self.on.get(f.conditions[0].code, [])
        return HistoryFound(len(found), tuple(found[offset:offset + limit]), {})


def test_an_or_alternative_joins_its_matches_with_the_filters_age(
        client: Client, mounted: FastAPI) -> None:
    module = importlib.import_module("app.modules.patients.history_search_api")
    a, b = (_registered(client, n) for n in (5, 6))
    backend = ByCondition(on={"E11": [a], "E11.65": [a, b]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    body = {"filter": {"conditions": [{"code": "E11"}],
                       "labs": [{"code": "4548-4", "comparator": "ge", "value": "9",
                                 "unit": "%", "latestOnly": True}],
                       "ageFrom": 40,
                       "anyOf": [{"conditions": [{"code": "E11.65"}]}]}}
    found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    assert found.json()["count"] == 2
    assert {i["id"] for i in found.json()["items"]} == {str(a), str(b)}
    # The alternative ran on its own diagnoses, with the filter's age.
    assert (["E11.65"], 40) in backend.seen and (["E11"], 40) in backend.seen


def test_an_alternative_carries_its_own_readings(client: Client, mounted: FastAPI,
                                                 world: World) -> None:
    """Uncontrolled hypertension (#787): hypertension with the latest systolic of 140 or more,
    or hypertension with the latest diastolic of 90 or more; each runs with its own reading."""
    module = importlib.import_module("app.modules.patients.history_search_api")
    a = _registered(client, 7)
    backend = ByCondition(on={"I10": [a]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    reading = {"comparator": "ge", "unit": "mm[Hg]", "latestOnly": True}
    body = {"filter": {"conditions": [{"code": "I10"}],
                       "labs": [{"code": "8480-6", "value": "140", **reading}],
                       "anyOf": [{"conditions": [{"code": "I10"}],
                                  "labs": [{"code": "8462-4", "value": "90", **reading}]}]}}
    found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    assert found.json()["count"] == 1
    assert ["8480-6"] in backend.labs and ["8462-4"] in backend.labs
    # An alternative's readings are only what it lists: never the filter's as well.
    assert ["8480-6", "8462-4"] not in backend.labs and ["8462-4", "8480-6"] not in backend.labs
    # The audit row names the alternative's reading too, though its diagnosis is the filter's.
    assert '"labsAnyOf":["8462-4 ge 90 mm[Hg] latest"]' in str(world.details[-1][1])


HYPERTENSION = ["I10", "I11", "I12", "I13", "I15", "I16"]


def _group(codes: list[str]) -> dict[str, Any]:
    return {"code": codes[0], "anyOf": [{"code": c} for c in codes]}


def test_a_group_of_diagnoses_is_one_item_of_one_search(client: Client,
                                                        mounted: FastAPI) -> None:
    """Hypertension as one criterion, I10 to I16: one search for the filter and one for its
    alternative, each with the whole group, which the database matches (#834)."""
    module = importlib.import_module("app.modules.patients.history_search_api")
    a, b = (_registered(client, n) for n in (9, 10))
    backend = ByCondition(on={"I10": [a, b]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    reading = {"comparator": "ge", "unit": "mm[Hg]", "latestOnly": True}
    body = {"filter": {"conditions": [_group(HYPERTENSION)],
                       "labs": [{"code": "8480-6", "value": "140", **reading}],
                       "anyOf": [{"conditions": [_group(HYPERTENSION)],
                                  "labs": [{"code": "8462-4", "value": "90", **reading}]}]}}
    found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    assert found.json()["count"] == 2
    assert backend.groups == [HYPERTENSION, HYPERTENSION]


def test_a_group_with_a_large_medicine_class_stays_within_the_cap(client: Client,
                                                                  mounted: FastAPI) -> None:
    """"Uncontrolled hypertension on blood pressure medicines": 12 ingredients and the
    alternative are 13 searches, whatever the group's size."""
    module = importlib.import_module("app.modules.patients.history_search_api")
    backend = ByCondition(on={"I10": [_registered(client, 11)]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    body = {"filter": {"conditions": [_group(HYPERTENSION)],
                       "medications": [_group([str(100 + i) for i in range(12)])],
                       "anyOf": [{"conditions": [_group(HYPERTENSION)]}]}}
    found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    assert found.json()["count"] == 1
    assert backend.groups == [HYPERTENSION] * 13


def test_the_database_gets_the_group_with_each_code_once() -> None:
    from app.modules.patients.history_search_repository import HelperBackend
    given = schemas.HistorySearchFilter.model_validate(
        {"conditions": [_group(["I10", "I12", "I10"]), {"code": "E11"}]})
    first, second = HelperBackend()._filter(given).conditions
    assert first.codes == ("I10", "I12") and first.include_descendants
    assert second.codes == ("E11",)


def test_the_audit_names_the_codes_only_an_alternative_has(client: Client, mounted: FastAPI,
                                                           world: World) -> None:
    module = importlib.import_module("app.modules.patients.history_search_api")
    backend = ByCondition(on={"I10": [_registered(client, 12)]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    body = {"filter": {"conditions": [_group(["I10", "I11"])],
                       "anyOf": [{"conditions": [_group(["I11", "I12", "I13"])]}]}}
    assert client("md").post(URL, json=body).status_code == 200
    assert '"conditionsAnyOf":["I12","I13"]' in str(world.details[-1][1])


def test_the_audit_tells_readings_apart_by_their_window(client: Client, mounted: FastAPI,
                                                        world: World) -> None:
    """The same reading over another window is a different criterion, so the row names it."""
    module = importlib.import_module("app.modules.patients.history_search_api")
    backend = ByCondition(on={"I10": [_registered(client, 8)]})
    mounted.dependency_overrides[module.backend] = lambda: backend
    reading = {"code": "8480-6", "comparator": "ge", "value": "140", "unit": "mm[Hg]"}
    body = {"filter": {"conditions": [{"code": "I10"}],
                       "labs": [reading | {"from": "2026-01-01"}],
                       "anyOf": [{"conditions": [{"code": "I10"}],
                                  "labs": [reading | {"from": "2025-01-01",
                                                      "to": "2025-12-31"}]}]}}
    found = client("md").post(URL, json=body)
    assert found.status_code == 200, found.text
    assert ('"labsAnyOf":["8480-6 ge 140 mm[Hg] from 2025-01-01 to 2025-12-31"]'
            in str(world.details[-1][1]))
