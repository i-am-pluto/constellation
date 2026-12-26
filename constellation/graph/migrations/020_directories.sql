-- Context directories: a repository describing many applications. `listed_in` links the ones it is meant for.
INSERT INTO edge_types (name, description, category) VALUES
 ('listed_in', 'src is described in a context directory', 'directory')
ON CONFLICT (name) DO NOTHING;

INSERT INTO edge_type_pairs (edge_type, src_type, dst_type) VALUES ('listed_in','application','connector')
ON CONFLICT DO NOTHING;

ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_kind_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_kind_check
    CHECK (kind IN ('graph_change', 'answer', 'vendor_write', 'loop', 'vendor', 'link', 'directory'));
