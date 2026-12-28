-- The agent may propose adding a catalog connection from chat.
ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_kind_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_kind_check
    CHECK (kind IN ('graph_change', 'answer', 'vendor_write', 'loop', 'vendor'));
