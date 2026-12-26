-- Hand-written. Frozen. An imaging study changes only once after its import: available (or
-- registered) becomes entered-in-error, with its Provenance written by the helper; an
-- entered-in-error study is final. Every other column stays as the import wrote it (shri_app
-- may update only the status and the version columns anyway, migration 0042's grant).
CREATE FUNCTION public.shri_imaging_study_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.status = 'entered-in-error' AND NEW.status IS DISTINCT FROM OLD.status THEN
    RAISE EXCEPTION 'an entered-in-error imaging study is final'
      USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_study_final';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status <> 'entered-in-error' THEN
    RAISE EXCEPTION 'an imaging study only becomes entered-in-error'
      USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_study_status';
  END IF;
  IF (NEW.subject_patient_id, NEW.facility_id, NEW.store_study_instance_uid,
      NEW.original_study_instance_uid, NEW.modalities, NEW.description, NEW.started,
      NEW.number_of_series, NEW.number_of_instances, NEW.diagnostic_report_id,
      NEW.imported_by_user_id, NEW.imported_at, NEW.mismatch_reason, NEW.attribution)
     IS DISTINCT FROM
     (OLD.subject_patient_id, OLD.facility_id, OLD.store_study_instance_uid,
      OLD.original_study_instance_uid, OLD.modalities, OLD.description, OLD.started,
      OLD.number_of_series, OLD.number_of_instances, OLD.diagnostic_report_id,
      OLD.imported_by_user_id, OLD.imported_at, OLD.mismatch_reason, OLD.attribution) THEN
    RAISE EXCEPTION 'an imaging study is not changed after its import'
      USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_study_fixed';
  END IF;
  RETURN NEW;
END $$;
