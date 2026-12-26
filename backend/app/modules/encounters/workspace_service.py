"""The clinician visit workspace (#635 W17): one visit on one screen, from waiting to done.

- **getVisitWorkspace** puts the visit together from the modules that own each part. A part the
  user's role may not read is left out and named in ``unavailable``; it never fails the call.
- **startConsultation** (MD and APP): calls the patient in, moves the visit to ``with-provider``
  and records the start, in one transaction. Starting twice changes nothing.
- **wrapUpEncounter**: what still stands before Sign & finish. The blocking items are
  ``notes_service.signing_errors`` and ``closing_errors``, the rules Sign & finish runs, so the
  list never disagrees with it.
- **signAndFinishEncounter**: books the revisit when asked (D136), signs the note (D8) and closes
  the visit (D73), all or nothing, and signs and sends the visit's listed draft prescriptions and
  orders with it (#635 Stage 2) through the medications and orders services'
  ``sign_and_send_for_visit`` (#714), under their own rules (D97, D99, D110) and permissions.
- **bookFollowUp** (D136): the attending clinician books the revisit of their own visit, with the
  visit's provider at the visit's facility, under scheduling's own booking rules.
- **listFollowUpSlots** (#635 Stage 2): the same callers' free times for that revisit, from the
  visit's day plus the interval, through scheduling's own free-time rules (never overbooked).

Writes go through the modules that own the records (scheduling's booking and visit steps, Anand's
FHIR helpers); this module adds no write of its own. **Not here yet:** the video visit (W1) and
keeping ``wrapping-up`` (no column holds it yet, so the workspace shows ``in-consultation`` when
it is read again).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Conflict, Forbidden, ValidationFailed, field_error
from app.core.events import publish
from app.core.permissions import is_known_permission
from app.db.fhir_store import FhirStore

from ..ai.schemas import RecordingConsent
from ..history.schemas import Allergy, Problem
from ..patients.schemas import PatientSummary
from ..scheduling import repository as bookings
from ..scheduling import schemas as booking_schemas
from ..scheduling import service as scheduling
from ..scheduling.reference import PracticeSetupReads
from . import notes_service, procedure_notes
from . import workspace_schemas as ws
from .diagnoses_repository import DiagnosisRepository
from .notes_repository import NoteRepository
from .notes_service import NamePatient
from .repository import (
    EncounterHead,
    EncounterRepository,
    FollowUpIn,
    FollowUpRow,
    Versioned,
    follow_up_out,
)
from .service import (
    NO_FOLLOW_UP,
    ChartCheck,
    Rooms,
    business_rule,
    decode_cursor,
    due_date,
    page,
    readable,
    room,
    signed_notes_only,
    start_with_provider,
)
from .workspace_repository import VisitSteps, WorkspaceRepository

#: Start consultation, and the follow-up of their own visit (Vimal, 14 Dec; D136).
CLINICIANS = frozenset({"MD", "APP"})
BOOK_FOLLOW_UP = "follow-ups:book"
TELEHEALTH = "telehealth"
INSTRUCTIONS = "69730-0"  # LOINC: the note's patient instructions (D73)
OVER = ("finished", "cancelled", "entered-in-error")
MAX_LISTED = 100
#: listFollowUpSlots searches this many days from the target date (the contract).
SLOT_SEARCH_DAYS = 60
CONSENT_NAMES = {"privacy-notice": "privacy notice", "ambient-recording": "recording",
                 "information-sharing": "information sharing"}

Summary = Callable[[AsyncSession, UUID], Awaitable[PatientSummary | None]]
Allergies = Callable[[AsyncSession, UUID], Awaitable[list[Allergy]]]
Problems = Callable[[AsyncSession, UUID], Awaitable[list[Problem]]]
#: The open care gaps the user may read, or None when they may read none of the rules' records.
CareGaps = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[int | None]]
#: The visit's standing agreement to ambient recording (#635 Stage 2), or None.
VisitConsent = Callable[[AsyncSession, UUID], Awaitable[RecordingConsent | None]]


async def _no_consent(db: AsyncSession, encounter_id: UUID) -> RecordingConsent | None:
    return None


@dataclass(frozen=True)
class Parts:
    """Everything the workspace is put together from (each a FastAPI dependency)."""
    encounters: EncounterRepository
    notes: NoteRepository
    diagnoses: DiagnosisRepository
    visits: WorkspaceRepository
    summary: Summary
    allergies: Allergies
    problems: Problems
    care_gaps: CareGaps
    recording_consent: VisitConsent = _no_consent


def _state(current: str) -> Conflict:
    return Conflict(code="invalid-state-transition", currentState=current)


def _visit_state(status: str, started: bool) -> ws.VisitState:
    """``in-consultation`` only once a clinician started it (``with-provider``, MD and APP): a
    nurse's note also moves the encounter to ``in-progress``, but the patient is still waiting."""
    if status in OVER:
        return "done"
    return "in-consultation" if started else "waiting"


