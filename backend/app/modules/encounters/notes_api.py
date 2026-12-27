"""Notes API (inventory #66, #75-80, #82; contracts/openapi/modules/encounters.yaml) and closing
the visit. Each route's operation_id is the contract's operationId; the permission (`require`) is
the first dependency. Every route runs the facility and restricted-chart checks first (D37), and
names the patient for core's audit (x-audit patient "result"): before the commit for writes,
before returning for reads.

The note templates are Anand's (practice setup, x-owner anand): createNote reads one through his
module's repository (``template_reader``), the seam the tests replace.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require

from ..history import service as history_service
from ..history.repository import SqlAllergyRepository, SqlHistoryRepository
from ..medications import service as medications_service
from ..medications.repository import SqlMedicationRepository
from ..practice_setup.repository import SqlSetupRepository
from . import note_prefill, schemas, service
from . import notes_schemas as nschemas
from . import notes_service as nservice
from .api import (
    DB,
    Audit,
    AuditPatients,
    Check,
    Cursor,
    EncounterId,
    IfMatch,
    Limit,
    PatientId,
    Repo,
    Store,
)
from .diagnoses_api import DRepo
from .notes_repository import NoteRepository, SqlNoteRepository

router: APIRouter = APIRouter(tags=["encounters"])

NOTE = "/notes/{noteId}"


def note_repository() -> NoteRepository:
    return SqlNoteRepository()


def template_reader() -> nservice.Template:
    """A note template through practice setup's repository (Anand's read; RLS keeps it to the
    clinic)."""
    setup = SqlSetupRepository()

    async def read(db: AsyncSession, template_id: UUID) -> nservice.TemplateIn | None:
        found = await setup.get_note_template(db, template_id)
        if found is None:
            return None
        return nservice.TemplateIn(
            id=found.id, name=found.name, note_type_loinc=found.note_type_loinc,
            active=found.active, owner_user_id=found.owner_user_id,
            sections=tuple((s.sequence, s.section_code, s.title, s.default_text)
                           for s in found.sections))

    return read


def chart_history(check: Check) -> note_prefill.ChartHistory:
    """The smart H&P's chart parts (#635 W14), each read through its own module's service as the
    clinician: only with its read permission, under the same facility and restricted-chart rules
    as the clinician's own screens (D37, D138), entered-in-error records left out. A record with
    a label that keeps it off the timeline (PSY, D86) is left out too: copied into a note's text,
    it would lose its label."""
    history = SqlHistoryRepository()
    notes = SqlNoteRepository()

    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID
                   ) -> note_prefill.ChartParts:
        async def part(permission: str, reader: Any) -> list[Any] | None:
            if not user.can(permission):
                return None
            found, _ = await history_service.page(
                db, check, user, patient_id, reader, include_entered_in_error=False,
                limit=note_prefill.LIMIT, cursor=None)
            return list(found)

        allergies = None
        if user.can("allergies:read"):
            allergies, _ = await history_service.list_allergies(
                db, SqlAllergyRepository(), check, user, patient_id,
                include_entered_in_error=False, limit=note_prefill.LIMIT, cursor=None)
        medications = None
        if user.can("medications:read"):
            medications = (await medications_service.list_medications(
                db, SqlMedicationRepository(), check, user, patient_id, status="active",
                limit=note_prefill.LIMIT, cursor=None)).items
        parts = note_prefill.ChartParts(
            problems=await part("problems:read", history.problems),
            surgeries=await part("surgical-history:read", history.surgical_history),
            family=await part("family-history:read", history.family_history),
            social=await part("social-history:read", history.social_history),
            medications=medications, allergies=allergies)
        return note_prefill.without(parts, await notes.labelled(db, note_prefill.ids(parts)))

    return read


NRepo = Annotated[NoteRepository, Depends(note_repository)]
History = Annotated[note_prefill.ChartHistory, Depends(chart_history)]
Templates = Annotated[nservice.Template, Depends(template_reader)]
NoteId = Annotated[UUID, Path(alias="noteId")]


def _named(request: Request, audit: AuditPatients) -> nservice.NamePatient:
    def name(patient_id: UUID) -> None:
        audit(request, [patient_id])
    return name


@router.get("/encounters/{encounterId}/notes", operation_id="listEncounterNotes",
            response_model=nschemas.NoteList, response_model_exclude_none=True)
async def list_encounter_notes(
    user: Annotated[CurrentUser, Depends(require("notes:read"))],
    encounter_id: EncounterId, request: Request, db: DB, repo: Repo, nrepo: NRepo,
    check: Check, audit: Audit,
    note_status: Annotated[nschemas.NoteStatus | None, Query(alias="status")] = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> nschemas.NoteList:
    patient_id, items, next_cursor = await nservice.list_for_encounter(
        db, repo, nrepo, check, user, encounter_id, status=note_status, limit=limit,
        cursor=cursor)
    audit(request, [patient_id])
    return nschemas.NoteList(items=items, next_cursor=next_cursor)


@router.get("/patients/{patientId}/notes", operation_id="listPatientNotes",
            response_model=nschemas.PatientNoteList, response_model_exclude_none=True)
async def list_patient_notes(
    user: Annotated[CurrentUser, Depends(require("notes:read"))],
    patient_id: PatientId, db: DB, nrepo: NRepo, check: Check,
    kind: nschemas.NoteKind | None = None,
    author_id: Annotated[UUID | None, Query(alias="authorId")] = None,
    encounter_id: Annotated[UUID | None, Query(alias="encounterId")] = None,
    note_status: Annotated[nschemas.NoteStatus | None, Query(alias="status")] = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> nschemas.PatientNoteList:
    """Core audits the read against the path's patientId (x-audit)."""
    items, next_cursor = await nservice.list_for_patient(
        db, nrepo, check, user, patient_id, kind=kind, author_id=author_id,
        encounter_id=encounter_id, status=note_status, limit=limit, cursor=cursor)
    return nschemas.PatientNoteList(items=items, next_cursor=next_cursor)


