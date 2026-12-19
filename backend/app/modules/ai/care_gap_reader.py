"""The care-gap rules' results for the Copilot (D99, D127), shaped as ``listCareGaps``
(history.yaml ``CareGapList``, #493), read through Anand's helper (``app.db.care_gaps``, #484).

**Why here.** There is no ``listCareGaps`` service or route yet, so this small reader applies
what the contract says that operation does, as the asker:

- the chart check first (core's ``ensure_chart_access``: 404, or 403 break-glass, D37);
- ``admin.care_gaps()`` runs through the asker's session (SECURITY INVOKER, row security);
- **each rule's inputs need their own read permission**: a rule whose records the asker may not
  read is left out and the list is ``partial`` (a gap never reveals a record the asker couldn't
  open directly). The inputs come from the rule's measure kind (``PLATFORM_CARE_GAP_RULES``):
  ``lab`` results (``results:read``), ``exam`` an Observation or a Procedure (``results:read``
  and ``surgical-history:read``), ``procedure`` (``surgical-history:read``), ``immunization``
  (``timeline:read``: core has no immunization permission; immunizations are read in the
  timeline), ``vital-each-visit`` (``vitals:read``), plus the rule's alternative measure. A rule
  code this module doesn't know (a clinic's own rule) is left out too, and the list is partial.
- ``problems:read`` (the operation's own permission, for the Conditions that put the patient in
  scope) is checked by rule_lines.reader before this is called;
- **the facility rule** (SECURITY_MODEL §5.1, D37): a gap that cites a record made on a visit at
  a facility that isn't the user's is left out too, and the list is partial. So is a gap whose
  status may rest on records it doesn't cite, while the patient has a visit at such a facility:
  one that counts the patient's visits (``vital-each-visit``), and an ``unknown`` one (a
  matching record with no readable date, which ``admin.care_gaps()`` doesn't cite). A record
  with no visit is the patient's own and counts clinic-wide.

``visible_gaps`` is the one list every caller uses: ``listCareGaps`` here, the Copilot's rule
lines and today's care gaps through it, and the visit workspace's open-care-gaps count.

When the history module's ``listCareGaps`` service exists, ``api.rules_reader`` should call it
instead, and this module goes (a note for Anand in #541).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core.deps import CurrentUser
from app.db import care_gaps as db_care_gaps
from app.db.models.admin.practice import PLATFORM_CARE_GAP_RULES

from . import care_gap_repository

#: The read permissions each measure kind's records need (admin.care_gap_rule.measure_kind).
KIND_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "lab": ("results:read",),
    "exam": ("results:read", "surgical-history:read"),
    "procedure": ("surgical-history:read",),
    "immunization": ("timeline:read",),
    "vital-each-visit": ("vitals:read",),
}
#: Each platform rule's measure kinds (its measure and its alternative, if any).
RULE_KINDS: dict[str, tuple[str, ...]] = {
    r.code: tuple(k for k in (r.measure_kind, r.alternative_measure_kind) if k)
    for r in PLATFORM_CARE_GAP_RULES}


def readable(user: CurrentUser, rule_code: str) -> bool:
    """Whether the asker may read every kind of record the rule rests on."""
    kinds = RULE_KINDS.get(rule_code)
    if not kinds:
        return False
    return all(user.can(p) for kind in kinds for p in KIND_PERMISSIONS.get(kind, ("-",)))


def _refs(refs: tuple[db_care_gaps.RecordRef, ...]) -> list[dict[str, str]]:
    return [{"resourceType": r.resource_type, "resourceId": str(r.resource_id)} for r in refs]


async def visible_gaps(db: AsyncSession, user: CurrentUser, patient_id: UUID
                       ) -> tuple[list[db_care_gaps.CareGap], bool]:
    """The patient's care gaps the user may see (the module's rules), and whether any was left
    out. The caller has checked the chart (``ensure_chart_access``)."""
    found = await db_care_gaps.care_gaps(db, patient_id)
    kept = [g for g in found if readable(user, g.rule_code)]
    facilities = sorted(user.facility_ids)
    cited = {r.resource_id for g in kept for r in (*g.evidence, *g.population_evidence)}
    outside = await care_gap_repository.records_outside(db, sorted(cited), facilities)
    def uncited(g: db_care_gaps.CareGap) -> bool:
        """Whether the gap's status may rest on records it doesn't cite."""
        return g.status == "unknown" or "vital-each-visit" in RULE_KINDS.get(g.rule_code, ())

    elsewhere = any(uncited(g) for g in kept) and await care_gap_repository.visit_elsewhere(
        db, patient_id, facilities)

    def shown(g: db_care_gaps.CareGap) -> bool:
        refs = (*g.evidence, *g.population_evidence)
        if any(r.resource_type not in care_gap_repository.VISIT_BOUND
               or r.resource_id in outside for r in refs):
            return False
        return not (elsewhere and uncited(g))

    kept = [g for g in kept if shown(g)]
    return kept, len(kept) < len(found)


async def open_gap_count(db: AsyncSession, user: CurrentUser, patient_id: UUID) -> int:
    """Open (due or overdue) gaps among ``visible_gaps``: the visit workspace's count."""
    kept, _ = await visible_gaps(db, user, patient_id)
    return sum(1 for g in kept if g.status in ("due", "overdue"))


async def list_care_gaps(db: AsyncSession, user: CurrentUser, patient_id: UUID
                         ) -> dict[str, Any]:
    """``CareGapList`` for one patient, as the asker (see the module's rules)."""
    await core_access.ensure_chart_access(db, user, patient_id)
    kept, partial = await visible_gaps(db, user, patient_id)
    order = {"overdue": 0, "due": 1, "unknown": 2, "met": 3}       # the contract's order
    kept.sort(key=lambda g: (order.get(g.status, 4), g.rule_code))
    return {
        "patientId": str(patient_id), "evaluatedAt": datetime.now(UTC).isoformat(),
        "partial": partial,
        "gaps": [{
            "ruleId": g.rule_code, "title": g.rule_name, "status": g.status,
            "statusReason": g.status_reason,
            **({"lastDoneDate": g.last_done.isoformat()} if g.last_done else {}),
            **({"nextDueDate": g.next_due.isoformat()} if g.next_due else {}),
            "evidence": _refs(g.evidence), "populationEvidence": _refs(g.population_evidence),
            "source": {"text": g.source_text, "citation": g.source_citation},
            "reviewStatus": g.review_status} for g in kept]}
