"""The to-do note routes (listTodoNotes, createTodoNote, updateTodoNote; D128, #508) with an
in-memory repository in place of the SQL one and of tenant_db, and a client per development user
(X-Dev-User; core/deps.py). test_todo_notes_live.py covers the real storage, row-level security
and audit. Every note is synthetic.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.deps import CurrentUser, current_user, tenant_db
from app.db.todo_notes import (
    MAX_OPEN_NOTES,
    UNSET,
    InvalidInput,
    ResourceNotFound,
    StaleVersion,
    TodoNote,
    TodoNoteChanges,
    TodoNotePage,
    TooManyOpenNotes,
)
from app.main import create_app

from .. import api, service

URL = "/api/v1/me/todo-notes"
PATCH = {"Content-Type": "application/merge-patch+json"}
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@dataclass
class FakeSession:
    user_id: UUID


@dataclass
class FakeRepository:
    """Each user's own notes, as the database's owner_only policy shows them; open notes by due
    date (none last), done ones after."""

    notes: dict[UUID, dict[UUID, TodoNote]] = field(default_factory=dict)

    def _mine(self, db: Any) -> dict[UUID, TodoNote]:
        return self.notes.setdefault(db.user_id, {})

    async def list_notes(self, db: Any, *, done: bool, limit: int, offset: int) -> TodoNotePage:
        rows = sorted((n for n in self._mine(db).values() if n.done is done),
                      key=lambda n: (n.due_date is None, n.due_date or date.min, n.created_at))
        page = rows[offset:offset + limit + 1]
        more = len(page) > limit
        return TodoNotePage(items=tuple(page[:limit]),
                            next_offset=offset + limit if more else None)

    async def create_note(self, db: Any, text: str, due_date: date | None) -> TodoNote:
        if not text.strip():
            raise InvalidInput("the note is blank", field="text")
        if sum(1 for n in self._mine(db).values() if not n.done) >= MAX_OPEN_NOTES:
            raise TooManyOpenNotes
        note = TodoNote(id=uuid4(), text=text.strip(), due_date=due_date, done=False,
                        created_at=T0, updated_at=T0, version=1)
        self._mine(db)[note.id] = note
        return note

    async def update_note(self, db: Any, note_id: UUID, changes: TodoNoteChanges, *,
                          if_version: int) -> TodoNote:
        current = self._mine(db).get(note_id)
        if current is None:
            raise ResourceNotFound
        if current.version != if_version:
            raise StaleVersion(current.version)
        values = {k: v for k, v in vars(changes).items() if v is not UNSET}
        if "text" in values and not str(values["text"]).strip():
            raise InvalidInput("the note is blank", field="text")
        if all(getattr(current, k) == v for k, v in values.items()):
            return current
        changed = replace(current, **values, version=current.version + 1)
        self._mine(db)[note_id] = changed
        return changed


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def app(repo: FakeRepository) -> Iterator[FastAPI]:
    application = create_app(Settings(environment="test", auth_mode="dev_header"))

    async def fake_db(user: CurrentUser = Depends(current_user)) -> Any:
        class Session(FakeSession):
            async def commit(self) -> None:
                return None
        return Session(user.id)

    application.dependency_overrides[tenant_db] = fake_db
    application.dependency_overrides[api.repository] = lambda: repo
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def as_user(app: FastAPI) -> Callable[[str], TestClient]:
    def client(name: str) -> TestClient:
        c = TestClient(app, raise_server_exceptions=False)
        c.headers["X-Dev-User"] = name
        return c
    return client


def _add(as_user: Callable[[str], TestClient], who: str = "md", **body: Any) -> dict[str, Any]:
    created = as_user(who).post(URL, json={"text": "Call the lab", **body})
    assert created.status_code == 201, created.text
    return dict(created.json())


def test_add_list_and_tick_off(as_user: Callable[[str], TestClient]) -> None:
    created = as_user("md").post(URL, json={"text": "  Call the lab  ", "dueDate": "2026-12-02"})
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["text"] == "Call the lab" and note["dueDate"] == "2026-12-02"
    assert note["done"] is False and note["version"] == 'W/"1"'
    assert created.headers["ETag"] == '"1"'
    assert created.headers["Location"] == f"{URL}/{note['id']}"

    listed = as_user("md").get(URL)
    assert listed.status_code == 200 and [n["id"] for n in listed.json()["items"]] == [note["id"]]
    assert "nextCursor" not in listed.json()

    done = as_user("md").patch(f"{URL}/{note['id']}", json={"done": True},
                               headers={**PATCH, "If-Match": created.headers["ETag"]})
    assert done.status_code == 200, done.text
    assert done.json()["done"] is True and done.headers["ETag"] == '"2"'
    assert as_user("md").get(URL).json()["items"] == []                 # open notes by default
    assert [n["id"] for n in as_user("md").get(URL, params={"done": "true"}).json()["items"]] == [
        note["id"]]


def test_the_body_version_works_as_if_match(as_user: Callable[[str], TestClient]) -> None:
    note = _add(as_user)
    changed = as_user("md").patch(f"{URL}/{note['id']}", json={"text": "Call the lab again"},
                                  headers={**PATCH, "If-Match": note["version"]})   # W/"1"
    assert changed.status_code == 200, changed.text
    assert changed.json()["text"] == "Call the lab again"


def test_a_due_date_is_cleared_with_null(as_user: Callable[[str], TestClient]) -> None:
    note = _add(as_user, dueDate="2026-12-02")
    cleared = as_user("md").patch(f"{URL}/{note['id']}", json={"dueDate": None},
                                  headers={**PATCH, "If-Match": '"1"'})
    assert cleared.status_code == 200, cleared.text
    assert "dueDate" not in cleared.json()


def test_pages_follow_the_cursor(as_user: Callable[[str], TestClient]) -> None:
    for day in range(1, 4):
        _add(as_user, dueDate=f"2026-12-0{day}")
    first = as_user("md").get(URL, params={"limit": 2})
    assert len(first.json()["items"]) == 2 and first.json()["nextCursor"]
    second = as_user("md").get(URL, params={"limit": 2, "cursor": first.json()["nextCursor"]})
    assert [n["dueDate"] for n in second.json()["items"]] == ["2026-12-03"]
    assert "nextCursor" not in second.json()
    # a cursor of the open list is not one of the done list's
    other = as_user("md").get(URL, params={"done": "true", "cursor": first.json()["nextCursor"]})
    assert other.status_code == 400 and other.json()["code"] == "invalid-cursor"


@pytest.mark.parametrize("cursor", ["bm90LWEtY3Vyc29y", "AAAA", "o"])
def test_a_bad_cursor_is_refused(as_user: Callable[[str], TestClient], cursor: str) -> None:
    refused = as_user("md").get(URL, params={"cursor": cursor})
    assert refused.status_code == 400 and refused.json()["code"] == "invalid-cursor"


def test_another_users_note_is_not_found(as_user: Callable[[str], TestClient]) -> None:
    note = _add(as_user, "md")
    assert as_user("rn").get(URL).json()["items"] == []
    other = as_user("rn").patch(f"{URL}/{note['id']}", json={"done": True},
                                headers={**PATCH, "If-Match": '"1"'})
    assert other.status_code == 404 and other.json()["code"] == "not-found"


def test_if_match_is_required_and_a_stale_one_is_refused(
        as_user: Callable[[str], TestClient]) -> None:
    note = _add(as_user)
    url = f"{URL}/{note['id']}"
    missing = as_user("md").patch(url, json={"done": True}, headers=PATCH)
    assert missing.status_code == 428 and missing.json()["code"] == "precondition-required"
    garbled = as_user("md").patch(url, json={"done": True}, headers={**PATCH, "If-Match": "one"})
    assert garbled.status_code == 412
    assert as_user("md").patch(url, json={"done": True}, headers={**PATCH, "If-Match": '"1"'}
                               ).status_code == 200
    stale = as_user("md").patch(url, json={"done": False}, headers={**PATCH, "If-Match": '"1"'})
    assert stale.status_code == 412 and stale.json()["code"] == "precondition-failed"
    assert stale.headers["ETag"] == '"2"'


@pytest.mark.parametrize(("body", "pointer"), [
    ({}, ""),
    ({"text": None}, "/text"),
    ({"done": None}, "/done"),
])
def test_an_empty_or_null_patch_is_refused(as_user: Callable[[str], TestClient],
                                           body: dict[str, Any], pointer: str) -> None:
    note = _add(as_user)
    refused = as_user("md").patch(f"{URL}/{note['id']}", json=body,
                                  headers={**PATCH, "If-Match": '"1"'})
    assert refused.status_code == 422, refused.text
    assert [e["pointer"] for e in refused.json()["errors"]] == [pointer]


@pytest.mark.parametrize("body", [
    {},
    {"text": ""},
    {"text": "x" * 501},
    {"text": "Call the lab", "owner": "someone"},
    {"text": "Call the lab", "dueDate": "tomorrow"},
])
def test_a_bad_new_note_is_refused(as_user: Callable[[str], TestClient],
                                   body: dict[str, Any]) -> None:
    refused = as_user("md").post(URL, json=body)
    assert refused.status_code == 422 and refused.json()["code"] == "validation-failed"


def test_a_blank_note_is_refused_without_echoing_it(as_user: Callable[[str], TestClient]) -> None:
    refused = as_user("md").post(URL, json={"text": "   "})
    assert refused.status_code == 422, refused.text
    assert [e["pointer"] for e in refused.json()["errors"]] == ["/text"]
    assert "   " not in refused.text.replace('"   "', "")


def test_more_than_200_open_notes_is_a_business_rule(as_user: Callable[[str], TestClient],
                                                      repo: FakeRepository) -> None:
    md = UUID("d0000000-0000-4000-8000-000000000004")
    repo.notes[md] = {n.id: n for n in (
        TodoNote(id=uuid4(), text="Note", due_date=None, done=False, created_at=T0,
                 updated_at=T0, version=1) for _ in range(MAX_OPEN_NOTES))}
    refused = as_user("md").post(URL, json={"text": "One more"})
    assert refused.status_code == 422 and refused.json()["code"] == "business-rule-violation"


@pytest.mark.parametrize("who", ["dsp", "none"])
def test_a_role_without_the_inbox_has_no_notes(as_user: Callable[[str], TestClient],
                                               who: str) -> None:
    note_id = uuid4()
    for response in (
        as_user(who).get(URL),
        as_user(who).post(URL, json={"text": "Call the lab"}),
        as_user(who).patch(f"{URL}/{note_id}", json={"done": True},
                           headers={**PATCH, "If-Match": '"1"'}),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "permission-denied"


def test_permission_comes_before_a_bad_cursor(as_user: Callable[[str], TestClient]) -> None:
    assert as_user("dsp").get(URL, params={"cursor": "AAAA"}).status_code == 403


def test_without_a_session_it_is_unauthenticated(app: FastAPI) -> None:
    anonymous = TestClient(app, raise_server_exceptions=False)
    assert anonymous.get(URL).status_code == 401


def test_if_match_parses_strong_and_weak_tags() -> None:
    assert service.if_match_version('"7"') == 7
    assert service.if_match_version(' W/"7" ') == 7
    assert service.body_version(7) == 'W/"7"' and service.etag(7) == '"7"'
    assert service.decode_cursor(service.encode_cursor(True, 50), True) == 50
