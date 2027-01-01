"""Permission catalogue and role-to-permission matrix.

Source: contracts/docs/SECURITY_MODEL.md §4.2 (catalogue) and §4.3 (draft matrix), agreed in
issue #3 (T12–T14) with the additions from T13/T34. The matrix is a DRAFT: clinical rows
still need the clinical advisors' review. When the contract's x-permission values are
final, CATALOGUE is checked against them in CI.

Matrix rows the draft does not cover are filled in here and marked "gap" below; they need
Vimal's and the advisors' confirmation.
"""

import re
from collections.abc import Iterable

PERMISSION_FORMAT = re.compile(r"^[a-z][a-z-]*:[a-z][a-z-]*$")

# Special x-permission values (SECURITY_MODEL §1). Only "authenticated" goes through require();
# "public" endpoints have no dependency and "partner-signed" is checked by the hook verifier.
AUTHENTICATED = "authenticated"
SPECIAL_VALUES = frozenset({"public", AUTHENTICATED, "partner-signed"})


def _expand(*groups: str) -> frozenset[str]:
    """"notes:read|create" -> {"notes:read", "notes:create"}."""
    result: set[str] = set()
    for group in groups:
        resource, actions = group.split(":", 1)
        result.update(f"{resource}:{action}" for action in actions.split("|"))
    return frozenset(result)


CATALOGUE: frozenset[str] = _expand(
    # Platform (Thulasi)
    "users:read|create|update", "roles:read", "user-roles:update", "audit-events:read",
    "chart-access-reports:read", "patients:break-glass", "integration-messages:read|replay",
    "password-resets:read|approve",  # demo-only password help (D123): ADM
    # Patients (Vimal)
    "patients:search|read|create|update|restrict",
    "patients:history-search",  # D125: search by history; MD, APP, RN and MA only
    "coverages:read|create|update|entered-in-error",  # entered-in-error: D45 (T40)
    "consents:read|create", "timeline:read", "duplicates:read|merge|dismiss",  # dismiss: D46
    "patient-merges:read|undo",  # read: D51 (T41)
    "pre-registrations:read|accept|reject",  # the front desk's queue (D96, T47)
    # Portal accounts (T45, D92, D124): read and invitations are Vimal's operations, the factor
    # reset, disable and enable core's (ADR-0013 §2).
    "portal-accounts:read|reset-factors|disable|enable", "portal-invitations:create|revoke",
    # Scheduling, eligibility (Vimal)
    "slots:read", "status-board:read",
    "appointments:read|create|update|cancel|check-in|undo-check-in|reschedule|status",  # D55, D61
    "appointments:check-out", "follow-ups:decline",  # check-out at the desk (D98, T50)
    "follow-ups:book",  # the clinician books their own visit's revisit (D136, #639)
    "scheduling-reference:read",  # booking reference lists (D49, T41)
    "eligibility-checks:read|create",
    # Encounters and notes (Vimal)
    "encounters:read|create|update|close|entered-in-error", "vitals:read|create|entered-in-error",
    # The stroke flowsheet (W8, #670): entering is vitals:create, reading vitals:read.
    "flowsheets:verify", "flowsheet-warnings:acknowledge",
    "diagnoses:create|remove|entered-in-error", "codes:read",
    "notes:read|create|update|sign|cosign|entered-in-error", "note-addenda:create",
    "favorites:read|update", "after-visit-summaries:create|read",  # read: T50
    "cosign-rules:read|create|update",
    # History (Vimal)
    "problems:read|create|update|entered-in-error", "allergies:read|create|update|entered-in-error",
    "family-history:read|create|entered-in-error", "social-history:read|create|entered-in-error",
    "surgical-history:read|create|entered-in-error",
    # AI (Vimal)
    "encounter-audio:create", "transcriptions:read|create", "note-drafts:create",
    "chart-summaries:read|create", "ai-suggestions:decision", "ai-settings:read|update",
    "chart-questions:create",  # the AI bubble (#306-308); the front desk gets scheduling only
    "imaging-analyses:read|create",  # stroke CT analyses, research use only (D133, #647)
    # Imaging studies (Vimal; D132): view in the DICOM viewer, import into a chart, and mark one
    # imported by mistake entered-in-error (no DELETE, D14).
    "imaging-studies:read|import|entered-in-error",
    # Medications (Thulasi)
    "medications:read|create|discontinue", "medication-reconciliations:create",
    "prescriptions:read|create|update|safety-check|sign-and-send|cancel|change|entered-in-error",
    "alerts:override", "refill-requests:read|respond", "pharmacies:read",
    "medication-history:fetch",
    # Therapy plans (Thulasi; #635 W10): a plan never orders or sends a medicine; prescribing
    # keeps its own permissions and safety alerts (D97, D99).
    "therapy-plans:read|create|update|change-status|entered-in-error",
    # Orders and results (Thulasi)
    "lab-compendium:read",
    "orders:read|create|medical-necessity-check|sign-and-send|cancel|entered-in-error",
    "results:read|acknowledge", "unmatched-results:read|match|reject", "in-office-results:create",
    "order-sets:read",  # order sets, reference data (D135, #640)
    "nurse-communications:read|create|complete",  # nurse communication orders (D135, #640)
    # Video visits (Thulasi; D134, #635 W1): start and end (MD, APP), join a room (MD, APP, RN, MA)
    "video-visits:start|join",
    # Files, setup, billing, documents (Anand)
    "files:create|read", "practice-setup:read|create|update", "onboarding:import",
    # T38: the payer directory (GET /payers, #230–231), read-only, for the roles that add insurance
    # or run eligibility checks: FD, BIL, ADM (SECURITY_MODEL §4.3). Practice payers stay under
    # practice-setup:*.
    "payers:read",
    "lab-providers:read",  # lab providers, read-only (D48, T40)
    "consent-requirements:read",  # D59 (T41); writing them stays under practice-setup:*
    "provider-schedules:create|update",  # schedule blocks, split from practice-setup:* (D66, T41)
    # Note templates (D73, A46, T42): clinicians read the practice's templates to start a note and
    # keep personal ones; practice templates are still written under practice-setup:*.
    "note-templates:read|create-personal",
    "superbills:read|update", "claims:read|create|scrub|submit|status-check|correct|void",
    "payments:create|card-session", "remittances:read|post", "billing-reports:read",
    "documents:read|create|update", "faxes:create", "fax-inbox:read|file", "ccda:import|export",
    "inbox:read|update|complete", "messages:create", "exports:read|create",
    # The assistant bubble's to-do notes on the server (D128, #508): the same roles as inbox:*.
    "todo-notes:read|create|update",
    # Communications and dashboard (Minalini)
    "message-templates:read|create|update", "communication-preferences:read|update",
    "communications:read", "operations-dashboard:read",
)

