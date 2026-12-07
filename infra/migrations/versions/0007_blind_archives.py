"""Isolate historical blind reports that predate certified, globally disjoint enrollment."""

from alembic import op

revision = "0007_blind_archives"
down_revision = "0006_comparisons"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE private.archived_blind_metrics (
            batch_id uuid PRIMARY KEY REFERENCES public.evaluation_batches(id) ON DELETE CASCADE,
            original_metrics jsonb NOT NULL
        );
        REVOKE ALL ON private.archived_blind_metrics FROM PUBLIC;
        INSERT INTO private.archived_blind_metrics(batch_id,original_metrics)
            SELECT id,metrics FROM public.evaluation_batches
            WHERE metrics IS NOT NULL AND (NOT release_certified OR evaluator_version <> 'alpha-evaluator-v0.1.1');
        UPDATE public.evaluation_batches b SET metrics='{"unavailable_reason":"historical_disclosure_policy"}'::jsonb
            FROM private.archived_blind_metrics a WHERE b.id=a.batch_id;

        CREATE FUNCTION private.archive_uncertified_blind_metrics() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        DECLARE
            withheld constant jsonb := '{"unavailable_reason":"historical_disclosure_policy"}'::jsonb;
        BEGIN
            IF NEW.metrics IS NOT NULL AND NEW.metrics <> withheld
                AND (NOT NEW.release_certified OR NEW.evaluator_version <> 'alpha-evaluator-v0.1.1') THEN
                INSERT INTO private.archived_blind_metrics(batch_id,original_metrics)
                    VALUES (NEW.id,NEW.metrics) ON CONFLICT (batch_id) DO NOTHING;
                NEW.metrics := withheld;
            END IF;
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION private.archive_uncertified_blind_metrics() FROM PUBLIC;
        CREATE TRIGGER archive_uncertified_blind_metrics BEFORE UPDATE OF metrics ON public.evaluation_batches
            FOR EACH ROW EXECUTE FUNCTION private.archive_uncertified_blind_metrics();
    """)


def downgrade():
    op.execute("""
        LOCK TABLE public.evaluation_batches IN ACCESS EXCLUSIVE MODE;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM private.archived_blind_metrics)
                OR EXISTS (SELECT 1 FROM public.evaluation_batches WHERE NOT release_certified) THEN
                RAISE EXCEPTION 'Cannot remove blind-report protection for existing historical cohorts';
            END IF;
        END $$;
        DROP TRIGGER archive_uncertified_blind_metrics ON public.evaluation_batches;
        DROP FUNCTION private.archive_uncertified_blind_metrics();
        DROP TABLE private.archived_blind_metrics;
    """)
