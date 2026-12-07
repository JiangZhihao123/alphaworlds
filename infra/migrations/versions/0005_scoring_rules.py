"""Freeze the discovery protocol for every pool used by the cohort allocator."""

from alembic import op

revision = "0005_scoring_rules"
down_revision = "0004_execution"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE private.scoring_rules (
            evaluator_version text NOT NULL,
            mode text NOT NULL CHECK (mode IN ('training', 'blind')),
            world_type text NOT NULL CHECK (world_type IN ('controlled', 'realistic')),
            evidence_sha256 text CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
            accepts_legacy boolean NOT NULL DEFAULT false,
            PRIMARY KEY (evaluator_version, mode, world_type),
            CHECK (evidence_sha256 IS NULL OR
                   (mode='blind' AND world_type='controlled' AND NOT accepts_legacy))
        );
        INSERT INTO private.scoring_rules (evaluator_version, mode, world_type, accepts_legacy)
        SELECT DISTINCT rule_version, mode, world_type, true FROM worlds WHERE rule_version IS NOT NULL;
        REVOKE ALL ON private.scoring_rules FROM PUBLIC;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aw_worker') THEN
                GRANT SELECT, INSERT (evaluator_version, mode, world_type, evidence_sha256)
                ON private.scoring_rules TO aw_worker;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        LOCK TABLE private.scoring_rules IN ACCESS EXCLUSIVE MODE;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM private.scoring_rules WHERE evidence_sha256 IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot discard an immutable empirical pool binding';
            END IF;
        END $$;
        DROP TABLE private.scoring_rules;
    """)
