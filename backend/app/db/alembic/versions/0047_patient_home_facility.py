"""The patient's home facility (D138 (1a), #704; Vimal's ask on #85, 7870511752).

Changed:
  clinical.patient    ext_home_facility_id: the facility the patient was registered at, the
                      contract's homeFacilityId; NULL only where the clinic has no facility. A
                      clinic-carrying key (fk_patient_ext_home_facility_id_tenant), so it can
                      only name a facility of the patient's own clinic.

The backfill, for every existing patient, clinic by clinic (nothing on main records where a
patient was registered, so it is taken from what the chart shows):
  1. the facility of the patient's earliest visit or appointment, whichever came first
     (entered-in-error ones and those with no facility don't count, as in core's D138 check);
  2. otherwise the clinic's main facility: the active facility with the most visits and
     appointments (where the clinic works), then the first created, then the lowest ID;
  3. otherwise, with no active facility, the same order over all of the clinic's facilities.
It runs as the owner with each clinic set in turn, so row security applies to every write as
for any other; only the list of clinics is read with admin.tenant's row security unforced, in
the migration's own transaction (as 0040's downgrade does).

What follows from the existing rules, unchanged:
  history     the backfill is a change to the patient like any other: each patient gets one new
              version (no user, the migration's time), and its snapshot carries the facility,
              so the history shows when it was set. The ETag moves once. The deferred history
              trigger is fired within each clinic's turn, while that clinic is set.
  row rules   the clinic policy and the portal's own-chart policy cover the column with the
              rest of the row; /fhir's restricted-chart policy is by patient. No new grant.
  seed        the demo seed sets it for every patient it writes (seed/demo.py).

The downgrade drops the column and its keys. A registering facility recorded after the upgrade
is lost with it; turn off core's CHART_ACCESS_BY_FACILITY first, since it reads the column.

Number: 0047 on 0046 (W9's, #702); numbers follow merge order (Anand, 5 Dec).

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-21
"""
from __future__ import annotations

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

BACKFILL = """
DO $$
DECLARE
  clinics uuid[] := ARRAY(SELECT id FROM admin.tenant ORDER BY id);
  clinic uuid;
  main uuid;
BEGIN
  FOREACH clinic IN ARRAY clinics LOOP
    PERFORM pg_catalog.set_config('app.current_tenant_id', clinic::text, true);
    SELECT f.id INTO main
      FROM admin.facility f
     ORDER BY f.is_active DESC,
              (SELECT count(*) FROM clinical.encounter e
                WHERE e.ext_facility_id = f.id AND e.status <> 'entered-in-error')
              + (SELECT count(*) FROM clinical.appointment a
                  WHERE a.ext_facility_id = f.id AND a.status <> 'entered-in-error') DESC,
              f.created_at, f.id
     LIMIT 1;
    UPDATE clinical.patient p
       SET ext_home_facility_id = coalesce(
         (SELECT x.facility_id
            FROM (SELECT e.ext_facility_id AS facility_id,
                         coalesce(e.period_start, e.created_at) AS at, e.id
                    FROM clinical.encounter e
                   WHERE e.subject_patient_id = p.id AND e.ext_facility_id IS NOT NULL
                     AND e.status <> 'entered-in-error'
                  UNION ALL
                  SELECT a.ext_facility_id, coalesce(a.start, a.created_at), a.id
                    FROM clinical.appointment a
                   WHERE a.subject_patient_id = p.id AND a.ext_facility_id IS NOT NULL
                     AND a.status <> 'entered-in-error') x
           ORDER BY x.at, x.id LIMIT 1),
         main)
     WHERE p.ext_home_facility_id IS NULL;
    -- The history trigger is deferred and reads the patient as the owner under the clinic
    -- setting: fire it now, while this clinic is set, or at commit it would see no row.
    SET CONSTRAINTS ALL IMMEDIATE;
    SET CONSTRAINTS ALL DEFERRED;
  END LOOP;
  PERFORM pg_catalog.set_config('app.current_tenant_id', '', true);
END $$"""


def upgrade() -> None:
    op.execute("ALTER TABLE clinical.patient ADD COLUMN ext_home_facility_id uuid")
    op.execute("ALTER TABLE clinical.patient "
               "ADD CONSTRAINT fk_patient_ext_home_facility_id_facility "
               "FOREIGN KEY (ext_home_facility_id) REFERENCES admin.facility (id), "
               "ADD CONSTRAINT fk_patient_ext_home_facility_id_tenant "
               "FOREIGN KEY (tenant_id, ext_home_facility_id) "
               "REFERENCES admin.facility (tenant_id, id)")
    op.execute("ALTER TABLE admin.tenant NO FORCE ROW LEVEL SECURITY")
    op.execute(BACKFILL)
    op.execute("ALTER TABLE admin.tenant FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE clinical.patient "
               "DROP CONSTRAINT fk_patient_ext_home_facility_id_tenant, "
               "DROP CONSTRAINT fk_patient_ext_home_facility_id_facility, "
               "DROP COLUMN ext_home_facility_id")
