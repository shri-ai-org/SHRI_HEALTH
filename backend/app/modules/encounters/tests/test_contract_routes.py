"""The encounters module's rooming operations (demo step 7, IMPL_BATCH1_PLAN §8.3 PR-5), the
doctor's part of the visit (demo step 8) and its check-out ones (demo steps 10-11, D98: the
follow-up request and the after-visit summary) are built or still pending.
"""

from app.core.permissions import is_known_permission
from app.modules.patients.tests.contract_routes import progress_problems

from ..api import PENDING_PERMISSIONS
from ..flowsheets_api import PENDING_PERMISSIONS as FLOWSHEET_PERMISSIONS
from ..workspace_api import PENDING_PERMISSIONS as WORKSPACE_PERMISSIONS

MODULE = "encounters"

ROOMING = frozenset({
    "getEncounter",
    "updateEncounter",
    "recordVitals",
    "listPatientVitals",
    "markVitalEnteredInError",
    "listPatientEncounters",
})

PENDING: frozenset[str] = frozenset()


# The doctor's part of the visit (demo step 8, IMPL_BATCH1_PLAN §8.3 PR-9).
NOTES = frozenset({
    "addEncounterDiagnosis", "removeEncounterDiagnosis", "markDiagnosisEnteredInError",
    "createNote", "listEncounterNotes", "getNote", "updateNoteDraft", "signNote",
    "addNoteAddendum", "listNoteVersions", "closeEncounter", "cosignNote",
    "markNoteEnteredInError", "markEncounterEnteredInError", "listPatientNotes",
})
NOTES_PENDING: frozenset[str] = frozenset()


# Check-out (demo steps 10-11, D98).
CHECK_OUT = frozenset({
    "setFollowUpRequest",
    "withdrawFollowUpRequest",
    "declineFollowUpRequest",
    "createAfterVisitSummary",
    "getAfterVisitSummaryDownloadUrl",
})
# The current user's favorites (inventory #84-85).
FAVORITES = frozenset({"getMyFavorites", "replaceMyFavorites"})
# Co-signature rules (inventory #87-89, #251).
COSIGN_RULES = frozenset({"listCosignRules", "createCosignRule", "getCosignRule",
                          "updateCosignRule"})
# declineFollowUpRequest and getAfterVisitSummaryDownloadUrl are built (api.mount_pending_routes)
# but mounted only once core's catalogue has their permissions (T50); pending until then.
CHECK_OUT_PENDING = frozenset(operation for operation, permission in PENDING_PERMISSIONS.items()
                              if not is_known_permission(permission))


# The patient portal's visit summaries (B8a, D89), and the PDF link (D105, with #409 and #416).
PORTAL_B8A = frozenset({
    "listPortalVisitSummaries",
    "getPortalVisitSummary",
    "getPortalVisitSummaryDownloadUrl",
})
PORTAL_PENDING: frozenset[str] = frozenset()


# The clinician visit workspace (#635 W17, Stage 2). bookFollowUp and listFollowUpSlots wait for
# core's follow-ups:book (D136).
WORKSPACE = frozenset({"getVisitWorkspace", "startConsultation", "wrapUpEncounter",
                       "signAndFinishEncounter", "bookFollowUp", "listFollowUpSlots"})
WORKSPACE_PENDING = frozenset(operation for operation, permission in WORKSPACE_PERMISSIONS.items()
                              if not is_known_permission(permission))

# The visit page's patient overview (#635 Stage 2; patients.yaml, served by this module).
OVERVIEW = frozenset({"getPatientOverview"})

# The stroke flowsheet (#635 W8). Verifying and acknowledging wait for core's permissions.
FLOWSHEET = frozenset({"listFlowsheetEntries", "recordFlowsheetEntry", "correctFlowsheetEntry",
                       "markFlowsheetEntryEnteredInError", "verifyFlowsheetEntry",
                       "getNeuroChecks", "setNeuroChecks", "stopNeuroChecks",
                       "listNeuroCheckWorklist",
                       "acknowledgeFlowsheetWarning"})
FLOWSHEET_PENDING = frozenset(operation for operation, permission in FLOWSHEET_PERMISSIONS.items()
                              if not is_known_permission(permission))


def test_rooming_notes_and_check_out_operations_are_built_or_pending() -> None:
    built = (ROOMING | NOTES | CHECK_OUT | FAVORITES | COSIGN_RULES | PORTAL_B8A | WORKSPACE
             | FLOWSHEET | OVERVIEW)
    pending = (PENDING | NOTES_PENDING | CHECK_OUT_PENDING | PORTAL_PENDING | WORKSPACE_PENDING
               | FLOWSHEET_PENDING)
    assert progress_problems(MODULE, built, pending) == []

