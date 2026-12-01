-- Downgrade of migration 0035: shri_integration has only what 0004, 0005, 0015 and 0018 gave it
-- (nothing on these three tables), and the policy goes with the grant.
DROP POLICY integration_order_notes_only ON clinical.annotation;
REVOKE ALL ON clinical.annotation FROM shri_integration;
REVOKE ALL ON admin.compendium_test, admin.lab_provider FROM shri_integration;
