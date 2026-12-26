"""Portal invitations by email (D124): the storage for Thulasi's #571.

The front desk still issues the invitation after the ID check; the partner worker now emails
it to the address on the chart, and the patient may redeem either the code or the link.

Added to admin.portal_invitation:
  sent_to_hash        the address's keyed hash (core's portal_invitation_secret), written by
                      the API at issue. NULL on invitations issued before this migration.
  sent_to_masked      the masked address the desk is shown ("j***@e***.com"), written at
                      issue, never the address itself. Both or neither (sent_to_together).
  email_token_hmac    the emailed link's check value, only its keyed hash: NULL until the
                      worker prepares the email, unique while set.
  email_prepared_at   set with it (email_prepared_together).
The first two join shri_fixed_columns (written at INSERT, never changed); the last two change
only while the invitation is unused, and the time only moves forward
(public.shri_portal_invitation_email_guard, P0001 portal_invitation_email_unused and
portal_invitation_email_prepared_forward). shri_app's INSERT and UPDATE become column-limited to
every column but those two (gen_db_rules.APP_PRIVS).

Functions:
  admin.patient_contact_email(patient)   the chart's email by rank, skipping `old` and ended
                      ones; NULL when none. SECURITY INVOKER (the caller's row security),
                      EXECUTE for shri_app (and the owner).
  admin.prepare_portal_invitation_email(invitation, token_hmac)   SECURITY DEFINER, owned by
                      shri_migrator, EXECUTE for shri_integration only (no table privileges).
                      Only for an unused invitation: sets the token's hash and its time and
                      returns the chart's current email, the stored masked address, the
                      clinic's name and expires_at. A retry replaces the hash and writes a
                      `system` audit row naming the invitation, the prepare count and the
                      previous time, never the token, its hash or the address. A used, revoked,
                      expired or unknown invitation gives no row. It sets the clinic for its own
                      work and puts the caller's setting back; 0011's migrator policies on the
                      invitation are all the reach it needs.
  admin.redeem_portal_invitation(code_hmac, birth_date)   same signature, tries and lock; it
                      matches code_hmac or email_token_hmac.

The downgrade restores 0011's redeem body, the old grants and guard, and drops the rest.

Number: 0055 on 0054 (#814), provisional.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-24
"""
from __future__ import annotations

from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

#: The columns shri_app may write: all but email_token_hmac and email_prepared_at.
APP_COLUMNS = ("patient_id, code_hmac, issued_by_user_id, expires_at, used_at, revoked_at, "
               "failed_tries, id, tenant_id, created_at, updated_at, created_by_user_id, "
               "updated_by_user_id, sent_to_hash, sent_to_masked")
#: Who the retry's audit row names as its actor (actor_type `system`).
ACTOR = "prepare_portal_invitation_email"

