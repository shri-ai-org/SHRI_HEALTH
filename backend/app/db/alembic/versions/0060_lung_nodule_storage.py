"""Storage for brain MRI lesion and chest CT lung nodule results (D137, D144; Vimal's #917).

Both imaging analysis tables (0045) gain two kinds and their findings, matching the contract's
ImagingAnalysisKind, ImagingAnalysisFindings and LungNodule (#917's ai.yaml):

  kind                 `ischemic` (DeepISLES on brain MRI, D137) and `lung` (TotalSegmentator
                       lung_nodules on chest CT, D144) join `bleed` and `perfusion`
  lesion_volume_ml     numeric(7,2), 0 to 5000: the contract's lesionVolumeMl (ischemic)
  nodule_count         integer, 0 to 200: noduleCount, every nodule the model outlined (lung)
  nodules              jsonb (lung): the contract's nodules, a JSON array of at most 20
                       LungNodule objects, largest first, exactly min(nodule_count, 20) of
                       them (Vimal on #917), and
                       empty when the count is 0. Each object has exactly `number` (an integer
                       1 to 20, its place in the array: 1 is the largest, the viewer's label),
                       `diameterMm` (a number, 0 to 500) and `volumeMl` (a number, 0 to 5000).
                       Checked by public.shri_lung_nodules_valid(nodules, nodule_count),
                       IMMUTABLE, search_path pinned to pg_catalog, pg_temp, EXECUTE for
                       shri_app only (the one role writing these rows; the owner, shri_migrator,
                       loads the precomputed ones).

Changed, on admin.imaging_analysis and admin.imaging_analysis_precomputed (same names):
  ck_*_kind_codes        the four kinds
  ck_*_findings_by_kind  each kind has its own findings and none of the others': bleed its
                         bleed volume; perfusion the core and at-risk volumes; ischemic the
                         lesion volume; lung the nodule count and the nodules. On
                         imaging_analysis only a succeeded analysis has any (as 0045)
  ck_*_lesion_volume, ck_*_nodule_count, ck_*_nodules_valid  the ranges and the shape
On admin.imaging_analysis only:
  ck_imaging_analysis_lung_precomputed  a lung analysis is always `precomputed` (D144: lung
                         results are computed ahead of time; there is no live run)
  shri_imaging_analysis_guard  a finished analysis keeps its new findings too
  privileges             shri_app's column-limited UPDATE gains the three result columns, as
                         0045 gave it the volumes; the precomputed table stays read-only for it,
                         and no other role gains anything

The downgrade refuses while any analysis or precomputed result of the new kinds exists (in
any clinic), so it never drops a result; otherwise it puts back exactly what 0045 left.

Number: 0060 on 0059 (#874's cover sheets), provisional: numbers follow merge order (Anand,
5 Dec); renumbered at push if another migration lands first.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-30
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None

TABLES = ("imaging_analysis", "imaging_analysis_precomputed")

VALIDATE = """CREATE FUNCTION public.shri_lung_nodules_valid(p_nodules jsonb, p_count integer)
RETURNS boolean
 LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
  v_nodule jsonb;
BEGIN
  -- Never NULL: a CHECK passes on NULL. One test per IF, since SQL may evaluate an OR's
  -- terms in any order and jsonb_object_keys fails on a non-object.
  IF p_nodules IS NULL OR p_count IS NULL THEN
    RETURN false;
  END IF;
  IF jsonb_typeof(p_nodules) <> 'array' THEN
    RETURN false;
  END IF;
  IF jsonb_array_length(p_nodules) <> least(p_count, 20) THEN
    RETURN false;
  END IF;
  FOR i IN 0 .. jsonb_array_length(p_nodules) - 1 LOOP
    v_nodule := p_nodules -> i;
    IF jsonb_typeof(v_nodule) <> 'object' THEN
      RETURN false;
    END IF;
    IF NOT v_nodule ?& ARRAY['number', 'diameterMm', 'volumeMl']
       OR (SELECT count(*) FROM jsonb_object_keys(v_nodule)) <> 3 THEN
      RETURN false;
    END IF;
    IF jsonb_typeof(v_nodule -> 'number') <> 'number'
       OR jsonb_typeof(v_nodule -> 'diameterMm') <> 'number'
       OR jsonb_typeof(v_nodule -> 'volumeMl') <> 'number' THEN
      RETURN false;
    END IF;
    -- A whole number (1.0 is not one here), its place: 1 is the largest.
    IF (v_nodule ->> 'number') !~ '^[0-9]+$'
       OR (v_nodule ->> 'number')::numeric <> i + 1 THEN
      RETURN false;
    END IF;
    IF (v_nodule ->> 'diameterMm')::numeric NOT BETWEEN 0 AND 500
       OR (v_nodule ->> 'volumeMl')::numeric NOT BETWEEN 0 AND 5000 THEN
      RETURN false;
    END IF;
  END LOOP;
  RETURN true;
