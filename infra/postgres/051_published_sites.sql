-- 051: published sites (warehouse item 131, "publish to a real address"; spec docs/spec/publish-to-a-real-address.md, section 5).
-- Four tables: the address a customer holds (published_sites), one immutable row per publish attempt that produced a snapshot
-- (site_releases), an append-only audit (site_events), and the names nobody may take (site_reserved_names: global data, read
-- from the database and never from a branch, CLAUDE.md section 4). The page itself is not stored here: the snapshot's files
-- are in object storage under their own hash and the manifest lists them. No amount lives here.
-- A migration: runs with the owner's approval only (CLAUDE.md section 5: backup branch, dry count, one transaction, separate
-- verification). It is additive (four new tables) and nothing reads it before the code that ships with it; the release that
-- carries omni_prod/site_publish/store.py needs it applied first (the site routes answer 503 without it, fail closed).
-- Rollback: infra/postgres/rollback/051_published_sites.down.sql.
CREATE TABLE IF NOT EXISTS published_sites (
    id                TEXT        PRIMARY KEY,
    project_id        TEXT        NOT NULL,
    -- The customer's own project id (creator_projects.id, 'prj_...'); project_id above is the workspace's internal key
    -- ('tenant_...', a hash that cannot be joined). LIFECYCLE RULE instead of a foreign key (spec 5.1, review 2026-11-28):
    -- a project is SOFT-deleted (the row stays), so a foreign key would not see the deletion, and a hard purge must not be
    -- blocked by a public page. Instead (1) deleting a project or marking an account for deletion takes its site offline in
    -- the SAME transaction (omni_prod/site_publish/takedown.py, called by the lifecycle code), and (2) the public app serves a
    -- site only while a creator_projects row with this id exists with deleted_at NULL and its account is ACTIVE, PENDING_VERIFICATION or SUSPENDED
    -- (store.site_for_serving): a missing row, or an unknown status, is not served. Neither alone is the guard.
    owner_project_id  TEXT        NOT NULL,
    account_id        TEXT        NOT NULL,
    name              TEXT        NOT NULL,
    state             TEXT        NOT NULL,
    live_release_id   TEXT,
    tier              TEXT        NOT NULL DEFAULT 'content',
    suspended_reason  TEXT,
    suspended_by      TEXT,
    suspended_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT published_sites_id CHECK (id ~ '^site_[0-9a-f]{24}$'),
    CONSTRAINT published_sites_name CHECK (name ~ '^[a-z][a-z0-9-]*[a-z0-9]$' AND char_length(name) BETWEEN 3 AND 40
                                           AND name NOT LIKE '%--%'),
    CONSTRAINT published_sites_state CHECK (state IN ('draft', 'published', 'unpublished', 'failed', 'suspended')),
    CONSTRAINT published_sites_tier CHECK (tier IN ('content')),
    -- a site shows a release exactly when it is published (spec 5.1)
    CONSTRAINT published_sites_live_iff_published CHECK ((state = 'published') = (live_release_id IS NOT NULL)),
    CONSTRAINT published_sites_suspension_recorded CHECK (state <> 'suspended' OR (suspended_reason IS NOT NULL AND suspended_by IS NOT NULL))
);
-- The name is unique in the database, not in code: two first publishes for one free name, exactly one succeeds. One site per project.
CREATE UNIQUE INDEX IF NOT EXISTS published_sites_name_unique ON published_sites (name);
CREATE UNIQUE INDEX IF NOT EXISTS published_sites_one_per_project ON published_sites (project_id);
CREATE INDEX IF NOT EXISTS published_sites_owner_project ON published_sites (owner_project_id);
CREATE INDEX IF NOT EXISTS published_sites_account ON published_sites (account_id);