async def _steps(db: AsyncSession, parts: Parts, head: EncounterHead) -> VisitSteps:
    if head.appointment_id is None:  # an unscheduled encounter has no visit steps
        return VisitSteps()
    return await parts.visits.steps(db, head.appointment_id)


# --------------------------------------------------------------------------------------- read
async def workspace(db: AsyncSession, parts: Parts, user: CurrentUser, head: EncounterHead
                    ) -> Versioned[ws.VisitWorkspace]:
    """The workspace of a visit the caller has already checked (``readable``)."""
    found = await parts.encounters.get(db, head.id, signed_notes_only=signed_notes_only(user))
    encounter = found.value
    steps = await _steps(db, parts, head)
    missing: list[ws.Part] = []

    def may(part: ws.Part, permission: str) -> bool:
        if user.can(permission):
            return True
        missing.append(part)
        return False

    appointment = None
    if head.appointment_id is not None and may("appointment", "appointments:read"):
        appointment, _ = await scheduling.one(db, user, head.appointment_id)
    allergies = (await parts.allergies(db, head.patient_id)
                 if may("allergies", "allergies:read") else None)
    problems = (await parts.problems(db, head.patient_id)
                if may("problems", "problems:read") else None)
    draft = None
    if may("draftNote", "notes:read") and not signed_notes_only(user):
        mine = await parts.notes.user_practitioner(db, user.id)
        drafts = await parts.visits.open_drafts(db, head.id)
        # The user's own draft first: it is the one they write in and sign.
        chosen = next((n for n, author in drafts if mine is not None and author == mine),
                      drafts[0][0] if drafts else None)
        if chosen is not None:
            draft = (await parts.notes.get(db, chosen)).value
    counts = ws.Counts()
    if may("resultsToReview", "results:read"):
        counts.results_to_review = await parts.visits.results_to_review(db, head.patient_id)
    gaps = await parts.care_gaps(db, user, head.patient_id)
    if gaps is None:
        missing.append("openCareGaps")
    else:
        counts.open_care_gaps = gaps
    if may("unsignedOrders", "orders:read"):
        counts.unsigned_orders = len(await parts.visits.draft_orders(db, head.id))
    if may("draftPrescriptions", "prescriptions:read"):
        counts.draft_prescriptions = len(await parts.visits.draft_prescriptions(db, head.id))
    # Not named in ``unavailable`` (a new value there would break the contract): every role
    # that records reads it, and Draft with AI asks again without it.
    consent = (await parts.recording_consent(db, head.id)
               if user.can("transcriptions:read") else None)
    summary = await parts.summary(db, head.patient_id)
    if summary is None:  # never: the chart check found the patient
        raise RuntimeError("the visit's patient has no summary")
    started = steps.started_at
    if started is None and head.appointment_id is None and encounter.status == "in-progress":
        started = encounter.started_at
    return Versioned(ws.VisitWorkspace(
        encounter=encounter, appointment=appointment, patient=summary, allergies=allergies,
        problems=problems, visit_state=_visit_state(encounter.status, started is not None),
        waiting_since=steps.waiting_since, consultation_started_at=started,
        room_name=steps.room_name, telehealth=steps.telehealth, draft_note=draft,
        follow_up=encounter.follow_up, recording_consent=consent, counts=counts,
        unavailable=missing), found.version)


