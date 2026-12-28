-- Chats rest in idle between turns; waiting_for_user is gone (questions never block a run).
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_status_check;
UPDATE jobs SET status = 'interrupted' WHERE status = 'waiting_for_user';
ALTER TABLE jobs ADD CONSTRAINT jobs_status_check CHECK (status IN
    ('queued','running','completed','partial','failed','interrupted','idle'));
