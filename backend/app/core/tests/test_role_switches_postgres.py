"""The clinic's saved per-role switches (core/role_features.py StoredSwitches, D125, D128) against
the real admin.ai_feature_setting (migration 0035), as shri_app: stored roles win (the clinic's
off switch stays the AI settings' check), no row or no stored roles is D125's defaults, another
clinic's row never counts, and through the gate a doctor is refused once the clinic leaves MD
out (Vimal's reproduction, #85). Needs TEST_DATABASE_URL; skipped otherwise. Synthetic data
only."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import Engine, text

from app.core import role_features
from app.core.config import Settings
from app.core.db import Database
from app.core.deps import CurrentUser, current_user
from app.core.errors import install_error_handlers
from app.core.role_features import (
    DefaultSwitches,
    StoredSwitches,
    require_feature,
    set_switches,
)
from app.db.tests.conftest import (  # noqa: F401 (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    make_tenant,
    switch_to_role,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]


@pytest.fixture
async def switches() -> AsyncIterator[StoredSwitches]:
    db = Database(Settings(environment="test", database_url=TEST_DATABASE_URL))
    switch_to_role(db.engine.sync_engine, "shri_app")
    yield StoredSwitches(db)
    await db.dispose()


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    role_features.reset_limits()
    yield
    role_features.reset_limits()
    set_switches(DefaultSwitches())


def _save(admin: Engine, clinic: UUID, feature: str, *, enabled: bool = True,  # noqa: F811
          roles: list[str] | None = None) -> None:
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.ai_feature_setting (id, tenant_id, feature, is_enabled, reason, "
            "roles) VALUES (:i, :t, :f, :e, :r, :roles)"),
            {"i": uuid4(), "t": clinic, "f": feature, "e": enabled,
             "r": None if enabled else "Switched off for the test", "roles": roles or []})


async def test_a_clinics_stored_roles_win(switches: StoredSwitches,
                                          admin_engine: Engine) -> None:  # noqa: F811
    clinic = make_tenant(admin_engine)
    _save(admin_engine, clinic, "history-search", roles=["APP", "MA", "RN"])
    _save(admin_engine, clinic, "assistant", roles=["MD", "APP", "RN", "MA", "FD"])
    nurses = await switches.enabled_roles(clinic, "history-search")
    assert nurses == frozenset({"APP", "MA", "RN"})
    everyone = await switches.enabled_roles(clinic, "assistant")
    assert everyone == frozenset({"MD", "APP", "RN", "MA", "FD"})


async def test_the_clinics_off_switch_is_left_to_the_ai_settings(switches: StoredSwitches,
                                                                  admin_engine: Engine  # noqa: F811
                                                                  ) -> None:
    """Switched off for the clinic: ensure_enabled refuses it; the gate still answers roles."""
    clinic = make_tenant(admin_engine)
    _save(admin_engine, clinic, "history-search", enabled=False, roles=["MD"])
    assert await switches.enabled_roles(clinic, "history-search") == frozenset({"MD"})


async def test_never_set_or_no_roles_means_the_defaults(switches: StoredSwitches,
                                                        admin_engine: Engine  # noqa: F811
                                                        ) -> None:
    clinic = make_tenant(admin_engine)
    _save(admin_engine, clinic, "assistant")  # on, no roles stored
    assert await switches.enabled_roles(clinic, "history-search") is None
    assert await switches.enabled_roles(clinic, "assistant") is None


async def test_another_clinics_row_never_counts(switches: StoredSwitches,
                                                admin_engine: Engine) -> None:  # noqa: F811
    mine, theirs = make_tenant(admin_engine), make_tenant(admin_engine)
    _save(admin_engine, theirs, "history-search", roles=["FD"])
    assert await switches.enabled_roles(mine, "history-search") is None


def _client(clinic: UUID, roles: set[str]) -> httpx.AsyncClient:
    app = FastAPI()
    install_error_handlers(app)
    app.state.db = None  # the denial audit is skipped without a database (core/audit.py)

    @app.get("/search", dependencies=[Depends(require_feature("history-search"))])
    async def search() -> dict[str, str]:
        return {"ok": "yes"}

    user = CurrentUser(id=uuid4(), organization_id=clinic, roles=frozenset(roles),
                       facility_ids=frozenset(), display_name="Rachel Bennett")
    app.dependency_overrides[current_user] = lambda: user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_the_gate_refuses_a_doctor_once_the_clinic_leaves_md_out(
        switches: StoredSwitches, admin_engine: Engine) -> None:  # noqa: F811
    clinic = make_tenant(admin_engine)
    set_switches(switches)
    async with _client(clinic, {"MD"}) as doctor, _client(clinic, {"RN"}) as nurse:
        assert (await doctor.get("/search")).status_code == 200  # nothing saved: defaults
        _save(admin_engine, clinic, "history-search", roles=["APP", "MA", "RN"])
        refused = await doctor.get("/search")
        assert (refused.status_code, refused.json()["code"]) == (403, "permission-denied")
        assert (await nurse.get("/search")).status_code == 200
