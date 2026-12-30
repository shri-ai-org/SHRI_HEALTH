"""Facility scope, per-patient chart access and restricted charts (SECURITY_MODEL §5,
API_STANDARDS §12, D37, D138).

Facility scope. A user works at the facilities they are assigned to:

    facility_filter(user, Appointment.facility_id)     add to every list query's WHERE
    require_facility(user, body.facility_id)           404 for a facility not theirs
    facility_scope(user, facility_id)                  a list's `facilityId` filter, or all theirs

tenant_db already refuses a `facilityId` query parameter the user is not assigned to (404), so
a list endpoint only adds `facility_filter` for calls without one.

Restricted charts. Every patient-scoped endpoint calls, before it reads or writes the chart:

    await ensure_chart_access(db, user, patient_id)

It answers 404 for a patient the clinic does not have (or another clinic's), and 403
`break-glass-required` unless the user holds a current break-glass grant or:
- the patient is at one of the user's facilities (D138 (1), when CHART_ACCESS_BY_FACILITY is
  on; off by default until the front desk can book at any facility): they have an appointment
  or a visit there. Stand-in until the patient's home facility is stored (#704, Anand's
  migration): a patient with no appointment or visit at any facility is at every facility of
  the clinic, as before D138; once the column lands, at their registering facility only;
- and, for a restricted chart, the user is on the patient's care team (D37).
Appointments and visits marked entered-in-error, and those with no facility, place no one.
A refusal is audited (category security, with the patient and why) and that row is kept
although the request fails. Access through a grant is marked on the request's own audit rows
(purpose of use ETREAT).

Call it first, before the endpoint reads or locks anything. The refusal row is written on a
second connection; if the endpoint already holds a lock on the patient row (`SELECT … FOR
UPDATE` for an If-Match check, say) or has written an audit row in its open transaction, that
connection waits for this one. It gives up after REFUSAL_LOCK_TIMEOUT, so the request fails
with a 500 (fail closed) instead of hanging.

Labelled records on an ordinary chart (sensitivity labels such as HIV on the records
themselves, not on the patient): a chart read that would return them asks

    await sees_labelled_records(db, user, patient_id, label)

True for the patient's care team and for a user holding a current break-glass grant (the
request's audit rows are then marked ETREAT, as above); otherwise the read leaves them out.
Psychotherapy notes (PSY) and substance-use disorder records under 42 CFR Part 2 (SUD, ETH) are
never opened this way, by the care team or a grant (D86; D138 (3); Vimal, 23 Dec, on #793:
Part 2's medical-emergency access is on #635's before-pilot list): for them it's always False.
`labelled_access()` is its read-only sibling, used by the break-glass route.

The front-desk exceptions (SECURITY_MODEL §5.2 rule 2: search, and booking and check-in, with
name and appointment only) do not call ensure_chart_access; they call `chart_access()` to
know whether they may show more than that (e.g. the status board's reason for visit, D60).
"""

import enum
import logging
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, false, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.db import DATABASE_INFO_KEY
from app.core.deps import CurrentUser
from app.core.errors import Forbidden, NotFound
from app.core.request_id import current_request_id
from app.core.sensitivity import RESTRICTED_LABELS as RESTRICTED_LABELS  # re-exported

log = logging.getLogger(__name__)

# How long the refusal row may wait for a lock the request itself holds (see the docstring).
REFUSAL_LOCK_TIMEOUT = "2s"

# The user is on the patient's care team today (D37), and holds a current grant (D53).
_CARE_TEAM = """EXISTS (
         SELECT 1 FROM admin.care_team_member m
         LEFT JOIN admin.app_user u ON u.practitioner_id = m.practitioner_id
         WHERE m.patient_id = p.id
           AND (m.user_id = :user_id OR u.id = :user_id)
           AND m.period_start <= current_date
           AND (m.period_end IS NULL OR m.period_end >= current_date)
       )"""
_GRANTED = """EXISTS (
         SELECT 1 FROM audit.break_glass_access g
         WHERE g.patient_id = p.id AND g.user_id = :user_id
           AND g.granted_at <= now() AND g.expires_at > now()
       )"""

_LABELLED = text(f"""
SELECT {_CARE_TEAM} AS care_team, {_GRANTED} AS granted
FROM clinical.patient p
WHERE p.id = :patient_id
""")  # noqa: S608 (fixed fragments, no input)

