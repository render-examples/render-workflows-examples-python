-- One row per refund credit. The primary key is the idempotency key, which is
-- derived from the business input (account and order), so a retried step attempt
-- or a second flow run for the same order can't add a second credit.
CREATE TABLE IF NOT EXISTS refund_credits (
    idempotency_key   TEXT PRIMARY KEY,
    account_id        TEXT NOT NULL,
    order_id          TEXT NOT NULL,
    amount_cents      INTEGER NOT NULL CHECK (amount_cents > 0),
    customer_message  TEXT NOT NULL,
    -- The flow run that issued the credit. Retries and replays share its ID.
    flow_run_id       TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Upgrade existing tables created by earlier task-based versions of this example.
ALTER TABLE refund_credits ADD COLUMN IF NOT EXISTS flow_run_id TEXT;