CREATE TABLE IF NOT EXISTS site_releases (
    id                TEXT        PRIMARY KEY,
    site_id           TEXT        NOT NULL REFERENCES published_sites (id),
    version_id        TEXT        NOT NULL,
    repository_sha256 TEXT        NOT NULL,
    manifest_key      TEXT,
    manifest_sha256   TEXT,
    gates             JSONB       NOT NULL DEFAULT '[]'::jsonb,
    status            TEXT        NOT NULL,
    reason            TEXT,
    requested_by      TEXT        NOT NULL,
    requested_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    idempotency_key   TEXT        NOT NULL,
    went_live_at      TIMESTAMPTZ,
    retired_at        TIMESTAMPTZ,
    live_check        JSONB,
    CONSTRAINT site_releases_id CHECK (id ~ '^rel_[0-9a-f]{24}$'),
    CONSTRAINT site_releases_status CHECK (status IN ('PENDING', 'READY', 'LIVE', 'REJECTED', 'FAILED')),
    CONSTRAINT site_releases_digest CHECK (repository_sha256 ~ '^[0-9a-f]{64}$'),
    -- a release without its manifest and the hashes that tie it to the approved version is not READY (spec 5.6)
    CONSTRAINT site_releases_ready_is_complete CHECK (status NOT IN ('READY', 'LIVE')
        OR (manifest_key IS NOT NULL AND manifest_sha256 ~ '^[0-9a-f]{64}$')),
    -- a release is LIVE only after the live check read the served bytes back (spec 5.4 step 7)
    CONSTRAINT site_releases_live_was_checked CHECK (status <> 'LIVE' OR (live_check IS NOT NULL AND went_live_at IS NOT NULL)),
    CONSTRAINT site_releases_rejected_has_reason CHECK (status NOT IN ('REJECTED', 'FAILED') OR reason IS NOT NULL),
    CONSTRAINT site_releases_idempotent UNIQUE (site_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS site_releases_site_time ON site_releases (site_id, requested_at DESC);

-- The check names the table: pg_constraint is database-wide, and a constraint of the same name in another schema (a second copy of
-- this migration, a test schema) must not stop the one in THIS schema from being created (review 2026-11-28).
DO $site_fk$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'published_sites_live_release_fk'
                   AND conrelid = 'published_sites'::regclass) THEN
        ALTER TABLE published_sites ADD CONSTRAINT published_sites_live_release_fk
            FOREIGN KEY (live_release_id) REFERENCES site_releases (id) DEFERRABLE INITIALLY IMMEDIATE;
    END IF;
END
$site_fk$;

CREATE TABLE IF NOT EXISTS site_events (
    id          BIGSERIAL   PRIMARY KEY,
    site_id     TEXT        NOT NULL REFERENCES published_sites (id),
    kind        TEXT        NOT NULL,
    actor       TEXT        NOT NULL,
    release_id  TEXT,
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT site_events_kind CHECK (kind IN ('published', 'republished', 'unpublished', 'suspended', 'restored',
                                                'publish_rejected', 'publish_failed'))
);
CREATE INDEX IF NOT EXISTS site_events_site_time ON site_events (site_id, at DESC);

CREATE TABLE IF NOT EXISTS site_reserved_names (
    name   TEXT PRIMARY KEY,
    kind   TEXT NOT NULL,
    CONSTRAINT site_reserved_names_lower CHECK (name = lower(name)),
    CONSTRAINT site_reserved_names_kind CHECK (kind IN ('exact', 'prefix', 'contains'))
);
-- The names of spec section 3.3. A prefix entry blocks every name that starts with it, a contains entry every name that has it.
INSERT INTO site_reserved_names (name, kind) VALUES
    ('www', 'exact'), ('app', 'exact'), ('api', 'exact'), ('admin', 'exact'), ('login', 'exact'), ('auth', 'exact'),
    ('account', 'exact'), ('pay', 'exact'), ('billing', 'exact'), ('checkout', 'exact'), ('mail', 'exact'),
    ('smtp', 'exact'), ('support', 'exact'), ('help', 'exact'), ('status', 'exact'), ('security', 'exact'),
    ('abuse', 'exact'), ('postmaster', 'exact'), ('legal', 'exact'), ('privacy', 'exact'), ('terms', 'exact'),
    ('static', 'exact'), ('assets', 'exact'), ('cdn', 'exact'), ('preview', 'exact'),
    ('prv-', 'prefix'), ('148ai', 'contains'), ('148-ai', 'contains'),
    -- look-alikes of the platform's own name (review 2026-11-28)
    ('l48ai', 'contains'), ('i48ai', 'contains'), ('one48ai', 'contains')
ON CONFLICT (name) DO NOTHING;
