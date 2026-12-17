-- T120: chat. A chat is a job with kind='chat'; it rests in the new non-terminal status 'idle' between turns.
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_status_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_status_check CHECK (status IN
    ('queued','running','waiting_for_user','completed','partial','failed','interrupted','idle'));
