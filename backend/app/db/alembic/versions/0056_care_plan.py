"""Therapy plans, the storage for the medications service (D142; #635 W10; contract #827).

New tables, clinic-scoped with forced RLS:
  clinical.care_plan  a FHIR CarePlan with intent `plan`: the patient, the optional visit (the
                      same patient's), its title, note (description), start and end dates, its
                      status (draft, active, on-hold, completed, revoked or entered-in-error)
                      and why it last changed (required to hold, revoke or mark it wrong), and
                      its sensitivity labels (meta_security). A FHIR resource: versioned, with
                      its history.
  clinical.care_plan_activity  its medicines and sessions, in order (at most 50): a medicine
                      (detail.kind MedicationRequest) with its drug and, as typed, its dose,
                      route and frequency, and the prescription once it exists; a course of
                      sessions (ServiceRequest) with a description, how many and how often
                      (1 to 52 days or weeks). The database checks each kind carries only its
                      own fields.

Who sees it:
  shri_app            the plan: SELECT, INSERT and UPDATE, never DELETE (D14); the activities
                      also DELETE, since an edit of a draft replaces the whole list.
  shri_fhir_reader    SELECT, with 0006's restricted-chart policy (generated).
  shri_portal         nothing: therapy plans are staff-only until a portal contract covers
                      them.

Rules:
  shri_care_plan_guard           the patient, visit, intent and creation never change; the
                                 title, dates, note and author only while a draft; the status
                                 only by the contract's actions (draft -> active, revoked;
                                 active -> on-hold, completed, revoked; on-hold -> active,
                                 completed, revoked; any of them -> entered-in-error, which is
                                 final)
  shri_care_plan_activity_guard  activities change only while the plan is a draft, never move
                                 to another plan, and link only the plan's patient's
                                 prescription (the same visit is the service's rule)

Frozen SQL in sql_0056/:
  01_tables.sql       generated from the models: the two tables, their checks, keys and indexes
  02_versioning.sql   generated (versioning_sql): the snapshot, version and history triggers,
                      the activities' touch trigger, and shri_resource_table with CarePlan
  03_rls_grants.sql   generated (rls_sql)
  04_functions.sql    hand-written: the two guards
  05_fhir_visibility.sql  generated (fhir_visibility_rules, fhir_lookup_denied_sql): the /fhir
                      restricted-chart policies, with CarePlan on version history and
                      provenance, and audit.record_fhir_lookup_denied (as 0006)
  06_triggers.sql     generated (GUARDS)
  90_downgrade.sql    shri_resource_table, those two policies and the function without it

Number: 0056 on 0055 (#825's, merged 26 Dec); numbers follow merge order (Anand, 5 Dec).

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-28
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0056")
FILES = ["01_tables.sql", "02_versioning.sql", "03_rls_grants.sql", "04_functions.sql",
         "05_fhir_visibility.sql", "06_triggers.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute((SQL_DIR / "90_downgrade.sql").read_text())
    # Their triggers, policies, grants, indexes and keys go with them.
    op.execute("DROP TABLE clinical.care_plan_activity")
    op.execute("DROP TABLE clinical.care_plan")
    op.execute("DROP FUNCTION clinical.shri_snapshot_care_plan(uuid)")
    op.execute("DROP FUNCTION public.shri_care_plan_activity_guard()")
    op.execute("DROP FUNCTION public.shri_care_plan_guard()")
