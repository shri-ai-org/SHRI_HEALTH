-- shri_integration reads what the LabOrder needs (Thulasi on #85), for migration 0036. As
-- generated (sql/90_rls_grants.sql, gen_db_rules INTEGRATION_READ_TABLES). Frozen.
-- Each table's tenant_isolation policy (no TO clause) keeps it to the clinic it works in.
GRANT SELECT ON clinical.annotation TO shri_integration;
GRANT SELECT ON admin.compendium_test TO shri_integration;
GRANT SELECT ON admin.lab_provider TO shri_integration;
