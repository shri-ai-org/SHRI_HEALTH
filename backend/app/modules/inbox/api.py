"""Inbox API (contracts/openapi/modules/inbox.yaml): the signed-in user's to-do notes (D128,
#508): `listTodoNotes`, `createTodoNote` and `updateTodoNote`, on the storage of migration 0037.

Each route's operation_id is the contract's operationId, with require() on its x-permission
(`todo-notes:read|create|update`, held by the roles that hold `inbox:*`) as the first
dependency, so a caller without it gets 401 or 403 before anything else is resolved, an invalid
cursor included. Core does the rest of what the contract asks around the endpoint: `tenant_db`
sets the user the database's `owner_only` policy reads, claims an optional Idempotency-Key on
create (x-idempotency) and writes the x-audit rows with the change. A user only ever sees their
own notes: another user's note is `404`.

The staff inbox's own operations (#476: items, their threads, replies and new messages) are in
``items_api``, whose routes this router includes.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require, tenant_db

from . import schemas, service
from .items_api import router as items_router
from .repository import SqlTodoNoteRepository, TodoNoteRepository

router = APIRouter(tags=["inbox"])
router.include_router(items_router)


def repository() -> TodoNoteRepository:
    return SqlTodoNoteRepository()


Repo = Annotated[TodoNoteRepository, Depends(repository)]
DB = Annotated[AsyncSession, Depends(tenant_db)]
NotesRead = Annotated[CurrentUser, Depends(require("todo-notes:read"))]
NotesCreate = Annotated[CurrentUser, Depends(require("todo-notes:create"))]
NotesUpdate = Annotated[CurrentUser, Depends(require("todo-notes:update"))]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]
TodoNoteId = Annotated[UUID, Path(alias="todoNoteId")]


@router.get("/me/todo-notes", operation_id="listTodoNotes", response_model=schemas.TodoNoteList,
            response_model_exclude_none=True)
async def list_todo_notes(user: NotesRead, db: DB, repo: Repo, limit: Limit = 25,
                          cursor: Cursor = None, done: bool = False) -> schemas.TodoNoteList:
    return await service.list_notes(db, repo, done=done, limit=limit, cursor=cursor)


@router.post("/me/todo-notes", operation_id="createTodoNote",
             status_code=status.HTTP_201_CREATED, response_model=schemas.TodoNote,
             response_model_exclude_none=True)
async def create_todo_note(user: NotesCreate, body: schemas.TodoNoteCreate, response: Response,
                           db: DB, repo: Repo) -> schemas.TodoNote:
    note, version = await service.create_note(db, repo, body)
    await db.commit()
    response.headers["Location"] = service.location(note.id)
    response.headers["ETag"] = service.etag(version)
    return note


@router.patch("/me/todo-notes/{todoNoteId}", operation_id="updateTodoNote",
              response_model=schemas.TodoNote, response_model_exclude_none=True)
async def update_todo_note(user: NotesUpdate, todo_note_id: TodoNoteId,
                           body: schemas.TodoNoteUpdate, response: Response, db: DB, repo: Repo,
                           if_match: IfMatch = None) -> schemas.TodoNote:
    note, version = await service.update_note(db, repo, todo_note_id, body, if_match)
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    return note
