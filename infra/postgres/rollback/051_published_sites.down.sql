-- Rollback of 051_published_sites. NOT discovered by the migration runner (it reads infra/postgres/*.sql only).
-- Run by hand, inside one transaction, only with the owner's approval (CLAUDE.md section 5: backup branch first). It DELETES
-- every published address, its releases and its audit, and frees every name. Roll back the code that reads the tables FIRST:
-- omni_prod/site_publish/store.py fails closed (the site routes answer 503) without them. The snapshot files in object storage
-- are not touched; they are addressed by hash and harmless.
BEGIN;
ALTER TABLE IF EXISTS published_sites DROP CONSTRAINT IF EXISTS published_sites_live_release_fk;
DROP INDEX IF EXISTS site_events_site_time;
DROP TABLE IF EXISTS site_events;
DROP TABLE IF EXISTS site_reserved_names;
DROP INDEX IF EXISTS site_releases_site_time;
DROP TABLE IF EXISTS site_releases;
DROP INDEX IF EXISTS published_sites_account;
DROP INDEX IF EXISTS published_sites_owner_project;
DROP INDEX IF EXISTS published_sites_one_per_project;
DROP INDEX IF EXISTS published_sites_name_unique;
DROP TABLE IF EXISTS published_sites;
DELETE FROM schema_migrations WHERE version = 51;
COMMIT;
