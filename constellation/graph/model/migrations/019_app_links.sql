-- Apps that talk to each other. The thing in the middle (an API, queue, topic, event, table or library) is a node,
-- so producers and consumers meet there without naming each other.
INSERT INTO node_types (name, description) VALUES
 ('interface', 'how applications talk: an HTTP API, queue, topic, event, shared table or library')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_types (name, description, category) VALUES
 ('sends_to', 'src calls, publishes to or writes to an interface', 'interface'),
 ('receives_from', 'src serves, consumes or reads an interface', 'interface')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_type_pairs (edge_type, src_type, dst_type) VALUES
 ('sends_to','application','interface'), ('receives_from','application','interface')
ON CONFLICT DO NOTHING;

ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_kind_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_kind_check
    CHECK (kind IN ('graph_change', 'answer', 'vendor_write', 'loop', 'vendor', 'link'));
