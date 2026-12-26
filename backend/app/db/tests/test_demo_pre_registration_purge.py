"""Migration 0054: demo servers delete pre-registrations after 7 days (D96, amended 23 Dec).

The purge runs as shri_maintenance and deletes only in the demo seed's clinic, and only when
that clinic carries the switch the demo seed writes; anywhere else it deletes nothing. The
switch is written as shri_migrator (the seed's role), since no other role may. Synthetic data
only.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool

from app.core.deps import CLINIC_A
from app.db.seed import pre_registration
from app.db.seed.starter import sid
from app.db.tests import builders as b
from app.db.tests.conftest import (
    SKIP_WITHOUT_DATABASE,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.db.tests.test_core_runtime import make_user
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_pre_registration import FakeCipher

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["migrator_engine"]       # a fixture, used by name

MIGRATION = __import__("importlib").import_module(
    "app.db.alembic.versions.0054_demo_pre_registration_purge")
DETAILS: dict[str, Any] = {"name": {"given": ["Clara"], "family": "Whitfield"},
                           "birthDate": "1991-02-17",
                           "phones": [{"number": "+14085550197", "use": "mobile"}]}


def test_the_migration_names_the_seed_s_clinic_switch_and_days() -> None:
    assert uuid.UUID(MIGRATION.DEMO_CLINIC) == CLINIC_A
    assert MIGRATION.SETTING == pre_registration.RETENTION_KEY
    assert MIGRATION.DAYS == pre_registration.RETENTION_DAYS == 7


@pytest.fixture(scope="module")
def maintenance_engine() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_maintenance", require_search_path=False)
    yield engine
    engine.dispose()


def _purge(maintenance_engine: Engine) -> int:
    with maintenance_engine.connect() as conn:                        # no clinic set
        n = int(conn.execute(text("SELECT admin.purge_demo_pre_registrations()")).scalar_one())
        conn.commit()
    return n


def _demo_clinic(admin_engine: Engine) -> None:
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO admin.tenant (id, slug, name) VALUES (:i, 'riverbend-test', "
                       "'Riverbend Family Medicine (synthetic)') ON CONFLICT DO NOTHING"),
                  {"i": CLINIC_A})


def _switch(migrator_engine: Engine, tenant: uuid.UUID, days: str | None) -> None:
    """The demo seed's switch on ``tenant`` (None: removed), as shri_migrator."""
    with migrator_engine.begin() as c:
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(tenant)})
        c.execute(text("DELETE FROM admin.tenant_setting WHERE setting_key = :k"),
                  {"k": MIGRATION.SETTING})
        if days is not None:
            c.execute(text("INSERT INTO admin.tenant_setting (id, tenant_id, setting_key, value) "
                           "VALUES (gen_random_uuid(), :t, :k, :v)"),
                      {"t": tenant, "k": MIGRATION.SETTING, "v": days})


def _requests(admin_engine: Engine, app_engine: Engine, tenant: uuid.UUID,
              rows: dict[str, tuple[str, int]]) -> dict[str, uuid.UUID]:
    """One request per name: (status, days since arrival), written as the superuser; a decided
    one was decided a day after it arrived."""
    user = make_user(admin_engine, tenant)
    s = open_session(app_engine, tenant)
    patient = b.patient(s).id
    s.commit()
    s.close()
    ids = {}
    with admin_engine.begin() as c:
        for name, (status, arrived) in rows.items():
            ids[name] = uuid.uuid4()
            decided = status != "pending"
            c.execute(text(
                "INSERT INTO admin.pre_registration (id, tenant_id, idempotency_key, request_hash, "
                "details, contact_consent, status, created_at, decided_at, decided_by_user_id, "
                "patient_id, id_document_type, rejection_reason_code) VALUES (:i, :t, "
                "gen_random_uuid(), :h, CAST(:d AS jsonb), true, :s, now() - make_interval("
                "days => :a), now() - make_interval(days => :dd), :u, :p, :doc, :why)"),
                {"i": ids[name], "t": tenant, "h": "0" * 64, "d": json.dumps(DETAILS), "s": status,
                 "a": arrived, "dd": arrived - 1 if decided else None,
                 "u": user if decided else None,
                 "p": patient if status == "accepted" else None,
                 "doc": "passport" if status == "accepted" else None,
                 "why": "spam" if status == "rejected" else None})
    return ids


def _ids(admin_engine: Engine, tenant: uuid.UUID) -> set[uuid.UUID]:
    with admin_engine.connect() as c:
        return set(c.execute(text("SELECT id FROM admin.pre_registration WHERE tenant_id = :t"),
                             {"t": tenant}).scalars())


ROWS = {"old pending": ("pending", 8), "new pending": ("pending", 6),
        "old rejection": ("rejected", 9), "old acceptance": ("accepted", 10),
        "new acceptance": ("accepted", 3)}


