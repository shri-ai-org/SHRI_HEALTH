"""The database checks of server day (``~/shri-notes/server-day-runbook.md`` step 3), one line
each, pass or fail, after ``deploy.sh up`` or ``reset``.

    SERVER_CHECK_DATABASE_URL=postgresql+psycopg://postgres:…@host:5432/shri \\
        python -m app.db.tools.server_check --patients 539

It connects as the master user, read-only: the patient count needs a role that row security
doesn't hide rows from, and nothing here writes. The URL comes from the environment and is
never printed. Exit status 0 when every check passes, 1 otherwise. ``--demo`` adds the demo
server's readiness checks (``demo_checks``) after a reset.
"""
# The demo checks build their SQL from the seed's own constants (fixed IDs, codes, counts),
# never from input; the URL is the only value from outside, and it is never part of a query.
# ruff: noqa: S608
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Connection, create_engine, text

HEAD = "0062"
#: The demo seed's patients: app.db.seed.demo's PATIENTS, its 500, demo data pack 2's seven
#: (app.db.seed.cohort), the stroke patients (app.db.seed.stroke), the nine brain-bleed
#: patients (app.db.seed.bleeds), the four ischemic stroke and breast cancer patients
#: (app.db.seed.breast_stroke) and the first four lung cancer patients (app.db.seed.lung); a test
#: checks it.
PATIENTS = 539
PGVECTOR = "0.8.2"   # RDS's version (D31); the server image pins it
#: What a failed demo line needs. The seed's rows come back only with a reset: `deploy.sh up`
#: adds missing rows and never changes existing ones (the zone, today's visits).
RESET = "reset needed: deploy.sh reset, after 13:30 IST (up only adds missing rows; Anand's seed)"
AI_FIX = "switch it on in the AI settings as demo.admin, or reset (D118)"
CODES = "load the codes: deploy.sh reset loads them (python -m app.db.terminology all)"
#: The demo day Robert Miller's story is checked on: Tue 15 Dec 2026 (Vimal on #85, 7312034878).
CARE_GAPS_ON = dt.date(2026, 12, 15)
#: admin.care_gaps() comes with migration 0034 (#484); before it, its line is not applicable.
CARE_GAPS = ("SELECT to_regprocedure('admin.care_gaps(uuid,date)') IS NOT NULL",
             "n/a: care_gaps not installed (#484)")
#: The real, de-identified images on the demo patients' reports (D131), by patient: Vimal's
#: manifest on the demo server's image folder (#628), stored by a reset. The history patients'
#: reports, and stroke patient 22's 2021 head CT (Vimal's case-1, from Friday 18 Dec's deploy).
#: Linda's lumbar MRI picture and Maria's three chest CT pictures came off on 29 Dec (their
#: reports show DICOM cases now, ``results.Study.pictures``): Linda 0, Maria 3, still checked.
IMAGES = {2: 6, 3: 0, 4: 2, 5: 2, 6: 1, 7: 3, 22: 3}
IMAGES_FIX = ("copy the image folder, set SHRI_SEED_IMAGES (#628), then reset (D131; Vimal's "
              "manifest, Anand's seed)")


@dataclass(frozen=True)
class Check:
    name: str
    sql: str
    expected: str
    at_least: bool = False   # a count that may be higher (live work adds to it)
    fix: str = ""            # what to do when it fails, printed with the FAIL line
    #: (SQL that is true when the check can run, what the line says when it can't): a check of
    #: something a later migration adds, reported as not applicable (SKIP) until it lands.
    requires: tuple[str, str] | None = None

    def skipped(self, got: str | None) -> bool:
        return self.requires is not None and got == self.requires[1]

    def passes(self, got: str | None) -> bool:
        if got is None:
            return False
        if self.skipped(got):
            return True
        if self.at_least:
            return got.isdigit() and int(got) >= int(self.expected)
        return got == self.expected


# Clinic tables (those with a tenant_id) without row security both enabled and forced: one with it
# switched off entirely counts too (Thulasi on #270).
UNFORCED = ("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname IN ('clinical', 'admin', 'audit') AND c.relkind IN ('r', 'p') "
            "AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid "
            "AND a.attname = 'tenant_id' AND NOT a.attisdropped) "
            "AND NOT (c.relrowsecurity AND c.relforcerowsecurity)")


