"""Demo servers delete pre-registrations after 7 days (D96, amended 23 Dec in #800; Vimal's
conditions on #85, 7987557906, and his yes to the double gate, 10:42 UTC the same day).

Added:
  admin.setting_definition   `demo.pre_registration_retention_days` (integer, no default): the
                      switch. Only the demo reset writes it (7), in the demo seed's clinic.
  public.shri_demo_setting_guard   on admin.tenant_setting: only shri_migrator (the migrations
                      and the demo seed) may write that key, so no practice setting, admin
                      screen or API request can turn the purge on.
  admin.purge_demo_pre_registrations()   returns the rows deleted (bigint). EXECUTE for
                      shri_maintenance only; SECURITY DEFINER, owned by shri_migrator. It
                      deletes every request older than 7 days, accepted ones included (their
                      patients stay; the record of who checked the ID and which document goes
                      with the request), but only when both hold:
                        - the clinic is the demo seed's (DEMO_CLINIC, as 0027's demo sign-in;
                          a test keeps it equal to the seed's CLINIC_A), and
                        - that clinic has the switch set to 7.
                      Anywhere else it deletes nothing and returns 0. The 7 days are fixed here,
                      as 0014's 24 hours are. It sets the clinic only for its own work and puts
                      the caller's setting back before it returns.

The job calls it only with SHRI_DEMO=true (core's maintenance job, Thulasi), after
admin.purge_expired_runtime_rows(), whose 30-day rule for every clinic is unchanged.

The downgrade drops the function and the guard, then the key's settings and its definition.

Number: 0054, after the open stack's 0051 to 0053 (#463, #482, #480), on main's 0050; renumbered
onto whichever head is on main at push time (provisional).

Revision ID: 0054
Revises: 0050
Create Date: 2026-12-23
"""
from __future__ import annotations

from alembic import op

revision = "0054"
down_revision = "0050"
branch_labels = None
depends_on = None

#: The demo seed's clinic (app.db.seed.starter's CLINIC_A; a test keeps them equal), as 0027.
DEMO_CLINIC = "0a000000-0000-4000-8000-00000000000a"
#: The switch: the demo reset writes it, nothing else may.
SETTING = "demo.pre_registration_retention_days"
#: How long a demo request stays (D96, amended 23 Dec).
DAYS = 7

UPGRADE = [
    """INSERT INTO admin.setting_definition (id, key, value_type, default_value, description)
VALUES (gen_random_uuid(), 'SETTING_KEY', 'integer', NULL,
        'Demo servers only (D96, amended 23 Dec): pre-registrations are deleted after this many '
        'days. Written by the demo reset in the demo clinic only; no practice can set it.')""",
    """CREATE FUNCTION public.shri_demo_setting_guard() RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
  IF (NEW.setting_key = 'SETTING_KEY'
      OR (TG_OP = 'UPDATE' AND OLD.setting_key = 'SETTING_KEY'))
     AND current_user <> 'shri_migrator' THEN
    RAISE EXCEPTION 'tenant setting %: only the demo reset sets it', NEW.setting_key
      USING ERRCODE = 'P0001', CONSTRAINT = 'demo_setting_reserved';
  END IF;
  RETURN NEW;
END $function$""",
    "CREATE TRIGGER trg_tenant_setting_demo_reserved BEFORE INSERT OR UPDATE "
    "ON admin.tenant_setting FOR EACH ROW EXECUTE FUNCTION public.shri_demo_setting_guard()",
    """CREATE FUNCTION admin.purge_demo_pre_registrations() RETURNS bigint
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  n bigint := 0;
  v_before text := current_setting('app.current_tenant_id', true);
BEGIN
  PERFORM set_config('app.current_tenant_id', 'DEMO_CLINIC', true);
  IF EXISTS (SELECT 1 FROM admin.tenant_setting s
              WHERE s.tenant_id = 'DEMO_CLINIC'::uuid AND s.setting_key = 'SETTING_KEY'
                AND s.value = 'RETENTION') THEN
    DELETE FROM admin.pre_registration r
     WHERE r.tenant_id = 'DEMO_CLINIC'::uuid AND r.created_at < now() - interval 'RETENTION days';
    GET DIAGNOSTICS n = ROW_COUNT;
  END IF;
  PERFORM set_config('app.current_tenant_id', coalesce(v_before, ''), true);
  RETURN n;
END $function$""",
    "REVOKE ALL ON FUNCTION admin.purge_demo_pre_registrations() FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION admin.purge_demo_pre_registrations() TO shri_maintenance",
]

DOWNGRADE = [
    "DROP FUNCTION admin.purge_demo_pre_registrations()",
    "DROP TRIGGER trg_tenant_setting_demo_reserved ON admin.tenant_setting",
    "DROP FUNCTION public.shri_demo_setting_guard()",
    # The demo clinic's row, as the owner with the clinic set (forced row security).
    "SELECT set_config('app.current_tenant_id', 'DEMO_CLINIC', true)",
    "DELETE FROM admin.tenant_setting WHERE setting_key = 'SETTING_KEY'",
    "DELETE FROM admin.setting_definition WHERE key = 'SETTING_KEY'",
]


def _sql(statement: str) -> str:
    """The statement with the constants in place (0027's pattern: the SQL stays literal)."""
    return (statement.replace("SETTING_KEY", SETTING).replace("DEMO_CLINIC", DEMO_CLINIC)
            .replace("RETENTION", str(DAYS)))


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(_sql(statement))


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(_sql(statement))
