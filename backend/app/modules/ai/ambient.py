"""Ambient drafting (#635 Stage 2): the patient's agreement to recording, and the suggestions an
ambient draft makes.

**Recording consent (Vimal, 20 Dec: kept simple for the client demos).** Before "Draft with AI"
listens, the clinician taps "Patient agreed to recording": a clinical Consent of kind
``ambient-recording``, saved with the time and the user, through Anand's store. The store is
insert-only, so withdrawing is a new ``deny`` consent that ends the agreement (FHIR: a consent
with a deny provision). A consent counts for the visit that was open when the patient agreed:
its time lies within the visit's period. An ambient draft names a consent that stands for its
visit, or gets ``409 consent-required`` (``consentType`` ``ambient-recording``). The stronger
version (server-checked ambient uploads, second-speaker handling, a per-visit consent for
video visits, the full audit and its tests) is #635's "Before a real-patient pilot" item.

**Suggestions.** The model names diagnoses, prescriptions, orders and a follow-up in words
(prompts.AMBIENT_DRAFT_V1). Each code comes from our own tables (ICD-10-CM, RxNorm, the order
catalog), never from the model (D125's rule; D127 rule 2); a suggestion we can't find is dropped.
Nothing is applied automatically (D127 rule 3): accepting one creates only a draft, in the same
transaction as the decision (an unsigned visit diagnosis, a draft prescription or order, or the
visit's follow-up request), under that record's own rules. Prescriptions and orders are MD and
APP only (D110, D127).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.fhir_store import ConsentIn
from app.db.models.enums import AIDecision, AIFeature
from app.modules.encounters.ai_drafts import DRAFTABLE
from app.modules.encounters.repository import EncounterHead
from app.modules.patients.access import ChartCheck

from .ambient_repository import KIND, AmbientRepository, ConsentRow, SuggestionRow
from .repository import AIRepository, SuggestionRecord
from .schemas import (
    AMBIENT_SUGGESTION,
    AiGeneratedBy,
    AiProposal,
    AmbientCreatedRecord,
    AmbientSuggestion,
    AmbientSuggestionDecision,
    AmbientSuggestionList,
    ClinicianRef,
    DraftResult,
    NoteDraftRequest,
    RecordingConsent,
    RecordingConsentCreate,
)
from .service import ensure_enabled

NamePatient = Callable[[UUID], None]
PRESCRIBERS = frozenset({"MD", "APP"})
#: What accepting each kind creates (the contract's ``createdRecord.type``).
CREATES = {"diagnosis": "diagnosis", "prescription": "prescription", "order": "order",
           "follow-up": "follow-up-request"}
ICD10CM = "http://hl7.org/fhir/sid/icd-10-cm"
RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"
ORDER_CATALOG = "urn:shri-health:order-catalog"


class Encounters(Protocol):
    """Reading an encounter as the user may (encounters/service.py ``readable``)."""

    async def __call__(self, db: AsyncSession, check: ChartCheck, user: CurrentUser,
                       encounter_id: UUID) -> EncounterHead: ...


class ConsentStore(Protocol):
    """Anand's store (``FhirStore.create_consent``)."""

    async def create_consent(self, db: AsyncSession, data: ConsentIn) -> Any: ...


def consent_needed() -> Conflict:
    return Conflict("The patient's agreement to recording is needed for this visit",
                    code="consent-required", consentType=KIND)


def _view(row: ConsentRow, encounter_id: UUID, withdrawn_at: datetime | None
          ) -> RecordingConsent:
    return RecordingConsent(
        id=row.id, encounter_id=encounter_id, patient_id=row.patient_id,
        agreed_at=row.agreed_at,
        recorded_by=ClinicianRef(id=row.practitioner_id or row.user_id or row.id,
                                 display_name=row.user_name or ""),
        withdrawn_at=withdrawn_at)


# ------------------------------------------------------------------------ recording consent
async def create_consent(db: AsyncSession, repo: AmbientRepository, ai: AIRepository,
                         store: ConsentStore, check: ChartCheck, readable: Encounters,
                         user: CurrentUser, body: RecordingConsentCreate,
                         name_patient: NamePatient) -> RecordingConsent:
    """createRecordingConsent: the visit as the user may read it (404, 403 D37), the AI-01
    switch (409), the visit still open (409); then the agreement, saved with the time and the
    user."""
    head = await readable(db, check, user, body.encounter_id)
    await ensure_enabled(db, ai, AIFeature.AMBIENT_DOCUMENTATION)
    if head.status not in DRAFTABLE:
        raise Conflict(code="invalid-state-transition", currentState=head.status)
    written = await store.create_consent(db, ConsentIn(
        patient_id=head.patient_id, kind=KIND, status="active", date_time=await repo.now(db),
        provision_type="permit", signature_method="verbal", encounter_id=head.id))
    row = await repo.consent(db, written.id)
    if row is None:     # never: it was just written
        raise NotFound()
    name_patient(head.patient_id)
    await db.commit()
    return _view(row, head.id, None)


