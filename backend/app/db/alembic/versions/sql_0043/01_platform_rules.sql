-- The stroke flowsheet's two deterioration rules (#635 W8, #670), for migration 0043. Frozen.
-- As 0013's platform rules (sql_0013/04_platform_rules.sql): tenant_id NULL, inserted with RLS
-- not forced for this statement only; the rows 0013 inserted already exist and are skipped.
ALTER TABLE admin.cds_rule NO FORCE ROW LEVEL SECURITY;

-- As generated (sql/95_seed.sql, gen_db_rules.platform_cds_rules_sql).
INSERT INTO admin.cds_rule (id, tenant_id, code, name, alert_type, rule_source, default_severity, requires_override_reason, is_suppressible, is_active) VALUES
  (gen_random_uuid(), NULL, 'allergy', 'Allergy to an ingredient of the drug', 'allergy', 'deterministic', 'high', true, false, true),
  (gen_random_uuid(), NULL, 'duplicate-medication', 'Active medication with the same ingredient', 'duplicate-medication', 'deterministic', 'moderate', false, false, true),
  (gen_random_uuid(), NULL, 'nihss-rise', 'NIHSS rising from the visit''s best', 'neuro-deterioration', 'deterministic', 'high', false, false, true),
  (gen_random_uuid(), NULL, 'gcs-fall', 'GCS falling from the visit''s best', 'neuro-deterioration', 'deterministic', 'high', false, false, true)
ON CONFLICT DO NOTHING;

ALTER TABLE admin.cds_rule FORCE ROW LEVEL SECURITY;
