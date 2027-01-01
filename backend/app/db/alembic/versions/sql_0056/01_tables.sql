-- Generated from the models (gen_db_rules.schema_sql). Frozen: the two tables, their checks,
-- keys and indexes.
CREATE TABLE clinical.care_plan (
	status VARCHAR(40) DEFAULT 'draft' NOT NULL, 
	intent VARCHAR(40) DEFAULT 'plan' NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	description VARCHAR(2000), 
	subject_patient_id UUID NOT NULL, 
	encounter_id UUID, 
	period_start DATE, 
	period_end DATE, 
	created TIMESTAMP WITH TIME ZONE, 
	author_practitioner_id UUID, 
	ext_status_reason VARCHAR(500), 
	meta_version_id INTEGER DEFAULT 1 NOT NULL, 
	meta_last_updated TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	meta_txid BIGINT, 
	meta_security VARCHAR(10)[] DEFAULT '{}' NOT NULL, 
	extension JSONB DEFAULT '[]' NOT NULL, 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by_user_id UUID, 
	updated_by_user_id UUID, 
	source_system VARCHAR(100), 
	source_record_id VARCHAR(200), 
	verified_at TIMESTAMP WITH TIME ZONE, 
	entry_source VARCHAR(40) DEFAULT 'clinician' NOT NULL, 
	verified_by_user_id UUID, 
	ai_suggestion_id UUID, 
	CONSTRAINT pk_care_plan PRIMARY KEY (id), 
	CONSTRAINT ck_care_plan_intent_plan CHECK (intent = 'plan'), 
	CONSTRAINT ck_care_plan_status_known CHECK (status <> 'unknown'), 
	CONSTRAINT ck_care_plan_has_start CHECK (period_start IS NOT NULL), 
	CONSTRAINT ck_care_plan_reason_for_hold_or_stop CHECK (status NOT IN ('on-hold', 'revoked', 'entered-in-error') OR ext_status_reason IS NOT NULL), 
	CONSTRAINT ck_care_plan_status_reason_not_blank CHECK (ext_status_reason IS NULL OR btrim(ext_status_reason) <> ''), 
	CONSTRAINT ck_care_plan_title_not_blank CHECK (btrim(title) <> ''), 
	CONSTRAINT ck_care_plan_meta_security_codes CHECK (meta_security <@ ARRAY['L', 'M', 'N', 'R', 'V', 'PSY', 'SUD', 'ETH', 'HIV', 'SEX', 'SOC', 'CEL']::varchar[]), 
	CONSTRAINT ck_care_plan_extension_is_array CHECK (jsonb_typeof(extension) = 'array'), 
	CONSTRAINT fk_care_plan_subject_patient_id_patient FOREIGN KEY(subject_patient_id) REFERENCES clinical.patient (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_care_plan_encounter_id_encounter FOREIGN KEY(encounter_id) REFERENCES clinical.encounter (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_care_plan_author_practitioner_id_practitioner FOREIGN KEY(author_practitioner_id) REFERENCES clinical.practitioner (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_care_plan_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_care_plan_created_by_user_id_app_user FOREIGN KEY(created_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_care_plan_updated_by_user_id_app_user FOREIGN KEY(updated_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_care_plan_verified_by_user_id_app_user FOREIGN KEY(verified_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT ck_care_plan_status_codes CHECK (status IN ('draft', 'active', 'on-hold', 'revoked', 'completed', 'entered-in-error', 'unknown')), 
	CONSTRAINT ck_care_plan_intent_codes CHECK (intent IN ('proposal', 'plan', 'directive', 'order', 'original-order', 'reflex-order', 'filler-order', 'instance-order', 'option')), 
	CONSTRAINT ck_care_plan_entry_source_codes CHECK (entry_source IN ('clinician', 'imported', 'patient-reported', 'ai-generated', 'device', 'interface')), 
	CONSTRAINT ck_care_plan_fhir_period_per_1 CHECK (period_end IS NULL OR period_start IS NULL OR period_start <= period_end), 
	CONSTRAINT uq_care_plan_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_care_plan_ai_entry_verified CHECK (entry_source <> 'ai-generated' OR (ai_suggestion_id IS NOT NULL AND verified_by_user_id IS NOT NULL))
);

CREATE INDEX ix_care_plan_patient_start ON clinical.care_plan (subject_patient_id, period_start);

CREATE INDEX ix_care_plan_tenant_id ON clinical.care_plan (tenant_id);

CREATE TABLE clinical.care_plan_activity (
	care_plan_id UUID NOT NULL, 
	sequence SMALLINT NOT NULL, 
	detail_kind VARCHAR(40) NOT NULL, 
	detail_status VARCHAR(40) DEFAULT 'not-started' NOT NULL, 
	detail_product_code_system VARCHAR(300), 
	detail_product_code_code VARCHAR(64), 
	detail_product_code_display VARCHAR(500), 
	detail_product_code_text VARCHAR(1000), 
	detail_description VARCHAR(500), 
	detail_scheduled_count INTEGER, 
	detail_scheduled_period INTEGER, 
	detail_scheduled_period_unit VARCHAR(40), 
	medication_request_id UUID, 
	ext_dose VARCHAR(100), 
	ext_route VARCHAR(100), 
	ext_frequency VARCHAR(100), 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_care_plan_activity PRIMARY KEY (id), 
	CONSTRAINT uq_care_plan_activity_sequence UNIQUE (care_plan_id, sequence), 
	CONSTRAINT ck_care_plan_activity_sequence_range CHECK (sequence >= 0 AND sequence < 50), 
	CONSTRAINT ck_care_plan_activity_fields_of_kind CHECK (CASE detail_kind WHEN 'MedicationRequest' THEN detail_product_code_code IS NOT NULL AND detail_description IS NULL AND detail_scheduled_count IS NULL AND detail_scheduled_period IS NULL AND detail_scheduled_period_unit IS NULL ELSE detail_description IS NOT NULL AND detail_product_code_code IS NULL AND detail_product_code_text IS NULL AND ext_dose IS NULL AND ext_route IS NULL AND ext_frequency IS NULL AND medication_request_id IS NULL END), 
	CONSTRAINT ck_care_plan_activity_session_count_range CHECK (detail_scheduled_count IS NULL OR detail_scheduled_count BETWEEN 1 AND 365), 
	CONSTRAINT ck_care_plan_activity_repeat_value_and_unit CHECK ((detail_scheduled_period IS NULL) = (detail_scheduled_period_unit IS NULL)), 
	CONSTRAINT ck_care_plan_activity_repeat_range CHECK (detail_scheduled_period IS NULL OR detail_scheduled_period BETWEEN 1 AND 52), 
	CONSTRAINT fk_care_plan_activity_care_plan_id_care_plan FOREIGN KEY(care_plan_id) REFERENCES clinical.care_plan (id) ON DELETE CASCADE, 
	CONSTRAINT fk_care_plan_activity_detail_product_code_system_code_system FOREIGN KEY(detail_product_code_system) REFERENCES admin.code_system (uri) ON UPDATE CASCADE, 
	CONSTRAINT fk_care_plan_activity_medication_request_id_medication_request FOREIGN KEY(medication_request_id) REFERENCES clinical.medication_request (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_care_plan_activity_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT, 
	CONSTRAINT ck_care_plan_activity_detail_kind_codes CHECK (detail_kind IN ('MedicationRequest', 'ServiceRequest')), 
	CONSTRAINT ck_care_plan_activity_detail_status_codes CHECK (detail_status IN ('not-started', 'scheduled', 'in-progress', 'on-hold', 'completed', 'cancelled', 'stopped', 'unknown', 'entered-in-error')), 
	CONSTRAINT ck_care_plan_activity_detail_scheduled_period_unit_codes CHECK (detail_scheduled_period_unit IN ('d', 'wk')), 
	CONSTRAINT ck_care_plan_activity_fhir_detail_product_codeable_con_7f63cac7 CHECK ((detail_product_code_code IS NULL) = (detail_product_code_system IS NULL)), 
	CONSTRAINT ck_care_plan_activity_fhir_detail_product_codeable_con_bb36eaaa CHECK (detail_product_code_display IS NULL OR detail_product_code_code IS NOT NULL)
);

CREATE INDEX ix_care_plan_activity_care_plan_id ON clinical.care_plan_activity (care_plan_id);

CREATE INDEX ix_care_plan_activity_medication_request_id ON clinical.care_plan_activity (medication_request_id);

CREATE INDEX ix_care_plan_activity_tenant_id ON clinical.care_plan_activity (tenant_id);

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_ai_suggestion_id_ai_suggestion FOREIGN KEY(ai_suggestion_id) REFERENCES admin.ai_suggestion (id) ON DELETE RESTRICT;

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_ai_suggestion_id_same_patient FOREIGN KEY(subject_patient_id, ai_suggestion_id) REFERENCES admin.ai_suggestion (patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_ai_suggestion_id_tenant FOREIGN KEY(tenant_id, ai_suggestion_id) REFERENCES admin.ai_suggestion (tenant_id, id);

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_author_practitioner_id_tenant FOREIGN KEY(tenant_id, author_practitioner_id) REFERENCES clinical.practitioner (tenant_id, id);

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_encounter_id_same_patient FOREIGN KEY(subject_patient_id, encounter_id) REFERENCES clinical.encounter (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_encounter_id_tenant FOREIGN KEY(tenant_id, encounter_id) REFERENCES clinical.encounter (tenant_id, id);

ALTER TABLE clinical.care_plan ADD CONSTRAINT fk_care_plan_subject_patient_id_tenant FOREIGN KEY(tenant_id, subject_patient_id) REFERENCES clinical.patient (tenant_id, id);

ALTER TABLE clinical.care_plan_activity ADD CONSTRAINT fk_care_plan_activity_care_plan_id_tenant FOREIGN KEY(tenant_id, care_plan_id) REFERENCES clinical.care_plan (tenant_id, id);

ALTER TABLE clinical.care_plan_activity ADD CONSTRAINT fk_care_plan_activity_medication_request_id_tenant FOREIGN KEY(tenant_id, medication_request_id) REFERENCES clinical.medication_request (tenant_id, id);