@router.post("/encounters/{encounterId}/notes", operation_id="createNote",
             status_code=status.HTTP_201_CREATED, response_model=nschemas.Note,
             response_model_exclude_none=True)
async def create_note(
    user: Annotated[CurrentUser, Depends(require("notes:create"))],
    encounter_id: EncounterId, body: nschemas.NoteCreate, request: Request,
    response: Response, db: DB, repo: Repo, nrepo: NRepo, store: Store, check: Check,
    audit: Audit, templates: Templates, history: History,
) -> nschemas.Note:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it."""
    created = await nservice.create(db, repo, nrepo, store, check, templates, user,
                                    encounter_id, body, _named(request, audit), history)
    response.headers["ETag"] = service.etag(created.version)
    response.headers["Location"] = f"/api/v1/notes/{created.value.id}"
    return created.value


@router.get(NOTE, operation_id="getNote", response_model=nschemas.Note,
            response_model_exclude_none=True)
async def get_note(
    user: Annotated[CurrentUser, Depends(require("notes:read"))],
    note_id: NoteId, request: Request, response: Response, db: DB, repo: Repo, nrepo: NRepo,
    check: Check, audit: Audit,
) -> nschemas.Note:
    found = await nservice.get(db, repo, nrepo, check, user, note_id)
    audit(request, [found.value.patient_id])
    response.headers["ETag"] = service.etag(found.version)
    return found.value


@router.patch(NOTE, operation_id="updateNoteDraft", response_model=nschemas.Note,
              response_model_exclude_none=True)
async def update_note_draft(
    user: Annotated[CurrentUser, Depends(require("notes:update"))],
    note_id: NoteId, body: nschemas.NotePatch, request: Request, response: Response, db: DB,
    repo: Repo, nrepo: NRepo, store: Store, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> nschemas.Note:
    saved = await nservice.update(db, repo, nrepo, store, check, user, note_id, body, if_match,
                                  _named(request, audit))
    response.headers["ETag"] = service.etag(saved.version)
    return saved.value


@router.post(NOTE + "/sign", operation_id="signNote", response_model=nschemas.Note,
             response_model_exclude_none=True)
async def sign_note(
    user: Annotated[CurrentUser, Depends(require("notes:sign"))],
    note_id: NoteId, request: Request, response: Response, db: DB, repo: Repo, nrepo: NRepo,
    store: Store, check: Check, audit: Audit, if_match: IfMatch = None,
) -> nschemas.Note:
    signed = await nservice.sign(db, repo, nrepo, store, check, user, note_id, if_match,
                                 _named(request, audit))
    response.headers["ETag"] = service.etag(signed.version)
    return signed.value


@router.post(NOTE + "/addenda", operation_id="addNoteAddendum", response_model=nschemas.Note,
             response_model_exclude_none=True)
async def add_note_addendum(
    user: Annotated[CurrentUser, Depends(require("note-addenda:create"))],
    note_id: NoteId, body: nschemas.AddendumCreate, request: Request, response: Response,
    db: DB, repo: Repo, nrepo: NRepo, store: Store, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> nschemas.Note:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it."""
    amended = await nservice.add_addendum(db, repo, nrepo, store, check, user, note_id,
                                          body.text, if_match, _named(request, audit))
    response.headers["ETag"] = service.etag(amended.version)
    return amended.value


