"""`aiChartAnswerId` on a new order or referral (D127, #492's contract): the Copilot answer whose
suggested action the draft confirms. The suggestion is never an action on its own: the clinician
creates the draft, and only MD and APP may confirm one.

- **Who:** a caller who is neither MD nor APP gets `403 permission-denied`, even with
  `orders:create` (RN and MA see suggestions but don't confirm them).
- **Which answer:** it must be the caller's own (`admin.ai_request.user_id`) and about the same
  patient (`admin.ai_suggestion.patient_id`), in this clinic (row-level security); anything else
  is `422 validation-failed` at `/aiChartAnswerId`, the same for an unknown answer.
- **Kept as provenance:** the audit row records that the draft confirms an AI suggestion. A
  column on the order itself is Anand's to add (#85); until then the audit row is the record.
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
        raise ValidationFailed(errors=[field_error("body", POINTER, "invalid")])
