"""Request and response shapes for the to-do notes (contracts/openapi/modules/inbox.yaml:
TodoNoteCreate, TodoNoteUpdate, TodoNote, TodoNoteList; D128).

Field names are the contract's camelCase (aliases). Both request bodies are closed
(`additionalProperties: false`), so an unknown field is `422 validation-failed`. The text may
hold clinical words: pydantic's errors carry only the pointer and code to the client (core's
handler), never the value.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

NoteText = Annotated[str, StringConstraints(min_length=1, max_length=500)]


class Closed(BaseModel):
    """A request body the contract closes: unknown fields are refused."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Out(BaseModel):
    """A response body."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class TodoNoteCreate(Closed):
    text: NoteText = Field(repr=False)
    due_date: date | None = None


class TodoNoteUpdate(Closed):
    """JSON Merge Patch: a member left out is unchanged (``model_fields_set``); ``dueDate: null``
    clears the date; ``text`` and ``done`` can't be null."""

    text: NoteText | None = Field(default=None, repr=False)
    due_date: date | None = None
    done: bool | None = None


class TodoNote(Out):
    id: UUID
    text: str = Field(repr=False)
    due_date: date | None = None
    done: bool
    created_at: datetime
    updated_at: datetime
    version: str


class TodoNoteList(Out):
    items: list[TodoNote]
    next_cursor: str | None = None
