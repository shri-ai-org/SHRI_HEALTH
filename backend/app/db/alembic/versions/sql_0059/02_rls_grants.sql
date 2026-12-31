-- Generated (gen_db_rules.rls_sql). Frozen: RLS, the clinic policy and the grants.
GRANT SELECT, INSERT, UPDATE (used_at, document_reference_id, updated_at, updated_by_user_id) ON admin.cover_sheet TO shri_app;
ALTER TABLE admin.cover_sheet ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin.cover_sheet FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON admin.cover_sheet USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
