"""The starter layer: two synthetic practices for core's dev users (CLINIC_A, CLINIC_B).

The NPIs are valid in format but not registered: each was checked against the public NPPES
registry (no result) before it was used. The LOINC codes of the note templates were checked
against the National Library of Medicine's LOINC tables.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import date, time
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

import app.db.session  # noqa: F401  (fills child rows' tenant_id)
from app.core.config import Settings
from app.core.deps import CLINIC_A, CLINIC_B, DEV_USERS, FACILITY_A, FACILITY_B
from app.db.models import MAPPERS, systems

M = MAPPERS


def sid(kind: int, n: int) -> uuid.UUID:
    """A fixed, UUIDv4-shaped ID for seed row ``n`` of kind ``kind`` (D29: v4 everywhere)."""
    return uuid.UUID(f"5eed{kind:04x}-0000-4000-8000-{n:012x}")


# Kinds of fixed ID.
ORG, SITE, ROOM, FACILITY, PRACTITIONER, ROLE, SCHEDULE, RULE, VISIT, PAYER, PRACTICE_PAYER, \
    TEMPLATE, SECTION, COUNTER, USER, NAME, IDENT, ROLE_LOCATION, ACTOR, ADDRESS, \
    USER_ROLE = range(1, 22)

#: The MRN system of the starter practice (D41): the placeholder domain until onboarding's real
#: one is decided (Q3), in #96's shape. It freezes at the first MRN, so a database seeded with it
#: keeps it.
MRN_SYSTEM = "https://company-domain.invalid/sid/mrn/RFM"
#: The seeded people's email domain (D146, Anand 31 Dec): no "example" and no "test" on a chart.
#: A sign-in name only: it has no mail server and is on no email allowlist, dep's included
#: (Thulasi's confirmation on #85, 2 Jan; Vimal's go). The patient realm's accounts carry the same
#: email (``PATIENT_EMAIL_DOMAIN`` in infra/keycloak/reset-demo-users.sh; a test keeps the two
#: alike).
EMAIL_DOMAIN = "patients.shri-ai.org"
#: The environments the seed may run in; anything else, unset included, is refused.
ALLOWED_ENVIRONMENTS = frozenset({"development", "test"})
#: Staging only with this set to exactly "1": the synthetic-only test server (#187), where
#: every record is synthetic (D12). Production is refused whatever it says.
ALLOW_STAGING_SETTING = "SEED_ALLOW_STAGING"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")
EFFECTIVE_FROM = date(2026, 10, 1)


@dataclass(frozen=True)
class Practice:
    tenant_id: uuid.UUID
    slug: str
    name: str
    timezone: str
    mrn_prefix: str
    mrn_system: str
    #: (fixed facility ID or None, code, name, IANA time zone, (street, city, state, ZIP))
    facilities: tuple[tuple[uuid.UUID | None, str, str, str, tuple[str, str, str, str]], ...]


PRACTICES = (
    # The demo clinic is in San Jose, California (team decision, 13 Nov): IANA zone names
    # only, never a fixed offset. The street number is invented, on a real San Jose street.
    Practice(CLINIC_A, "riverbend", "Riverbend Family Medicine",
             "America/Los_Angeles", "RFM", MRN_SYSTEM,
             ((FACILITY_A, "MAIN", "Riverbend main office", "America/Los_Angeles",
               ("1200 The Alameda", "San Jose", "CA", "95126")),
              (None, "NORTH", "Riverbend north office", "America/New_York",
               ("200 Brenwick Avenue", "Columbus", "OH", "43004")))),
    Practice(CLINIC_B, "northgate", "Northgate Clinic", "America/Denver",
             "NGC", "https://company-domain.invalid/sid/mrn/NGC",
             ((FACILITY_B, "MAIN", "Northgate office", "America/Denver",
               ("300 Brenwick Avenue", "Denver", "CO", "80202")),)),
)

#: (dev user who is this provider, family, given, prefix, suffix, NPI not in NPPES). Realistic
#: invented names (D112 as amended: what demos show has realistic invented names); the NPIs are
#: outside NPPES, so a provider can never be taken for a real clinician's record.
PROVIDERS = (
    ("md", "Greene", "Thomas", "Dr.", "MD", "1999999901"),
    ("app", "Okafor", "Grace", None, "NP", "1999999919"),
    # The demo doctor's (app.db.seed.demo): no dev user, since a practitioner has one user.
    # Named as the demo.doctor Keycloak account is (#152, D112): Dr. Rachel Bennett, MD.
    ("demo", "Bennett", "Rachel", "Dr.", "MD", "1999999927"),
    # demo.app's own practitioner (Vimal, #85 7312486435; Anand's choice on #513, 7377526674):
    # the dev user "app" is already Grace Okafor's user, and a practitioner has one user.
    ("demo-app", "Sullivan", "Maya", None, "NP", "1999999935"),
)

#: (code, name, minutes, new patient, telehealth, note template code)
VISIT_TYPES = (
    ("NEW", "New patient visit", 40, True, False, "NEW-VISIT"),
    ("FU", "Follow-up visit", 20, False, False, "FOLLOW-UP"),
    ("ANNUAL", "Annual physical", 40, False, False, "ANNUAL"),
    ("TELE-FU", "Telehealth follow-up", 20, False, True, "FOLLOW-UP"),
)

_NEW_VISIT_SECTIONS = (
    ("10154-3", "Chief complaint", True), ("10164-2", "History of present illness", True),
    ("11348-0", "Past medical history", False), ("10157-6", "Family history", False),
    ("29762-2", "Social history", False), ("10187-3", "Review of systems", False),
    ("29545-1", "Physical exam", True), ("51847-2", "Assessment and plan", True),
    ("69730-0", "Patient instructions", False),
)
#: The H&P's medication and allergy sections (W14's smart H&P fills them from the chart; Vimal on
#: #85 7943630682, Anand's yes): in NEW-VISIT and ANNUAL, not required, right after Past medical
#: history. Their seed IDs are n = template * 100 + 50 + k, after every position a template uses,
#: so no earlier section's ID moves.
HP_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("10160-0", "Medications", False), ("48765-2", "Allergies", False))
HP_AFTER = "11348-0"                           # Past medical history
HP_TEMPLATES = ("NEW-VISIT", "ANNUAL")
#: (code, name, note type LOINC, sections as (section LOINC, title, required))
NOTE_TEMPLATES: tuple[tuple[str, str, str, tuple[tuple[str, str, bool], ...]], ...] = (
    ("NEW-VISIT", "New patient visit", "34117-2", _NEW_VISIT_SECTIONS),
    ("FOLLOW-UP", "Follow-up visit", "11506-3", (
        ("10154-3", "Chief complaint", True), ("10164-2", "Interval history", True),
        ("29545-1", "Physical exam", True), ("51847-2", "Assessment and plan", True),
        ("69730-0", "Patient instructions", False))),
    ("ANNUAL", "Annual physical", "34117-2", _NEW_VISIT_SECTIONS + (
        ("11369-6", "Preventive care: immunizations", False),)),
    # A SOAP progress note for any visit; picked by the clinician, no visit type's default.
    ("SOAP", "SOAP progress note", "11506-3", (
        ("61150-9", "Subjective", True), ("61149-1", "Objective", True),
        ("51848-0", "Assessment", True), ("18776-5", "Plan", True),
        ("69730-0", "Patient instructions", False))),
    # The radiology report a clinician dictates (#635 W13, Vimal on #85 7733580614): a note of
    # type diagnostic imaging study. Last, so the earlier templates keep their seed IDs.
    ("RADIOLOGY", "Radiology report", "18748-4", (
        ("55111-9", "Exam", True), ("18785-6", "Reason for study", False),
        ("18834-2", "Comparison", False), ("18782-3", "Findings", True),
        ("19005-8", "Impression", True))),
    # A procedure note (#635 W9, Minalini's question on #85 7941112993; Anand's yes): the C-CDA
    # procedure note's sections, each required. Its structured details (ASA class, sedation,
    # medicines given, the consent) are the note's `procedureDetails`, not sections. After
    # RADIOLOGY, so every earlier template keeps its seed IDs.
    ("PROCEDURE", "Procedure note", "28570-0", (
        ("59768-2", "Indication", True), ("29554-3", "Procedure", True),
        ("59776-5", "Findings", True), ("55109-3", "Complications", True),
        ("18776-5", "Plan", True))),
)

PAYER_ID = sid(PAYER, 1)


def _set_clinic(db: Session, tenant_id: uuid.UUID | None) -> None:
    """The clinic for row-level security, and for the hook that fills child rows' tenant_id."""
    db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
               {"t": str(tenant_id) if tenant_id else ""})
    if tenant_id is None:
        db.info.pop("tenant_id", None)
    else:
        db.info["tenant_id"] = tenant_id


