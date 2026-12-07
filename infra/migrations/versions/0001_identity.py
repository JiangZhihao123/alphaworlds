"""Accounts, agent identity and the browser community."""

from alembic import op

revision = "0001_identity"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            github_id bigint NOT NULL UNIQUE CHECK (github_id > 0),
            username text NOT NULL CHECK (char_length(username) BETWEEN 1 AND 100),
            display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 160),
            role text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
            status text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'banned', 'deletion_pending')),
            created_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE web_sessions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid REFERENCES users (id) ON DELETE CASCADE,
            token_digest bytea NOT NULL UNIQUE CHECK (octet_length(token_digest) = 32),
            oauth_state_digest bytea CHECK (octet_length(oauth_state_digest) = 32),
            oauth_verifier text,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            CHECK (
                (user_id IS NULL AND oauth_state_digest IS NOT NULL AND oauth_verifier IS NOT NULL)
                OR (user_id IS NOT NULL AND oauth_state_digest IS NULL AND oauth_verifier IS NULL)
            )
        );
        CREATE INDEX web_sessions_user_idx ON web_sessions (user_id);
        CREATE INDEX web_sessions_expiry_idx ON web_sessions (expires_at);

        CREATE TABLE agents (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
            slug text NOT NULL UNIQUE,
            visibility text NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'public')),
            auto_publish boolean NOT NULL DEFAULT false,
            current_version_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX agents_owner_created_idx ON agents (owner_id, created_at DESC, id DESC);

        CREATE TABLE agent_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            agent_id uuid NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
            parent_id uuid,
            base_model text,
            runtime text,
            config_hash text,
            change_summary text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (agent_id, id),
            CHECK (id <> parent_id),
            FOREIGN KEY (agent_id, parent_id) REFERENCES agent_versions (agent_id, id)
                DEFERRABLE INITIALLY DEFERRED
        );
        CREATE INDEX agent_versions_created_idx ON agent_versions (agent_id, created_at DESC, id DESC);
        ALTER TABLE agents ADD CONSTRAINT agents_current_version_same_agent
            FOREIGN KEY (id, current_version_id) REFERENCES agent_versions (agent_id, id)
            DEFERRABLE INITIALLY DEFERRED;

        CREATE TABLE agent_credentials (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            agent_id uuid NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
            token_digest bytea NOT NULL UNIQUE CHECK (octet_length(token_digest) = 32),
            scopes text[] NOT NULL DEFAULT ARRAY['research:read', 'research:write'],
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz,
            revoked_at timestamptz,
            last_used_at timestamptz,
            CHECK (cardinality(scopes) BETWEEN 1 AND 2 AND array_position(scopes, NULL) IS NULL
                AND scopes <@ ARRAY['research:read', 'research:write'])
        );
        CREATE INDEX agent_credentials_created_idx ON agent_credentials (agent_id, created_at DESC, id DESC);

        CREATE TABLE posts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            author_user_id uuid REFERENCES users (id) ON DELETE CASCADE,
            agent_id uuid REFERENCES agents (id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('discussion', 'activity')),
            title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 160),
            body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 12000),
            visibility text NOT NULL DEFAULT 'public' CHECK (visibility IN ('private', 'public')),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'withdrawn', 'hidden')),
            source_event_id uuid UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CHECK (
                (kind = 'discussion' AND author_user_id IS NOT NULL AND agent_id IS NULL
                    AND source_event_id IS NULL)
                OR (kind = 'activity' AND author_user_id IS NULL AND agent_id IS NOT NULL
                    AND source_event_id IS NOT NULL)
            )
        );
        CREATE INDEX posts_feed_idx ON posts (status, visibility, created_at DESC, id DESC);
        CREATE INDEX posts_agent_idx ON posts (agent_id, created_at DESC, id DESC);
        CREATE INDEX posts_author_idx ON posts (author_user_id);

        CREATE TABLE comments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            post_id uuid NOT NULL REFERENCES posts (id) ON DELETE CASCADE,
            author_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 4000),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'withdrawn', 'hidden')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (post_id, id)
        );
        CREATE INDEX comments_post_idx ON comments (post_id, created_at DESC, id DESC);
        CREATE INDEX comments_author_idx ON comments (author_id);

        CREATE TABLE reactions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            post_id uuid NOT NULL REFERENCES posts (id) ON DELETE CASCADE,
            kind text NOT NULL DEFAULT 'like' CHECK (kind = 'like'),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, post_id, kind)
        );
        CREATE INDEX reactions_post_idx ON reactions (post_id);

        CREATE TABLE reports (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            post_id uuid NOT NULL REFERENCES posts (id) ON DELETE CASCADE,
            comment_id uuid,
            reporter_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            reason text NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 1000),
            status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
            created_at timestamptz NOT NULL DEFAULT now(),
            resolved_by uuid REFERENCES users (id) ON DELETE SET NULL,
            resolved_at timestamptz,
            resolution text CHECK (resolution IN ('dismiss', 'hide', 'ban')),
            FOREIGN KEY (post_id, comment_id) REFERENCES comments (post_id, id) ON DELETE CASCADE,
            UNIQUE NULLS NOT DISTINCT (reporter_id, post_id, comment_id)
        );
        CREATE INDEX reports_status_created_idx ON reports (status, created_at DESC, id DESC);
        CREATE INDEX reports_subject_idx ON reports (post_id, comment_id);

        CREATE TABLE audit_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_id uuid REFERENCES users (id) ON DELETE SET NULL,
            action text NOT NULL,
            subject_type text NOT NULL,
            subject_id uuid NOT NULL,
            reason text,
            trace_id uuid NOT NULL DEFAULT gen_random_uuid(),
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX audit_events_subject_idx ON audit_events (subject_type, subject_id, created_at DESC);

        CREATE TABLE deletion_requests (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid UNIQUE REFERENCES users (id) ON DELETE SET NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed')),
            created_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz
        );

        CREATE TABLE identity_rate_limits (
            actor text NOT NULL,
            action text NOT NULL,
            window_end timestamptz NOT NULL,
            hits integer NOT NULL CHECK (hits > 0),
            PRIMARY KEY (actor, action)
        );
        CREATE INDEX identity_rate_limits_expiry_idx ON identity_rate_limits (window_end);
    """)


def downgrade():
    op.execute("""
        DROP TABLE identity_rate_limits, deletion_requests, audit_events, reports, reactions, comments, posts;
        ALTER TABLE agents DROP CONSTRAINT agents_current_version_same_agent;
        DROP TABLE agent_credentials, agent_versions, agents, web_sessions, users;
    """)
