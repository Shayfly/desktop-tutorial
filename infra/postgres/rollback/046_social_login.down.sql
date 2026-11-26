-- Rollback of 046_social_login. NOT discovered by the migration runner (it reads infra/postgres/*.sql only).
-- Run by hand, inside one transaction, only with the owner's approval and a Neon backup branch first (CLAUDE.md
-- section 5): it DELETES every linked sign-in (Google, Apple, Microsoft, Facebook), every sign-in in flight and every
-- pending link. Touches nothing outside the three tables 046 creates. Accounts made by a provider stay (they are
-- creator_accounts rows), but an account that has no password then has no way to sign in until its password is reset.
BEGIN;
DROP INDEX IF EXISTS idx_creator_oauth_pending_links_expires;
DROP INDEX IF EXISTS idx_creator_oauth_states_expires;
DROP INDEX IF EXISTS idx_creator_oauth_states_client;
DROP TABLE IF EXISTS creator_oauth_pending_links;
DROP TABLE IF EXISTS creator_oauth_states;
DROP TABLE IF EXISTS creator_oauth_identities;
DELETE FROM schema_migrations WHERE version = 46;
COMMIT;
