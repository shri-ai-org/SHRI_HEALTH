"""AI API, batch 7 (contracts/openapi/modules/ai.yaml): AI-01's note drafts, the decision on an AI
suggestion, transcripts and the clinic's AI settings. Each route's operation_id is the contract's
operationId; the permission (``require``) is the first dependency. Routes that touch a chart run
the facility and restricted-chart checks (D37) and name the patient for core's audit (x-audit
patient ``result``): category ``ai`` for the draft and the decision, ``phi-read`` for the
transcript, ``admin`` for the settings.

Not mounted yet (see the module's report): createEncounterAudio and createTranscription (no
speech service, no upload rule for ``encounter-audio`` and no server-generated file purpose for
transcripts). createChartSummary and getChartSummary (AI-02) read the chart within the
caller's own request, through each module's service (no delegated token while AI runs inside
the API; #255, Thulasi on #85).

The pieces from other owners are FastAPI dependencies, so the tests can replace them: the model
(config.py), the file service's store and crypto (Anand's), core's chart check and audit hook,
and the note template (practice setup's repository, Anand's).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core import audit as core_audit
from app.core.deps import CurrentUser, require, tenant_db
from app.core.errors import AppError, Forbidden, NotFound
from app.core.long_running import accepted
from app.core.role_features import FeatureRateLimited, require_feature
from app.db import timeline as db_timeline
from app.db.fhir_store import SqlFhirStore
from app.db.models import systems
from app.db.terminology import search as code_search
from app.modules.codes import synonyms
from app.modules.encounters import diagnoses_service as encounter_diagnoses
from app.modules.encounters import flowsheets_service, notes_service
from app.modules.encounters import service as encounters_service
from app.modules.encounters.ai_drafts import EncounterNoteDrafts
from app.modules.encounters.diagnoses_repository import SqlDiagnosisRepository
from app.modules.encounters.diagnoses_schemas import DiagnosisCreate
from app.modules.encounters.flowsheets_repository import SqlFlowsheetRepository
from app.modules.encounters.notes_repository import SqlNoteRepository
from app.modules.encounters.repository import EncounterHead, SqlEncounterRepository
from app.modules.encounters.schemas import Coding, FollowUpInterval, FollowUpRequestPut
from app.modules.encounters.service import readable
from app.modules.files.crypto import FileCrypto, file_crypto
from app.modules.files.storage import FileStore, file_store
from app.modules.history import service as history_service
from app.modules.history.repository import SqlAllergyRepository, SqlHistoryRepository
from app.modules.medications import api as medications_api
from app.modules.medications import medication_alerts as medication_alerts_service
from app.modules.medications import medication_rules, refill_service
from app.modules.medications import schemas as medication_schemas
from app.modules.medications import service as medications_service
from app.modules.medications.repository import SqlMedicationRepository
from app.modules.orders import order_service
from app.modules.orders import schemas as order_schemas
from app.modules.orders import service as orders_service
from app.modules.orders.order_repository import SqlOrderRepository
from app.modules.orders.repository import SqlResultsRepository
from app.modules.patients import history_search as patients_history
from app.modules.patients.history_search_repository import HelperBackend
from app.modules.patients.repository import SqlPatientRepository
from app.modules.patients.schemas import HistorySearchRequest
from app.modules.practice_setup.repository import SqlSetupRepository
from app.modules.scheduling import service as scheduling_service
from app.modules.scheduling.reference import reference as scheduling_reference

from . import ambient, assistant, care_gap_reader, follow_up_plan, labels, rule_lines
from . import chart_answers as answers
from . import chart_context as chart_lines
from . import chart_summaries as summaries
from . import coding_suggestions as coding
from . import differentials as ddx
from . import drafts as rules
from . import flowsheet_summaries as trends
from . import history_translation as ht
from . import history_understanding as hu
from . import morning_briefs as briefs
from . import settings as ai_settings
from . import summary as summary_lines
from . import visit_summaries as visits_ai
from .ambient_repository import AmbientRepository
from .config import configured_model
from .model_client import ModelClient
from .repository import AIRepository, SqlAIRepository
from .schemas import (
    AiSettings,
    AiSettingsUpdate,
    AiSuggestion,
    AiSuggestionDecision,
    AmbientSuggestion,
    AmbientSuggestionDecision,
    AmbientSuggestionList,
    AssistantAnswer,
    AssistantQuestionCreate,
    ChartAnswer,
    ChartQuestionCreate,
    ChartSummary,
    ChartSummaryCreate,
    CodingSuggestion,
    CodingSuggestionCreate,
    Differential,
    DifferentialCreate,
    FlowsheetSummary,
    FlowsheetSummaryCreate,
    LabTrend,
    LabTrendPoint,
    MorningBrief,
    MorningBriefCreate,
    NoteDraftCreate,
    PageType,
    RecordingConsent,
    RecordingConsentCreate,
    SourceRef,
    SuggestedCode,
    SuggestedCodeDecision,
    SuggestedQuestionList,
    TemplateSection,
    Transcription,
    VisitSummary,
    VisitSummaryCreate,
    VisitSummaryDecision,
)
from .service import BudgetReached, Gateway, ModelUnavailable, OutputRejected, ensure_enabled
from .transcripts import FileTranscripts, Transcripts

router = APIRouter(tags=["ai"])


def repository() -> AIRepository:
    return SqlAIRepository()


def model(request: Request) -> ModelClient:
    """The configured model, with core's settings: the Claude API key from OpenBao
    (``claude_api_key``, #257), its only source, and the environment the API runs in."""
    settings = request.app.state.settings
    secret = getattr(settings, "claude_api_key", None)
    return configured_model(api_key=secret.get_secret_value() if secret else None,
                            environment=getattr(settings, "environment", None))


def note_drafts() -> rules.Drafts:
    return EncounterNoteDrafts()


def transcripts(store: Annotated[FileStore, Depends(file_store)],
                crypto: Annotated[FileCrypto, Depends(file_crypto)]) -> Transcripts:
    return FileTranscripts(store, crypto)


def chart_check() -> rules.ChartCheck:
    """Core's restricted-chart check (D37; 404 unknown patient, 403 break-glass-required)."""
    return core_access.ensure_chart_access


def audit_patients() -> Any:
    """Core's hook naming the patients of an operation whose x-audit patient is "result"."""
    return core_audit.audit_patients


def template_reader() -> rules.Template:
    """A note template through practice setup's repository (Anand's read; RLS keeps it to the
    clinic)."""
    setup = SqlSetupRepository()

    async def read(db: AsyncSession, template_id: UUID) -> rules.TemplateView | None:
        found = await setup.get_note_template(db, template_id)
        if found is None:
            return None
        return rules.TemplateView(
            id=found.id, name=found.name, note_type_loinc=found.note_type_loinc,
            active=found.active, owner_user_id=found.owner_user_id,
            sections=tuple(TemplateSection(s.section_code, s.title, s.required)
                           for s in sorted(found.sections, key=lambda s: s.sequence)))

    return read


async def _readable(db: AsyncSession, check: rules.ChartCheck, user: CurrentUser,
                    encounter_id: UUID) -> EncounterHead:
    return await readable(db, SqlEncounterRepository(), check, user, encounter_id)


def encounters() -> rules.Encounters:
    return _readable


#: Sensitivity labels (D86): what every chart reader below leaves out of the AI's context.
_GATE = labels.SensitivityGate()


def chart_reader(check: Annotated[rules.ChartCheck, Depends(chart_check)]
                 ) -> chart_lines.ChartReader:
    """What a draft may know of the chart, read through each module's own service as the
    clinician (chart_context.py): a part is read only with its read permission. Nothing with a
    sensitivity label, and nothing of a restricted chart, is read (labels.py)."""
    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID, encounter_id: UUID
                   ) -> chart_lines.ChartContext:
        parts = ("allergies:read", "medications:read", "encounters:read")
        if not any(user.can(p) for p in parts) or await _GATE.chart_closed(db, patient_id):
            return chart_lines.ChartContext()   # nothing to read, or a restricted chart
        allergies: tuple[list[str], list[Any]] = ([], [])
        medications: tuple[list[str], list[Any]] = ([], [])
        diagnoses: tuple[list[str], list[Any]] = ([], [])
        if user.can("allergies:read"):
            found, _ = await history_service.list_allergies(
                db, SqlAllergyRepository(), check, user, patient_id,
                include_entered_in_error=False, limit=chart_lines.LIMIT, cursor=None)
            allergies = await _GATE.keep_pairs(db, chart_lines.allergy_lines(found))
        if user.can("medications:read"):
            listed = await medications_service.list_medications(
                db, SqlMedicationRepository(), check, user, patient_id, status="active",
                limit=chart_lines.LIMIT, cursor=None)
            medications = await _GATE.keep_pairs(db, chart_lines.medication_lines(listed.items))
        if user.can("encounters:read"):
            visit = await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                                 encounter_id)
            diagnoses = await _GATE.keep_pairs(
                db, chart_lines.diagnosis_lines(visit.value.diagnoses))
        return chart_lines.ChartContext(
            allergies=tuple(allergies[0]), medications=tuple(medications[0]),
            diagnoses=tuple(diagnoses[0]),
            sources=tuple(allergies[1] + medications[1] + diagnoses[1]))

    return read


