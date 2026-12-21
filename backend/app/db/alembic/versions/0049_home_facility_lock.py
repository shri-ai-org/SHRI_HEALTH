"""The lock on a patient's home facility (D138 (1a); Anand's answer to Thulasi on #731,
7906019450): no direct change, and one audited way to move a patient.

New table, clinic-scoped with forced RLS:
  admin.patient_home_facility_move   one move: the patient, the facility they move from (NULL
                      only if none was set) and to, the reason (1 to 500 characters, trimmed), who
                      moved them and when, and the transaction it happened in. Insert-only:
                      shri_app may only read it; rows come only from the function below.

Rules:
  shri_home_facility_guard   a patient's home facility, once set, changes only with a move row
                      that the same transaction wrote, from the old facility to the new one.
                      Any other UPDATE of the column is refused (P0001,
                      patient_home_facility_locked). Setting it where it is still empty stays
                      the once-only first value it is at registration (0047).
  admin.move_patient_home_facility(patient, facility, reason)   SECURITY DEFINER, EXECUTE for
                      shri_app only: in the request's clinic, by its signed-in active staff user,
                      to another active facility of that clinic, with a reason; writes the move
                      row and moves the patient (a new patient version, with its history), in
                      the caller's transaction, and returns the move's ID. P0002 for a patient
                      not in the clinic; P0001 with a constraint name for the rest.

Who may move a patient, and the move's Provenance and audit, are the caller's: the
registration service's rule (Vimal's) and core's audit row; fhir_store.move_home_facility() writes
the Provenance with the reason. Core's CHART_ACCESS_BY_FACILITY stays off until this merges.

Both functions pin their search path and name every table with its schema (#463's rule).
The downgrade drops the trigger, the functions and the table; the moves recorded are lost with it.

Number: 0049 on 0048 (#735), the next free number at merge time, checked against main and every
open PR (Anand, 21 Dec); #463 (0049), #482 (0050), #480 (0051) and the recording-consent change
(0052) move up when they merge after it.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-21
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0049")
FILES = ["01_table.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_patient_home_facility ON clinical.patient")
    op.execute("DROP FUNCTION admin.move_patient_home_facility(uuid, uuid, text)")
    op.execute("DROP FUNCTION public.shri_home_facility_guard()")
    # Its policy, grants, indexes and keys go with the table.
    op.execute("DROP TABLE admin.patient_home_facility_move")
