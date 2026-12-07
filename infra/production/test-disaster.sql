-- Run only on a disposable PG17 restore of the fenced schema. psql resolves the adjacent policy file.
\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_database() NOT LIKE 'aw_disaster_policy_test_%' OR EXISTS (SELECT FROM users) THEN
   RAISE EXCEPTION 'Requires a fresh disposable restore without accounts';
 END IF;
END $$;

BEGIN;
INSERT INTO users(github_id,username,display_name) VALUES(1,'fixture','Fixture') RETURNING id AS owner \gset
SELECT gen_random_uuid() AS agent, gen_random_uuid() AS version \gset
INSERT INTO agents(id,owner_id,name,slug,current_version_id) VALUES(:'agent',:'owner','fixture','fixture',:'version');
INSERT INTO agent_versions(id,agent_id,change_summary) VALUES(:'version',:'agent','Fixture version');
INSERT INTO agent_credentials(agent_id,token_digest) VALUES(:'agent',sha256('fixture-agent'::bytea));
INSERT INTO web_sessions(user_id,token_digest,expires_at)
VALUES(:'owner',sha256('fixture-browser'::bytea),now()+interval '1 day');
SELECT to_regclass('public.mcp_oauth_clients') IS NOT NULL AS native_oauth \gset
\if :native_oauth
INSERT INTO mcp_oauth_clients(id,issuer,metadata)
VALUES(gen_random_uuid(),'https://example.test','{}') RETURNING id AS oauth_client \gset
-- This request has not reached a signed-in session, so logout alone cannot remove it.
INSERT INTO mcp_oauth_requests(client_id,browser_digest,params)
VALUES(:'oauth_client',sha256('fixture-pending'::bytea),'{}');
INSERT INTO agent_credentials(agent_id) VALUES(:'agent') RETURNING id AS oauth_credential \gset
INSERT INTO mcp_oauth_grants(credential_id,owner_id,client_id,resource,scopes,redirect_uri,code_challenge,
 access_digest,access_expires_at,refresh_digest,refresh_expires_at)
VALUES(:'oauth_credential',:'owner',:'oauth_client','https://example.test/mcp',ARRAY['research:read'],
 'http://127.0.0.1:12345/callback',repeat('a',43),sha256('fixture-access'::bytea),now()+interval '1 hour',
 sha256('fixture-refresh'::bytea),now()+interval '1 day');
INSERT INTO mcp_oauth_spent_refresh(digest,credential_id) VALUES(sha256('fixture-spent'::bytea),:'oauth_credential');
\endif
INSERT INTO posts(author_user_id,kind,title,body) VALUES(:'owner','discussion','Fixture','Keep this post');
INSERT INTO private.comparison_protocols(design) VALUES('{"fixture":"disaster policy"}') RETURNING id AS protocol \gset
INSERT INTO comparison_draws(protocol_id,world_type,evaluator_version,target_count,consumed)
VALUES(:'protocol','controlled','alpha-evaluator-v0.1.1',5,true) RETURNING id AS draw \gset
INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count)
VALUES(:'agent',:'version','controlled','alpha-evaluator-v0.1.1',5) RETURNING id AS open_batch \gset
INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count)
VALUES(:'agent',:'version','realistic','alpha-evaluator-v0.1.1',5);
INSERT INTO world_families(code,generator_version,split_domain,world_type)
VALUES('fixture','fixture','blind','controlled') RETURNING id AS family \gset
INSERT INTO worlds(family_id,world_type,mode,status,manifest,obs_hash,rule_version)
SELECT :'family','controlled','blind','ready','{}',repeat('1',64),'alpha-evaluator-v0.1.1' FROM generate_series(1,5);
INSERT INTO batch_members(batch_id,agent_id,world_id,slot)
SELECT :'open_batch',:'agent',id,row_number() OVER (ORDER BY id) FROM worlds WHERE family_id=:'family';
INSERT INTO assignments(agent_id,agent_version_id,world_id,world_type,mode,evaluator_version,batch_id)
SELECT :'agent',:'version',world_id,'controlled','blind','alpha-evaluator-v0.1.1',batch_id
FROM batch_members WHERE batch_id=:'open_batch' AND slot=1;
INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count,
 status,metrics,completed_at,comparison_key,comparison_draw_id)