async def get(db: AsyncSession, parts: Parts, check: ChartCheck, user: CurrentUser,
              encounter_id: UUID) -> Versioned[ws.VisitWorkspace]:
    head = await readable(db, parts.encounters, check, user, encounter_id)
    return await workspace(db, parts, user, head)


# -------------------------------------------------------------------------------------- start
async def start(db: AsyncSession, parts: Parts, check: ChartCheck, rooms: Rooms,
                user: CurrentUser, encounter_id: UUID, body: ws.ConsultationStart,
                name_patient: NamePatient, *, commit: bool = True
                ) -> Versioned[ws.VisitWorkspace]:
    """startConsultation. The appointment is locked first, then the encounter, as
    recordVisitStatus locks them. ``commit=False`` leaves the transaction to the caller, for a
    start that is one step of a larger write (startVideoVisit: check-in, start and the video
    visit in one transaction, D134)."""
    head = await readable(db, parts.encounters, check, user, encounter_id)
    if not user.roles & CLINICIANS:
        raise Forbidden("Only the clinician starts the consultation", code="permission-denied")
    if body.room_location_id is not None and (
            head.facility_id is None
            or body.room_location_id not in await rooms(db, head.facility_id)):
        raise business_rule([field_error("body", "/roomLocationId", "invalid-reference")])
    appointment = None
    if head.appointment_id is not None:
        appointment = await bookings.locked(db, head.appointment_id)
    locked = await parts.encounters.head(db, encounter_id, lock=True)
    if locked.status in OVER:
        raise _state(locked.status)
    steps = await _steps(db, parts, locked)
    name_patient(head.patient_id)
    already = steps.started_at is not None or (appointment is None
                                               and locked.status == "in-progress")
    if already:
        return await workspace(db, parts, user, locked)
    if appointment is not None and appointment.status != "checked-in":
        raise _state(appointment.status)
    if steps.telehealth and not await parts.visits.has_consent(db, head.patient_id, TELEHEALTH):
        raise Conflict("The patient's telehealth consent isn't recorded",
                       code="consent-required", consentType=TELEHEALTH)
    at = await bookings.db_now(db)
    room_id = steps.room_id
    moved = body.room_location_id is not None and body.room_location_id != steps.room_id
    if moved and body.room_location_id is not None and locked.status in ("arrived", "triaged"):
        room_id = body.room_location_id
        await room(db, encounter_id, room_id)
        if head.appointment_id is not None:
            await bookings.add_visit_step(db, head.appointment_id, "roomed", at, room_id)
    if locked.status in ("arrived", "triaged"):
        await start_with_provider(db, encounter_id)
        await _event(db, head, "encounter.status-changed", f"encounter/{encounter_id}",
                     {"status": "in-progress"})
    if head.appointment_id is not None:
        await bookings.add_visit_step(db, head.appointment_id, "with-provider", at)
        subject = f"appointment/{head.appointment_id}"
        called = {"encounterId": str(encounter_id)}
        if room_id is not None:
            called["locationId"] = str(room_id)
        provider = await parts.visits.attending(db, encounter_id)
        if provider is not None:
            called["providerId"] = str(provider)
        await _event(db, head, "appointment.called-in", subject, called)
        await _event(db, head, "appointment.status-changed", subject,
                     {"visitStatus": "with-provider"})
    await _event(db, head, "encounter.consultation-started", f"encounter/{encounter_id}",
                 {"startedAt": at.isoformat()})
    if commit:
        await db.commit()
    return await workspace(db, parts, user, await parts.encounters.head(db, encounter_id))


