-- An agent run transcript can record a harness error event (for example the run failed), so "error" is a role.
ALTER TABLE run_transcripts DROP CONSTRAINT IF EXISTS run_transcripts_role_check;
ALTER TABLE run_transcripts ADD CONSTRAINT run_transcripts_role_check
    CHECK (role IN ('system','user','assistant','tool_use','tool_result','result','error'));
