-- Warehouse item 73: remove synthetic smoke / verify accounts from production (Neon 148ai-db-v2).
-- Owner decision 2026-11-29 ("מאשר לפי ההמלצות שלך"); CLAUDE.md section 5 order:
--   1. backup branch  backup-before-smoke-cleanup-<date>   (Neon, BEFORE this file runs)
--   2. dry counts     docs/ops/smoke-cleanup-73-dry.sql
--   3. this file      ONE transaction, old counts verified inside it, any mismatch RAISEs and rolls back
--   4. verification   docs/ops/smoke-cleanup-73-verify.sql
-- Predicate = the exact email forms the three producers generate (tests/test_smoke_cleanup_73.py proves it):
--   smoke-<epoch>-<12 hex>@example.com     .github/workflows/production-smoke.yml
--   verify-<10 hex>@example.com            tools/deployment_verify.py
-- NOT matched, on purpose: qa-postdeploy-<10 hex>@example.com (tools post-deploy QA account). It owns one SETTLED
-- credit reservation with real provider spend 0.001348, so deleting it would erase a cost record. It stays.
-- The owner (usr_GCWlMxENgr9vpwph, shaydoors84@gmail.com) cannot match: the predicate requires @example.com.
BEGIN ISOLATION LEVEL REPEATABLE READ;

CREATE TEMP TABLE smoke_accounts ON COMMIT DROP AS
  SELECT id FROM creator_accounts
   WHERE email ~ '^(smoke-[0-9]+-[0-9a-f]{12}|verify-[0-9a-f]{10})@example\.com$'
     AND id <> 'usr_GCWlMxENgr9vpwph';
CREATE TEMP TABLE smoke_projects ON COMMIT DROP AS
  SELECT id FROM creator_projects WHERE owner_id IN (SELECT id FROM smoke_accounts);
CREATE TEMP TABLE smoke_reservations ON COMMIT DROP AS
  SELECT id FROM intake_reservations
   WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects);
CREATE TEMP TABLE smoke_old_counts (tbl text PRIMARY KEY, n bigint NOT NULL) ON COMMIT DROP;

DO $$
DECLARE
  bad bigint;
  mismatch text;
BEGIN
  -- Invariants: only example.com, nothing with money on it, nothing the owner or a customer could own.
  SELECT count(*) INTO bad FROM creator_accounts a JOIN smoke_accounts s USING (id) WHERE a.email !~ '@example\.com$';
  IF bad <> 0 THEN RAISE EXCEPTION 'smoke set holds % non-example.com accounts', bad; END IF;
  SELECT count(*) INTO bad FROM smoke_accounts WHERE id = 'usr_GCWlMxENgr9vpwph';
  IF bad <> 0 THEN RAISE EXCEPTION 'owner account is in the smoke set'; END IF;
  SELECT count(*) INTO bad FROM creator_subscriptions WHERE user_id IN (SELECT id FROM smoke_accounts) AND (provider_spend_usd <> 0 OR credits_used <> 0);
  IF bad <> 0 THEN RAISE EXCEPTION '% smoke subscriptions carry spend or credits', bad; END IF;
  SELECT count(*) INTO bad FROM intake_reservations WHERE (account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)) AND coalesce(actual_usd, 0) <> 0;
  IF bad <> 0 THEN RAISE EXCEPTION '% smoke intake reservations carry actual spend', bad; END IF;
  -- Tables the smoke accounts must NOT have rows in (a row there means the predicate reaches real work).
  SELECT (SELECT count(*) FROM build_jobs WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM deployments WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM project_versions WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM project_previews WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM published_sites WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM build_requests WHERE user_id IN (SELECT id FROM smoke_accounts))
       + (SELECT count(*) FROM credit_ledger WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM credit_reservations WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM usage_events WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM company_loss_events WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM creator_billing_events WHERE account_id IN (SELECT id FROM smoke_accounts))
       + (SELECT count(*) FROM internal_entitlements WHERE account_id IN (SELECT id FROM smoke_accounts))
       + (SELECT count(*) FROM build_approvals WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM execution_plans WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM m5_build_contracts WHERE project_id IN (SELECT id FROM smoke_projects))
       + (SELECT count(*) FROM build_approvals WHERE brief_id IN (SELECT id FROM project_briefs WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)))
    INTO bad;
  IF bad <> 0 THEN RAISE EXCEPTION 'smoke set owns % rows in build/billing tables; stop, do not delete', bad; END IF;

  INSERT INTO smoke_old_counts VALUES
    ('creator_accounts',     (SELECT count(*) FROM smoke_accounts)),
    ('creator_projects',     (SELECT count(*) FROM smoke_projects)),
    ('creator_sessions',     (SELECT count(*) FROM creator_sessions WHERE user_id IN (SELECT id FROM smoke_accounts))),
    ('creator_subscriptions',(SELECT count(*) FROM creator_subscriptions WHERE user_id IN (SELECT id FROM smoke_accounts))),
    ('creator_identity_tokens',(SELECT count(*) FROM creator_identity_tokens WHERE user_id IN (SELECT id FROM smoke_accounts))),
    ('creator_consents',     (SELECT count(*) FROM creator_consents WHERE user_id IN (SELECT id FROM smoke_accounts))),
    ('creator_privacy_requests',(SELECT count(*) FROM creator_privacy_requests WHERE user_id IN (SELECT id FROM smoke_accounts))),
    ('intake_messages',      (SELECT count(*) FROM intake_messages WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))),
    ('intake_reservations',  (SELECT count(*) FROM intake_reservations WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects))),
    ('intake_reservation_scopes',(SELECT count(*) FROM intake_reservation_scopes WHERE reservation_id IN (SELECT id FROM smoke_reservations))),
    ('intake_outbox',        (SELECT count(*) FROM intake_outbox WHERE reservation_id IN (SELECT id FROM smoke_reservations))),
    ('intake_reservation_events',(SELECT count(*) FROM intake_reservation_events WHERE reservation_id IN (SELECT id FROM smoke_reservations))),
    ('project_briefs',       (SELECT count(*) FROM project_briefs WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)));
  -- The numbers observed read-only on 2026-11-29 (docs/ops/smoke-cleanup-73-dry.sql). Any difference means the set
  -- is not the one the owner approved: RAISE, nothing is deleted.
  SELECT string_agg(o.tbl || ' expected ' || o.n || ' found ' || coalesce(c.n::text, 'none'), '; ' ORDER BY o.tbl) INTO mismatch
    FROM (VALUES ('creator_accounts',290), ('creator_projects',22), ('creator_sessions',541), ('creator_subscriptions',290),
                 ('creator_identity_tokens',0), ('creator_consents',0), ('creator_privacy_requests',0),
                 ('intake_messages',61), ('intake_reservations',17), ('intake_reservation_scopes',34),
                 ('intake_outbox',17), ('intake_reservation_events',34), ('project_briefs',22)) AS o(tbl, n)
    LEFT JOIN smoke_old_counts c ON c.tbl = o.tbl
   WHERE c.n IS DISTINCT FROM o.n;
  IF mismatch IS NOT NULL THEN RAISE EXCEPTION 'old counts differ from the approved dry run: %', mismatch; END IF;
  RAISE NOTICE 'old counts: %', (SELECT string_agg(tbl || '=' || n, ', ' ORDER BY tbl) FROM smoke_old_counts);
