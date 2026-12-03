-- admin.care_gaps(patient, as_of): the active care-gap rules that apply to one patient on a day,
-- each met, due, overdue or unknown (migration 0034). Hand-written. Frozen.
--
-- SECURITY INVOKER: it runs as its caller (shri_app), so the caller's row security decides what
-- it reads: another clinic's patient, or one the session can't see, gives no rows. It writes
-- nothing. search_path is pinned and every name is schema-qualified.
--
-- In scope: the rule's conditions (an active, recurrent or relapsed Condition, problem or
-- diagnosis, not entered-in-error or refuted, with no onset after as_of, coded ICD-10-CM with one
-- of the prefixes or SNOMED CT with one of the codes, on the row or an extra coding), its age
-- range (whole years on as_of, inclusive) and its sex, each when the rule names one. A rule that
-- names an age and a chart with no date of birth, or a sex and a chart whose gender is neither
-- female nor male, is returned as unknown.
--
-- What counts (measure_kind): a lab is a final, amended or corrected laboratory Observation with
-- a value (no data-absent reason) and one of the codes, not a result of a report that is
-- entered-in-error or cancelled; an exam is such an Observation of any category, or a completed
-- Procedure; a procedure is a completed Procedure; an immunization is a completed Immunization.
-- Never a preliminary or registered result, an entered-in-error or not-done record, or a draft.
-- The day it counts for is the record's effective, performed or occurrence time in the clinic's
-- time zone (a period's start); records after as_of are ignored.
--
-- Status of a measure with an interval: last_done is the latest qualifying day, next_due is
-- last_done plus interval_months. met while as_of is more than 30 days before next_due; due from
-- 30 days before next_due up to and including next_due; overdue after it, or when never done
-- (last_done and next_due NULL). With no interval (once is enough), any record is met. unknown:
-- a matching record has no readable date (a free-text or age-only time) and the dated ones don't
-- already make it met. A rule with an alternative (colonoscopy or FIT) takes the better of the
-- two: met, then due, then unknown, then overdue; on a tie, the later next_due.
--
-- vital-each-visit (blood pressure): over the interval_months before as_of, met when a final
-- reading with one of the codes was taken and every finished visit in that time has one at that
-- visit; otherwise overdue. next_due is NULL: the next visit.
--
-- status_reason is never NULL: every status says why, met included (contract #493 requires it).
--
-- Typed evidence (contract #493, CareGapRecordRef): evidence holds the IDs of the records behind
-- last_done (for blood pressure, every reading in the window), the latest first, and
-- evidence_types their FHIR resource types in the same order (Observation, Procedure or
-- Immunization); population_evidence holds the Conditions that put the patient in scope and
-- population_evidence_types says Condition for each. An age-only rule has none.
CREATE FUNCTION admin.care_gaps(p_patient_id uuid, p_as_of date DEFAULT NULL)
RETURNS TABLE (rule_code text, rule_name text, status text, status_reason text,
               last_done date, next_due date, evidence uuid[], evidence_types text[],
               population_evidence uuid[], population_evidence_types text[],
               source_text text, source_citation text, review_status text)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog, pg_temp AS $$
WITH pt AS (
  SELECT p.id, p.birth_date, p.gender, z.zone,
         coalesce(p_as_of, (pg_catalog.now() AT TIME ZONE z.zone)::date) AS as_of
    FROM clinical.patient p
    CROSS JOIN LATERAL (
      SELECT coalesce((SELECT t.timezone::text FROM admin.tenant t WHERE t.id = p.tenant_id),
                      'UTC') AS zone) z
   WHERE p.id = p_patient_id
),
scope AS (
  SELECT r.id, r.code, r.name, r.measure_kind, r.measure_codes, r.interval_months,
         r.alternative_measure_kind, r.alternative_measure_codes, r.alternative_interval_months,
         r.source_text, r.source_citation, r.review_status, pt.id AS patient_id, pt.as_of,
         pt.zone, pt.birth_date, c.ids AS condition_ids, c.types AS condition_types,
         (CASE WHEN pg_catalog.cardinality(r.population_icd10cm_prefixes)
                    + pg_catalog.cardinality(r.population_snomed_codes) = 0 THEN true
               ELSE c.ids IS NOT NULL END
          AND CASE WHEN r.population_min_age_years IS NULL
                        AND r.population_max_age_years IS NULL THEN true
                   WHEN pt.birth_date IS NULL THEN NULL
                   ELSE a.years BETWEEN coalesce(r.population_min_age_years, 0)
                                    AND coalesce(r.population_max_age_years, 32767) END
          AND CASE WHEN r.population_sex IS NULL THEN true
                   WHEN pt.gender NOT IN ('female', 'male') THEN NULL
                   ELSE pt.gender = r.population_sex END) AS in_scope
    FROM pt
    JOIN admin.care_gap_rule r ON r.is_active
    CROSS JOIN LATERAL (
      SELECT pg_catalog.date_part('year', pg_catalog.age(pt.as_of, pt.birth_date))::integer
             AS years) a
    CROSS JOIN LATERAL (
      SELECT pg_catalog.array_agg(x.id ORDER BY x.id) AS ids,
             pg_catalog.array_agg('Condition'::text ORDER BY x.id) AS types
        FROM clinical.condition x
       WHERE x.subject_patient_id = pt.id
         AND x.clinical_status IN ('active', 'recurrence', 'relapse')
         AND x.verification_status IS DISTINCT FROM 'entered-in-error'
         AND x.verification_status IS DISTINCT FROM 'refuted'
         AND (x.onset_date_time IS NULL
              OR (x.onset_date_time AT TIME ZONE pt.zone)::date <= pt.as_of)
         AND EXISTS (
           SELECT 1
             FROM (SELECT x.code_system, x.code_code
                   UNION ALL
                   SELECT k.system, k.code FROM clinical.condition_coding k
                    WHERE k.condition_id = x.id) cc (sys, code)
            WHERE (cc.sys = 'http://hl7.org/fhir/sid/icd-10-cm'
                   AND EXISTS (SELECT 1 FROM pg_catalog.unnest(r.population_icd10cm_prefixes) f (v)
                                WHERE pg_catalog.starts_with(cc.code, f.v)))
               OR (cc.sys = 'http://snomed.info/sct' AND cc.code = ANY (r.population_snomed_codes)))
    ) c
),
-- Each measure of an applicable rule that counts records: the rule's own, and its alternative.
measures AS (
  SELECT s.id AS rule_id, m.n, m.kind, m.codes, m.months
    FROM scope s
    CROSS JOIN LATERAL (VALUES (1, s.measure_kind, s.measure_codes, s.interval_months),
                               (2, s.alternative_measure_kind, s.alternative_measure_codes,
                                s.alternative_interval_months)) m (n, kind, codes, months)
   WHERE s.in_scope AND m.kind IS NOT NULL AND m.kind <> 'vital-each-visit'
),
-- The patient's records that satisfy a measure, with the day each counts for (NULL: no
-- readable date), on or before as_of.
hits AS (
  SELECT ms.rule_id, ms.n, h.id, h.rtype, h.done_on
    FROM measures ms
    JOIN scope s ON s.id = ms.rule_id
    CROSS JOIN LATERAL (
      SELECT o.id, 'Observation'::text AS rtype,
             (coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant)
              AT TIME ZONE s.zone)::date AS done_on
        FROM clinical.observation o
       WHERE ms.kind IN ('lab', 'exam') AND o.subject_patient_id = s.patient_id
         AND o.status IN ('final', 'amended', 'corrected', 'appended')
         AND o.data_absent_reason_code IS NULL
         AND (ms.kind = 'exam'
              OR EXISTS (SELECT 1 FROM clinical.observation_category oc
                          WHERE oc.observation_id = o.id
                            AND oc.category_system
                                = 'http://terminology.hl7.org/CodeSystem/observation-category'
                            AND oc.category_code = 'laboratory'))
         AND ((o.code_system || '|' || o.code_code) = ANY (ms.codes)
              OR EXISTS (SELECT 1 FROM clinical.observation_coding k
                          WHERE k.observation_id = o.id
                            AND (k.system || '|' || k.code) = ANY (ms.codes)))
         AND NOT EXISTS (SELECT 1 FROM clinical.diagnostic_report_result rr
                           JOIN clinical.diagnostic_report d ON d.id = rr.diagnostic_report_id
                          WHERE rr.observation_id = o.id
                            AND d.status IN ('entered-in-error', 'cancelled'))
      UNION ALL
      SELECT p.id, 'Procedure'::text,
             (coalesce(p.performed_date_time, p.performed_period_start) AT TIME ZONE s.zone)::date
        FROM clinical.procedure p
       WHERE ms.kind IN ('exam', 'procedure') AND p.subject_patient_id = s.patient_id
         AND p.status = 'completed'
         AND ((p.code_system || '|' || p.code_code) = ANY (ms.codes)
              OR EXISTS (SELECT 1 FROM clinical.procedure_coding k
                          WHERE k.procedure_id = p.id
                            AND (k.system || '|' || k.code) = ANY (ms.codes)))
      UNION ALL
      SELECT i.id, 'Immunization'::text, (i.occurrence_date_time AT TIME ZONE s.zone)::date
        FROM clinical.immunization i
       WHERE ms.kind = 'immunization' AND i.patient_id = s.patient_id
         AND i.status = 'completed'
         AND (i.vaccine_code_system || '|' || i.vaccine_code_code) = ANY (ms.codes)
    ) h
   WHERE h.done_on IS NULL OR h.done_on <= s.as_of
),
graded AS (
  SELECT ms.rule_id, ms.n, l.last_done, e.ids, e.types, d.next_due, g.status,
         CASE g.status WHEN 'met' THEN 0 WHEN 'due' THEN 1 WHEN 'unknown' THEN 2 ELSE 3 END
           AS rank,
         CASE WHEN g.status = 'met' AND ms.months IS NULL THEN 'done once; no repeat is needed'
              WHEN g.status = 'met' THEN 'done within the interval'
              WHEN g.status = 'due' THEN 'due within 30 days'
              WHEN g.status = 'unknown' THEN 'a matching record has no readable date'
              WHEN g.status = 'overdue' AND l.last_done IS NULL THEN 'no matching record'
              WHEN g.status = 'overdue' THEN 'the interval has ended' END AS reason
    FROM measures ms
    JOIN scope s ON s.id = ms.rule_id
    CROSS JOIN LATERAL (
      SELECT pg_catalog.max(h.done_on) AS last_done,
             coalesce(pg_catalog.bool_or(h.done_on IS NULL), false) AS undated
        FROM hits h WHERE h.rule_id = ms.rule_id AND h.n = ms.n) l
    CROSS JOIN LATERAL (
      SELECT pg_catalog.array_agg(h.id ORDER BY h.id, h.rtype) AS ids,
             pg_catalog.array_agg(h.rtype ORDER BY h.id, h.rtype) AS types
        FROM hits h WHERE h.rule_id = ms.rule_id AND h.n = ms.n
         AND h.done_on = l.last_done) e
    CROSS JOIN LATERAL (
      SELECT (l.last_done + pg_catalog.make_interval(months => ms.months))::date AS next_due) d
    CROSS JOIN LATERAL (
      SELECT CASE WHEN l.last_done IS NOT NULL AND ms.months IS NULL THEN 'met'
                  WHEN l.last_done IS NOT NULL AND s.as_of < d.next_due - 30 THEN 'met'
                  WHEN l.undated THEN 'unknown'
                  WHEN l.last_done IS NULL THEN 'overdue'
                  WHEN s.as_of <= d.next_due THEN 'due'
                  ELSE 'overdue' END AS status) g
),
-- Blood pressure at every visit: the readings and the finished visits in the window.
readings AS (
  SELECT s.id AS rule_id, o.id, o.encounter_id,
         (coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant)
          AT TIME ZONE s.zone)::date AS done_on
    FROM scope s
    JOIN clinical.observation o ON o.subject_patient_id = s.patient_id
   WHERE s.in_scope AND s.measure_kind = 'vital-each-visit'
     AND o.status IN ('final', 'amended', 'corrected', 'appended')
     AND o.data_absent_reason_code IS NULL
     AND EXISTS (SELECT 1 FROM clinical.observation_category oc
                  WHERE oc.observation_id = o.id
                    AND oc.category_system
                        = 'http://terminology.hl7.org/CodeSystem/observation-category'
                    AND oc.category_code = 'vital-signs')
     AND ((o.code_system || '|' || o.code_code) = ANY (s.measure_codes)
          OR EXISTS (SELECT 1 FROM clinical.observation_coding k
                      WHERE k.observation_id = o.id
                        AND (k.system || '|' || k.code) = ANY (s.measure_codes)))
),
visit_graded AS (
  SELECT s.id AS rule_id, b.last_done, b.ids, b.types, v.missing,
         CASE WHEN b.last_done IS NOT NULL AND v.missing = 0 THEN 'met' ELSE 'overdue' END
           AS status
    FROM scope s
    CROSS JOIN LATERAL (
      SELECT (s.as_of - pg_catalog.make_interval(months => s.interval_months))::date AS since) w
    CROSS JOIN LATERAL (
      SELECT pg_catalog.max(x.done_on) AS last_done,
             pg_catalog.array_agg(x.id ORDER BY x.done_on DESC, x.id) AS ids,
             pg_catalog.array_agg('Observation'::text ORDER BY x.done_on DESC, x.id) AS types
        FROM readings x
       WHERE x.rule_id = s.id AND x.done_on > w.since AND x.done_on <= s.as_of) b
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS missing
        FROM clinical.encounter e
       WHERE e.subject_patient_id = s.patient_id AND e.status = 'finished'
         AND (coalesce(e.period_start, e.period_end) AT TIME ZONE s.zone)::date > w.since
         AND (coalesce(e.period_start, e.period_end) AT TIME ZONE s.zone)::date <= s.as_of
         AND NOT EXISTS (SELECT 1 FROM readings x
                          WHERE x.rule_id = s.id AND x.encounter_id = e.id)) v
   WHERE s.in_scope AND s.measure_kind = 'vital-each-visit'
),
results AS (
  (SELECT DISTINCT ON (g.rule_id) g.rule_id, g.status, g.reason, g.last_done, g.next_due, g.ids,
          g.types
     FROM graded g
    ORDER BY g.rule_id, g.rank, (g.status = 'met' AND g.next_due IS NULL) DESC,
             g.next_due DESC NULLS LAST, g.last_done DESC NULLS LAST, g.n)
  UNION ALL
  SELECT v.rule_id, v.status,
         CASE WHEN v.last_done IS NULL THEN 'no reading in the window'
              WHEN v.missing > 0 THEN v.missing::text || ' finished visit(s) without a reading'
              ELSE 'a reading at every finished visit in the window' END,
         v.last_done, NULL::date, v.ids, v.types
    FROM visit_graded v
  UNION ALL
  SELECT s.id, 'unknown',
         CASE WHEN s.birth_date IS NULL THEN 'the chart has no date of birth'
              ELSE 'the chart''s gender is neither female nor male' END,
         NULL::date, NULL::date, NULL::uuid[], NULL::text[]
    FROM scope s
   WHERE s.in_scope IS NULL
)
SELECT s.code::text, s.name::text, r.status, r.reason, r.last_done, r.next_due,
       coalesce(r.ids, '{}'::uuid[]), coalesce(r.types, '{}'::text[]),
       coalesce(s.condition_ids, '{}'::uuid[]), coalesce(s.condition_types, '{}'::text[]),
       s.source_text::text, s.source_citation::text, s.review_status::text
  FROM scope s
  JOIN results r ON r.rule_id = s.id
 ORDER BY s.code
$$;
ALTER FUNCTION admin.care_gaps(uuid, date) OWNER TO shri_migrator;
REVOKE ALL ON FUNCTION admin.care_gaps(uuid, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION admin.care_gaps(uuid, date) TO shri_app;
