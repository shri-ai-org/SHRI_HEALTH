"""The scheduled clean-up of core's runtime tables, ``python -m app.core.maintenance`` (0005).

Runs ``admin.purge_expired_runtime_rows()`` as ``shri_maintenance`` (MAINTENANCE_DATABASE_URL,
core's ``maintenance_database_url`` setting): expired sessions, idempotency records, live-event
rows and finished operations, for every clinic. That role may only EXECUTE the purge functions
and sees no table (D23), so this job can do nothing else. The deploy kit runs it hourly, after
the files purge (``python -m app.modules.files.purge``), as one one-shot container
(``deploy.sh maintain``).

On a demo server (``SHRI_DEMO=true``, never in production) it then runs
``admin.purge_demo_pre_registrations()`` (0054, D96): the demo clinic's pre-registrations older than
the reset's 7-day setting. The function is a no-op anywhere else, and shri_maintenance may only
EXECUTE it; the job reports its count as ``pre_registration (demo)``.

Only the table names and counts are logged: no IDs, no patient data.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)

_PURGE = text("SELECT table_name, deleted FROM admin.purge_expired_runtime_rows()")
_DEMO_PURGE = text("SELECT admin.purge_demo_pre_registrations()")
DEMO_PURGE_KEY = "pre_registration (demo)"


async def purge_runtime_rows(conn: AsyncConnection) -> dict[str, int]:
    """Runs the purge in the caller's transaction; returns the rows deleted per table."""
    rows = (await conn.execute(_PURGE)).all()
    return {str(name): int(deleted) for name, deleted in rows}


def demo_purge_on(settings: Settings) -> bool:
    """The demo pre-registration purge runs only on a demo server, never in production."""
    return settings.shri_demo and settings.environment != "production"


async def purge(conn: AsyncConnection, settings: Settings) -> dict[str, int]:
    """The runtime purge, then (demo servers only) the demo pre-registration purge, in one
    transaction."""
    counts = await purge_runtime_rows(conn)
    if demo_purge_on(settings):
        counts[DEMO_PURGE_KEY] = int((await conn.execute(_DEMO_PURGE)).scalar_one())
    return counts


async def run(settings: Settings) -> dict[str, int]:
    if settings.maintenance_database_url is None:
        raise SystemExit("MAINTENANCE_DATABASE_URL is not configured (the shri_maintenance role)")
    engine = create_async_engine(settings.maintenance_database_url.get_secret_value(),
                                 poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            return await purge(conn, settings)
    finally:
        await engine.dispose()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    counts = asyncio.run(run(get_settings()))
    log.info("Runtime purge: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