async def withdraw_consent(db: AsyncSession, repo: AmbientRepository, store: ConsentStore,
                           check: ChartCheck, user: CurrentUser, consent_id: UUID,
                           name_patient: NamePatient) -> RecordingConsent:
    """withdrawRecordingConsent: always allowed, AI on or off. A consent already withdrawn is
    returned as it is; one a later agreement replaced can't be withdrawn (409)."""
    row = await repo.consent(db, consent_id)
    if row is None or row.provision != "permit":
        raise NotFound()
    await check(db, user, row.patient_id)
    encounter_id = row.encounter_id or await repo.visit_at(db, row.patient_id, row.agreed_at)
    if encounter_id is None:
        raise NotFound()
    withdrawn_at: datetime | None
    if row.status == "active":
        now = await repo.now(db)
        await store.create_consent(db, ConsentIn(
            patient_id=row.patient_id, kind=KIND, status="active", date_time=now,
            provision_type="deny", signature_method="verbal", encounter_id=row.encounter_id))
        withdrawn_at = now
    else:
        withdrawn_at = await repo.withdrawn_at(db, row)
        if withdrawn_at is None:
            raise Conflict(code="invalid-state-transition", currentState="replaced")
    name_patient(row.patient_id)
    await db.commit()
    return _view(row, encounter_id, withdrawn_at)


async def visit_consent(db: AsyncSession, repo: AmbientRepository, encounter_id: UUID
                        ) -> RecordingConsent | None:
    """The visit's standing agreement to recording, for the workspace read: what
    ``require_consent`` would accept for an ambient draft on this visit; None when none stands."""
    consent_id = await repo.standing_consent(db, encounter_id)
    row = await repo.consent(db, consent_id) if consent_id is not None else None
    return _view(row, encounter_id, None) if row is not None else None


async def require_consent(db: AsyncSession, repo: AmbientRepository, consent_id: UUID | None,
                          encounter_id: UUID) -> None:
    """An ambient draft's consent: standing (not withdrawn or replaced), the same patient, and
    for this visit: the one it names (0050), or, for one recorded before consents named their
    visit, given while this visit was open; else ``409 consent-required`` (``consentType``
    ``ambient-recording``). Another visit of the same patient, even one open at the same time,
    needs its own agreement."""
    row = await repo.consent(db, consent_id) if consent_id is not None else None
    visit = await repo.visit(db, encounter_id)
    if (row is None or visit is None or row.status != "active" or row.provision != "permit"
            or row.patient_id != visit.patient_id):
        raise consent_needed()
    if row.encounter_id is not None:
        # The agreement names its visit (0050): it covers that visit and no other.
        if row.encounter_id != visit.id:
            raise consent_needed()
    elif (visit.started_at is None or row.agreed_at < visit.started_at
          or (visit.ended_at is not None and row.agreed_at > visit.ended_at)):
        # Recorded before consents named their visit: the visit open when the patient agreed.
        raise consent_needed()


# ------------------------------------------------------------------- recording suggestions
@dataclass(frozen=True)
class Found:
    """A term's entry in our code tables; ``test_id`` is the order catalog's test."""
    system: str
    code: str
    display: str
    test_id: UUID | None = None


#: A term's entry in our tables for a kind (api.ambient_finder), or None.
Finder = Callable[[AsyncSession, str, str], Awaitable[Found | None]]


def _proposal(raw: dict[str, Any], found: Found | None) -> dict[str, Any] | None:
    """The stored proposal (the contract's AiProposal, camelCase), or None to drop it."""
    kind = raw["kind"]
    if kind == "follow-up":
        value, unit = raw.get("intervalValue"), raw.get("intervalUnit")
        if value is None or unit is None:
            return None
        return {"interval": {"value": value, "unit": unit}}
    if found is None:
        return None
    proposal: dict[str, Any] = {
        "code": {"system": found.system, "code": found.code, "display": found.display[:300]}}
    if kind == "prescription" and raw.get("dosageText"):
        proposal["dosageText"] = raw["dosageText"]
    if kind == "order":
        proposal["orderKind"] = raw.get("orderKind", "lab")
    return proposal


async def record(db: AsyncSession, ai: AIRepository, find: Finder, request: NoteDraftRequest,
                 result: DraftResult) -> int:
    """The draft's suggestions, each with its code from our tables; returns how many were kept
    (the rest are dropped, never shown). In the draft's own transaction."""
    kept, seen = 0, set()
    for raw in result.suggestions:
        kind = raw["kind"]
        found = None if kind == "follow-up" else await find(db, kind, raw["term"])
        proposal = _proposal(raw, found)
        # One chip per code, and one follow-up.
        key = (kind, (proposal or {}).get("code", {}).get("code"))
        if proposal is None or key in seen:
            continue
        seen.add(key)
        content = {"kind": kind, "proposal": proposal, "noteId": str(result.note.note_id)}
        if found is not None and found.test_id is not None:
            content["testId"] = str(found.test_id)
        await ai.record_suggestion(db, SuggestionRecord(
            request_id=result.provenance.request_id, feature=AIFeature.AMBIENT_DOCUMENTATION,
            patient_id=request.patient_id, encounter_id=request.encounter_id,
            target_resource_type=AMBIENT_SUGGESTION, content=content,
            confidence=raw.get("confidence", "low"), rationale=raw["rationale"],
            unknowns=()))
        kept += 1
    return kept


