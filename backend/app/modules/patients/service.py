"""Rules for patients, identifiers and related persons (patients.yaml; batch 1 plan §2.1).

The service owns the transaction: it reads through the repository, writes through the FHIR write
helpers (``store.FhirStore``), and commits once, so a request's writes land together or not at
all (DATA_OWNERSHIP §3.1). Core's middleware writes the audit rows inside the same commit (#79).
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    Conflict,
    InvalidCursor,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
    ValidationFailed,
    field_error,
)

from . import schemas, typed_search
from .matching import Person, possible_duplicates
from .repository import PatientRepository, SqlPatientRepository, Versioned
from .store import (
    UNSET,
    Coded,
    EmployerIn,
    FhirStore,
    IdentifierIn,
    InvalidInput,
    Name,
    PatientChanges,
    PatientIn,
    PostalAddress,
    RaceOrEthnicity,
    RelatedPersonChanges,
    RelatedPersonIn,
    ResourceNotFound,
    StaleVersion,
    Telecom,
    Written,
)


async def check_provider(db: AsyncSession, repo: PatientRepository, provider_id: UUID | None
                         ) -> None:
    """The primary provider must be an active practitioner of the user's clinic (another
    clinic's is invisible through row-level security, so it reads as unknown)."""
    if provider_id is not None and not await repo.is_provider(db, provider_id):
        raise ValidationFailed(errors=[field_error("body", "/generalPractitionerId",
                                                   "invalid-reference")])


def business_rule(location: str, where: str, code: str) -> ValidationFailed:
    return ValidationFailed(code="business-rule-violation",
                            errors=[field_error(location, where, code)])


# ------------------------------------------------------------------------ ETags, If-Match, cursors
def etag(version: int) -> str:
    """A strong ETag from the row version (API_STANDARDS §11)."""
    return f'"{version}"'


def if_match_version(header: str | None) -> int:
    if header is None:
        raise PreconditionRequired()
    value = header.strip()
    if value.startswith('"') and value.endswith('"') and value[1:-1].isdigit():
        return int(value[1:-1])
    raise PreconditionFailed()  # a weak or malformed tag never matches a strong one


def stale(error: StaleVersion) -> PreconditionFailed:
    return PreconditionFailed(headers={"ETag": etag(error.current_version)})


def encode_cursor(offset: int) -> str:
    """Opaque page cursor. Core's encrypted cursors (T22) replace this when they land."""
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError) as bad:
        raise InvalidCursor() from bad
    kind, _, number = raw.partition(":")
    if kind != "o" or not number.isdigit():
        raise InvalidCursor()
    return int(number)


def page[T](items: list[T], limit: int, offset: int) -> tuple[list[T], str | None]:
    """The repository fetches limit + 1 rows; the extra one says whether there is a next page."""
    if len(items) > limit:
        return items[:limit], encode_cursor(offset + limit)
    return items, None


# --------------------------------------------------------------------------------- conversions
def _name(n: schemas.HumanName, use: str) -> Name:
    return Name(use=use, family=n.family, given=tuple(n.given),
                prefix=(n.prefix,) if n.prefix else (), suffix=(n.suffix,) if n.suffix else ())


def _coded(c: schemas.CodedValue | None) -> Coded | None:
    return Coded(system=c.system, code=c.code, display=c.display, text=c.text) if c else None


def _race(r: schemas.RaceEthnicity | None) -> RaceOrEthnicity | None:
    if r is None:
        return None
    return RaceOrEthnicity(omb_categories=tuple(r.omb_categories), detailed=tuple(r.detailed),
                           text=r.text)


def _address(a: schemas.Address | None) -> PostalAddress | None:
    if a is None:
        return None
    return PostalAddress(lines=tuple(a.lines), city=a.city, state=a.state,
                         postal_code=a.postal_code, country=a.country)


def _employer(e: schemas.Employer | None) -> EmployerIn | None:
    return EmployerIn(name=e.name, phone=e.phone, address=_address(e.address)) if e else None


