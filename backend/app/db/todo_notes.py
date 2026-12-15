"""The signed-in user's to-do notes (D128; #508's listTodoNotes, createTodoNote and
updateTodoNote; migration 0037).

The helpers take the ``AsyncSession`` that ``tenant_db`` gives the endpoint and never commit, as
``fhir_store``'s do. The owner is always ``app.current_user_id``, never an argument: the
database's RESTRICTIVE policy ``owner_only`` shows shri_app the signed-in user's notes only, so
another user's note is not found (the contract's ``404``), and a session with no user sees none
and can add none.

The text may hold clinical words: nothing here logs it, puts it in an exception or shows it in
a ``repr``.

- ``list_todo_notes(db, done=False, limit=50, offset=0)``: open notes by due date (those with
  none last), then oldest first; done notes most recently ticked off first; ``done=None`` gives
  both, open first. One page, with the next offset or ``None`` on the last page.
- ``create_todo_note(db, text, due_date=None)``: ``TooManyOpenNotes`` past 200 open notes.
- ``update_todo_note(db, note_id, changes, if_version=)``: ``StaleVersion(current)`` when
  ``if_version`` isn't the note's version (``412``), ``ResourceNotFound`` for a note the user
  can't see. Ticking off sets ``done_at`` (the database's ``now()``), reopening clears it. A
  change that changes nothing writes nothing, so the version stays.

``version`` is the integer the database bumps on every update; the API sends it as ``W/"n"``.
The text is stored trimmed: 1 to 500 characters, else ``InvalidInput`` at ``field="text"``.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, cast

from sqlalchemy import Table, case, func, insert, select, update
from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.fhir_store import (
    UNSET,
    InvalidInput,
    ResourceNotFound,
    StaleVersion,
    _Unset,
)
from app.db.models.admin.practice import TodoNote as TodoNoteRow

__all__ = [
    "MAX_OPEN_NOTES", "MAX_PAGE_SIZE", "MAX_TEXT_LENGTH", "UNSET", "InvalidInput",
    "ResourceNotFound", "StaleVersion", "TodoNote", "TodoNoteChanges", "TodoNotePage",
    "TooManyOpenNotes", "create_todo_note", "list_todo_notes", "update_todo_note",
]

MAX_TEXT_LENGTH = 500      # the contract's maxLength; the column is VARCHAR(500)
MAX_OPEN_NOTES = 200       # createTodoNote's 422 business-rule-violation
MAX_PAGE_SIZE = 100        # the shared Limit parameter (D111)

_TABLE = cast(Table, TodoNoteRow.__table__)
_T = _TABLE.c
_COLUMNS = (_T.id, _T.text, _T.due_date, _T.done, _T.created_at, _T.updated_at, _T.version)


class TooManyOpenNotes(InvalidInput):
    """The user already has ``MAX_OPEN_NOTES`` open notes: createTodoNote's ``422
    business-rule-violation``."""

    def __init__(self) -> None:
        super().__init__(f"more than {MAX_OPEN_NOTES} open notes")


@dataclass(frozen=True)
class TodoNote:
    """The contract's ``TodoNote``. ``text`` is left out of the ``repr``, so logging the object
    never logs the note."""
    id: uuid.UUID
    text: str = field(repr=False)
    due_date: date | None
    done: bool
    created_at: datetime
    updated_at: datetime
    version: int


@dataclass(frozen=True)
class TodoNotePage:
    items: tuple[TodoNote, ...]
    next_offset: int | None      # None on the last page


@dataclass(frozen=True)
class TodoNoteChanges:
    """The contract's ``TodoNoteUpdate`` (JSON Merge Patch): a field left ``UNSET`` is not
    changed; ``due_date=None`` clears the date. ``text`` and ``done`` can't be cleared."""
    text: str | _Unset = field(default=UNSET, repr=False)
    due_date: date | None | _Unset = UNSET
    done: bool | _Unset = UNSET


def _note(row: Any) -> TodoNote:
    return TodoNote(id=row.id, text=row.text, due_date=row.due_date, done=row.done,
                    created_at=row.created_at, updated_at=row.updated_at, version=row.version)