UPGRADE = [
    """ALTER TABLE admin.portal_invitation
  ADD COLUMN sent_to_hash VARCHAR(64),
  ADD COLUMN sent_to_masked VARCHAR(254),
  ADD COLUMN email_token_hmac VARCHAR(64),
  ADD COLUMN email_prepared_at TIMESTAMP WITH TIME ZONE,
  ADD CONSTRAINT ck_portal_invitation_sent_to_hash_format
    CHECK (sent_to_hash IS NULL OR sent_to_hash ~ '^[0-9a-f]{64}$'),
  ADD CONSTRAINT ck_portal_invitation_sent_to_together
    CHECK ((sent_to_hash IS NULL) = (sent_to_masked IS NULL)),
  ADD CONSTRAINT ck_portal_invitation_email_token_hmac_format
    CHECK (email_token_hmac IS NULL OR email_token_hmac ~ '^[0-9a-f]{64}$'),
  ADD CONSTRAINT ck_portal_invitation_email_prepared_together
    CHECK ((email_token_hmac IS NULL) = (email_prepared_at IS NULL))""",
    "CREATE UNIQUE INDEX uq_portal_invitation_email_token_hmac ON admin.portal_invitation "
    "(email_token_hmac) WHERE email_token_hmac IS NOT NULL",
    # ------------------------------------------------------------------ shri_app's writes
    "REVOKE INSERT, UPDATE ON admin.portal_invitation FROM shri_app",
    "GRANT INSERT (APP_COLUMNS), UPDATE (APP_COLUMNS) ON admin.portal_invitation TO shri_app",
    # ------------------------------------------------------------------------- the guards
    "DROP TRIGGER trg_portal_invitation_fixed ON admin.portal_invitation",
    "CREATE TRIGGER trg_portal_invitation_fixed BEFORE UPDATE ON admin.portal_invitation "
    "FOR EACH ROW EXECUTE FUNCTION shri_fixed_columns('patient_id', 'code_hmac', "
    "'issued_by_user_id', 'expires_at', 'sent_to_hash', 'sent_to_masked')",
    """CREATE FUNCTION public.shri_portal_invitation_email_guard() RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
  IF NEW.email_token_hmac IS NOT DISTINCT FROM OLD.email_token_hmac
     AND NEW.email_prepared_at IS NOT DISTINCT FROM OLD.email_prepared_at THEN
    RETURN NEW;
  END IF;
  IF OLD.used_at IS NOT NULL OR OLD.revoked_at IS NOT NULL OR OLD.expires_at <= now()
     OR NEW.used_at IS NOT NULL OR NEW.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'portal invitation %: its email changes only while it is unused', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'portal_invitation_email_unused';
  END IF;
  IF (NEW.email_prepared_at IS NULL AND OLD.email_prepared_at IS NOT NULL)
     OR NEW.email_prepared_at < OLD.email_prepared_at THEN
    RAISE EXCEPTION 'portal invitation %: its email''s time only moves forward', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'portal_invitation_email_prepared_forward';
  END IF;
  RETURN NEW;
END $function$""",
    "CREATE TRIGGER trg_portal_invitation_email BEFORE UPDATE ON admin.portal_invitation "
    "FOR EACH ROW EXECUTE FUNCTION public.shri_portal_invitation_email_guard()",
    # ------------------------------------------------------------------ the chart's email
    """CREATE FUNCTION admin.patient_contact_email(p_patient uuid) RETURNS text
 LANGUAGE sql STABLE SECURITY INVOKER
 SET search_path = pg_catalog, pg_temp
AS $function$
  SELECT cp.value::text
    FROM clinical.contact_point cp
   WHERE cp.patient_id = p_patient AND cp.system = 'email'
     AND cp.use IS DISTINCT FROM 'old'
     AND (cp.period_end IS NULL OR cp.period_end > now())
   ORDER BY cp.rank NULLS LAST, cp.created_at, cp.id
   LIMIT 1
$function$""",
    "REVOKE ALL ON FUNCTION admin.patient_contact_email(uuid) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION admin.patient_contact_email(uuid) TO shri_app",
    # ----------------------------------------------------------- the worker's preparation
    # The invitation is found through 0011's migrator policies (an unexpired one, locked only
    # while open), before any clinic is known; then the clinic is the invitation's, for the
    # chart's email, the clinic's name and the audit row, and the caller's setting comes back.
    """CREATE FUNCTION admin.prepare_portal_invitation_email(p_invitation uuid,
                                                     p_token_hmac text)
RETURNS TABLE (address text, address_masked text, clinic_name text, expires_at timestamptz)
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  v_caller_tenant text := current_setting('app.current_tenant_id', true);
  inv record;
  v_retries bigint;
BEGIN
  SELECT i.id, i.tenant_id, i.patient_id, i.email_token_hmac, i.email_prepared_at,
         i.sent_to_masked, i.expires_at
    INTO inv
    FROM admin.portal_invitation i
   WHERE i.id = p_invitation AND i.used_at IS NULL AND i.revoked_at IS NULL
     AND i.expires_at > now()
     FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  PERFORM set_config('app.current_tenant_id', inv.tenant_id::text, true);

  UPDATE admin.portal_invitation i
     SET email_token_hmac = p_token_hmac, email_prepared_at = now(), updated_at = now()
   WHERE i.id = inv.id;

  IF inv.email_token_hmac IS NOT NULL THEN
    SELECT count(*) INTO v_retries FROM audit.audit_event e
     WHERE e.tenant_id = inv.tenant_id AND e.entity_type = 'PortalInvitation'
       AND e.entity_id = inv.id::text AND e.actor_display = 'ACTOR';
    INSERT INTO audit.audit_event (tenant_id, actor_type, actor_display, action, category,
                                   outcome, entity_type, entity_id, patient_id, reason,
                                   correlation_id)
    VALUES (inv.tenant_id, 'system', 'ACTOR', 'update', 'security', 'success',
            'PortalInvitation', inv.id::text, inv.patient_id,
            format('Invitation email prepared again: prepare %s, the previous at %s',
                   v_retries + 2,
                   to_char(inv.email_prepared_at AT TIME ZONE 'UTC',
                           'YYYY-MM-DD"T"HH24:MI:SS"Z"')),
            left(nullif(current_setting('app.correlation_id', true), ''), 64));
  END IF;

  address := admin.patient_contact_email(inv.patient_id);
  address_masked := inv.sent_to_masked;
  SELECT t.name INTO clinic_name FROM admin.tenant t WHERE t.id = inv.tenant_id;
  expires_at := inv.expires_at;
  PERFORM set_config('app.current_tenant_id', coalesce(v_caller_tenant, ''), true);
  RETURN NEXT;
END $function$""",
    "REVOKE ALL ON FUNCTION admin.prepare_portal_invitation_email(uuid, text) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION admin.prepare_portal_invitation_email(uuid, text) "
    "TO shri_integration",
    # ------------------------------------------------------------ redeem: either check value
    """CREATE OR REPLACE FUNCTION admin.redeem_portal_invitation(p_code_hmac text,
                                                           p_birth_date date)
RETURNS TABLE (tenant_id uuid, patient_id uuid, invitation_id uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE inv record; dob date;
BEGIN
  SELECT i.id, i.tenant_id, i.patient_id, i.failed_tries INTO inv
    FROM admin.portal_invitation i
   WHERE (i.code_hmac = p_code_hmac OR i.email_token_hmac = p_code_hmac)
     AND i.used_at IS NULL AND i.revoked_at IS NULL
     AND i.expires_at > now()
     FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  SELECT p.birth_date INTO dob FROM clinical.patient p WHERE p.id = inv.patient_id;
  IF dob IS NULL OR p_birth_date IS NULL OR dob <> p_birth_date THEN
    UPDATE admin.portal_invitation i
       SET failed_tries = inv.failed_tries + 1,
           revoked_at = CASE WHEN inv.failed_tries + 1 >= 5 THEN now() END,
           updated_at = now()
     WHERE i.id = inv.id;
    RETURN;
  END IF;
  UPDATE admin.portal_invitation i SET used_at = now(), updated_at = now() WHERE i.id = inv.id;
  tenant_id := inv.tenant_id; patient_id := inv.patient_id; invitation_id := inv.id;
  RETURN NEXT;
END $$""",
]