DB = Annotated[AsyncSession, Depends(tenant_db)]
Repo = Annotated[AIRepository, Depends(repository)]
Model = Annotated[ModelClient, Depends(model)]
Drafts = Annotated[rules.Drafts, Depends(note_drafts)]
Texts = Annotated[Transcripts, Depends(transcripts)]
Check = Annotated[rules.ChartCheck, Depends(chart_check)]
Audit = Annotated[Any, Depends(audit_patients)]
Templates = Annotated[rules.Template, Depends(template_reader)]
Readable = Annotated[rules.Encounters, Depends(encounters)]
Chart = Annotated[chart_lines.ChartReader, Depends(chart_reader)]


def _day(moment: datetime | None, time_zone: str | None) -> str:
    """The visit's day in its facility's time zone (D40), not UTC's: an evening visit in San Jose
    is still that day there."""
    if moment is None:
        return "date unknown"
    return (moment.astimezone(ZoneInfo(time_zone)) if time_zone else moment).date().isoformat()


def _cited(line: summary_lines.ChartLine) -> SourceRef:
    return line.source


def summary_reader(check: Annotated[rules.ChartCheck, Depends(chart_check)]
                   ) -> summaries.SummaryReader:
    """The chart a summary may use, read as the clinician through each module's own service
    (summary.py): the recent visits and their diagnoses, active allergies and medications,
    each only with its read permission, the problem list (#280), and recent lab results
    (``results:read``, through the orders reads: final values only, the latest of each test and
    the abnormal ones of the last year, each citing its Observation)."""
    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID
                   ) -> summary_lines.SummaryChart:
        if await _GATE.chart_closed(db, patient_id):
            return summary_lines.SummaryChart(unavailable=(labels.CLOSED,))
        lines: list[summary_lines.ChartLine] = []
        unavailable = ["imaging reports (not in this summary)"]
        if user.can("problems:read"):
            problems, _ = await history_service.page(
                db, check, user, patient_id, SqlHistoryRepository().problems,
                include_entered_in_error=False, limit=chart_lines.LIMIT, cursor=None)
            names, sources = chart_lines.problem_lines(problems)
            lines += [summary_lines.ChartLine(f"Problem list: {name}", source, "Problem list entry")
                      for name, source in zip(names, sources, strict=True)]
        else:
            unavailable.append("the problem list (no permission)")
        if user.can("encounters:read"):
            visits, _ = await encounters_service.list_for_patient(
                db, SqlEncounterRepository(), check, user, patient_id, status=None,
                date_from=None, date_to=None, limit=10, cursor=None)
            for v in visits:
                kind = next((chart_lines.label(c) for c in v.types or []
                             if chart_lines.label(c)), "visit")
                with_whom = (f", with {v.rendering_provider.display_name}"
                             if v.rendering_provider else "")
                found = await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                                     v.id)
                day = _day(v.started_at, found.value.time_zone)
                lines.append(summary_lines.ChartLine(
                    f"Visit: {day}, {kind}, {v.status}{with_whom}",
                    SourceRef("Encounter", v.id), f"Visit of {day}"))
                names, sources = chart_lines.diagnosis_lines(found.value.diagnoses)
                lines += [summary_lines.ChartLine(
                    f"Diagnosis: {name}, at the visit of {day}", source,
                    "Visit diagnosis") for name, source in zip(names, sources, strict=True)]
        else:
            unavailable.append("visits and diagnoses (no permission)")
        if user.can("allergies:read"):
            found_allergies, _ = await history_service.list_allergies(
                db, SqlAllergyRepository(), check, user, patient_id,
                include_entered_in_error=False, limit=chart_lines.LIMIT, cursor=None)
            names, sources = chart_lines.allergy_lines(found_allergies)
            lines += [summary_lines.ChartLine(f"Allergy: {name}", source, "Allergy")
                      for name, source in zip(names, sources, strict=True)]
        else:
            unavailable.append("allergies (no permission)")
        if user.can("medications:read"):
            listed = await medications_service.list_medications(
                db, SqlMedicationRepository(), check, user, patient_id, status="active",
                limit=chart_lines.LIMIT, cursor=None)
            names, sources = chart_lines.medication_lines(listed.items)
            lines += [summary_lines.ChartLine(f"Medication: {name}", source, "Medication list")
                      for name, source in zip(names, sources, strict=True)]
        else:
            unavailable.append("medications (no permission)")
        if user.can("results:read"):
            reports, _ = await orders_service.lab_results(
                db, SqlResultsRepository(), check, user, patient_id,
                limit=chart_lines.LAB_REPORTS, cursor=None)
            names, sources = chart_lines.lab_lines(reports, datetime.now(UTC))
            lines += [summary_lines.ChartLine(f"Lab result: {name}", source, "Lab result")
                      for name, source in zip(names, sources, strict=True)]
        else:
            unavailable.append("lab results (no permission)")
        kept = await _GATE.keep(db, lines, _cited)
        return summary_lines.SummaryChart(lines=tuple(kept), unavailable=tuple(unavailable))

    return read


def day_reader(repo: Annotated[AIRepository, Depends(repository)]) -> briefs.DayReader:
    """The signed-in user's own appointments on a day, through the scheduling service (their
    facility scope): the provider their account is linked to; none without one."""
    async def read(db: AsyncSession, user: CurrentUser, day: date) -> list[briefs.Visit]:
        if not user.can("appointments:read"):
            return []
        provider = await repo.practitioner_of_user(db, user.id)
        if provider is None:
            return []
        found, _, _ = await scheduling_service.list_view(
            db, scheduling_reference(), user, days=(day, day), facility_id=None,
            provider_id=provider, patient_id=None, statuses=briefs.STATUSES,
            limit=briefs.MAX_APPOINTMENTS, offset=0)
        return sorted((briefs.Visit(a.id, a.patient.id, a.start_at, a.appointment_type.name)
                       for a in found), key=lambda v: v.start_at)

    return read


def _vital(v: Any) -> str | None:
    if v.blood_pressure is not None:
        bp = v.blood_pressure
        return f"{bp.systolic.value:g}/{bp.diastolic.value:g} {bp.systolic.unit}"
    if v.value is not None:
        return f"{v.value.value:g} {v.value.unit}"
    return None


def differential_reader(check: Annotated[rules.ChartCheck, Depends(chart_check)],
                        chart: Annotated[summaries.SummaryReader, Depends(summary_reader)]
                        ) -> ddx.VisitReader:
    """The visit a differential or a visit summary may use, read as the clinician
    (differentials.py, visit_summaries.py): its reasons, diagnoses, vital signs and reviewed note
    sections, each only with its read permission; then the chart lines a summary uses. An AI
    section nobody reviewed yet is left out."""
    async def read(db: AsyncSession, user: CurrentUser, encounter_id: UUID) -> ddx.VisitChart:
        found = await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                             encounter_id)
        visit = found.value
        if await _GATE.chart_closed(db, visit.patient_id):
            return ddx.VisitChart(patient_id=visit.patient_id, visit=(),
                                  chart=summary_lines.SummaryChart(unavailable=(labels.CLOSED,)))
        here = SourceRef("Encounter", visit.id)
        lines = [summary_lines.ChartLine(f"Reason for visit: {r}", here, "Reason for visit")
                 for r in (chart_lines.label(c) for c in visit.reasons or []) if r]
        names, sources = chart_lines.diagnosis_lines(visit.diagnoses)
        lines += [summary_lines.ChartLine(f"Diagnosis at this visit: {name}", source,
                                          "Visit diagnosis")
                  for name, source in zip(names, sources, strict=True)]
        if user.can("vitals:read"):
            vitals, _ = await encounters_service.list_vitals(
                db, SqlEncounterRepository(), check, user, visit.patient_id, vital_type=None,
                date_from=None, date_to=None, include_entered_in_error=False, limit=50,
                cursor=None)
            for v in vitals:
                shown = _vital(v)
                if v.encounter_id == visit.id and shown:
                    lines.append(summary_lines.ChartLine(
                        f"Vital sign at this visit: {v.type} {shown}",
                        SourceRef("Observation", v.id), "Vital sign"))
        if user.can("notes:read"):
            _, notes, _ = await notes_service.list_for_encounter(
                db, SqlEncounterRepository(), SqlNoteRepository(), check, user, visit.id,
                status=None, limit=3, cursor=None)
            for summary in notes:
                if summary.status == "entered-in-error":
                    continue
                note = (await notes_service.get(db, SqlEncounterRepository(),
                                                SqlNoteRepository(), check, user,
                                                summary.id)).value
                for section in note.sections:
                    text = " ".join(section.text.split())
                    if not text or section.ai_decision == "pending":
                        continue
                    lines.append(summary_lines.ChartLine(
                        f"Note, {section.title}: {text[:1500]}",
                        SourceRef("Composition", note.id), f"{note.title}, {section.title}"))
        return ddx.VisitChart(patient_id=visit.patient_id,
                              visit=tuple(await _GATE.keep(db, lines, _cited)),
                              chart=await chart(db, user, visit.patient_id))

    return read