def _telecoms(phones: list[schemas.Phone], emails: list[schemas.Email]) -> tuple[Telecom, ...]:
    """`textMessages: true` is stored as an `sms` contact point (contract_mapping.yaml, #87)."""
    return (*(Telecom(system="sms" if p.text_messages else "phone", value=p.number, use=p.use,
                      rank=i + 1) for i, p in enumerate(phones)),
            *(Telecom(system="email", value=e.address, use=e.use) for e in emails))


def _identifier(i: schemas.PatientIdentifierCreate) -> IdentifierIn:
    return IdentifierIn(system=i.system or "", value=i.value, type_code=i.type, use="official",
                        assigner_display=i.assigner, supporting_document_id=i.document_id)


def home_facility(facilities: frozenset[UUID], asked: UUID | None, *, required: bool = True
                  ) -> UUID | None:
    """The patient's home facility (D138 (1a); patients.yaml ``PatientCreate.homeFacilityId``):
    the one asked for, which must be one of the user's (404 otherwise, as for a facility that
    does not exist, API_STANDARDS §12); omitted, the user's only facility. A user with several
    facilities must name one (422), unless ``required`` is off (accepting a pre-registration,
    whose contract has no such field yet): then none is recorded. A user with no facility
    records none."""
    if asked is not None:
        if asked not in facilities:
            raise NotFound()
        return asked
    if len(facilities) == 1:
        return next(iter(facilities))
    if facilities and required:
        raise business_rule("body", "/homeFacilityId", "required")
    return None


def patient_in(body: schemas.PatientCreate, entry_source: str = "clinician",
               home_facility_id: UUID | None = None) -> PatientIn:
    """The registration for the helpers. No MR: ``create_patient`` issues it (D41, #88)."""
    names = (_name(body.name, "official"),
             *((Name(use="nickname", text=body.preferred_name),) if body.preferred_name else ()),
             *(_name(n, "old") for n in body.previous_names))
    return PatientIn(
        names=names, birth_date=body.birth_date, gender=body.gender or "unknown",
        birth_sex=body.birth_sex, gender_identity=_coded(body.gender_identity),
        sexual_orientation=_coded(body.sexual_orientation), occupation=_coded(body.occupation),
        industry=_coded(body.industry), tribal_affiliation=_coded(body.tribal_affiliation),
        race=_race(body.race), ethnicity=_race(body.ethnicity),
        preferred_language=body.preferred_language, marital_status=body.marital_status,
        telecoms=_telecoms(body.phones, body.emails),
        addresses=tuple(a for a in (_address(body.address),) if a is not None),
        identifiers=tuple(_identifier(i) for i in body.identifiers),
        employer=_employer(body.employer), entry_source=entry_source,
        home_facility_id=home_facility_id)


def _relationships(codes: list[schemas.CodedValue]) -> tuple[Coded, ...]:
    return tuple(c for c in (_coded(x) for x in codes) if c is not None)


def related_in(patient_id: UUID, body: schemas.RelatedPersonCreate) -> RelatedPersonIn:
    return RelatedPersonIn(
        patient_id=patient_id, relationships=_relationships(body.relationships),
        names=(_name(body.name, "official"),), gender=body.gender, birth_date=body.birth_date,
        telecoms=_telecoms(body.phones, body.emails),
        addresses=tuple(a for a in (_address(body.address),) if a is not None),
        employer=_employer(body.employer))


