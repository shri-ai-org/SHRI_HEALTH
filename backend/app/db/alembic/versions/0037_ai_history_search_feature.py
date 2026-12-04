"""The AI features ``history-search`` and ``assistant``, and per-role AI switches (D125, D128;
Vimal's asks on #85, 1 Dec 2026, and on this PR, 4 Dec; the contract's AiFeature,
AiFeatureSettingUpdate.feature and AiFeatureSetting.roles, #504 and #508).

  ck_*_feature_codes     adds 'history-search' and 'assistant' to every CHECK generated from
                         AIFeature:
                         admin.ai_feature_setting, admin.ai_request, admin.prompt_template and
                         admin.ai_suggestion (the fourth is built from the same enum, so the
                         migrated database stays equal to the generated sql/01_schema.sql)
  ai_feature_setting.roles
                         VARCHAR(10)[] NOT NULL DEFAULT '{}': the staff roles the feature is on
                         for. Empty means "not set per role": the API then applies the
                         feature's default (D125, D128: MD, APP, RN and MA for both); the
                         column default is not that default.
  ck_ai_feature_setting_roles_codes
                         every element is one of core's role codes (ROLE_PERMISSIONS: ADM, APP,
                         BIL, CO, DSP, FD, MA, MD, RN, SUP), the list admin.role holds (0017)

No policy, function or grant changes: shri_app already reads and writes ai_feature_setting
(select, insert, update) and writes ai_request. Thulasi's per-role switch (#500) reads and writes
``roles``. The downgrade refuses while any row uses either feature or holds roles, then restores
the eight features and drops the column.

Revision ID: 0037
Revises: 0029
Create Date: 2026-12-01
"""
from __future__ import annotations

from alembic import op

revision = "0037"
down_revision = "0029"
branch_labels = None
depends_on = None

BEFORE = ("'ambient-documentation', 'chart-summary', 'decision-support', 'coding-suggestion', "
          "'order-suggestion', 'medication-assistance', 'document-extraction', "
          "'insurance-card-ocr'")
AFTER = BEFORE + ", 'history-search', 'assistant'"
ROLES = "'ADM', 'APP', 'BIL', 'CO', 'DSP', 'FD', 'MA', 'MD', 'RN', 'SUP'"
TABLES = ("ai_feature_setting", "ai_request", "prompt_template", "ai_suggestion")


def _checks(features: str) -> str:
    return "".join(f"""
ALTER TABLE admin.{t}
  DROP CONSTRAINT ck_{t}_feature_codes,
  ADD CONSTRAINT ck_{t}_feature_codes CHECK (feature IN ({features}));
""" for t in TABLES)


def upgrade() -> None:
    op.execute(_checks(AFTER) + f"""
ALTER TABLE admin.ai_feature_setting
  ADD COLUMN roles VARCHAR(10)[] DEFAULT '{{}}' NOT NULL,
  ADD CONSTRAINT ck_ai_feature_setting_roles_codes CHECK (roles <@ ARRAY[{ROLES}]::varchar[]);
""")


def downgrade() -> None:
    # Every clinic's rows (prompt templates include the platform's): row security unforced for
    # this one check, as the owner, in the migration's own transaction (as 0023's downgrade).
    op.execute("""
ALTER TABLE admin.ai_feature_setting NO FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.ai_request NO FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.prompt_template NO FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.ai_suggestion NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.ai_feature_setting
              WHERE feature IN ('history-search', 'assistant') OR cardinality(roles) > 0)
     OR EXISTS (SELECT 1 FROM admin.ai_request
                 WHERE feature IN ('history-search', 'assistant'))
     OR EXISTS (SELECT 1 FROM admin.prompt_template
                 WHERE feature IN ('history-search', 'assistant'))
     OR EXISTS (SELECT 1 FROM admin.ai_suggestion
                 WHERE feature IN ('history-search', 'assistant')) THEN
    RAISE EXCEPTION 'history-search or assistant rows, or per-role AI switches, exist: remove '
      'them before downgrading 0037' USING ERRCODE = 'P0001';
  END IF;
END $$;
ALTER TABLE admin.ai_feature_setting FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.ai_request FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.prompt_template FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.ai_suggestion FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.ai_feature_setting
  DROP CONSTRAINT ck_ai_feature_setting_roles_codes,
  DROP COLUMN roles;
""")
    op.execute(_checks(BEFORE))
