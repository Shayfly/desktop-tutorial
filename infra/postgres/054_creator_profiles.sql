-- 054: a profile per account (the owner 2026-11-29: "every user has a profile, so the system knows them by name and data").
-- creator_accounts holds only id, email and the password; the system could not say a customer's name. One row per account,
-- written by the customer only (PUT /api/v28/me/profile, the account taken from the session, never from the request), read
-- back in GET /api/v28/me as display_name, preferred_lang and business_name. No row means "no name given yet": nothing is
-- invented, the customer is asked once. ON DELETE CASCADE: deleting the account deletes the profile with it.
-- Additive only: no existing table is altered. The constraints repeat the server's validation (omni_prod/creator_profiles.py).
-- A migration: runs with the owner's approval (CLAUDE.md section 5). Rollback: infra/postgres/rollback/054_creator_profiles.down.sql.
CREATE TABLE IF NOT EXISTS creator_profiles (
    account_id     TEXT        PRIMARY KEY REFERENCES creator_accounts(id) ON DELETE CASCADE,
    display_name   TEXT        NOT NULL,
    preferred_lang TEXT,
    business_name  TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT creator_profiles_display_name CHECK (display_name = btrim(display_name) AND char_length(display_name) BETWEEN 1 AND 80),
    CONSTRAINT creator_profiles_preferred_lang CHECK (preferred_lang IS NULL OR preferred_lang IN ('he', 'en', 'ar')),
    CONSTRAINT creator_profiles_business_name CHECK (business_name IS NULL OR (business_name = btrim(business_name) AND char_length(business_name) BETWEEN 1 AND 120))
);
