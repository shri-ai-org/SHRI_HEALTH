"""The partner worker reads what the LabOrder needs (Thulasi on #85, 1 Dec; #486, #488).

The outbox worker runs as shri_integration in the clinic of the message it sends (core's
system_session) and builds the LabOrder at send time from the order's ID
(order_repository._LAB_ORDER): the order, its patient and orderer (0018 already lets it read
those), the test and its lab, and the note to the performer. Every one of the three tables
keeps its tenant_isolation policy (no TO clause), so it reads only the clinic it works in.
On clinical.annotation, which holds the notes of ten resource types, a RESTRICTIVE policy
keeps it to the notes on orders (Thulasi's review).

Changes:
  SELECT        admin compendium_test (the lab's own test code), admin lab_provider (its code
                and name), clinical annotation (the note to the performer)
  integration_order_notes_only
                RESTRICTIVE, FOR SELECT TO shri_integration, on clinical.annotation: only rows
                with a service_request_id (the notes on orders; never a condition's, an
                allergy's or a medication's)

No INSERT, UPDATE or DELETE on them, nothing else. The lab's answers are filed by /hooks/lab,
as shri_app.

Number: 0035 while #463 (0030), #482 (0033) and #484 (0034) are open drafts; it takes the next
free number, and down_revision the head of main, when it is approved (#85, the agreed order).

Frozen SQL in sql_0035/:
  01_grants.sql     as generated (gen_db_rules.INTEGRATION_READ_TABLES)
  02_policies.sql   hand-written, as 0005's integration_assigned_only is
  90_downgrade.sql  the policy dropped and the grants revoked

Revision ID: 0035
Revises: 0029
Create Date: 2026-12-01
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0035"
down_revision = "0029"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0035")


def upgrade() -> None:
    for name in ("01_grants.sql", "02_policies.sql"):
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute((SQL_DIR / "90_downgrade.sql").read_text())
