-- Verification for warehouse item 73 (read-only), run after docs/ops/smoke-cleanup-73.sql in a separate query.
-- Expected: smoke_or_verify_left = 0 (rows created after the transaction by new smoke runs are the only exception),
-- owner_present = 1, owner_projects = 57 or more, non_example_accounts equals the dry-run 'kept' count.
SELECT
  (SELECT count(*) FROM creator_accounts WHERE email ~ '^(smoke-[0-9]+-[0-9a-f]{12}|verify-[0-9a-f]{10})@example\.com$') AS smoke_or_verify_left,
  (SELECT count(*) FROM creator_accounts WHERE email ~ '^qa-postdeploy-[0-9a-f]{10}@example\.com$') AS qa_postdeploy_kept,
  (SELECT count(*) FROM creator_accounts WHERE id = 'usr_GCWlMxENgr9vpwph') AS owner_present,
  (SELECT count(*) FROM creator_projects WHERE owner_id = 'usr_GCWlMxENgr9vpwph') AS owner_projects,
  (SELECT count(*) FROM creator_accounts WHERE email !~ '@example\.com$') AS non_example_accounts,
  (SELECT count(*) FROM creator_subscriptions s WHERE NOT EXISTS (SELECT 1 FROM creator_accounts a WHERE a.id = s.user_id)) AS orphan_subscriptions,
  (SELECT count(*) FROM creator_projects p WHERE NOT EXISTS (SELECT 1 FROM creator_accounts a WHERE a.id = p.owner_id)) AS orphan_projects,
  (SELECT count(*) FROM project_briefs b WHERE NOT EXISTS (SELECT 1 FROM creator_projects p WHERE p.id = b.project_id)) AS orphan_briefs;
