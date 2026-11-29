-- Dry counts for warehouse item 73 (read-only). Run before docs/ops/smoke-cleanup-73.sql and keep the output.
WITH a AS (SELECT id, email FROM creator_accounts
            WHERE email ~ '^(smoke-[0-9]+-[0-9a-f]{12}|verify-[0-9a-f]{10})@example\.com$' AND id <> 'usr_GCWlMxENgr9vpwph'),
     p AS (SELECT id FROM creator_projects WHERE owner_id IN (SELECT id FROM a))
SELECT 'creator_accounts' tbl, count(*) n FROM a
UNION ALL SELECT 'creator_projects', count(*) FROM p
UNION ALL SELECT 'creator_sessions', count(*) FROM creator_sessions WHERE user_id IN (SELECT id FROM a)
UNION ALL SELECT 'creator_subscriptions', count(*) FROM creator_subscriptions WHERE user_id IN (SELECT id FROM a)
UNION ALL SELECT 'creator_identity_tokens', count(*) FROM creator_identity_tokens WHERE user_id IN (SELECT id FROM a)
UNION ALL SELECT 'creator_consents', count(*) FROM creator_consents WHERE user_id IN (SELECT id FROM a)
UNION ALL SELECT 'creator_privacy_requests', count(*) FROM creator_privacy_requests WHERE user_id IN (SELECT id FROM a)
UNION ALL SELECT 'intake_messages', count(*) FROM intake_messages WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p)
UNION ALL SELECT 'intake_reservations', count(*) FROM intake_reservations WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p)
UNION ALL SELECT 'intake_reservation_scopes', count(*) FROM intake_reservation_scopes WHERE reservation_id IN (SELECT id FROM intake_reservations WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p))
UNION ALL SELECT 'intake_outbox', count(*) FROM intake_outbox WHERE reservation_id IN (SELECT id FROM intake_reservations WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p))
UNION ALL SELECT 'intake_reservation_events', count(*) FROM intake_reservation_events WHERE reservation_id IN (SELECT id FROM intake_reservations WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p))
UNION ALL SELECT 'project_briefs', count(*) FROM project_briefs WHERE account_id IN (SELECT id FROM a) OR project_id IN (SELECT id FROM p)
UNION ALL SELECT 'EXCLUDED qa-postdeploy accounts', count(*) FROM creator_accounts WHERE email ~ '^qa-postdeploy-[0-9a-f]{10}@example\.com$'
UNION ALL SELECT 'NOT matched, any other example.* email', count(*) FROM creator_accounts
           WHERE email ~* '@example\.' AND email !~ '^(smoke-[0-9]+-[0-9a-f]{12}|verify-[0-9a-f]{10}|qa-postdeploy-[0-9a-f]{10})@example\.com$'
UNION ALL SELECT 'customer/owner accounts kept', count(*) FROM creator_accounts WHERE email !~ '@example\.com$';