async def _event(db: AsyncSession, head: EncounterHead, kind: str, subject: str,
                 data: dict[str, str]) -> None:
    await publish(db, kind, subject, data, facility_id=head.facility_id,
                  patient_id=head.patient_id)


# ------------------------------------------------------------------------------------ wrap up
async def _blockers(db: AsyncSession, parts: Parts, user: CurrentUser, head: EncounterHead
                    ) -> tuple[list[ws.WrapUpItem], UUID | None]:
    """What Sign & finish would refuse now, and the draft it would sign."""
    items: list[ws.WrapUpItem] = []
    mine = await parts.notes.user_practitioner(db, user.id)
    drafts = await parts.visits.open_drafts(db, head.id)
    own = next((n for n, author in drafts if mine is not None and author == mine), None)

    def blocked(kind: ws.WrapUpKind, message: str, record: UUID | None = None) -> None:
        items.append(ws.WrapUpItem(kind=kind, blocking=True, message=message, record_id=record))

    if own is None:
        blocked("no-draft-note", "Write the visit note: there is no draft of yours to sign.")
    else:
        note = await parts.notes.head(db, own)
        if note is not None:
            for e in await notes_service.signing_errors(db, parts.notes, note):
                if e["pointer"].endswith("/aiDecision"):
                    blocked("ai-suggestion-undecided",
                            "Accept, edit or reject each AI section of the note.", own)
                else:
                    blocked("note-section-empty", "Fill in the note's required sections.", own)
    for other in (n for n, _ in drafts if n != own):
        blocked("other-draft-open", "Another draft note of this visit is still open.", other)
    for e in await notes_service.closing_errors(db, parts.notes, parts.diagnoses, head):
        if e["pointer"] == "/diagnoses":
            blocked("no-diagnosis", "Add at least one diagnosis.")
    unique = {(i.kind, i.record_id): i for i in items}  # one line per kind and record
    return list(unique.values()), own


async def _procedure_consent_on_file(db: AsyncSession, parts: Parts, note_id: UUID) -> bool:
    """False only for a procedure note whose consent is missing, or no longer active (#635 W9:
    an emergency procedure comes before its paperwork, so the gap shows but never blocks)."""
    note = await parts.notes.head(db, note_id)
    if note is None or note.type_code != procedure_notes.PROCEDURE_NOTE:
        return True
    raw = (note.procedure_details or {}).get("consentId")
    try:
        consent_id = UUID(str(raw)) if raw else None
    except ValueError:
        consent_id = None
    return consent_id is not None and await parts.notes.procedure_consent(
        db, note.patient_id, consent_id)


async def wrap_up(db: AsyncSession, parts: Parts, check: ChartCheck, user: CurrentUser,
                  encounter_id: UUID, name_patient: NamePatient) -> ws.WrapUpChecklist:
    head = await readable(db, parts.encounters, check, user, encounter_id)
    if head.status != "in-progress":
        raise _state(head.status)
    items, own = await _blockers(db, parts, user, head)
    can = not items

    def reminder(kind: ws.WrapUpKind, message: str, record: UUID | None = None) -> None:
        items.append(ws.WrapUpItem(kind=kind, blocking=False, message=message[:200],
                                   record_id=record))

    if user.can("orders:read"):
        for o in await parts.visits.draft_orders(db, encounter_id):
            reminder("unsigned-orders", f"Order not signed: {o.name or 'unnamed'}", o.id)
    if user.can("prescriptions:read"):
        for p in await parts.visits.draft_prescriptions(db, encounter_id):
            reminder("draft-prescriptions", f"Prescription not signed: {p.name or 'unnamed'}",
                     p.id)
    if own is not None:
        note = (await parts.notes.get(db, own)).value
        if not any(s.code == INSTRUCTIONS and s.text and s.text.strip() for s in note.sections):
            reminder("no-instructions", "The note has no patient instructions.", own)
        if not await _procedure_consent_on_file(db, parts, own):  # #635 W9: never blocks
            reminder("consent-missing", "Procedure consent not on file.", own)
    if await parts.encounters.follow_up(db, encounter_id) is None:
        reminder("no-follow-up", "No follow-up has been asked for.")
    for kind in await parts.visits.missing_consents(db, head.patient_id):
        reminder("consent-missing",
                 f"Required consent not recorded: {CONSENT_NAMES.get(kind, kind)}.")
    name_patient(head.patient_id)
    await _event(db, head, "encounter.status-changed", f"encounter/{encounter_id}",
                 {"status": head.status, "visitState": "wrapping-up"})
    await db.commit()
    return ws.WrapUpChecklist(visit_state="wrapping-up", can_sign_and_finish=can,
                              items=items[:50])


