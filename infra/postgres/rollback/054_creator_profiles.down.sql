-- Rollback of 054_creator_profiles. NOT discovered by the migration runner (it reads infra/postgres/*.sql only).
-- Run by hand, inside one transaction, only with the owner's approval (CLAUDE.md section 5: backup branch first).
-- It deletes every customer's name, preferred language and business name (the profile rows); the accounts are untouched.
-- Deploy code that does not read creator_profiles FIRST: the API reads and writes this table from the same release.
BEGIN;
DROP TABLE IF EXISTS creator_profiles;
DELETE FROM schema_migrations WHERE version = 54;
COMMIT;