# Reusable groups from the matrix rows.
_PATIENT_LOOKUP = _expand("patients:search|read")
# D125: patient search by history, the clinical roles only (and core's per-role switch,
# role_features.py, with 30 searches an hour).
_HISTORY_SEARCH = _expand("patients:history-search")
_SCHEDULE_READ = _expand("slots:read", "appointments:read", "status-board:read")
# FD, MA, RN, MD, APP, BIL, ADM (D49, amended 13 Nov)
_BOOKING_REFERENCE = _expand("scheduling-reference:read")
# D55, D61, D66: front desk and practice admin run the schedule; clinicians are read-only (D67).
_SCHEDULE_DESK = _expand(
    "appointments:create|update|cancel|check-in|undo-check-in|reschedule",
    "provider-schedules:create|update", "consent-requirements:read",
    # Check-out (D98, T50): ends the visit, declines a follow-up the patient won't book (the
    # clinician withdraws instead, D67) and prints the latest after-visit summary.
    "appointments:check-out", "follow-ups:decline", "after-visit-summaries:read",
)
# Printing the latest after-visit summary without creating one (T50): the desk and clinicians.
_AVS_READ = _expand("after-visit-summaries:read")
_CHART_READ = _expand(
    "timeline:read", "encounters:read", "notes:read", "vitals:read", "problems:read",
    "allergies:read", "family-history:read", "social-history:read", "surgical-history:read",
)
_CLINICAL_ENTERED_IN_ERROR = _expand(
    "vitals:entered-in-error", "diagnoses:entered-in-error", "notes:entered-in-error",
    "problems:entered-in-error", "allergies:entered-in-error", "family-history:entered-in-error",
    "social-history:entered-in-error", "surgical-history:entered-in-error",
)
_MED_READ = _expand("medications:read", "prescriptions:read", "refill-requests:read",
                    "pharmacies:read")
