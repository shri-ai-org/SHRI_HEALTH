"""The audit chain check across clinics (Thulasi's ask on #85, 28 Dec): the function core's
`python -m app.core.audit_verify` calls as shri_maintenance.

  audit.verify_audit_chains()  RETURNS TABLE (tenant_id, head_seq, head_hash, seq, audit_id,
      problem). For the platform chain (tenant_id NULL) and then every clinic in admin.tenant,
      in id order: one head row, `problem` NULL, with the chain's last chain_seq and that
      event's stored hash (both NULL for a chain with no events), and `seq`, `audit_id` NULL;
      then one row per problem public.shri_audit_verify finds in that chain (0002), with its
      seq, audit_id and problem text, and `head_seq`, `head_hash` NULL. No event content: only
      the clinic, sequence numbers, the audit row's id, a hash and shri_audit_verify's fixed
      problem texts. The head rows are the job's anchors: a chain cut short loses no link
      shri_audit_verify could see, but its head goes back.

SECURITY DEFINER, owned by shri_migrator, search_path pinned to pg_catalog, pg_temp with every
name schema-qualified, nothing for PUBLIC, EXECUTE for shri_maintenance only, which also gets
USAGE on schema audit (to name the function; no table privilege anywhere, as before).

How it reaches every clinic: clinic by clinic, as 0058's admin.appointments_to_remind does.
Each clinic's events are read under that clinic's own tenant_isolation, with
app.current_tenant_id set for that clinic only, and the platform chain through 0005's
migrator_platform_chain; the caller's setting comes back before it returns. audit.audit_event
gains no policy, so no definer function can read events across clinics. The list of clinics
needs one narrow policy: migrator_audit_verify_clinics, SELECT on admin.tenant TO shri_migrator
(every clinic's row; each function owned by shri_migrator that reads admin.tenant names the
clinic it wants by id or by its link, so none of them reads more). The service roles gain
nothing from it. Clinics are listed before any clinic is set, so a caller's own clinic setting
changes nothing.

The downgrade drops the function, the policy and the schema USAGE; no data was added.

Number: 0061 on 0060 (the lung nodule storage, #917); numbers follow merge order, renumbered at
push if another migration lands first.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-30
"""
from __future__ import annotations

from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None

UPGRADE = [
    # Only the list of clinics: their audit events stay behind each clinic's tenant_isolation.
    "CREATE POLICY migrator_audit_verify_clinics ON admin.tenant FOR SELECT TO shri_migrator "
    "USING (true)",
    """CREATE FUNCTION audit.verify_audit_chains()
RETURNS TABLE (tenant_id uuid, head_seq bigint, head_hash text, seq bigint, audit_id bigint,
               problem text)
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  v_caller_tenant text := current_setting('app.current_tenant_id', true);
  v_chains uuid[];
  v_chain uuid;
BEGIN
  -- The platform chain (NULL) first, then every clinic, listed before any clinic is set, so
  -- the caller's own setting changes nothing.
  v_chains := ARRAY[NULL::uuid] || ARRAY(SELECT t.id FROM admin.tenant t ORDER BY t.id);
  FOREACH v_chain IN ARRAY v_chains LOOP
    -- No clinic set for the platform chain: only migrator_platform_chain's rows (0005).
    -- Otherwise that clinic's rows, under its own tenant_isolation.
    PERFORM set_config('app.current_tenant_id', coalesce(v_chain::text, ''), true);
    tenant_id := v_chain; seq := NULL; audit_id := NULL; problem := NULL;
    head_seq := NULL; head_hash := NULL;
    SELECT e.chain_seq, e.hash::text INTO head_seq, head_hash
      FROM audit.audit_event e
     WHERE e.tenant_id IS NOT DISTINCT FROM v_chain AND e.chain_seq IS NOT NULL
     ORDER BY e.chain_seq DESC
     LIMIT 1;
    RETURN NEXT;
    RETURN QUERY
      SELECT v_chain, NULL::bigint, NULL::text, v.seq, v.audit_id, v.problem
        FROM public.shri_audit_verify(v_chain) v;
  END LOOP;
  PERFORM set_config('app.current_tenant_id', coalesce(v_caller_tenant, ''), true);
END $function$""",
    "REVOKE ALL ON FUNCTION audit.verify_audit_chains() FROM PUBLIC",
    # USAGE only to name the function: shri_maintenance has no privilege on any audit table.
    "GRANT USAGE ON SCHEMA audit TO shri_maintenance",
    "GRANT EXECUTE ON FUNCTION audit.verify_audit_chains() TO shri_maintenance",
]

DOWNGRADE = [
    "REVOKE USAGE ON SCHEMA audit FROM shri_maintenance",
    "DROP FUNCTION audit.verify_audit_chains()",
    "DROP POLICY migrator_audit_verify_clinics ON admin.tenant",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
