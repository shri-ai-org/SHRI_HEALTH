"""History-search translation routes (D125; contracts/openapi/modules/ai.yaml
createHistorySearchTranslation, getHistorySearchTranslation).

**Not mounted yet.** ``api.py`` includes this router once core has the
``patients:history-search`` permission and AIFeature has ``history-search`` (Anand's migration
0037, #514); before that ``require()`` refuses the unknown permission at import, so nothing
imports this module but its tests, which stand in for core's permission rows. Routing is then
one line in api.py (``router.include_router(history_api.router)``).

The model gets the typed text only (history_translation.py); codes come from our own code
tables through the code search the screens use (``GET /codes``): the best ICD-10-CM match, the
RxNorm ingredient of the best prescribable product, the best LOINC match. The typed text is
never logged or stored.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require, tenant_db
from app.core.long_running import accepted
from app.core.role_features import require_feature

from . import history_translation as ht
from .api import Model, Repo
from .schemas import HistorySearchTranslation, HistorySearchTranslationCreate

router = APIRouter(tags=["ai"])

DB = Annotated[AsyncSession, Depends(tenant_db)]


def table_lookup(db: DB) -> ht.CodeLookup:
    """The lookup on the request's own session (a dependency, so tests can replace it)."""
    return ht.code_tables(db)


async def clinic_today(db: DB, repo: Repo) -> dt.date:
    """Today in the clinic's time zone, for relative dates ("last year")."""
    return dt.datetime.now(ZoneInfo(await repo.clinic_time_zone(db))).date()


@router.post("/ai/history-search-translations", operation_id="createHistorySearchTranslation",
             status_code=202, responses={202: {"description": "The operation (core's Operation)."}})
async def create_history_search_translation(
    user: Annotated[CurrentUser, Depends(require("patients:history-search"))],
    # After the permission (parameters resolve in order): the per-role switch and the hourly
    # limit (core/role_features.py), so a refused permission never counts against the limit.
    _switch: Annotated[CurrentUser, Depends(require_feature("history-search"))],
    body: HistorySearchTranslationCreate, db: DB, repo: Repo, ai_model: Model,
    lookup: Annotated[ht.CodeLookup, Depends(table_lookup)],
    today: Annotated[dt.date, Depends(clinic_today)],
) -> JSONResponse:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it. The
    typed text is never logged."""
    operation = await ht.create(db, repo, ai_model, lookup, user, body, today)
    return accepted(operation)


@router.get("/ai/history-search-translations/{translationId}",
            operation_id="getHistorySearchTranslation", response_model=HistorySearchTranslation,
            response_model_exclude_none=True)
async def get_history_search_translation(
    user: Annotated[CurrentUser, Depends(require("patients:history-search"))],
    translation_id: Annotated[UUID, Path(alias="translationId")], db: DB, repo: Repo,
) -> HistorySearchTranslation:
    return await ht.get(db, repo, user, translation_id)