_CHART = text(f"""
SELECT p.meta_security && CAST(:labels AS varchar[]) AS restricted,
       {_CARE_TEAM} AS care_team,
       {_GRANTED} AS granted,
       EXISTS (
         SELECT 1 FROM clinical.appointment a
         WHERE a.subject_patient_id = p.id AND a.status <> 'entered-in-error'
           AND a.ext_facility_id = ANY (CAST(:facilities AS uuid[]))
         UNION ALL
         SELECT 1 FROM clinical.encounter e
         WHERE e.subject_patient_id = p.id AND e.status <> 'entered-in-error'
           AND e.ext_facility_id = ANY (CAST(:facilities AS uuid[]))
       ) AS here,
       EXISTS (
         SELECT 1 FROM clinical.appointment a
         WHERE a.subject_patient_id = p.id AND a.status <> 'entered-in-error'
           AND a.ext_facility_id IS NOT NULL
         UNION ALL
         SELECT 1 FROM clinical.encounter e
         WHERE e.subject_patient_id = p.id AND e.status <> 'entered-in-error'
           AND e.ext_facility_id IS NOT NULL
       ) AS placed
FROM clinical.patient p
WHERE p.id = :patient_id
""")  # noqa: S608 (fixed fragments, no input)

RESTRICTED = "break-glass-required: restricted chart"
ELSEWHERE = "break-glass-required: not at the user's facilities"


class ChartAccess(enum.Enum):
    NOT_FOUND = "not-found"
    OPEN = "open"  # not restricted
    CARE_TEAM = "care-team"  # restricted, and the user is on the care team (D37)
    BREAK_GLASS = "break-glass"  # restricted, with a current grant
    BLOCKED = "blocked"  # not at the user's facilities (D138), or restricted (D37); no grant

    @property
    def allowed(self) -> bool:
        return self in (ChartAccess.OPEN, ChartAccess.CARE_TEAM, ChartAccess.BREAK_GLASS)


def facility_filter(user: CurrentUser, column: Any) -> ColumnElement[bool]:
    """WHERE clause limiting a query to the user's facilities (none assigned: no rows)."""
    if not user.facility_ids:
        return false()
    result: ColumnElement[bool] = column.in_(sorted(user.facility_ids))
    return result


def require_facility(user: CurrentUser, facility_id: UUID | None) -> UUID:
    """A facility the request names (body or path) must be one of the user's: 404 otherwise,
    exactly as for a facility that does not exist (API_STANDARDS §12)."""
    if facility_id is None or facility_id not in user.facility_ids:
        raise NotFound()
    return facility_id


def facility_scope(user: CurrentUser, facility_id: UUID | None = None) -> frozenset[UUID]:
    """The facilities a list covers: the one asked for (checked), or all of the user's."""
    if facility_id is not None:
        return frozenset({require_facility(user, facility_id)})
    return user.facility_ids


CLINIC_WIDE_PERMISSION = "appointments:create"  # who books anywhere in the clinic (D138 (1a))
FACILITY_SCOPE_KEY = "x-facility-scope"


def route_facility_scope(route: object) -> str | None:
    """The contract's ``x-facility-scope`` on the matched route (its ``openapi_extra``)."""
    extra = getattr(route, "openapi_extra", None)
    value = extra.get(FACILITY_SCOPE_KEY) if isinstance(extra, dict) else None
    return value if isinstance(value, str) else None


def clinic_wide(user: CurrentUser, facility_scope: str | None) -> bool:
    """An operation marked `x-facility-scope: clinic`, called by a user who books: any facility
    of the user's own clinic may be named (D138 (1a)). Another clinic's facility is never
    visible (RLS), so the operation answers 404 for it, as for one that doesn't exist."""
    return facility_scope == "clinic" and user.can(CLINIC_WIDE_PERMISSION)


def check_facility_query(user: CurrentUser, values: Iterable[str], *,
                         facility_scope: str | None = None) -> None:
    """tenant_db's check of the `facilityId` query parameter. A malformed value is left to
    request validation (422), which reports it after the dependencies run. On a clinic-wide
    operation a user who books may name any facility of their clinic (``clinic_wide``)."""
    if clinic_wide(user, facility_scope):
        return
    for value in values:
        try:
            facility_id = UUID(value)
        except ValueError:
            continue
        require_facility(user, facility_id)


async def _decide(db: AsyncSession, user: CurrentUser,
                  patient_id: UUID) -> tuple[ChartAccess, str]:
    """How the user may open this chart, and the refusal reason when it is BLOCKED."""
    row = (await db.execute(_CHART, {
        "patient_id": patient_id, "user_id": user.id, "labels": list(RESTRICTED_LABELS),
        "facilities": sorted(user.facility_ids),
    })).one_or_none()
    if row is None:
        return ChartAccess.NOT_FOUND, ""
    database = db.info.get(DATABASE_INFO_KEY)
    by_facility = bool(database is not None and database.settings.chart_access_by_facility)
    # Off (CHART_ACCESS_BY_FACILITY): every patient of the clinic is "here", as before D138.
    here = not by_facility or row.here or not row.placed
    if here and not row.restricted:
        return ChartAccess.OPEN, ""
    if here and row.care_team:
        return ChartAccess.CARE_TEAM, ""
    if row.granted:
        return ChartAccess.BREAK_GLASS, ""
    return ChartAccess.BLOCKED, (RESTRICTED if here else ELSEWHERE)


