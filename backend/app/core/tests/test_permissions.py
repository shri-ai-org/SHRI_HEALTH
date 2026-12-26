import pytest

from app.core.deps import DEV_USERS
from app.core.permissions import CATALOGUE, PERMISSION_FORMAT, ROLE_PERMISSIONS, roles_allow

PHI_RESOURCES = {
    "patients", "timeline", "encounters", "notes", "vitals", "problems", "allergies",
    "medications", "prescriptions", "orders", "results", "documents", "coverages",
}


def test_catalogue_names_follow_the_naming_rule() -> None:
    assert all(PERMISSION_FORMAT.match(p) for p in CATALOGUE)


def test_roles_only_grant_catalogue_permissions() -> None:
    for role, granted in ROLE_PERMISSIONS.items():
        assert granted <= CATALOGUE, (role, granted - CATALOGUE)


def test_the_ten_roles_exist() -> None:
    assert set(ROLE_PERMISSIONS) == {
        "FD", "MA", "RN", "MD", "APP", "BIL", "ADM", "CO", "SUP", "DSP"
    }


def test_shared_display_reads_the_status_board_only() -> None:
    # T39: a waiting-room screen holds no permission beyond the status board.
    assert ROLE_PERMISSIONS["DSP"] == {"status-board:read"}
    assert DEV_USERS["dsp"].is_shared_display
    assert not DEV_USERS["fd"].is_shared_display


def test_one_dev_user_per_role_and_two_clinics() -> None:
    roles = {role for user in DEV_USERS.values() for role in user.roles}
    assert roles == set(ROLE_PERMISSIONS)
    assert len({user.organization_id for user in DEV_USERS.values()}) == 2


def test_support_staff_get_no_phi() -> None:
    assert not {p.split(":")[0] for p in ROLE_PERMISSIONS["SUP"]} & PHI_RESOURCES


