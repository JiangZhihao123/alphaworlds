"""First-party daily traffic counts and first-signup attribution."""

from alembic import op

revision = "0009_traffic"
down_revision = "0008_mcp_oauth"
branch_labels = None
depends_on = None

SOURCES = """
    'direct','reddit_mcp','reddit_claudecode','reddit','finrl','github','v2ex',
    'hackernews','x','linkedin','search','ai','other','qa'
"""


def upgrade():
    op.execute(f"""
        ALTER TABLE users ADD COLUMN signup_source text
            CHECK (signup_source IN ({SOURCES}, 'unattributed'));
        CREATE TABLE traffic_daily (
            day date NOT NULL,
            source text NOT NULL CHECK (source IN ({SOURCES})),
            page text NOT NULL CHECK (page IN ('/','/connect','/docs','/worlds','/research')),
            pageviews bigint NOT NULL CHECK (pageviews > 0),
            visitor_days bigint NOT NULL CHECK (visitor_days BETWEEN 0 AND pageviews),
            PRIMARY KEY (day, source, page)
        );
        REVOKE ALL ON traffic_daily FROM PUBLIC;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='aw_app') THEN
                GRANT SELECT, INSERT, UPDATE (pageviews, visitor_days) ON traffic_daily TO aw_app;
                GRANT INSERT (signup_source) ON users TO aw_app;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        DROP TABLE traffic_daily;
        ALTER TABLE users DROP COLUMN signup_source;
    """)
