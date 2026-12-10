"""The to-do notes (D128, #508, migration 0037) against a live database: the helpers in
``app.db.todo_notes`` and the table's own rules, as shri_app through the core's tenant session.

What it proves: a user sees and changes only their own notes, another user of the clinic (an ADM
included) sees none and changes none, through the helpers or with plain SQL; ``If-Match`` with a
stale version is refused; the text is 1 to 500 characters; the version moves on every change;
ticking off sets ``done_at``; nothing is deleted; no other role reads the table; and one clinic
never sees another's notes. Every note is synthetic.
"""
from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Database
from app.db import todo_notes as tn
from app.db.errors import db_error_detail
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import _rows, clinic, database

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["clinic", "database"]   # fixtures, used by name

DAY = dt.date(2026, 12, 2)


def _user(admin_engine: Engine, tenant: uuid.UUID, *, role: str | None = None) -> uuid.UUID:
    """A staff user of the clinic (synthetic), with one platform role when given."""
    user = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO admin.app_user (id, tenant_id, keycloak_subject, username, "
                       "display_name) VALUES (:i, :t, :k, :u, 'Test User401')"),
                  {"i": user, "t": tenant, "k": str(uuid.uuid4()), "u": f"user-{user.hex[:10]}"})
        if role is not None:
            c.execute(text("INSERT INTO admin.user_role (id, tenant_id, user_id, role_id) "
                           "SELECT :i, :t, :u, id FROM admin.role "
                           "WHERE tenant_id IS NULL AND code = :r"),
                      {"i": uuid.uuid4(), "t": tenant, "u": user, "r": role})
    return user


def _session(database: Database, tenant: uuid.UUID, user: uuid.UUID) -> AsyncSession:
    return database.tenant_session(tenant, user)


async def _add(database: Database, tenant: uuid.UUID, user: uuid.UUID, note: str = "Call the lab",
               due: dt.date | None = None) -> tn.TodoNote:
    async with _session(database, tenant, user) as s:
        created = await tn.create_todo_note(s, note, due)
        await s.commit()
    return created


async def _list(database: Database, tenant: uuid.UUID, user: uuid.UUID, **kw: Any
                ) -> tn.TodoNotePage:
    async with _session(database, tenant, user) as s:
        return await tn.list_todo_notes(s, **kw)


async def _change(database: Database, tenant: uuid.UUID, user: uuid.UUID, note: uuid.UUID,
                  version: int, **kw: Any) -> tn.TodoNote:
    async with _session(database, tenant, user) as s:
        changed = await tn.update_todo_note(s, note, tn.TodoNoteChanges(**kw), if_version=version)
        await s.commit()
    return changed


async def _sql(database: Database, tenant: uuid.UUID, user: uuid.UUID, sql: str,
               **params: Any) -> int:
    """One statement as shri_app in the user's session, committed; the rows it touched."""
    async with _session(database, tenant, user) as s:
        result = await s.execute(text(sql), params)
        await s.commit()
        return result.rowcount  # type: ignore[attr-defined, no-any-return]


async def _refused(database: Database, tenant: uuid.UUID, user: uuid.UUID, sql: str,
                   **params: Any) -> str | None:
    """The SQLSTATE a statement as shri_app is refused with."""
    with pytest.raises(DBAPIError) as caught:
        await _sql(database, tenant, user, sql, **params)
    return db_error_detail(caught.value).sqlstate


