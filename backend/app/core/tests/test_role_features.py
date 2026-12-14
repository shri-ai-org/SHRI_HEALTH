"""The per-role feature gate (core/role_features.py, D125): D125's default roles, a clinic's own
switch, a role switched off answers 403 permission-denied, the hourly per-user limit answers 429
with Retry-After, and counts are per user. No database: the stand-in switch store and a
signed-in user put in place directly."""

from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import role_features
from app.core.deps import CurrentUser, current_user
from app.core.errors import install_error_handlers
from app.core.permissions import ROLE_PERMISSIONS
from app.core.role_features import DefaultSwitches, require_feature, set_switches

CLINIC = uuid4()


def _app(roles: set[str], user_id: UUID | None = None,
         feature: str = "history-search") -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    app.state.db = None  # the denial audit is skipped without a database (core/audit.py)

    @app.get("/search", dependencies=[Depends(require_feature(feature))])
    async def search() -> dict[str, str]:
        return {"ok": "yes"}

    user = CurrentUser(id=user_id or uuid4(), organization_id=CLINIC, roles=frozenset(roles),
                       facility_ids=frozenset(), display_name="Kaia401 Lindgren118")
    app.dependency_overrides[current_user] = lambda: user
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    role_features.reset_limits()
    set_switches(DefaultSwitches())
    yield
    role_features.reset_limits()
    set_switches(DefaultSwitches())


@pytest.mark.parametrize("role", ["MD", "APP", "RN", "MA"])
def test_the_clinical_roles_are_on_by_default(role: str) -> None:
    assert _app({role}).get("/search").status_code == 200


@pytest.mark.parametrize("role", ["FD", "ADM", "BIL", "CO", "DSP"])
def test_every_other_role_is_off_by_default(role: str) -> None:
    answer = _app({role}).get("/search")
    assert answer.status_code == 403
    assert answer.json()["code"] == "permission-denied"


def test_one_switched_on_role_is_enough() -> None:
    assert _app({"FD", "RN"}).get("/search").status_code == 200


def test_a_clinics_own_switch_wins_over_the_defaults() -> None:
    class OnlyMd:
        async def enabled_roles(self, tenant_id: UUID, feature: str) -> frozenset[str] | None:
            assert (tenant_id, feature) == (CLINIC, "history-search")
            return frozenset({"MD"})

    set_switches(OnlyMd())
    assert _app({"MD"}).get("/search").status_code == 200
    assert _app({"RN"}).get("/search").status_code == 403


def test_thirty_an_hour_then_429_with_retry_after() -> None:
    client = _app({"MD"})
    for _ in range(30):
        assert client.get("/search").status_code == 200
    refused = client.get("/search")
    assert refused.status_code == 429
    assert refused.json()["code"] == "rate-limited"
    assert 1 <= int(refused.headers["Retry-After"]) <= 3600


def test_the_limit_is_per_user() -> None:
    first = _app({"MD"}, uuid4())
    for _ in range(30):
        first.get("/search")
    assert first.get("/search").status_code == 429
    assert _app({"MD"}, uuid4()).get("/search").status_code == 200


def test_a_refused_role_uses_none_of_the_limit() -> None:
    user = uuid4()
    for _ in range(40):
        _app({"FD"}, user).get("/search")
    assert _app({"MD"}, user).get("/search").status_code == 200


def test_an_unknown_feature_fails_at_import_time() -> None:
    with pytest.raises(ValueError, match="Unknown feature"):
        require_feature("no-such-feature")


def test_the_assistant_defaults_are_d128s_clinical_roles() -> None:
    assert role_features.FEATURE_DEFAULTS["assistant"] == {"MD", "APP", "RN", "MA"}
    # Every default role can ask at all (chart-questions:create); FD can too, for scheduling
    # answers, but the assistant stays off for it until the admin switches it on.
    asking = {role for role, granted in ROLE_PERMISSIONS.items()
              if "chart-questions:create" in granted}
    assert role_features.FEATURE_DEFAULTS["assistant"] < asking and "FD" in asking


@pytest.mark.parametrize("role", ["MD", "APP", "RN", "MA"])
def test_the_assistant_is_on_for_its_default_roles(role: str) -> None:
    assert _app({role}, feature="assistant").get("/search").status_code == 200


@pytest.mark.parametrize("role", ["FD", "ADM", "BIL", "CO", "DSP"])
def test_the_assistant_is_off_for_every_other_role(role: str) -> None:
    answer = _app({role}, feature="assistant").get("/search")
    assert answer.status_code == 403
    assert answer.json()["code"] == "permission-denied"


def test_the_assistant_has_no_hourly_limit() -> None:
    client = _app({"MD"}, feature="assistant")
    for _ in range(31):
        assert client.get("/search").status_code == 200


def test_a_clinic_can_switch_the_assistant_on_or_off_for_a_role() -> None:
    class FrontDeskOnNurseOff:
        async def enabled_roles(self, tenant_id: UUID, feature: str) -> frozenset[str] | None:
            return frozenset({"MD", "FD"}) if feature == "assistant" else None

    set_switches(FrontDeskOnNurseOff())
    assert _app({"FD"}, feature="assistant").get("/search").status_code == 200
    assert _app({"RN"}, feature="assistant").get("/search").status_code == 403


def test_startup_reads_the_clinics_saved_switches_when_there_is_a_database() -> None:
    from types import SimpleNamespace

    from app.core.config import Settings
    from app.core.db import Database

    app = SimpleNamespace(state=SimpleNamespace(db=None))
    role_features.register(app, Settings(environment="test"))  # type: ignore[arg-type]
    assert isinstance(role_features._switches, DefaultSwitches)
    db = Database(Settings(environment="test",
                           database_url="postgresql+asyncpg://u:p@db.invalid/x"))
    app.state.db = db
    role_features.register(app, Settings(environment="test"))  # type: ignore[arg-type]
    assert isinstance(role_features._switches, role_features.StoredSwitches)
