-- shri_integration reads only the notes on orders (Thulasi's review of #498), for migration
-- 0036. Hand-written, as 0005's integration_assigned_only is. clinical.annotation holds the
-- notes of ten resource types; the LabOrder needs only the note to the performer, an
-- annotation of a service_request. The table's tenant_isolation policy still limits it to the
-- clinic it works in.
CREATE POLICY integration_order_notes_only ON clinical.annotation AS RESTRICTIVE
  FOR SELECT TO shri_integration USING (service_request_id IS NOT NULL);
