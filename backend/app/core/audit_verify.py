"""Checks the audit trail's hash chain, ``python -m app.core.audit_verify [--anchors FILE]``.

``audit.audit_event`` is append-only and SHA-256 hash-chained per clinic: the insert trigger
(``shri_audit_chain``) gives each event the next ``chain_seq``, the previous event's hash and its
own hash, and ``shri_audit_verify(clinic)`` finds a gap, a broken link or an edited event. This
job runs that check for every clinic and exits 1 if any clinic's chain is broken.

- **Role:** ``shri_maintenance`` (MAINTENANCE_DATABASE_URL), through
  ``audit.verify_audit_chains()`` (Anand; **STAND-IN SIGNATURE** until his migration lands):
  SECURITY DEFINER, pinned search_path, EXECUTE for shri_maintenance only, one row per clinic
  with its head (``problem`` NULL) and one row per problem. It returns sequence numbers, row
  IDs, hashes and problem codes only, never an event's content.
- **Truncation:** a chain checks itself, so cutting off its newest events leaves a valid,
  shorter chain. ``--anchors FILE`` compares each clinic's head with the heads written by the
  last run (``--write-anchors FILE``): a head that moved back, or a clinic that vanished, is a
  problem. Keep the anchors file outside the database (the deploy kit's backup bucket).
- **Logs:** clinic IDs, sequence numbers, row IDs and problem codes only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)

_VERIFY = text("SELECT tenant_id, head_seq, head_hash, seq, audit_id, problem "
               "FROM audit.verify_audit_chains()")


@dataclass
class Chain:
    head_seq: int = 0
    head_hash: str | None = None
    problems: list[str] = field(default_factory=list)


def _clinic(value: Any) -> str:
    return str(value) if value is not None else "platform"


async def read_chains(conn: AsyncConnection) -> dict[str, Chain]:
    """Each clinic's head and problems, from the database's own check."""
    chains: dict[str, Chain] = {}
    for row in (await conn.execute(_VERIFY)).all():
        chain = chains.setdefault(_clinic(row.tenant_id), Chain())
        if row.problem is None:
            chain.head_seq, chain.head_hash = int(row.head_seq or 0), row.head_hash
        else:
            chain.problems.append(f"event {row.seq} (row {row.audit_id}): {row.problem}")
    return chains


def check_anchors(chains: dict[str, Chain], anchors: dict[str, Any]) -> None:
    """Adds a problem for each clinic whose head moved back since the anchors were written."""
    for clinic, anchor in anchors.items():
        seq, digest = int(anchor[0]), anchor[1]
        chain = chains.get(clinic)
        if chain is None:
            chains[clinic] = Chain(problems=[f"chain missing (anchored at event {seq})"])
        elif chain.head_seq < seq:
            chain.problems.append(f"chain shortened: head {chain.head_seq}, anchored at {seq}")
        elif chain.head_seq == seq and chain.head_hash != digest:
            chain.problems.append(f"head event {seq} differs from its anchor")


def anchors_of(chains: dict[str, Chain]) -> dict[str, list[Any]]:
    return {clinic: [c.head_seq, c.head_hash] for clinic, c in sorted(chains.items())
            if c.head_hash is not None}


def load_anchors(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: not an anchors file")
    for clinic, anchor in data.items():
        if clinic != "platform":
            UUID(clinic)
        if not (isinstance(anchor, list) and len(anchor) == 2 and isinstance(anchor[0], int)):
            raise SystemExit(f"{path}: bad anchor for {clinic}")
    return data


async def run(settings: Settings, anchors: dict[str, Any] | None = None) -> dict[str, Chain]:
    if settings.maintenance_database_url is None:
        raise SystemExit("MAINTENANCE_DATABASE_URL is not configured (the shri_maintenance role)")
    engine = create_async_engine(settings.maintenance_database_url.get_secret_value(),
                                 poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            chains = await read_chains(conn)
    finally:
        await engine.dispose()
    if anchors:
        check_anchors(chains, anchors)
    return chains


def report(chains: dict[str, Chain]) -> int:
    """Logs each clinic's result; 1 if any chain is broken."""
    broken = 0
    for clinic, chain in sorted(chains.items()):
        if chain.problems:
            broken += 1
            for problem in chain.problems:
                log.error("Audit chain of clinic %s: %s", clinic, problem)
        else:
            log.info("Audit chain of clinic %s: intact, %d events", clinic, chain.head_seq)
    log.info("Audit chains checked: %d, broken: %d", len(chains), broken)
    return 1 if broken else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.core.audit_verify")
    parser.add_argument("--anchors", type=Path, help="heads written by the last run")
    parser.add_argument("--write-anchors", type=Path, help="write this run's heads here")
    args = parser.parse_args(argv)
    anchors = load_anchors(args.anchors) if args.anchors else None
    chains = asyncio.run(run(get_settings(), anchors))
    status = report(chains)
    if args.write_anchors and status == 0:
        args.write_anchors.write_text(json.dumps(anchors_of(chains), indent=1) + "\n")
    return status


if __name__ == "__main__":
    sys.exit(main())