END $function$"""

#: The findings of each kind, as the models write them (ai.FINDINGS_BY_KIND).
FINDINGS_BY_KIND = (
    "CASE kind WHEN 'bleed' THEN bleed_volume_ml IS NOT NULL AND num_nonnulls(core_volume_ml, "
    "at_risk_volume_ml, lesion_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'perfusion' THEN core_volume_ml IS NOT NULL AND at_risk_volume_ml IS NOT NULL "
    "AND num_nonnulls(bleed_volume_ml, lesion_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'ischemic' THEN lesion_volume_ml IS NOT NULL AND num_nonnulls(bleed_volume_ml, "
    "core_volume_ml, at_risk_volume_ml, nodule_count, nodules) = 0 "
    "WHEN 'lung' THEN nodule_count IS NOT NULL AND nodules IS NOT NULL "
    "AND num_nonnulls(bleed_volume_ml, core_volume_ml, at_risk_volume_ml, lesion_volume_ml) = 0 "
    "ELSE false END")
FINDINGS = {
    "imaging_analysis": (
        "CASE WHEN status <> 'succeeded' THEN num_nonnulls(bleed_volume_ml, core_volume_ml, "
        "at_risk_volume_ml, lesion_volume_ml, nodule_count, nodules, overlay_series_uid) = 0 "
        f"ELSE {FINDINGS_BY_KIND} END"),
    "imaging_analysis_precomputed": FINDINGS_BY_KIND,
}
#: 0045's, for the downgrade.
FINDINGS_0045 = {
    "imaging_analysis": (
        "CASE WHEN status <> 'succeeded' THEN num_nonnulls(bleed_volume_ml, core_volume_ml, "
        "at_risk_volume_ml, overlay_series_uid) = 0 WHEN kind = 'bleed' THEN bleed_volume_ml "
        "IS NOT NULL AND num_nonnulls(core_volume_ml, at_risk_volume_ml) = 0 ELSE "
        "core_volume_ml IS NOT NULL AND at_risk_volume_ml IS NOT NULL AND bleed_volume_ml IS "
        "NULL END"),
    "imaging_analysis_precomputed": (
        "CASE kind WHEN 'bleed' THEN bleed_volume_ml IS NOT NULL AND num_nonnulls(core_volume_ml, "
        "at_risk_volume_ml) = 0 ELSE core_volume_ml IS NOT NULL AND at_risk_volume_ml IS NOT "
        "NULL AND bleed_volume_ml IS NULL END"),
}
KINDS, KINDS_0045 = "'bleed', 'perfusion', 'ischemic', 'lung'", "'bleed', 'perfusion'"

#: 0045's guard, frozen in sql_0045; the new one also keeps the three new findings.
GUARD_0045 = (pathlib.Path(__file__).with_name("sql_0045") / "03_functions.sql").read_text(
).replace("CREATE FUNCTION public.shri_imaging_analysis_guard()",
          "CREATE OR REPLACE FUNCTION public.shri_imaging_analysis_guard()")
GUARD = """CREATE OR REPLACE FUNCTION public.shri_imaging_analysis_guard() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.status IN ('succeeded', 'failed') THEN
    IF OLD.acknowledged_at IS NOT NULL
       OR (NEW.status, NEW.precomputed, NEW.completed_at, NEW.model_name, NEW.model_version,
           NEW.model_license, NEW.runtime_seconds, NEW.bleed_volume_ml, NEW.core_volume_ml,
           NEW.at_risk_volume_ml, NEW.lesion_volume_ml, NEW.nodule_count, NEW.nodules,
           NEW.overlay_series_uid, NEW.failure_reason)
          IS DISTINCT FROM
          (OLD.status, OLD.precomputed, OLD.completed_at, OLD.model_name, OLD.model_version,
           OLD.model_license, OLD.runtime_seconds, OLD.bleed_volume_ml, OLD.core_volume_ml,
           OLD.at_risk_volume_ml, OLD.lesion_volume_ml, OLD.nodule_count, OLD.nodules,
           OLD.overlay_series_uid, OLD.failure_reason) THEN
      RAISE EXCEPTION 'imaging analysis %: it % and keeps its result', OLD.id, OLD.status
        USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_analysis_final';
    END IF;
  ELSIF OLD.status = 'running' AND NEW.status = 'queued' THEN
    RAISE EXCEPTION 'imaging analysis %: a running job does not go back to the queue', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_analysis_forward_only';
  END IF;
  RETURN NEW;