# gap: the draft matrix has no rows for these; they follow the prescription-draft row.
_MED_RECORD = _expand("medication-reconciliations:create", "medications:create",
                      "medication-history:fetch")
# Prescriptions are MD and APP only in the MVP (D110, pending the clinical advisors, Q21).
_RX_DRAFT = _expand("prescriptions:create|update|safety-check|entered-in-error") | _MED_RECORD
_RX_PRESCRIBE = _expand("prescriptions:sign-and-send|cancel|change", "alerts:override",
                        "refill-requests:respond", "medications:discontinue")
# gap: orders:read, results:read, lab-compendium:read, medical-necessity-check and draft
# entered-in-error are not in the draft matrix; they follow the order-create row.
_ORDER_READ = _expand("orders:read", "results:read", "lab-compendium:read", "lab-providers:read")
_ORDER_DRAFT = _ORDER_READ | _expand(
    "orders:create|medical-necessity-check|entered-in-error", "in-office-results:create",
    "order-sets:read",  # applying a set makes draft orders (D135)
)
_ORDER_SIGN = _expand("orders:sign-and-send|cancel", "results:acknowledge")
_UNMATCHED = _expand("unmatched-results:read|match|reject")
# D135: the nurse and MA queue reads and completes nurse communication orders; only MD and APP
# write them (nurse-communications:create, in _MD).
_NURSE_COMMS = _expand("nurse-communications:read|complete")
_DOCUMENTS = _expand("documents:read|create|update", "fax-inbox:read|file", "faxes:create")
_INBOX = _expand("inbox:read|update|complete", "messages:create", "todo-notes:read|create|update")
_COMMS = _expand("communication-preferences:read|update", "communications:read")
_FILES = _expand("files:create|read")  # gap: not in the draft matrix
# D132: MD, APP, RN and MA view imaging studies; FD, MA, RN, MD and APP import them (through
# quarantine and the file scanner); MD and APP mark one entered-in-error.
_IMAGING_READ = _expand("imaging-studies:read")
_IMAGING_IMPORT = _expand("imaging-studies:import")
# D134 (#635 W1): MD and APP start and end a video visit; MD, APP, RN and MA join one.
_VIDEO_START = _expand("video-visits:start")
_VIDEO_JOIN = _expand("video-visits:join")
_CLINICIAN_WRITE = _expand(
    "encounters:create|update|close", "diagnoses:create|remove", "notes:create|update|sign",
    "note-addenda:create", "after-visit-summaries:create", "problems:create|update",
    "family-history:create", "social-history:create", "surgical-history:create",
)
_AI_CLINICAL = _expand("encounter-audio:create", "transcriptions:read|create",
                       "note-drafts:create", "chart-summaries:read|create",
                       "ai-suggestions:decision", "chart-questions:create")
# encounters:update: MA and RN record the encounter's reasons at rooming (T52, Minalini on #114);
# the encounters service lets them change `reasons` only, anything else is 403.
_ROOMING = _expand("vitals:create", "allergies:create|update", "appointments:status",
                   "encounters:update")

# #635 W10: MA, RN, MD and APP read therapy plans; MD and APP write them and change their status.
_THERAPY_READ = _expand("therapy-plans:read")
_THERAPY_WRITE = _expand("therapy-plans:create|update|change-status|entered-in-error")

