-- Rollback of 052_preview_build_queue. NOT discovered by the migration runner (it reads infra/postgres/*.sql only).
-- Run by hand, inside one transaction, only with the owner's approval (CLAUDE.md section 5: backup branch first).
-- It deletes the Preview build queue rows (builds that never started on a Preview). Stop the preview queue worker FIRST;
-- the API enqueues here only with OMNI_PREVIEW_TABLE_QUEUE=on, so unset that flag before the rollback.
BEGIN;
DROP INDEX IF EXISTS preview_build_queue_open;
DROP TABLE IF EXISTS preview_build_queue;
DELETE FROM schema_migrations WHERE version = 52;
COMMIT;
