"""Therapy plans (#635 W10, D142; contract #827, `medications.yaml`): the request and response
shapes. Camel-case on the wire, as the rest of this module."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from .schemas import Closed, CodeableConcept, Out, _text

TherapyPlanStatus = Literal["draft", "active", "on-hold", "completed", "revoked",
                            "entered-in-error"]
ActivityKind = Literal["medication", "session"]
RepeatUnit = Literal["day", "week"]
Title = Annotated[str, _text(200, min_length=1)]
Note = Annotated[str, _text(2000)]
Reason = Annotated[str, _text(500, min_length=1)]
Short = Annotated[str, _text(100, min_length=1)]


class TherapyPlanRepeat(Closed):
    value: Annotated[int, Field(ge=1, le=52)]
    unit: RepeatUnit


class TherapyPlanRepeatOut(Out):
    value: int
    unit: RepeatUnit


class TherapyPlanActivityIn(Closed):
    """One activity as sent. `id` is read-only in the contract: an ID sent is ignored (a new
    list replaces the old one)."""

    id: UUID | None = None
    kind: ActivityKind
    medication: CodeableConcept | None = None
    dose: Short | None = None
    route: Short | None = None
    frequency: Short | None = None
    prescription_id: UUID | None = None
    description: Annotated[str, _text(500, min_length=1)] | None = None
    session_count: Annotated[int, Field(ge=1, le=365)] | None = None
    repeat_every: TherapyPlanRepeat | None = None


class TherapyPlanActivity(Out):
    id: UUID
    kind: ActivityKind
    medication: CodeableConcept | None = None
    dose: str | None = None
    route: str | None = None
    frequency: str | None = None
    prescription_id: UUID | None = None
    description: str | None = None
    session_count: int | None = None
    repeat_every: TherapyPlanRepeatOut | None = None


Activities = Annotated[list[TherapyPlanActivityIn], Field(min_length=1, max_length=50)]


class TherapyPlanCreate(Closed):
    encounter_id: UUID | None = None
    title: Title
    start: date
    end: date | None = None
    note: Note | None = None
    activities: Activities


class TherapyPlanPatch(Closed):
    """Only the fields given change; `activities` replaces the whole list (minProperties 1,
    checked by the route)."""

    title: Title | None = None
    start: date | None = None
    end: date | None = None
    note: Note | None = None
    activities: Activities | None = None


class TherapyPlanStatusChange(Closed):
    reason: Reason | None = None


class TherapyPlanEnteredInError(Closed):
    reason: Reason


class TherapyPlan(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    title: str
    status: TherapyPlanStatus
    status_reason: str | None = None
    start: date
    end: date | None = None
    note: str | None = None
    activities: list[TherapyPlanActivity]
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class TherapyPlanList(Out):
    items: list[TherapyPlan]
    next_cursor: str | None = None
