"""Response shapes for video visits (contracts: scheduling.yaml VideoVisit and VideoVisitJoin,
portal.yaml joinMyVideoVisit; D134). Field names are the contract's camelCase (aliases)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from ..encounters.schemas import Out


class StaffRef(Out):
    id: UUID
    display_name: str


class VideoVisit(Out):
    id: UUID
    appointment_id: UUID
    encounter_id: UUID
    status: Literal["waiting", "in-progress", "ended"]
    started_at: datetime
    started_by: StaffRef
    patient_joined_at: datetime | None = None
    ended_at: datetime | None = None
    ended_by: StaffRef | None = None


class VideoVisitJoin(Out):
    domain: str
    room_name: str
    token: str
    expires_at: datetime
    role: Literal["moderator", "participant"]