# W8 (#670): an MA's flowsheet entry is pending until an RN, MD or APP verifies it; only MD and
# APP acknowledge a deterioration warning.
_FLOWSHEET_VERIFY = _expand("flowsheets:verify")
_FLOWSHEET_WARNINGS = _expand("flowsheet-warnings:acknowledge")
_MD = frozenset().union(
    _PATIENT_LOOKUP, _HISTORY_SEARCH, _SCHEDULE_READ, _BOOKING_REFERENCE, _CHART_READ,
    _CLINICIAN_WRITE,
    _ROOMING, _AI_CLINICAL,
    _CLINICAL_ENTERED_IN_ERROR, _MED_READ, _RX_DRAFT, _RX_PRESCRIBE, _ORDER_DRAFT, _ORDER_SIGN,
    _UNMATCHED, _DOCUMENTS, _INBOX, _COMMS, _FILES, _AVS_READ, _NURSE_COMMS, _IMAGING_READ,
    _IMAGING_IMPORT, _FLOWSHEET_VERIFY, _FLOWSHEET_WARNINGS, _VIDEO_START, _VIDEO_JOIN,
    _THERAPY_READ, _THERAPY_WRITE,
    _expand("coverages:read", "eligibility-checks:read", "consents:read|create",
            "nurse-communications:create",  # D135
            "follow-ups:book",  # D136: only their own visit's revisit (the scheduling service)
            "imaging-analyses:read|create",  # D133; the per-role imaging-analysis switch (D125)
            "imaging-studies:entered-in-error",  # D132
            "encounters:entered-in-error", "codes:read", "favorites:read|update",
            "superbills:read", "ccda:import|export", "patients:break-glass",
            "operations-dashboard:read", "notes:cosign",
            "note-templates:read|create-personal"),
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    # Front desk
    "FD": frozenset().union(
        _PATIENT_LOOKUP, _SCHEDULE_READ, _BOOKING_REFERENCE, _SCHEDULE_DESK, _DOCUMENTS,
        _INBOX, _COMMS, _FILES, _IMAGING_IMPORT,  # D132: import only, never view
        # No duplicates:read (D64): duplicate review is in the admin portal; the front desk only
        # sees the 409 possible-duplicate warning when registering.
        _expand("patients:create|update", "coverages:read|create|update|entered-in-error",
                "payers:read", "pharmacies:read",
                "eligibility-checks:read|create", "consents:read|create",
                "appointments:status", "codes:read",
                "payments:create|card-session", "ccda:import|export",
                "operations-dashboard:read",
                "pre-registrations:read|accept|reject",  # D96, T47
                "portal-accounts:read|reset-factors",  # after a photo-ID check (T45)
                "portal-invitations:create|revoke",  # D124
                "chart-questions:create"),  # the AI bubble: scheduling answers only (#306)
    ),
    # Medical assistant (rooming). Orders: point-of-care results only, as in §4.3; no order entry.
    "MA": frozenset().union(
        _PATIENT_LOOKUP, _HISTORY_SEARCH, _SCHEDULE_READ, _BOOKING_REFERENCE, _CHART_READ,
        _ROOMING, _MED_READ,
        _ORDER_READ, _DOCUMENTS, _INBOX, _COMMS, _FILES, _AVS_READ, _NURSE_COMMS, _IMAGING_READ,
        _IMAGING_IMPORT, _VIDEO_JOIN, _THERAPY_READ,
        _expand("coverages:read", "eligibility-checks:read", "consents:read|create",
                "codes:read", "medication-reconciliations:create", "medications:create",
                "medication-history:fetch", "in-office-results:create", "patients:break-glass",
                "note-templates:read", "chart-questions:create",
                # D139: checks patients in with the desk's rules and audit (D107 included);
                # undo, booking, rescheduling, cancelling and check-out stay with FD and ADM.
                "appointments:check-in"),
    ),
    # Nurse
    "RN": frozenset().union(
        _PATIENT_LOOKUP, _HISTORY_SEARCH, _SCHEDULE_READ, _BOOKING_REFERENCE, _CHART_READ, _ROOMING,
        _CLINICAL_ENTERED_IN_ERROR,
        _MED_READ, _MED_RECORD, _ORDER_DRAFT, _UNMATCHED, _DOCUMENTS, _INBOX, _COMMS, _FILES,
        _AVS_READ, _NURSE_COMMS, _IMAGING_READ, _IMAGING_IMPORT, _FLOWSHEET_VERIFY, _VIDEO_JOIN,
        _THERAPY_READ,
        _expand("coverages:read", "eligibility-checks:read", "consents:read|create",
                # Nursing notes only: the notes service refuses other note types for RN (T42).
                "notes:create|update|sign", "note-addenda:create",
                "note-templates:read|create-personal",
                "imaging-analyses:read",  # D133: reads results; never runs or acknowledges
                "codes:read", "favorites:read|update",
                "ccda:import|export", "patients:break-glass", "operations-dashboard:read",
                "chart-questions:create"),
    ),
    # Physician
    "MD": _MD,
    # Advanced practice provider: as MD, without co-signing or unmatched results
    "APP": _MD - _expand("notes:cosign") - _UNMATCHED,
    # Biller: edits coverage, not demographics (T14)
    "BIL": frozenset().union(
        _PATIENT_LOOKUP, _SCHEDULE_READ, _BOOKING_REFERENCE, _INBOX,
        _expand("coverages:read|create|update|entered-in-error", "payers:read",
                "eligibility-checks:read|create",
                "consents:read", "encounters:read", "notes:read", "codes:read",
                "superbills:read|update",
                "claims:read|create|scrub|submit|status-check|correct|void",
                "payments:create|card-session", "remittances:read|post", "billing-reports:read",
                "documents:read", "files:read", "integration-messages:read",
                "operations-dashboard:read"),
    ),
    # Practice administrator: no clinical access by default
    "ADM": frozenset().union(
        _PATIENT_LOOKUP, _SCHEDULE_READ, _BOOKING_REFERENCE, _SCHEDULE_DESK, _INBOX, _COMMS,
        _expand("patients:create|update|restrict",
                "coverages:read|create|update|entered-in-error",
                "eligibility-checks:read|create", "consents:read|create",
                "duplicates:read|merge|dismiss", "patient-merges:read|undo",
                "pre-registrations:read|accept|reject",  # D96, T47
                "portal-accounts:read|reset-factors|disable|enable",  # T45; disable, enable: D92
                "portal-invitations:create|revoke",  # D124
                "lab-providers:read", "encounters:entered-in-error",
                "codes:read", "ai-settings:read|update", "cosign-rules:read|create|update",
                "practice-setup:read|create|update", "note-templates:read", "payers:read",
                "onboarding:import",
                "message-templates:read|create|update", "users:read|create|update",
                "roles:read", "user-roles:update", "superbills:read", "claims:read",
                "password-resets:read|approve",  # demo-only password help (D123)
                "remittances:read", "billing-reports:read", "exports:read|create",
                "integration-messages:read|replay", "operations-dashboard:read",
                "audit-events:read",  # the admin area's Audit trail tab (Vimal, 2026-11-20)
                # gap: upload the onboarding import file and download exports; the file
                # service limits which file purposes each role may use.
                "files:create|read"),
    ),
    # Compliance / privacy officer
    "CO": frozenset().union(
        _PATIENT_LOOKUP, _CHART_READ,
        _expand("patients:restrict", "consents:read", "duplicates:read", "patient-merges:read",
                "portal-accounts:read",  # T45
                "consent-requirements:read", "ai-settings:read",
                "cosign-rules:read", "practice-setup:read", "note-templates:read",
                "lab-providers:read",
                "message-templates:read",
                "users:read", "roles:read", "exports:read|create", "audit-events:read",
                "chart-access-reports:read", "patients:break-glass",
                "communication-preferences:read", "communications:read",
                "files:read"),  # gap: download exports
    ),
    # Shri platform support: no PHI by default
    "SUP": _expand("users:read", "roles:read", "integration-messages:read|replay"),
    # T39: a shared display (waiting-room or hallway status board), never a person. It reads the
    # status board only, which shows it initials plus appointment time (SECURITY_MODEL §8 rule 11).
    "DSP": _expand("status-board:read"),
}

