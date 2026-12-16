"""Order sets, applied as one batch of draft orders and signed once (D135; #640 W2, and the
nurse communication's inbox kind for W3).

Changed tables:
  admin.order_set       what a set is for (description) and its specialty
  admin.order_set_item  items by kind: laboratory or imaging (a compendium test or a coded
                        order, as before), referral (a specialty) or nurse-communication (the
                        instruction); a default priority and reason, and whether it is ticked
                        when the set opens. Existing items are laboratory items (the default).
                        uq (tenant_id, id): the clinic-carrying key a batch's order names it by.
  admin.work_item       `nurse-communication` joins the item types (W3)

New tables, clinic-scoped with forced RLS:
  admin.order_batch        one application of a set to a patient's visit: draft, then signed
                           (with who and when) or entered-in-error (with a reason), all at
                           once. version is the ETag signAndSendOrderBatch's If-Match checks
                           (A41, shri_bump_version).
  admin.order_batch_order  an order of a batch: one ServiceRequest, in at most one batch, and
                           the item it was made from. Insert-only.

Rules:
  shri_order_batch_guard        a batch keeps its set, patient and visit (shri_fixed_columns),
                                and once signed or entered-in-error it never changes
  shri_order_batch_order_guard  an order joins only a draft batch, only an order of the batch's
                                patient and visit, made from an item of the batch's set
  privileges                    shri_app: order_batch SELECT, INSERT and UPDATE of the status,
                                signer and reason only; order_batch_order SELECT and INSERT.
                                Never DELETE. No other role has any (the portal never sees a
                                batch: its orders reach it as ServiceRequests, by their rules).

Frozen SQL in sql_0043/:
  01_tables.sql       generated from the models: the new tables, their keys and indexes, and the
                      ALTERs of the changed tables
  02_rls_grants.sql   generated (gen_db_rules.rls_sql): RLS, the policies, the grants
  03_functions.sql    the two guard functions
  04_triggers.sql     generated (GUARDS, INSERT_ONLY, VERSIONED_TABLES)

Number: 0043, provisionally on 0041 (#636's, on main) until W6's 0042 (#667) merges; numbers
follow merge order (Anand, 5 Dec).

Revision ID: 0043
Revises: 0041
Create Date: 2026-12-15
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0043"
down_revision = "0041"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0043")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql"]

TYPES = ("'result-review', 'refill-request', 'message', 'task', 'document-review', "
         "'unsigned-note', 'cosign', 'fax-indexing', 'unmatched-result', 'eligibility', "
         "'claim-rejection', 'rooming', 'patient-message'")


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    # Their triggers, policies, grants, indexes and keys go with the tables.
    op.execute("DROP TABLE admin.order_batch_order")
    op.execute("DROP TABLE admin.order_batch")
    op.execute("DROP FUNCTION public.shri_order_batch_order_guard()")
    op.execute("DROP FUNCTION public.shri_order_batch_guard()")
    op.execute("ALTER TABLE admin.work_item DROP CONSTRAINT ck_work_item_item_type_codes")
    op.execute("ALTER TABLE admin.work_item ADD CONSTRAINT ck_work_item_item_type_codes "
               f"CHECK (item_type IN ({TYPES}))")
    op.execute("ALTER TABLE admin.order_set_item DROP CONSTRAINT uq_order_set_item_tenant_id_id, "
               "DROP CONSTRAINT ck_order_set_item_one_orderable, "
               "DROP CONSTRAINT ck_order_set_item_instruction_given, "
               "DROP CONSTRAINT ck_order_set_item_kind_codes, "
               "DROP CONSTRAINT ck_order_set_item_default_priority_codes, "
               "DROP COLUMN kind, DROP COLUMN referral_specialty, DROP COLUMN instruction, "
               "DROP COLUMN default_priority, DROP COLUMN default_reason, "
               "DROP COLUMN selected_by_default")
    op.execute("ALTER TABLE admin.order_set_item ADD CONSTRAINT ck_order_set_item_one_orderable "
               "CHECK (num_nonnulls(compendium_test_id, code) = 1)")
    op.execute("ALTER TABLE admin.order_set DROP COLUMN description, DROP COLUMN specialty")
