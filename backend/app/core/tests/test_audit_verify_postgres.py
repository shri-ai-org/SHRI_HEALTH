"""The audit chain check against the real schema, as shri_maintenance: it reads every chain's
head through Anand's audit.verify_audit_chains() (0061), reports an edited event, and catches a
cut-off tail through its anchors. Needs TEST_DATABASE_URL, migrated to head; skipped otherwise.
Synthetic events only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.core import audit_verify as av
from app.core.config import Settings
from app.core.db import Database
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    make_tenant,
    switch_to_role,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]


@pytest.fixture
async def maintenance() -> AsyncIterator[Database]:
    found = Database(Settings(environment="test", database_url=TEST_DATABASE_URL))
    switch_to_role(found.engine.sync_engine, "shri_maintenance", require_search_path=False)
    yield found
    await found.dispose()


def _events(admin: Engine, tenant: UUID, n: int) -> list[tuple[int, int]]:
    """``n`` synthetic events in the clinic's chain; (chain_seq, id) of each."""
    rows = []
    with admin.begin() as c:
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(tenant)})
        for _ in range(n):           # one statement each: the trigger chains from the last row
            rows.append(tuple(c.execute(text(
                "INSERT INTO audit.audit_event (tenant_id, actor_type, actor_display, action, "
                "category, outcome, entity_type, entity_id) VALUES (:t, 'system', "
                "'Synthetic Auditor', 'read', 'phi-read', 'success', 'Patient', 'synthetic') "
                "RETURNING chain_seq, id"), {"t": tenant}).one()))
    return rows


async def _chains(db: Database) -> dict[str, av.Chain]:
    async with db.engine.connect() as conn:
        found = await av.read_chains(conn)
        await conn.rollback()
    return found


async def test_an_intact_clinic_reports_its_head_and_passes(
        admin_engine: Engine, maintenance: Database) -> None:
    tenant = make_tenant(admin_engine)
    events = _events(admin_engine, tenant, 3)
    chain = (await _chains(maintenance))[str(tenant)]
    assert chain.problems == []
    assert chain.head_seq == events[-1][0] and chain.head_hash
    assert "platform" in await _chains(maintenance)


async def test_an_edited_event_fails_the_run(admin_engine: Engine,
                                             maintenance: Database) -> None:
    tenant = make_tenant(admin_engine)
    events = _events(admin_engine, tenant, 3)
    with admin_engine.begin() as c:              # past the append-only trigger, as an attacker
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE audit.audit_event SET actor_display = 'Edited' WHERE id = :i"),
                  {"i": events[1][1]})
    chains = await _chains(maintenance)
    assert any(f"(row {events[1][1]})" in p for p in chains[str(tenant)].problems)
    assert av.report({str(tenant): chains[str(tenant)]}) == 1


async def test_a_cut_off_tail_is_caught_by_the_anchors(admin_engine: Engine,
                                                      maintenance: Database) -> None:
    tenant = make_tenant(admin_engine)
    events = _events(admin_engine, tenant, 3)
    anchors = av.anchors_of(await _chains(maintenance))
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM audit.audit_event WHERE id = :i"), {"i": events[-1][1]})
    chains = await _chains(maintenance)
    assert chains[str(tenant)].problems == []    # no link broken: only the anchor sees it
    av.check_anchors(chains, anchors)
    assert any("chain shortened" in p for p in chains[str(tenant)].problems)


async def test_the_maintenance_role_reads_no_audit_row_itself(maintenance: Database) -> None:
    async with maintenance.engine.connect() as conn:
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute(text("SELECT 1 FROM audit.audit_event LIMIT 1"))
