"""The audit chain check (audit_verify.py): problems and heads from the database's own check,
truncation through anchors, and the exit status. Synthetic IDs and hashes only; the database
function's own tamper test is app/db/tests/test_db_rules.py (an edited row is a hash
mismatch)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.core import audit_verify as av

CLINIC_A, CLINIC_B = str(uuid4()), str(uuid4())
HASH_A, HASH_B = "a" * 64, "b" * 64


def row(tenant: str | None, head_seq: int | None = None, head_hash: str | None = None,
        seq: int | None = None, audit_id: int | None = None,
        problem: str | None = None) -> Any:
    return SimpleNamespace(tenant_id=tenant, head_seq=head_seq, head_hash=head_hash, seq=seq,
                           audit_id=audit_id, problem=problem)


class FakeConn:
    def __init__(self, rows: list[Any]) -> None:
        self.rows, self.sql = rows, ""

    async def execute(self, statement: Any) -> Any:
        self.sql = str(statement)
        return SimpleNamespace(all=lambda: self.rows)


async def test_an_edited_event_is_reported_and_fails_the_run(
        caplog: pytest.LogCaptureFixture) -> None:
    conn: Any = FakeConn([
        row(CLINIC_A, 12, HASH_A),
        row(CLINIC_A, seq=7, audit_id=901, problem="hash mismatch: event content was altered"),
        row(CLINIC_B, 3, HASH_B)])
    chains = await av.read_chains(conn)
    assert "audit.verify_audit_chains()" in conn.sql
    assert chains[CLINIC_A].problems == [
        "event 7 (row 901): hash mismatch: event content was altered"]
    assert chains[CLINIC_B].problems == [] and chains[CLINIC_B].head_seq == 3
    with caplog.at_level("INFO"):
        assert av.report(chains) == 1
    assert "broken: 1" in caplog.text


async def test_intact_chains_pass() -> None:
    conn: Any = FakeConn([row(CLINIC_A, 12, HASH_A), row(None, 2, HASH_B)])
    chains = await av.read_chains(conn)
    assert set(chains) == {CLINIC_A, "platform"}
    assert av.report(chains) == 0


def test_a_shortened_chain_is_caught_by_its_anchor() -> None:
    chains = {CLINIC_A: av.Chain(10, HASH_A)}
    av.check_anchors(chains, {CLINIC_A: [12, HASH_B]})
    assert chains[CLINIC_A].problems == ["chain shortened: head 10, anchored at 12"]


def test_a_rewritten_head_is_caught_by_its_anchor() -> None:
    chains = {CLINIC_A: av.Chain(12, HASH_A)}
    av.check_anchors(chains, {CLINIC_A: [12, HASH_B]})
    assert chains[CLINIC_A].problems == ["head event 12 differs from its anchor"]


def test_a_vanished_chain_is_caught_by_its_anchor() -> None:
    chains: dict[str, av.Chain] = {}
    av.check_anchors(chains, {CLINIC_B: [4, HASH_B]})
    assert chains[CLINIC_B].problems == ["chain missing (anchored at event 4)"]


def test_a_longer_chain_passes_its_anchor() -> None:
    chains = {CLINIC_A: av.Chain(20, HASH_A)}
    av.check_anchors(chains, {CLINIC_A: [12, HASH_B]})
    assert chains[CLINIC_A].problems == []


def test_anchors_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "anchors.json"
    path.write_text(json.dumps(av.anchors_of({CLINIC_A: av.Chain(12, HASH_A)})))
    assert av.load_anchors(path) == {CLINIC_A: [12, HASH_A]}


@pytest.mark.parametrize("content", ['["x"]', '{"not-a-uuid": [1, "h"]}',
                                     f'{{"{CLINIC_A}": ["1", "h"]}}'])
def test_a_bad_anchors_file_is_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "anchors.json"
    path.write_text(content)
    with pytest.raises((SystemExit, ValueError)):
        av.load_anchors(path)


async def test_it_needs_the_maintenance_role() -> None:
    with pytest.raises(SystemExit, match="MAINTENANCE_DATABASE_URL"):
        await av.run(SimpleNamespace(maintenance_database_url=None))  # type: ignore[arg-type]


async def test_the_log_carries_no_event_content(caplog: pytest.LogCaptureFixture) -> None:
    conn: Any = FakeConn([row(CLINIC_A, seq=2, audit_id=5, problem="gap: expected chain_seq 1")])
    with caplog.at_level("INFO"):
        av.report(await av.read_chains(conn))
    assert "gap: expected chain_seq 1" in caplog.text and HASH_A not in caplog.text