def test_only_shri_maintenance_may_run_it(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        who = set(c.execute(text(
            "SELECT r.rolname FROM pg_roles r WHERE has_function_privilege(r.oid, "
            "'admin.purge_demo_pre_registrations()', 'EXECUTE') AND NOT r.rolsuper "
            "AND r.rolname LIKE 'shri_%'")).scalars())
    assert who == {"shri_maintenance", "shri_migrator"}                # the owner, and the job


def test_in_the_demo_clinic_with_the_switch_it_deletes_everything_older_than_7_days(
        admin_engine: Engine, app_engine: Engine, migrator_engine: Engine,
        maintenance_engine: Engine) -> None:
    _demo_clinic(admin_engine)
    ids = _requests(admin_engine, app_engine, CLINIC_A, ROWS)
    _switch(migrator_engine, CLINIC_A, "7")
    try:
        assert _purge(maintenance_engine) >= 3
        left = _ids(admin_engine, CLINIC_A)
        assert {ids["new pending"], ids["new acceptance"]} <= left      # 7 days not yet passed
        assert not {ids["old pending"], ids["old rejection"], ids["old acceptance"]} & left
    finally:
        _switch(migrator_engine, CLINIC_A, None)


@pytest.mark.parametrize("where", ["another clinic with the switch", "the demo clinic without it",
                                   "the demo clinic with another value"])
def test_anywhere_else_it_deletes_nothing(
        admin_engine: Engine, app_engine: Engine, migrator_engine: Engine,
        maintenance_engine: Engine, where: str) -> None:
    _demo_clinic(admin_engine)
    tenant = make_tenant(admin_engine) if where.startswith("another") else CLINIC_A
    ids = _requests(admin_engine, app_engine, tenant, ROWS)
    _switch(migrator_engine, tenant, "30" if where.endswith("value") else
            None if where.endswith("without it") else "7")
    try:
        assert _purge(maintenance_engine) == 0
        assert set(ids.values()) <= _ids(admin_engine, tenant)
    finally:
        _switch(migrator_engine, tenant, None)


@pytest.mark.parametrize("role", ["shri_app", "shri_portal"])
def test_no_other_role_can_turn_it_on(admin_engine: Engine, app_engine: Engine, role: str) -> None:
    """A practice settings write (shri_app) is refused for the switch's key; shri_portal has no
    write on the table at all."""
    tenant = make_tenant(admin_engine)
    engine = app_engine if role == "shri_app" else create_engine(sync_url(), poolclass=NullPool)
    if role != "shri_app":
        switch_to_role(engine, role, require_search_path=False)
    s = open_session(engine, tenant)
    try:
        with pytest.raises(DBAPIError):
            s.execute(text("INSERT INTO admin.tenant_setting (id, tenant_id, setting_key, value) "
                           "VALUES (gen_random_uuid(), :t, :k, '7')"),
                      {"t": tenant, "k": MIGRATION.SETTING})
            s.flush()
    finally:
        s.rollback()
        s.close()
        if role != "shri_app":
            engine.dispose()


def test_shri_app_s_refusal_names_the_guard(admin_engine: Engine, app_engine: Engine) -> None:
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    try:
        with pytest.raises(DBAPIError) as err:
            s.execute(text("INSERT INTO admin.tenant_setting (id, tenant_id, setting_key, value) "
                           "VALUES (gen_random_uuid(), :t, :k, '7')"),
                      {"t": tenant, "k": MIGRATION.SETTING})
    finally:
        s.rollback()
        s.close()
    orig: Any = err.value.orig
    assert (orig.sqlstate, orig.diag.constraint_name) == ("P0001", "demo_setting_reserved")


def test_the_next_seed_run_after_a_purge_sends_the_two_requests_again(
        admin_engine: Engine, migrator_engine: Engine, maintenance_engine: Engine) -> None:
    """Anand's condition: after the purge, the next reset (or ``seed demo``) puts the two
    seeded requests back. A reset starts from an empty database, so the additive run is the
    harder case: the function's idempotency record went with the deleted rows."""
    _demo_clinic(admin_engine)
    code = f"purge-test-{uuid.uuid4().hex[:12]}"

    def seed() -> int:
        async def go() -> int:
            engine = _as_migrator()
            try:
                async with engine.begin() as conn, AsyncSession(bind=conn) as db:
                    return await pre_registration.write(db, FakeCipher(), code)
            finally:
                await engine.dispose()
        return asyncio.run(go())

    keys = {sid(pre_registration.PRE_REGISTRATION_KEY, r.n)
            for r in pre_registration.REQUESTS}

    def seeded() -> set[uuid.UUID]:
        with admin_engine.connect() as c:
            return set(c.execute(text(
                "SELECT idempotency_key FROM admin.pre_registration WHERE tenant_id = :t "
                "AND idempotency_key = ANY(:k) AND status = 'pending'"),
                {"t": CLINIC_A, "k": list(keys)}).scalars())

    with admin_engine.connect() as c:
        link = c.execute(text("SELECT pre_registration_code, pre_registration_enabled "
                              "FROM admin.tenant WHERE id = :t"), {"t": CLINIC_A}).one()
    try:
        assert seed() == 2 and seeded() == keys
        with admin_engine.begin() as c:                                    # 8 days later
            c.execute(text("UPDATE admin.pre_registration SET created_at = now() - interval "
                           "'8 days' WHERE tenant_id = :t AND idempotency_key = ANY(:k)"),
                      {"t": CLINIC_A, "k": list(keys)})
        assert _purge(maintenance_engine) >= 2 and seeded() == set()
        assert seed() == 2 and seeded() == keys
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM admin.pre_registration WHERE tenant_id = :t "
                           "AND idempotency_key = ANY(:k)"), {"t": CLINIC_A, "k": list(keys)})
            c.execute(text("UPDATE admin.tenant SET pre_registration_enabled = false, "
                           "pre_registration_code = :c WHERE id = :t"),
                      {"c": link.pre_registration_code, "t": CLINIC_A})
            c.execute(text("UPDATE admin.tenant SET pre_registration_enabled = :e WHERE id = :t"),
                      {"e": link.pre_registration_enabled, "t": CLINIC_A})
        _switch(migrator_engine, CLINIC_A, None)