# Who may create objects in our four schemas: only their owner, shri_migrator. Since 0046 no
# trigger or definer function resolves a name through them (the line below), but the service
# roles' own search_path still names them, so another service role, or PUBLIC, with CREATE
# there could shadow a table; each (schema, role) pair counts, and PUBLIC counts as one.
SCHEMA_CREATORS = (
    "SELECT (SELECT count(*) FROM pg_namespace n CROSS JOIN pg_roles r "
    "WHERE n.nspname IN ('clinical', 'admin', 'audit', 'public') "
    "AND r.rolname LIKE 'shri\\_%' AND r.rolname <> 'shri_migrator' "
    "AND has_schema_privilege(r.oid, n.oid, 'CREATE')) "
    "+ (SELECT count(*) FROM pg_namespace n, "
    "aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a "
    "WHERE n.nspname IN ('clinical', 'admin', 'audit', 'public') "
    "AND a.grantee = 0 AND a.privilege_type = 'CREATE')")

#: The only search_path a trigger function or a SECURITY DEFINER function may run with (0046).
PINNED_SEARCH_PATH = "search_path=pg_catalog, pg_temp"

# Trigger functions and SECURITY DEFINER functions in our four schemas that don't run with
# search_path pinned to pg_catalog, pg_temp: one that does could be made to find another table or
# function through a schema on the caller's path (Thulasi's #424 review). None is excepted.
UNPINNED = ("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname IN ('clinical', 'admin', 'audit', 'public') "
            "AND (p.prosecdef OR p.prorettype = 'trigger'::regtype) "
            f"AND NOT coalesce('{PINNED_SEARCH_PATH}' = ANY (p.proconfig), false)")


def checks(patients: int, head: str = HEAD, pgvector: str = PGVECTOR) -> list[Check]:
    return [
        Check("migrations at head", "SELECT version_num FROM admin.alembic_version", head),
        Check("pgvector is RDS's (D31)",
              "SELECT extversion FROM pg_extension WHERE extname = 'vector'", pgvector),
        Check("row security on and forced on every clinic table", UNFORCED, "0"),
        Check("collation C.UTF-8 (D33)",
              "SELECT datcollate FROM pg_database WHERE datname = current_database()",
              "C.UTF-8"),
        Check("no service role bypasses row security",
              "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'shri\\_%' "
              "AND (rolbypassrls OR rolsuper)",
              "0"),
        Check("only shri_migrator may create in clinical, admin, audit and public",
              SCHEMA_CREATORS, "0"),
        Check("every trigger and definer function pins search_path to pg_catalog, pg_temp",
              UNPINNED, "0"),
        Check("demo patients loaded", "SELECT count(*) FROM clinical.patient", str(patients)),
    ]