# --------------------------------------------------------------------- listing and deciding
async def _out(db: AsyncSession, ai: AIRepository, row: SuggestionRow) -> AmbientSuggestion:
    generated = await ai.generation(db, row.id)
    decided = await ai.decision_record(db, row.id)
    kind = row.content["kind"]
    note = row.content.get("noteId")
    return AmbientSuggestion(
        id=row.id, encounter_id=row.encounter_id, patient_id=row.patient_id,
        note_id=UUID(note) if note else None, kind=kind,
        proposal=AiProposal.model_validate(row.content["proposal"]),
        confidence=row.confidence, rationale=row.rationale, decision=row.decision,
        decided_at=decided.decided_at if decided else None,
        decided_by=decided.decided_by if decided else None,
        rejection_reason=decided.rejection_reason if decided else None,
        created_record=AmbientCreatedRecord(type=CREATES[kind], id=row.target_id)
        if row.decision == "accepted" and row.target_id is not None else None,
        generated_by=generated[0] if generated else AiGeneratedBy(
            model_name="unknown", pipeline_version="unknown"),
        created_at=row.created_at)


async def list_suggestions(db: AsyncSession, repo: AmbientRepository, ai: AIRepository,
                           check: ChartCheck, readable: Encounters, user: CurrentUser,
                           encounter_id: UUID, decision: str | None, limit: int, offset: int,
                           name_patient: NamePatient) -> tuple[AmbientSuggestionList, bool]:
    """listAmbientSuggestions: the visit as the user may read it (404, 403 D37); pending first,
    then the newest. Returns the page and whether there is more."""
    head = await readable(db, check, user, encounter_id)
    rows = await repo.suggestions(db, head.id, decision=decision, limit=limit + 1,
                                  offset=offset)
    name_patient(head.patient_id)
    return (AmbientSuggestionList(items=[await _out(db, ai, r) for r in rows[:limit]]),
            len(rows) > limit)


#: Each kind's draft, created in the caller's transaction; the last argument links the
#: suggestion to it before the one commit. Returns the created record's ID (api.py wires them
#: to the encounters, medications and orders services).
Create = Callable[[AsyncSession, CurrentUser, UUID, UUID, dict[str, Any], NamePatient,
                   Callable[[UUID], Awaitable[None]]], Awaitable[UUID]]


@dataclass(frozen=True)
class Actions:
    diagnosis: Create
    prescription: Create
    order: Create
    follow_up: Create


def _decision_body(body: AmbientSuggestionDecision) -> None:
    if body.decision == "rejected" and body.reason is None:
        raise ValidationFailed(errors=[field_error("body", "/reason", "required")])
    if body.decision != "rejected" and body.reason is not None:
        raise ValidationFailed(errors=[field_error("body", "/reason", "not-allowed-value")])


async def decide(db: AsyncSession, repo: AmbientRepository, ai: AIRepository, check: ChartCheck,
                 readable: Encounters, actions: Actions, user: CurrentUser,
                 suggestion_id: UUID, body: AmbientSuggestionDecision,
                 name_patient: NamePatient) -> AmbientSuggestion:
    """decideAmbientSuggestion: the body (422), the suggestion and its visit as the user may
    read them (404, 403 D37), still pending (409), prescriptions and orders by MD and APP only
    (403); then the decision, and for ``accepted`` its draft, committed together. A refusal by
    the draft's own rules rolls both back and the suggestion stays pending."""
    _decision_body(body)
    row = await repo.suggestion(db, suggestion_id)
    if row is None:
        raise NotFound()
    head = await readable(db, check, user, row.encounter_id)
    kind = row.content["kind"]
    if (body.decision == "accepted" and kind in ("prescription", "order")
            and not user.roles & PRESCRIBERS):
        raise Forbidden("Only a physician or an advanced practice provider creates this draft",
                        code="permission-denied")
    locked = await ai.suggestion(db, suggestion_id, lock=True)
    if locked is None:
        raise NotFound()
    if locked.decision != AIDecision.PENDING.value:
        raise Conflict(code="invalid-state-transition", currentState=locked.decision)
    await ai.decide(db, suggestion_id, AIDecision(body.decision), rejection_reason=body.reason)
    if body.decision == "accepted":
        async def link(record_id: UUID) -> None:
            await ai.set_suggestion_target(db, suggestion_id, record_id)

        create = {"diagnosis": actions.diagnosis, "prescription": actions.prescription,
                  "order": actions.order, "follow-up": actions.follow_up}[kind]
        await create(db, user, head.id, head.patient_id, row.content, name_patient, link)
    else:
        name_patient(head.patient_id)
        await db.commit()
    after = await repo.suggestion(db, suggestion_id)
    if after is None:   # never: it was just decided
        raise NotFound()
    return await _out(db, ai, after)
