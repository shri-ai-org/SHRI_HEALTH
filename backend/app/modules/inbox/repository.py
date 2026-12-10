"""Data access for the to-do notes: the storage helpers in ``app.db.todo_notes`` (migration 0037)
behind a small interface, so the route tests can run on an in-memory fake.

The owner is never an argument: the database's RESTRICTIVE ``owner_only`` policy shows shri_app
only the signed-in user's notes (``app.current_user_id``, set by ``tenant_db``).
"""

from __future__ import annotations

from datetime import date
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import todo_notes
from app.db.todo_notes import TodoNote, TodoNoteChanges, TodoNotePage


class TodoNoteRepository(Protocol):
    async def list_notes(self, db: AsyncSession, *, done: bool, limit: int,
                         offset: int) -> TodoNotePage: ...

    async def create_note(self, db: AsyncSession, text: str,
                          due_date: date | None) -> TodoNote: ...

    async def update_note(self, db: AsyncSession, note_id: UUID, changes: TodoNoteChanges, *,
                          if_version: int) -> TodoNote: ...


class SqlTodoNoteRepository:
    async def list_notes(self, db: AsyncSession, *, done: bool, limit: int,
                         offset: int) -> TodoNotePage:
        return await todo_notes.list_todo_notes(db, done=done, limit=limit, offset=offset)

    async def create_note(self, db: AsyncSession, text: str, due_date: date | None) -> TodoNote:
        return await todo_notes.create_todo_note(db, text, due_date)

    async def update_note(self, db: AsyncSession, note_id: UUID, changes: TodoNoteChanges, *,
                          if_version: int) -> TodoNote:
        return await todo_notes.update_todo_note(db, note_id, changes, if_version=if_version)
