-- /fhir's machine-token lookup (#554; the signature Thulasi posted on #85, 7432430607).
-- Hand-written. Frozen. SECURITY DEFINER, owned by shri_migrator, search_path pinned and every
-- name schema-qualified; EXECUTE revoked from PUBLIC and granted to shri_fhir_reader only.
-- RLS is forced and no service role has a privilege on admin.fhir_client, so the function
-- comes with one narrow shri_migrator policy: it sees only clients still in use.

CREATE POLICY migrator_fhir_client_lookup ON admin.fhir_client FOR SELECT TO shri_migrator
  USING (revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now()));

-- A client neither revoked nor expired, by its token's SHA-256 (hex): its ID, its clinic (the
-- only source of /fhir's clinic, D21) and its scopes. Anything else is no row, the same 401.
CREATE FUNCTION admin.lookup_fhir_client(p_token_hash text)
RETURNS TABLE (client_id uuid, tenant_id uuid, scopes text[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.id, c.tenant_id, c.scopes::text[]
    FROM admin.fhir_client c
   WHERE c.token_hash = p_token_hash
     AND c.revoked_at IS NULL
     AND (c.expires_at IS NULL OR c.expires_at > now())
$$;
REVOKE EXECUTE ON FUNCTION admin.lookup_fhir_client(text) FROM PUBLIC;
-- USAGE only resolves the function's name: shri_fhir_reader still has no privilege on any
-- admin table (gen_db_rules grants it nothing there).
GRANT USAGE ON SCHEMA admin TO shri_fhir_reader;
GRANT EXECUTE ON FUNCTION admin.lookup_fhir_client(text) TO shri_fhir_reader;
