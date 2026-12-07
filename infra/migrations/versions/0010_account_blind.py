"""Reserve each fresh blind world once per account, across its Agents and versions."""

from alembic import op

revision = "0010_account_blind"
down_revision = "0009_traffic"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE blind_world_reservations (
            owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            world_id uuid NOT NULL REFERENCES worlds(id),
            PRIMARY KEY (owner_id,world_id)
        );
        REVOKE ALL ON blind_world_reservations FROM PUBLIC;
        ALTER TABLE evaluation_batches DROP CONSTRAINT evaluation_batches_comparison_draw_id_key;
        CREATE INDEX evaluation_batches_by_draw ON evaluation_batches(comparison_draw_id)
            WHERE comparison_draw_id IS NOT NULL;
        -- The old flags also cover erased or otherwise untraceable reservations. Keep them
        -- as permanent allocation fences; only the previously fresh inventory can be shared.
        CREATE OR REPLACE FUNCTION reserve_blind_world_once() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        BEGIN
            PERFORM 1 FROM public.worlds
              WHERE id=NEW.world_id AND mode='blind' AND status='ready' AND NOT blind_reserved
              FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Blind world is unavailable' USING ERRCODE='23505';
            END IF;
            INSERT INTO public.blind_world_reservations(owner_id,world_id)
                VALUES ((SELECT owner_id FROM public.agents WHERE id=NEW.agent_id), NEW.world_id);
            RETURN NEW;
        END $$;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='aw_app') THEN
                GRANT SELECT ON blind_world_reservations TO aw_app;
                REVOKE UPDATE (consumed) ON comparison_draws FROM aw_app;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        LOCK TABLE worlds,comparison_draws,batch_members,blind_world_reservations IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            -- Erasure removes account history. A fresh-looking world may already have been
            -- seen under this policy, which the old global allocator cannot represent.
            IF EXISTS (SELECT FROM worlds WHERE mode='blind' AND NOT blind_reserved)
                OR EXISTS (SELECT FROM blind_world_reservations) THEN
                RAISE EXCEPTION 'Restore a fenced 0009 checkpoint to roll back an account-scoped blind pool';
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='aw_app') THEN
                GRANT UPDATE (consumed) ON comparison_draws TO aw_app;
            END IF;
        END $$;
        CREATE OR REPLACE FUNCTION reserve_blind_world_once() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            UPDATE public.worlds SET blind_reserved=true
            WHERE id=NEW.world_id AND mode='blind' AND NOT blind_reserved;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Blind world is unavailable' USING ERRCODE='23505';
            END IF;
            RETURN NEW;
        END $$;
        DROP INDEX evaluation_batches_by_draw;
        ALTER TABLE evaluation_batches ADD UNIQUE (comparison_draw_id);
        DROP TABLE blind_world_reservations;
    """)