@router.post(NOTE + "/cosign", operation_id="cosignNote", response_model=nschemas.Note,
             response_model_exclude_none=True)
async def cosign_note(
    user: Annotated[CurrentUser, Depends(require("notes:cosign"))],
    note_id: NoteId, body: nschemas.CosignDecision, request: Request, response: Response,
    db: DB, repo: Repo, nrepo: NRepo, store: Store, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> nschemas.Note:
    """Co-sign, or return to the author (D73): ``note.cosigned`` or ``note.cosign-returned``."""
    decided = await nservice.cosign(db, repo, nrepo, store, check, user, note_id, body,
                                    if_match, _named(request, audit))
    response.headers["ETag"] = service.etag(decided.version)
    return decided.value


@router.post(NOTE + "/entered-in-error", operation_id="markNoteEnteredInError",
             response_model=nschemas.Note, response_model_exclude_none=True)
async def mark_note_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("notes:entered-in-error"))],
    note_id: NoteId, body: nschemas.NoteEnteredInError, request: Request, response: Response,
    db: DB, repo: Repo, nrepo: NRepo, store: Store, check: Check, audit: Audit,
) -> nschemas.Note:
    """D14: kept with its versions and Provenance, marked in the chart; ``note.entered-in-error``
    tells billing."""
    marked = await nservice.enter_in_error(db, repo, nrepo, store, check, user, note_id,
                                           body.reason, _named(request, audit))
    response.headers["ETag"] = service.etag(marked.version)
    return marked.value


@router.get(NOTE + "/versions", operation_id="listNoteVersions",
            response_model=nschemas.NoteVersionList, response_model_exclude_none=True)
async def list_note_versions(
    user: Annotated[CurrentUser, Depends(require("notes:read"))],
    note_id: NoteId, request: Request, db: DB, repo: Repo, nrepo: NRepo, check: Check,
    audit: Audit, limit: Limit = 25, cursor: Cursor = None,
) -> nschemas.NoteVersionList:
    patient_id, items, next_cursor = await nservice.versions(
        db, repo, nrepo, check, user, note_id, limit=min(limit, 50), cursor=cursor)
    audit(request, [patient_id])
    return nschemas.NoteVersionList(items=items, next_cursor=next_cursor)


@router.post("/encounters/{encounterId}/entered-in-error",
             operation_id="markEncounterEnteredInError", response_model=schemas.Encounter,
             response_model_exclude_none=True)
async def mark_encounter_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("encounters:entered-in-error"))],
    encounter_id: EncounterId, body: schemas.EncounterEnteredInError, request: Request,
    response: Response, db: DB, repo: Repo, nrepo: NRepo, store: Store, check: Check,
    audit: Audit,
) -> schemas.Encounter:
    marked = await nservice.entered_in_error(db, repo, nrepo, store, check, user, encounter_id,
                                             body.reason, _named(request, audit))
    response.headers["ETag"] = service.etag(marked.version)
    return marked.value


@router.post("/encounters/{encounterId}/close", operation_id="closeEncounter",
             response_model=schemas.Encounter, response_model_exclude_none=True)
async def close_encounter(
    user: Annotated[CurrentUser, Depends(require("encounters:close"))],
    encounter_id: EncounterId, request: Request, response: Response, db: DB, repo: Repo,
    nrepo: NRepo, drepo: DRepo, store: Store, check: Check, audit: Audit,
) -> schemas.Encounter:
    closed = await nservice.close(db, repo, nrepo, drepo, store, check, user, encounter_id,
                                  _named(request, audit))
    response.headers["ETag"] = service.etag(closed.version)
    return closed.value
