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

from app.db.seed import pre_registration, starter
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
        assert details.email and details.email.endswith(f"@{starter.EMAIL_DOMAIN}")
    phones = [r.phone for r in pre_registration.REQUESTS]
    assert len(set(phones)) == len(phones)


def test_each_request_has_its_own_fixed_key_and_a_stable_body() -> None:
    keys = {sid(pre_registration.PRE_REGISTRATION_KEY, r.n) for r in pre_registration.REQUESTS}
    assert len(keys) == len(pre_registration.REQUESTS)
    first = [request_hash(r.body()) for r in pre_registration.REQUESTS]
    assert first == [request_hash(r.body()) for r in pre_registration.REQUESTS]


@pytest.mark.parametrize("day", range(14))                    # the two weeks after a reset
def test_the_seeded_requests_show_for_the_first_7_days_of_the_window(day: int) -> None:
    """D96, amended 23 Dec: on a demo server the purge deletes them after 7 days, so they show
    on days 0 to 6 after a reset and the queue is empty after that until the next reset."""
    assert (day < pre_registration.RETENTION_DAYS) == (day < 7)


def test_the_code_comes_only_from_the_server_s_settings(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(pre_registration.CODE_VARIABLE, raising=False)
    assert pre_registration.configured_code() is None
    monkeypatch.setenv(pre_registration.CODE_VARIABLE, "  ")
    assert pre_registration.configured_code() is None
    monkeypatch.setenv(pre_registration.CODE_VARIABLE, " a-Valid_code-0123456 ")
    assert pre_registration.configured_code() == "a-Valid_code-0123456"


@pytest.mark.parametrize(
    "bad", ["short-code", "has a space in it ok", "x" * 65, "semi;colon-0123456"])
def test_an_invalid_code_is_refused_without_showing_it(
        monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv(pre_registration.CODE_VARIABLE, bad)
    with pytest.raises(ValueError) as refused:
        pre_registration.configured_code()
    assert bad.strip() not in str(refused.value)


def test_without_a_code_the_seed_touches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.delenv(pre_registration.CODE_VARIABLE, raising=False)
    engine: Any = object()                      # never used: no connection is made
    assert pre_registration.run(engine) == 0


# ============================================================================== in the database

def _write(code: str | None, **kwargs: Any) -> int:
    async def go() -> int:
        engine = _as_migrator()
        try:
            async with engine.begin() as conn:
                async with AsyncSession(bind=conn) as db:
                    return await pre_registration.write(db, FakeCipher(), code, **kwargs)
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
    assert _write(code, tenant=tenant) == 2
    assert _write(code, tenant=tenant) == 2                    # a rerun sends, stores nothing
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
def test_the_server_s_code_replaces_an_earlier_one(admin_engine: Engine) -> None:
    tenant, old = make_tenant(admin_engine), f"old-code-{uuid.uuid4().hex[:12]}"
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.tenant SET pre_registration_code = :c, "
                       "pre_registration_enabled = false WHERE id = :t"), {"c": old, "t": tenant})
    new = f"seed-test-{uuid.uuid4().hex[:12]}"
    assert _write(new, tenant=tenant) == 2
    assert tuple(_tenant(admin_engine, tenant)) == (new, True)
    assert len(_requests(admin_engine, tenant)) == 2


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_without_a_code_the_form_stays_off_and_gets_nothing(admin_engine: Engine) -> None:
    tenant = make_tenant(admin_engine)
    assert _write(None, tenant=tenant) == 0
    assert tuple(_tenant(admin_engine, tenant)) == (None, False)
    assert _requests(admin_engine, tenant) == [] and _audit_rows(admin_engine, tenant) == 0


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_every_clinic_s_own_purge_still_keeps_30_days(admin_engine: Engine) -> None:
    """The demo purge is a function of its own (0054); 0009's rule for every clinic is
    unchanged."""
    with admin_engine.connect() as c:
        source = c.execute(text("SELECT prosrc FROM pg_proc p JOIN pg_namespace n "
                                "ON n.oid = p.pronamespace WHERE n.nspname = 'admin' "
                                "AND p.proname = 'purge_expired_runtime_rows'")).scalar_one()
    assert "status = 'pending' AND created_at < now() - interval '30 days'" in source
