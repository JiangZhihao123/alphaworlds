"""Browser-approved, Agent-bound native MCP OAuth grants."""

from alembic import op

revision = "0008_mcp_oauth"
down_revision = "0007_blind_archives"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE mcp_oauth_clients (
            id uuid PRIMARY KEY,
            issuer text NOT NULL,
            metadata jsonb NOT NULL,
            secret_digest bytea CHECK (octet_length(secret_digest) = 32),
            registered_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE mcp_oauth_requests (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            client_id uuid NOT NULL REFERENCES mcp_oauth_clients ON DELETE CASCADE,
            browser_digest bytea NOT NULL UNIQUE CHECK (octet_length(browser_digest) = 32),
            login_digest bytea UNIQUE CHECK (octet_length(login_digest) = 32),
            session_digest bytea REFERENCES web_sessions(token_digest) ON DELETE CASCADE,
            params jsonb NOT NULL,
            expires_at timestamptz NOT NULL DEFAULT now() + interval '10 minutes'
        );
        CREATE INDEX mcp_oauth_requests_expiry ON mcp_oauth_requests(expires_at);
        CREATE INDEX mcp_oauth_requests_session ON mcp_oauth_requests(session_digest);
        -- OAuth credentials have no manually presentable bearer. Existing digests remain valid.
        ALTER TABLE agent_credentials ALTER COLUMN token_digest DROP NOT NULL;
        CREATE TABLE mcp_oauth_grants (
            credential_id uuid PRIMARY KEY REFERENCES agent_credentials ON DELETE CASCADE,
            owner_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
            client_id uuid NOT NULL REFERENCES mcp_oauth_clients ON DELETE CASCADE,
            resource text NOT NULL,
            scopes text[] NOT NULL,
            redirect_uri text NOT NULL,
            code_challenge text NOT NULL,
            code_digest bytea UNIQUE CHECK (octet_length(code_digest) = 32),
            code_expires_at timestamptz NOT NULL DEFAULT now() + interval '5 minutes',
            access_digest bytea UNIQUE CHECK (octet_length(access_digest) = 32),
            access_expires_at timestamptz,
            refresh_digest bytea UNIQUE CHECK (octet_length(refresh_digest) = 32),
            refresh_expires_at timestamptz
        );
        CREATE TABLE mcp_oauth_spent_refresh (
            digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
            credential_id uuid NOT NULL REFERENCES mcp_oauth_grants ON DELETE CASCADE
        );
        CREATE INDEX mcp_oauth_spent_grant ON mcp_oauth_spent_refresh(credential_id);
        REVOKE ALL ON mcp_oauth_clients, mcp_oauth_requests, mcp_oauth_grants, mcp_oauth_spent_refresh FROM PUBLIC;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='aw_app') THEN
                GRANT SELECT, INSERT ON mcp_oauth_clients, mcp_oauth_spent_refresh TO aw_app;
                GRANT SELECT, INSERT, DELETE, UPDATE (login_digest, session_digest) ON mcp_oauth_requests TO aw_app;
                GRANT SELECT, INSERT, UPDATE (code_digest, scopes, access_digest, access_expires_at,
                    refresh_digest, refresh_expires_at) ON mcp_oauth_grants TO aw_app;
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        DROP TABLE mcp_oauth_spent_refresh, mcp_oauth_grants, mcp_oauth_requests, mcp_oauth_clients;
        DELETE FROM agent_credentials WHERE token_digest IS NULL;
        ALTER TABLE agent_credentials ALTER COLUMN token_digest SET NOT NULL;
    """)
