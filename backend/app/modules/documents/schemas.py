"""Request and response bodies of the Media tab and cover-sheet filing (documents.yaml, #635
W11). Names are the contract's camelCase; unknown request fields are refused."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

DocumentCategory = Literal["consent", "outside-record", "lab-report", "imaging-report",
                           "referral", "identity", "insurance", "correspondence",
                           "clinical-photo", "after-visit-summary", "other"]
CoverSheetStatus = Literal["active", "used", "expired"]
CODE_TYPED = r"^[2-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{4}-?[2-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{4}$"


def _text(max_length: int, min_length: int = 1) -> StringConstraints:
    return StringConstraints(min_length=min_length, max_length=max_length)


class Closed(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class HumanName(Out):
    family: str | None = None
    given: list[str] = []
    prefix: str | None = None
    suffix: str | None = None


class Document(Out):
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None = None
    order_id: UUID | None = None
    cover_sheet_id: UUID | None = None
    category: DocumentCategory
    title: str
    description: str | None = None
    origin: str
    status: Literal["current"] = "current"
    document_date: date
    file_id: UUID
    content_type: str
    size_bytes: int | None = None
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class DocumentList(Out):
    items: list[Document]
    next_cursor: str | None = None


class CoverSheetPatient(Out):
    id: UUID
    name: HumanName
    birth_date: date | None = None
    mrn: str
    restricted: bool


class CoverSheet(Out):
    id: UUID
    code: str
    status: CoverSheetStatus
    patient: CoverSheetPatient
    encounter_id: UUID | None = None
    order_id: UUID | None = None
    category: DocumentCategory | None = None
    file_id: UUID
    expires_at: datetime
    created_by: UUID | None = None
    created_at: datetime
    used_at: datetime | None = None
    document_id: UUID | None = None


class CoverSheetCreate(Closed):
    encounter_id: UUID | None = None
    order_id: UUID | None = None
    category: DocumentCategory | None = None


class CoverSheetLookup(Closed):
    code: Annotated[str, Field(min_length=8, max_length=9, pattern=CODE_TYPED)]


class CoverSheetFiling(Closed):
    file_id: UUID
    title: Annotated[str, _text(200)] | None = None
    description: Annotated[str, _text(1000, 0)] | None = None
    document_date: date | None = None
    category: DocumentCategory | None = None
