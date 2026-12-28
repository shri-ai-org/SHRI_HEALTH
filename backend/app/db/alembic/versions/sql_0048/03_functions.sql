-- Migration 0048 (D134, #635 W1): the video visit's rule. Hand-written, like the other guards.

-- A video visit moves forward only: waiting to in-progress (the patient joined) or ended (no
-- one joined), in-progress to ended. The patient's join time is recorded once, and an ended
-- visit never changes again. Which visit, room, start and starter never change
-- (shri_fixed_columns).
CREATE FUNCTION public.shri_video_visit_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.status = 'ended' THEN
    RAISE EXCEPTION 'video visit %: it ended and never changes', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'video_visit_final';
  END IF;
  IF OLD.status = 'in-progress' AND NEW.status = 'waiting' THEN
    RAISE EXCEPTION 'video visit %: an ongoing call does not go back to waiting', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'video_visit_forward_only';
  END IF;
  IF OLD.patient_joined_at IS NOT NULL
     AND NEW.patient_joined_at IS DISTINCT FROM OLD.patient_joined_at THEN
    RAISE EXCEPTION 'video visit %: the patient''s join is recorded once', OLD.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'video_visit_joined_once';
  END IF;
  RETURN NEW;
END $$;
