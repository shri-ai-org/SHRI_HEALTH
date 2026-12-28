-- Generated (gen_db_rules.rls_sql). Frozen: RLS, the clinic policy and the grants.

GRANT SELECT ON clinical.care_plan TO shri_fhir_reader;
GRANT SELECT, INSERT, UPDATE ON clinical.care_plan TO shri_app;
ALTER TABLE clinical.care_plan ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical.care_plan FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON clinical.care_plan USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

GRANT SELECT ON clinical.care_plan_activity TO shri_fhir_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON clinical.care_plan_activity TO shri_app;
ALTER TABLE clinical.care_plan_activity ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical.care_plan_activity FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON clinical.care_plan_activity USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
