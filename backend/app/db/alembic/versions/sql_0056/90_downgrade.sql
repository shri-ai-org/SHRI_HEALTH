-- The downgrade: shri_resource_table as 0055 left it, without CarePlan.

CREATE OR REPLACE FUNCTION clinical.shri_resource_table(resource_type text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT CASE resource_type WHEN 'AllergyIntolerance' THEN 'allergy_intolerance' WHEN 'Appointment' THEN 'appointment' WHEN 'Composition' THEN 'composition' WHEN 'Condition' THEN 'condition' WHEN 'Consent' THEN 'consent' WHEN 'Coverage' THEN 'coverage' WHEN 'DetectedIssue' THEN 'detected_issue' WHEN 'DiagnosticReport' THEN 'diagnostic_report' WHEN 'DocumentReference' THEN 'document_reference' WHEN 'Encounter' THEN 'encounter' WHEN 'FamilyMemberHistory' THEN 'family_member_history' WHEN 'ImagingStudy' THEN 'imaging_study' WHEN 'Immunization' THEN 'immunization' WHEN 'Location' THEN 'location' WHEN 'Medication' THEN 'medication' WHEN 'MedicationDispense' THEN 'medication_dispense' WHEN 'MedicationRequest' THEN 'medication_request' WHEN 'MedicationStatement' THEN 'medication_statement' WHEN 'Observation' THEN 'observation' WHEN 'Organization' THEN 'organization' WHEN 'Patient' THEN 'patient' WHEN 'Practitioner' THEN 'practitioner' WHEN 'PractitionerRole' THEN 'practitioner_role' WHEN 'Procedure' THEN 'procedure' WHEN 'Provenance' THEN 'provenance' WHEN 'RelatedPerson' THEN 'related_person' WHEN 'Schedule' THEN 'schedule' WHEN 'ServiceRequest' THEN 'service_request' WHEN 'Specimen' THEN 'specimen' END $$;

-- The /fhir restricted-chart policies on history and provenance, and the lookup-denied
-- function, as 0055 left them (without CarePlan).
DROP POLICY fhir_hide_restricted ON clinical.fhir_resource_history;
DROP POLICY fhir_hide_restricted ON clinical.provenance;
CREATE POLICY fhir_hide_restricted ON clinical.fhir_resource_history AS RESTRICTIVE FOR SELECT TO shri_fhir_reader USING (CASE resource_type WHEN 'AllergyIntolerance' THEN EXISTS (SELECT 1 FROM clinical.allergy_intolerance v WHERE v.id = resource_id) WHEN 'Appointment' THEN EXISTS (SELECT 1 FROM clinical.appointment v WHERE v.id = resource_id) WHEN 'Composition' THEN EXISTS (SELECT 1 FROM clinical.composition v WHERE v.id = resource_id) WHEN 'Condition' THEN EXISTS (SELECT 1 FROM clinical.condition v WHERE v.id = resource_id) WHEN 'Consent' THEN EXISTS (SELECT 1 FROM clinical.consent v WHERE v.id = resource_id) WHEN 'Coverage' THEN EXISTS (SELECT 1 FROM clinical.coverage v WHERE v.id = resource_id) WHEN 'DetectedIssue' THEN EXISTS (SELECT 1 FROM clinical.detected_issue v WHERE v.id = resource_id) WHEN 'DiagnosticReport' THEN EXISTS (SELECT 1 FROM clinical.diagnostic_report v WHERE v.id = resource_id) WHEN 'DocumentReference' THEN EXISTS (SELECT 1 FROM clinical.document_reference v WHERE v.id = resource_id) WHEN 'Encounter' THEN EXISTS (SELECT 1 FROM clinical.encounter v WHERE v.id = resource_id) WHEN 'FamilyMemberHistory' THEN EXISTS (SELECT 1 FROM clinical.family_member_history v WHERE v.id = resource_id) WHEN 'ImagingStudy' THEN EXISTS (SELECT 1 FROM clinical.imaging_study v WHERE v.id = resource_id) WHEN 'Immunization' THEN EXISTS (SELECT 1 FROM clinical.immunization v WHERE v.id = resource_id) WHEN 'Location' THEN EXISTS (SELECT 1 FROM clinical.location v WHERE v.id = resource_id) WHEN 'Medication' THEN EXISTS (SELECT 1 FROM clinical.medication v WHERE v.id = resource_id) WHEN 'MedicationDispense' THEN EXISTS (SELECT 1 FROM clinical.medication_dispense v WHERE v.id = resource_id) WHEN 'MedicationRequest' THEN EXISTS (SELECT 1 FROM clinical.medication_request v WHERE v.id = resource_id) WHEN 'MedicationStatement' THEN EXISTS (SELECT 1 FROM clinical.medication_statement v WHERE v.id = resource_id) WHEN 'Observation' THEN EXISTS (SELECT 1 FROM clinical.observation v WHERE v.id = resource_id) WHEN 'Organization' THEN EXISTS (SELECT 1 FROM clinical.organization v WHERE v.id = resource_id) WHEN 'Patient' THEN EXISTS (SELECT 1 FROM clinical.patient v WHERE v.id = resource_id) WHEN 'Practitioner' THEN EXISTS (SELECT 1 FROM clinical.practitioner v WHERE v.id = resource_id) WHEN 'PractitionerRole' THEN EXISTS (SELECT 1 FROM clinical.practitioner_role v WHERE v.id = resource_id) WHEN 'Procedure' THEN EXISTS (SELECT 1 FROM clinical.procedure v WHERE v.id = resource_id) WHEN 'Provenance' THEN EXISTS (SELECT 1 FROM clinical.provenance v WHERE v.id = resource_id) WHEN 'RelatedPerson' THEN EXISTS (SELECT 1 FROM clinical.related_person v WHERE v.id = resource_id) WHEN 'Schedule' THEN EXISTS (SELECT 1 FROM clinical.schedule v WHERE v.id = resource_id) WHEN 'ServiceRequest' THEN EXISTS (SELECT 1 FROM clinical.service_request v WHERE v.id = resource_id) WHEN 'Specimen' THEN EXISTS (SELECT 1 FROM clinical.specimen v WHERE v.id = resource_id) ELSE false END);
CREATE POLICY fhir_hide_restricted ON clinical.provenance AS RESTRICTIVE FOR SELECT TO shri_fhir_reader USING (CASE target_resource_type WHEN 'AllergyIntolerance' THEN EXISTS (SELECT 1 FROM clinical.allergy_intolerance v WHERE v.id = target_id) WHEN 'Appointment' THEN EXISTS (SELECT 1 FROM clinical.appointment v WHERE v.id = target_id) WHEN 'Composition' THEN EXISTS (SELECT 1 FROM clinical.composition v WHERE v.id = target_id) WHEN 'Condition' THEN EXISTS (SELECT 1 FROM clinical.condition v WHERE v.id = target_id) WHEN 'Consent' THEN EXISTS (SELECT 1 FROM clinical.consent v WHERE v.id = target_id) WHEN 'Coverage' THEN EXISTS (SELECT 1 FROM clinical.coverage v WHERE v.id = target_id) WHEN 'DetectedIssue' THEN EXISTS (SELECT 1 FROM clinical.detected_issue v WHERE v.id = target_id) WHEN 'DiagnosticReport' THEN EXISTS (SELECT 1 FROM clinical.diagnostic_report v WHERE v.id = target_id) WHEN 'DocumentReference' THEN EXISTS (SELECT 1 FROM clinical.document_reference v WHERE v.id = target_id) WHEN 'Encounter' THEN EXISTS (SELECT 1 FROM clinical.encounter v WHERE v.id = target_id) WHEN 'FamilyMemberHistory' THEN EXISTS (SELECT 1 FROM clinical.family_member_history v WHERE v.id = target_id) WHEN 'ImagingStudy' THEN EXISTS (SELECT 1 FROM clinical.imaging_study v WHERE v.id = target_id) WHEN 'Immunization' THEN EXISTS (SELECT 1 FROM clinical.immunization v WHERE v.id = target_id) WHEN 'Location' THEN EXISTS (SELECT 1 FROM clinical.location v WHERE v.id = target_id) WHEN 'Medication' THEN EXISTS (SELECT 1 FROM clinical.medication v WHERE v.id = target_id) WHEN 'MedicationDispense' THEN EXISTS (SELECT 1 FROM clinical.medication_dispense v WHERE v.id = target_id) WHEN 'MedicationRequest' THEN EXISTS (SELECT 1 FROM clinical.medication_request v WHERE v.id = target_id) WHEN 'MedicationStatement' THEN EXISTS (SELECT 1 FROM clinical.medication_statement v WHERE v.id = target_id) WHEN 'Observation' THEN EXISTS (SELECT 1 FROM clinical.observation v WHERE v.id = target_id) WHEN 'Organization' THEN EXISTS (SELECT 1 FROM clinical.organization v WHERE v.id = target_id) WHEN 'Patient' THEN EXISTS (SELECT 1 FROM clinical.patient v WHERE v.id = target_id) WHEN 'Practitioner' THEN EXISTS (SELECT 1 FROM clinical.practitioner v WHERE v.id = target_id) WHEN 'PractitionerRole' THEN EXISTS (SELECT 1 FROM clinical.practitioner_role v WHERE v.id = target_id) WHEN 'Procedure' THEN EXISTS (SELECT 1 FROM clinical.procedure v WHERE v.id = target_id) WHEN 'RelatedPerson' THEN EXISTS (SELECT 1 FROM clinical.related_person v WHERE v.id = target_id) WHEN 'Schedule' THEN EXISTS (SELECT 1 FROM clinical.schedule v WHERE v.id = target_id) WHEN 'ServiceRequest' THEN EXISTS (SELECT 1 FROM clinical.service_request v WHERE v.id = target_id) WHEN 'Specimen' THEN EXISTS (SELECT 1 FROM clinical.specimen v WHERE v.id = target_id) ELSE false END);

-- Generated by tools/gen_db_rules.py - the /fhir denied-lookup audit. Do not edit.
-- Called by the /fhir facade when it cannot serve a resource ID it was asked for. It decides
-- here, as shri_migrator under the caller's clinic, whether the chart is restricted or the
-- resource does not exist, and writes the audit row itself. It returns nothing, so the
-- facade (and anyone who takes it over) cannot use it to learn which: the client gets the
-- same 404 either way (D22). Restricted: a security event (access denied). Not found: an
-- ordinary failed read, so the compliance officer's security log holds only restricted hits.
-- Every name in the body is schema-qualified, so search_path is pinned to pg_catalog, pg_temp
-- like every definer function (migration 0051; 0006 created it with pg_catalog, clinical, audit).
CREATE OR REPLACE FUNCTION audit.record_fhir_lookup_denied(p_resource_type text, p_resource_id uuid)
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := NULLIF(current_setting('app.current_tenant_id', true), '')::uuid;
  v_user uuid := NULLIF(current_setting('app.current_user_id', true), '')::uuid;
  v_found boolean := false;
  v_patient uuid;
  v_next_type text;
  v_next_id uuid;
  v_restricted boolean := false;
BEGIN
  IF v_tenant IS NULL THEN
    RAISE EXCEPTION 'no clinic set for this /fhir request' USING ERRCODE = '42501';
  END IF;
  IF p_resource_id IS NULL OR p_resource_type IS NULL
     OR p_resource_type NOT IN ('AllergyIntolerance', 'Appointment', 'Composition', 'Condition', 'Consent', 'Coverage', 'DetectedIssue', 'DiagnosticReport', 'DocumentReference', 'Encounter', 'FamilyMemberHistory', 'ImagingStudy', 'Immunization', 'Location', 'Medication', 'MedicationDispense', 'MedicationRequest', 'MedicationStatement', 'Observation', 'Organization', 'Patient', 'Practitioner', 'PractitionerRole', 'Procedure', 'Provenance', 'RelatedPerson', 'Schedule', 'ServiceRequest', 'Specimen') THEN
    RAISE EXCEPTION 'not a /fhir resource type' USING ERRCODE = '22023';
  END IF;
  CASE p_resource_type
    WHEN 'AllergyIntolerance' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.allergy_intolerance r WHERE r.id = p_resource_id;
    WHEN 'Appointment' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.appointment r WHERE r.id = p_resource_id;
    WHEN 'Composition' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.composition r WHERE r.id = p_resource_id;
    WHEN 'Condition' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.condition r WHERE r.id = p_resource_id;
    WHEN 'Consent' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.consent r WHERE r.id = p_resource_id;
    WHEN 'Coverage' THEN
      SELECT true, r.beneficiary_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.coverage r WHERE r.id = p_resource_id;
    WHEN 'DetectedIssue' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.detected_issue r WHERE r.id = p_resource_id;
    WHEN 'DiagnosticReport' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.diagnostic_report r WHERE r.id = p_resource_id;
    WHEN 'DocumentReference' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.document_reference r WHERE r.id = p_resource_id;
    WHEN 'Encounter' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.encounter r WHERE r.id = p_resource_id;
    WHEN 'FamilyMemberHistory' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.family_member_history r WHERE r.id = p_resource_id;
    WHEN 'ImagingStudy' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.imaging_study r WHERE r.id = p_resource_id;
    WHEN 'Immunization' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.immunization r WHERE r.id = p_resource_id;
    WHEN 'Location' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.location r WHERE r.id = p_resource_id;
    WHEN 'Medication' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication r WHERE r.id = p_resource_id;
    WHEN 'MedicationDispense' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_dispense r WHERE r.id = p_resource_id;
    WHEN 'MedicationRequest' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_request r WHERE r.id = p_resource_id;
    WHEN 'MedicationStatement' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_statement r WHERE r.id = p_resource_id;
    WHEN 'Observation' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.observation r WHERE r.id = p_resource_id;
    WHEN 'Organization' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.organization r WHERE r.id = p_resource_id;
    WHEN 'Patient' THEN
      SELECT true, r.id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.patient r WHERE r.id = p_resource_id;
    WHEN 'Practitioner' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.practitioner r WHERE r.id = p_resource_id;
    WHEN 'PractitionerRole' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.practitioner_role r WHERE r.id = p_resource_id;
    WHEN 'Procedure' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.procedure r WHERE r.id = p_resource_id;
    WHEN 'Provenance' THEN
      SELECT true, NULL, r.target_resource_type, r.target_id INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.provenance r WHERE r.id = p_resource_id;
    WHEN 'RelatedPerson' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.related_person r WHERE r.id = p_resource_id;
    WHEN 'Schedule' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.schedule r WHERE r.id = p_resource_id;
    WHEN 'ServiceRequest' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.service_request r WHERE r.id = p_resource_id;
    WHEN 'Specimen' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.specimen r WHERE r.id = p_resource_id;
  END CASE;
  -- A provenance is restricted when the resource it is about is.
  IF v_next_type IN ('AllergyIntolerance', 'Appointment', 'Composition', 'Condition', 'Consent', 'Coverage', 'DetectedIssue', 'DiagnosticReport', 'DocumentReference', 'Encounter', 'FamilyMemberHistory', 'ImagingStudy', 'Immunization', 'Location', 'Medication', 'MedicationDispense', 'MedicationRequest', 'MedicationStatement', 'Observation', 'Organization', 'Patient', 'Practitioner', 'PractitionerRole', 'Procedure', 'Provenance', 'RelatedPerson', 'Schedule', 'ServiceRequest', 'Specimen') AND v_next_type <> 'Provenance' THEN
  CASE v_next_type
    WHEN 'AllergyIntolerance' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.allergy_intolerance r WHERE r.id = v_next_id;
    WHEN 'Appointment' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.appointment r WHERE r.id = v_next_id;
    WHEN 'Composition' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.composition r WHERE r.id = v_next_id;
    WHEN 'Condition' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.condition r WHERE r.id = v_next_id;
    WHEN 'Consent' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.consent r WHERE r.id = v_next_id;
    WHEN 'Coverage' THEN
      SELECT true, r.beneficiary_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.coverage r WHERE r.id = v_next_id;
    WHEN 'DetectedIssue' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.detected_issue r WHERE r.id = v_next_id;
    WHEN 'DiagnosticReport' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.diagnostic_report r WHERE r.id = v_next_id;
    WHEN 'DocumentReference' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.document_reference r WHERE r.id = v_next_id;
    WHEN 'Encounter' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.encounter r WHERE r.id = v_next_id;
    WHEN 'FamilyMemberHistory' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.family_member_history r WHERE r.id = v_next_id;
    WHEN 'ImagingStudy' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.imaging_study r WHERE r.id = v_next_id;
    WHEN 'Immunization' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.immunization r WHERE r.id = v_next_id;
    WHEN 'Location' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.location r WHERE r.id = v_next_id;
    WHEN 'Medication' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication r WHERE r.id = v_next_id;
    WHEN 'MedicationDispense' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_dispense r WHERE r.id = v_next_id;
    WHEN 'MedicationRequest' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_request r WHERE r.id = v_next_id;
    WHEN 'MedicationStatement' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.medication_statement r WHERE r.id = v_next_id;
    WHEN 'Observation' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.observation r WHERE r.id = v_next_id;
    WHEN 'Organization' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.organization r WHERE r.id = v_next_id;
    WHEN 'Patient' THEN
      SELECT true, r.id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.patient r WHERE r.id = v_next_id;
    WHEN 'Practitioner' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.practitioner r WHERE r.id = v_next_id;
    WHEN 'PractitionerRole' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.practitioner_role r WHERE r.id = v_next_id;
    WHEN 'Procedure' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.procedure r WHERE r.id = v_next_id;
    WHEN 'Provenance' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.provenance r WHERE r.id = v_next_id;
    WHEN 'RelatedPerson' THEN
      SELECT true, r.patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.related_person r WHERE r.id = v_next_id;
    WHEN 'Schedule' THEN
      SELECT true, NULL, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.schedule r WHERE r.id = v_next_id;
    WHEN 'ServiceRequest' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.service_request r WHERE r.id = v_next_id;
    WHEN 'Specimen' THEN
      SELECT true, r.subject_patient_id, NULL, NULL INTO v_found, v_patient, v_next_type, v_next_id
        FROM clinical.specimen r WHERE r.id = v_next_id;
  END CASE;
  END IF;
  IF v_patient IS NOT NULL THEN
    SELECT p.meta_security && ARRAY['R', 'V']::varchar[] INTO v_restricted
      FROM clinical.patient p WHERE p.id = v_patient;
  END IF;
  INSERT INTO audit.audit_event (tenant_id, actor_type, actor_user_id, action, category,
                                 outcome, entity_type, entity_id, patient_id, purpose_of_use,
                                 reason, correlation_id)
  VALUES (v_tenant, CASE WHEN v_user IS NULL THEN 'system' ELSE 'user' END, v_user,
          CASE WHEN v_restricted THEN 'access-denied' ELSE 'read' END,
          CASE WHEN v_restricted THEN 'security' ELSE 'phi-read' END,
          CASE WHEN v_restricted THEN 'denied' ELSE 'failure' END,
          p_resource_type, p_resource_id::text,
          CASE WHEN v_restricted THEN v_patient END, 'TREAT',
          CASE WHEN v_restricted THEN 'restricted' ELSE 'not-found' END,
          left(NULLIF(current_setting('app.correlation_id', true), ''), 64));
END $$;
REVOKE EXECUTE ON FUNCTION audit.record_fhir_lookup_denied(text, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit.record_fhir_lookup_denied(text, uuid) TO shri_fhir_reader;