def trend_reader(check: Annotated[rules.ChartCheck, Depends(chart_check)]) -> trends.TrendReader:
    """The visit's verified NIHSS and GCS totals (#635 W8), read as the clinician through the
    encounters' service: never a pending one, and nothing else of the chart."""
    async def read(db: AsyncSession, user: CurrentUser, encounter_id: UUID) -> trends.Trend:
        if not user.can("vitals:read"):
            raise Forbidden(code="permission-denied")
        visit = (await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                              encounter_id)).value
        entries = await flowsheets_service.verified_totals(
            db, SqlFlowsheetRepository(), visit.patient_id, encounter_id, trends.MAX_ENTRIES)
        if await _GATE.chart_closed(db, visit.patient_id):
            entries = []
        entries = await _GATE.keep(db, entries, lambda e: SourceRef("Observation", e.id))
        return trends.Trend(visit.patient_id, visit.time_zone, tuple(
            trends.VerifiedTotal(e.id, e.flowsheet, e.total, e.effective_at) for e in entries))

    return read


def visit_of(check: Annotated[rules.ChartCheck, Depends(chart_check)]) -> summaries.VisitOf:
    """The encounter's patient and reason for visit, as the user may read it (facility, D37)."""
    async def read(db: AsyncSession, user: CurrentUser, encounter_id: UUID
                   ) -> tuple[UUID, str | None]:
        found = await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                             encounter_id)
        if (await _GATE.chart_closed(db, found.value.patient_id)
                or await _GATE.labelled(db, [SourceRef("Encounter", encounter_id)])):
            return found.value.patient_id, None
        reasons = [chart_lines.label(r) for r in found.value.reasons or []]
        return found.value.patient_id, "; ".join(r for r in reasons if r) or None

    return read


def schedule_reader() -> summaries.SummaryReader:
    """The front desk's chart for a question: the patient's appointments only, through the
    scheduling service (facility scope, D37), never a reason for visit or a clinical record."""
    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID
                   ) -> summary_lines.SummaryChart:
        if not user.can("appointments:read"):
            return summary_lines.SummaryChart(unavailable=("appointments (no permission)",))
        if await _GATE.chart_closed(db, patient_id):
            return summary_lines.SummaryChart(unavailable=(labels.CLOSED,))
        found, _, _ = await scheduling_service.patient_history(
            db, scheduling_reference(), user, patient_id, date_from=None, date_to=None,
            limit=20, offset=0)
        kept = await _GATE.keep(db, list(answers.schedule_lines(found)), _cited)
        return summary_lines.SummaryChart(lines=tuple(kept),
                                          unavailable=("clinical records (scheduling only)",))

    return read


def visit_patient(visits: Annotated[summaries.VisitOf, Depends(visit_of)]) -> Any:
    async def patient(db: AsyncSession, user: CurrentUser, encounter_id: UUID) -> UUID:
        found, _ = await visits(db, user, encounter_id)
        return found

    return patient


SummaryChartReader = Annotated[summaries.SummaryReader, Depends(summary_reader)]
ScheduleReader = Annotated[summaries.SummaryReader, Depends(schedule_reader)]

#: The most points the Copilot's trend carries (ai.yaml LabTrend.points, maxItems 40): the newest.
_TREND_POINTS = 40


def _trend_value(p: db_timeline.LabPoint) -> str | None:
    if p.value is not None:
        return f"{p.value.normalize():f}"[:17]
    return p.value_text[:17] if p.value_text else None


def _trend_range(p: db_timeline.LabPoint) -> str | None:
    if p.range_text:
        return p.range_text[:64]
    if p.low is not None and p.high is not None:
        return f"{p.low.normalize():f}–{p.high.normalize():f}"[:64]
    return None


def lab_series_reader() -> answers.LabSeriesReader:
    """One analyte over time for the Copilot's trend (D127), through Anand's read-only helper
    (db/timeline.lab_series, #485): the chart check first (D37), final results only, no
    entered-in-error or PSY data. None when the user may not read results or there is no value,
    so the answer names it as unavailable instead of drawing an empty chart."""
    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID, code: str
                   ) -> LabTrend | None:
        if not user.can("results:read") or await _GATE.chart_closed(db, patient_id):
            return None
        series = await db_timeline.lab_series(db, patient_id, code, user=user)
        hidden = await _GATE.labelled(db, [
            *(SourceRef("Observation", p.observation_id) for p in series.points),
            *(SourceRef("DiagnosticReport", p.report_id) for p in series.points
              if p.report_id is not None)])
        points = [LabTrendPoint(
            observation_id=p.observation_id, effective_at=p.date, value=value,
            unit=(p.unit or "")[:32], interpretation=(p.flag or None) and p.flag[:8],
            reference_range=_trend_range(p), report_id=p.report_id)
            for p in series.points if (value := _trend_value(p)) is not None
            and ("Observation", p.observation_id) not in hidden
            and ("DiagnosticReport", p.report_id) not in hidden]
        if not points:
            return None
        return LabTrend(lab_code=code, display=(series.display or code)[:200],
                        points=points[-_TREND_POINTS:])
    return read


LabSeries = Annotated[answers.LabSeriesReader, Depends(lab_series_reader)]


async def _unlabelled_gaps(db: AsyncSession, found: rule_lines.CareGapList
                           ) -> rule_lines.CareGapList:
    """The care gaps, without any that rests on a labelled record (its evidence or its
    population's), before a line is built from them (labels.py); ``partial`` says so."""
    def rests_on(g: rule_lines.CareGap) -> list[SourceRef]:
        return [SourceRef(r.resource_type, r.resource_id)
                for r in (*g.evidence, *g.population_evidence)]
    hidden = await _GATE.labelled(db, (r for g in found.gaps for r in rests_on(g)))
    kept = tuple(g for g in found.gaps
                 if not any((r.resource_type, r.resource_id) in hidden for r in rests_on(g)))
    return found.model_copy(update={"gaps": kept,
                                    "partial": found.partial or len(kept) < len(found.gaps)})


async def _unlabelled_alerts(db: AsyncSession, found: rule_lines.MedicationRuleAlertList
                             ) -> rule_lines.MedicationRuleAlertList:
    """The medication rules' results, without an alert or a rule run that read a labelled
    record (its medication, its lab, any input), before a line is built (labels.py)."""
    def alert_refs(a: rule_lines.MedicationRuleAlert) -> list[SourceRef]:
        return [SourceRef("MedicationRequest", a.medication_id),
                *([SourceRef("Observation", a.observation_id)]
                  if a.observation_id is not None else [])]

    def run_refs(e: rule_lines.MedicationRuleEvaluation) -> list[SourceRef]:
        return [SourceRef(i.resource_type, i.resource_id) for i in e.inputs]

    runs = found.evaluated or ()
    hidden = await _GATE.labelled(db, [*(r for a in found.alerts for r in alert_refs(a)),
                                       *(r for e in runs for r in run_refs(e))])

    def clear(refs: list[SourceRef]) -> bool:
        return not any((r.resource_type, r.resource_id) in hidden for r in refs)
    kept_runs = tuple(e for e in runs if clear(run_refs(e)))
    # An alert goes with its rule's run: a run that read a labelled record (an earlier lab the
    # alert doesn't name, say) takes its alert with it.
    dropped = {e.rule_id for e in runs} - {e.rule_id for e in kept_runs}
    alerts = tuple(a for a in found.alerts
                   if a.rule_id not in dropped and clear(alert_refs(a)))
    removed = len(alerts) < len(found.alerts) or len(kept_runs) < len(runs)
    return found.model_copy(update={
        "alerts": alerts, "partial": found.partial or removed,
        "evaluated": kept_runs if found.evaluated is not None else None})


