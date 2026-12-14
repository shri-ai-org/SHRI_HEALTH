"""The referral status ``scheduled`` (#501; Thulasi's ask on #85, 1 Dec 2026).

The contract's referral status ``scheduled`` (the receiving service has booked the patient) had
no stored value, so #501 stores a scheduled referral as ``acknowledged`` until this lands. It adds
``scheduled`` to ``OrderFulfillmentStatus`` and to every CHECK generated from it:

  ck_service_request_ext_fulfillment_status_codes            clinical.service_request
  ck_service_request_status_event_fulfillment_status_codes   admin.service_request_status_event
  ck_lab_requisition_fulfillment_status_codes                admin.lab_requisition

The third is built from the same enum (``constraints.apply_enum_checks``), so it changes too and
the migrated database stays equal to the generated sql/01_schema.sql. No table, column, policy,
function or grant changes: shri_app already writes service_request and inserts status events.
The downgrade refuses while any row of the three tables holds ``scheduled``, then restores the
nine values.

Revision ID: 0040
Revises: 0039 (#474's; renumbered from 0036, re-parented from 0037 on 14 Dec. #463's 0038 is
still open and takes the one before it as its parent when it merges)
Create Date: 2026-12-01
"""
from __future__ import annotations

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

BEFORE = ("'not-sent', 'transmitted', 'acknowledged', 'specimen-collected', 'in-process', "
          "'partial-result', 'completed', 'cancelled', 'error'")
AFTER = ("'not-sent', 'transmitted', 'acknowledged', 'scheduled', 'specimen-collected', "
         "'in-process', 'partial-result', 'completed', 'cancelled', 'error'")

#: (table, column, constraint), as sql/01_schema.sql names them.
CHECKS = (
    ("clinical.service_request", "ext_fulfillment_status",
     "ck_service_request_ext_fulfillment_status_codes"),
    ("admin.service_request_status_event", "fulfillment_status",
     "ck_service_request_status_event_fulfillment_status_codes"),
    ("admin.lab_requisition", "fulfillment_status",
     "ck_lab_requisition_fulfillment_status_codes"),
)


def _checks(values: str) -> str:
    return "".join(f"""
ALTER TABLE {table}
  DROP CONSTRAINT {name},
  ADD CONSTRAINT {name} CHECK ({column} IN ({values}));
""" for table, column, name in CHECKS)


def upgrade() -> None:
    op.execute(_checks(AFTER))


def downgrade() -> None:
    # Every clinic's rows: row security unforced for this one check, as the owner, in the
    # migration's own transaction (as 0023's downgrade checks its files).
    op.execute("""
ALTER TABLE clinical.service_request NO FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.service_request_status_event NO FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.lab_requisition NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM clinical.service_request WHERE ext_fulfillment_status = 'scheduled')
     OR EXISTS (SELECT 1 FROM admin.service_request_status_event
                 WHERE fulfillment_status = 'scheduled')
     OR EXISTS (SELECT 1 FROM admin.lab_requisition WHERE fulfillment_status = 'scheduled') THEN
    RAISE EXCEPTION 'scheduled orders or status events exist: move them to another status '
      'before downgrading 0040' USING ERRCODE = 'P0001';
  END IF;
END $$;
ALTER TABLE clinical.service_request FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.service_request_status_event FORCE ROW LEVEL SECURITY;
ALTER TABLE admin.lab_requisition FORCE ROW LEVEL SECURITY;
""")
    op.execute(_checks(BEFORE))
