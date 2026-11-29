-- 052: the build queue of a Preview, in a table (warehouse 82; the owner 2026-11-29, "מאשר לפי ההמלצות שלך").
-- A Preview has no Redis (OMNI_REDIS_URL is Production-only). Its builds now wait in this table, inside the preview's own
-- database branch, and a worker (omni_prod/preview_queue_worker.py) claims them with FOR UPDATE SKIP LOCKED and a lease.
-- One row per build (PRIMARY KEY build_id: a second enqueue is a no-op). A claim expires, so a worker that dies hands the
-- row to the next one; `attempts` bounds the retries. Production never writes it: the API enqueues here only on
-- VERCEL_ENV=preview with OMNI_PREVIEW_TABLE_QUEUE=on and no Redis.
-- A migration: runs with the owner's approval (CLAUDE.md section 5). Rollback: infra/postgres/rollback/052_preview_build_queue.down.sql.
CREATE TABLE IF NOT EXISTS preview_build_queue (
    build_id         TEXT        PRIMARY KEY REFERENCES build_requests (build_id),
    enqueued_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_by       TEXT,
    claim_expires_at TIMESTAMPTZ,
    attempts         INTEGER     NOT NULL DEFAULT 0,
    finished_at      TIMESTAMPTZ,
    CONSTRAINT preview_build_queue_claim_pair CHECK ((claimed_by IS NULL) = (claim_expires_at IS NULL)),
    CONSTRAINT preview_build_queue_attempts CHECK (attempts >= 0)
);
CREATE INDEX IF NOT EXISTS preview_build_queue_open ON preview_build_queue (enqueued_at) WHERE finished_at IS NULL;
