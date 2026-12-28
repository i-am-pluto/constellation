-- Connectors are grouped by category and subtype: vendors record their subtype, the bundles that shipped in
-- vendors/library/ moved to connectors/<category>/<subtype>/, and there is one category vocabulary.
-- Safe to run again: every statement only matches rows still in the old form.
ALTER TABLE vendors ADD COLUMN IF NOT EXISTS subtype TEXT;

-- Local bundles: point the stored source at the new folder (updates fetch it again), and forget the plugin
-- skills they no longer ship.
UPDATE vendors SET
    subtype = b.subtype,
    source = regexp_replace(vendors.source, '/vendors/library/' || b.subtype || '/*$',
                            '/connectors/' || b.category || '/' || b.subtype),
    skills = '[]'::jsonb,
    updated_at = now()
FROM (VALUES
    ('markdown-docs', 'docs'), ('webhook', 'comms'), ('opensearch', 'logs'), ('docker-logs', 'logs'),
    ('gitlab', 'source'), ('kubernetes', 'runtime'), ('context-repo', 'directory')
) AS b (subtype, category)
WHERE vendors.kind = 'plugin' AND vendors.source ~ ('/constellation/vendors/library/' || b.subtype || '/*$');

UPDATE vendors SET subtype = c.subtype
FROM (VALUES
    ('notion', 'https://github.com/makenotion/claude-code-notion-plugin.git'),
    ('slack', 'https://github.com/slackapi/slack-mcp-plugin.git'),
    ('atlassian', 'https://github.com/atlassian/atlassian-mcp-server.git'),
    ('sentry', 'https://github.com/getsentry/plugin-claude.git'),
    ('pagerduty', 'https://github.com/PagerDuty/claude-code-plugins.git'),
    ('datadog', 'https://github.com/datadog-labs/claude-code-plugin.git')
) AS c (subtype, source)
WHERE vendors.kind = 'plugin' AND vendors.source = c.source AND vendors.subtype IS NULL;

UPDATE nodes SET props = jsonb_set(props, '{category}', to_jsonb(c.name))
FROM (VALUES
    ('logs_search', 'logs'), ('communication', 'comms'), ('alerting', 'alerts'), ('task_tracking', 'tracking'),
    ('cost_observability', 'cost'), ('kubernetes_observability', 'runtime'), ('knowledge_docs', 'docs'),
    ('source_control', 'source')
) AS c (was, name)
WHERE nodes.props->>'category' = c.was;

UPDATE nodes SET props = jsonb_set(props, '{category_hint}', to_jsonb(c.name))
FROM (VALUES
    ('logs_search', 'logs'), ('communication', 'comms'), ('alerting', 'alerts'), ('task_tracking', 'tracking'),
    ('cost_observability', 'cost'), ('kubernetes_observability', 'runtime'), ('knowledge_docs', 'docs'),
    ('source_control', 'source')
) AS c (was, name)
WHERE nodes.props->>'category_hint' = c.was;

UPDATE edge_types SET description = c.description
FROM (VALUES
    ('logs_in', 'logs are searchable in logs connector; scope on edge props'),
    ('alerts_to', 'alerts for src come from alerts connector; routing key on edge props'),
    ('tracked_in', 'work is tracked in tracking connector'),
    ('costs_in', 'cost data lives in cost connector'),
    ('hosted_in', 'repo hosted in source connector / deployment hosted in cluster connector'),
    ('routes_to', 'alerts connector routes into comms connector'),
    ('notifies_via', 'notifications go through comms connector'),
    ('observed_in', 'runtime state observable in runtime connector')
) AS c (name, description)
WHERE edge_types.name = c.name;
