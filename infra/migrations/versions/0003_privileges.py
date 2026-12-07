"""Separate the application, trusted worker and schema owner's PostgreSQL capabilities."""

import os

from alembic import op
from sqlalchemy import text

revision = "0003_privileges"
down_revision = "0002_research"
branch_labels = None
depends_on = None


APP_GRANTS = """
GRANT USAGE ON SCHEMA public TO aw_app;
GRANT SELECT ON alembic_version TO aw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON web_sessions, reactions, identity_rate_limits TO aw_app;
GRANT SELECT, INSERT, UPDATE ON agents, posts, comments, reports TO aw_app;
GRANT SELECT, INSERT (github_id,username,display_name), UPDATE (username,display_name,status) ON users TO aw_app;
GRANT SELECT, INSERT, UPDATE (revoked_at,last_used_at) ON agent_credentials TO aw_app;
GRANT SELECT, INSERT ON agent_versions, audit_events, deletion_requests TO aw_app;
GRANT SELECT (id,enabled) ON world_families TO aw_app;
GRANT SELECT (id,world_type,mode,status,manifest,family_id,rule_version,created_at),
      INSERT (world_type,mode,status), UPDATE (status) ON worlds TO aw_app;
GRANT SELECT, INSERT, UPDATE (status) ON assignments TO aw_app;
GRANT SELECT, INSERT ON submissions, batch_members, idempotency_keys TO aw_app;
GRANT SELECT, INSERT, UPDATE (status,error_code) ON evaluations TO aw_app;
GRANT SELECT ON training_reports TO aw_app;
GRANT SELECT, INSERT (agent_id,agent_version_id,world_type,evaluator_version,target_count)
      ON evaluation_batches TO aw_app;
GRANT SELECT (id,type,target_id,status,attempts,max_attempts,manual_retries,last_error,created_at,updated_at,next_run_at),
      INSERT (type,target_id), UPDATE (status,attempts,manual_retries,last_error,next_run_at,updated_at)
      ON jobs TO aw_app;
GRANT SELECT, UPDATE (paused,agent_concurrency,worker_concurrency,requests_per_minute,cohort_size)
      ON research_controls TO aw_app;
GRANT SELECT, INSERT, UPDATE ON research_account_controls, research_rate_counters TO aw_app;
"""


WORKER_GRANTS = """
GRANT USAGE ON SCHEMA public, private TO aw_worker;
GRANT SELECT ON alembic_version, submissions, batch_members, research_controls,
                research_account_controls TO aw_worker;
GRANT SELECT (id,status) ON users TO aw_worker;
GRANT SELECT (id,owner_id,visibility,auto_publish), UPDATE (updated_at) ON agents TO aw_worker;
GRANT INSERT (agent_id,kind,title,body,source_event_id), SELECT (id,source_event_id) ON posts TO aw_worker;
GRANT INSERT (id,action,subject_type,subject_id), SELECT (id) ON audit_events TO aw_worker;
GRANT SELECT, INSERT, UPDATE ON worlds, jobs, world_families TO aw_worker;
GRANT SELECT, UPDATE (status,revealed_at) ON assignments TO aw_worker;
GRANT SELECT, UPDATE (status,error_code,completed_at) ON evaluations TO aw_worker;
GRANT SELECT, UPDATE (status,metrics,completed_at) ON evaluation_batches TO aw_worker;
GRANT SELECT, INSERT ON training_reports, private.evaluation_results, private.world_truths,
                        private.generation_inputs TO aw_worker;
"""


def upgrade():
    db = op.get_bind()
    roles = set(db.scalars(text(
        "SELECT rolname FROM pg_roles WHERE rolname IN ('aw_app','aw_worker','aw_migrate')"
    )))
    if os.getenv("AW_ENV") in ("production", "staging") and roles != {"aw_app", "aw_worker", "aw_migrate"}:
        raise RuntimeError("Provision distinct AlphaWorlds database roles before migrating staging or production.")
    op.execute("REVOKE ALL ON SCHEMA private FROM PUBLIC")
    if "aw_app" in roles:
        op.execute(APP_GRANTS)
    if "aw_worker" in roles:
        op.execute(WORKER_GRANTS)


def downgrade():
    db = op.get_bind()
    for role in ("aw_worker", "aw_app"):
        if db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}):
            # Use the original GRANT lists so columns granted separately are revoked too.
            changes = WORKER_GRANTS if role == "aw_worker" else APP_GRANTS
            op.execute(changes.replace("GRANT ", "REVOKE ").replace(f" TO {role}", f" FROM {role}"))