ROLES = frozenset(ROLE_PERMISSIONS)

SHARED_DISPLAY_ROLE = "DSP"


def is_known_permission(permission: str) -> bool:
    return permission in CATALOGUE or permission == AUTHENTICATED


# Role PAT, the patient through the portal only (D84, SECURITY_MODEL §4.1; T45). Not a column
# of the staff matrix and never a staff permission: portal routes check these with
# deps.require_patient(), staff routes with require(), and neither accepts the other's session.
# portal-messages:create (writing to and replying to the care team) and portal-records:export
# (the patient's own record as PDF or FHIR R4) came with the portal batch's contract (#398);
# portal-refill-requests:create (asking to refill one of their own prescriptions) with the
# refills contract (#400); portal-video-visits:join (joining their own video visit) with D134.
PATIENT_PERMISSIONS: frozenset[str] = _expand(
    "portal-profile:read|request-change", "portal-appointments:read|create|cancel|reschedule",
    "portal-booking:read", "portal-records:read|export", "portal-messages:create",
    "portal-refill-requests:create", "portal-video-visits:join",
)


def permissions_of(roles: Iterable[str]) -> frozenset[str]:
    """The effective permissions of these roles, for GET /me (unknown roles add nothing)."""
    return frozenset().union(*(ROLE_PERMISSIONS.get(role, frozenset()) for role in roles))


def roles_allow(roles: Iterable[str], permission: str) -> bool:
    if permission == AUTHENTICATED:
        return True
    return any(permission in ROLE_PERMISSIONS.get(role, frozenset()) for role in roles)
