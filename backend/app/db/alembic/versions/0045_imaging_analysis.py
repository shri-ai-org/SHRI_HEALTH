"""Stroke CT analyses: research use only, never written to the chart (D133; #647 W7).

New table, clinic-scoped with forced RLS:
  admin.imaging_analysis  one analysis of one imaging study (0042), `bleed` or `perfusion`: who
                          asked and when (created_at), its status (queued, running, then
                          succeeded or failed), whether the demo host shows a result computed
                          ahead of time (precomputed), and once it succeeded, the model's name,
                          version and licence (SPDX), its runtime, the volumes for its kind and
                          the overlay's DICOM series; once it failed, why, in plain words (never
                          patient data). The clinician's acknowledgement of the research-use
                          notice, with who and when, only on a result. The study's patient, by a
                          same-patient key. Its operation (the 202's), as a plain reference with
                          no foreign key, so purging finished operations never touches it.
  admin.imaging_analysis_precomputed  a result computed ahead of time for one study and kind
                          (D133: a case over 10 minutes on the demo host), loaded by the seed;
                          "Run" then makes an ordinary analysis from it, marked precomputed.
                          shri_app reads it only.

Changed:
  ck_*_feature_codes      `imaging-analysis` joins the AI features (prompt_template,
                          ai_feature_setting, ai_request, ai_suggestion), so its switch can be
                          set per role (D125, D130)
  clinical.imaging_study  uq (subject_patient_id, id), the key the same-patient link needs
  ck_binary_object_purpose_codes  `dicom-import` joins the file purposes (D132, #629): one
                          uploaded DICOM file an imaging study's import reads. Uploaded and
                          scanned like any upload, so 0023's server-made-file checks don't
                          change; the downgrade refuses while such a file exists.

Rules:
  shri_imaging_analysis_guard  forward only (queued, running, succeeded or failed); a finished
                               analysis keeps its result, and its acknowledgement is recorded
                               once
  shri_fixed_columns           the study, patient, kind, requester, operation and created_at
                               never change
  privileges                   shri_app SELECT, INSERT and UPDATE of the status, result and
                               acknowledgement columns; never DELETE. No other role has any:
                               the portal and /fhir never see an analysis.

Frozen SQL in sql_0045/:
  01_tables.sql       generated from the models: the two tables, their keys and indexes, and the
                      ALTERs of the changed tables
  02_rls_grants.sql   generated (gen_db_rules.rls_sql): RLS, the policies, the grants
  03_functions.sql    the guard function
  04_triggers.sql     generated (GUARDS)

Number: 0045, provisionally on 0043 (W8's, #671, on main) until W2's 0044 merges; numbers
follow merge order (Anand, 5 Dec).

Revision ID: 0045
Revises: 0043
Create Date: 2026-12-15
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0045"
down_revision = "0043"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0045")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql"]

FEATURES = ("'ambient-documentation', 'chart-summary', 'decision-support', 'coding-suggestion', "
            "'order-suggestion', 'medication-assistance', 'document-extraction', "
            "'insurance-card-ocr', 'history-search', 'assistant'")
FEATURE_CHECKS = (("prompt_template", "ck_prompt_template_feature_codes"),
                  ("ai_feature_setting", "ck_ai_feature_setting_feature_codes"),
                  ("ai_request", "ck_ai_request_feature_codes"),
                  ("ai_suggestion", "ck_ai_suggestion_feature_codes"))


#: The file purposes before 0045, and 0045's: an uploaded DICOM file for an imaging study's
#: import (D132, #629's `dicom-import`). It is uploaded and scanned like any upload, so the two
#: server-made-file checks (0023) don't change.
PURPOSES = ("'insurance-card', 'identity', 'receipt', 'encounter-audio', 'after-visit-summary', "
            "'document', 'fax', 'ccda', 'export', 'onboarding-import', 'imaging'")


def _purposes(purposes: str) -> str:
    return ("ALTER TABLE admin.binary_object DROP CONSTRAINT ck_binary_object_purpose_codes, "
            f"ADD CONSTRAINT ck_binary_object_purpose_codes CHECK (purpose IN ({purposes}))")


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())
    op.execute(_purposes(PURPOSES + ", 'dicom-import'"))


def downgrade() -> None:
    # Every clinic's rows, as 0023's downgrade checks its imaging files.
    op.execute("""
ALTER TABLE admin.binary_object NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.binary_object WHERE purpose = 'dicom-import') THEN
    RAISE EXCEPTION 'DICOM import files exist: remove them before downgrading 0045'
      USING ERRCODE = 'P0001';
  END IF;
END $$;
ALTER TABLE admin.binary_object FORCE ROW LEVEL SECURITY;
""")
    op.execute(_purposes(PURPOSES))
    # Its triggers, policies, grants, indexes and keys go with the table.
    op.execute("DROP TABLE admin.imaging_analysis_precomputed")
    op.execute("DROP TABLE admin.imaging_analysis")
    op.execute("DROP FUNCTION public.shri_imaging_analysis_guard()")
    op.execute("ALTER TABLE clinical.imaging_study "
               "DROP CONSTRAINT uq_imaging_study_subject_patient_id_id")
    for table, check in FEATURE_CHECKS:
        op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT {check}")
        op.execute(f"ALTER TABLE admin.{table} ADD CONSTRAINT {check} "
                   f"CHECK (feature IN ({FEATURES}))")