def _ensure(db: Session, model: str, row_id: uuid.UUID, **values: Any) -> Any:
    """Inserts the row unless one with this ID exists; returns the row either way."""
    cls = M[model]
    row = db.get(cls, row_id)
    if row is None:
        row = cls(id=row_id, **values)
        db.add(row)
        db.flush()
    return row


def _practice(db: Session, p: Practice, number: int) -> dict[str, Any]:
    _set_clinic(db, p.tenant_id)
    _ensure(db, "tenant", p.tenant_id, slug=p.slug, name=p.name, timezone=p.timezone)
    org = _ensure(db, "organization", sid(ORG, number), tenant_id=p.tenant_id, name=p.name,
                  type_system=systems.ORGANIZATION_TYPE, type_code="prov")
    # As onboarding creates it, so registration never meets a practice without one (#74).
    _ensure(db, "mrn_counter", sid(COUNTER, number), tenant_id=p.tenant_id,
            prefix=p.mrn_prefix, system=p.mrn_system)
    sites = []
    for i, (fixed, code, name, tz, (street, city, state, zip_code)) in enumerate(
            p.facilities, start=1):
        n = number * 10 + i
        site = _ensure(db, "location", sid(SITE, n), tenant_id=p.tenant_id, name=name,
                       physical_type_system=systems.LOCATION_PHYSICAL_TYPE,
                       physical_type_code="si", managing_organization_id=org.id,
                       address=[M["address"](id=sid(ADDRESS, n), line=[street], city=city,
                                            state=state, postal_code=zip_code, country="US",
                                            use="work")])
        _ensure(db, "location", sid(ROOM, n), tenant_id=p.tenant_id, name=f"{name}, exam 1",
                physical_type_system=systems.LOCATION_PHYSICAL_TYPE, physical_type_code="ro",
                part_of_location_id=site.id)
        fac = _ensure(db, "facility", fixed or sid(FACILITY, n), tenant_id=p.tenant_id,
                      location_id=site.id, code=code, name=name, timezone=tz)
        sites.append((site, fac))
    return {"org": org, "sites": sites}