#: 0011's body (sql_0011/04_functions.sql), exactly; CREATE OR REPLACE keeps its owner and grant.
REDEEM_0011 = """CREATE OR REPLACE FUNCTION admin.redeem_portal_invitation(p_code_hmac text,
                                                           p_birth_date date)
RETURNS TABLE (tenant_id uuid, patient_id uuid, invitation_id uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE inv record; dob date;
BEGIN
  SELECT i.id, i.tenant_id, i.patient_id, i.failed_tries INTO inv
    FROM admin.portal_invitation i
   WHERE i.code_hmac = p_code_hmac AND i.used_at IS NULL AND i.revoked_at IS NULL
     AND i.expires_at > now()
     FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  SELECT p.birth_date INTO dob FROM clinical.patient p WHERE p.id = inv.patient_id;
  IF dob IS NULL OR p_birth_date IS NULL OR dob <> p_birth_date THEN
    UPDATE admin.portal_invitation i
       SET failed_tries = inv.failed_tries + 1,
           revoked_at = CASE WHEN inv.failed_tries + 1 >= 5 THEN now() END,
           updated_at = now()
     WHERE i.id = inv.id;
    RETURN;
  END IF;
  UPDATE admin.portal_invitation i SET used_at = now(), updated_at = now() WHERE i.id = inv.id;
  tenant_id := inv.tenant_id; patient_id := inv.patient_id; invitation_id := inv.id;
  RETURN NEXT;
END $$"""

DOWNGRADE = [
    REDEEM_0011,
    "DROP FUNCTION admin.prepare_portal_invitation_email(uuid, text)",
    "DROP FUNCTION admin.patient_contact_email(uuid)",
    "DROP TRIGGER trg_portal_invitation_email ON admin.portal_invitation",
    "DROP FUNCTION public.shri_portal_invitation_email_guard()",
    "DROP TRIGGER trg_portal_invitation_fixed ON admin.portal_invitation",
    "CREATE TRIGGER trg_portal_invitation_fixed BEFORE UPDATE ON admin.portal_invitation "
    "FOR EACH ROW EXECUTE FUNCTION shri_fixed_columns('patient_id', 'code_hmac', "
    "'issued_by_user_id', 'expires_at')",
    "REVOKE INSERT (APP_COLUMNS), UPDATE (APP_COLUMNS) ON admin.portal_invitation "
    "FROM shri_app",
    "GRANT INSERT, UPDATE ON admin.portal_invitation TO shri_app",
    "DROP INDEX admin.uq_portal_invitation_email_token_hmac",
    """ALTER TABLE admin.portal_invitation
  DROP COLUMN email_prepared_at,
  DROP COLUMN email_token_hmac,
  DROP COLUMN sent_to_masked,
  DROP COLUMN sent_to_hash""",
]


def _sql(statement: str) -> str:
    """The statement with the constants in place (0054's pattern: the SQL stays literal)."""
    return statement.replace("APP_COLUMNS", APP_COLUMNS).replace("ACTOR", ACTOR)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(_sql(statement))


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(_sql(statement))