END $$"""

def _checks(table: str) -> list[tuple[str, str]]:
    return [(f"ck_{table}_lesion_volume", "lesion_volume_ml BETWEEN 0 AND 5000"),
            (f"ck_{table}_nodule_count", "nodule_count BETWEEN 0 AND 200"),
            (f"ck_{table}_nodules_valid",
             "nodules IS NULL OR public.shri_lung_nodules_valid(nodules, nodule_count)")]


def upgrade() -> None:
    op.execute(VALIDATE)
    op.execute("REVOKE ALL ON FUNCTION public.shri_lung_nodules_valid(jsonb, integer) "
               "FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.shri_lung_nodules_valid(jsonb, integer) "
               "TO shri_app")
    for table in TABLES:
        op.execute(f"ALTER TABLE admin.{table} ADD COLUMN lesion_volume_ml numeric(7, 2), "
                   "ADD COLUMN nodule_count integer, ADD COLUMN nodules jsonb")
        op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT ck_{table}_kind_codes, "
                   f"ADD CONSTRAINT ck_{table}_kind_codes CHECK (kind IN ({KINDS}))")
        op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT ck_{table}_findings_by_kind, "
                   f"ADD CONSTRAINT ck_{table}_findings_by_kind CHECK ({FINDINGS[table]})")
        for name, check in _checks(table):
            op.execute(f"ALTER TABLE admin.{table} ADD CONSTRAINT {name} CHECK ({check})")
    op.execute("ALTER TABLE admin.imaging_analysis ADD CONSTRAINT "
               "ck_imaging_analysis_lung_precomputed CHECK (kind <> 'lung' OR precomputed)")
    op.execute("GRANT UPDATE (lesion_volume_ml, nodule_count, nodules) "
               "ON admin.imaging_analysis TO shri_app")
    op.execute(GUARD)


def downgrade() -> None:
    # Every clinic's rows, as 0045's downgrade checks its files: never drop a result.
    for table in TABLES:
        op.execute(f"""
ALTER TABLE admin.{table} NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.{table} WHERE kind IN ('ischemic', 'lung')) THEN
    RAISE EXCEPTION 'admin.{table} has ischemic or lung results: remove them before '
      'downgrading 0060' USING ERRCODE = 'P0001';
  END IF;
END $$;
ALTER TABLE admin.{table} FORCE ROW LEVEL SECURITY;
""")  # noqa: S608 (the two table names above, never input)
    op.execute(GUARD_0045)
    op.execute("ALTER TABLE admin.imaging_analysis DROP CONSTRAINT "
               "ck_imaging_analysis_lung_precomputed")
    for table in TABLES:
        for name, _ in _checks(table):
            op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT ck_{table}_findings_by_kind, "
                   f"ADD CONSTRAINT ck_{table}_findings_by_kind CHECK ({FINDINGS_0045[table]})")
        op.execute(f"ALTER TABLE admin.{table} DROP CONSTRAINT ck_{table}_kind_codes, "
                   f"ADD CONSTRAINT ck_{table}_kind_codes CHECK (kind IN ({KINDS_0045}))")
        # Their column privileges go with them.
        op.execute(f"ALTER TABLE admin.{table} DROP COLUMN lesion_volume_ml, "
                   "DROP COLUMN nodule_count, DROP COLUMN nodules")
    op.execute("DROP FUNCTION public.shri_lung_nodules_valid(jsonb, integer)")