def _dev_users(db: Session, providers: dict[str, uuid.UUID]) -> None:
    """An app_user per core dev user, with the same ID, so writes made with X-Dev-User have an
    author (Provenance, created_by), and a user_role per role and facility the dev user has in
    core, against the platform roles (migration 0017), as staff sign-in reads them."""
    roles: dict[str, uuid.UUID] = {r.code: r.id for r in db.execute(text(
        "SELECT code, id FROM admin.role WHERE tenant_id IS NULL AND is_system"))}
    n = 0
    for name, user in DEV_USERS.items():
        _set_clinic(db, user.organization_id)
        _ensure(db, "app_user", user.id, tenant_id=user.organization_id,
                keycloak_subject=f"dev:{name}", username=f"dev.{name}",
                display_name=user.display_name, practitioner_id=providers.get(name))
        for code in sorted(user.roles):
            for facility in sorted(user.facility_ids):
                n += 1
                _ensure(db, "user_role", sid(USER_ROLE, n), tenant_id=user.organization_id,
                        user_id=user.id, role_id=roles[code], facility_id=facility)


def _providers(db: Session, practice: dict[str, Any]) -> dict[str, uuid.UUID]:
    out = {}
    for i, (user, family, given, prefix, suffix, npi) in enumerate(PROVIDERS, start=1):
        pr = db.get(M["practitioner"], sid(PRACTITIONER, i))
        if pr is None:
            pr = M["practitioner"](id=sid(PRACTITIONER, i), tenant_id=CLINIC_A)
            pr.identifier = [M["identifier"](id=sid(IDENT, i), system=systems.NPI, value=npi,
                                             use="official")]
            pr.name = [M["human_name"](id=sid(NAME, i), family=family, given=[given],
                                       prefix=[prefix] if prefix else [],
                                       suffix=[suffix] if suffix else [], use="official")]
            db.add(pr)
            db.flush()
        # One PractitionerRole per provider and facility, as practice setup maps it.
        for j, (site, _) in enumerate(practice["sites"], start=1):
            n = i * 10 + j
            if db.get(M["practitioner_role"], sid(ROLE, n)) is None:
                role = M["practitioner_role"](id=sid(ROLE, n), tenant_id=CLINIC_A,
                                              practitioner_id=pr.id,
                                              organization_id=practice["org"].id)
                role.location = [M["practitioner_role_location"](id=sid(ROLE_LOCATION, n),
                                                                 location_id=site.id)]
                db.add(role)
                db.flush()
        out[user] = pr.id
    return out


def _templates_and_visit_types(db: Session) -> dict[str, uuid.UUID]:
    templates = {}
    for i, (code, name, loinc, sections) in enumerate(NOTE_TEMPLATES, start=1):
        tpl = _ensure(db, "note_template", sid(TEMPLATE, i), tenant_id=CLINIC_A, code=code,
                      name=name, note_type_loinc=loinc)
        _sections(db, tpl.id, template_sections(i, code, sections))
        templates[code] = tpl.id
    visits = {}
    for i, (code, name, minutes, new, tele, template) in enumerate(VISIT_TYPES, start=1):
        visits[code] = _ensure(db, "appointment_type", sid(VISIT, i), tenant_id=CLINIC_A,
                               code=code, name=name, default_duration_minutes=minutes,
                               is_new_patient=new, is_telehealth=tele,
                               default_note_template_id=templates[template]).id
    return visits


