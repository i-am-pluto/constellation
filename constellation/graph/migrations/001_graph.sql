-- T10: graph tables, edge-type registry (data), code_facts, graph_events.
-- Edge-type rows are seeded here and must stay in sync with EDGE_TYPE_REGISTRY (tests/graph/test_registry_sync.py).

CREATE TABLE IF NOT EXISTS nodes (
    id               TEXT PRIMARY KEY,
    type             TEXT        NOT NULL CHECK (type IN
        ('application','repository','deployment','connector','party','task','document')),
    name             TEXT        NOT NULL,
    props            JSONB       NOT NULL DEFAULT '{}'::jsonb,
    confidence       DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    source           TEXT        NOT NULL,
    last_verified_at TIMESTAMPTZ NOT NULL,
    locked           BOOLEAN     NOT NULL DEFAULT FALSE,
    tombstoned       BOOLEAN     NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes (type);
CREATE INDEX IF NOT EXISTS idx_nodes_confidence ON nodes (confidence);

CREATE TABLE IF NOT EXISTS edge_types (
    name        TEXT PRIMARY KEY,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS edge_type_pairs (
    edge_type TEXT NOT NULL REFERENCES edge_types (name),
    src_type  TEXT NOT NULL,
    dst_type  TEXT NOT NULL,
    PRIMARY KEY (edge_type, src_type, dst_type)
);

CREATE TABLE IF NOT EXISTS edges (
    id               TEXT PRIMARY KEY,
    type             TEXT        NOT NULL REFERENCES edge_types (name),
    src              TEXT        NOT NULL REFERENCES nodes (id),
    dst              TEXT        NOT NULL REFERENCES nodes (id),
    props            JSONB       NOT NULL DEFAULT '{}'::jsonb,
    confidence       DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    source           TEXT        NOT NULL,
    last_verified_at TIMESTAMPTZ NOT NULL,
    locked           BOOLEAN     NOT NULL DEFAULT FALSE,
    tombstoned       BOOLEAN     NOT NULL DEFAULT FALSE,
    CONSTRAINT edges_src_dst_type_key UNIQUE (src, dst, type)
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges (src);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges (dst);
CREATE INDEX IF NOT EXISTS idx_edges_type ON edges (type);

CREATE TABLE IF NOT EXISTS code_facts (
    repo_id          TEXT        NOT NULL REFERENCES nodes (id),
    kind             TEXT        NOT NULL,
    key              TEXT        NOT NULL,
    path             TEXT,
    props            JSONB       NOT NULL DEFAULT '{}'::jsonb,
    confidence       DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    source           TEXT        NOT NULL,
    last_verified_at TIMESTAMPTZ NOT NULL,
    locked           BOOLEAN     NOT NULL DEFAULT FALSE,
    tombstoned       BOOLEAN     NOT NULL DEFAULT FALSE,
    PRIMARY KEY (repo_id, kind, key)
);
CREATE INDEX IF NOT EXISTS idx_code_facts_repo_kind ON code_facts (repo_id, kind);

CREATE TABLE IF NOT EXISTS graph_events (
    seq         BIGSERIAL PRIMARY KEY,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor       TEXT        NOT NULL,
    action      TEXT        NOT NULL CHECK (action IN
        ('create','update','tombstone','restore','lock','reject')),
    target_kind TEXT        NOT NULL CHECK (target_kind IN ('node','edge','code_fact')),
    target_id   TEXT        NOT NULL,
    before      JSONB,
    after       JSONB
);
CREATE INDEX IF NOT EXISTS idx_graph_events_target ON graph_events (target_id);
CREATE INDEX IF NOT EXISTS idx_graph_events_at ON graph_events (at);

INSERT INTO edge_types (name, description) VALUES
 ('depends_on',    'src needs dst to function (cross-service)'),
 ('called_by',     'src is called by dst'),
 ('deployed_as',   'application runs as deployment'),
 ('contains',      'repository contains application/document (monorepo)'),
 ('logs_in',       'logs are searchable in logs_search connector; scope on edge props'),
 ('alerts_to',     'alerts for src come from alerting connector; routing key on edge props'),
 ('owned_by',      'ownership'),
 ('tracked_in',    'work is tracked in task_tracking connector'),
 ('costs_in',      'cost data lives in cost_observability connector'),
 ('hosted_in',     'repo hosted in source_control connector / deployment hosted in cluster connector'),
 ('documented_in', 'documentation location'),
 ('routes_to',     'alerting connector routes into communication connector'),
 ('notifies_via',  'notifications go through communication connector'),
 ('observed_in',   'runtime state observable in kubernetes_observability connector')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_type_pairs (edge_type, src_type, dst_type) VALUES
 ('depends_on','application','application'), ('depends_on','repository','repository'), ('depends_on','deployment','deployment'),
 ('called_by','application','application'),
 ('deployed_as','application','deployment'),
 ('contains','repository','application'), ('contains','repository','document'),
 ('logs_in','application','connector'), ('logs_in','deployment','connector'),
 ('alerts_to','application','connector'), ('alerts_to','deployment','connector'),
 ('owned_by','application','party'), ('owned_by','repository','party'), ('owned_by','deployment','party'), ('owned_by','document','party'),
 ('tracked_in','application','connector'), ('tracked_in','repository','connector'), ('tracked_in','task','connector'),
 ('costs_in','application','connector'), ('costs_in','deployment','connector'),
 ('hosted_in','repository','connector'), ('hosted_in','deployment','connector'),
 ('documented_in','application','document'), ('documented_in','repository','document'), ('documented_in','application','connector'),
 ('routes_to','connector','connector'),
 ('notifies_via','application','connector'), ('notifies_via','party','connector'),
 ('observed_in','application','connector'), ('observed_in','deployment','connector')
ON CONFLICT DO NOTHING;
