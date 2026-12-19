"""The facility side of the care-gap list (SECURITY_MODEL §5.1, D37, D127 rule 1): which records a
gap cites were made on a visit at a facility that isn't the user's, and whether the patient has
such a visit. Read through the request's session, so the clinic's row-level security applies.
The same queries as the visit page's overview (#698), which can use these once both are in."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: The record types ``admin.care_gaps()`` cites (``app.db.care_gaps.RecordRef``).
VISIT_BOUND = ("Condition", "Observation", "Procedure", "Immunization")

# Of the given records, those made on a visit whose facility is not one of the given ones (or a
# visit with no facility). A record with no visit is the patient's own, read clinic-wide.
_OUTSIDE = text("""
SELECT r.id
  FROM (SELECT id, encounter_id FROM clinical.condition WHERE id = ANY(CAST(:ids AS uuid[]))
        UNION ALL
        SELECT id, encounter_id FROM clinical.observation WHERE id = ANY(CAST(:ids AS uuid[]))
        UNION ALL
        SELECT id, encounter_id FROM clinical.procedure WHERE id = ANY(CAST(:ids AS uuid[]))
        UNION ALL
        SELECT id, encounter_id FROM clinical.immunization WHERE id = ANY(CAST(:ids AS uuid[]))
       ) r
  JOIN clinical.encounter e ON e.id = r.encounter_id
 WHERE NOT coalesce(e.ext_facility_id = ANY(CAST(:facilities AS uuid[])), false)
""")
# Whether the patient has a visit at a facility not among the given ones (or with no facility).
_VISIT_ELSEWHERE = text("""
SELECT EXISTS (SELECT 1 FROM clinical.encounter e
                WHERE e.subject_patient_id = :patient
                  AND NOT coalesce(e.ext_facility_id = ANY(CAST(:facilities AS uuid[])), false))
""")


async def records_outside(db: AsyncSession, ids: Sequence[UUID], facilities: Sequence[UUID]
                          ) -> set[UUID]:
    """Which of ``ids`` were made on a visit outside ``facilities``."""
    if not ids:
        return set()
    rows = await db.execute(_OUTSIDE, {"ids": list(ids), "facilities": list(facilities)})
    return {r[0] for r in rows}


async def visit_elsewhere(db: AsyncSession, patient_id: UUID, facilities: Sequence[UUID]
                          ) -> bool:
    """Whether the patient has a visit outside ``facilities``."""
    found = await db.execute(_VISIT_ELSEWHERE, {"patient": patient_id,
                                                "facilities": list(facilities)})
    return bool(found.scalar_one())
