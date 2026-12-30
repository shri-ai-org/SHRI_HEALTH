"""Imaging analysis bodies (#635 W7 and Stage 3; contracts/openapi/modules/ai.yaml:
ImagingAnalysis, its findings card and its request). Research use only, not for diagnosis
(D133, D137, D144)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from ..patients.schemas import StaffRef
from .imaging_analyses import NOTICE, Analysis, Status
from .imaging_findings_card import CardKind, ImagingFindingsCard, findings_card
from .imaging_jobs import Kind
from .schemas import Closed, Out


class ImagingAnalysisCreate(Closed):
    imaging_study_id: UUID
    #: ``ischemic`` (MRI, DeepISLES, D137) is accepted and answered 503 until its container is
    #: wired, as the contract says for a kind without its model.
    kind: CardKind


class ImagingModel(Out):
    name: str
    version: str
    license: str


class LungNodule(Out):
    number: int
    diameter_mm: float
    volume_ml: float


class ImagingFindings(Out):
    bleed_volume_ml: float | None = None
    core_volume_ml: float | None = None
    at_risk_volume_ml: float | None = None
    lesion_volume_ml: float | None = None
    nodule_count: int | None = None
    nodules: list[LungNodule] | None = None


class ImagingAnalysis(Out):
    id: UUID
    imaging_study_id: UUID
    patient_id: UUID
    kind: Kind
    status: Status
    precomputed: bool
    requested_at: datetime
    requested_by: StaffRef
    completed_at: datetime | None = None
    model: ImagingModel | None = None
    runtime_seconds: int | None = None
    findings: ImagingFindings | None = None
    findings_card: ImagingFindingsCard | None = None
    overlay_series_uid: str | None = None
    failure_reason: str | None = None
    research_use_notice: Literal["Research use only, not for diagnosis."] = NOTICE
    acknowledged_at: datetime | None = None
    acknowledged_by: StaffRef | None = None


class ImagingAnalysisList(Out):
    items: list[ImagingAnalysis]
    next_cursor: str | None = None


def as_contract(a: Analysis) -> ImagingAnalysis:
    """The findings are there only for a run that succeeded, and the reason only for one that
    failed, whatever the row holds."""
    result = a.result
    done = result is not None and a.status == "succeeded"
    model = None
    if result is not None and result.model_name and result.model_version and result.license:
        model = ImagingModel(name=result.model_name, version=result.model_version,
                             license=result.license)
    findings = None
    if done and result is not None:
        nodules = None if result.nodules is None else [
            LungNodule(number=n.number, diameter_mm=n.diameter_mm, volume_ml=n.volume_ml)
            for n in result.nodules]
        findings = ImagingFindings(**result.volumes, nodule_count=result.nodule_count,
                                   nodules=nodules)
    card = (findings_card(a.kind, findings, model.name if model else None)
            if findings is not None else None)
    acknowledged_by = (StaffRef(id=a.acknowledged_by_id, display_name=a.acknowledged_by_name)
                       if a.acknowledged_by_id and a.acknowledged_by_name else None)
    return ImagingAnalysis(
        id=a.id, imaging_study_id=a.study_id, patient_id=a.patient_id, kind=a.kind,
        status=a.status, precomputed=a.precomputed, requested_at=a.requested_at,
        requested_by=StaffRef(id=a.requested_by_id, display_name=a.requested_by_name),
        completed_at=a.completed_at, model=model,
        runtime_seconds=result.runtime_seconds if result is not None else None,
        findings=findings, findings_card=card,
        overlay_series_uid=result.overlay_series_uid if done and result is not None else None,
        failure_reason=result.failure_reason
        if result is not None and a.status == "failed" else None,
        acknowledged_at=a.acknowledged_at, acknowledged_by=acknowledged_by)
