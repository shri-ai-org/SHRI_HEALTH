-- Generated (gen_db_rules.versioning_sql). Frozen: the snapshot, version and history triggers,
-- the activities' touch trigger, and shri_resource_table with CarePlan.
CREATE OR REPLACE FUNCTION clinical.shri_snapshot_care_plan(p_id uuid) RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT to_jsonb(r) || jsonb_build_object('_children', jsonb_build_object(
      'care_plan_activity', coalesce((SELECT jsonb_agg(to_jsonb(c1) ORDER BY c1.created_at, c1.id) FROM clinical.care_plan_activity c1 WHERE c1.care_plan_id = r.id), '[]'::jsonb)))
  FROM clinical.care_plan r WHERE r.id = p_id
$$;
CREATE TRIGGER trg_care_plan_version BEFORE INSERT OR UPDATE ON clinical.care_plan
  FOR EACH ROW EXECUTE FUNCTION shri_fhir_version();
CREATE CONSTRAINT TRIGGER trg_care_plan_history AFTER INSERT OR UPDATE ON clinical.care_plan
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION shri_fhir_history('CarePlan');

CREATE TRIGGER trg_care_plan_activity_touch AFTER INSERT OR UPDATE OR DELETE ON clinical.care_plan_activity
  FOR EACH ROW EXECUTE FUNCTION shri_fhir_touch_parent('care_plan_id', 'care_plan', 'meta_last_updated');

CREATE OR REPLACE FUNCTION clinical.shri_resource_table(resource_type text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT CASE resource_type WHEN 'AllergyIntolerance' THEN 'allergy_intolerance' WHEN 'Appointment' THEN 'appointment' WHEN 'CarePlan' THEN 'care_plan' WHEN 'Composition' THEN 'composition' WHEN 'Condition' THEN 'condition' WHEN 'Consent' THEN 'consent' WHEN 'Coverage' THEN 'coverage' WHEN 'DetectedIssue' THEN 'detected_issue' WHEN 'DiagnosticReport' THEN 'diagnostic_report' WHEN 'DocumentReference' THEN 'document_reference' WHEN 'Encounter' THEN 'encounter' WHEN 'FamilyMemberHistory' THEN 'family_member_history' WHEN 'ImagingStudy' THEN 'imaging_study' WHEN 'Immunization' THEN 'immunization' WHEN 'Location' THEN 'location' WHEN 'Medication' THEN 'medication' WHEN 'MedicationDispense' THEN 'medication_dispense' WHEN 'MedicationRequest' THEN 'medication_request' WHEN 'MedicationStatement' THEN 'medication_statement' WHEN 'Observation' THEN 'observation' WHEN 'Organization' THEN 'organization' WHEN 'Patient' THEN 'patient' WHEN 'Practitioner' THEN 'practitioner' WHEN 'PractitionerRole' THEN 'practitioner_role' WHEN 'Procedure' THEN 'procedure' WHEN 'Provenance' THEN 'provenance' WHEN 'RelatedPerson' THEN 'related_person' WHEN 'Schedule' THEN 'schedule' WHEN 'ServiceRequest' THEN 'service_request' WHEN 'Specimen' THEN 'specimen' END $$;
