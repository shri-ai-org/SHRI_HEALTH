"""Therapy plans (#635 W10): the fixed rules, with no database and no I/O.

- **Status moves** (the contract's five actions): activate a draft or on-hold plan; hold an
  active one (reason required); complete an active or on-hold one; revoke a draft, active or
  on-hold one (reason required); mark any plan but an entered-in-error one entered-in-error
  (reason required). Anything else is ``409 invalid-state-transition`` with ``currentState``.
- **Activities:** a ``medication`` activity names its medicine (RxNorm, NDC or text) and may
  carry a dose, route, frequency and a linked prescription, nothing of a session; a ``session``
  names its description and may carry a count and a repeat, nothing of a medicine. A field of
  the other kind is ``422 not-allowed-value`` at its pointer.
- **Dates:** the end, when given, is on or after the start (``422 /end out-of-range``).

A plan never orders, stops or sends a medicine (D97, D99): nothing here touches a prescription.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.core.errors import Conflict

from . import service
from . import therapy_plan_schemas as ts

ACTIVATE, HOLD, COMPLETE, REVOKE, ENTER_IN_ERROR = (
    "activate", "hold", "complete", "revoke", "entered-in-error")


@dataclass(frozen=True)
class Move:
    to: str
    allowed_from: frozenset[str]
    reason_required: bool


MOVES: dict[str, Move] = {
    ACTIVATE: Move("active", frozenset({"draft", "on-hold"}), False),
    HOLD: Move("on-hold", frozenset({"active"}), True),
    COMPLETE: Move("completed", frozenset({"active", "on-hold"}), False),
    REVOKE: Move("revoked", frozenset({"draft", "active", "on-hold"}), True),
    ENTER_IN_ERROR: Move("entered-in-error",
                         frozenset({"draft", "active", "on-hold", "completed", "revoked"}), True),
}

_MEDICATION_ONLY = ("medication", "dose", "route", "frequency", "prescription_id")
_SESSION_ONLY = ("description", "session_count", "repeat_every")
_POINTER = {"prescription_id": "prescriptionId", "session_count": "sessionCount",
            "repeat_every": "repeatEvery"}


def move(action: str, current: str, reason: str | None) -> Move:
    """The move ``action`` makes from ``current``, or the contract's refusal."""
    rule = MOVES[action]
    if rule.reason_required and (reason is None or not reason.strip()):
        raise service.invalid("/reason", "required")
    if current not in rule.allowed_from:
        raise Conflict(code="invalid-state-transition", currentState=current)
    return rule


def editable(current: str) -> None:
    """Only a draft changes through PATCH; the rest change only through their actions."""
    if current != "draft":
        raise Conflict(code="invalid-state-transition", currentState=current)


def check_dates(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise service.invalid("/end", "out-of-range")


def check_activities(activities: Sequence[ts.TherapyPlanActivityIn],
                     pointer: str = "/activities") -> None:
    for i, a in enumerate(activities):
        at = f"{pointer}/{i}"
        if a.kind == "medication":
            if a.medication is None:
                raise service.invalid(f"{at}/medication", "required")
            service.drug_in(a.medication, f"{at}/medication")  # RxNorm, NDC or text
            wrong: tuple[str, ...] = _SESSION_ONLY
        else:
            if a.description is None or not a.description.strip():
                raise service.invalid(f"{at}/description", "required")
            wrong = _MEDICATION_ONLY
        for name in wrong:
            if getattr(a, name) is not None:
                raise service.invalid(f"{at}/{_POINTER.get(name, name)}", "not-allowed-value")
