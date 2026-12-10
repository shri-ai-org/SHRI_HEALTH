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
