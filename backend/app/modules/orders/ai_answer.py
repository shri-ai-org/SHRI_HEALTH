"""`aiChartAnswerId` on a new order or referral (D127, #492's contract): the Copilot answer whose
suggested action the draft confirms. The suggestion is never an action on its own: the clinician
creates the draft, and only MD and APP may confirm one.

- **Who:** a caller who is neither MD nor APP gets `403 permission-denied`, even with
  `orders:create` (RN and MA see suggestions but don't confirm them).
- **Which answer:** it must be the caller's own (`admin.ai_request.user_id`) and about the same
  patient (`admin.ai_suggestion.patient_id`), in this clinic (row-level security); anything else
  is `422 validation-failed` at `/aiChartAnswerId`, the same for an unknown answer.
- **Kept as provenance:** `keep()` stores the answer on the new draft. **STAND-IN** until
  Anand's column lands (#85: `ext_ai_chart_answer_id`, a nullable uuid referencing the answer,
  same clinic, on `clinical.service_request`, which holds orders and referrals): it writes
  nothing yet, and the audit row records that the draft confirms an AI suggestion. When the
  column exists, `COLUMN_READY` turns on and nothing else changes.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Forbidden, ValidationFailed, field_error

MAY_CONFIRM = frozenset({"MD", "APP"})
POINTER = "/aiChartAnswerId"
AUDIT_REASON = "confirms-ai-suggestion"

_ANSWER = text(
    "SELECT s.patient_id, r.user_id FROM admin.ai_suggestion s "
    "JOIN admin.ai_request r ON r.id = s.ai_request_id WHERE s.id = :id")


async def confirm(db: AsyncSession, user: CurrentUser, answer_id: UUID,
                  patient_id: UUID) -> None:
    """Raises unless `user` may confirm `answer_id` for `patient_id` (see the module docstring)."""
    if not user.roles & MAY_CONFIRM:
        raise Forbidden("Only MD and APP may confirm a suggested action")
    row = (await db.execute(_ANSWER, {"id": answer_id})).first()
    if row is None or row.user_id != user.id or row.patient_id != patient_id:
        raise ValidationFailed(errors=[field_error("body", POINTER, "invalid-reference")])


#: Anand's column (#85); False until his migration lands, so nothing is written to it yet.
COLUMN_READY = False
_KEEP = text("UPDATE clinical.service_request SET ext_ai_chart_answer_id = :answer "
             "WHERE id = :id")


async def keep(db: AsyncSession, record_id: UUID, answer_id: UUID) -> None:
    """Stores `answer_id` on the new order or referral, in the request's transaction."""
    if COLUMN_READY:
        await db.execute(_KEEP, {"id": record_id, "answer": answer_id})
