-- Downgrade of migration 0035: shri_integration has only what 0004, 0005, 0015 and 0018 gave it
-- (nothing on these three tables).
REVOKE ALL ON clinical.annotation FROM shri_integration;
REVOKE ALL ON admin.compendium_test, admin.lab_provider FROM shri_integration;
