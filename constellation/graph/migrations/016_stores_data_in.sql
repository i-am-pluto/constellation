-- Applications and deployments keep their data in a database connector (for example one shared Postgres server).
INSERT INTO edge_types (name, description, category) VALUES
 ('stores_data_in', 'src keeps its data in a database connector', 'database')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_type_pairs (edge_type, src_type, dst_type) VALUES
 ('stores_data_in','application','connector'), ('stores_data_in','deployment','connector')
ON CONFLICT DO NOTHING;
