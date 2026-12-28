-- Generated from the models (gen_db_rules.schema_sql). Frozen: admin.cover_sheet, its keys and
-- indexes, and document_reference's link to the order it answers.

CREATE TABLE admin.cover_sheet (
	patient_id UUID NOT NULL, 
	encounter_id UUID, 
	service_request_id UUID, 
	category VARCHAR(40), 
	code VARCHAR(8) NOT NULL, 
	binary_object_id UUID NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	used_at TIMESTAMP WITH TIME ZONE, 
	document_reference_id UUID, 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by_user_id UUID, 
	updated_by_user_id UUID, 
	version INTEGER DEFAULT 1 NOT NULL, 
	CONSTRAINT pk_cover_sheet PRIMARY KEY (id), 
	CONSTRAINT uq_cover_sheet_tenant_id_code UNIQUE (tenant_id, code), 
	CONSTRAINT uq_cover_sheet_document_reference_id UNIQUE (document_reference_id), 
	CONSTRAINT ck_cover_sheet_code_format CHECK (code ~ '^[23456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$'), 
	CONSTRAINT ck_cover_sheet_not_generated_category CHECK (category IS DISTINCT FROM 'after-visit-summary'), 
	CONSTRAINT ck_cover_sheet_expires_after_made CHECK (expires_at > created_at), 
	CONSTRAINT ck_cover_sheet_used_with_document CHECK ((used_at IS NULL) = (document_reference_id IS NULL)), 
	CONSTRAINT ck_cover_sheet_used_before_expiry CHECK (used_at IS NULL OR used_at <= expires_at), 
	CONSTRAINT fk_cover_sheet_patient_id_patient FOREIGN KEY(patient_id) REFERENCES clinical.patient (id), 
	CONSTRAINT fk_cover_sheet_encounter_id_encounter FOREIGN KEY(encounter_id) REFERENCES clinical.encounter (id), 
	CONSTRAINT fk_cover_sheet_service_request_id_service_request FOREIGN KEY(service_request_id) REFERENCES clinical.service_request (id), 
	CONSTRAINT fk_cover_sheet_binary_object_id_binary_object FOREIGN KEY(binary_object_id) REFERENCES admin.binary_object (id), 
	CONSTRAINT fk_cover_sheet_document_reference_id_document_reference FOREIGN KEY(document_reference_id) REFERENCES clinical.document_reference (id), 
	CONSTRAINT fk_cover_sheet_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_cover_sheet_created_by_user_id_app_user FOREIGN KEY(created_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT fk_cover_sheet_updated_by_user_id_app_user FOREIGN KEY(updated_by_user_id) REFERENCES admin.app_user (id) ON DELETE SET NULL, 
	CONSTRAINT ck_cover_sheet_category_codes CHECK (category IN ('consent', 'outside-record', 'lab-report', 'imaging-report', 'referral', 'identity', 'insurance', 'correspondence', 'clinical-photo', 'after-visit-summary', 'other'))
);

CREATE INDEX ix_cover_sheet_patient_id ON admin.cover_sheet (patient_id);

CREATE INDEX ix_cover_sheet_tenant_id ON admin.cover_sheet (tenant_id);

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_binary_object_id_tenant FOREIGN KEY(tenant_id, binary_object_id) REFERENCES admin.binary_object (tenant_id, id);

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_document_reference_id_same_patient FOREIGN KEY(patient_id, document_reference_id) REFERENCES clinical.document_reference (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_document_reference_id_tenant FOREIGN KEY(tenant_id, document_reference_id) REFERENCES clinical.document_reference (tenant_id, id);

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_encounter_id_same_patient FOREIGN KEY(patient_id, encounter_id) REFERENCES clinical.encounter (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_encounter_id_tenant FOREIGN KEY(tenant_id, encounter_id) REFERENCES clinical.encounter (tenant_id, id);

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_patient_id_tenant FOREIGN KEY(tenant_id, patient_id) REFERENCES clinical.patient (tenant_id, id);

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_service_request_id_same_patient FOREIGN KEY(patient_id, service_request_id) REFERENCES clinical.service_request (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE admin.cover_sheet ADD CONSTRAINT fk_cover_sheet_service_request_id_tenant FOREIGN KEY(tenant_id, service_request_id) REFERENCES clinical.service_request (tenant_id, id);

ALTER TABLE clinical.document_reference ADD COLUMN ext_service_request_id UUID;

ALTER TABLE clinical.document_reference ADD CONSTRAINT fk_document_reference_ext_service_request_id_same_patient FOREIGN KEY(subject_patient_id, ext_service_request_id) REFERENCES clinical.service_request (subject_patient_id, id) DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE clinical.document_reference ADD CONSTRAINT fk_document_reference_ext_service_request_id_service_request FOREIGN KEY(ext_service_request_id) REFERENCES clinical.service_request (id);

ALTER TABLE clinical.document_reference ADD CONSTRAINT fk_document_reference_ext_service_request_id_tenant FOREIGN KEY(tenant_id, ext_service_request_id) REFERENCES clinical.service_request (tenant_id, id);

