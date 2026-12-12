"""Machine clients of the read-only /fhir API (D21, D22; Thulasi's #554, the table and function
she asked for on #85, 7432430607).

New table, clinic-scoped with forced RLS:
  admin.fhir_client   one outside system allowed to read one clinic's data on /fhir: a name, the
                      SHA-256 (hex) of its bearer token (unique; the token itself is never
                      stored), its scopes (at least one), and when it expires or was revoked
                      (both optional). last_used_at is for a later admin screen; nothing writes
                      it yet. Nothing is deleted: revoking sets revoked_at.

Who sees it:
  no service role     no privilege for shri_app, shri_fhir_reader, shri_integration or
                      shri_portal, under the usual clinic policy (gen_db_rules.DEFINER_ONLY, as
                      0039's work_item_reply): only the owner's definer function reads it.
  lookup              admin.lookup_fhir_client(token_hash) -> (client_id, tenant_id, scopes):
                      SECURITY DEFINER, STABLE, search_path pinned; a client neither revoked
                      nor expired, or no row. EXECUTE for shri_fhir_reader only (#554's /fhir
                      token check), which also gets USAGE on schema admin to resolve the name
                      and nothing else there. One narrow shri_migrator SELECT policy lets the
                      function see clients still in use, and only those.

Issuing and revoking a client (an admin route or an onboarding tool) come later, with the
contract; until then a client is added by a reviewed operator step as shri_migrator.

Frozen SQL in sql_0041/:
  01_tables.sql       generated from the models: the table, its checks and index
  02_rls_grants.sql   generated (gen_db_rules.rls_sql): RLS on and forced, the clinic policy, no
                      grant
  03_lookup.sql       hand-written: the migrator policy, the function and its grants

Number: 0041 on 0039 (#474's), provisional. 0038 (#463) and 0040 (#511) are open; numbers follow
merge order, so this is renumbered and re-parented at merge time (Anand, 11 Dec).

Revision ID: 0041
Revises: 0039
Create Date: 2026-12-12
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0041"
down_revision = "0039"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0041")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_lookup.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute("DROP FUNCTION admin.lookup_fhir_client(text)")
    op.execute("REVOKE USAGE ON SCHEMA admin FROM shri_fhir_reader")
    # Its policies, indexes and keys go with it.
    op.execute("DROP TABLE admin.fhir_client")
