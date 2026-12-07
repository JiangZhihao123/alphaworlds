"""Pin the actual predictor runtime before execution, across process and host restarts."""

from alembic import op

revision = "0004_execution"
down_revision = "0003_privileges"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE private.evaluation_runtime (
            evaluation_id uuid PRIMARY KEY REFERENCES evaluations(id) ON DELETE CASCADE,
            runtime text NOT NULL CHECK (char_length(runtime) BETWEEN 1 AND 200),
            bound_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aw_worker') THEN
                GRANT SELECT,INSERT ON private.evaluation_runtime TO aw_worker;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("DROP TABLE private.evaluation_runtime")
