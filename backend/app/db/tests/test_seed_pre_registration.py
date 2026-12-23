"""The demo clinic's pre-registration link and waiting requests (app.db.seed.pre_registration,
D96). The database tests use a fresh practice each, as test_pre_registration.py does, and commit
through the public form's own function; the key service is a stand-in that encrypts differently
on every call, as Transit does. Synthetic data only."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed import demo, pre_registration
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_seed_history import _as_migrator
from app.modules.patients import schemas
from app.modules.patients.pre_registration_service import request_hash, unseal


class FakeCipher:
    """Reversible, never the plaintext, and different each time (a random prefix)."""

    async def encrypt(self, plaintext: bytes) -> str:
        return f"fake:{secrets.token_hex(4)}:{base64.b64encode(plaintext).decode()}"

    async def decrypt(self, ciphertext: str) -> bytes:
        return base64.b64decode(ciphertext.rsplit(":", 1)[1])


# ================================================================================ the data itself

def test_the_requests_are_the_contract_s_shape_with_invented_contact_details() -> None:
    for request in pre_registration.REQUESTS:
        details = request.body().details
        assert not re.search(r"\d", request.given + request.family)          # D112
        assert details.phones and len(details.phones) == 1
        assert re.fullmatch(r"\+1408555019\d", details.phones[0].number)   # fictional 555-01xx
        assert details.email and details.email.endswith("@example.com")
    phones = [r.phone for r in pre_registration.REQUESTS]
    assert len(set(phones)) == len(phones)


def test_each_request_has_its_own_fixed_key_and_a_stable_body() -> None:
    keys = {sid(pre_registration.PRE_REGISTRATION_KEY, r.n) for r in pre_registration.REQUESTS}
    assert len(keys) == len(pre_registration.REQUESTS)
    first = [request_hash(r.body()) for r in pre_registration.REQUESTS]
    assert first == [request_hash(r.body()) for r in pre_registration.REQUESTS]


@pytest.mark.parametrize("day", range(demo.WINDOW_DAYS))
def test_a_request_seeded_on_reset_day_is_still_waiting_on_every_day_of_the_window(
        day: int) -> None:
    assert day < pre_registration.RETENTION_DAYS


def test_the_link_code_is_one_the_table_accepts() -> None:
    assert re.fullmatch(r"[A-Za-z0-9_-]{16,64}", pre_registration.CODE)


# ============================================================================== in the database

def _write(**kwargs: Any) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            async with engine.begin() as conn:
                async with AsyncSession(bind=conn) as db:
                    return await pre_registration.write(db, FakeCipher(), **kwargs)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def _tenant(admin_engine: Engine, tenant: uuid.UUID) -> Any:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT pre_registration_code, pre_registration_enabled "
                              "FROM admin.tenant WHERE id = :t"), {"t": tenant}).one()


def _requests(admin_engine: Engine, tenant: uuid.UUID) -> list[Any]:
    with admin_engine.connect() as c:
        return list(c.execute(text(
            "SELECT idempotency_key, status, details, request_hash FROM admin.pre_registration "
            "WHERE tenant_id = :t ORDER BY idempotency_key"), {"t": tenant}))


def _audit_rows(admin_engine: Engine, tenant: uuid.UUID) -> int:
    with admin_engine.connect() as c:
        return int(c.execute(text("SELECT count(*) FROM audit.audit_event WHERE tenant_id = :t"),
                             {"t": tenant}).scalar_one())


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_link_is_turned_on_and_two_requests_wait_after_any_number_of_runs(
        admin_engine: Engine) -> None:
    tenant, code = make_tenant(admin_engine), f"seed-test-{uuid.uuid4().hex[:12]}"
    assert _write(tenant=tenant, new_code=code) == 2
    assert _write(tenant=tenant, new_code=code) == 2           # a rerun sends, stores nothing
    assert tuple(_tenant(admin_engine, tenant)) == (code, True)
    rows = _requests(admin_engine, tenant)
    assert sorted(r.idempotency_key for r in rows) == sorted(
        sid(pre_registration.PRE_REGISTRATION_KEY, r.n) for r in pre_registration.REQUESTS)
    assert {r.status for r in rows} == {"pending"}
    assert _audit_rows(admin_engine, tenant) == 2              # one anonymous row per request
    by_key = {r.idempotency_key: r for r in rows}
    for request in pre_registration.REQUESTS:
        row = by_key[sid(pre_registration.PRE_REGISTRATION_KEY, request.n)]
        assert request.family not in json.dumps(row.details)  # stored encrypted
        sent = request.body()
        assert row.request_hash == request_hash(sent)
        read: schemas.PreRegistrationDetails = asyncio.run(unseal(FakeCipher(), row.details))
        assert read == sent.details                             # the queue reads what was sent


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_code_the_clinic_already_has_is_kept(admin_engine: Engine) -> None:
    tenant, own = make_tenant(admin_engine), f"own-code-{uuid.uuid4().hex[:12]}"
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.tenant SET pre_registration_code = :c, "
                       "pre_registration_enabled = true WHERE id = :t"), {"c": own, "t": tenant})
    assert _write(tenant=tenant, new_code=f"seed-test-{uuid.uuid4().hex[:12]}") == 2
    assert tuple(_tenant(admin_engine, tenant)) == (own, True)
    assert len(_requests(admin_engine, tenant)) == 2


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_form_the_clinic_turned_off_stays_off_and_gets_nothing(admin_engine: Engine) -> None:
    tenant, own = make_tenant(admin_engine), f"off-code-{uuid.uuid4().hex[:12]}"
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.tenant SET pre_registration_code = :c, "
                       "pre_registration_enabled = false WHERE id = :t"),
                  {"c": own, "t": tenant})
    assert _write(tenant=tenant, new_code=f"seed-test-{uuid.uuid4().hex[:12]}") == 0
    assert tuple(_tenant(admin_engine, tenant)) == (own, False)
    assert _requests(admin_engine, tenant) == [] and _audit_rows(admin_engine, tenant) == 0


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_purge_keeps_a_pending_request_for_the_days_the_seed_counts_on(
        admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        source = c.execute(text("SELECT prosrc FROM pg_proc p JOIN pg_namespace n "
                                "ON n.oid = p.pronamespace WHERE n.nspname = 'admin' "
                                "AND p.proname = 'purge_expired_runtime_rows'")).scalar_one()
    days = pre_registration.RETENTION_DAYS
    assert f"status = 'pending' AND created_at < now() - interval '{days} days'" in source
