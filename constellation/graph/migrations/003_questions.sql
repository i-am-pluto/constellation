-- T42: generated questions and the answers given to them.
CREATE TABLE IF NOT EXISTS questions (
    id          TEXT        PRIMARY KEY,
    group_key   TEXT        NOT NULL,
    subject_id  TEXT        NOT NULL,
    text        TEXT        NOT NULL,
    proposed    JSONB       NOT NULL DEFAULT '{}'::jsonb,
    confidence  DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (confidence >= 0 AND confidence <= 1),
    status      TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'dismissed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS questions_group_idx ON questions (group_key, status);

CREATE TABLE IF NOT EXISTS answers (
    id          BIGSERIAL   PRIMARY KEY,
    question_id TEXT        NOT NULL REFERENCES questions (id) ON DELETE CASCADE,
    action      TEXT        NOT NULL CHECK (action IN ('accept', 'reject', 'edit')),
    value       JSONB,
    answered_by TEXT        NOT NULL,
    answered_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS answers_question_idx ON answers (question_id);
