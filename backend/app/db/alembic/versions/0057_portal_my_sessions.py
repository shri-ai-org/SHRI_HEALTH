"""The patient's own portal sessions (contract #859: listMyPortalSessions, GET /portal/me/sessions,
and signOutOfPortalEverywhere, POST /portal/auth/logout-everywhere; the names Thulasi asked for).

Two functions for shri_portal (portal_db: app.current_tenant_id and app.current_patient_id set,
no user). Each is SECURITY DEFINER, owned by shri_migrator, with search_path pinned to
pg_catalog, pg_temp and every name schema-qualified, nothing for PUBLIC and EXECUTE for
shri_portal only. The account is always the session patient's own (her portal_account in the
session clinic), never an argument, so no patient reaches another account's sessions.
shri_portal still holds no privilege on admin.portal_session or admin.portal_account; 0011's
tenant_isolation policy (forced row security) is the functions' reach, limited further to the
session patient's account in each WHERE.

  admin.portal_my_sessions(p_current_session_id)  the account's live sessions (not revoked,
      before both idle_expires_at and expires_at) as (id, current, created_at, last_active_at,
      idle_expires_at, expires_at): `current` is true only for the row whose id is the one
      given (core passes its own session's), which comes first; then the most recently used
      (last_activity_at), then by id. At most 100 (the contract's maxItems); an account has a
      few. Never a token, its hash, the Keycloak session ID or the sign-in method. Reading
      changes nothing, so it never extends a session.
  admin.portal_end_my_sessions()  in one statement sets revoked_at (and updated_at) to now() on
      every session of the account not yet revoked, this one included, and returns each one's
      (session_id, keycloak_sid), the sid NULL for a demo-phone session, so core can end the
      patient realm's sessions and write its one audit row (x-audit E, security). An idle-
      expired session that was never revoked is ended too: the patient realm keeps its SSO
      session 35 minutes idle (infra/keycloak/realms/shri-patients.json) against the portal's
      15, so its Keycloak session may still be alive. A session already revoked is left as it
      is. Nothing to end returns no rows, and a second call ends nothing new. It writes no
      audit row (core does).

Both refuse without a session patient (no clinic or patient set, or the patient not in the
session clinic): P0002, as admin.portal_record_export (0053) and admin.portal_create_message
(0039) do.

The downgrade drops the two functions; no data was added.

Number: 0057 on 0056 (the therapy plans, #635 W10), main's head; numbers follow merge order
(Anand, 5 Dec). It may merge before or after #874 (also 0057 on 0056): whichever lands second
renumbers on the other.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-29
"""
from __future__ import annotations

from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None

TENANT = "NULLIF(pg_catalog.current_setting('app.current_tenant_id', true), '')::uuid"
PATIENT = "NULLIF(pg_catalog.current_setting('app.current_patient_id', true), '')::uuid"

NO_PATIENT = """
  IF v_tenant IS NULL OR v_patient IS NULL OR NOT EXISTS (
       SELECT 1 FROM clinical.patient p WHERE p.id = v_patient AND p.tenant_id = v_tenant) THEN
    RAISE EXCEPTION 'no portal patient' USING ERRCODE = 'P0002';
  END IF;"""

# S608: every piece put into this SQL is a constant of this file. The output columns are
# variables inside a plpgsql body, so every column below is named through its table's alias.
FUNCTIONS_SQL = f"""
CREATE FUNCTION admin.portal_my_sessions(p_current_session_id uuid)
RETURNS TABLE (id uuid, current boolean, created_at timestamptz, last_active_at timestamptz,
               idle_expires_at timestamptz, expires_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := {TENANT};
  v_patient uuid := {PATIENT};
BEGIN{NO_PATIENT}
  RETURN QUERY
  SELECT s.id, coalesce(s.id = p_current_session_id, false), s.created_at, s.last_activity_at,
         s.idle_expires_at, s.expires_at
    FROM admin.portal_session s
    JOIN admin.portal_account a ON a.id = s.account_id AND a.tenant_id = s.tenant_id
   WHERE a.tenant_id = v_tenant AND a.patient_id = v_patient
     AND s.revoked_at IS NULL AND s.idle_expires_at > now() AND s.expires_at > now()
   ORDER BY coalesce(s.id = p_current_session_id, false) DESC, s.last_activity_at DESC, s.id
   LIMIT 100;
END $$;

CREATE FUNCTION admin.portal_end_my_sessions()
RETURNS TABLE (session_id uuid, keycloak_sid text)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := {TENANT};
  v_patient uuid := {PATIENT};
BEGIN{NO_PATIENT}
  RETURN QUERY
  WITH ended AS (
    UPDATE admin.portal_session s SET revoked_at = now(), updated_at = now()
      FROM admin.portal_account a
     WHERE a.id = s.account_id AND a.tenant_id = s.tenant_id
       AND a.tenant_id = v_tenant AND a.patient_id = v_patient
       AND s.revoked_at IS NULL
    RETURNING s.id, s.keycloak_sid)
  SELECT e.id, e.keycloak_sid::text FROM ended e ORDER BY e.id;
END $$;
"""  # noqa: S608

FUNCTIONS = ["admin.portal_my_sessions(uuid)", "admin.portal_end_my_sessions()"]


def upgrade() -> None:
    op.execute(FUNCTIONS_SQL)
    for function in FUNCTIONS:
        op.execute(f"ALTER FUNCTION {function} OWNER TO shri_migrator; "
                   f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC; "
                   f"GRANT EXECUTE ON FUNCTION {function} TO shri_portal;")


def downgrade() -> None:
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}")
