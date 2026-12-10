"""Rules for the to-do notes (listTodoNotes, createTodoNote, updateTodoNote; D128, #508).

- **Versions.** A note's ``version`` is the database's counter, sent in the body as ``W/"n"``
  (the contract's examples) and in the ``ETag`` header as the strong ``"n"`` (API_STANDARDS §11).
  ``If-Match`` takes either form, since a client may copy either; anything else is ``412``, a
  missing one ``428``. A stale one is ``412`` with the current ``ETag``.
- **Pages.** The cursor is opaque base64url of the list (open or done) and an offset, as the
  other offset-paged lists do until core's encrypted cursors (T22) land. It carries no note
  content; a cursor from the other list, or anything else, is ``400 invalid-cursor``.
- **Privacy.** The text may hold clinical words: no error or log line here carries it.
"""

from __future__ import annotations

import base64
import binascii
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    InvalidCursor,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
    ValidationFailed,
    field_error,
)
from app.db.todo_notes import (
    UNSET,
    InvalidInput,
    ResourceNotFound,
    StaleVersion,
    TodoNote,
    TodoNoteChanges,
    TooManyOpenNotes,
)

from . import schemas
from .repository import TodoNoteRepository

COLLECTION = "/api/v1/me/todo-notes"


def etag(version: int) -> str:
    """The strong ETag header (API_STANDARDS §11)."""
    return f'"{version}"'


def body_version(version: int) -> str:
    """The body's ``version``, as the contract shows it."""
    return f'W/"{version}"'


def if_match_version(header: str | None) -> int:
    """The version ``If-Match`` names, as ``"n"`` or ``W/"n"``; 428 without one, 412 otherwise."""
    if header is None:
        raise PreconditionRequired()
    value = header.strip().removeprefix("W/")
    if value.startswith('"') and value.endswith('"') and value[1:-1].isdigit():
        return int(value[1:-1])
    raise PreconditionFailed()


def encode_cursor(done: bool, offset: int) -> str:
    raw = f"{'d' if done else 'o'}:{offset}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, done: bool) -> int:
    if cursor is None:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError) as bad:
        raise InvalidCursor() from bad
    kind, _, number = raw.partition(":")
    if kind != ("d" if done else "o") or not number.isdigit():
        raise InvalidCursor()
    return int(number)


def location(note_id: UUID) -> str:
    return f"{COLLECTION}/{note_id}"


def _out(note: TodoNote) -> schemas.TodoNote:
    return schemas.TodoNote(id=note.id, text=note.text, due_date=note.due_date, done=note.done,
                            created_at=note.created_at, updated_at=note.updated_at,
                            version=body_version(note.version))


def _refused(error: InvalidInput) -> ValidationFailed:
    """A storage refusal as the contract's 422; the reason names the rule, never the text."""
    if isinstance(error, TooManyOpenNotes):
        return ValidationFailed(error.reason, code="business-rule-violation")
    pointer = f"/{error.field}" if error.field else ""
    return ValidationFailed(error.reason, errors=[field_error("body", pointer, "invalid-format")])


async def list_notes(db: AsyncSession, repo: TodoNoteRepository, *, done: bool, limit: int,
                     cursor: str | None) -> schemas.TodoNoteList:
    offset = decode_cursor(cursor, done)
    page = await repo.list_notes(db, done=done, limit=limit, offset=offset)
    next_cursor = None if page.next_offset is None else encode_cursor(done, page.next_offset)
    return schemas.TodoNoteList(items=[_out(n) for n in page.items], next_cursor=next_cursor)


async def create_note(db: AsyncSession, repo: TodoNoteRepository, body: schemas.TodoNoteCreate
                      ) -> tuple[schemas.TodoNote, int]:
    try:
        note = await repo.create_note(db, body.text, body.due_date)
    except InvalidInput as refused:
        raise _refused(refused) from None
    except ResourceNotFound:  # a session with no user has no notes and can add none
        raise NotFound("To-do note not found") from None
    return _out(note), note.version


async def update_note(db: AsyncSession, repo: TodoNoteRepository, note_id: UUID,
                      body: schemas.TodoNoteUpdate, if_match: str | None
                      ) -> tuple[schemas.TodoNote, int]:
    """JSON Merge Patch: at least one member; ``text`` and ``done`` can't be null, ``dueDate``
    null clears the date."""
    given = body.model_fields_set
    if not given:
        raise ValidationFailed(errors=[field_error("body", "", "required")])
    nulls = sorted(f for f in given & {"text", "done"} if getattr(body, f) is None)
    if nulls:
        fields = schemas.TodoNoteUpdate.model_fields
        raise ValidationFailed(errors=[field_error("body", f"/{fields[f].alias}", "invalid-type")
                                       for f in nulls])
    expected = if_match_version(if_match)
    changes = TodoNoteChanges(
        text=body.text if "text" in given and body.text is not None else UNSET,
        due_date=body.due_date if "due_date" in given else UNSET,
        done=body.done if "done" in given and body.done is not None else UNSET)
    try:
        note = await repo.update_note(db, note_id, changes, if_version=expected)
    except ResourceNotFound:
        raise NotFound("To-do note not found") from None
    except StaleVersion as stale:
        raise PreconditionFailed(headers={"ETag": etag(stale.current_version)}) from None
    except InvalidInput as refused:
        raise _refused(refused) from None
    return _out(note), note.version
