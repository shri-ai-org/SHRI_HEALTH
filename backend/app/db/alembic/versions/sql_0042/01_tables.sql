-- Generated from the models (app/db/models/fhir/orders.py ImagingStudy, ImagingStudySourceFile)
-- for migration 0042 (D132, #630). Frozen: schema changes are new revisions.

CREATE TABLE clinical.imaging_study (
	status VARCHAR(40) NOT NULL, 
	subject_patient_id UUID NOT NULL, 
	started TIMESTAMP WITH TIME ZONE, 
	number_of_series INTEGER, 
	number_of_instances INTEGER, 
	description VARCHAR(200), 
	facility_id UUID NOT NULL, 
	store_study_instance_uid VARCHAR(64) NOT NULL, 
	original_study_instance_uid VARCHAR(64) NOT NULL, 
	modalities VARCHAR(16)[] DEFAULT '{}' NOT NULL, 
	diagnostic_report_id UUID, 
	imported_by_user_id UUID, 
	imported_at TIMESTAMP WITH TIME ZONE, 
	mismatch_reason VARCHAR(500), 
	attribution JSONB, 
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
	CONSTRAINT pk_imaging_study PRIMARY KEY (id), 
	CONSTRAINT ck_imaging_study_store_uid_format CHECK (store_study_instance_uid ~ '^[0-9]+(\.[0-9]+)*$' AND length(store_study_instance_uid) <= 64), 
	CONSTRAINT ck_imaging_study_original_uid_format CHECK (original_study_instance_uid ~ '^[0-9]+(\.[0-9]+)*$' AND length(original_study_instance_uid) <= 64), 
	CONSTRAINT ck_imaging_study_modalities_upper CHECK (array_position(modalities, NULL) IS NULL AND array_to_string(modalities, ',') ~ '^[A-Z0-9]*(,[A-Z0-9]+)*$'), 
	CONSTRAINT ck_imaging_study_series_count_not_negative CHECK (number_of_series IS NULL OR number_of_series >= 0), 
	CONSTRAINT ck_imaging_study_instance_count_not_negative CHECK (number_of_instances IS NULL OR number_of_instances >= 0), 
	CONSTRAINT ck_imaging_study_mismatch_reason_given CHECK (mismatch_reason IS NULL OR btrim(mismatch_reason) <> ''), 
	CONSTRAINT ck_imaging_study_attribution_is_object CHECK (attribution IS NULL OR jsonb_typeof(attribution) = 'object'), 
	CONSTRAINT uq_imaging_study_store_uid UNIQUE (store_study_instance_uid), 
	CONSTRAINT ck_imaging_study_meta_security_codes CHECK (meta_security <@ ARRAY['L', 'M', 'N', 'R', 'V', 'PSY', 'SUD', 'ETH', 'HIV', 'SEX', 'SOC', 'CEL']::varchar[]), 
	CONSTRAINT ck_imaging_study_extension_is_array CHECK (jsonb_typeof(extension) = 'array'), 
	CONSTRAINT fk_imaging_study_subject_patient_id_patient FOREIGN KEY(subject_patient_id) REFERENCES clinical.patient (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_imaging_study_facility_id_facility FOREIGN KEY(facility_id) REFERENCES admin.facility (id), 
	CONSTRAINT fk_imaging_study_diagnostic_report_id_diagnostic_report FOREIGN KEY(diagnostic_report_id) REFERENCES clinical.diagnostic_report (id), 
	CONSTRAINT fk_imaging_study_imported_by_user_id_app_user FOREIGN KEY(imported_by_user_id) REFERENCES admin.app_user (id), 
	CONSTRAINT fk_imaging_study_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_imaging_study_created_by_user_id_app_user FOREIGN KEY(created_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_imaging_study_updated_by_user_id_app_user FOREIGN KEY(updated_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_imaging_study_verified_by_user_id_app_user FOREIGN KEY(verified_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT ck_imaging_study_status_codes CHECK (status IN ('registered', 'available', 'cancelled', 'entered-in-error', 'unknown')), 
	CONSTRAINT ck_imaging_study_entry_source_codes CHECK (entry_source IN ('clinician', 'imported', 'patient-reported', 'ai-generated', 'device', 'interface')), 
	CONSTRAINT uq_imaging_study_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_imaging_study_ai_entry_verified CHECK (entry_source <> 'ai-generated' OR (ai_suggestion_id IS NOT NULL AND verified_by_user_id IS NOT NULL))
);

CREATE INDEX ix_imaging_study_patient_started ON clinical.imaging_study (subject_patient_id, started);

CREATE INDEX ix_imaging_study_tenant_id ON clinical.imaging_study (tenant_id);

CREATE UNIQUE INDEX uq_imaging_study_live_original_uid ON clinical.imaging_study (tenant_id, original_study_instance_uid) WHERE status <> 'entered-in-error';

CREATE TABLE clinical.imaging_study_source_file (
	imaging_study_id UUID NOT NULL, 
	binary_object_id UUID NOT NULL, 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_imaging_study_source_file PRIMARY KEY (id), 
	CONSTRAINT uq_imaging_study_source_file UNIQUE (imaging_study_id, binary_object_id), 
	CONSTRAINT fk_imaging_study_source_file_imaging_study_id_imaging_study FOREIGN KEY(imaging_study_id) REFERENCES clinical.imaging_study (id) ON DELETE CASCADE, 
	CONSTRAINT fk_imaging_study_source_file_binary_object_id_binary_object FOREIGN KEY(binary_object_id) REFERENCES admin.binary_object (id), 
	CONSTRAINT fk_imaging_study_source_file_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT
);

CREATE INDEX ix_imaging_study_source_file_binary_object_id ON clinical.imaging_study_source_file (binary_object_id);

CREATE INDEX ix_imaging_study_source_file_imaging_study_id ON clinical.imaging_study_source_file (imaging_study_id);

CREATE INDEX ix_imaging_study_source_file_tenant_id ON clinical.imaging_study_source_file (tenant_id);

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_ai_suggestion_id_ai_suggestion FOREIGN KEY(ai_suggestion_id) REFERENCES admin.ai_suggestion (id) ON DELETE RESTRICT;

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_ai_suggestion_id_same_patient FOREIGN KEY(subject_patient_id, ai_suggestion_id) REFERENCES admin.ai_suggestion (patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_ai_suggestion_id_tenant FOREIGN KEY(tenant_id, ai_suggestion_id) REFERENCES admin.ai_suggestion (tenant_id, id);

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_diagnostic_report_id_same_patient FOREIGN KEY(subject_patient_id, diagnostic_report_id) REFERENCES clinical.diagnostic_report (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_diagnostic_report_id_tenant FOREIGN KEY(tenant_id, diagnostic_report_id) REFERENCES clinical.diagnostic_report (tenant_id, id);

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_facility_id_tenant FOREIGN KEY(tenant_id, facility_id) REFERENCES admin.facility (tenant_id, id);

ALTER TABLE clinical.imaging_study ADD CONSTRAINT fk_imaging_study_subject_patient_id_tenant FOREIGN KEY(tenant_id, subject_patient_id) REFERENCES clinical.patient (tenant_id, id);

ALTER TABLE clinical.imaging_study_source_file ADD CONSTRAINT fk_imaging_study_source_file_binary_object_id_tenant FOREIGN KEY(tenant_id, binary_object_id) REFERENCES admin.binary_object (tenant_id, id);

ALTER TABLE clinical.imaging_study_source_file ADD CONSTRAINT fk_imaging_study_source_file_imaging_study_id_tenant FOREIGN KEY(tenant_id, imaging_study_id) REFERENCES clinical.imaging_study (tenant_id, id);