def template_sections(i: int, code: str, sections: tuple[tuple[str, str, bool], ...]
                      ) -> list[tuple[uuid.UUID, tuple[str, str, bool]]]:
    """A template's sections in their order, each with its fixed seed ID: the template's own at
    n = i * 100 + their place in NOTE_TEMPLATES, the H&P's after Past medical history."""
    placed = [(sid(SECTION, i * 100 + seq), s) for seq, s in enumerate(sections, start=1)]
    if code in HP_TEMPLATES:
        at = next(k for k, (_, s) in enumerate(placed) if s[0] == HP_AFTER) + 1
        placed[at:at] = [(sid(SECTION, i * 100 + 50 + k), s)
                         for k, s in enumerate(HP_SECTIONS, start=1)]
    return placed


def _sections(db: Session, template_id: uuid.UUID,
              placed: list[tuple[uuid.UUID, tuple[str, str, bool]]]) -> None:
    """Each section at its place. A database seeded before a section was added gets it there:
    the sections after it move down first, in two steps, since a template's order is unique."""
    want = {row_id: seq for seq, (row_id, _) in enumerate(placed, start=1)}
    cls = M["note_template_section"]
    moving = [r for r in db.execute(select(cls).where(cls.template_id == template_id)).scalars()
              if r.id in want and r.sequence != want[r.id]]
    for r in moving:
        r.sequence += 1000
    db.flush()
    for r in moving:
        r.sequence = want[r.id]
    db.flush()
    for seq, (row_id, (section, title, required)) in enumerate(placed, start=1):
        _ensure(db, "note_template_section", row_id, tenant_id=CLINIC_A, template_id=template_id,
                sequence=seq, section_code=section, title=title, is_required=required)


def _schedules(db: Session, practice: dict[str, Any], visits: dict[str, uuid.UUID]) -> None:
    """One schedule per provider and facility, Monday to Friday, 9:00 to 17:00, every visit type,
    on a 20-minute grid that every visit length fits."""
    for i in range(1, len(PROVIDERS) + 1):
        for j, (site, fac) in enumerate(practice["sites"], start=1):
            n = i * 10 + j
            sch = db.get(M["schedule"], sid(SCHEDULE, n))
            if sch is None:
                sch = M["schedule"](id=sid(SCHEDULE, n), tenant_id=CLINIC_A, ext_facility_id=fac.id)
                sch.actor = [M["schedule_actor"](id=sid(ACTOR, n),
                                                 practitioner_role_id=sid(ROLE, n))]
                db.add(sch)
                db.flush()
            for d, day in enumerate(WEEKDAYS, start=1):
                rule = _ensure(db, "schedule_availability_rule", sid(RULE, n * 10 + d),
                               tenant_id=CLINIC_A, schedule_id=sch.id, day_of_week=day,
                               start_time=time(9), end_time=time(17), slot_minutes=20,
                               location_id=site.id, effective_from=EFFECTIVE_FROM)
                link = M["availability_rule_appointment_type"]
                have = set(db.execute(select(link.appointment_type_id)
                                      .where(link.rule_id == rule.id)).scalars())
                db.add_all(link(tenant_id=CLINIC_A, rule_id=rule.id, appointment_type_id=v)
                           for v in visits.values() if v not in have)
    db.flush()


def require_dev_environment() -> None:
    """Every way into the seed calls this first: core's ENVIRONMENT setting (unset is
    production) must be development or test, or staging with SEED_ALLOW_STAGING=1."""
    environment = Settings().environment
    if environment in ALLOWED_ENVIRONMENTS:
        return
    if environment == "staging" and os.environ.get(ALLOW_STAGING_SETTING) == "1":
        return
    raise RuntimeError(f"refusing to seed synthetic data with ENVIRONMENT={environment}")


def load_starter(db: Session) -> None:
    """Loads the starter layer in the session's transaction; the caller commits."""
    require_dev_environment()
    # The rule functions name tables without a schema, as the API role's search_path finds
    # them. shri_migrator has the same setting (sql/00_extensions.sql), but a role's settings
    # apply only at login, and the tests switch to it with SET ROLE. For this transaction only.
    db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
    _set_clinic(db, None)
    _ensure(db, "payer", PAYER_ID, name="Calvara Health Plan", payer_type="commercial")
    practice_a = _practice(db, PRACTICES[0], 1)
    _practice(db, PRACTICES[1], 2)
    _set_clinic(db, CLINIC_A)
    _ensure(db, "practice_payer", sid(PRACTICE_PAYER, 1), tenant_id=CLINIC_A, payer_id=PAYER_ID)
    providers = _providers(db, practice_a)
    visits = _templates_and_visit_types(db)
    _schedules(db, practice_a, visits)
    _dev_users(db, providers)