@pytest.mark.parametrize(
    ("role", "permission", "allowed"),
    [
        ("BIL", "coverages:update", True),
        ("BIL", "patients:update", False),  # T14: biller edits coverage, not demographics
        ("ADM", "notes:read", False),  # admins have no clinical access by default
        ("ADM", "patients:restrict", True),
        ("CO", "audit-events:read", True),
        ("MD", "audit-events:read", False),
        ("MD", "notes:cosign", True),
        ("APP", "notes:cosign", False),
        ("APP", "unmatched-results:match", False),
        ("RN", "unmatched-results:reject", True),
        ("FD", "notes:read", False),
        ("FD", "appointments:check-in", True),
        ("MA", "prescriptions:sign-and-send", False),
        ("MD", "prescriptions:sign-and-send", True),
        ("RN", "encounters:entered-in-error", False),
        # Vimal's two §4.4 differences, settled on PR #10
        ("MA", "orders:create", False),
        ("MA", "orders:medical-necessity-check", False),
        ("MA", "in-office-results:create", True),
        ("MA", "results:read", True),
        ("ADM", "files:create", True),
        ("ADM", "onboarding:import", True),
        ("CO", "files:read", True),
        ("CO", "files:create", False),
        # T38: who may read the payer list
        ("FD", "payers:read", True),
        ("BIL", "payers:read", True),
        ("ADM", "payers:read", True),
        ("CO", "payers:read", False),
        ("MA", "payers:read", False),
        ("MD", "payers:read", False),
        ("FD", "practice-setup:read", False),  # reading payers does not open practice setup
        ("DSP", "patients:read", False),
        ("DSP", "appointments:read", False),
        # T40 (SECURITY_MODEL §4.3, D45, D46, D48)
        ("FD", "coverages:entered-in-error", True),
        ("BIL", "coverages:entered-in-error", True),
        ("ADM", "coverages:entered-in-error", True),
        ("MD", "coverages:entered-in-error", False),
        ("ADM", "duplicates:dismiss", True),
        ("FD", "duplicates:dismiss", False),
        ("CO", "duplicates:dismiss", False),
        ("MA", "lab-providers:read", True),
        ("RN", "lab-providers:read", True),
        ("MD", "lab-providers:read", True),
        ("APP", "lab-providers:read", True),
        ("ADM", "lab-providers:read", True),
        ("CO", "lab-providers:read", True),
        ("FD", "lab-providers:read", False),
        ("BIL", "lab-providers:read", False),
        # T41 (SECURITY_MODEL §4.3 on #20, D49–D67)
        ("FD", "duplicates:read", False),  # D64: admin portal only
        ("ADM", "duplicates:read", True),
        ("ADM", "patient-merges:read", True),
        ("CO", "patient-merges:read", True),  # "R" in the duplicates row
        ("FD", "patient-merges:read", False),
        ("FD", "scheduling-reference:read", True),
        ("MA", "scheduling-reference:read", True),
        ("RN", "scheduling-reference:read", True),
        ("MD", "scheduling-reference:read", True),
        ("APP", "scheduling-reference:read", True),
        ("BIL", "scheduling-reference:read", True),
        ("ADM", "scheduling-reference:read", True),   # D49, amended 13 Nov
        ("FD", "pharmacies:read", True),
        ("MA", "pharmacies:read", True),
        ("BIL", "pharmacies:read", False),
        ("FD", "appointments:undo-check-in", True),
        ("ADM", "appointments:reschedule", True),
        ("MD", "appointments:reschedule", False),  # D67: clinicians read-only on appointments
        ("MD", "appointments:create", False),
        ("FD", "consent-requirements:read", True),
        ("ADM", "consent-requirements:read", True),
        ("CO", "consent-requirements:read", True),  # "R" in §4.3
        ("MA", "consent-requirements:read", False),
        ("FD", "provider-schedules:update", True),
        ("ADM", "provider-schedules:create", True),
        ("RN", "provider-schedules:update", False),
        # T42 (D73, A46): nurses sign nursing notes and write addenda; nobody but MD co-signs.
        ("RN", "notes:sign", True),
        ("RN", "note-addenda:create", True),
        ("RN", "notes:cosign", False),
        ("MA", "notes:sign", False),
        ("MA", "note-addenda:create", False),
        # D110: prescriptions are MD and APP only; RN keeps reconciling and recording medications.
        ("RN", "prescriptions:create", False),
        ("RN", "prescriptions:update", False),
        ("RN", "prescriptions:safety-check", False),
        ("RN", "prescriptions:entered-in-error", False),
        ("RN", "medication-reconciliations:create", True),
        ("RN", "medications:create", True),
        ("RN", "medication-history:fetch", True),
        ("MD", "prescriptions:create", True),
        ("APP", "prescriptions:safety-check", True),
        # T50 (D98): the desk checks out and declines a follow-up; desk and clinicians print the
        # after-visit summary; nobody else does either.
        ("FD", "appointments:check-out", True),
        ("ADM", "appointments:check-out", True),
        ("MA", "appointments:check-out", False),
        ("MD", "appointments:check-out", False),
        ("FD", "follow-ups:decline", True),
        ("ADM", "follow-ups:decline", True),
        ("MD", "follow-ups:decline", False),
        ("RN", "follow-ups:decline", False),
        ("FD", "after-visit-summaries:read", True),
        ("MA", "after-visit-summaries:read", True),
        ("RN", "after-visit-summaries:read", True),
        ("MD", "after-visit-summaries:read", True),
        ("APP", "after-visit-summaries:read", True),
        ("ADM", "after-visit-summaries:read", True),
        ("BIL", "after-visit-summaries:read", False),
        ("DSP", "after-visit-summaries:read", False),
        ("FD", "after-visit-summaries:create", False),
        # Note templates: clinicians and ADM/CO read them; clinicians keep personal ones.
        ("MA", "note-templates:read", True),
        ("RN", "note-templates:create-personal", True),
        ("APP", "note-templates:create-personal", True),
        ("MA", "note-templates:create-personal", False),
        ("ADM", "note-templates:read", True),
        ("ADM", "note-templates:create-personal", False),
        ("CO", "note-templates:read", True),
        ("FD", "note-templates:read", False),
        ("BIL", "note-templates:read", False),
        ("SUP", "note-templates:read", False),
        # T52: MA and RN update the encounter (its reasons only, the service's rule) at rooming.
        ("MA", "encounters:update", True), ("RN", "encounters:update", True),
        ("MD", "encounters:update", True), ("APP", "encounters:update", True),
        ("FD", "encounters:update", False), ("BIL", "encounters:update", False),
        ("ADM", "encounters:update", False), ("DSP", "encounters:update", False),
        ("MA", "encounters:create", False), ("RN", "encounters:close", False),
        # T47 (D96): the front desk's pre-registration queue is FD and ADM only.
        *((role, f"pre-registrations:{action}", role in ("FD", "ADM"))
          for role in ("FD", "ADM", "MA", "RN", "MD", "APP", "BIL", "CO", "SUP", "DSP")
          for action in ("read", "accept", "reject")),
    ],
)
def test_matrix_rows(role: str, permission: str, allowed: bool) -> None:
    assert roles_allow({role}, permission) is allowed