def related_changes(patch: schemas.RelatedPersonPatch) -> RelatedPersonChanges:
    """Merge patch: only the fields sent change; `null` clears; lists replace the stored list."""
    sent = patch.model_fields_set
    phones = patch.phones if "phones" in sent else None
    emails = patch.emails if "emails" in sent else None
    for required in ("name", "relationships", "active"):
        if required in sent and getattr(patch, required) is None:
            raise business_rule("body", f"/{required}", "required")
    return RelatedPersonChanges(
        names=(_name(patch.name, "official"),) if "name" in sent and patch.name else UNSET,
        relationships=_relationships(patch.relationships)
        if "relationships" in sent and patch.relationships else UNSET,
        active=patch.active if "active" in sent and patch.active is not None else UNSET,
        gender=patch.gender if "gender" in sent else UNSET,
        birth_date=patch.birth_date if "birth_date" in sent else UNSET,
        telecoms=_telecoms(phones or [], emails or [])
        if "phones" in sent or "emails" in sent else UNSET,
        addresses=tuple(a for a in (_address(patch.address),) if a is not None)
        if "address" in sent else UNSET,
        employer=_employer(patch.employer) if "employer" in sent else UNSET)


# ---------------------------------------------------------------------------------- operations
def _enough(c: schemas.SearchCriteria) -> bool:
    """API_STANDARDS §14.2: what was typed in a search box (``query``, D117), an exact
    identifier (MRN, driver's license, member ID or the full phone), or at least two of family
    name, given name and date of birth."""
    return bool((c.query and c.query.split())
                or c.mrn or c.drivers_license_number or c.member_id or c.phone
                or sum(x is not None for x in (c.family, c.given, c.birth_date)) >= 2)


def check_search_criteria(c: schemas.SearchCriteria) -> None:
    if not _enough(c):
        raise business_rule("body", "/criteria", "required")


#: Near matches shown at most (Vimal, #635 W15).
NEAR_LIMIT = 5


async def search(db: AsyncSession, repo: PatientRepository, criteria: schemas.SearchCriteria, *,
                 today: date, limit: int, offset: int
                 ) -> tuple[list[schemas.PatientSummary], bool]:
    """The patients that match, one more than ``limit`` when there is a next page, and whether
    they are near matches instead (#635 W15).

    What was typed may hold a date of birth and a full phone number (typed_search.read). A date
    alone finds nobody: it isn't enough on its own (API_STANDARDS §14.2). When nobody matches as
    typed, the first page holds the near ones, at most NEAR_LIMIT, the nearest first."""
    if not criteria.query:
        return await repo.search(db, criteria, limit=limit + 1, offset=offset), False
    typed = typed_search.read(criteria.query, today)
    if criteria.birth_date is not None:  # given apart, and typed too: both must hold
        if typed.birth_dates and criteria.birth_date not in typed.birth_dates:
            return [], False
        typed = replace(typed, birth_dates=(criteria.birth_date,))
    if criteria.phone is not None:
        if typed.phone not in (None, criteria.phone):
            return [], False
        typed = replace(typed, phone=criteria.phone)
    exact = criteria.model_copy(update={
        "query": " ".join(typed.words) or None, "phone": typed.phone,
        "birth_date": typed.birth_dates[0] if typed.birth_dates else None})
    if not _enough(exact):
        return [], False
    found = await repo.search(db, exact, limit=limit + 1, offset=offset,
                              birth_dates=typed.birth_dates)
    only_typed = not (criteria.family or criteria.given or criteria.mrn or criteria.member_id
                      or criteria.drivers_license_number)
    if found or offset or not typed.words or not only_typed:
        return found, False
    near = []
    candidates = await repo.near(db, typed.words, include_inactive=criteria.include_inactive)
    for patient_id, who in candidates.items():
        away = typed_search.slips(typed, who)
        if away is not None:
            near.append((away, who.names, str(patient_id), patient_id))
    nearest = [patient_id for *_, patient_id in sorted(near)[:min(NEAR_LIMIT, limit)]]
    return (await repo.summaries(db, nearest), True) if nearest else ([], False)


