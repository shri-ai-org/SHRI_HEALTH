"""Sensitivity labels and the AI (D86; Vimal, 22 Dec, provisional): what the AI may never read.

A record that carries a sensitivity label never enters an AI prompt, draft or summary: PSY
(psychotherapy notes, D86), the 42 CFR Part 2 labels (SUD, ETH), the other sensitivity labels
(HIV, SEX, SOC, CEL) and the restricted confidentiality labels (R, V). Neither does any record
of a patient whose chart carries one of them (a restricted chart, D37). This holds even for a
user who may open the record (the care team, or break-glass), because the AI's text is copied
into notes that others read. A deliberate "include restricted" path may come later, as a
decision of its own.

Every chart reader of the AI module (api.py) filters through ``SensitivityGate``: a line is kept
only when the record it cites carries none of these labels. A lab result is also dropped when its
report carries one, as the timeline does (``app.db.timeline``).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.enums import SecurityLabel

from .schemas import SourceRef

#: The confidentiality levels that say nothing sensitive (low, moderate, normal).
_ORDINARY = frozenset({SecurityLabel.LOW, SecurityLabel.MODERATE, SecurityLabel.NORMAL})

#: Every other label: R, V, PSY, SUD, ETH, HIV, SEX, SOC, CEL.
SENSITIVE_LABELS: tuple[str, ...] = tuple(
    label.value for label in SecurityLabel if label not in _ORDINARY)

#: The FHIR types an AI line may cite, each with its query (all FHIR-shaped tables, with
#: meta_security). A record is labelled when it carries a label itself or belongs to a labelled
#: visit; a lab result also when its report carries one, as on the timeline (app.db.timeline).
_LABELLED: dict[str, Any] = {
    "AllergyIntolerance": text("""
SELECT x.id FROM clinical.allergy_intolerance x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "Appointment": text(
        "SELECT id FROM clinical.appointment WHERE id = ANY(:ids)"
        " AND meta_security && CAST(:labels AS varchar[])"),
    "Composition": text("""
SELECT x.id FROM clinical.composition x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "Condition": text("""
SELECT x.id FROM clinical.condition x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "DiagnosticReport": text("""
SELECT x.id FROM clinical.diagnostic_report x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "Encounter": text(
        "SELECT id FROM clinical.encounter WHERE id = ANY(:ids)"
        " AND meta_security && CAST(:labels AS varchar[])"),
    "FamilyMemberHistory": text(
        "SELECT id FROM clinical.family_member_history WHERE id = ANY(:ids)"
        " AND meta_security && CAST(:labels AS varchar[])"),
    "Immunization": text("""
SELECT x.id FROM clinical.immunization x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "MedicationRequest": text("""
SELECT x.id FROM clinical.medication_request x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
    "Observation": text("""
SELECT x.id FROM clinical.observation x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))
UNION
SELECT l.observation_id FROM clinical.diagnostic_report_result l
  JOIN clinical.diagnostic_report r ON r.id = l.diagnostic_report_id
 WHERE l.observation_id = ANY(:ids) AND r.meta_security && CAST(:labels AS varchar[])"""),
    "Procedure": text("""
SELECT x.id FROM clinical.procedure x
  LEFT JOIN clinical.encounter e ON e.id = x.encounter_id
 WHERE x.id = ANY(:ids)
   AND (x.meta_security && CAST(:labels AS varchar[])
        OR e.meta_security && CAST(:labels AS varchar[]))"""),
}

_PATIENTS = text("""
SELECT id FROM clinical.patient
 WHERE id = ANY(:ids) AND meta_security && CAST(:labels AS varchar[])""")

T = TypeVar("T")


class SensitivityGate:
    """Reads which records and charts carry a sensitive label, so a reader can drop them."""

    async def labelled(self, db: AsyncSession, refs: Iterable[SourceRef]
                       ) -> set[tuple[str, UUID]]:
        """The cited records that carry a sensitive label. A type the gate doesn't know counts
        as labelled, so a new kind of record can never slip through unchecked."""
        by_type: dict[str, set[UUID]] = {}
        for ref in refs:
            by_type.setdefault(ref.resource_type, set()).add(ref.resource_id)
        found: set[tuple[str, UUID]] = set()
        for resource_type, ids in by_type.items():
            if resource_type == "Patient":
                found |= {("Patient", i) for i in await self.closed_charts(db, ids)}
                continue
            if resource_type not in _LABELLED:
                found |= {(resource_type, i) for i in ids}
                continue
            rows = await db.execute(_LABELLED[resource_type],
                                    {"ids": list(ids), "labels": list(SENSITIVE_LABELS)})
            found |= {(resource_type, r[0]) for r in rows}
        return found

    async def closed_charts(self, db: AsyncSession, patient_ids: Iterable[UUID]) -> set[UUID]:
        """The patients whose chart carries a sensitive label: the AI reads none of it."""
        ids = list(set(patient_ids))
        if not ids:
            return set()
        rows = await db.execute(_PATIENTS, {"ids": ids, "labels": list(SENSITIVE_LABELS)})
        return {r[0] for r in rows}

    async def chart_closed(self, db: AsyncSession, patient_id: UUID) -> bool:
        return bool(await self.closed_charts(db, [patient_id]))

    async def keep(self, db: AsyncSession, items: Sequence[T],
                   source: Callable[[T], SourceRef]) -> list[T]:
        """The items whose cited record carries no sensitive label, in their order."""
        if not items:
            return []
        hidden = await self.labelled(db, (source(i) for i in items))
        return [i for i in items
                if (source(i).resource_type, source(i).resource_id) not in hidden]

    async def keep_pairs(self, db: AsyncSession, pair: tuple[list[str], list[SourceRef]]
                         ) -> tuple[list[str], list[SourceRef]]:
        """chart_context's (names, sources) pairs, filtered together."""
        names, sources = pair
        kept = await self.keep(db, list(zip(names, sources, strict=True)), lambda p: p[1])
        return [n for n, _ in kept], [s for _, s in kept]


#: The message a reader gives instead of a closed chart's lines.
CLOSED = "this chart's records (a restricted chart is not used by the AI)"
