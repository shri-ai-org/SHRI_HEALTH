"""The radiology report's accession number and the radiologist who signed it (Vimal's list of
30 Dec, item 3; contract #954's `accessionNumber` and `signedBy`; Anand's decision of 31 Dec).

Changed, on clinical.diagnostic_report:
  ext_accession_number  the performing department's accession number for the study, as its
                        report gives it (at most 64 characters, never blank when present)
  ext_interpreter_name  the radiologist who read and signed the report, as the report names
                        them, for example "Alan Whitcombe, MD" (FHIR's resultsInterpreter by
                        display: an outside reader is not one of the clinic's practitioners; at
                        most 200 characters, never blank when present)

Both optional: a lab report, and a report filed before this, has neither. They are written when
the report is recorded; once it is final, the final-result guard keeps them as they are, as it
does every other column, until the report is amended or corrected. The table keeps its grants
(shri_app's are table-wide), its row security and its portal and /fhir policies; neither column
is served on /fhir yet.

The downgrade drops both columns and their checks.

Number: 0062 on 0061 (the audit chain check, #967); numbers follow merge order, renumbered at
push if another migration lands first.

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-31
"""
from __future__ import annotations

from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE clinical.diagnostic_report ADD COLUMN ext_accession_number varchar(64), "
    "ADD COLUMN ext_interpreter_name varchar(200)",
    "ALTER TABLE clinical.diagnostic_report ADD CONSTRAINT "
    "ck_diagnostic_report_accession_number_text CHECK (ext_accession_number IS NULL OR "
    "(ext_accession_number = btrim(ext_accession_number) AND ext_accession_number <> ''))",
    "ALTER TABLE clinical.diagnostic_report ADD CONSTRAINT "
    "ck_diagnostic_report_interpreter_name_text CHECK (ext_interpreter_name IS NULL OR "
    "(ext_interpreter_name = btrim(ext_interpreter_name) AND ext_interpreter_name <> ''))",
]

DOWNGRADE = [
    "ALTER TABLE clinical.diagnostic_report DROP CONSTRAINT "
    "ck_diagnostic_report_interpreter_name_text, "
    "DROP CONSTRAINT ck_diagnostic_report_accession_number_text",
    "ALTER TABLE clinical.diagnostic_report DROP COLUMN ext_interpreter_name, "
    "DROP COLUMN ext_accession_number",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
