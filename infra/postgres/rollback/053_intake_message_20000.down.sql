-- Rollback of 053_intake_message_20000. NOT discovered by the migration runner (it reads infra/postgres/*.sql only).
-- Run by hand, inside one transaction, only with the owner's approval (CLAUDE.md section 5: backup branch first).
-- It restores CHECK (length(content) <= 8000). It deletes and shortens NOTHING: if a stored message is already longer than
-- 8,000 characters the ADD fails, the transaction rolls back and the constraint stays at 20,000. Count them first:
--   SELECT count(*) FROM intake_messages WHERE length(content) > 8000;
-- Set store.DB_CONTENT_MAX back to 8000 (the code refuses a longer message in words) BEFORE this rollback.
BEGIN;
ALTER TABLE intake_messages DROP CONSTRAINT IF EXISTS intake_messages_content_check;
ALTER TABLE intake_messages ADD CONSTRAINT intake_messages_content_check CHECK (length(content) <= 8000);
DELETE FROM schema_migrations WHERE version = 53;
COMMIT;