async def create_registered(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                            body: schemas.PatientCreate, *, today: date,
                            facilities: frozenset[UUID], facility_required: bool = True,
                            entry_source: str = "clinician") -> UUID:
    """The registration rules (D44, D41, the duplicate check) and the write, without the commit,
    so a caller that writes more in the same transaction (accepting a pre-registration, D96)
    commits once. Returns the new patient's ID."""
    if body.birth_date > today:
        raise business_rule("body", "/birthDate", "out-of-range")
    if body.duplicate_check == "override" and not (body.duplicate_override_reason or "").strip():
        raise business_rule("body", "/duplicateOverrideReason", "required")
    mrn_system = await repo.mrn_system(db)
    for n, identifier in enumerate(body.identifiers):
        if mrn_system and identifier.system == mrn_system:
            # An MRN only ever comes from the practice's counter (D41).
            raise business_rule("body", f"/identifiers/{n}/system", "not-allowed-value")
    home = home_facility(facilities, body.home_facility_id, required=facility_required)
    await check_provider(db, repo, body.general_practitioner_id)
    if body.duplicate_check == "default":
        new = Person(family=body.name.family, given=tuple(body.name.given),
                     birth_date=body.birth_date, phones=frozenset(p.number for p in body.phones),
                     previous_families=tuple(n.family for n in body.previous_names))
        pool = await repo.duplicate_pool(db, body.birth_date, [p.number for p in body.phones])
        matches = possible_duplicates(new, pool)
        if matches:
            raise Conflict(code="possible-duplicate",
                           detail="Matching patients exist. Review them, or resend with an "
                                  "override reason.",
                           candidateIds=[patient_id for patient_id, _ in matches])
    # Last: create_patient takes the next MRN from the practice's counter (D41), which stays
    # locked until commit.
    try:
        written = await store.create_patient(db, patient_in(body, entry_source, home))
    except InvalidInput as refused:
        if refused.field != "homeFacilityId":
            raise
        # One of the user's facilities, but closed: the helpers refuse it (D138 (1a)).
        raise business_rule("body", "/homeFacilityId", "invalid-reference") from refused
    if body.general_practitioner_id is not None:  # same transaction as the patient
        await repo.set_general_practitioner(db, written.id, body.general_practitioner_id)
    return written.id


async def register(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                   body: schemas.PatientCreate, *, today: date,
                   facilities: frozenset[UUID],
                   name_patient: Callable[[UUID], None],
                   write_consents: Callable[[UUID], Awaitable[None]] | None = None,
                   ) -> Versioned[schemas.Patient]:
    """registerPatient. ``write_consents`` writes the body's consents[] (D120) after the patient,
    in the same transaction: a refused consent registers nothing."""
    patient_id = await create_registered(db, repo, store, body, today=today,
                                         facilities=facilities)
    if body.consents:
        if write_consents is None:
            raise business_rule("body", "/consents", "not-allowed-value")
        await write_consents(patient_id)
    name_patient(patient_id)  # for the audit row, which commits with the patient (#79)
    await db.commit()
    return await repo.get_patient(db, patient_id)


async def readable_patient(db: AsyncSession, repo: PatientRepository, patient_id: UUID
                           ) -> Versioned[schemas.Patient]:
    """The patient, or 404; used before any child read or write."""
    return await repo.get_patient(db, patient_id)


def writable(patient: schemas.Patient) -> None:
    if patient.merged_into_id is not None:
        raise Conflict(code="patient-merged")


async def ensure_writable(db: AsyncSession, patient_id: UUID) -> None:
    """For another module's new record on a chart (history, medications): 404 for a patient the
    clinic can't see, 409 patient-merged for a merged one (D103: new records go to the
    surviving patient)."""
    writable((await SqlPatientRepository().get_patient(db, patient_id)).value)


async def add_identifier(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                         patient: schemas.Patient, body: schemas.PatientIdentifierCreate
                         ) -> schemas.PatientIdentifier:
    writable(patient)
    mrn_system = await repo.mrn_system(db)
    if mrn_system and body.system == mrn_system:
        raise business_rule("body", "/system", "not-allowed-value")
    try:
        written = await store.add_patient_identifier(db, patient.id, _identifier(body))
    except ResourceNotFound as gone:
        raise NotFound() from gone
    except InvalidInput as refused:  # the helpers' own MRN-system check (D41)
        raise business_rule("body", "/system", "not-allowed-value") from refused
    await db.commit()
    found = await repo.list_identifiers(db, patient.id, limit=100, offset=0)
    return next(i for i in found if i.id == written.child_id)