def demo_checks(day: dt.date | None = None) -> list[Check]:
    """The demo server's readiness (13 Nov): what the rehearsal and the demo need after a reset,
    in the demo clinic (the master user sees every clinic, so each query names it). "Today" is
    the clinic's own day, in its zone; a test passes the seed's own `day` (demo.DEMO_DAY), so a
    session that runs past midnight in San Jose still counts the day the seed booked."""
    from app.core.deps import CLINIC_A, FACILITY_A
    from app.db.seed import cohort, demo, history, messages, results, starter
    from app.db.seed.starter import PRACTITIONER, sid

    clinic = f"'{CLINIC_A}'::uuid"
    zone = demo.CLINIC_ZONE.key
    today = f"DATE '{day.isoformat()}'" if day else f"(now() AT TIME ZONE '{zone}')::date"
    demo_day = (f"(SELECT (start AT TIME ZONE '{zone}')::date FROM clinical.appointment "
                f"WHERE id = '{sid(demo.APPOINTMENT, 3)}')")
    shown = ", ".join(f"'{sid(demo.PATIENT, p.n)}'" for p in demo.SHOWN_PATIENTS)
    accounts = [(demo.DEMO_PATIENT_SUBJECT, demo.DEMO_PORTAL_PATIENT),
                *((subject, n) for _, n, _, subject in demo.PORTAL_USERS)]
    pairs = ", ".join(f"('{s}', '{sid(demo.PATIENT, n)}')" for s, n in accounts)
    # Everyone the seed names: every seeded patient (their fixed IDs share one prefix, so a
    # patient registered live, such as a dry run's, never counts), the providers, the staff.
    seeded = str(sid(demo.PATIENT, 0))[:24]
    providers = ", ".join(f"'{sid(PRACTITIONER, i)}'"
                          for i in range(1, len(starter.PROVIDERS) + 1))
    staff = ", ".join(f"'{sid(demo.DEMO_USER, n)}'" for n, *_ in demo.DEMO_USERS)

    def short_of(expected: dict[int, int], category_table: str, category: str,
                 extra: str = "") -> str:
        """How many history patients have fewer rows than the seed writes (live work only adds)."""
        values = ", ".join(f"({n}, {c})" for n, c in expected.items())
        parent = "r" if category_table == "diagnostic_report_category" else "o"
        table = "diagnostic_report" if parent == "r" else "observation"
        link = "diagnostic_report_id" if parent == "r" else "observation_id"
        return (f"SELECT count(*) FROM (VALUES {values}) p(n, expected) WHERE (SELECT count(*) "
                f"FROM clinical.{table} {parent} WHERE {parent}.subject_patient_id = "
                "('5eed0017-0000-4000-8000-' || lpad(to_hex(p.n), 12, '0'))::uuid "
                f"{extra}AND EXISTS (SELECT 1 FROM clinical.{category_table} k WHERE "
                f"k.{link} = {parent}.id AND k.category_code = '{category}')) < p.expected")

    def studies(category: str) -> dict[int, int]:
        return {n: sum(1 for s in results.STUDIES if s.patient == n and s.category == category)
                for n in sorted(history.HISTORY)}

    vitals = {n: sum(3 + (r.spo2 is not None) + (r.temperature_f is not None)
                     + (r.respiratory_rate is not None)
                     + (r.day in {v.day for v in h.visits}) for r in history.VITALS[n])
              for n, h in sorted(history.HISTORY.items())}
    return [
        Check("both AI features on in the demo clinic",
              "SELECT count(*) FROM admin.ai_feature_setting WHERE tenant_id = " + clinic +
              " AND is_enabled AND feature IN ('ambient-documentation', 'chart-summary')", "2",
              fix=AI_FIX),
        Check("the demo clinic's time zone", "SELECT timezone FROM admin.tenant WHERE id = " +
              clinic, zone, fix=RESET),
        Check("the demo clinic's main office's time zone",
              f"SELECT timezone FROM admin.facility WHERE id = '{FACILITY_A}'", zone, fix=RESET),
        Check("no demo-clinic facility outside Pacific or Eastern time (the old Central zone)",
              "SELECT count(*) FROM admin.facility WHERE tenant_id = " + clinic +
              " AND timezone NOT IN ('America/Los_Angeles', 'America/New_York')", "0", fix=RESET),
        Check("visits today with demo.doctor (the clinic's day)",
              "SELECT count(DISTINCT a.id) FROM clinical.appointment a JOIN "
              "clinical.appointment_participant x ON x.appointment_id = a.id WHERE "
              f"a.tenant_id = {clinic} AND a.status = 'booked' AND x.actor_practitioner_id = "
              f"'{sid(PRACTITIONER, 3)}' AND (a.start AT TIME ZONE '{zone}')::date = {today}",
              "6", at_least=True, fix=RESET),
        # The seed's own visits only (their fixed IDs), so a dry run booked earlier doesn't count.
        Check("Lorraine Harrington's visit is the first of today's seeded visits",
              "SELECT a.subject_patient_id::text FROM clinical.appointment a WHERE "
              f"a.tenant_id = {clinic} AND a.id::text LIKE '{str(sid(demo.APPOINTMENT, 0))[:9]}%' "
              f"AND (a.start AT TIME ZONE '{zone}')::date = {today} "
              "ORDER BY a.start, a.id LIMIT 1", str(sid(demo.PATIENT, demo.VISIT_ORDER[0])),
              fix=RESET),
        # What registration's consent checkbox lists (listConsentRequirements, D59): the
        # seed's requirements, required and optional. An admin may add more in a rehearsal.
        Check("the demo clinic's active consent requirements",
              "SELECT count(*) FROM admin.consent_requirement WHERE tenant_id = "
              f"{clinic} AND is_active", str(len(demo.CONSENTS)), at_least=True, fix=RESET),
        Check("the 11 shown patients",
              f"SELECT count(*) FROM clinical.patient WHERE id IN ({shown})",
              str(len(demo.SHOWN_PATIENTS)), fix=RESET),
        # Realistic invented names (D112 as amended): a server seeded before the rename keeps
        # the old names with digits, since the additive seed never changes a row it finds.
        Check("no seeded patient or practitioner name contains a digit",
              "SELECT (SELECT count(*) FROM clinical.human_name WHERE (patient_id::text LIKE "
              f"'{seeded}%' OR practitioner_id IN ({providers})) AND (family ~ '[0-9]' "
              "OR array_to_string(given, ' ') ~ '[0-9]')) + (SELECT count(*) FROM "
              f"admin.app_user WHERE id IN ({staff}) AND display_name ~ '[0-9]')", "0",
              fix=RESET),
        Check("portal accounts active on their charts",
              "SELECT count(*) FROM admin.portal_account WHERE status = 'active' AND "
              f"(keycloak_user_id::text, patient_id::text) IN ({pairs})", str(len(accounts)),
              fix=RESET),
        Check("David Nguyen's chart restricted",
              "SELECT 'R' = ANY(meta_security) FROM clinical.patient WHERE id = "
              f"'{sid(demo.PATIENT, 6)}'", "True", fix=RESET),
        Check("the MRN counter is ahead of every MRN",
              "SELECT c.next_value > coalesce(max(substring(i.value FROM '[0-9]+$')::int), 0) "
              "FROM admin.mrn_counter c LEFT JOIN clinical.identifier i ON i.system = c.system "
              f"AND i.type_code = 'MR' WHERE c.tenant_id = {clinic} GROUP BY c.next_value",
              "True", fix="stop registering patients and tell Anand (the MRN counter, D41)"),
        Check("ICD-10-CM codes loaded",
              "SELECT count(*) FROM admin.concept c JOIN admin.code_system s ON s.id = "
              "c.code_system_id WHERE s.uri = 'http://hl7.org/fhir/sid/icd-10-cm'", "90000",
              at_least=True, fix=CODES),
        Check("RxNorm codes loaded",
              "SELECT count(*) FROM admin.concept c JOIN admin.code_system s ON s.id = "
              "c.code_system_id WHERE s.uri = 'http://www.nlm.nih.gov/research/umls/rxnorm'",
              "30000", at_least=True, fix=CODES),
        Check("history patients short of their lab reports",
              short_of(studies("LAB"), "diagnostic_report_category", "LAB",
                       "AND r.status = 'final' "), "0", fix=RESET),
        Check("history patients short of their imaging reports",
              short_of(studies("RAD"), "diagnostic_report_category", "RAD",
                       "AND r.status = 'final' "), "0", fix=RESET),
        Check("real images on the demo patients' reports (D131; patient:count)",
              "SELECT string_agg(p.n || ':' || (SELECT count(*) FROM "
              "clinical.diagnostic_report_presented_form f JOIN clinical.diagnostic_report r "
              "ON r.id = f.diagnostic_report_id WHERE r.subject_patient_id = "
              "('5eed0017-0000-4000-8000-' || lpad(to_hex(p.n), 12, '0'))::uuid AND r.id::text "
              f"SIMILAR TO '({str(sid(results.LAB_REPORT, 0))[:8]}|"
              f"{str(sid(cohort.COHORT_REPORT, 0))[:8]})-%'), ' ' ORDER BY p.n) FROM (VALUES "
              + ", ".join(f"({n})" for n in IMAGES) + ") p(n)",
              " ".join(f"{n}:{c}" for n, c in IMAGES.items()), fix=IMAGES_FIX),
        Check("history patients short of their vital signs",
              short_of(vitals, "observation_category", "vital-signs"), "0", fix=RESET),
        Check("the alert scenarios (James aspirin; Robert amoxicillin and metformin)",
              "SELECT (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
              f"'{sid(demo.PATIENT, 4)}' AND code_code = '1191' AND clinical_status = 'active') "
              "+ (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
              f"'{sid(demo.PATIENT, 2)}' AND code_code = '723' AND clinical_status = 'active') "
              "+ (SELECT count(*) FROM clinical.medication_request WHERE subject_patient_id = "
              f"'{sid(demo.PATIENT, 2)}' AND medication_codeable_concept_code = '861007' "
              "AND intent <> 'proposal' AND status = 'active')", "3", fix=RESET),
        Check("Linda Thompson's after-visit summaries (one per signed past visit)",
              "SELECT count(*) FROM clinical.document_reference WHERE subject_patient_id = "
              f"'{sid(demo.PATIENT, 3)}' AND type_code = '34133-9' AND status = 'current' "
              "AND ext_origin = 'generated'", "4", fix=RESET),
        Check("Linda's refill-ready omeprazole and her alert scenarios (codeine; naproxen)",
              "SELECT (SELECT count(*) FROM clinical.medication_request WHERE "
              f"subject_patient_id = '{sid(demo.PATIENT, 3)}' AND intent = 'order' "
              "AND medication_codeable_concept_code = '198051' AND status = 'active' "
              "AND ext_signed_at IS NOT NULL) "
              "+ (SELECT count(*) FROM clinical.allergy_intolerance WHERE patient_id = "
              f"'{sid(demo.PATIENT, 3)}' AND code_code = '2670' AND clinical_status = 'active') "
              "+ (SELECT count(*) FROM clinical.medication_request WHERE subject_patient_id = "
              f"'{sid(demo.PATIENT, 3)}' AND medication_codeable_concept_code = '198014' "
              "AND intent <> 'proposal' AND status = 'active')", "3", fix=RESET),
        # Her medications as signed prescriptions (seed/linda.py, #403): naproxen,
        # cyclobenzaprine, acetaminophen and the omeprazole. The history's old reported entries
        # (intent plan, never signed) don't count, so a server seeded before #403 fails here.
        Check("Linda Thompson has at least 4 signed prescriptions",
              "SELECT count(*) FROM clinical.medication_request WHERE subject_patient_id = "
              f"'{sid(demo.PATIENT, 3)}' AND intent = 'order' AND ext_signed_at IS NOT NULL "
              "AND status NOT IN ('draft', 'entered-in-error')", "4", at_least=True, fix=RESET),
        # Her secure-message threads (seed/messages.py), by their fixed IDs, still open so the
        # portal can reply: one a rehearsal closed comes back with a reset.
        Check("Linda Thompson's seeded message threads, open",
              "SELECT count(*) FROM admin.work_item WHERE id IN ("
              + ", ".join(f"'{t}'" for t in messages.thread_ids()) + ") AND patient_id = "
              f"'{messages.LINDA}' AND item_type = 'patient-message' AND status = 'open'",
              str(len(messages.THREADS)), fix=RESET),
        # Robert Miller, the clinician AI workspace's patient (1 Dec): seven lab HbA1c results
        # and two point-of-care ones, all final laboratory results: six and the two from
        # seed/results.py, and the new one a week before the demo day (seed/visit_today.py).
        Check("Robert Miller has 9 HbA1c values",
              "SELECT count(*) FROM clinical.observation o WHERE o.subject_patient_id = "
              f"'{sid(demo.PATIENT, 2)}' AND o.code_system = 'http://loinc.org' "
              "AND o.code_code = '4548-4' AND o.status = 'final' AND EXISTS (SELECT 1 FROM "
              "clinical.observation_category k WHERE k.observation_id = o.id "
              "AND k.category_code = 'laboratory')", "9", fix=RESET),
        # His story leaves the eye exam, urine ACR, foot exam and influenza vaccine open on the
        # demo day; every other rule is met. Not applicable until #484 adds the function.
        Check("Robert Miller has 4 open care gaps as of the demo day",
              "SELECT count(*) FROM admin.care_gaps("
              f"'{sid(demo.PATIENT, 2)}'::uuid, DATE '{CARE_GAPS_ON.isoformat()}') "
              "WHERE status IN ('due', 'overdue')", "4", fix=RESET, requires=CARE_GAPS),
        # Demo data pack 2 (seed/cohort.py): the history-search patients' reports, every one
        # issued before the demo day (its dates count from it).
        Check("the history-search patients' lab reports (demo data pack 2)",
              "SELECT count(*) FROM clinical.diagnostic_report WHERE id IN ("
              + ", ".join(f"'{sid(cohort.COHORT_REPORT, k)}'" for k, _, _ in cohort.report_ids())
              + ") AND status = 'final'", str(len(cohort.report_ids())), fix=RESET),
        # demo.doctor's inbox: Sandra Coleman's unsigned note and her HbA1c to acknowledge
        # (signing or acknowledging in a rehearsal completes them: reset).
        Check("demo.doctor's open unsigned notes and results to review",
              "SELECT count(*) FILTER (WHERE item_type = 'unsigned-note') || ' and ' || "
              "count(*) FILTER (WHERE item_type = 'result-review') FROM admin.work_item "
              f"WHERE tenant_id = {clinic} AND status = 'open' AND assigned_user_id = "
              f"'{sid(demo.DEMO_USER, 3)}' AND id IN ('{sid(cohort.WORK_ITEM, 1)}', "
              f"'{sid(cohort.WORK_ITEM, 2)}')", "1 and 1", fix=RESET),
        # Past visits with demo.doctor in the 30 days before the demo day, and revisits booked
        # in the 30 days after it (Vimal's item 6): the seed's own bookings (their fixed IDs), so
        # a rehearsal's revisit doesn't count. The demo day is the day of Linda's demo-day visit
        # (her fixed ID), not today, so the count holds on every day of book_window's window.
        Check("demo.doctor's visits in the 30 days before and after the demo day",
              "SELECT count(*) FILTER (WHERE a.status = 'fulfilled' AND d < anchor) || ' and ' "
              "|| count(*) FILTER (WHERE a.status = 'booked' AND d > anchor) FROM ("
              f"SELECT a.status, (a.start AT TIME ZONE '{zone}')::date AS d, {demo_day} "
              "AS anchor FROM clinical.appointment a JOIN "
              "clinical.appointment_participant x ON x.appointment_id = a.id WHERE "
              f"a.tenant_id = {clinic} AND x.actor_practitioner_id = '{sid(PRACTITIONER, 3)}' "
              f"AND (a.id::text LIKE '{str(sid(demo.PAST_APPOINTMENT, 0))[:9]}%' OR a.id::text "
              f"LIKE '{str(sid(cohort.FUTURE_APPOINTMENT, 0))[:9]}%')"
              ") a WHERE d BETWEEN anchor - 30 AND anchor + 30", "4 and 4", fix=RESET),
        # Robert's metformin, written in the clinic on 15 Sep 2026: signed, the NewRx accepted
        # and the first fill dispensed (no refills, so a renewal is due on the demo day).
        Check("Robert Miller's metformin is a signed order, sent and filled",
              "SELECT count(*) FROM clinical.medication_request m WHERE m.subject_patient_id = "
              f"'{sid(demo.PATIENT, 2)}' AND m.intent = 'order' AND m.status = 'active' "
              "AND m.medication_codeable_concept_code = '861007' AND m.ext_signed_at IS NOT NULL "
              "AND EXISTS (SELECT 1 FROM admin.erx_transaction x WHERE x.medication_request_id "
              "= m.id AND x.message_type = 'NewRx' AND x.status = 'accepted') AND EXISTS ("
              "SELECT 1 FROM admin.erx_transaction x WHERE x.medication_request_id = m.id AND "
              "x.message_type = 'RxFill')", "1", fix=RESET),
    ]


