"""The procedure note's details and the procedure consent (#635 W9; Vimal's asks on #85, 16 Dec).

Changed:
  clinical.composition    ext_procedure_details: a procedure note's structured details, one JSON
                          object (ck_composition_procedure_details_object), NULL on every other
                          note; its shape (asaClass, sedation, medicationsGiven, consentId) is
                          the encounters service's check. The portal reads it with the rest of
                          the note (its column-limited SELECT gains the column).
  ck_consent_ext_kind_codes and ck_consent_requirement_kind_codes
                          `procedure` joins the consent kinds: one consent per planned
                          procedure, so create_consent never makes an earlier one inactive.

What follows from the existing rules, unchanged:
  history       every version keeps it: the snapshot copies the whole row (to_jsonb), so a saved
                version keeps its own details (snapshot -> 'ext_procedure_details').
  guard         shri_composition_guard freezes every column of a signed note but its status
                and co-signature, so the details never change once signed.
  digest        _note_digest signs them only when present, so the digest of every note signed
                before stays the same.
  /fhir         0006's restricted-chart policy is by patient, so it covers the column too.

The downgrade refuses while a note has details or a procedure consent exists.

Number: 0046 on 0045 (W7's, #680); numbers follow merge order (Anand, 5 Dec).

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-16
"""
from __future__ import annotations

from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

KINDS = ("'treatment', 'privacy-notice', 'ambient-recording', 'telehealth', 'research', "
         "'information-sharing', 'financial'")
KIND_CHECKS = (("clinical.consent", "ext_kind", "ck_consent_ext_kind_codes"),
               ("admin.consent_requirement", "kind", "ck_consent_requirement_kind_codes"))


def _kinds(kinds: str) -> None:
    for table, column, name in KIND_CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}, "
                   f"ADD CONSTRAINT {name} CHECK ({column} IN ({kinds}))")


def upgrade() -> None:
    op.execute("ALTER TABLE clinical.composition ADD COLUMN ext_procedure_details jsonb, "
               "ADD CONSTRAINT ck_composition_procedure_details_object "
               "CHECK (ext_procedure_details IS NULL OR "
               "jsonb_typeof(ext_procedure_details) = 'object')")
    op.execute("GRANT SELECT (ext_procedure_details) ON clinical.composition TO shri_portal")
    _kinds(KINDS + ", 'procedure'")


def downgrade() -> None:
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM clinical.composition WHERE ext_procedure_details IS NOT NULL) THEN
    RAISE EXCEPTION 'a note has procedure details: 0046 cannot be downgraded'
      USING ERRCODE = 'P0001';
  END IF;
  IF EXISTS (SELECT 1 FROM clinical.consent WHERE ext_kind = 'procedure')
     OR EXISTS (SELECT 1 FROM admin.consent_requirement WHERE kind = 'procedure') THEN
    RAISE EXCEPTION 'a procedure consent exists: 0046 cannot be downgraded'
      USING ERRCODE = 'P0001';
  END IF;
END $$""")
    _kinds(KINDS)
    op.execute("ALTER TABLE clinical.composition DROP COLUMN ext_procedure_details")
