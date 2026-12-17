-- Board tasks link to the applications/repositories they concern (T80).
INSERT INTO edge_types (name, description) VALUES
 ('concerns', 'task concerns an application or repository')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_type_pairs (edge_type, src_type, dst_type) VALUES
 ('concerns','task','application'), ('concerns','task','repository')
ON CONFLICT DO NOTHING;
