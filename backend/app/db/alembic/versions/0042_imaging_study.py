"""Imaging studies for the DICOM viewer (D132; contract #629, API #630; #635 W6).

New tables, clinic-scoped with forced RLS:
  clinical.imaging_study  a DICOM study imported into the clinic's image store (Orthanc): the
                      patient, the facility it was imported at, its status (available or
                      entered-in-error), the store's Study Instance UID (unique everywhere)
                      and the one the files came with (unique per clinic among live studies),
                      the modalities, description, start, series and instance counts, the
                      imaging report it illustrates (the same patient's), who imported it
                      and when, the reason given for a patient mismatch, and the image's
                      attribution (D131). A FHIR resource: versioned, with its history.
  clinical.imaging_study_source_file  the uploaded files an import read, with the study.

Who sees it:
  shri_app            SELECT and INSERT; UPDATE of the status and the version columns only;
                      never DELETE. The source files: SELECT and INSERT only.
  shri_fhir_reader    SELECT, with 0006's restricted-chart policy (generated).
  shri_portal         nothing: the viewer is staff-only until a portal contract covers it.

Rules: shri_imaging_study_guard (an import writes the study; afterwards it only becomes
entered-in-error, which is final) and shri_forbid_change on the source files.

Frozen SQL in sql_0042/:
  01_tables.sql       generated from the models: the two tables, their checks and indexes
  02_versioning.sql   generated (versioning_sql): the snapshot, version and history triggers,
                      the source files' touch trigger, and shri_resource_table with ImagingStudy
  03_rls_grants.sql   generated (rls_sql, fhir_visibility_sql)
  04_functions.sql    hand-written: shri_imaging_study_guard
  05_triggers.sql     generated (GUARDS, INSERT_ONLY)
  06_fhir_visibility.sql  generated (fhir_visibility_rules, fhir_lookup_denied_sql): the /fhir
                      restricted-chart policies on version history and provenance, and
                      audit.record_fhir_lookup_denied, with ImagingStudy (as 0006)
  90_downgrade.sql    shri_resource_table, those two policies and the function without it

Number: 0042 on 0040 (#511's, merged 15 Dec), provisional: #636 (0041) merges first, so this is
re-parented onto 0041 at merge time; numbers follow merge order.

Revision ID: 0042
Revises: 0040
Create Date: 2026-12-14
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0042"
down_revision = "0040"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0042")
FILES = ["01_tables.sql", "02_versioning.sql", "03_rls_grants.sql", "04_functions.sql",
         "05_triggers.sql", "06_fhir_visibility.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute((SQL_DIR / "90_downgrade.sql").read_text())
    # Their triggers, policies, grants, indexes and keys go with them.
    op.execute("DROP TABLE clinical.imaging_study_source_file")
    op.execute("DROP TABLE clinical.imaging_study")
    op.execute("DROP FUNCTION clinical.shri_snapshot_imaging_study(uuid)")
    op.execute("DROP FUNCTION public.shri_imaging_study_guard()")
