"""Search by history route (D125; contracts/openapi/modules/patients.yaml
searchPatientsByHistory, merged in #525).

**Not mounted yet.** ``api.py`` includes this router once core has the
``patients:history-search`` permission (``require()`` refuses an unknown one at import, so
nothing imports this module but its tests, which stand in for core's row), AIFeature has
``history-search`` (Anand's migration 0037, #514) and the database search is on main (#512,
#529; history_search_repository.HELPER). The rules are in history_search.py.

Order: the permission, then core's per-role switch and hourly limit (``require_feature``), then
the request's session; the rules check the clinic's switch first.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require, tenant_db
from app.core.role_features import require_feature
from app.db.models.enums import AIFeature
from app.modules.ai.repository import SqlAIRepository
from app.modules.ai.service import ensure_enabled

from . import history_search, schemas
from .access import AuditHooks, audit_hooks
from .api import Repo
from .history_search_repository import HelperBackend, HistorySearchBackend

router = APIRouter(tags=["patients"])

DB = Annotated[AsyncSession, Depends(tenant_db)]
Audit = Annotated[AuditHooks, Depends(audit_hooks)]
FEATURE = "history-search"


def backend() -> HistorySearchBackend:
    """The database search (a dependency, so tests can replace it)."""
    return HelperBackend()


def clinic_switch() -> history_search.ClinicSwitch:
    """AI and ``history-search`` on for the clinic, as for every AI feature (409 otherwise)."""
    async def check(db: AsyncSession) -> None:
        await ensure_enabled(db, SqlAIRepository(), AIFeature(FEATURE))
    return check


@router.post("/patients/history-search", operation_id="searchPatientsByHistory",
             response_model=schemas.HistorySearchResult, response_model_exclude_none=True)
async def search_patients_by_history(
    user: Annotated[CurrentUser, Depends(require("patients:history-search"))],
    _switch: Annotated[CurrentUser, Depends(require_feature(FEATURE))],
    body: schemas.HistorySearchRequest, request: Request, db: DB, repo: Repo, audit: Audit,
    search: Annotated[HistorySearchBackend, Depends(backend)],
    switch: Annotated[history_search.ClinicSwitch, Depends(clinic_switch)],
) -> schemas.HistorySearchResult:
    """No export: one page per request, at most 50, with the count."""
    found = await history_search.search(db, search, repo, switch, user, body)
    audit.patients(request, found.patient_ids)            # x-audit patient "result"
    audit.detail(request, "read", found.audit_reason)     # the coded criteria (D125)
    return found.result
