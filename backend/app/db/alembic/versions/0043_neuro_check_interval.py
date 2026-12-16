"""The neuro-check interval on an order (#635 W8, contract #668).

Changed:
  clinical.service_request  ext_repeat_minutes: a repeating order's interval in minutes, one of
                            15, 20, 30 or 60 (ck_service_request_repeat_minutes), NULL for every
                            other order. A visit's neuro checks are a signed order with it set.

What follows from the existing rules, unchanged:
  history       every version keeps it: the snapshot copies the whole row (to_jsonb).
  guard         shri_service_request_guard freezes every column of a signed order but its status,
                fulfillment, filler number and cancel reason, so the interval never changes once
                signed. A change of interval ends the order and signs a new one, so the orders
                are the history (#668); a stop revokes it with its reason (revoked_has_reason).
  /fhir         0006's restricted-chart policy is by patient, so it covers the column too.

When the next check is due is read by app.db.neuro_checks (no stored state).

Number: 0043, provisionally on 0041 (#636's, on main) until W6's 0042 (#667) merges; numbers
follow merge order (Anand, 5 Dec).

Revision ID: 0043
Revises: 0041
Create Date: 2026-12-16
"""
from __future__ import annotations

from alembic import op

revision = "0043"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clinical.service_request ADD COLUMN ext_repeat_minutes smallint, "
               "ADD CONSTRAINT ck_service_request_repeat_minutes "
               "CHECK (ext_repeat_minutes IN (15, 20, 30, 60))")


def downgrade() -> None:
    op.execute("ALTER TABLE clinical.service_request DROP COLUMN ext_repeat_minutes")
