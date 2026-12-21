"""Video visits: one per telehealth appointment (D134, #635 W1; Thulasi's columns, #85 7884654718).

New table, clinic-scoped with forced RLS:
  admin.video_visit   one video visit of one telehealth appointment (unique): its visit
                      (encounter) and patient, by same-patient keys; the Jitsi room's name,
                      random (32 lowercase hex characters, a CHECK), unique, so it can never
                      hold a name or any identifier; its status (waiting, in-progress, ended);
                      who started it and when; when the patient joined; when it ended and, for a
                      staff user, who ended it. `version` is the ETag, bumped by the database
                      (A41). Not a clinical record: the visit's content is its encounter.

Why admin, not clinical (Thulasi asked for clinical.video_visit): every clinical table is
readable by the /fhir reader, and a room name has no place on /fhir. As an admin table no role
but shri_app and shri_portal sees it.

Rules:
  shri_video_visit_guard  forward only (waiting to in-progress or ended; in-progress to ended);
                          the patient's join is recorded once; an ended visit never changes
  shri_fixed_columns      the appointment, visit, patient, room, start, starter and created_at
                          never change
  privileges              shri_app SELECT, INSERT and UPDATE of the status, the join, the end
                          and who ended it; never DELETE. shri_portal SELECT of the session
                          patient's own visits (portal_own_chart), never who started or ended
                          one, and UPDATE of the status and the join time on them while the
                          visit is open (portal_own_update; joinMyVideoVisit records the first
                          join, Thulasi on #85, 7902742719); no INSERT, no DELETE. /fhir, the
                          integration worker and reporting: nothing.
  logs (D134)             nothing in the table is patient data apart from its keys; the room
                          name is random, and no rule here logs anything

Frozen SQL in sql_0048/:
  01_table.sql        generated from the model: the table, its keys, checks and index
  02_rls_grants.sql   generated (rls_sql, portal_sql): RLS, the policies, the grants
  03_functions.sql    the guard function
  04_triggers.sql     generated (GUARDS, VERSIONED_TABLES)

Number: 0048 on 0047 (the home facility, #704); numbers follow merge order (Anand, 5 Dec).

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-21
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0048")
FILES = ["01_table.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    # Every clinic's rows, as 0045's downgrade checks its files.
    op.execute("""
ALTER TABLE admin.video_visit NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.video_visit) THEN
    RAISE EXCEPTION 'video visits exist: 0048 cannot be downgraded' USING ERRCODE = 'P0001';
  END IF;
END $$;
""")
    # Its triggers, policies, grants, index and keys go with the table.
    op.execute("DROP TABLE admin.video_visit")
    op.execute("DROP FUNCTION public.shri_video_visit_guard()")
