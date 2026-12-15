-- Migration 0044 (D133, #647 W7): the stroke CT analysis's rules. Hand-written, like the other
-- guards.

-- An analysis moves forward only: queued to running, succeeded or failed; running to succeeded
-- or failed. A finished one keeps its result; only its acknowledgement is recorded, once, on a
-- result (the CHECKs keep it to a succeeded one).
CREATE FUNCTION public.shri_imaging_analysis_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.status IN ('succeeded', 'failed') THEN
    IF OLD.acknowledged_at IS NOT NULL
       OR (NEW.status, NEW.precomputed, NEW.completed_at, NEW.model_name, NEW.model_version,
           NEW.model_license, NEW.runtime_seconds, NEW.bleed_volume_ml, NEW.core_volume_ml,
           NEW.at_risk_volume_ml, NEW.overlay_series_uid, NEW.failure_reason)
          IS DISTINCT FROM
          (OLD.status, OLD.precomputed, OLD.completed_at, OLD.model_name, OLD.model_version,
           OLD.model_license, OLD.runtime_seconds, OLD.bleed_volume_ml, OLD.core_volume_ml,
           OLD.at_risk_volume_ml, OLD.overlay_series_uid, OLD.failure_reason) THEN
      RAISE EXCEPTION 'imaging analysis %: it % and keeps its result', OLD.id, OLD.status
        USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_analysis_final';
    END IF;
  ELSIF OLD.status = 'running' AND NEW.status = 'queued' THEN
    RAISE EXCEPTION 'imaging analysis %: a running job does not go back to the queue', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'imaging_analysis_forward_only';
  END IF;
  RETURN NEW;
END $$;
