BEGIN;
UPDATE worlds SET blind_reserved=true WHERE mode='blind' AND NOT blind_reserved;
UPDATE comparison_draws SET consumed=true WHERE NOT consumed;
DO $$ BEGIN
 IF EXISTS (SELECT FROM worlds WHERE mode='blind' AND NOT blind_reserved)
 OR EXISTS (SELECT FROM comparison_draws WHERE NOT consumed)
 OR EXISTS (SELECT FROM deletion_requests WHERE status='pending')
 THEN RAISE EXCEPTION 'Unresolved privacy state'; END IF;
END $$;
COMMIT;
