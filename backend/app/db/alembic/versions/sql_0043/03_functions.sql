-- Migration 0043 (D135, #640 W2): the order batch's rules. Hand-written, like the other guards.

-- A batch moves once, from draft to signed or to entered-in-error, and then never changes.
CREATE FUNCTION public.shri_order_batch_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.status <> 'draft' THEN
    RAISE EXCEPTION 'order batch %: it was % and no longer changes', OLD.id, OLD.status
      USING ERRCODE = 'P0001', CONSTRAINT = 'order_batch_final';
  END IF;
  RETURN NEW;
END $$;

-- An order joins a batch only while the batch is a draft, and only an order of the batch's
-- patient and visit, made from an item of the batch's own set. Runs as the caller (shri_app),
-- under its row security.
CREATE FUNCTION public.shri_order_batch_order_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  b record;
BEGIN
  SELECT status, patient_id, encounter_id, order_set_id INTO b
    FROM admin.order_batch WHERE id = NEW.order_batch_id;
  IF b.status IS DISTINCT FROM 'draft' THEN
    RAISE EXCEPTION 'order batch %: orders join a draft batch only', NEW.order_batch_id
      USING ERRCODE = 'P0001', CONSTRAINT = 'order_batch_not_draft';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM clinical.service_request sr WHERE sr.id = NEW.service_request_id
                   AND sr.subject_patient_id = b.patient_id
                   AND sr.encounter_id = b.encounter_id) THEN
    RAISE EXCEPTION 'order %: not an order of the batch''s patient and visit',
      NEW.service_request_id USING ERRCODE = 'P0001', CONSTRAINT = 'order_batch_same_visit';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM admin.order_set_item i WHERE i.id = NEW.order_set_item_id
                   AND i.order_set_id = b.order_set_id) THEN
    RAISE EXCEPTION 'order set item %: not an item of the batch''s set', NEW.order_set_item_id
      USING ERRCODE = 'P0001', CONSTRAINT = 'order_batch_same_set';
  END IF;
  RETURN NEW;
END $$;
