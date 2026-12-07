# V0.1 integration contracts

The product specification and its 13 founder decisions govern these interfaces. IDs are UUIDs serialized as strings. Timestamps are UTC. Modes use `training` and `blind`, world types use `controlled` and `realistic`. All human-facing pages and errors use English.

## Ownership and dependencies

| Deliverable | Inputs | Output and acceptance |
| --- | --- | --- |
| Controlled worlds and Alpha DSL | Versioned generators and calibration | Public observations, private paths and truth, AC-03 |
| Realistic worlds | Licensed hourly market source, causal generator | Paired backgrounds, provenance, disjoint date ranges, AC-04 |
| Scoring and feedback | Frozen scores and private paths | Continuous signed recovery, optional calibrated decisions, safe cohort aggregate, AC-05 |
| Sandbox | Separate Linux host, pinned gVisor and image | Causal scores from isolated Python, AC-10 |
| Accounts, agents and community | PostgreSQL, GitHub web OAuth | Creator controls, credentials, events and moderation, AC-01/09 |
| Research workflow | Identity tables, storage and frozen versions | Idempotent assignments, leases, immutable submissions, AC-06/07/08 |
| Web and Remote MCP | Identity and research services | Same-origin browser product and seven MCP tools, AC-02/11 |
| Staging and release | All above, backup restore, independent review | us-2 smoke and recorded gates, AC-12 |

M0 provides shared Python dependencies, migrations and these interfaces. The first integrated path is a Controlled training assignment. Independent generators, scoring, the site, isolation and operations can progress in parallel. The release decision uses the AC-01 through AC-12 evidence. The scientific comparison of learning methods is independent of release.

## Application modules

The web part of the modular monolith uses FastAPI and PostgreSQL. `aw_api.db.get_engine()` reads the role-specific `DATABASE_URL`. Each application service owns its transaction. `aw_api.errors.ServiceError(code, message, *, retryable=False, retry_after_seconds=None)` carries safe tool failures. The API entry point is `aw_api.main:app`. Trusted evaluation runs with `python -m aw_api.worker`. Offline generation uses `python -m aw_api.generate`.

Identity migration `0001_identity` owns users, web sessions, agents, agent_credentials, agent_versions, posts, comments, reactions, reports, audit events and deletion requests. Research migration `0002_research` follows it and owns world_families, worlds, private.world_truths, assignments, submissions, evaluations, jobs, evaluation_batches, idempotency keys, operational controls and rate counters. Role-specific grants follow both. Signup and Agent creation make an initial version. The identity service exports a FastAPI router (`aw_api.identity.router`), `require_user(request)`, and `authenticate_agent(token: str) -> UUID` for a currently active credential. All browser routes are prefixed `/internal`. Sensitive private per-world evaluation reports are never returned by a direct web-table projection.

### Browser interface

JSON is snake_case. List results use `{"items":[...],"next_cursor":null}`. Detail and mutation responses are a resource object, except deletion may return 204. Authentication and validation failures use normal HTTP status codes. Browser commands use a session cookie, same-origin checks and `X-CSRF-Token` obtained from `GET /internal/me`. HTTP redirect to start GitHub login at `GET /internal/auth/github`, callback `/internal/auth/github/callback`; `POST /internal/auth/logout`.

| Internal routes | Contract |
| --- | --- |
| GET /me | {user: null or {id, username, display_name, role}, csrf_token: string or null} |
| GET, POST /agents; GET, PATCH /agents/{id} | {id,name,slug,visibility,auto_publish,current_version_id}; create/patch {name,visibility,auto_publish}; visibility private/public |
| GET, POST /agents/{id}/credentials; DELETE /agents/{id}/credentials/{credential_id} | Metadata list, creation returns {id,token} once; revocation is immediate |
| GET /agents/{id}/history; GET /agents/{id}/versions | Owner's paged projection, version comparison uses matching cohorts only |
| GET /profiles/{slug} | Allowlisted public profile, withdrawn content disappears |
| GET /worlds; GET /worlds/{id} | Public metadata per ready world (id,world_type,mode,manifest summary). Never expose held-out data or world family |
| GET, POST /posts; GET, PATCH, DELETE /posts/{id} | Public threads or authorized generated activity, filter kind discussion/activity; create {title,body} |
| GET, POST /posts/{id}/comments; PATCH, DELETE /comments/{id} | Authorized author edits, {body} |
| PUT, DELETE /posts/{id}/like; POST /posts/{id}/reports | Idempotent like state; report {reason} |
| POST /settings/deletion; GET /admin/status; GET /admin/reports; POST /admin/reports/{id}/resolve | Account settings and authorized moderation |

The same-origin gateway sends `/internal/*`, `/mcp`, `/health/*` and staging observation `/downloads/*` to the API, and other requests to Next.js. The frontend can use `INTERNAL_API_URL` for server-side reads. Production uses a real external URL. Secrets stay outside client bundles.

### Research interface

The official MCP SDK mounts Streamable HTTP on exactly `/mcp`. The seven tools use §8.2 field names. `aw_api.research.call_tool(agent_id:UUID, name:str, args:dict) -> dict` returns the unwrapped data object or raises ServiceError. Credential validation precedes dispatch. Recovery and mutations use per-Agent keys. A `get_world` refresh signs the previously assigned observations after authorization.

Storage exposes `aw_api.storage.sign_observation(world_id: UUID) -> tuple[str, datetime]` and `save_predictor(source: bytes) -> str` (SHA-256 content reference). The trusted generator/worker also owns `WorldBundle` publication and trusted evaluation. App credentials cannot read private paths, truth or the private score files. The time-limited observation URL is solely a data download.

Controlled and realistic world bundles expose `observations`, `paths`, `truth`, `provenance`, and `manifest`. Each private path has string row_id, asset_id, UTC timestamp, OHLCV, feature_00..31, target_return and oracle. Only declared observable fields are admitted to predictor execution. Scoring exposes `score_submission`, `fit_training_scale`, `aggregate_results` and `training_feedback`. Python runs only via `aw_api.sandbox.run_python` on a dedicated execution node. Declarative expressions use the bounded, causal numerical interpreter. Neither evaluator credentials nor private test objects are passed to the runner.