async def chart_access(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> ChartAccess:
    """How the user may open this chart. Reads only; writes no audit row."""
    return (await _decide(db, user, patient_id))[0]


# Labels no care-team place or break-glass grant opens (D86; D138 (3)): psychotherapy notes,
# and 42 CFR Part 2 records (SUD, and ETH, alcohol use, which Part 2 covers too) until Part 2's
# emergency access is built (Vimal, 23 Dec, #793).
NEVER_OPENED = frozenset({"PSY", "SUD", "ETH"})


async def labelled_access(db: AsyncSession, user: CurrentUser,
                          patient_id: UUID) -> ChartAccess:
    """Whether the user sees this chart's labelled records in full: CARE_TEAM, BREAK_GLASS (a
    current grant), BLOCKED (they stay hidden) or NOT_FOUND. Says nothing about whether the
    chart has any. Reads only; writes no audit row, and marks nothing."""
    row = (await db.execute(_LABELLED, {"patient_id": patient_id,
                                        "user_id": user.id})).one_or_none()
    if row is None:
        return ChartAccess.NOT_FOUND
    if row.care_team:
        return ChartAccess.CARE_TEAM
    if row.granted:
        return ChartAccess.BREAK_GLASS
    return ChartAccess.BLOCKED


async def sees_labelled_records(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                                label: str) -> bool:
    """For a chart read the user is already allowed (ensure_chart_access first): whether it may
    include the chart's records carrying this sensitivity label. Never for PSY, SUD or ETH
    (NEVER_OPENED).
    Through a grant, the request's audit rows are marked ETREAT, as for a restricted chart."""
    if label in NEVER_OPENED:
        return False
    access = await labelled_access(db, user, patient_id)
    if access is ChartAccess.BREAK_GLASS:
        trail = db.info.get(audit.TRAIL_STATE)
        if trail is not None:
            trail.purpose_of_use = "ETREAT"
    return access.allowed


async def ensure_chart_access(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> ChartAccess:
    """404 for an unknown patient, 403 break-glass-required for a chart the user may not open
    (audited, with why), otherwise how access was granted."""
    access, reason = await _decide(db, user, patient_id)
    if access is ChartAccess.NOT_FOUND:
        raise NotFound()
    if access is ChartAccess.BREAK_GLASS:
        trail = db.info.get(audit.TRAIL_STATE)
        if trail is not None:
            trail.purpose_of_use = "ETREAT"
    if access is ChartAccess.BLOCKED:
        await _record_blocked(db, user, patient_id, reason)
        if reason == ELSEWHERE:
            raise Forbidden("This patient isn't seen at your facilities: state a reason for "
                            "emergency access", code="break-glass-required")
        raise Forbidden("This chart is restricted: state a reason for emergency access",
                        code="break-glass-required")
    return access


async def _record_blocked(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                          reason: str) -> None:
    """In its own transaction, so the row survives the 403 and nothing the endpoint started
    is committed with it. Fails closed: if the row cannot be written, the request fails."""
    database = db.info.get(DATABASE_INFO_KEY)
    if database is None:
        raise RuntimeError("ensure_chart_access needs the session from tenant_db")
    trail = db.info.get(audit.TRAIL_STATE)
    entity_type, entity_id = (audit.entity(trail.operation, trail.path_params)
                              if trail is not None else ("patients", str(patient_id)))
    row = {
        "tenant_id": user.organization_id, "actor_type": "user", "actor_user_id": user.id,
        "actor_display": user.display_name[:200] or None, "action": "access-denied",
        "outcome": "denied", "category": "security", "entity_type": entity_type,
        "entity_id": entity_id, "patient_id": patient_id, "purpose_of_use": None,
        "reason": reason,
        "source_ip": trail.source_ip if trail else None,
        "user_agent": trail.user_agent if trail else None,
        "correlation_id": current_request_id(),
    }

    def write(sync_session: Any) -> None:
        connection = sync_session.connection()
        connection.execute(text(f"SET LOCAL lock_timeout = '{REFUSAL_LOCK_TIMEOUT}'"))
        audit.insert_rows(connection, [row])

    async with database.tenant_session(user.organization_id, user.id,
                                       current_request_id()) as session:
        await session.run_sync(write)
        await session.commit()
