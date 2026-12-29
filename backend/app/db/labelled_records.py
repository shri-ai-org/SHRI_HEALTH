"""Who may see a chart record that carries a sensitivity label (``app.core.sensitivity``'s
``SENSITIVE_LABELS``), for the chart reads in this package: history search
(``history_search``), the care-gap list (``care_gaps``) and the timeline's lab results and
series (``timeline``).

``sees_label`` is the one place that decides it, per patient and label: a user on the patient's
care team (D37; a current membership, as core's chart check reads it), except for the labels
no chart read opens (``NEVER_OPENED``: PSY, SUD and ETH), which no one sees there, the care team
included. A record carrying a label the user may not see is left out as if it weren't there.

The chart check itself (``ensure_chart_access``: 404, or 403 break-glass for a restricted chart)
stays the caller's, as for any chart read. Reads only; writes nothing and never commits.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.sensitivity import NEVER_OPENED, SENSITIVE_LABELS

_CARE_TEAM = text("""
SELECT EXISTS (
  SELECT 1 FROM admin.care_team_member m
  LEFT JOIN admin.app_user u ON u.practitioner_id = m.practitioner_id
  WHERE m.patient_id = :patient_id
    AND (m.user_id = :user_id OR u.id = :user_id)
    AND m.period_start <= current_date
    AND (m.period_end IS NULL OR m.period_end >= current_date))""")


async def _on_care_team(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID) -> bool:
    return bool((await db.execute(_CARE_TEAM, {"patient_id": patient_id,
                                               "user_id": user.id})).scalar_one())


async def sees_label(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID,
                     label: str) -> bool:
    """Whether the user may see this patient's records that carry ``label``, a sensitivity
    label (the caller has checked the chart). Never for PSY, SUD or ETH."""
    return label not in NEVER_OPENED and await _on_care_team(db, user, patient_id)


async def hidden_labels(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID,
                        found: Iterable[str]) -> tuple[str, ...]:
    """The sensitivity labels a read of this patient's chart leaves out for this user: all of
    them, but those among ``found`` (the labels the read's records carry) that ``sees_label``
    opens. Asks once per label found."""
    present = set(found)
    opened = {label for label in SENSITIVE_LABELS
              if label in present and await sees_label(db, user, patient_id, label)}
    return tuple(label for label in SENSITIVE_LABELS if label not in opened)