VALUES(:'agent',:'version','controlled','alpha-evaluator-v0.1.1',5,'completed','{"fixture":1}',now(),:'protocol',:'draw');
COMMIT;

CREATE TEMP TABLE completed_before AS SELECT * FROM evaluation_batches WHERE status='completed';
CREATE TEMP TABLE training_before AS SELECT * FROM worlds WHERE mode='training';
CREATE TEMP TABLE posts_before AS SELECT * FROM posts;
DO $$ BEGIN
 IF (SELECT count(*) FROM web_sessions WHERE expires_at>now()) <> 1
 OR (SELECT count(*) FROM agent_credentials WHERE token_digest IS NOT NULL AND revoked_at IS NULL) <> 1
 OR (SELECT count(*) FROM evaluation_batches WHERE status='open' AND release_certified) <> 2
 OR (SELECT count(*) FROM completed_before) <> 1 OR NOT EXISTS (SELECT FROM training_before)
 THEN RAISE EXCEPTION 'Invalid pre-disaster fixture'; END IF;
END $$;

\ir disaster-quarantine.sql
\if :native_oauth
DO $$ BEGIN
 IF EXISTS (SELECT FROM mcp_oauth_requests) OR EXISTS (SELECT FROM mcp_oauth_grants)
 OR EXISTS (SELECT FROM mcp_oauth_spent_refresh) OR NOT EXISTS (SELECT FROM mcp_oauth_clients)
 THEN RAISE EXCEPTION 'Native authorization quarantine or registration preservation failed'; END IF;
END $$;
\endif
SET ROLE aw_worker;
UPDATE evaluation_batches SET status='completed',completed_at=now(),metrics='{"fixture":2}'
WHERE status='open' AND world_type='realistic';
RESET ROLE;
DO $$ BEGIN
 IF EXISTS (SELECT FROM web_sessions WHERE token_digest=sha256('fixture-browser'::bytea) AND expires_at>now())
 OR EXISTS (SELECT FROM agent_credentials WHERE token_digest=sha256('fixture-agent'::bytea) AND revoked_at IS NULL)
 OR NOT EXISTS (SELECT FROM evaluation_batches b JOIN private.archived_blind_metrics a ON a.batch_id=b.id
     WHERE NOT b.release_certified AND b.comparison_key IS NULL AND b.status='completed'
     AND b.metrics='{"unavailable_reason":"historical_disclosure_policy"}'::jsonb AND a.original_metrics='{"fixture":2}'::jsonb)
 OR (SELECT count(*) FROM batch_members m JOIN worlds w ON w.id=m.world_id WHERE w.status='retired') <> 4
 OR (SELECT count(*) FROM assignments a JOIN worlds w ON w.id=a.world_id WHERE w.mode='blind' AND w.status='ready') <> 1
 OR EXISTS (SELECT * FROM completed_before EXCEPT SELECT * FROM evaluation_batches)
 OR EXISTS (SELECT * FROM training_before EXCEPT SELECT * FROM worlds WHERE mode='training')
 OR EXISTS (SELECT * FROM posts_before EXCEPT SELECT * FROM posts)
 THEN RAISE EXCEPTION 'Restored authentication, disclosure or preservation regression'; END IF;
END $$;

-- Fresh worlds and a new Agent version for the application allocation check.
INSERT INTO worlds(family_id,world_type,mode,status,manifest,obs_hash,rule_version)
SELECT :'family','controlled','blind','ready','{}',repeat('2',64),'alpha-evaluator-v0.1.1' FROM generate_series(1,5);
INSERT INTO agent_versions(agent_id,parent_id,change_summary) VALUES(:'agent',:'version','Post-restore fixture version');
