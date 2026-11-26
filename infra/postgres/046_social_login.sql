-- 046: sign-in with Google, Apple, Microsoft and Facebook (the owner, 2026-11-26: "אתה יכול לעשות את החיבור הזה בכניסה
-- כמו קישור דרך גוגל, פייסבוק וכל השאר"). Read and written by omni_prod/social_login.py (PostgresSocialLoginRepository).
--   creator_oauth_identities     one row per provider identity linked to an account. Tenant column: account_id; every
--                                read is by account_id or by (provider, subject). One identity -> one account, and one
--                                identity of each provider per account.
--   creator_oauth_states         a sign-in in flight: the sha256 of its state only, bound to the browser (sha256 of the
--                                binding cookie), 10 minutes, consumed once by a single UPDATE ... RETURNING.
--   creator_oauth_pending_links  a provider-verified e-mail waiting for the account's password once (10 minutes, once).
-- Like 018, no raw state, nonce, PKCE verifier, code or token is stored: hashes only. Additive: three new tables, nothing
-- existing is altered; accounts made by a provider are ordinary creator_accounts rows.
-- A migration: the owner approved the migrations of this work (2026-11-26; CLAUDE.md section 5); production applies it
-- on deploy (python -m omni_prod.migrate). Rollback: infra/postgres/rollback/046_social_login.down.sql.
CREATE TABLE IF NOT EXISTS creator_oauth_identities (
    id TEXT PRIMARY KEY CHECK (id ~ '^oid_[A-Za-z0-9_-]{16,64}$'),
    provider TEXT NOT NULL CHECK (provider IN ('google', 'apple', 'microsoft', 'facebook')),
    subject TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    account_id TEXT NOT NULL REFERENCES creator_accounts(id) ON DELETE CASCADE,
    email TEXT NULL CHECK (email IS NULL OR length(email) <= 320),
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    linked_at TIMESTAMPTZ NOT NULL,
    last_login_at TIMESTAMPTZ NULL,
    CONSTRAINT creator_oauth_identities_subject_unique UNIQUE (provider, subject),
    CONSTRAINT creator_oauth_identities_one_per_provider UNIQUE (account_id, provider)
);

CREATE TABLE IF NOT EXISTS creator_oauth_states (
    state_hash TEXT PRIMARY KEY CHECK (state_hash ~ '^[0-9a-f]{64}$'),
    provider TEXT NOT NULL CHECK (provider IN ('google', 'apple', 'microsoft', 'facebook')),
    browser_hash TEXT NOT NULL CHECK (browser_hash ~ '^[0-9a-f]{64}$'),
    client_hash TEXT NOT NULL CHECK (client_hash ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ NULL,
    CHECK (expires_at > created_at AND expires_at <= created_at + interval '15 minutes')
);
CREATE INDEX IF NOT EXISTS idx_creator_oauth_states_client ON creator_oauth_states (client_hash, created_at);
CREATE INDEX IF NOT EXISTS idx_creator_oauth_states_expires ON creator_oauth_states (expires_at);

CREATE TABLE IF NOT EXISTS creator_oauth_pending_links (
    token_hash TEXT PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    account_id TEXT NOT NULL REFERENCES creator_accounts(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('google', 'apple', 'microsoft', 'facebook')),
    subject TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    email TEXT NOT NULL CHECK (length(email) <= 320),
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ NULL,
    CHECK (expires_at > created_at AND expires_at <= created_at + interval '15 minutes')
);
CREATE INDEX IF NOT EXISTS idx_creator_oauth_pending_links_expires ON creator_oauth_pending_links (expires_at);