def rules_reader() -> rule_lines.RulesReader:
    """The fixed rules' results for the Copilot (D99, D127), read as the asker through their
    owning service: the medication rules through listMedicationAlerts' function (#545), with
    its chart check (D37), its `results:read` reads and `partial`; `medications:read` is
    checked by the reader, as the route's `require` does. Care gaps through
    care_gap_reader (Anand's `admin.care_gaps()`, #484) until a listCareGaps service exists,
    with the chart check, each rule's own read permissions and `partial`; `problems:read` is
    checked by the reader."""
    async def medication_alerts(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> Any:
        found = rule_lines.shape(rule_lines.MedicationRuleAlertList,
                                 await medication_alerts_service.list_medication_alerts(
                                     db, SqlMedicationRepository(),
                                     core_access.ensure_chart_access,
                                     medication_alerts_service.read_labs, user, patient_id))
        return await _unlabelled_alerts(db, found)

    async def care_gaps(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> Any:
        found = rule_lines.shape(rule_lines.CareGapList,
                                 await care_gap_reader.list_care_gaps(db, user, patient_id))
        return await _unlabelled_gaps(db, found)

    read = rule_lines.reader(care_gaps=care_gaps,
                             medication_alerts=medication_alerts,
                             medication_rules=tuple(medication_rules.RULE_INPUTS))

    async def gated(db: AsyncSession, user: CurrentUser, patient_id: UUID, intent: str
                    ) -> answers.RuleLines:
        """The rules' lines without any that cite a labelled record, or any of a restricted
        chart (labels.py): the AI explains them, so it never sees those."""
        if await _GATE.chart_closed(db, patient_id):
            return answers.RuleLines(unavailable=(labels.CLOSED,))
        found = await read(db, user, patient_id, intent)
        rows = list(zip(found.lines, found.rule_ids, found.due_dates(), strict=True))
        kept = await _GATE.keep(db, rows, lambda r: r[0].source)
        return answers.RuleLines(lines=tuple(r[0] for r in kept),
                                 rule_ids=tuple(r[1] for r in kept),
                                 unavailable=found.unavailable,
                                 due=tuple(r[2] for r in kept) if found.due else ())
    return gated


RulesRead = Annotated[rule_lines.RulesReader, Depends(rules_reader)]


def plan_clock() -> Callable[[], datetime]:
    """"Now" for the plan's upcoming appointments; the live tests pin it to the seed's day."""
    return lambda: datetime.now(UTC)


def plan_reader(check: Annotated[rules.ChartCheck, Depends(chart_check)],
                clock: Annotated[Callable[[], datetime], Depends(plan_clock)]
                ) -> follow_up_plan.PlanReader:
    """What only the follow-up plan needs (follow_up_plan.py), read as the asker through each
    owning service: the visit's day (facility time, D40), the upcoming appointments
    (``appointments:read``, facility scope), each active prescription's supply
    (``medications:read`` and ``prescriptions:read``, with the chart check, D37) and the
    HbA1c's last values (``results:read``). A part the asker may not read is named."""
    trend = lab_series_reader()

    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                   encounter_id: UUID | None) -> follow_up_plan.PlanFacts:
        if await _GATE.chart_closed(db, patient_id):
            return follow_up_plan.PlanFacts(visit_day=None, appointments=(), supplies=(),
                                            lab=None, unavailable=(labels.CLOSED,))
        unavailable: list[str] = []
        visit_day: date | None = None
        if encounter_id is not None:
            found = await encounters_service.get(db, SqlEncounterRepository(), check, user,
                                                 encounter_id)
            if found.value.started_at is not None:
                visit_zone = found.value.time_zone
                visit_day = (found.value.started_at.astimezone(ZoneInfo(visit_zone))
                             if visit_zone else found.value.started_at).date()
        upcoming: list[follow_up_plan.Upcoming] = []
        if user.can("appointments:read"):
            now = clock()
            items, _, zone = await scheduling_service.patient_history(
                db, scheduling_reference(), user, patient_id, date_from=now.date()
                - timedelta(days=1), date_to=None, limit=20, offset=0)
            today = (now.astimezone(ZoneInfo(zone)) if zone else now).date()
            for a in items:
                day = (a.start_at.astimezone(ZoneInfo(zone)) if zone else a.start_at).date()
                if day >= today:
                    upcoming.append(follow_up_plan.Upcoming(
                        a.id, day, a.appointment_type.name, a.provider.display_name, a.status))
        else:
            unavailable.append("upcoming appointments (no permission)")
        supplies: list[follow_up_plan.Supply] = []
        if user.can("medications:read") and user.can("prescriptions:read"):
            repo = SqlMedicationRepository()
            listed = await medications_service.list_medications(
                db, repo, check, user, patient_id, status="active", limit=chart_lines.LIMIT,
                cursor=None)
            for m in listed.items:
                name = chart_lines.label(m.medication)
                if m.prescription_id is None or name is None:
                    continue
                row = await medications_service.readable(db, repo, check, user,
                                                         m.prescription_id)
                if row.days_supply is None or row.days_supply < 1:
                    continue
                supplies.append(follow_up_plan.Supply(
                    m.id, name, m.recorded_at.date(), int(row.days_supply), row.refills or 0))
        else:
            unavailable.append("prescription supply (no permission)")
        lab = await trend(db, user, patient_id, answers.HBA1C)
        if lab is None and not user.can("results:read"):
            unavailable.append("lab values (no permission)")
        upcoming = await _GATE.keep(db, upcoming,
                                    lambda u: SourceRef("Appointment", u.appointment_id))
        supplies = await _GATE.keep(db, supplies,
                                    lambda s: SourceRef("MedicationRequest", s.medication_id))
        return follow_up_plan.PlanFacts(visit_day=visit_day, appointments=tuple(upcoming),
                                        supplies=tuple(supplies), lab=lab,
                                        unavailable=tuple(unavailable))
    return read


PlanRead = Annotated[follow_up_plan.PlanReader, Depends(plan_reader)]


# ---------------------------------------------------------------- the assistant bubble's readers
#: Statuses the bubble shows (not cancelled, waitlisted or entered in error).
_SHOWN = ("pending", "booked", "arrived", "checked-in", "fulfilled", "noshow")
#: How far back the bubble looks for the asker's own unsigned notes.
_UNSIGNED_DAYS = 14
#: Pending parts with no backend yet: named in ``unavailable``, never guessed.
_NOT_BUILT = ("results to acknowledge (not available yet)", "messages (not available yet)",
              "to-do notes (not available yet)")


async def _zones(db: AsyncSession, user: CurrentUser) -> dict[UUID, str]:
    return {f.id: f.time_zone
            for f in await scheduling_reference().facilities(db, core_access.facility_scope(user))}


def assistant_today() -> assistant.Today:
    """Now, in the time zone of the asker's facilities (D40); the first by name if they differ."""
    async def today(db: AsyncSession, user: CurrentUser) -> datetime:
        zones = await _zones(db, user)
        zone = sorted(set(zones.values()))[0] if zones else "UTC"
        return datetime.now(ZoneInfo(zone))
    return today


async def _own_visits(db: AsyncSession, repo: AIRepository, user: CurrentUser, first: date,
                      last: date) -> tuple[list[Any], str | None]:
    """The asker's own appointments (the provider their account is linked to), through the
    scheduling service with their facility scope; or why there are none to read."""
    if not user.can("appointments:read"):
        return [], "the schedule (no permission)"
    provider = await repo.practitioner_of_user(db, user.id)
    if provider is None:
        return [], "the schedule (your account isn't linked to a provider)"
    found, _, _ = await scheduling_service.list_view(
        db, scheduling_reference(), user, days=(first, last), facility_id=None,
        provider_id=provider, patient_id=None, statuses=_SHOWN, limit=50, offset=0)
    return list(found), None


def assistant_visits(repo: Annotated[AIRepository, Depends(repository)]) -> assistant.VisitReader:
    async def read(db: AsyncSession, user: CurrentUser, first: date, last: date
                   ) -> assistant.Read:
        found, why = await _own_visits(db, repo, user, first, last)
        zones = await _zones(db, user) if found else {}
        visits = tuple(assistant.Visit(
            appointment_id=a.id, patient_id=a.patient.id, patient_name=a.patient.display_name,
            start_at=a.start_at,
            local_time=a.start_at.astimezone(ZoneInfo(zones.get(a.facility_id, "UTC"))
                                             ).strftime("%a %d %b %H:%M"),
            type_name=a.appointment_type.name, status=a.visit_status or a.status)
            for a in found)
        return assistant.Read(visits=visits, unavailable=(why,) if why else ())
    return read


def assistant_pending(
    repo: Annotated[AIRepository, Depends(repository)],
    check: Annotated[rules.ChartCheck, Depends(chart_check)],
    reads: Annotated[Any, Depends(medications_api.refill_reads)],
    view: Annotated[Any, Depends(medications_api.chart_view)],
    names: Annotated[Any, Depends(medications_api.patient_summaries)],
) -> assistant.PendingReader:
    """What waits for the asker, each part through its owning module's service with their
    permissions: their unsigned notes on their own visits of the last two weeks (encounters) and
    the refill requests at their facilities (medications). The parts with no backend yet are
    named, not guessed."""
    async def read(db: AsyncSession, user: CurrentUser, today: date) -> assistant.Read:
        items: list[assistant.Pending] = []
        unavailable: list[str] = []
        if user.can("notes:read"):
            provider = await repo.practitioner_of_user(db, user.id)
            visits, _ = await _own_visits(
                db, repo, user, today - timedelta(days=_UNSIGNED_DAYS), today)
            for a in visits:
                if provider is None or a.status not in ("arrived", "checked-in", "fulfilled"):
                    continue  # no visit was opened for it, so no note to sign
                encounter_id = (await scheduling_service.one(db, user, a.id))[0].encounter_id
                if encounter_id is None:
                    continue
                try:
                    _, notes, _ = await notes_service.list_for_encounter(
                        db, SqlEncounterRepository(), SqlNoteRepository(), check, user,
                        encounter_id, status="preliminary", limit=10, cursor=None)
                except (Forbidden, NotFound):
                    continue  # a chart the asker may not open: never read
                items.extend(assistant.Pending(
                    kind="unsigned-note",
                    text=f"Unsigned note: {n.title} ({a.patient.display_name}, "
                         f"{a.start_at:%d %b})",
                    priority="high" if a.start_at.date() < today else "normal",
                    resource_type="Encounter", resource_id=encounter_id,
                    due_at=a.start_at, patient_id=a.patient.id)
                    for n in notes if n.author.id == provider)
        else:
            unavailable.append("unsigned notes (no permission)")
        if user.can("refill-requests:read"):
            found, _ = await refill_service.list_requests(
                db, reads, view, names, user, status="requested", limit=50, cursor=None)
            for r in found.items:
                if r.restricted or r.patient is None:
                    continue  # a restricted chart: never shown here (D37)
                who = " ".join([*r.patient.name.given[:1], r.patient.name.family])
                items.append(assistant.Pending(
                    kind="refill-request", text=f"Refill request: {r.display or 'medication'}"
                    f" ({who})", priority="normal", resource_type="RefillRequest",
                    resource_id=r.id, due_at=r.requested_at,
                    patient_id=r.patient_id))
        else:
            unavailable.append("refill requests (no permission)")
        unavailable.extend(_NOT_BUILT)
        return assistant.Read(pending=tuple(items), unavailable=tuple(unavailable))
    return read


#: How many patient cards the bubble shows; the count says how many matched (the bar pages them).
_BUBBLE_CARDS = 10
_TEXT_MAX = 300   # the translation's own limit (HistorySearchTranslationCreate)
_CLINICAL = ("conditions", "medications", "labs", "visitReasons")


def _name(p: Any) -> str:
    return " ".join([*(p.name.given or []), p.name.family]).strip()[:200]



_SAID = {"gt": "over", "ge": "of", "lt": "under", "le": "of"}
_OR = {"ge": " or more", "le": " or less"}


def _alternative_words(alt: dict[str, Any]) -> str:
    """One ``anyOf`` alternative in words: its diagnoses, and its readings (#694)."""
    words = " and ".join(   # a group's name already says its codes
        c.get("display", c["code"]) if c.get("anyOf") else
        f"{c.get('display', c['code'])} ({c['code']})" for c in alt.get("conditions", []))
    for lab in alt.get("labs", []):
        latest = "the latest " if lab.get("latestOnly") else "a "
        words += (f" with {latest}{lab.get('display', lab['code'])} "
                  f"{_SAID.get(lab['comparator'], lab['comparator'])} {lab['value']} "
                  f"{lab['unit']}{_OR.get(lab['comparator'], '')}")
    return words

async def _try_again(db: AsyncSession, repo: AIRepository, limited: AppError) -> str:
    """The hourly limit's line, with the time it opens again in the clinic's time zone (from
    Retry-After); the limit itself is core's (role_features), so no number is written here."""
    try:
        wait = int((limited.headers or {}).get("Retry-After", ""))
    except ValueError:
        return "history search (the hourly limit is reached: try again later)"
    at = datetime.now(ZoneInfo(await repo.clinic_time_zone(db))) + timedelta(seconds=wait)
    return (f"history search (the hourly limit is reached: try again at "
            f"{at.strftime('%I:%M %p').lstrip('0')})")


def assistant_history(request: Request, repo: Annotated[AIRepository, Depends(repository)],
                      ai_model: Annotated[ModelClient, Depends(model)]) -> assistant.HistoryReader:
    """History search in the bubble (D125, D128), with the search bar's own rules: the
    `patients:history-search` permission, core's per-role switch and hourly limit
    (role_features), the clinic's switch, then #505's translation (the typed text only; no
    chart) and #549's database search (the user's facilities, restricted charts left out). The
    answer is the criteria understood, with the honest "can't search by ... yet" terms, and the
    patients found. Every search is audited with its coded criteria, as the bar's is."""
    gate = require_feature("history-search")

    async def clinic_on(db: AsyncSession) -> None:   # the search's own check (409 when off)
        await ensure_enabled(db, repo, ht.feature())

    async def read(db: AsyncSession, user: CurrentUser, text: str) -> assistant.HistoryRead:
        if not user.can("patients:history-search"):
            return assistant.HistoryRead(unavailable=("history search (not for your role)",))
        try:
            await gate(request, user)
        except FeatureRateLimited as limited:
            return assistant.HistoryRead(unavailable=(await _try_again(db, repo, limited),))
        except Forbidden:
            return assistant.HistoryRead(unavailable=("history search (off for your role)",))
        try:
            await ensure_enabled(db, repo, ht.feature())
        except AppError:
            return assistant.HistoryRead(unavailable=(
                "history search (turned off for the clinic)",))
        today = datetime.now(ZoneInfo(await repo.clinic_time_zone(db))).date()
        try:
            translation = await ht.translate(db, repo, ai_model, ht.code_tables(db),
                                             text.strip()[:_TEXT_MAX], today)
        except (BudgetReached, ModelUnavailable, OutputRejected):
            # Nothing the rules could read, and no model: questions that work (#635 0.1).
            return assistant.HistoryRead(blocks=[
                {"type": "text", "text": "I couldn't read that as a search of your patients."},
                assistant.suggestions_block(hu.DEFAULT_SUGGESTIONS)])
        found = await repo.suggestion(db, translation)
        content = found.content if found is not None else {}
        filt, unmapped = dict(content.get("filter", {})), list(content.get("unmapped", []))
        tips = [str(s) for s in content.get("suggestedQuestions", [])][:3] or list(
            hu.DEFAULT_SUGGESTIONS)
        # A near miss is never searched without the clinician's yes (D125): the bubble says it.
        unmapped += [{"term": f"{s['term']} (did you mean {s['didYouMean']}?)"[:200],
                      "kind": s["kind"]} for s in content.get("suggestions", [])]
        criteria: dict[str, Any] = {"type": "criteria", "title": "Searched for", "filter": filt,
                                    "unmapped": unmapped[:10]}
        not_applied = ("Not applied: " + "; ".join(str(u["term"]) for u in unmapped[:5]) + "."
                       if unmapped else "")
        either = [_alternative_words(alt) for alt in filt.get("anyOf", [])]
        if either:   # the concept's coded alternative (#635 0.1), said as the chips can't
            not_applied = ("Also included: patients diagnosed with " + " or ".join(either)
                           + ". " + not_applied).strip()
        if not any(filt.get(k) for k in _CLINICAL):   # nothing searchable: say so, offer more
            return assistant.HistoryRead(blocks=[
                {"type": "text", "text": ("I couldn't turn that into a search. " + not_applied
                                          ).strip()[:2000]},
                assistant.suggestions_block(tips)])
        try:
            searched = await patients_history.search(
                db, HelperBackend(), SqlPatientRepository(), clinic_on, user,
                HistorySearchRequest.model_validate({"filter": filt, "limit": _BUBBLE_CARDS}))
        except AppError:
            return assistant.HistoryRead(blocks=[
                criteria, {"type": "text", "text": "These criteria could not be searched."},
                assistant.suggestions_block(tips)], unavailable=(
                "history search (these criteria could not be searched)",))
        core_audit.audit_detail(request, action="read", reason=searched.audit_reason)
        page = searched.result
        if not page.items:
            return assistant.HistoryRead(blocks=[
                criteria, {"type": "text", "text": ("No patients match all of these. "
                                                    + not_applied).strip()[:2000]},
                assistant.suggestions_block(tips)])
        cards = [{"patientId": str(p.id), "displayName": _name(p), "mrn": p.mrn,
                  "_patient": str(p.id)} for p in page.items]
        shown = (f"{page.count} patient{'s' if page.count != 1 else ''} match"
                 f"{'es' if page.count == 1 else ''}"
                 + (f"; the first {len(cards)} are below." if page.count > len(cards) else ".")
                 + (" " + not_applied if not_applied else ""))
        return assistant.HistoryRead(blocks=[
            criteria, {"type": "text", "text": shown[:2000]},
            {"type": "patients", "title": "Patients", "patients": cards}])
    return read


AssistantHistory = Annotated[assistant.HistoryReader, Depends(assistant_history)]
VisitPatient = Annotated[Any, Depends(visit_patient)]
VisitReader = Annotated[summaries.VisitOf, Depends(visit_of)]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=128)]
DayReader = Annotated[briefs.DayReader, Depends(day_reader)]
DifferentialReader = Annotated[ddx.VisitReader, Depends(differential_reader)]
FlowsheetTrend = Annotated[trends.TrendReader, Depends(trend_reader)]


