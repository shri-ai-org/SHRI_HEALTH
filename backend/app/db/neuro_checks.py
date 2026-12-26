"""When a visit's next neuro check is due (#635 W8, contract #668): read-only, for the encounters
service's ``getNeuroChecks``.

A neuro-check order is a signed ServiceRequest of the visit with ``ext_repeat_minutes`` set (15,
20, 30 or 60). A change of interval ends the order and signs a new one, so the orders are the
history; a stopped one is revoked with its reason. A recorded NIHSS or GCS entry of the visit
(a pending or final ``survey`` Observation with the total's LOINC code) counts as a check, so
a medical assistant's pending entry moves the timer at once (#670).

**When it's due:** the last check plus the interval; at once when there's no check yet; and never
earlier than when the current order was signed. It is overdue 10 minutes after that. Whether that
is ``waiting``, ``late`` or ``overdue`` against the server's clock is the service's call.

Takes the request's session; writes nothing; the caller checks the chart first (D37).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: The assessments that count as a neuro check: the NIHSS and GCS totals (LOINC).
CHECK_CODES = ("72089-6", "9269-2")
#: A check turns red this long after it was due (the contract's ``overdueAt``).
OVERDUE_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class NeuroCheckDue:
    order_id: uuid.UUID
    interval_minutes: int
    ordered_at: datetime
    last_check_at: datetime | None
    next_due_at: datetime
    overdue_at: datetime


async def neuro_check_due(db: AsyncSession, encounter_id: uuid.UUID) -> NeuroCheckDue | None:
    """The visit's current neuro-check order (active, signed, with an interval) and when its
    next check is due; None when none is active (not ordered, or stopped)."""
    order = (await db.execute(text(
        "SELECT id, ext_repeat_minutes, coalesce(ext_signed_at, authored_on) AS ordered_at "
        "FROM clinical.service_request WHERE encounter_id = :e AND status = 'active' "
        "AND ext_repeat_minutes IS NOT NULL "
        "ORDER BY coalesce(ext_signed_at, authored_on) DESC, id LIMIT 1"),
        {"e": encounter_id})).one_or_none()
    if order is None:
        return None
    last = (await db.execute(text(
        "SELECT max(o.effective_date_time) FROM clinical.observation o "
        "WHERE o.encounter_id = :e AND o.status IN ('preliminary', 'final') "
        "AND o.code_code = ANY(:codes) "
        "AND EXISTS (SELECT 1 FROM clinical.observation_category k "
        "            WHERE k.observation_id = o.id AND k.category_code = 'survey')"),
        {"e": encounter_id, "codes": list(CHECK_CODES)})).scalar_one()
    interval = timedelta(minutes=order.ext_repeat_minutes)
    due = order.ordered_at if last is None else max(last + interval, order.ordered_at)
    return NeuroCheckDue(order_id=order.id, interval_minutes=order.ext_repeat_minutes,
                         ordered_at=order.ordered_at, last_check_at=last, next_due_at=due,
                         overdue_at=due + OVERDUE_AFTER)
