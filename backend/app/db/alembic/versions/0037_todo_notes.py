"""To-do notes: the signed-in user's own notes, stored for the assistant (D128; #508's
listTodoNotes, createTodoNote, updateTodoNote; Anand's storage review on #508).

New table, clinic-scoped with forced RLS:
  admin.todo_note     one note of one user: the text (1 to 500 characters, never blank), an
                      optional due date, done and when it was ticked off (done_at, set exactly
                      while done), created_at, updated_at, and version, the ETag for If-Match,
                      bumped by the database on every update (A41, shri_bump_version). The text
                      may hold clinical words: it is never logged.

Who sees it:
  owner_only          a RESTRICTIVE policy for shri_app on top of the clinic's: only rows whose
                      user_id is app.current_user_id are read, added or changed, so no other
                      user, ADM included, sees or changes another's note. No user set (a system
                      session), no rows. Generated (gen_db_rules.OWNER_ONLY).
  privileges          shri_app SELECT, INSERT, UPDATE; never DELETE (the contract deletes
                      nothing: a done note leaves the open list). No other role has any:
                      shri_portal, shri_fhir_reader and shri_integration read nothing here.

Rules (shri_fixed_columns, 0008): a note's owner and created_at never change.

Frozen SQL in sql_0037/:
  01_tables.sql       generated from the models: the table, its checks and indexes
  02_rls_grants.sql   generated (gen_db_rules.rls_sql): RLS, the two policies, the grant
  03_triggers.sql     generated (GUARDS, VERSIONED_TABLES): the fixed columns and the version

Number: 0037 on 0036 (#498's): numbers follow merge order (Anand, 5 Dec).

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-03
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0037")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_triggers.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    # Its triggers, policies, grants, indexes and keys go with it.
    op.execute("DROP TABLE admin.todo_note")