def coding_reader(visit: DifferentialReader) -> coding.CodingReader:
    """The visit as a differential reads it (as the clinician, D37), and the ICD-10-CM codes
    already on it, read after the visit's own checks."""
    async def read(db: AsyncSession, user: CurrentUser, encounter_id: UUID
                   ) -> coding.CodingVisit:
        found = await visit(db, user, encounter_id)
        live = await SqlDiagnosisRepository().live(db, encounter_id)
        return coding.CodingVisit(found, frozenset(
            d.code for d in live if d.system == systems.ICD10CM and d.code))

    return read


def code_lookup() -> coding.CodeLookup:
    """An ICD-10-CM code in the loaded table, through the encounters' own lookup (the one
    addEncounterDiagnosis checks): active codes only, with their name and billable flag."""
    async def lookup(db: AsyncSession, code: str) -> coding.Concept | None:
        found = await SqlDiagnosisRepository().icd10cm(db, code)
        return coding.Concept(found.code, found.display, found.billable) if found else None

    return lookup


def diagnosis_adder(check: Annotated[rules.ChartCheck, Depends(chart_check)]
                    ) -> coding.AddDiagnosis:
    """An accepted code becomes a visit diagnosis through the encounters' diagnosis service:
    addEncounterDiagnosis' rules and refusals, its Provenance, and its one commit, which also
    carries the code's link to the new diagnosis (``link``)."""
    async def add(db: AsyncSession, user: CurrentUser, encounter_id: UUID, code: str,
                  display: str, name_patient: Any,
                  link: Callable[[UUID], Awaitable[None]]) -> UUID:
        added = await encounter_diagnoses.add(
            db, SqlEncounterRepository(), SqlDiagnosisRepository(), SqlFhirStore(), check, user,
            encounter_id, DiagnosisCreate(code=Coding(system=systems.ICD10CM, code=code,
                                                      display=display)), name_patient,
            before_commit=link)
        return added.value.id

    return add


