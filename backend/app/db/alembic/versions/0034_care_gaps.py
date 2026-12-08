"""Care gaps for the clinician AI (FRS §3.4 care gaps; slice B): a platform table of care-gap
rules, and admin.care_gaps(patient, as_of), which evaluates them for one patient.

Revision 0034 follows 0029 on main. 0030 (#463), 0031 (#474), 0032 (#480) and 0033 (#482) are
open drafts; the chain is re-parented at merge, and nothing approved is renumbered.

  admin.care_gap_rule
      One rule per code: who it applies to (ICD-10-CM code prefixes and/or SNOMED CT codes of an
      active Condition, and/or an age range and a sex), what record closes it (measure_kind and
      its codings as `<system URI>|<code>`, plus at most one alternative with its own interval,
      for colonoscopy-or-FIT), interval_months (NULL: once is enough; for vital-each-visit, the
      window looked back over), a short description, source_text (who published the public
      guideline, in our own words, and how the rule was checked against it), source_citation
      (each page's title, date and address; never quoted text), review_status and is_active.
      tenant_id NULL is a platform rule: every clinic reads it (tenant_read), shri_app has
      SELECT only, and no role writes one. The ten platform rules (diabetes: HbA1c, urine ACR,
      kidney function, eye exam, foot exam, lipids, blood pressure at each visit; preventive:
      influenza, pneumococcal, colorectal screening) are inserted as the owner with RLS unforced
      for that statement, as 0013 inserted the prescription rules. Every one is
      `to-be-reviewed-by-a-clinician`: none has been reviewed by a clinician yet. The diabetes
      rules follow CDC's diabetes care schedule, NIDDK's pages and the FDA metformin label
      (blood pressure looked back over 6 months), and the pneumococcal rule starts at 50 (CDC
      adult schedule notes, 2025): self-reviewed from public sources on 2026-12-01; not a
      clinician review. Influenza (ACIP 2025) and colorectal screening (USPSTF 2021) as named.
      Contract #493: code matches ruleId (^[a-z0-9][a-z0-9-]{1,63}$, VARCHAR(64) and a CHECK),
      source_text is at most 200 characters and source_citation at most 300.
  admin.care_gaps(p_patient_id uuid, p_as_of date DEFAULT NULL)
      For each active rule whose population includes the patient on as_of (NULL: today in the
      clinic's time zone): rule_code, rule_name, status (met, due, overdue, unknown),
      status_reason (never NULL, met included), last_done, next_due, evidence (the IDs of the
      records behind last_done, the latest first) and evidence_types (their FHIR resource
      types, same order: Observation, Procedure or Immunization), population_evidence (the
      Conditions that put the patient in scope) and population_evidence_types (Condition each),
      source_text, source_citation and review_status: contract #493's CareGap, whose
      CareGapRecordRef is each (type, ID) pair. The rules of met, due, overdue and unknown are in
      sql_0034/03_care_gaps.sql. STABLE SECURITY INVOKER: it runs as the caller, so the
      caller's row security applies (another clinic's patient gives no rows) and break-glass
      for a restricted chart stays the API's check (D37), as for any chart read. search_path
      pinned to pg_catalog, pg_temp, every name schema-qualified; owner shri_migrator, nothing
      for PUBLIC, EXECUTE for shri_app only (not shri_portal: the AI tool is the clinician's).

Frozen SQL in sql_0034/:
  01_care_gap_rule.sql   the table, its row security and privileges (as generated)
  02_platform_rules.sql  the ten platform rules (as generated), RLS unforced for the insert only
  03_care_gaps.sql       the function (hand-written)
  90_downgrade.sql       refuses if a clinic has its own rule; else drops the function and table

Revision ID: 0034
Revises: 0029
Create Date: 2026-12-01
"""
from __future__ import annotations

import pathlib

from alembic import op

revision = "0034"
down_revision = "0029"
branch_labels = None
depends_on = None

SQL_DIR = pathlib.Path(__file__).with_name("sql_0034")

FILES = ["01_care_gap_rule.sql", "02_platform_rules.sql", "03_care_gaps.sql"]


def upgrade() -> None:
    for name in FILES:
        op.execute((SQL_DIR / name).read_text())


def downgrade() -> None:
    op.execute((SQL_DIR / "90_downgrade.sql").read_text())