END $$;

-- Children first: the three intake_reservation_* children have non-cascading FKs to intake_reservations.reservation_id
-- (pg_constraint, 2026-11-29), and project_briefs / intake tables have no cascade from the account.
DELETE FROM intake_messages
 WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects);
DELETE FROM intake_reservation_scopes
 WHERE reservation_id IN (SELECT id FROM intake_reservations
                           WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects));
DELETE FROM intake_outbox
 WHERE reservation_id IN (SELECT id FROM intake_reservations
                           WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects));
DELETE FROM intake_reservation_events
 WHERE reservation_id IN (SELECT id FROM intake_reservations
                           WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects));
DELETE FROM intake_reservations
 WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects);
DELETE FROM project_briefs
 WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects);
-- Cascades from the account: creator_projects, creator_subscriptions, creator_sessions, creator_identity_tokens,
-- creator_consents, creator_privacy_requests.
DELETE FROM creator_accounts WHERE id IN (SELECT id FROM smoke_accounts);

DO $$
DECLARE
  old_n bigint;
  bad text;
BEGIN
  -- Every table the delete touched must now hold zero rows for the captured ids, and the owner must be intact.
  SELECT string_agg(t.tbl || ' left ' || t.n, ', ') INTO bad FROM (
    SELECT 'creator_accounts' tbl, count(*) n FROM creator_accounts WHERE id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'creator_projects', count(*) FROM creator_projects WHERE id IN (SELECT id FROM smoke_projects)
    UNION ALL SELECT 'creator_sessions', count(*) FROM creator_sessions WHERE user_id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'creator_subscriptions', count(*) FROM creator_subscriptions WHERE user_id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'creator_identity_tokens', count(*) FROM creator_identity_tokens WHERE user_id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'creator_consents', count(*) FROM creator_consents WHERE user_id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'creator_privacy_requests', count(*) FROM creator_privacy_requests WHERE user_id IN (SELECT id FROM smoke_accounts)
    UNION ALL SELECT 'intake_messages', count(*) FROM intake_messages WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)
    UNION ALL SELECT 'intake_reservations', count(*) FROM intake_reservations WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)
    UNION ALL SELECT 'intake_reservation_scopes', count(*) FROM intake_reservation_scopes WHERE reservation_id IN (SELECT id FROM smoke_reservations)
    UNION ALL SELECT 'intake_outbox', count(*) FROM intake_outbox WHERE reservation_id IN (SELECT id FROM smoke_reservations)
    UNION ALL SELECT 'intake_reservation_events', count(*) FROM intake_reservation_events WHERE reservation_id IN (SELECT id FROM smoke_reservations)
    UNION ALL SELECT 'project_briefs', count(*) FROM project_briefs WHERE account_id IN (SELECT id FROM smoke_accounts) OR project_id IN (SELECT id FROM smoke_projects)
  ) t WHERE t.n <> 0;
  IF bad IS NOT NULL THEN RAISE EXCEPTION 'rows remain: %', bad; END IF;
  SELECT n INTO old_n FROM smoke_old_counts WHERE tbl = 'creator_accounts';
  IF old_n = 0 THEN RAISE EXCEPTION 'nothing was deleted: the smoke set was empty'; END IF;
  IF (SELECT count(*) FROM creator_accounts WHERE id = 'usr_GCWlMxENgr9vpwph') <> 1 THEN
    RAISE EXCEPTION 'owner account missing after delete';
  END IF;
  IF (SELECT count(*) FROM creator_projects WHERE owner_id = 'usr_GCWlMxENgr9vpwph') < 1 THEN
    RAISE EXCEPTION 'owner projects missing after delete';
  END IF;
  RAISE NOTICE 'deleted % smoke accounts', old_n;
END $$;

COMMIT;
