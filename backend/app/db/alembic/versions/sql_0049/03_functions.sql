-- Migration 0049 (D138 (1a), the home-facility lock on #731): hand-written, like the other
-- guards. Both pin their search path and name every table with its schema (#463's rule).

-- A patient's home facility, once set, changes only with a move row this transaction wrote,
-- from the old facility to the new one: only admin.move_patient_home_facility() writes those
-- rows, so a direct UPDATE is refused. Setting it where it is still empty (a clinic that had no
-- facility at registration) stays the once-only first value it is at registration.
CREATE FUNCTION public.shri_home_facility_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.ext_home_facility_id IS NOT NULL
     AND NEW.ext_home_facility_id IS DISTINCT FROM OLD.ext_home_facility_id
     AND NOT EXISTS (
       SELECT 1 FROM admin.patient_home_facility_move m
        WHERE m.patient_id = NEW.id AND m.moved_in_txid = pg_catalog.txid_current()
          AND m.from_facility_id = OLD.ext_home_facility_id
          AND m.to_facility_id IS NOT DISTINCT FROM NEW.ext_home_facility_id) THEN
    RAISE EXCEPTION 'patient %: a home facility moves only through '
      'admin.move_patient_home_facility()', NEW.id
      USING ERRCODE = 'P0001', CONSTRAINT = 'patient_home_facility_locked';
  END IF;
  RETURN NEW;
END $$;

-- The one way to move a patient's home facility: in the request's clinic, by its signed-in
-- staff user, to another active facility of that clinic, with a reason (1 to 500 characters,
-- stored trimmed). Records who, from where, to where, when and why, then moves the patient, in
-- the caller's transaction; returns the move's ID. P0002: no such patient in this clinic.
CREATE FUNCTION admin.move_patient_home_facility(p_patient uuid, p_facility uuid, p_reason text)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := NULLIF(pg_catalog.current_setting('app.current_tenant_id', true), '')::uuid;
  v_user uuid := NULLIF(pg_catalog.current_setting('app.current_user_id', true), '')::uuid;
  v_reason text := pg_catalog.btrim(p_reason);
  v_from uuid;
  v_move uuid := pg_catalog.gen_random_uuid();
BEGIN
  IF v_tenant IS NULL THEN
    RAISE EXCEPTION 'patient not found' USING ERRCODE = 'P0002';
  END IF;
  SELECT p.ext_home_facility_id INTO v_from FROM clinical.patient p
   WHERE p.id = p_patient AND p.tenant_id = v_tenant FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'patient not found' USING ERRCODE = 'P0002';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM admin.app_user u WHERE u.id = v_user AND u.tenant_id = v_tenant
                    AND u.is_active) THEN
    RAISE EXCEPTION 'only a staff member of this clinic moves a patient'
      USING ERRCODE = 'P0001', CONSTRAINT = 'home_facility_move_not_staff';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM admin.facility f WHERE f.id = p_facility
                    AND f.tenant_id = v_tenant AND f.is_active) THEN
    RAISE EXCEPTION 'not an active facility of this clinic'
      USING ERRCODE = 'P0001', CONSTRAINT = 'home_facility_move_facility';
  END IF;
  IF v_from IS NOT DISTINCT FROM p_facility THEN
    RAISE EXCEPTION 'the patient is already at that facility'
      USING ERRCODE = 'P0001', CONSTRAINT = 'home_facility_move_same';
  END IF;
  IF v_reason IS NULL OR pg_catalog.length(v_reason) NOT BETWEEN 1 AND 500 THEN
    RAISE EXCEPTION 'a move needs a reason of 1 to 500 characters'
      USING ERRCODE = 'P0001', CONSTRAINT = 'home_facility_move_reason';
  END IF;
  INSERT INTO admin.patient_home_facility_move (id, tenant_id, patient_id, from_facility_id,
                                                to_facility_id, reason, moved_by_user_id,
                                                created_by_user_id, updated_by_user_id)
  VALUES (v_move, v_tenant, p_patient, v_from, p_facility, v_reason, v_user, v_user, v_user);
  UPDATE clinical.patient SET ext_home_facility_id = p_facility, updated_by_user_id = v_user
   WHERE id = p_patient;
  RETURN v_move;
END $$;

REVOKE ALL ON FUNCTION public.shri_home_facility_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION admin.move_patient_home_facility(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION admin.move_patient_home_facility(uuid, uuid, text) TO shri_app;