CodingVisitReader = Annotated[coding.CodingReader, Depends(coding_reader)]
CodeLookup = Annotated[coding.CodeLookup, Depends(code_lookup)]
AddDiagnosis = Annotated[coding.AddDiagnosis, Depends(diagnosis_adder)]


# ------------------------------------------------------------- ambient drafting (#635 Stage 2)
def ambient_finder() -> ambient.Finder:
    """A suggested term's entry in our own tables (D125's rule): a billable ICD-10-CM code, a
    prescribable RxNorm product whose name has every word said, or an order catalog test."""
    async def find(db: AsyncSession, kind: str, term: str) -> ambient.Found | None:
        if kind == "diagnosis":
            found, _ = await code_search.search(
                db, "icd-10-cm", term, also=synonyms.expand("icd-10-cm", term),
                billable_only=True, limit=1)
            return ambient.Found(ambient.ICD10CM, found[0].code, found[0].display) \
                if found else None
        if kind == "prescription":
            found, _ = await code_search.search(
                db, "rxnorm", term, also=synonyms.expand("rxnorm", term), limit=5)
            product = next((m for m in found if m.drug is not None
                            and ht._names_words(term, m.display)), None)
            return ambient.Found(ambient.RXNORM, product.code, product.display) \
                if product else None
        tests = await SqlOrderRepository().tests(db, query=term, category=None, limit=1,
                                                 offset=0)
        return ambient.Found(ambient.ORDER_CATALOG, tests[0].test_code, tests[0].name,
                             test_id=tests[0].id) if tests else None

    return find


def ambient_actions(check: Check, add: AddDiagnosis) -> ambient.Actions:
    """What accepting a suggestion creates, each through its own module's rules, in the
    decision's transaction: a visit diagnosis (addEncounterDiagnosis), the visit's follow-up
    request (setFollowUpRequest), a draft prescription or a draft order (Thulasi's services,
    which never commit)."""
    async def diagnosis(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                        patient_id: UUID, content: dict[str, Any], name_patient: Any,
                        link: Callable[[UUID], Awaitable[None]]) -> UUID:
        code = content["proposal"]["code"]
        return await add(db, user, encounter_id, code["code"], code["display"], name_patient,
                         link)

    async def follow_up(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                        patient_id: UUID, content: dict[str, Any], name_patient: Any,
                        link: Callable[[UUID], Awaitable[None]]) -> UUID:
        interval = content["proposal"]["interval"]
        repo = SqlEncounterRepository()
        head = await repo.head(db, encounter_id)
        await link(encounter_id)        # a follow-up request is named by its encounter
        await encounters_service.set_follow_up(
            db, repo, check, user, encounter_id,
            FollowUpRequestPut(interval=FollowUpInterval(value=interval["value"],
                                                         unit=interval["unit"])),
            encounters_service.etag(head.version), name_patient)
        return encounter_id

    async def prescription(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                           patient_id: UUID, content: dict[str, Any], name_patient: Any,
                           link: Callable[[UUID], Awaitable[None]]) -> UUID:
        code = content["proposal"]["code"]
        row, _ = await medications_service.create_prescription(
            db, SqlMedicationRepository(), check, user, medication_schemas.PrescriptionCreate(
                patient_id=patient_id, encounter_id=encounter_id,
                medication=medication_schemas.CodeableConcept(codings=[
                    medication_schemas.Coding(system=code["system"], code=code["code"],
                                              display=code["display"])]),
                dosage_text=content["proposal"].get("dosageText")))
        await link(row.id)
        name_patient(patient_id)
        await db.commit()
        return row.id

    async def order(db: AsyncSession, user: CurrentUser, encounter_id: UUID,
                    patient_id: UUID, content: dict[str, Any], name_patient: Any,
                    link: Callable[[UUID], Awaitable[None]]) -> UUID:
        row = await order_service.create_order(
            db, SqlOrderRepository(), check, user, order_schemas.OrderCreate(
                patient_id=patient_id, encounter_id=encounter_id,
                test_id=UUID(content["testId"]), priority="routine"))
        await link(row.id)
        name_patient(patient_id)
        await db.commit()
        return row.id

    return ambient.Actions(diagnosis=diagnosis, prescription=prescription, order=order,
                           follow_up=follow_up)


AmbientFinder = Annotated[ambient.Finder, Depends(ambient_finder)]
AmbientActions = Annotated[ambient.Actions, Depends(ambient_actions)]


def _named(request: Request, audit: Any) -> rules.NamePatient:
    def name(patient_id: UUID) -> None:
        audit(request, [patient_id])
    return name


def _audit(request: Request, audit: Any, patients: Iterable[UUID]) -> None:
    audit(request, list(patients))


