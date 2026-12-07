"""Versioned worlds, research records, durable evaluation and isolated private results."""

from alembic import op

revision = "0002_research"
down_revision = "0001_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE SCHEMA private;
        REVOKE ALL ON SCHEMA private FROM PUBLIC;

        CREATE TABLE world_families (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            code text NOT NULL, generator_version text NOT NULL,
            split_domain text NOT NULL CHECK (split_domain IN ('training','blind')),
            world_type text NOT NULL CHECK (world_type IN ('controlled','realistic')),
            enabled boolean NOT NULL DEFAULT true,
            UNIQUE (code,generator_version,split_domain,world_type),
            UNIQUE (id,split_domain,world_type)
        );
        CREATE TABLE worlds (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            family_id uuid, world_type text NOT NULL CHECK (world_type IN ('controlled','realistic')),
            mode text NOT NULL CHECK (mode IN ('training','blind')),
            status text NOT NULL CHECK (status IN ('generating','validating','ready','rejected','retired')),
            manifest jsonb, obs_hash text CHECK (obs_hash ~ '^[0-9a-f]{64}$'),
            rule_version text, created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (family_id,mode,world_type) REFERENCES world_families(id,split_domain,world_type),
            CHECK (status NOT IN ('ready','retired') OR
                (family_id IS NOT NULL AND manifest IS NOT NULL AND jsonb_typeof(manifest)='object'
                 AND obs_hash IS NOT NULL AND rule_version IS NOT NULL)),
            UNIQUE (id,mode,world_type,rule_version)
        );
        CREATE INDEX worlds_ready_pool ON worlds(mode,world_type,rule_version,id) WHERE status='ready';
        CREATE TABLE private.world_truths (
            world_id uuid PRIMARY KEY REFERENCES worlds(id) ON DELETE CASCADE,
            bundle_ref text NOT NULL CHECK (bundle_ref ~ '^[0-9a-f]{64}$')
        );

        CREATE TABLE evaluation_batches (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            agent_id uuid NOT NULL, agent_version_id uuid NOT NULL,
            world_type text NOT NULL CHECK (world_type IN ('controlled','realistic')),
            evaluator_version text NOT NULL,
            target_count integer NOT NULL CHECK (target_count BETWEEN 5 AND 100),
            status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','completed')),
            metrics jsonb, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
            FOREIGN KEY (agent_id,agent_version_id) REFERENCES agent_versions(agent_id,id) ON DELETE CASCADE,
            UNIQUE (id,agent_id), UNIQUE (id,agent_id,agent_version_id,world_type,evaluator_version),
            CHECK ((status='open' AND metrics IS NULL AND completed_at IS NULL) OR
                   (status='completed' AND metrics IS NOT NULL AND completed_at IS NOT NULL))
        );
        CREATE UNIQUE INDEX one_open_batch ON evaluation_batches
            (agent_id,agent_version_id,world_type,evaluator_version) WHERE status='open';
        CREATE TABLE batch_members (
            batch_id uuid NOT NULL, agent_id uuid NOT NULL,
            world_id uuid NOT NULL REFERENCES worlds(id),
            slot integer NOT NULL CHECK (slot >= 1),
            PRIMARY KEY (batch_id,slot), UNIQUE (agent_id,world_id), UNIQUE (batch_id,agent_id,world_id),
            FOREIGN KEY (batch_id,agent_id) REFERENCES evaluation_batches(id,agent_id) ON DELETE CASCADE
        );
        CREATE TABLE assignments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            agent_id uuid NOT NULL, agent_version_id uuid NOT NULL,
            world_id uuid NOT NULL, world_type text NOT NULL, mode text NOT NULL,
            evaluator_version text NOT NULL, batch_id uuid,
            status text NOT NULL DEFAULT 'assigned' CHECK (status IN
                ('assigned','submitted','evaluating','completed','invalid','failed_retryable')),
            created_at timestamptz NOT NULL DEFAULT now(), revealed_at timestamptz,
            FOREIGN KEY (agent_id,agent_version_id) REFERENCES agent_versions(agent_id,id) ON DELETE CASCADE,
            FOREIGN KEY (world_id,mode,world_type,evaluator_version) REFERENCES worlds(id,mode,world_type,rule_version),
            FOREIGN KEY (batch_id,agent_id,agent_version_id,world_type,evaluator_version)
                REFERENCES evaluation_batches(id,agent_id,agent_version_id,world_type,evaluator_version) ON DELETE CASCADE,
            FOREIGN KEY (batch_id,agent_id,world_id)
                REFERENCES batch_members(batch_id,agent_id,world_id) ON DELETE CASCADE,
            UNIQUE (agent_id,world_id), UNIQUE (id,mode,evaluator_version),
            CHECK ((mode='blind') = (batch_id IS NOT NULL)),
            CHECK ((revealed_at IS NOT NULL) = (mode='training' AND status='completed'))
        );
        CREATE INDEX assignment_history ON assignments(agent_id,created_at DESC,id DESC);
        CREATE INDEX assignment_batch ON assignments(batch_id) WHERE batch_id IS NOT NULL;

        CREATE TABLE submissions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            assignment_id uuid NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
            revision integer NOT NULL CHECK (revision > 0),
            decision text NOT NULL CHECK (decision IN ('found','not_found','insufficient_evidence')),
            confidence_alpha double precision NOT NULL CHECK (confidence_alpha BETWEEN 0 AND 1),
            predictor_hash text CHECK (predictor_hash ~ '^[0-9a-f]{64}$'),
            evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='object'), request_id text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (decision <> 'found' OR predictor_hash IS NOT NULL),
            UNIQUE (assignment_id,revision), UNIQUE (id,assignment_id)
        );
        CREATE TABLE evaluations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            submission_id uuid NOT NULL, assignment_id uuid NOT NULL, mode text NOT NULL,
            evaluator_version text NOT NULL,
            status text NOT NULL DEFAULT 'queued' CHECK (status IN
                ('queued','running','retry_wait','completed','invalid','failed')),
            error_code text CHECK (error_code IN ('INVALID_SUBMISSION','RESOURCE_LIMIT','INTERNAL_RETRYABLE')),
            created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
            FOREIGN KEY (submission_id,assignment_id) REFERENCES submissions(id,assignment_id) ON DELETE CASCADE,
            FOREIGN KEY (assignment_id,mode,evaluator_version) REFERENCES assignments(id,mode,evaluator_version)
                ON DELETE CASCADE,
            UNIQUE (submission_id,evaluator_version), UNIQUE (id,assignment_id,mode),
            CHECK ((status='completed') = (completed_at IS NOT NULL))
        );
        CREATE UNIQUE INDEX one_success_per_assignment ON evaluations(assignment_id) WHERE status='completed';
        CREATE INDEX evaluations_status ON evaluations(status,created_at);
        CREATE TABLE training_reports (
            evaluation_id uuid PRIMARY KEY, assignment_id uuid NOT NULL UNIQUE,
            mode text NOT NULL DEFAULT 'training' CHECK (mode='training'),
            feedback jsonb NOT NULL CHECK (jsonb_typeof(feedback)='object'),
            FOREIGN KEY (evaluation_id,assignment_id,mode) REFERENCES evaluations(id,assignment_id,mode)
                ON DELETE CASCADE
        );
        CREATE TABLE private.evaluation_results (
            evaluation_id uuid PRIMARY KEY REFERENCES evaluations(id) ON DELETE CASCADE,
            result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
            report_ref text
        );

        CREATE TABLE jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            type text NOT NULL CHECK (type IN ('evaluate','generate')),
            target_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'queued' CHECK (status IN
                ('queued','running','retry_wait','succeeded','failed','cancelled')),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts integer NOT NULL DEFAULT 4 CHECK (max_attempts >= 1 AND attempts <= max_attempts),
            manual_retries integer NOT NULL DEFAULT 0,
            lease_token uuid, lease_until timestamptz,
            next_run_at timestamptz NOT NULL DEFAULT now(), last_error text,
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (type,target_id),
            CHECK ((lease_token IS NOT NULL) = (status='running')),
            CHECK ((lease_until IS NOT NULL) = (status='running'))
        );
        CREATE INDEX jobs_runnable ON jobs(next_run_at,created_at,id) WHERE status IN ('queued','retry_wait');
        CREATE INDEX jobs_expired ON jobs(lease_until) WHERE status='running';
        CREATE TABLE private.generation_inputs (
            job_id uuid PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            seed bigint NOT NULL CHECK (seed >= 0)
        );

        CREATE TABLE idempotency_keys (
            agent_id uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
            tool text NOT NULL, key text NOT NULL, payload_hash bytea NOT NULL CHECK (octet_length(payload_hash)=32),
            result jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (agent_id,tool,key)
        );
        CREATE TABLE research_controls (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            paused boolean NOT NULL DEFAULT false,
            agent_concurrency integer NOT NULL DEFAULT 2 CHECK (agent_concurrency BETWEEN 1 AND 100),
            worker_concurrency integer NOT NULL DEFAULT 2 CHECK (worker_concurrency BETWEEN 1 AND 100),
            requests_per_minute integer NOT NULL DEFAULT 30 CHECK (requests_per_minute BETWEEN 1 AND 10000),
            cohort_size integer NOT NULL DEFAULT 20 CHECK (cohort_size BETWEEN 5 AND 100)
        );
        INSERT INTO research_controls(singleton) VALUES (true);
        CREATE TABLE research_account_controls (
            owner_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, paused boolean NOT NULL
        );
        CREATE TABLE research_rate_counters (
            agent_id uuid PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
            window_start timestamptz NOT NULL, calls integer NOT NULL CHECK (calls > 0)
        );
    """)


def downgrade():
    op.execute("""
        DROP TABLE research_rate_counters,research_account_controls,research_controls,idempotency_keys,
            private.generation_inputs,jobs,private.evaluation_results,training_reports,evaluations,
            submissions,assignments,batch_members,evaluation_batches,private.world_truths,worlds,world_families;
        DROP SCHEMA private;
    """)