# Issue #25 item 1: the appointments rows of SECURITY_MODEL §4.3, every role, not samples.
# Front desk and practice admin run the schedule (D55, D61); clinicians are read-only on
# appointments and ask for changes through inbox tasks (D67); CO has no scheduling writes.
SCHEDULE_WRITES = [
    "appointments:create", "appointments:update", "appointments:cancel",
    "appointments:undo-check-in", "appointments:reschedule",
]
SCHEDULE_WRITERS = {"FD", "ADM"}
# D139: the medical assistant checks patients in too; every other clinician stays read-only.
CHECK_IN_ROLES = {"FD", "MA", "ADM"}


@pytest.mark.parametrize("permission", SCHEDULE_WRITES)
@pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
def test_appointments_rows(role: str, permission: str) -> None:
    assert roles_allow({role}, permission) is (role in SCHEDULE_WRITERS), (role, permission)


@pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
def test_check_in_is_the_desk_the_admin_and_the_medical_assistant(role: str) -> None:
    """D139: MA checks in; RN, MD, APP and the rest stay read-only on appointments (D67)."""
    assert roles_allow({role}, "appointments:check-in") is (role in CHECK_IN_ROLES), role


def test_permissions_of_several_roles_combine() -> None:
    assert roles_allow({"ADM", "MD"}, "notes:read")
    assert roles_allow({"ADM", "MD"}, "users:create")


def test_authenticated_is_open_to_any_signed_in_user() -> None:
    assert roles_allow(set(), "authenticated")


def test_todo_notes_go_to_exactly_the_roles_that_have_the_inbox() -> None:
    """D128 (#508): the bubble's to-do notes follow the inbox, role for role."""
    for role, granted in ROLE_PERMISSIONS.items():
        inbox = {p for p in granted if p.startswith("inbox:")}
        todo = {p for p in granted if p.startswith("todo-notes:")}
        expected = {"todo-notes:read", "todo-notes:create", "todo-notes:update"} if inbox else set()
        assert todo == expected, role


@pytest.mark.parametrize(("permission", "roles"), [
    ("imaging-studies:read", {"MD", "APP", "RN", "MA"}),
    ("imaging-studies:import", {"FD", "MA", "RN", "MD", "APP"}),
    ("imaging-studies:entered-in-error", {"MD", "APP"}),
])
def test_imaging_studies_go_to_exactly_d132s_roles(permission: str, roles: set[str]) -> None:
    holders = {role for role, granted in ROLE_PERMISSIONS.items() if permission in granted}
    assert holders == roles


def test_imaging_study_conflicts_are_409s() -> None:
    from app.core.errors import CATALOGUE as PROBLEMS
    assert PROBLEMS["patient-mismatch"].status == PROBLEMS["duplicate-study"].status == 409


def test_history_search_is_for_the_clinical_roles_only() -> None:
    """D125: MD, APP, RN and MA; never the front desk, billing, admin or anyone else."""
    holders = {role for role, granted in ROLE_PERMISSIONS.items()
               if "patients:history-search" in granted}
    assert holders == {"MD", "APP", "RN", "MA"}


def test_flowsheet_verification_and_warnings_go_to_the_roles_w8_names() -> None:
    """#670 (W8): RN, MD and APP verify an MA's entry; only MD and APP acknowledge a warning.
    Entering stays vitals:create and reading vitals:read."""
    def holders(permission: str) -> set[str]:
        return {role for role, granted in ROLE_PERMISSIONS.items() if permission in granted}
    assert holders("flowsheets:verify") == {"RN", "MD", "APP"}
    assert holders("flowsheet-warnings:acknowledge") == {"MD", "APP"}
    assert holders("vitals:create") == {"MA", "RN", "MD", "APP"}


# D135 and D136 (#635 W2, W3, W17): exactly these roles, every role checked, not samples.
NEW_IN_D135_D136 = {
    "order-sets:read": {"MD", "APP", "RN"},
    "nurse-communications:create": {"MD", "APP"},
    "nurse-communications:read": {"MD", "APP", "RN", "MA"},
    "nurse-communications:complete": {"MD", "APP", "RN", "MA"},
    "follow-ups:book": {"MD", "APP"},
    "imaging-analyses:create": {"MD", "APP"},  # D133: run and acknowledge the notice
    "imaging-analyses:read": {"MD", "APP", "RN"},  # D133: RN reads only
}


@pytest.mark.parametrize("permission", sorted(NEW_IN_D135_D136))
def test_order_sets_nurse_communications_and_follow_up_booking_rows(permission: str) -> None:
    holders = {role for role, granted in ROLE_PERMISSIONS.items() if permission in granted}
    assert holders == NEW_IN_D135_D136[permission]


def test_clinicians_still_book_nothing_but_their_own_follow_up() -> None:
    """D136 adds follow-ups:book only; D67's appointment writes stay with FD and ADM."""
    for role in ("MD", "APP", "RN", "MA"):
        assert not any(roles_allow({role}, p) for p in SCHEDULE_WRITES), role
