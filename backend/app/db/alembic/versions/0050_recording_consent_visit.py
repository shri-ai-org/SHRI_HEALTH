"""A recording consent's visit, and no recording on a withdrawal (#635 Stage 2; Vimal's ask on
#85, 7882577097; Anand's answers there, 7902634014, points 1 and 4).

Changed:
  clinical.consent    ext_encounter_id: the visit an ambient-recording consent covers (the
                      contract's "a consent covers one visit"), optional; a same-patient key
                      (fk_consent_ext_encounter_id_same_patient) and a clinic-carrying key, so it
                      can only name a visit of the same patient. Only an ambient-recording consent
                      names one (ck_consent_visit_for_recording_only).
  shri_audio_consent_check   a recording (admin.audio_recording) is refused, as before, unless
                      its consent is active and in its period, and now also when that consent is
                      a withdrawal (provision `deny`) or covers another visit. Until now the
                      check didn't look at permit or deny, so a recording could point at a
                      withdrawal. A consent with no provision type counts as a permit, as every
                      consent written before this migration does; a consent with no visit covers
                      any visit, as before.

What follows from the existing rules, unchanged: the consent's history carries the column with
the rest of the row; the clinic policy, the portal's own-chart policy and /fhir's restricted-chart
policy cover it; no new grant. The function pins its search path (pg_catalog, pg_temp) and names
every table with its schema, as #463 will ask of every trigger function; #463 keeps this body when
it pins the rest.

The downgrade restores the function as it was (0002's), then drops the column and its keys (a
visit recorded on a consent after the upgrade is lost with it).

Number: 0050 on main's 0049 (#741), the next free number at push time; the older stack (#463,
#482, #480) moves up when it merges.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-21
"""
from __future__ import annotations

from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

CHECK = """
CREATE OR REPLACE FUNCTION public.shri_audio_consent_check()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM clinical.consent c WHERE c.id = NEW.consent_id
                   AND c.status = 'active'
                   AND c.provision_type IS DISTINCT FROM 'deny'
                   AND (c.ext_encounter_id IS NULL OR c.ext_encounter_id = NEW.encounter_id)
                   AND (c.provision_period_start IS NULL OR c.provision_period_start <= now())
                   AND (c.provision_period_end IS NULL OR c.provision_period_end > now())) THEN
    RAISE EXCEPTION 'audio recording needs an active ambient-recording consent that permits '
      'it, for this visit (consent %)', NEW.consent_id USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $function$"""

# The version before this migration (0002's sql/10_rules.sql), word for word.
CHECK_BEFORE = """
CREATE OR REPLACE FUNCTION public.shri_audio_consent_check()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM consent c WHERE c.id = NEW.consent_id AND c.status = 'active'
                   AND (c.provision_period_start IS NULL OR c.provision_period_start <= now())
                   AND (c.provision_period_end IS NULL OR c.provision_period_end > now())) THEN
    RAISE EXCEPTION 'audio recording needs an active ambient-recording consent (consent %)',
      NEW.consent_id USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $function$"""


def upgrade() -> None:
    op.execute("ALTER TABLE clinical.consent ADD COLUMN ext_encounter_id uuid")
    op.execute("ALTER TABLE clinical.consent "
               "ADD CONSTRAINT ck_consent_visit_for_recording_only CHECK "
               "(ext_encounter_id IS NULL OR ext_kind = 'ambient-recording'), "
               "ADD CONSTRAINT fk_consent_ext_encounter_id_encounter "
               "FOREIGN KEY (ext_encounter_id) REFERENCES clinical.encounter (id), "
               "ADD CONSTRAINT fk_consent_ext_encounter_id_same_patient "
               "FOREIGN KEY (patient_id, ext_encounter_id) "
               "REFERENCES clinical.encounter (subject_patient_id, id) "
               "DEFERRABLE INITIALLY IMMEDIATE, "
               "ADD CONSTRAINT fk_consent_ext_encounter_id_tenant "
               "FOREIGN KEY (tenant_id, ext_encounter_id) "
               "REFERENCES clinical.encounter (tenant_id, id)")
    op.execute(CHECK)


def downgrade() -> None:
    op.execute(CHECK_BEFORE)
    op.execute("ALTER TABLE clinical.consent "
               "DROP CONSTRAINT fk_consent_ext_encounter_id_tenant, "
               "DROP CONSTRAINT fk_consent_ext_encounter_id_same_patient, "
               "DROP CONSTRAINT fk_consent_ext_encounter_id_encounter, "
               "DROP CONSTRAINT ck_consent_visit_for_recording_only, "
               "DROP COLUMN ext_encounter_id")