async def add_related(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                      patient: schemas.Patient, body: schemas.RelatedPersonCreate
                      ) -> Versioned[schemas.RelatedPerson]:
    writable(patient)
    written = await store.create_related_person(db, related_in(patient.id, body))
    await db.commit()
    return await repo.get_related(db, patient.id, written.id)


async def update_related(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                         patient: schemas.Patient, related_person_id: UUID,
                         patch: schemas.RelatedPersonPatch, if_match: str | None
                         ) -> Versioned[schemas.RelatedPerson]:
    version = if_match_version(if_match)
    writable(patient)
    await repo.get_related(db, patient.id, related_person_id)  # 404 if not this patient's
    changes = related_changes(patch)
    try:
        written: Written = await store.update_related_person(db, related_person_id, changes,
                                                             if_version=version)
    except StaleVersion as changed:
        raise stale(changed) from changed
    except ResourceNotFound as gone:
        raise NotFound() from gone
    await db.commit()
    return await repo.get_related(db, patient.id, written.id)


# ------------------------------------------------------------------------- PATCH, restrict, batch
def _patch_names(current: schemas.Patient, patch: schemas.PatientPatch) -> tuple[Name, ...]:
    """Names are one list in the store: rebuild it whole from the current names and the patch."""
    sent = patch.model_fields_set
    official = patch.name if "name" in sent and patch.name else current.name
    preferred = patch.preferred_name if "preferred_name" in sent else current.preferred_name
    previous = (patch.previous_names or []) if "previous_names" in sent else current.previous_names
    return (_name(official, "official"),
            *((Name(use="nickname", text=preferred),) if preferred else ()),
            *(_name(n, "old") for n in previous))


def patient_changes(current: schemas.Patient, patch: schemas.PatientPatch) -> PatientChanges:
    """Merge patch → store changes: only what was sent; `null` clears; lists replace."""
    sent = patch.model_fields_set
    for required in ("name", "birth_date"):
        if required in sent and getattr(patch, required) is None:
            raise business_rule("body", f"/{to_pointer(required)}", "required")
    contacts_sent = "phones" in sent or "emails" in sent
    phones = (patch.phones or []) if "phones" in sent else current.phones
    emails = (patch.emails or []) if "emails" in sent else current.emails

    def coded(field: str) -> Coded | None:
        value: schemas.CodedValue | None = getattr(patch, field)
        return _coded(value)

    def given(field: str) -> bool:
        return field in sent

    return PatientChanges(
        names=_patch_names(current, patch)
        if given("name") or given("preferred_name") or given("previous_names") else UNSET,
        birth_date=patch.birth_date if given("birth_date") and patch.birth_date else UNSET,
        gender=(patch.gender or "unknown") if given("gender") else UNSET,
        birth_sex=patch.birth_sex if given("birth_sex") else UNSET,
        gender_identity=coded("gender_identity") if given("gender_identity") else UNSET,
        sexual_orientation=coded("sexual_orientation") if given("sexual_orientation") else UNSET,
        occupation=coded("occupation") if given("occupation") else UNSET,
        industry=coded("industry") if given("industry") else UNSET,
        tribal_affiliation=coded("tribal_affiliation") if given("tribal_affiliation") else UNSET,
        race=_race(patch.race) if given("race") else UNSET,
        ethnicity=_race(patch.ethnicity) if given("ethnicity") else UNSET,
        preferred_language=patch.preferred_language if given("preferred_language") else UNSET,
        marital_status=(patch.marital_status or None) if given("marital_status") else UNSET,
        telecoms=_telecoms(phones, emails) if contacts_sent else UNSET,
        addresses=tuple(a for a in (_address(patch.address),) if a is not None)
        if given("address") else UNSET,
        employer=_employer(patch.employer) if given("employer") else UNSET)