# ====================================================================== whose notes
async def test_a_user_sees_and_changes_only_their_own_notes(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    colleague = _user(admin_engine, tenant, role="MD")
    admin = _user(admin_engine, tenant, role="ADM")
    note = await _add(database, tenant, owner, "Call the lab about the repeat potassium", DAY)
    assert [n.id for n in (await _list(database, tenant, owner)).items] == [note.id]
    assert "potassium" not in repr(note)                      # never in a repr, so never logged

    for other in (colleague, admin):
        assert (await _list(database, tenant, other)).items == ()
        assert (await _list(database, tenant, other, done=None)).items == ()
        with pytest.raises(tn.ResourceNotFound):
            await _change(database, tenant, other, note.id, note.version, done=True)
        # Plain SQL as shri_app: the RESTRICTIVE policy hides the row and refuses a write for
        # someone else.
        async with _session(database, tenant, other) as s:
            assert (await s.execute(text("SELECT count(*) FROM admin.todo_note"))
                    ).scalar_one() == 0
        assert await _sql(database, tenant, other,
                          "UPDATE admin.todo_note SET done = true, done_at = now()") == 0
        assert await _refused(
            database, tenant, other,
            "INSERT INTO admin.todo_note (id, tenant_id, user_id, text) "
            "VALUES (:i, :t, :u, 'Planted')", i=uuid.uuid4(), t=tenant, u=owner) == "42501"
    # Nor can the owner hand a note to someone else: the fixed owner (shri_fixed_columns) refuses
    # it, before the policy's WITH CHECK would.
    assert await _refused(database, tenant, owner,
                          "UPDATE admin.todo_note SET user_id = :u WHERE id = :n",
                          u=colleague, n=note.id) == "P0001"
    row = _rows(admin_engine, "SELECT user_id, done, version FROM admin.todo_note WHERE id = :n",
                n=note.id)
    assert [tuple(r) for r in row] == [(owner, False, 1)]


async def test_without_a_signed_in_user_there_are_no_notes(
        database: Database, clinic: dict[str, Any]) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    await _add(database, tenant, owner)
    async with database.system_session(tenant) as s:
        assert (await tn.list_todo_notes(s)).items == ()
        assert (await s.execute(text("SELECT count(*) FROM admin.todo_note"))).scalar_one() == 0
        with pytest.raises(tn.ResourceNotFound):
            await tn.create_todo_note(s, "No one's note")


async def test_one_clinic_never_sees_anothers_notes(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    other_clinic = make_tenant(admin_engine)
    stranger = _user(admin_engine, other_clinic, role="ADM")
    note = await _add(database, tenant, owner)
    mine = await _add(database, other_clinic, stranger, "The other clinic's note")
    assert [n.id for n in (await _list(database, other_clinic, stranger)).items] == [mine.id]
    assert [n.id for n in (await _list(database, tenant, owner)).items] == [note.id]
    # Even the owner's own user ID under the other clinic sees nothing of the first.
    assert (await _list(database, other_clinic, owner)).items == ()
    with pytest.raises(tn.ResourceNotFound):
        await _change(database, other_clinic, owner, note.id, note.version, done=True)
    assert await _refused(
        database, other_clinic, stranger,
        "INSERT INTO admin.todo_note (id, tenant_id, user_id, text) VALUES (:i, :t, :u, 'X')",
        i=uuid.uuid4(), t=tenant, u=stranger) == "42501"


# ====================================================================== versions and If-Match
async def test_every_change_moves_the_version_and_a_stale_one_is_refused(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    note = await _add(database, tenant, owner, "Sign the refill")
    assert (note.version, note.done, note.due_date) == (1, False, None)
    v2 = await _change(database, tenant, owner, note.id, 1, text="  Sign the refill today  ",
                       due_date=DAY)
    assert (v2.version, v2.text, v2.due_date) == (2, "Sign the refill today", DAY)
    assert v2.updated_at >= note.updated_at and v2.created_at == note.created_at
    with pytest.raises(tn.StaleVersion) as stale:
        await _change(database, tenant, owner, note.id, 1, due_date=None)
    assert stale.value.current_version == 2
    # The same values again change nothing, so the version stays.
    same = await _change(database, tenant, owner, note.id, 2, text="Sign the refill today",
                         due_date=DAY)
    assert same.version == 2
    v3 = await _change(database, tenant, owner, note.id, 2, due_date=None)
    assert (v3.version, v3.due_date) == (3, None)
    # The database bumps it on any update, even one the application writes by hand, and never
    # lets the application set it.
    await _sql(database, tenant, owner, "UPDATE admin.todo_note SET version = 99 WHERE id = :n",
               n=note.id)
    assert _rows(admin_engine, "SELECT version FROM admin.todo_note WHERE id = :n",
                 n=note.id)[0].version == 4
    with pytest.raises(tn.InvalidInput, match="nothing to change"):
        await _change(database, tenant, owner, note.id, 4)


async def test_ticking_off_sets_done_at_and_reopening_clears_it(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    note = await _add(database, tenant, owner, "Review the echo report")
    done = await _change(database, tenant, owner, note.id, note.version, done=True)
    assert (done.done, done.version) == (True, 2)
    row = _rows(admin_engine, "SELECT done_at, updated_at FROM admin.todo_note WHERE id = :n",
                n=note.id)[0]
    assert row.done_at is not None and row.done_at == row.updated_at
    assert (await _list(database, tenant, owner)).items == ()
    assert [n.id for n in (await _list(database, tenant, owner, done=True)).items] == [note.id]
    again = await _change(database, tenant, owner, note.id, 2, done=True)     # already done
    assert again.version == 2
    reopened = await _change(database, tenant, owner, note.id, 2, done=False)
    assert (reopened.done, reopened.version) == (False, 3)
    assert _rows(admin_engine, "SELECT done_at FROM admin.todo_note WHERE id = :n",
                 n=note.id)[0].done_at is None
    # The database keeps done and done_at together, whoever writes.
    assert await _refused(database, tenant, owner,
                          "UPDATE admin.todo_note SET done = true WHERE id = :n",
                          n=note.id) == "23514"


# ====================================================================== the text
@pytest.mark.parametrize(("note", "complaint"), [
    ("", "blank"), ("   \n\t ", "blank"), ("x" * 501, "longer than 500"),
])
async def test_a_blank_or_too_long_note_is_refused(
        database: Database, clinic: dict[str, Any], note: str, complaint: str) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    async with _session(database, tenant, owner) as s:
        with pytest.raises(tn.InvalidInput, match=complaint) as refused:
            await tn.create_todo_note(s, note)
        assert refused.value.field == "text"
        assert note.strip() == "" or note not in str(refused.value)
    kept = await _add(database, tenant, owner, "Keep this one")
    with pytest.raises(tn.InvalidInput, match=complaint):
        await _change(database, tenant, owner, kept.id, kept.version, text=note)


async def test_the_database_refuses_a_blank_or_too_long_note_too(
        database: Database, clinic: dict[str, Any]) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    longest = await _add(database, tenant, owner, "y" * 500)
    assert len(longest.text) == 500
    insert = ("INSERT INTO admin.todo_note (id, tenant_id, user_id, text) "
              "VALUES (:i, :t, :u, :x)")
    assert await _refused(database, tenant, owner, insert, i=uuid.uuid4(), t=tenant, u=owner,
                          x="   ") == "23514"
    assert await _refused(database, tenant, owner, insert, i=uuid.uuid4(), t=tenant, u=owner,
                          x="z" * 501) == "22001"


# ====================================================================== the list
async def test_open_notes_come_by_due_date_and_done_ones_latest_first(
        database: Database, clinic: dict[str, Any]) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    undated = await _add(database, tenant, owner, "Whenever")
    later = await _add(database, tenant, owner, "Later", DAY + dt.timedelta(days=3))
    sooner = await _add(database, tenant, owner, "Sooner", DAY)
    first = await _list(database, tenant, owner, limit=2)
    assert [n.id for n in first.items] == [sooner.id, later.id] and first.next_offset == 2
    rest = await _list(database, tenant, owner, limit=2, offset=2)
    assert [n.id for n in rest.items] == [undated.id] and rest.next_offset is None
    await _change(database, tenant, owner, undated.id, 1, done=True)
    await _change(database, tenant, owner, later.id, 1, done=True)    # ticked off last
    assert [n.id for n in (await _list(database, tenant, owner, done=True)).items] == [
        later.id, undated.id]
    assert [n.id for n in (await _list(database, tenant, owner, done=None)).items] == [
        sooner.id, later.id, undated.id]
    async with _session(database, tenant, owner) as s:
        bad_pages: list[dict[str, Any]] = [{"limit": 0}, {"limit": 101}, {"offset": -1}]
        for bad in bad_pages:
            with pytest.raises(tn.InvalidInput):
                await tn.list_todo_notes(s, **bad)


async def test_at_most_200_open_notes(database: Database, clinic: dict[str, Any],
                                      admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO admin.todo_note (id, tenant_id, user_id, text) "
                       "SELECT gen_random_uuid(), :t, :u, 'Note ' || n "
                       "FROM generate_series(1, 199) n"), {"t": tenant, "u": owner})
    last = await _add(database, tenant, owner, "The 200th")
    async with _session(database, tenant, owner) as s:
        with pytest.raises(tn.TooManyOpenNotes):
            await tn.create_todo_note(s, "One too many")
    await _change(database, tenant, owner, last.id, last.version, done=True)
    await _add(database, tenant, owner, "Room again")


# ====================================================================== privileges
async def test_nothing_is_deleted_and_no_other_role_reads_the_notes(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    note = await _add(database, tenant, owner)
    assert await _refused(database, tenant, owner, "DELETE FROM admin.todo_note WHERE id = :n",
                          n=note.id) == "42501"
    privilege: Callable[[str, str], bool] = lambda role, priv: _rows(  # noqa: E731
        admin_engine, "SELECT has_table_privilege(:r, 'admin.todo_note', :p) AS ok",
        r=role, p=priv)[0].ok
    privs = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
    assert {p for p in privs if privilege("shri_app", p)} == {"SELECT", "INSERT", "UPDATE"}
    for role in SERVICE_ROLES:
        if role != "shri_app":
            assert not any(privilege(role, p) for p in privs), role


async def test_a_notes_owner_and_creation_time_never_change(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    tenant, owner = clinic["tenant"], clinic["user"]
    colleague = _user(admin_engine, tenant)
    note = await _add(database, tenant, owner)
    for change in ("user_id = :u", "created_at = created_at - interval '1 day'"):
        with pytest.raises(DBAPIError, match="is fixed once created"), admin_engine.begin() as c:
            c.execute(text(f"UPDATE admin.todo_note SET {change} WHERE id = :n"),  # noqa: S608
                      {"u": colleague, "n": note.id})
    assert await _refused(database, tenant, owner,
                          "UPDATE admin.todo_note SET created_at = now() - interval '1 day' "
                          "WHERE id = :n", n=note.id) == "P0001"
