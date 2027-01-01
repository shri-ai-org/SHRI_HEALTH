"""Scan cover sheets and the Media tab's storage (#635 W11; contract #839).

New table, clinic-scoped with forced RLS:
  admin.cover_sheet   one printed cover sheet: the patient, and optionally one visit, one order
                      and one document category (each the patient's, by same-patient keys), its
                      code (eight characters of the contract's 30-character alphabet, unique per
                      clinic), its printable PDF (a file of purpose `cover-sheet`), when it
                      expires (30 days after it was made), and once it files its scan, when and
                      the document (unique: a document is filed by at most one sheet). Its
                      status is read: `used` once it filed, `expired` after `expires_at`,
                      otherwise `active`.

Changed:
  clinical.document_reference  `ext_service_request_id`, the order a document answers (a paper
                      lab result), the same patient's
  ck_binary_object_purpose_codes, ck_binary_object_generated_clean,
  ck_binary_object_clean_when_scanned  `cover-sheet` joins the file purposes, made by the server
                      and clean from the start, like a receipt (0023, 0053)
  admin.code_system   `SHRI-DOC-CAT`, the Media tab's document categories (a
                      document_reference_category coding)

Rules:
  shri_fixed_columns     the patient, visit, order, category, code, PDF, expiry and creation of a
                         sheet never change
  shri_cover_sheet_guard a sheet files one scan, once
  privileges             shri_app SELECT, INSERT, and UPDATE of the filing columns only; never
                         DELETE. No other role has any: the portal and /fhir never see a sheet.

Frozen SQL in sql_0059/:
  01_tables.sql       generated from the models: the table, its keys and indexes, and the
                      document's new column and keys
  02_rls_grants.sql   generated (rls_sql)
  03_functions.sql    hand-written: the guard
  04_triggers.sql     generated (GUARDS)
  05_seed.sql         generated: the code system

Number: 0059 on 0058 (the patient notification functions, #937); numbers follow merge order
(Anand, 5 Dec). Was 0057 on 0056; renumbered after #909 (0057) and #937 (0058) merged.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-28
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0059")
FILES = ["01_tables.sql", "02_rls_grants.sql", "03_functions.sql", "04_triggers.sql",
         "05_seed.sql"]

#: The file purposes before 0059 (0045's), and the files the server makes (0053's).
PURPOSES = ("'insurance-card', 'identity', 'receipt', 'encounter-audio', 'after-visit-summary', "
            "'document', 'fax', 'ccda', 'export', 'onboarding-import', 'imaging', "
            "'dicom-import'")
SERVER_MADE = "'receipt', 'after-visit-summary', 'imaging', 'export'"


def _constraints(purposes: str, generated: str) -> str:
    return f"""
ALTER TABLE admin.binary_object
  DROP CONSTRAINT ck_binary_object_purpose_codes,
  DROP CONSTRAINT ck_binary_object_generated_clean,
  DROP CONSTRAINT ck_binary_object_clean_when_scanned,
  ADD CONSTRAINT ck_binary_object_purpose_codes CHECK (purpose IN ({purposes})),
  ADD CONSTRAINT ck_binary_object_generated_clean
    CHECK (purpose NOT IN ({generated}) OR state = 'clean'),
  ADD CONSTRAINT ck_binary_object_clean_when_scanned
    CHECK (state <> 'clean' OR scan_status = 'clean' OR purpose IN ({generated}));
"""


def upgrade() -> None:
    op.execute(_constraints(f"{PURPOSES}, 'cover-sheet'", f"{SERVER_MADE}, 'cover-sheet'"))
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    # Every clinic's rows, as 0045's downgrade checks its files.
    op.execute("""
ALTER TABLE admin.binary_object NO FORCE ROW LEVEL SECURITY;
ALTER TABLE clinical.document_reference NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.binary_object WHERE purpose = 'cover-sheet')
     OR EXISTS (SELECT 1 FROM clinical.document_reference
                 WHERE ext_service_request_id IS NOT NULL) THEN
    RAISE EXCEPTION 'cover sheets or documents linked to orders exist: remove them before '
      'downgrading 0059' USING ERRCODE = 'P0001';
  END IF;
END $$;
ALTER TABLE admin.binary_object FORCE ROW LEVEL SECURITY;
ALTER TABLE clinical.document_reference FORCE ROW LEVEL SECURITY;
""")
    # Its triggers, policies, grants, indexes and keys go with the table.
    op.execute("DROP TABLE admin.cover_sheet")
    op.execute("DROP FUNCTION public.shri_cover_sheet_guard()")
    op.execute("ALTER TABLE clinical.document_reference DROP COLUMN ext_service_request_id")
    op.execute(_constraints(PURPOSES, SERVER_MADE))
    op.execute("DELETE FROM admin.code_system WHERE code = 'SHRI-DOC-CAT'")
