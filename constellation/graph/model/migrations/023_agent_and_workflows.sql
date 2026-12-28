-- harness/ became agent/ (running a model) and integrations/ (outside tools), where vendors and connectors now
-- live. Stored vendors name both, as a bundle's source folder and as the module a local server runs.
-- Safe to run again.
UPDATE vendors SET
    source = regexp_replace(source, '/constellation/harness/connectors/', '/constellation/integrations/connectors/'),
    servers = replace(servers::text, '"constellation.harness.vendors.local_server"',
                      '"constellation.integrations.vendors.local_server"')::jsonb,
    updated_at = now()
WHERE source ~ '/constellation/harness/connectors/'
   OR servers::text LIKE '%"constellation.harness.vendors.local_server"%';
