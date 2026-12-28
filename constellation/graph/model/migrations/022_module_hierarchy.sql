-- The package is grouped by owner: connectors/ and vendors/ moved under harness/. Stored vendors name both,
-- as a bundle's source folder and as the module a local server runs. Safe to run again.
UPDATE vendors SET
    source = regexp_replace(source, '/constellation/connectors/', '/constellation/harness/connectors/'),
    servers = replace(servers::text, '"constellation.vendors.local_server"',
                      '"constellation.harness.vendors.local_server"')::jsonb,
    updated_at = now()
WHERE source ~ '/constellation/connectors/' OR servers::text LIKE '%"constellation.vendors.local_server"%';