def to_pointer(field: str) -> str:
    head, *rest = field.split("_")
    return head + "".join(part.title() for part in rest)


async def update_patient(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                         current: schemas.Patient, patch: schemas.PatientPatch,
                         if_match: str | None) -> Versioned[schemas.Patient]:
    version = if_match_version(if_match)
    writable(current)
    changes = patient_changes(current, patch)
    provider_sent = "general_practitioner_id" in patch.model_fields_set
    if provider_sent:
        await check_provider(db, repo, patch.general_practitioner_id)
    try:
        await store.update_patient(db, current.id, changes, if_version=version)
    except StaleVersion as changed:
        raise stale(changed) from changed
    except ResourceNotFound as gone:
        raise NotFound() from gone
    if provider_sent:  # after the version check, in the same transaction
        await repo.set_general_practitioner(db, current.id, patch.general_practitioner_id)
    await db.commit()
    return await repo.get_patient(db, current.id)


async def set_preferred_pharmacy(db: AsyncSession, repo: PatientRepository, store: FhirStore,
                                 patient: schemas.Patient, body: schemas.PreferredPharmacySet,
                                 if_match: str | None) -> Versioned[schemas.PreferredPharmacy]:
    """D50: the default ``patient_pharmacy`` row and the patient's version change in one
    transaction (the helper does both). 404 for a pharmacy not in the directory, 422 for an
    inactive one; the same pharmacy again is a no-op that keeps the version."""
    version = if_match_version(if_match)
    writable(patient)
    try:
        written = await store.set_preferred_pharmacy(db, patient.id, body.pharmacy_id,
                                                     if_version=version)
    except StaleVersion as changed:
        raise stale(changed) from changed
    except ResourceNotFound as gone:
        raise NotFound() from gone
    except InvalidInput as refused:
        raise business_rule("body", "/pharmacyId", "invalid-reference") from refused
    await db.commit()
    chosen = await repo.preferred_pharmacy(db, patient.id)
    if chosen is None:  # the helper just set it; only a concurrent change could clear it
        raise NotFound()
    return Versioned(chosen, written.version)


async def summaries(db: AsyncSession, repo: PatientRepository, patient_ids: list[UUID]
                    ) -> list[schemas.PatientSummary]:
    """D54: one minimum-necessary summary per ID found, in request order. Missing IDs, and
    another clinic's (row-level security), are left out, never reported (API_STANDARDS §12)."""
    found: list[schemas.PatientSummary] = []
    for patient_id in dict.fromkeys(patient_ids):
        try:
            p = (await repo.get_patient(db, patient_id)).value
        except NotFound:
            continue
        found.append(schemas.PatientSummary(
            id=p.id, name=p.name, birth_date=p.birth_date, gender=p.gender, mrn=p.mrn,
            phone_last4=p.phones[0].number[-4:] if p.phones else None,
            restricted=p.restricted, active=p.active))
    return found


Category = Literal["sensitive", "vip"]
SECURITY_LABELS: dict[Category, str] = {"sensitive": "R", "vip": "V"}


async def set_restriction(db: AsyncSession, store: FhirStore, patient: schemas.Patient,
                          category: Category | None) -> schemas.PatientRestriction:
    """Restrict (R sensitive, V VIP) or lift (`None`); repeating either is harmless."""
    writable(patient)
    labels = frozenset({SECURITY_LABELS[category]}) if category else frozenset[str]()
    try:
        written = await store.set_patient_security(db, patient.id, labels)
    except ResourceNotFound as gone:
        raise NotFound() from gone
    await db.commit()
    return schemas.PatientRestriction(
        patient_id=patient.id, restricted=category is not None, category=category,
        changed_at=written.last_updated)
