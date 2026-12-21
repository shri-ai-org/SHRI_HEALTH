"""getPatientOverview (patients.yaml, #635 Stage 2): the visit page's left column in one call.
The route is thin; overview_service.py holds the rules. Each reader goes through its own module's
service or read-only helper, so that module's chart check, facility scope and record rules
apply (core's ``ensure_chart_access`` is every module's chart check). Core audits the read
against the path's patient (x-audit R phi-read)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import ensure_chart_access
from app.core.deps import CurrentUser, require
from app.db import timeline

from ..ai import care_gap_reader
from ..ai.rule_lines import CareGapList
from ..eligibility import repository as eligibility
from ..imaging import service as imaging_service
from ..imaging.repository import SqlImagingRepository
from ..medications import schemas as medication_schemas
from ..medications import service as medications_service
from ..medications.repository import SqlMedicationRepository
from ..orders import service as results_service
from ..orders.repository import SqlResultsRepository
from ..patients.insurance_repository import SqlInsuranceRepository
from . import overview_schemas as ov
from . import overview_service as oservice
from . import service
from .api import DB, Check, PatientId, Repo
from .flowsheets_repository import SqlFlowsheetRepository
from .schemas import CodeableConcept, EncounterSummary, Vital
from .workspace_api import _allergies, _problems

router: APIRouter = APIRouter(tags=["patients"])

#: Lab interpretation codes (HL7 v3 ObservationInterpretation) that mark a report.
ABNORMAL = frozenset({"L", "H", "LL", "HH", "A", "AA"})
CRITICAL = frozenset({"LL", "HH", "AA"})


def _title(code: CodeableConcept, fallback: str) -> str:
    found = code.text or next((c.display or c.code for c in code.codings), None)
    return (found or fallback)[:200]


async def _insurance(db: AsyncSession, user: CurrentUser, patient_id: UUID, today: date
                     ) -> ov.OverviewInsurance:
    """The primary coverage in force today (lowest order) and the payer's latest answer for it."""
    found = await SqlInsuranceRepository().list_coverages(db, patient_id, limit=50, offset=0)
    active = sorted((c for c in found if c.status == "active"
                     and (c.start_date is None or c.start_date <= today)
                     and (c.end_date is None or c.end_date >= today)), key=lambda c: c.order)
    if not active:
        return ov.OverviewInsurance(status="none")
    primary = active[0]
    answer = await eligibility.latest_answer(db, primary.id)
    status = "not-checked" if answer is None else "active" if answer[0] == "active" else "inactive"
    return ov.OverviewInsurance(status=status, payer_name=primary.payer_name,
                                checked_at=answer[1] if answer else None, coverage_id=primary.id)


async def _medications(db: AsyncSession, user: CurrentUser, patient_id: UUID, status: str,
                       limit: int) -> list[medication_schemas.Medication]:
    found = await medications_service.list_medications(
        db, SqlMedicationRepository(), ensure_chart_access, user, patient_id, status=status,
        limit=limit, cursor=None)
    return found.items


async def _labs(db: AsyncSession, user: CurrentUser, patient_id: UUID, code: str
                ) -> Sequence[timeline.LabPoint]:
    return (await timeline.lab_series(db, patient_id, code, user=user)).points


async def _results(db: AsyncSession, user: CurrentUser, patient_id: UUID, limit: int
                   ) -> list[ov.OverviewResult]:
    """The newest lab reports, imaging reports and (with ``imaging-studies:read``) studies."""
    repo = SqlResultsRepository()
    items: list[ov.OverviewResult] = []
    labs, _ = await results_service.lab_results(db, repo, ensure_chart_access, user, patient_id,
                                                limit=limit, cursor=None)
    for lab in labs:
        at = lab.collected_at or lab.issued_at
        flags = {o.interpretation for o in lab.observations if o.interpretation}
        if at is not None:
            items.append(ov.OverviewResult(
                type="lab-report", id=lab.id, title=_title(lab.code, "Lab report"),
                effective_at=at, status=lab.status, abnormal=bool(flags & ABNORMAL),
                critical=bool(flags & CRITICAL)))
    reports, _ = await results_service.imaging_reports(db, repo, ensure_chart_access, user,
                                                       patient_id, limit=limit, cursor=None)
    for report in reports:
        at = report.studied_at or report.issued_at
        if at is not None:
            items.append(ov.OverviewResult(
                type="imaging-report", id=report.id, title=_title(report.code, "Imaging report"),
                effective_at=at, status=report.status, abnormal=False, critical=False))
    if user.can("imaging-studies:read"):
        studies = await imaging_service.list_studies(
            db, SqlImagingRepository(), ensure_chart_access, user, patient_id, report_id=None,
            include_entered_in_error=False, limit=limit, cursor=None)
        for study in studies.items:
            if study.started_at is not None:
                title = study.description or ", ".join(study.modalities) or "Imaging study"
                items.append(ov.OverviewResult(
                    type="imaging-study", id=study.id, title=title[:200],
                    effective_at=study.started_at, status=study.status, abnormal=False,
                    critical=False))
    items.sort(key=lambda i: (i.effective_at, str(i.id)), reverse=True)
    return items[:limit]


async def _care_gaps(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> CareGapList:
    """listCareGaps' answer as it is: once the user may open the patient, care gaps read the
    whole chart (D138)."""
    return CareGapList.model_validate(
        await care_gap_reader.list_care_gaps(db, user, patient_id))


async def _last_flowsheet(db: AsyncSession, user: CurrentUser, patient_id: UUID
                          ) -> tuple[datetime, UUID] | None:
    found = await SqlFlowsheetRepository().entries(
        db, patient_id, facility_ids=list(user.facility_ids), limit=1)
    return (found[0].effective_at, found[0].encounter_id) if found else None


def overview_parts(repo: Repo, check: Check) -> oservice.Parts:
    async def open_chart(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> None:
        await check(db, user, patient_id)  # 404 unknown, 403 break-glass-required (D37)

    async def vitals(db: AsyncSession, user: CurrentUser, patient_id: UUID, vital_type: str,
                     limit: int) -> list[Vital]:
        found, _ = await service.list_vitals(
            db, repo, check, user, patient_id, vital_type=vital_type, date_from=None,
            date_to=None, include_entered_in_error=False, limit=limit, cursor=None)
        return found

    async def visits(db: AsyncSession, user: CurrentUser, patient_id: UUID, limit: int
                     ) -> tuple[list[EncounterSummary], bool]:
        found, next_cursor = await service.list_for_patient(
            db, repo, check, user, patient_id, status=None, date_from=None, date_to=None,
            limit=limit, cursor=None)
        return found, next_cursor is not None

    return oservice.Parts(
        open_chart=open_chart, insurance=_insurance, allergies=_allergies, problems=_problems,
        medications=_medications, vitals=vitals, labs=_labs, visits=visits, results=_results,
        care_gaps=_care_gaps, last_flowsheet=_last_flowsheet)


Parts = Annotated[oservice.Parts, Depends(overview_parts)]


@router.get("/patients/{patientId}/overview", operation_id="getPatientOverview",
            response_model=ov.PatientOverview, response_model_exclude_none=True)
async def get_patient_overview(
    user: Annotated[CurrentUser, Depends(require("patients:read"))],
    patient_id: PatientId, db: DB, parts: Parts,
) -> ov.PatientOverview:
    return await oservice.overview(db, parts, user, patient_id, datetime.now(UTC))
