-- Back to 0029 (migration 0034's downgrade). The platform rules go with their table: this
-- migration made them and an upgrade makes them again. A clinic's own rule (tenant_id set) would
-- be a clinic's data, so the downgrade refuses rather than drop it. Every clinic's rows count, so
-- the owner looks without forced row security, inside this transaction only.
ALTER TABLE admin.care_gap_rule NO FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM admin.care_gap_rule WHERE tenant_id IS NOT NULL) THEN
    RAISE EXCEPTION 'a clinic has its own care-gap rules; 0034 cannot be downgraded';
  END IF;
END $$;
DROP FUNCTION admin.care_gaps(uuid, date);
DROP TABLE admin.care_gap_rule;
