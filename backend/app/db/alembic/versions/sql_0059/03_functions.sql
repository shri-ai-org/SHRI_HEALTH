-- Hand-written. Frozen. A cover sheet files one scan, once (#635 W11): its time and its
-- document are set together (ck_cover_sheet_used_with_document), before it expires
-- (ck_cover_sheet_used_before_expiry), and never change again. What it was made for never
-- changes (trg_cover_sheet_fixed).
CREATE FUNCTION public.shri_cover_sheet_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.used_at IS NOT NULL
     AND (NEW.used_at, NEW.document_reference_id)
         IS DISTINCT FROM (OLD.used_at, OLD.document_reference_id) THEN
    RAISE EXCEPTION 'a cover sheet files one scan'
      USING ERRCODE = 'P0001', CONSTRAINT = 'cover_sheet_used';
  END IF;
  RETURN NEW;
END $$;
