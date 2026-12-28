-- Node and edge types become data, so a deployment can add its own types without a code change.
-- Edge types also say which vendor category they lead to (documented_in leads to a docs tool, and so on),
-- and an edge can carry `connection_info`: a short note telling the agent how this application uses that tool.
-- Search gets trigram indexes so it no longer scans every node.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS node_types (
    name        TEXT PRIMARY KEY CHECK (name ~ '^[a-z][a-z0-9_]*$'),
    description TEXT NOT NULL DEFAULT ''
);

INSERT INTO node_types (name, description) VALUES
 ('application', 'a service, website or job that you run'),
 ('repository',  'a source code repository'),
 ('deployment',  'a running instance of an application (a container, a Kubernetes workload, ...)'),
 ('connector',   'one account of an outside tool (a vendor), such as a Notion workspace'),
 ('party',       'a person or a team (props.kind says which)'),
 ('task',        'a piece of work on the board'),
 ('document',    'a document, or a fuzzy fact written down as text')
ON CONFLICT (name) DO NOTHING;

ALTER TABLE nodes DROP CONSTRAINT IF EXISTS nodes_type_check;
ALTER TABLE nodes ADD CONSTRAINT nodes_type_fkey FOREIGN KEY (type) REFERENCES node_types (name);

ALTER TABLE edge_types ADD COLUMN IF NOT EXISTS category TEXT;
UPDATE edge_types SET category = c.category FROM (VALUES
 ('documented_in', 'docs'), ('notifies_via', 'comms'), ('logs_in', 'logs'), ('alerts_to', 'alerts'),
 ('tracked_in', 'tracking'), ('costs_in', 'cost'), ('hosted_in', 'source'), ('observed_in', 'runtime')
) AS c (name, category) WHERE edge_types.name = c.name;

ALTER TABLE edges ADD COLUMN IF NOT EXISTS connection_info TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_nodes_name_trgm ON nodes USING gin (lower(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_nodes_id_trgm ON nodes USING gin (lower(id) gin_trgm_ops);
