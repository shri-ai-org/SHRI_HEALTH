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

Rules:
  shri_imaging_analysis_guard  forward only (queued, running, succeeded or failed); a finished
                               analysis keeps its result, and its acknowledgement is recorded
                               once
  shri_fixed_columns           the study, patient, kind, requester, operation and created_at
                               never change
  privileges                   shri_app SELECT, INSERT and UPDATE of the status, result and
                               acknowledgement columns; never DELETE. No other role has any:
                               the portal and /fhir never see an analysis.

Frozen SQL in sql_0044/:
  01_tables.sql       generated from the models: the two tables, their keys and indexes, and the
                      ALTERs of the changed tables
  02_rls_grants.sql   generated (gen_db_rules.rls_sql): RLS, the policies, the grants
  03_functions.sql    the guard function
  04_triggers.sql     generated (GUARDS)

Number: 0044 on 0043 (W2's; on 0042 until W2 is open), after #511 (0040), #636 (0041) and W6
(0042): numbers follow merge order (Anand, 5 Dec).

Revision ID: 0044
Revises: 0042
Create Date: 2026-12-15
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0044"
down_revision = "0042"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0044")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql"]

FEATURES = ("'ambient-documentation', 'chart-summary', 'decision-support', 'coding-suggestion', "
            "'order-suggestion', 'medication-assistance', 'document-extraction', "
            "'insurance-card-ocr', 'history-search', 'assistant'")
FEATURE_CHECKS = (("prompt_template", "ck_prompt_template_feature_codes"),
                  ("ai_feature_setting", "ck_ai_feature_setting_feature_codes"),
                  ("ai_request", "ck_ai_request_feature_codes"),
                  ("ai_suggestion", "ck_ai_suggestion_feature_codes"))


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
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
