"""Prebuilt, single-use blind cohorts and worker-certified version comparisons."""

from alembic import op

revision = "0006_comparisons"
down_revision = "0005_scoring_rules"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE private.comparison_protocols (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            design jsonb NOT NULL UNIQUE CHECK (jsonb_typeof(design)='object')
        );
        CREATE TABLE comparison_draws (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            protocol_id uuid NOT NULL REFERENCES private.comparison_protocols(id),
            world_type text NOT NULL CHECK (world_type IN ('controlled','realistic')),
            evaluator_version text NOT NULL,
            target_count integer NOT NULL CHECK (target_count BETWEEN 5 AND 100),
            consumed boolean NOT NULL DEFAULT false
        );
        CREATE INDEX available_comparison_draws ON comparison_draws(world_type,evaluator_version,target_count,id)
            WHERE NOT consumed;
        ALTER TABLE worlds ADD COLUMN blind_reserved boolean NOT NULL DEFAULT false,
            ADD COLUMN comparison_draw_id uuid REFERENCES comparison_draws(id),
            ADD CHECK (comparison_draw_id IS NULL OR mode='blind');
        -- Prior account deletion may have erased the only record of a reservation.
        UPDATE worlds SET blind_reserved=true WHERE mode='blind';
        CREATE INDEX worlds_comparison_draw ON worlds(comparison_draw_id) WHERE comparison_draw_id IS NOT NULL;
        CREATE INDEX fresh_blind_pool ON worlds(world_type,rule_version)
            WHERE mode='blind' AND status='ready' AND NOT blind_reserved AND comparison_draw_id IS NULL;
        CREATE FUNCTION reserve_blind_world_once() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            UPDATE public.worlds SET blind_reserved=true
            WHERE id=NEW.world_id AND mode='blind' AND NOT blind_reserved;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Blind world is unavailable' USING ERRCODE='23505';
            END IF;
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION reserve_blind_world_once() FROM PUBLIC;
        CREATE TRIGGER reserve_blind_world BEFORE INSERT ON batch_members
            FOR EACH ROW EXECUTE FUNCTION reserve_blind_world_once();
        ALTER TABLE evaluation_batches
            ADD COLUMN release_certified boolean NOT NULL DEFAULT false,
            ADD COLUMN comparison_draw_id uuid UNIQUE REFERENCES comparison_draws(id),
            ADD COLUMN comparison_key uuid REFERENCES private.comparison_protocols(id),
            ADD CHECK (comparison_key IS NULL OR (release_certified AND comparison_draw_id IS NOT NULL AND status='completed'));
        ALTER TABLE evaluation_batches ALTER COLUMN release_certified SET DEFAULT true;
        CREATE UNIQUE INDEX one_matched_draw_per_version
            ON evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version)
            WHERE comparison_draw_id IS NOT NULL;
        CREATE INDEX agent_cohort_history ON evaluation_batches(agent_id,created_at DESC,id DESC);
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aw_worker') THEN
                GRANT SELECT, INSERT ON private.comparison_protocols, comparison_draws TO aw_worker;
                GRANT UPDATE (comparison_key) ON evaluation_batches TO aw_worker;
                REVOKE UPDATE ON worlds FROM aw_worker;
                GRANT UPDATE (status,family_id,manifest,obs_hash,rule_version,comparison_draw_id) ON worlds TO aw_worker;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aw_app') THEN
                GRANT SELECT (id,world_type,evaluator_version,target_count,consumed), UPDATE (consumed)
                    ON comparison_draws TO aw_app;
                GRANT SELECT (comparison_draw_id,blind_reserved) ON worlds TO aw_app;
                GRANT INSERT (comparison_draw_id) ON evaluation_batches TO aw_app;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        LOCK TABLE comparison_draws,worlds,batch_members IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM worlds WHERE blind_reserved) THEN
                RAISE EXCEPTION 'Cannot discard the global blind reservation history';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aw_worker') THEN
                REVOKE UPDATE (status,family_id,manifest,obs_hash,rule_version,comparison_draw_id) ON worlds FROM aw_worker;
                GRANT UPDATE ON worlds TO aw_worker;
            END IF;
        END $$;
        DROP TRIGGER reserve_blind_world ON batch_members;
        DROP FUNCTION reserve_blind_world_once();
        DROP INDEX agent_cohort_history;
        ALTER TABLE evaluation_batches DROP COLUMN release_certified, DROP COLUMN comparison_key,
            DROP COLUMN comparison_draw_id;
        ALTER TABLE worlds DROP COLUMN comparison_draw_id, DROP COLUMN blind_reserved;
        DROP TABLE comparison_draws, private.comparison_protocols;
    """)
