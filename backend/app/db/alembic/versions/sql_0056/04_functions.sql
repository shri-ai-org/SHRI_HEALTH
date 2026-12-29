-- Hand-written. Frozen. A therapy plan (D142, #827): its patient, visit, intent and creation
-- never change; its title, dates, note and author change only while it is a draft; its
-- status moves only by the contract's actions:
--   draft     -> active, revoked, entered-in-error
--   active    -> on-hold, completed, revoked, entered-in-error
--   on-hold   -> active, completed, revoked, entered-in-error
--   completed, revoked -> entered-in-error
--   entered-in-error is final.
-- Its labels (meta_security) and the version columns may change at any time.
CREATE FUNCTION public.shri_care_plan_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (NEW.subject_patient_id, NEW.encounter_id, NEW.intent, NEW.created)
     IS DISTINCT FROM (OLD.subject_patient_id, OLD.encounter_id, OLD.intent, OLD.created) THEN
    RAISE EXCEPTION 'a therapy plan keeps its patient, visit and creation'
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_fixed';
  END IF;
  IF OLD.status <> 'draft'
     AND (NEW.title, NEW.description, NEW.period_start, NEW.period_end,
          NEW.author_practitioner_id)
     IS DISTINCT FROM (OLD.title, OLD.description, OLD.period_start, OLD.period_end,
                       OLD.author_practitioner_id) THEN
    RAISE EXCEPTION 'only a draft therapy plan is edited'
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_draft_only';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
       (OLD.status = 'draft' AND NEW.status IN ('active', 'revoked', 'entered-in-error'))
       OR (OLD.status = 'active'
           AND NEW.status IN ('on-hold', 'completed', 'revoked', 'entered-in-error'))
       OR (OLD.status = 'on-hold'
           AND NEW.status IN ('active', 'completed', 'revoked', 'entered-in-error'))
       OR (OLD.status IN ('completed', 'revoked') AND NEW.status = 'entered-in-error')) THEN
    RAISE EXCEPTION 'a therapy plan cannot go from % to %', OLD.status, NEW.status
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_status';
  END IF;
  RETURN NEW;
END $$;

-- Hand-written. Frozen. A therapy plan's activities are written, changed and removed only
-- while the plan is a draft (an edit replaces the whole list, #827), never move to another
-- plan, and a linked prescription is the plan's patient's (D142). Whether it is also the
-- plan's visit's is the medications service's rule.
CREATE FUNCTION public.shri_care_plan_activity_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_plan uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.care_plan_id ELSE NEW.care_plan_id END;
  v_status text;
  v_patient uuid;
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.care_plan_id IS DISTINCT FROM OLD.care_plan_id THEN
    RAISE EXCEPTION 'an activity stays with its therapy plan'
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_activity_fixed';
  END IF;
  SELECT p.status, p.subject_patient_id INTO v_status, v_patient
    FROM clinical.care_plan p WHERE p.id = v_plan;
  IF v_status IS DISTINCT FROM 'draft' THEN
    RAISE EXCEPTION 'only a draft therapy plan''s activities change'
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_activity_draft_only';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.medication_request_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM clinical.medication_request m
        WHERE m.id = NEW.medication_request_id AND m.subject_patient_id = v_patient) THEN
    RAISE EXCEPTION 'a therapy plan links only its own patient''s prescription'
      USING ERRCODE = 'P0001', CONSTRAINT = 'care_plan_activity_same_patient';
  END IF;
  RETURN NEW;
END $$;