def _clean_text(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise InvalidInput("the note is blank", field="text")
    if len(cleaned) > MAX_TEXT_LENGTH:
        raise InvalidInput(f"the note is longer than {MAX_TEXT_LENGTH} characters", field="text")
    return cleaned


async def _current_user(db: AsyncSession) -> uuid.UUID | None:
    """The signed-in user, or None in a system session, which has no notes: a read finds none
    and a write is refused (the database would refuse it too)."""
    value = (await db.execute(sql_text(
        "SELECT NULLIF(current_setting('app.current_user_id', true), '')"))).scalar_one()
    if not value:
        return None
    return uuid.UUID(value)


async def list_todo_notes(db: AsyncSession, *, done: bool | None = False, limit: int = 50,
                          offset: int = 0) -> TodoNotePage:
    """One page of the signed-in user's notes: open ones (``done=False``, the contract's
    default), done ones (``True``) or both (``None``, open first)."""
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise InvalidInput(f"limit must be 1 to {MAX_PAGE_SIZE}", field="limit")
    if offset < 0:
        raise InvalidInput("the offset is negative", field="cursor")
    user = await _current_user(db)
    if user is None:
        return TodoNotePage(items=(), next_offset=None)
    query = select(*_COLUMNS).where(_T.user_id == user)
    open_order = (_T.due_date.asc().nulls_last(), _T.created_at, _T.id)
    if done is None:
        query = query.order_by(_T.done, case((_T.done.is_(False), _T.due_date)).asc().nulls_last(),
                               _T.done_at.desc().nulls_last(), _T.created_at, _T.id)
    elif done:
        query = query.where(_T.done.is_(True)).order_by(_T.done_at.desc(), _T.id)
    else:
        query = query.where(_T.done.is_(False)).order_by(*open_order)
    rows = (await db.execute(query.limit(limit + 1).offset(offset))).all()
    more = len(rows) > limit
    return TodoNotePage(items=tuple(_note(r) for r in rows[:limit]),
                        next_offset=offset + limit if more else None)


async def create_todo_note(db: AsyncSession, text: str, due_date: date | None = None
                           ) -> TodoNote:
    """A new open note of the signed-in user, version 1."""
    cleaned = _clean_text(text)
    user = await _current_user(db)
    if user is None:
        raise ResourceNotFound
    # One writer at a time per user, so two concurrent adds can't both pass the count.
    await db.execute(sql_text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                     {"k": f"todo_note:{user}"})
    open_count = (await db.execute(select(func.count()).where(
        _T.user_id == user, _T.done.is_(False)))).scalar_one()
    if open_count >= MAX_OPEN_NOTES:
        raise TooManyOpenNotes
    row = (await db.execute(
        insert(_TABLE)
        .values(id=uuid.uuid4(), user_id=user, text=cleaned, due_date=due_date,
                tenant_id=sql_text(
                    "NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"))
        .returning(*_COLUMNS))).one()
    return _note(row)


async def update_todo_note(db: AsyncSession, note_id: uuid.UUID, changes: TodoNoteChanges, *,
                           if_version: int) -> TodoNote:
    """Changes the text or due date, or ticks the note off or reopens it."""
    values: dict[str, Any] = {}
    if not isinstance(changes.text, _Unset):
        values["text"] = _clean_text(changes.text)
    if not isinstance(changes.due_date, _Unset):
        values["due_date"] = changes.due_date
    if not isinstance(changes.done, _Unset):
        values["done"] = changes.done
    if not values:
        raise InvalidInput("nothing to change")
    current = (await db.execute(
        select(*_COLUMNS).where(_T.id == note_id).with_for_update())).one_or_none()
    if current is None:
        raise ResourceNotFound
    if current.version != if_version:
        raise StaleVersion(current.version)
    values = {k: v for k, v in values.items() if getattr(current, k) != v}
    if not values:
        return _note(current)
    if "done" in values:
        values["done_at"] = func.now() if values["done"] else None
    row = (await db.execute(
        update(_TABLE).where(_T.id == note_id).values(**values)
        .returning(*_COLUMNS))).one()
    return _note(row)
