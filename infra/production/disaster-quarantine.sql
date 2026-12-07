-- Offline recovery only. Credentials and uncertified historical releases cannot be reconstructed after the RPO.
BEGIN;
DELETE FROM web_sessions;
UPDATE agent_credentials SET revoked_at=clock_timestamp() WHERE revoked_at IS NULL;
-- Native OAuth grants and pending consents are required in both current and 0008 checkpoints.
DO $$ BEGIN
 IF EXISTS (SELECT FROM alembic_version WHERE version_num IN ('0008_mcp_oauth','0009_traffic','0010_account_blind'))
 OR to_regclass('public.mcp_oauth_requests') IS NOT NULL
 OR to_regclass('public.mcp_oauth_grants') IS NOT NULL
 OR to_regclass('public.mcp_oauth_spent_refresh') IS NOT NULL THEN
   DELETE FROM public.mcp_oauth_grants;
   DELETE FROM public.mcp_oauth_requests;
   IF EXISTS (SELECT FROM public.mcp_oauth_grants) OR EXISTS (SELECT FROM public.mcp_oauth_requests)
   OR EXISTS (SELECT FROM public.mcp_oauth_spent_refresh)
   THEN RAISE EXCEPTION 'Restored MCP authorization is still active'; END IF;
 END IF;
END $$;
UPDATE evaluation_batches SET release_certified=false, comparison_key=NULL WHERE status='open';
-- A lost write may have reserved any old world for an account. Fence the shared pool for all new draws.
-- Open cohorts select already enrolled members by status, so retire their unissued members separately.
UPDATE worlds w SET status='retired'
FROM batch_members m JOIN evaluation_batches b ON b.id=m.batch_id
WHERE w.id=m.world_id AND w.mode='blind' AND w.status='ready' AND b.status='open'
  AND NOT EXISTS (SELECT FROM assignments a WHERE a.batch_id=m.batch_id AND a.world_id=m.world_id);
UPDATE worlds SET blind_reserved=true WHERE mode='blind' AND NOT blind_reserved;
UPDATE comparison_draws SET consumed=true WHERE NOT consumed;
DO $$ BEGIN
 IF EXISTS (SELECT FROM worlds WHERE mode='blind' AND NOT blind_reserved)
 OR EXISTS (SELECT FROM comparison_draws WHERE NOT consumed)
 OR EXISTS (SELECT FROM web_sessions)
 OR EXISTS (SELECT FROM agent_credentials WHERE revoked_at IS NULL)
 OR EXISTS (SELECT FROM evaluation_batches WHERE status='open' AND (release_certified OR comparison_key IS NOT NULL))
 OR EXISTS (SELECT FROM deletion_requests WHERE status='pending')
 THEN RAISE EXCEPTION 'Unresolved privacy state'; END IF;
END $$;
COMMIT;
