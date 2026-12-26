"""The structured part of a procedure note (``procedureDetails``; #635 W9): the ASA class, the
sedation, the medicines given and the signed consent.

- **Procedure notes only** (LOINC 28570-0): on any other note the details are refused.
- **JSON Merge Patch** (API_STANDARDS §8): an absent field stays, ``null`` clears it, and
  ``medicationsGiven`` is replaced whole. ``null`` for the details themselves clears them all.
- **The consent** is an active procedure consent of the same patient. A note without one can be
  signed: an emergency procedure comes before its paperwork, and the note shows the gap.

Doses are kept as typed. Nothing here checks, converts or suggests a dose.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from uuid import UUID

from app.core.errors import field_error

from . import notes_schemas as nschemas
from .service import business_rule

#: Procedure note (the ``procedure`` NoteKind).
PROCEDURE_NOTE = "28570-0"

#: Whether the ID is an active procedure consent of the note's patient.
ProcedureConsent = Callable[[UUID], Awaitable[bool]]


async def merged(type_code: str | None, stored: Mapping[str, Any] | None,
                 patch: nschemas.ProcedureDetails | None, consent: ProcedureConsent
                 ) -> dict[str, Any] | None:
    """The details to save: ``stored`` with the patch applied, or None when nothing is left.
    Raises ``422`` naming each field that is refused."""
    if patch is None:
        return None
    if type_code != PROCEDURE_NOTE:
        raise business_rule([field_error("body", "/procedureDetails", "conflicting-fields")])
    sent = patch.model_dump(mode="json", by_alias=True, exclude_unset=True)
    errors = [field_error("body", f"/procedureDetails/medicationsGiven/{i}/name", "required")
              for i, given in enumerate(patch.medications_given or []) if not given.name.strip()]
    if patch.consent_id is not None and not await consent(patch.consent_id):
        errors.append(field_error("body", "/procedureDetails/consentId", "invalid-reference"))
    if errors:
        raise business_rule(errors)
    found = {k: v for k, v in {**(stored or {}), **sent}.items() if v is not None and v != []}
    return found or None