def run(conn: Connection, todo: Sequence[Check]) -> list[tuple[Check, str | None]]:
    """Each check with the value the database gave (None: the query itself failed)."""
    results: list[tuple[Check, str | None]] = []
    for check in todo:
        try:
            with conn.begin_nested():
                if check.requires and not conn.execute(text(check.requires[0])).scalar():
                    results.append((check, check.requires[1]))
                    continue
                got = conn.execute(text(check.sql)).scalar()
            results.append((check, None if got is None else str(got)))
        except Exception:   # noqa: BLE001 - a missing table or extension is a failed check
            results.append((check, None))
    return results


def line(check: Check, got: str | None) -> str:
    """The check's output line: PASS, SKIP (not applicable yet), or FAIL with what was expected
    and what to do."""
    if check.skipped(got):
        return f"SKIP  {check.name}: {got}"
    if check.passes(got):
        return f"PASS  {check.name}: {got}"
    want = f"at least {check.expected}" if check.at_least else check.expected
    return (f"FAIL  {check.name}: {got if got is not None else 'error'} (expected {want})"
            + (f"; {check.fix}" if check.fix else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.db.tools.server_check",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("--patients", type=int, default=PATIENTS,
                        help=f"patients the demo seed loads (default {PATIENTS})")
    parser.add_argument("--head", default=HEAD, help=f"Alembic head (default {HEAD})")
    parser.add_argument("--pgvector", default=PGVECTOR,
                        help=f"pgvector version (default {PGVECTOR})")
    parser.add_argument("--demo", action="store_true",
                        help="also the demo server's readiness: AI, today's visits, the shown "
                             "patients, portal accounts, results and reports, the alert "
                             "data, Linda's message threads")
    args = parser.parse_args(argv)
    url = os.environ.get("SERVER_CHECK_DATABASE_URL")
    if not url:
        print("server_check: set SERVER_CHECK_DATABASE_URL (the master user)", file=sys.stderr)
        return 2
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            todo = checks(args.patients, args.head, args.pgvector)
            results = run(conn, todo + (demo_checks() if args.demo else []))
    finally:
        engine.dispose()
    failed = sum(not check.passes(got) for check, got in results)
    for check, got in results:
        print(line(check, got))
    skipped = sum(check.skipped(got) for check, got in results)
    print(f"{len(results) - failed} of {len(results)} passed"
          + (f" ({skipped} not applicable yet)" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
