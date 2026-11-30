-- 053: an intake message may be 20,000 characters (the owner, 2026-11-29, "יש אישור"; PR 614).
-- The conversation takes a customer's whole message up to 20,000 characters (interpreter.MAX_MESSAGE_CHARS, the owner's
-- "אני צריך מודל שיודע לקחת גם מפרט גדול"), but intake_messages.content carried CHECK (length(content) <= 8000) from 036,
-- so the PostgreSQL store refused a longer brief in words (store.DB_CONTENT_MAX). This replaces that CHECK with 20000.
-- The constraint is the unnamed column CHECK of 036; PostgreSQL named it intake_messages_content_check (a table CHECK on one
-- column is named <table>_<column>_check). Dropped and recreated under the same name, in this one transaction.
-- It only WIDENS: every row that satisfied <= 8000 satisfies <= 20000, so no row is read for its content, changed or deleted.
-- Idempotent: DROP ... IF EXISTS, then ADD; a second run drops and re-adds the same constraint.
-- A migration: runs only with the owner's explicit approval, given on the PR before merge (CLAUDE.md section 5) -- and it
-- must be applied in production before the release that raises store.DB_CONTENT_MAX takes effect.
-- Rollback: infra/postgres/rollback/053_intake_message_20000.down.sql (by hand, owner's approval).
ALTER TABLE intake_messages DROP CONSTRAINT IF EXISTS intake_messages_content_check;
ALTER TABLE intake_messages ADD CONSTRAINT intake_messages_content_check CHECK (length(content) <= 20000);
