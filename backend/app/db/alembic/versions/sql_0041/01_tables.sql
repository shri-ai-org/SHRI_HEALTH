-- Generated from the models (app/db/models/admin/runtime.py FhirClient) for migration 0041
-- (#554, /fhir machine clients). Frozen: schema changes are new revisions.

CREATE TABLE admin.fhir_client (
	name VARCHAR(200) NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	scopes VARCHAR(100)[] NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE, 
	revoked_at TIMESTAMP WITH TIME ZONE, 
	last_used_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by_user_id UUID, 
	updated_by_user_id UUID, 
	CONSTRAINT pk_fhir_client PRIMARY KEY (id), 
	CONSTRAINT uq_fhir_client_token_hash UNIQUE (token_hash), 
	CONSTRAINT ck_fhir_client_token_hash_format CHECK (token_hash ~ '^[0-9a-f]{64}$'), 
	CONSTRAINT ck_fhir_client_name_given CHECK (length(trim(name)) >= 1), 
	CONSTRAINT ck_fhir_client_scopes_given CHECK (cardinality(scopes) >= 1 AND array_position(scopes, NULL) IS NULL), 
	CONSTRAINT fk_fhir_client_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_fhir_client_created_by_user_id_app_user FOREIGN KEY(created_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_fhir_client_updated_by_user_id_app_user FOREIGN KEY(updated_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL
);

CREATE INDEX ix_fhir_client_tenant_id ON admin.fhir_client (tenant_id);
