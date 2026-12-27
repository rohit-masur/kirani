-- Slice 1: the two allowed users, and the jobs the Pi submits and checks back on.

CREATE TABLE users (
    id          bigserial PRIMARY KEY,
    telegram_id bigint NOT NULL UNIQUE,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE jobs (
    id                  bigserial PRIMARY KEY,
    user_id             bigint NOT NULL REFERENCES users (id),
    telegram_message_id bigint NOT NULL,
    kind                text NOT NULL,
    status              text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'running', 'done', 'failed')),
    attempts            integer NOT NULL DEFAULT 0,
    input               jsonb NOT NULL,
    result              jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    -- A resent message (e.g. from the Pi's backlog) must not create a second job.
    UNIQUE (user_id, telegram_message_id)
);

-- The worker looks for pending jobs, oldest first.
CREATE INDEX jobs_pending_idx ON jobs (created_at) WHERE status = 'pending';