# ---------------------------------------------------------------------------------- follow-up
async def _own_visit(db: AsyncSession, parts: Parts, user: CurrentUser, encounter_id: UUID
                     ) -> UUID:
    """D136: only the visit's attending clinician books its follow-up. Returns them."""
    mine = await parts.notes.user_practitioner(db, user.id)
    attending = await parts.visits.attending(db, encounter_id)
    if not user.roles & CLINICIANS or mine is None or mine != attending:
        raise Forbidden("Only the visit's clinician books its follow-up",
                        code="permission-denied")
    return mine


async def _bookable(db: AsyncSession, parts: Parts, user: CurrentUser, head: EncounterHead
                    ) -> tuple[UUID, FollowUpRow | None]:
    """The checks booking and suggesting times share: the attending clinician (D136), a visit
    still open to a follow-up, at a facility, whose request (if any) is still open."""
    provider = await _own_visit(db, parts, user, head.id)
    if head.status in NO_FOLLOW_UP or head.facility_id is None:
        raise _state(head.status)
    current = await parts.encounters.follow_up(db, head.id)
    if current is not None and current.status != "open":
        raise _state(current.status)
    return provider, current


async def _visit_type(db: AsyncSession, parts: Parts, head: EncounterHead, given: UUID | None,
                      current: FollowUpRow | None) -> UUID | None:
    """The revisit's type: the one given, else the open request's, else the visit's own."""
    kind = given or (current.appointment_type_id if current else None)
    if kind is None and head.appointment_id is not None:
        kind = await parts.visits.appointment_type(db, head.appointment_id)
    return kind


async def follow_up_slots(db: AsyncSession, parts: Parts, check: ChartCheck,
                          ref: PracticeSetupReads, user: CurrentUser, encounter_id: UUID, *,
                          interval_value: int, interval_unit: ws.IntervalUnit,
                          appointment_type_id: UUID | None, limit: int, cursor: str | None,
                          now: datetime) -> ws.FollowUpSlotList:
    """listFollowUpSlots: free times on or after the visit's day plus the interval (never before
    today), earliest first, with the visit's provider at its facility, for up to
    ``SLOT_SEARCH_DAYS`` days. Only the pages asked for are searched; nothing is written."""
    offset = decode_cursor(cursor)
    head = await readable(db, parts.encounters, check, user, encounter_id)
    provider, current = await _bookable(db, parts, user, head)
    kind = await _visit_type(db, parts, head, appointment_type_id, current)
    if kind is None:
        raise business_rule([field_error("query", "appointmentTypeId", "required")])
    if not await ref.appointment_types(db, [kind]):
        raise business_rule([field_error("query", "appointmentTypeId", "invalid-reference")])
    if head.facility_id is None:  # never: _bookable refused it
        raise _state(head.status)
    fac = await scheduling.facility(db, ref, user, head.facility_id)
    visit, today = await parts.visits.visit_day(db, head.id, now)
    target = max(due_date(visit, interval_value, interval_unit), today)
    found: list[booking_schemas.Slot] = []
    for n in range(SLOT_SEARCH_DAYS):
        _, free = await scheduling.free_times_at(db, ref, fac, target + timedelta(days=n),
                                                 provider, kind, now)
        found.extend(s for s in free if not s.overbook)
        if len(found) > offset + limit:  # enough for this page and to know there is another
            break
    items, next_cursor = page(found[offset:offset + limit + 1], limit, offset)
    return ws.FollowUpSlotList(target_date=target, time_zone=fac.time_zone, provider_id=provider,
                               facility_id=fac.id, items=items, next_cursor=next_cursor)


