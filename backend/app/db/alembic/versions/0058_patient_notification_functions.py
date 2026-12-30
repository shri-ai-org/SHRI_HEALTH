"""The patient's email notifications (#635 Stage 5, D81): the two functions Thulasi's #864 calls.

Both are SECURITY DEFINER, owned by shri_migrator, with search_path pinned to pg_catalog,
pg_temp and every name schema-qualified, nothing for PUBLIC and EXECUTE for shri_integration
only (the partner worker and its hourly reminder job). shri_integration gains no table
privilege. Neither writes anything or an audit row: core's sender audits what it sends.

  admin.patient_notification_email(p_patient)  (address, clinic_name) for a chart with an
      active portal account and a current email (admin.patient_contact_email, 0055: by rank,
      skipping `old` and ended ones); otherwise no row. Pending-setup, disabled and suspended
      accounts get nothing. With a clinic set, only that clinic's chart answers. The account is
      found through 0011's migrator_portal_account_lookup policy before any clinic is known;
      then the clinic is the account's, for the email and the clinic's name, and the caller's
      setting comes back (0055's pattern, without the token).
  admin.appointments_to_remind(p_from, p_to)  (tenant_id, appointment_id, patient_id) for
      `booked` appointments starting in [p_from, p_to) whose patient has an active portal
      account in the same clinic, callable with no clinic set: clinic by clinic, in clinic and
      then start order, each clinic's rows read under its own tenant_isolation, and the
      caller's setting comes back. Only IDs. A missing or empty window gives no rows; a window
      over 48 hours is refused (22023), so it never lists a clinic's whole calendar (the job
      asks for 2 hours, 23 to 25 ahead).

The downgrade drops the two functions; no data was added.

Number: 0058 on 0057 (#909), main's head; numbers follow merge order (Anand, 5 Dec). #874
(also 0058 on 0057) renumbers on whichever lands second.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-30
"""
from __future__ import annotations

from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None

UPGRADE = [
    """CREATE FUNCTION admin.patient_notification_email(p_patient uuid)
RETURNS TABLE (address text, clinic_name text)
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  v_caller_tenant text := current_setting('app.current_tenant_id', true);
  v_tenant uuid;
BEGIN
  SELECT a.tenant_id INTO v_tenant
    FROM admin.portal_account a
   WHERE a.patient_id = p_patient AND a.status = 'active';
  IF NOT FOUND OR (nullif(v_caller_tenant, '') IS NOT NULL
                   AND v_caller_tenant <> v_tenant::text) THEN
    RETURN;
  END IF;
  PERFORM set_config('app.current_tenant_id', v_tenant::text, true);
  address := admin.patient_contact_email(p_patient);
  SELECT t.name INTO clinic_name FROM admin.tenant t WHERE t.id = v_tenant;
  PERFORM set_config('app.current_tenant_id', coalesce(v_caller_tenant, ''), true);
  IF address IS NOT NULL THEN
    RETURN NEXT;
  END IF;
END $function$""",
    "REVOKE ALL ON FUNCTION admin.patient_notification_email(uuid) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION admin.patient_notification_email(uuid) TO shri_integration",
    # The clinics come from 0011's migrator lookup policy on the accounts; each clinic's
    # appointments from its own tenant_isolation, with the clinic set for that loop only.
    """CREATE FUNCTION admin.appointments_to_remind(p_from timestamptz, p_to timestamptz)
RETURNS TABLE (tenant_id uuid, appointment_id uuid, patient_id uuid)
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  v_caller_tenant text := current_setting('app.current_tenant_id', true);
  v_tenant uuid;
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_to <= p_from THEN
    RETURN;
  END IF;
  IF p_to - p_from > interval '48 hours' THEN
    RAISE EXCEPTION 'reminder window over 48 hours' USING ERRCODE = '22023';
  END IF;
  FOR v_tenant IN
    SELECT DISTINCT a.tenant_id FROM admin.portal_account a WHERE a.status = 'active'
     ORDER BY 1
  LOOP
    PERFORM set_config('app.current_tenant_id', v_tenant::text, true);
    RETURN QUERY
      SELECT ap.tenant_id, ap.id, ap.subject_patient_id
        FROM clinical.appointment ap
        JOIN admin.portal_account pa
          ON pa.tenant_id = ap.tenant_id AND pa.patient_id = ap.subject_patient_id
         AND pa.status = 'active'
       WHERE ap.tenant_id = v_tenant AND ap.status = 'booked'
         AND ap.start >= p_from AND ap.start < p_to
       ORDER BY ap.start, ap.id;
  END LOOP;
  PERFORM set_config('app.current_tenant_id', coalesce(v_caller_tenant, ''), true);
END $function$""",
    "REVOKE ALL ON FUNCTION admin.appointments_to_remind(timestamptz, timestamptz) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION admin.appointments_to_remind(timestamptz, timestamptz) "
    "TO shri_integration",
]

DOWNGRADE = [
    "DROP FUNCTION admin.appointments_to_remind(timestamptz, timestamptz)",
    "DROP FUNCTION admin.patient_notification_email(uuid)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
