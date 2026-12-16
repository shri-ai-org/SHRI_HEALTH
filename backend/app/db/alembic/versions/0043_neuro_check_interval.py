"""The neuro-check interval on an order and the deterioration rules (#635 W8, contracts #668,
#670).

Changed:
  clinical.service_request  ext_repeat_minutes: a repeating order's interval in minutes, one of
                            15, 20, 30 or 60 (ck_service_request_repeat_minutes), NULL for every
                            other order. A visit's neuro checks are a signed order with it set.
  admin.cds_rule            two platform rules, nihss-rise and gcs-fall (high, never
                            suppressed), for the warnings app.db.neuro_warnings stores; frozen in
                            sql_0043/01_platform_rules.sql, inserted as 0013's were.

Pending and verified scores need no column: Observation already has verified_by_user_id and
verified_at, and shri_final_result_guard lets a preliminary entry become final.

What follows from the existing rules, unchanged:
  history       every version keeps it: the snapshot copies the whole row (to_jsonb).
  guard         shri_service_request_guard freezes every column of a signed order but its status,
                fulfillment, filler number and cancel reason, so the interval never changes once
                signed. A change of interval ends the order and signs a new one, so the orders
                are the history (#668); a stop revokes it with its reason (revoked_has_reason).
  /fhir         0006's restricted-chart policy is by patient, so it covers the column too.

When the next check is due is read by app.db.neuro_checks (no stored state).

Number: 0043 on 0042 (#667's, merged 16 Dec): numbers follow merge order (Anand, 5 Dec).

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-16
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0043")


def upgrade() -> None:
    op.execute("ALTER TABLE clinical.service_request ADD COLUMN ext_repeat_minutes smallint, "
               "ADD CONSTRAINT ck_service_request_repeat_minutes "
               "CHECK (ext_repeat_minutes IN (15, 20, 30, 60))")
    op.execute((SQL_DIR / "01_platform_rules.sql").read_text())


def downgrade() -> None:
    op.execute("ALTER TABLE admin.cds_rule NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM admin.cds_rule WHERE tenant_id IS NULL "
               "AND code IN ('nihss-rise', 'gcs-fall')")
    op.execute("ALTER TABLE admin.cds_rule FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE clinical.service_request DROP COLUMN ext_repeat_minutes")