async def _book(db: AsyncSession, parts: Parts, ref: PracticeSetupReads, user: CurrentUser,
                head: EncounterHead, body: ws.FollowUpBooking, now: datetime, prefix: str = ""
                ) -> UUID:
    """The revisit, in the caller's transaction: scheduling's booking (its rules, the
    eligibility check and ``appointment.booked``) with ``followUpOfEncounterId`` (D98)."""
    provider, current = await _bookable(db, parts, user, head)
    if head.facility_id is None:  # never: _bookable refused it
        raise _state(head.status)
    kind = await _visit_type(db, parts, head, body.appointment_type_id, current)
    if kind is None:
        raise business_rule([field_error("body", f"{prefix}/appointmentTypeId", "required")])
    # The patient first, then the encounter, as POST /appointments takes them.
    await bookings.lock_patient(db, head.patient_id)
    if current is None:  # D136: the request is made from the booking
        visit, day = await parts.visits.visit_day(db, head.id, body.start_at)
        days = min(max((day - visit).days, 1), 365)
        await parts.encounters.put_follow_up(db, head.id, head.patient_id, FollowUpIn(
            interval_value=days, interval_unit="day", appointment_type_id=kind,
            practitioner_id=provider, note=None), user.id)
    try:
        return await scheduling.book(db, ref, user, booking_schemas.AppointmentCreate(
            patient_id=head.patient_id, provider_id=provider, facility_id=head.facility_id,
            appointment_type_id=kind, start_at=body.start_at,
            duration_minutes=body.duration_minutes, reason_for_visit=body.reason_for_visit,
            follow_up_of_encounter_id=head.id), now)
    except ValidationFailed as refused:  # name the field where this body has it
        raise business_rule([
            {**e, "pointer": prefix + e["pointer"]} if "pointer" in e else e
            for e in refused.extensions.get("errors", [])]) from refused


async def book_follow_up(db: AsyncSession, parts: Parts, check: ChartCheck,
                         ref: PracticeSetupReads, user: CurrentUser, encounter_id: UUID,
                         body: ws.FollowUpBooking, now: datetime, name_patient: NamePatient
                         ) -> ws.FollowUpBooked:
    head = await readable(db, parts.encounters, check, user, encounter_id)
    appointment_id = await _book(db, parts, ref, user, head, body, now)
    name_patient(head.patient_id)
    await db.commit()
    appointment, _ = await scheduling.one(db, user, appointment_id)
    follow_up = await parts.encounters.follow_up(db, encounter_id)
    if follow_up is None:  # never: it was just booked
        raise RuntimeError("the booked follow-up has no request")
    return ws.FollowUpBooked(appointment=appointment, follow_up=follow_up_out(follow_up))


# ------------------------------------------------------------------------------ sign & finish
#: One kind of draft's ``sign_and_send_for_visit`` (the medications and orders services, #714),
#: bound to its module's repository and partner: (db, user, encounter, patient, items) → the
#: signed records as the contract shows them, in the caller's transaction (no commit).
SignDrafts = Callable[[AsyncSession, CurrentUser, UUID, UUID, Sequence[ws.SignAndFinishItem]],
                      Awaitable[list[Any]]]


@dataclass(frozen=True)
class Signers:
    prescriptions: SignDrafts
    orders: SignDrafts


#: Each list needs its own sign-and-send permission as well (the contract's SignAndFinish).
DRAFT_PERMISSIONS = (("prescriptions", "prescriptions:sign-and-send", "prescriptions"),
                     ("orders", "orders:sign-and-send", "orders"))


