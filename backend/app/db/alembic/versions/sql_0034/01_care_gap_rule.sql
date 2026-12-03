-- The care-gap rule table (migration 0034). Frozen.
-- As generated (sql/01_schema.sql and sql/90_rls_grants.sql, gen_db_rules): the table, then its
-- row security and privileges. tenant_id NULL is a platform rule: every clinic reads it
-- (tenant_read); shri_app has SELECT only (gen_db_rules.APP_PRIVS), so no role writes a rule.

CREATE TABLE admin.care_gap_rule (
	code VARCHAR(64) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	description VARCHAR(500) NOT NULL, 
	population_icd10cm_prefixes VARCHAR(10)[] DEFAULT '{}' NOT NULL, 
	population_snomed_codes VARCHAR(20)[] DEFAULT '{}' NOT NULL, 
	population_min_age_years SMALLINT, 
	population_max_age_years SMALLINT, 
	population_sex VARCHAR(10), 
	measure_kind VARCHAR(30) NOT NULL, 
	measure_codes VARCHAR(120)[] NOT NULL, 
	interval_months SMALLINT, 
	alternative_measure_kind VARCHAR(30), 
	alternative_measure_codes VARCHAR(120)[] DEFAULT '{}' NOT NULL, 
	alternative_interval_months SMALLINT, 
	source_text VARCHAR(200) NOT NULL, 
	source_citation VARCHAR(300) NOT NULL, 
	review_status VARCHAR(40) DEFAULT 'to-be-reviewed-by-a-clinician' NOT NULL, 
	is_active BOOLEAN DEFAULT true NOT NULL, 
	id UUID NOT NULL, 
	tenant_id UUID, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_care_gap_rule PRIMARY KEY (id), 
	CONSTRAINT uq_care_gap_rule_code UNIQUE (code), 
	CONSTRAINT ck_care_gap_rule_population CHECK (cardinality(population_icd10cm_prefixes) + cardinality(population_snomed_codes) > 0 OR population_min_age_years IS NOT NULL), 
	CONSTRAINT ck_care_gap_rule_age_range CHECK (population_min_age_years IS NULL OR population_max_age_years IS NULL OR population_min_age_years <= population_max_age_years), 
	CONSTRAINT ck_care_gap_rule_measure_kind_codes CHECK (measure_kind IN ('lab', 'exam', 'procedure', 'immunization', 'vital-each-visit')), 
	CONSTRAINT ck_care_gap_rule_measure_codes CHECK (array_to_string(measure_codes, ' ') ~ '^[^|\s]+\|[^|\s]+( [^|\s]+\|[^|\s]+)*$'), 
	CONSTRAINT ck_care_gap_rule_intervals_positive CHECK (interval_months > 0 AND alternative_interval_months > 0), 
	CONSTRAINT ck_care_gap_rule_visit_window CHECK (measure_kind <> 'vital-each-visit' OR interval_months IS NOT NULL), 
	CONSTRAINT ck_care_gap_rule_alternative CHECK ((alternative_measure_kind IS NULL AND alternative_interval_months IS NULL AND cardinality(alternative_measure_codes) = 0) OR (alternative_measure_kind IN ('lab', 'exam', 'procedure', 'immunization') AND array_to_string(alternative_measure_codes, ' ') ~ '^[^|\s]+\|[^|\s]+( [^|\s]+\|[^|\s]+)*$')), 
	CONSTRAINT ck_care_gap_rule_population_sex_codes CHECK (population_sex IN ('female', 'male')), 
	CONSTRAINT ck_care_gap_rule_review_status_codes CHECK (review_status IN ('to-be-reviewed-by-a-clinician', 'reviewed-by-a-clinician')), 
	CONSTRAINT ck_care_gap_rule_source CHECK (source_text ~ '[^[:space:]]' AND source_citation ~ '[^[:space:]]'), 
	CONSTRAINT ck_care_gap_rule_code_format CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,63}$'), 
	CONSTRAINT fk_care_gap_rule_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT
);

CREATE INDEX ix_care_gap_rule_tenant_id ON admin.care_gap_rule (tenant_id);

GRANT SELECT ON admin.care_gap_rule TO shri_app;
ALTER TABLE admin.care_gap_rule ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin.care_gap_rule FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON admin.care_gap_rule FOR SELECT USING (tenant_id IS NULL OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
CREATE POLICY tenant_write ON admin.care_gap_rule USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
REVOKE ALL ON admin.care_gap_rule FROM PUBLIC;