@router.post("/ai/note-drafts", operation_id="createNoteDraft", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_note_draft(
    user: Annotated[CurrentUser, Depends(require("note-drafts:create"))],
    body: NoteDraftCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    drafts: Drafts, texts: Texts, check: Check, audit: Audit, templates: Templates,
    chart: Chart, chart_history: SummaryChartReader, find: AmbientFinder,
) -> JSONResponse:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it.
    With `includeChartHistory` ("prepare today's note"), the chart is read as for a summary.
    In `ambient` mode the patient's agreement must stand for the visit (ambient.py)."""
    gateway = Gateway(repo=repo, model=ai_model, drafts=drafts)
    operation = await rules.create_note_draft(db, gateway, drafts, texts, check, templates,
                                              chart, user, body, _named(request, audit),
                                              history=chart_history,
                                              ambient_repo=AmbientRepository(), find=find)
    return accepted(operation)


@router.post("/ai/chart-summaries", operation_id="createChartSummary", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_chart_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: ChartSummaryCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    check: Check, audit: Audit, visits: VisitReader, chart: SummaryChartReader,
) -> JSONResponse:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it."""
    _audit(request, audit, [body.patient_id])
    operation = await summaries.create(db, repo, ai_model, check, visits, chart, user, body)
    return accepted(operation)


@router.get("/ai/chart-summaries/{chartSummaryId}", operation_id="getChartSummary",
            response_model=ChartSummary, response_model_exclude_none=True)
async def get_chart_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    summary_id: Annotated[UUID, Path(alias="chartSummaryId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> ChartSummary:
    found = await summaries.get(db, repo, check, user, summary_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/chart-questions", operation_id="createChartQuestion", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_chart_question(
    user: Annotated[CurrentUser, Depends(require("chart-questions:create"))],
    body: ChartQuestionCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    check: Check, audit: Audit, visit: VisitPatient, chart: SummaryChartReader,
    schedule: ScheduleReader, lab: LabSeries, read_rules: RulesRead, read_plan: PlanRead,
) -> JSONResponse:
    """The question is never logged (chart_answers.py)."""
    _audit(request, audit, [body.patient_id])
    operation = await answers.create(db, repo, ai_model, check, visit, chart, schedule, user,
                                     body, read_rules=read_rules, read_lab_series=lab,
                                     read_plan=read_plan)
    return accepted(operation)


@router.get("/ai/chart-answers/{chartAnswerId}", operation_id="getChartAnswer",
            response_model=ChartAnswer, response_model_exclude_none=True)
async def get_chart_answer(
    user: Annotated[CurrentUser, Depends(require("chart-questions:create"))],
    answer_id: Annotated[UUID, Path(alias="chartAnswerId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> ChartAnswer:
    found = await answers.get(db, repo, check, user, answer_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/assistant-questions", operation_id="createAssistantQuestion", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_assistant_question(
    user: Annotated[CurrentUser, Depends(require("chart-questions:create"))],
    # After the permission: core's per-role `assistant` switch (D128; MD, APP, RN and MA by
    # default). A role switched off, the front desk by default, gets 403 (the contract).
    _switch: Annotated[CurrentUser, Depends(require_feature("assistant"))],
    body: AssistantQuestionCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    check: Check, audit: Audit,
    visits: Annotated[assistant.VisitReader, Depends(assistant_visits)],
    pending: Annotated[assistant.PendingReader, Depends(assistant_pending)],
    today: Annotated[assistant.Today, Depends(assistant_today)],
    visit: VisitPatient, chart: SummaryChartReader, schedule: ScheduleReader, lab: LabSeries,
    read_rules: RulesRead, read_plan: PlanRead, history: AssistantHistory,
) -> JSONResponse:
    """The assistant bubble (D128). The question is never logged; every patient shown is
    audited. Both `chart-questions:create` and core's per-role `assistant` switch must allow the
    role (the front desk holds the first for chart questions, but the bubble is off for it)."""
    async def prepare_chart(db: AsyncSession, user: CurrentUser,
                            asked: ChartQuestionCreate) -> Any:
        return await answers.prepare(db, repo, check, visit, chart, schedule, user, asked,
                                     read_rules=read_rules, read_lab_series=lab,
                                     read_plan=read_plan)

    async def answer_chart(db: AsyncSession, prepared: Any) -> UUID:
        return await answers.answer(db, repo, ai_model, prepared)

    operation = await assistant.create(
        db, repo, ai_model, check, visits, pending, today, user, body,
        lambda ids: _audit(request, audit, [*ids, *([body.patient_id] if body.patient_id
                                                     else [])]),
        prepare_chart=prepare_chart, answer_chart=answer_chart, history=history,
        gaps=care_gap_reader.list_care_gaps if user.can("problems:read") else None)
    return accepted(operation)


@router.get("/ai/assistant-answers/{assistantAnswerId}", operation_id="getAssistantAnswer",
            response_model=AssistantAnswer, response_model_exclude_none=True)
async def get_assistant_answer(
    user: Annotated[CurrentUser, Depends(require("chart-questions:create"))],
    answer_id: Annotated[UUID, Path(alias="assistantAnswerId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> AssistantAnswer:
    found, shown = await assistant.get(db, repo, check, user, answer_id)
    _audit(request, audit, shown)
    return found


@router.get("/ai/suggested-questions", operation_id="listSuggestedQuestions",
            response_model=SuggestedQuestionList)
async def list_suggested_questions(
    user: Annotated[CurrentUser, Depends(require("chart-questions:create"))],
    page_type: Annotated[PageType, Query(alias="pageType")],
) -> SuggestedQuestionList:
    """A fixed rule table (chart_answers.SUGGESTED): no model call, no patient data."""
    return answers.suggested(user, page_type)


@router.post("/ai/morning-briefs", operation_id="createMorningBrief", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_morning_brief(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: MorningBriefCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    check: Check, audit: Audit, day: DayReader, chart: SummaryChartReader,
) -> JSONResponse:
    """Every chart read is audited; a restricted one the user may not open is never read."""
    operation = await briefs.create(db, repo, ai_model, check, day, chart, user, body,
                                    lambda ids: _audit(request, audit, ids))
    return accepted(operation)


@router.get("/ai/morning-briefs/{morningBriefId}", operation_id="getMorningBrief",
            response_model=MorningBrief, response_model_exclude_none=True)
async def get_morning_brief(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    brief_id: Annotated[UUID, Path(alias="morningBriefId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> MorningBrief:
    found = await briefs.get(db, repo, check, user, brief_id)
    _audit(request, audit, briefs.readable_patients(found))
    return found


@router.post("/ai/differentials", operation_id="createDifferential", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_differential(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: DifferentialCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    audit: Audit, visit: DifferentialReader,
) -> JSONResponse:
    operation = await ddx.create(db, repo, ai_model, visit, user, body,
                                 lambda ids: _audit(request, audit, ids))
    return accepted(operation)


@router.get("/ai/differentials/{differentialId}", operation_id="getDifferential",
            response_model=Differential, response_model_exclude_none=True)
async def get_differential(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    differential_id: Annotated[UUID, Path(alias="differentialId")], request: Request,
    db: DB, repo: Repo, check: Check, audit: Audit,
) -> Differential:
    found = await ddx.get(db, repo, check, user, differential_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/visit-summaries", operation_id="createVisitSummary", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_visit_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: VisitSummaryCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    audit: Audit, visit: DifferentialReader,
) -> JSONResponse:
    """The visit's own lines and the chart's, as the differential reads them (D119)."""
    operation = await visits_ai.create(db, repo, ai_model, visit, user, body,
                                       lambda ids: _audit(request, audit, ids))
    return accepted(operation)


@router.get("/ai/visit-summaries/{visitSummaryId}", operation_id="getVisitSummary",
            response_model=VisitSummary, response_model_exclude_none=True)
async def get_visit_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    summary_id: Annotated[UUID, Path(alias="visitSummaryId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> VisitSummary:
    found = await visits_ai.get(db, repo, check, user, summary_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/flowsheet-summaries", operation_id="createFlowsheetSummary", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_flowsheet_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: FlowsheetSummaryCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    audit: Audit, trend: FlowsheetTrend,
) -> JSONResponse:
    """The stroke flowsheet's trend in words (#635 W8), from the verified scores only."""
    operation = await trends.create(db, repo, ai_model, trend, user, body,
                                    lambda ids: _audit(request, audit, ids))
    return accepted(operation)


@router.get("/ai/flowsheet-summaries/{flowsheetSummaryId}", operation_id="getFlowsheetSummary",
            response_model=FlowsheetSummary, response_model_exclude_none=True)
async def get_flowsheet_summary(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    summary_id: Annotated[UUID, Path(alias="flowsheetSummaryId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> FlowsheetSummary:
    found = await trends.get(db, repo, check, user, summary_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/coding-suggestions", operation_id="createCodingSuggestion", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_coding_suggestion(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:create"))],
    body: CodingSuggestionCreate, request: Request, db: DB, repo: Repo, ai_model: Model,
    audit: Audit, visit: CodingVisitReader, lookup: CodeLookup,
) -> JSONResponse:
    """Only codes in the loaded ICD-10-CM table are kept; nothing is added to the visit."""
    operation = await coding.create(db, repo, ai_model, visit, lookup, user, body,
                                    lambda ids: _audit(request, audit, ids))
    return accepted(operation)


@router.get("/ai/coding-suggestions/{codingSuggestionId}", operation_id="getCodingSuggestion",
            response_model=CodingSuggestion, response_model_exclude_none=True)
async def get_coding_suggestion(
    user: Annotated[CurrentUser, Depends(require("chart-summaries:read"))],
    set_id: Annotated[UUID, Path(alias="codingSuggestionId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit,
) -> CodingSuggestion:
    found = await coding.get(db, repo, check, user, set_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.post("/ai/coding-suggestions/{codingSuggestionId}/codes/{suggestedCodeId}/decision",
             operation_id="decideSuggestedCode", response_model=SuggestedCode,
             response_model_exclude_none=True)
async def decide_suggested_code(
    user: Annotated[CurrentUser, Depends(require("ai-suggestions:decision"))],
    set_id: Annotated[UUID, Path(alias="codingSuggestionId")],
    code_id: Annotated[UUID, Path(alias="suggestedCodeId")], body: SuggestedCodeDecision,
    request: Request, db: DB, repo: Repo, check: Check, audit: Audit, add: AddDiagnosis,
) -> SuggestedCode:
    """``accepted`` adds the code as a visit diagnosis in the same transaction."""
    return await coding.decide(db, repo, check, add, user, set_id, code_id, body,
                               _named(request, audit))


@router.post("/ai/suggestions/{suggestionId}/decision", operation_id="decideAiSuggestion",
             response_model=AiSuggestion, response_model_exclude_none=True)
async def decide_ai_suggestion(
    user: Annotated[CurrentUser, Depends(require("ai-suggestions:decision"))],
    suggestion_id: Annotated[UUID, Path(alias="suggestionId")], body: AiSuggestionDecision,
    request: Request, db: DB, repo: Repo, drafts: Drafts, check: Check, audit: Audit,
) -> AiSuggestion:
    return await rules.decide(db, repo, drafts, check, user, suggestion_id, body,
                              _named(request, audit))


def summary_placer(check: Annotated[rules.ChartCheck, Depends(chart_check)]
                   ) -> visits_ai.PlaceSummary:
    """An accepted or edited visit summary goes into the note through the encounters' seam
    (encounters/ai_drafts.py ``place_visit_summary``): the note-editing checks, Anand's note
    helper, no commit of its own."""
    async def place(db: AsyncSession, user: CurrentUser, encounter_id: UUID, note_id: UUID,
                    text: str) -> UUID:
        return await EncounterNoteDrafts().place_visit_summary(db, check, user, encounter_id,
                                                               note_id, text)

    return place


@router.post("/ai/visit-summaries/{visitSummaryId}/decision", operation_id="decideVisitSummary",
             response_model=VisitSummary, response_model_exclude_none=True)
async def decide_visit_summary(
    user: Annotated[CurrentUser, Depends(require("ai-suggestions:decision"))],
    summary_id: Annotated[UUID, Path(alias="visitSummaryId")], body: VisitSummaryDecision,
    request: Request, db: DB, repo: Repo, check: Check, audit: Audit,
    place: Annotated[visits_ai.PlaceSummary, Depends(summary_placer)],
) -> VisitSummary:
    """``accepted`` and ``edited`` put the text in the draft note in the same transaction."""
    return await visits_ai.decide(db, repo, check, place, user, summary_id, body,
                                  _named(request, audit))


@router.get("/ai/transcriptions/{transcriptionId}", operation_id="getTranscription",
            response_model=Transcription, response_model_exclude_none=True)
async def get_transcription(
    user: Annotated[CurrentUser, Depends(require("transcriptions:read"))],
    transcription_id: Annotated[UUID, Path(alias="transcriptionId")], request: Request,
    db: DB, texts: Texts, encounter: Readable, check: Check, audit: Audit,
) -> Transcription:
    found = await rules.get_transcription(db, texts, encounter, check, user, transcription_id)
    _audit(request, audit, [found.patient_id])
    return found


@router.get("/ai-settings", operation_id="getAiSettings", response_model=AiSettings,
            response_model_exclude_none=True)
async def get_ai_settings(
    user: Annotated[CurrentUser, Depends(require("ai-settings:read"))],
    response: Response, db: DB, repo: Repo,
) -> AiSettings:
    found, tag = await ai_settings.get(db, repo)
    response.headers["ETag"] = tag
    return found


@router.put("/ai-settings", operation_id="replaceAiSettings", response_model=AiSettings,
            response_model_exclude_none=True)
async def replace_ai_settings(
    user: Annotated[CurrentUser, Depends(require("ai-settings:update"))],
    body: AiSettingsUpdate, response: Response, db: DB, repo: Repo, if_match: IfMatch = None,
) -> AiSettings:
    saved, tag = await ai_settings.replace(db, repo, body, if_match)
    response.headers["ETag"] = tag
    return saved


# History-search translation (D125): mounted now that core has `patients:history-search` (#573)
# and AIFeature has `history-search` (#514, 0035). It imports this module's Model and Repo, so it
# is included last.
from .history_api import router as _history_router  # noqa: E402

router.include_router(_history_router)

# Stroke CT analyses (#635 W7, D133): core has `imaging-analyses:read|create` and the switch
# (#654), Anand's table is in (#680), the imaging module is mounted (#630) and core's run_after
# collects finished jobs. Research use only, not for diagnosis.
from .imaging_routes import router as _imaging_router  # noqa: E402

router.include_router(_imaging_router)


# ------------------------------------------------------------- ambient drafting (#635 Stage 2)
@router.post("/ai/recording-consents", operation_id="createRecordingConsent",
             status_code=201, response_model=RecordingConsent,
             response_model_exclude_none=True)
async def create_recording_consent(
    user: Annotated[CurrentUser, Depends(require("transcriptions:create"))],
    body: RecordingConsentCreate, request: Request, db: DB, repo: Repo, check: Check,
    audit: Audit, visits: Readable,
) -> RecordingConsent:
    """One tap before "Draft with AI" listens (Vimal, 20 Dec: simple for the client demos)."""
    return await ambient.create_consent(db, AmbientRepository(), repo, SqlFhirStore(), check,
                                        visits, user, body, _named(request, audit))


@router.post("/ai/recording-consents/{recordingConsentId}/withdraw",
             operation_id="withdrawRecordingConsent", response_model=RecordingConsent,
             response_model_exclude_none=True)
async def withdraw_recording_consent(
    user: Annotated[CurrentUser, Depends(require("transcriptions:create"))],
    consent_id: Annotated[UUID, Path(alias="recordingConsentId")], request: Request, db: DB,
    check: Check, audit: Audit,
) -> RecordingConsent:
    """Always allowed, AI on or off."""
    return await ambient.withdraw_consent(db, AmbientRepository(), SqlFhirStore(), check, user,
                                          consent_id, _named(request, audit))


@router.get("/encounters/{encounterId}/ambient-suggestions",
            operation_id="listAmbientSuggestions", response_model=AmbientSuggestionList,
            response_model_exclude_none=True)
async def list_ambient_suggestions(
    user: Annotated[CurrentUser, Depends(require("note-drafts:create"))],
    encounter_id: Annotated[UUID, Path(alias="encounterId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit, visits: Readable,
    decision: Annotated[str | None, Query(pattern="^(pending|accepted|edited|rejected)$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> AmbientSuggestionList:
    offset = scheduling_service.decode_cursor(cursor)
    found, more = await ambient.list_suggestions(
        db, AmbientRepository(), repo, check, visits, user, encounter_id, decision, limit,
        offset, _named(request, audit))
    if more:
        found.next_cursor = scheduling_service.encode_cursor(offset + limit)
    return found


@router.post("/ai/ambient-suggestions/{ambientSuggestionId}/decision",
             operation_id="decideAmbientSuggestion", response_model=AmbientSuggestion,
             response_model_exclude_none=True)
async def decide_ambient_suggestion(
    user: Annotated[CurrentUser, Depends(require("ai-suggestions:decision"))],
    suggestion_id: Annotated[UUID, Path(alias="ambientSuggestionId")],
    body: AmbientSuggestionDecision, request: Request, db: DB, repo: Repo, check: Check,
    audit: Audit, visits: Readable, actions: AmbientActions,
) -> AmbientSuggestion:
    """``accepted`` creates only a draft, in the same transaction (D127 rule 3)."""
    return await ambient.decide(db, AmbientRepository(), repo, check, visits, actions, user,
                                suggestion_id, body, _named(request, audit))