async def sign_and_finish(db: AsyncSession, parts: Parts, check: ChartCheck, store: FhirStore,
                          ref: PracticeSetupReads, user: CurrentUser, encounter_id: UUID,
                          body: ws.SignAndFinish, if_match: str | None, now: datetime,
                          name_patient: NamePatient, *, signers: Signers
                          ) -> Versioned[ws.SignAndFinishResult]:
    """One transaction. The booking goes first, because it takes the patient's and the provider's
    locks before the encounter's, as ``POST /appointments`` does; the visit's draft prescriptions
    and orders are signed once the encounter is locked (encounter, then drafts, #714). Nothing is
    kept if the signing, the drafts or the closing then refuse."""
    head = await readable(db, parts.encounters, check, user, encounter_id)
    if not user.can("encounters:close"):
        raise Forbidden("Your role does not finish a visit", code="permission-denied")
    for field, permission, what in DRAFT_PERMISSIONS:
        if getattr(body, field) and not user.can(permission):
            raise Forbidden(f"Your role does not sign and send {what}", code="permission-denied")
    note = await parts.notes.head(db, body.note_id)
    if note is None or note.encounter_id != encounter_id:
        raise business_rule([field_error("body", "/noteId", "invalid-reference")])
    if note.status in ("final", "amended"):
        raise Conflict("The note is already signed", code="record-locked")
    if note.status != "preliminary":
        raise _state(note.status)
    if head.status != "in-progress":
        raise _state(head.status)
    errors = await notes_service.signing_errors(db, parts.notes, note)
    counts = await parts.notes.counts(db, encounter_id)
    if counts.drafts > 1:  # another draft stays open after this one is signed
        errors.append(field_error("body", "/notes", "not-allowed-value"))
    if head.appointment_id is not None and not await parts.diagnoses.live(db, encounter_id):
        errors.append(field_error("body", "/diagnoses", "required"))
    if errors:
        raise Conflict("Settle these before signing", code="invalid-state-transition",
                       currentState=head.status, errors=errors)
    if body.follow_up is not None:
        if not (is_known_permission(BOOK_FOLLOW_UP) and user.can(BOOK_FOLLOW_UP)):
            raise Forbidden("Your role does not book a follow-up", code="permission-denied")
        await _book(db, parts, ref, user, head, body.follow_up, now, prefix="/followUp")
    await notes_service.sign_in_transaction(db, parts.encounters, parts.notes, store, check,
                                            user, body.note_id, if_match)
    locked = await parts.encounters.head(db, encounter_id, lock=True)
    if locked.status != "in-progress":
        raise _state(locked.status)
    # Each refusal names its draft (recordId, pointers under /prescriptions/{i} or /orders/{i});
    # the request then rolls back, so nothing here is kept.
    prescriptions = await signers.prescriptions(db, user, encounter_id, head.patient_id,
                                                body.prescriptions or [])
    orders = await signers.orders(db, user, encounter_id, head.patient_id, body.orders or [])
    left = await notes_service.closing_errors(db, parts.notes, parts.diagnoses, locked)
    if left:  # changed since the first check
        raise Conflict("Settle these before signing", code="invalid-state-transition",
                       currentState=locked.status, errors=left)
    await notes_service.finish_in_transaction(db, store, locked)
    name_patient(head.patient_id)
    await db.commit()
    finished = await parts.encounters.get(db, encounter_id, signed_notes_only=False)
    mine = await parts.notes.user_practitioner(db, user.id)
    waiting = (await parts.visits.next_waiting(db, mine, user.facility_ids, now)
               if mine is not None else None)
    return Versioned(ws.SignAndFinishResult(
        encounter=finished.value, note=(await parts.notes.get(db, body.note_id)).value,
        follow_up=finished.value.follow_up,
        next_patient=(ws.NextPatient(appointment_id=waiting[0], patient_id=waiting[1])
                      if waiting else None),
        prescriptions=prescriptions or None, orders=orders or None), finished.version)
