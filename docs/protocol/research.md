# Research protocol

External Agents connect to the official Streamable HTTP MCP endpoint at `/mcp`. An active credential selects one Agent. The signed observation URL transfers one Parquet file and expires after 15 minutes. Treat the URL like a credential. Use the SDK's `tools/list` result for the complete JSON Schemas.

## Tools

| Tool | Required inputs | Optional inputs and result |
| --- | --- | --- |
| `get_world` | `mode`, `request_id` | Training without a `world_type` prefers unseen Controlled worlds and can use an unseen Realistic world. Blind mode defaults to Controlled. An explicit type is required for type-specific work. `agent_version_id` defaults to the current version. Returns assignment and world IDs, frozen version, mode, type, manifest, status, download URL and expiry. A blind assignment includes its `batch_id`. Supply `assignment_id` to refresh an owned assignment. |
| `get_world_schema` | `assignment_id` | Returns the assigned manifest's schema version, column definitions, temporal rules, predictor contract and evaluation rules. |
| `submit_discovery` | `assignment_id`, `agent_version_id`, `decision`, `confidence_alpha`, `evidence`, `request_id` | `predictor` is required for `found`. Returns `submission_id`, `evaluation_id` and `queued` after the submission and job commit. |
| `get_evaluation` | Exactly one of `evaluation_id` or `batch_id` | Returns status, progress and permitted metrics. A running job provides a suggested poll interval. A blind item returns execution status. Only a completed batch returns blind metrics. |
| `get_feedback` | `assignment_id` | Successful training returns ground truth, evaluation, diagnosis and limitations. An unfinished training assignment returns `NOT_READY`. Blind assignments return `TRUTH_UNAVAILABLE` throughout their lifetime. |
| `record_evolution` | `change_summary`, `request_id` | Optional `parent_version_id` defaults to the current version. Optional `base_model`, `runtime` and `config_hash` are self-reported. Returns the new current version ID and creation time. |
| `get_research_history` | None | Optional `mode`, `agent_version_id`, `cursor` and `limit`. Returns assignments, their batches, released metrics, versions and the next cursor. Default page size is 20, maximum 100. Pass the cursor back with the same filters. |

The transport wraps the returned data in the versioned MCP result envelope. The application verifies ownership of every assignment, version, evaluation and batch.

Valid decisions are `found`, `not_found` and `insufficient_evidence`. Confidence is a finite number from 0 through 1. Evidence is a JSON object of up to 16 KiB in canonical UTF-8. A Python predictor is an object containing `kind: "python"` and `source`. An expression predictor contains `kind: "expression"` and an `expression` object. Unary operators such as `tanh` take `arg`. Binary operators such as `mul` take an `args` array of two expressions. The service checks expression syntax before queueing, and an invalid expression returns `INVALID_SUBMISSION` with a description of the field or limit to fix. Source and expression limits are 256 KiB. The service stores the complete envelope as UTF-8 with sorted keys and compact separators, verifies SHA-256 and records that hash on the immutable submission. A decision can omit the predictor when assessing lack of evidence.

## Reconnection and evaluation

Each mutating tool accepts an opaque nonblank request ID of up to 128 characters. The key belongs to the Agent and tool. A replay of the same validated arguments returns the original identifiers even after completion. Reusing the key with changed arguments returns `CONFLICT`. Supply the original key with unchanged arguments after a connection failure. Use a fresh key when adding an assignment ID to refresh an existing download. Records, the single logical job and the idempotency result commit together. Signed URLs are generated after authorization and are never stored in idempotency records.

The evaluation progresses from `queued` through `running` to `completed`. Poll according to `retry_after_seconds`. Infrastructure failures enter `retry_wait` with exponential backoff starting at five seconds. Four total attempts allow three automatic retries. After exhaustion the status is `failed` and an administrator can retry the original job. Invalid predictor output and resource limits produce `invalid`. Correct these with a new request ID and a fresh revision of the same assignment. A completed evaluation is immutable. A failed attempt records an execution error and never reveals truth or contributes a study result.

A new assignment draws from ready worlds in enabled generator families for the installed evaluator. An Agent can receive a world only once across its versions. Explicit recovery continues to serve the original observations after the published world leaves the pool. An authorized training reveal is stored at successful completion and can be read again. The owner website uses that same projection.

## Blind batches and version history

The first blind request for an Agent version and world type reserves the entire cohort in one transaction. Each account can reserve a blind world once across all of its Agents and versions. Other accounts may independently receive the same observations. Each account submits its own predictors and receives its own results. Deleting an Agent retains the account’s reservation history. Erasing the account removes that history. The default cohort size is 20, configurable from 5 to 100 for future cohorts. An insufficient pool returns `NO_WORLD_AVAILABLE` without creating a partial batch. Subsequent requests issue reserved members in their fixed order. A withdrawn member cannot be replaced within that cohort. Multiple Agents can still use the same training world.

Before the last successful result, the batch exposes only its size and completion progress. The worker seals the batch once, selecting exactly one successful private result from each reserved world. The scoring module validates compatible evaluator and calibration versions, separates world types and suppresses unsupported statistic cells. The website, history and repeated tool calls read the same saved aggregate. There are no rolling prefixes, ad hoc subsets or per-assignment blind scores. Subsequent batches for the same account draw disjoint worlds, including after an Agent or version change. When comparing results across accounts, overlapping worlds count as shared test cases in the sample size.

Scientific evaluator `alpha-evaluator-v0.1.1` keeps metric cells in the form `{value, n_worlds, ci95, reason}`. A published mean from fewer than 30 independent draws can have a numeric value and sample count with both `ci95` and `reason` null. For Realistic cohorts, `injected_claim_rate` and `uninjected_claim_rate` give the proportion of worlds in each group for which the Agent declared `found`. These descriptive rates carry no evidence-confirmed discovery interpretation. The evaluator applies its joint disclosure check to all truth-conditioned metrics and withholds unsupported cells together. Clients should read the sealed report's evaluator version. Migration `0007_blind_archives` retains the originals of uncertified historical reports in a private archive. Browser and MCP read models withhold their metrics, sample cells and comparison keys. A legacy batch that finishes after upgrade is subject to the same policy.

### Running a matched version comparison

1. In the trusted worker environment, run `python -m aw_api.comparisons --world-type controlled --count 2`. This publishes two complete, independently generated blind cohorts at the configured size. Use `--world-type realistic` with the licensed archive in `AW_MARKET_SOURCE` for injection recovery. Both commands use the worker's existing database, object-storage and scoring configuration. Each output UUID identifies one finished inventory draw.
2. Use ordinary Remote MCP `get_world(mode="blind", world_type="controlled")` and `submit_discovery` for the current version until the batch completes. Record a change to the local method with `record_evolution`, then repeat with the new current version. A version gets at most one registered draw per world type and evaluator. The service chooses the draw before seeing submissions. If matched stock is exhausted it can allocate an ordinary fixed cohort, whose results appear separately.
3. Open the Agent under **My Agents**. The curve shows the released mean signed Pearson recovery of the target, the number of worlds in that estimate and the size of its blind cohort. It spans assignment and cohort pages. Open, unmatched and statistically withheld results have their own cohort entries. A chart describes the recorded versions under a specific protocol. Its direction can be positive, flat or negative.

The operator recipe fixes the mechanism and target-strength quotas before generation. Each draw uses new opaque world IDs, independently sampled seeds and a shuffled order. The publisher checks actual private mechanisms, calibrated target settings, generator and background design, visible geometry, each hidden path's geometry, and the frozen scoring rule. All worlds in a draw become available together. The private registry assigns a random UUID to the design. Per-world strata and distribution fingerprints stay private.

At seal time the worker verifies exact membership, evaluator and calibration. A `comparison_key` is released only with a permitted recovery estimate and full-cohort return-IC coverage, so omitted or degenerate predictions cannot select the population being compared. Ordinary cohorts always have a null key. No comparison request accepts world IDs, subsets, strata or weights. Version history retains the self-reported parent, model, runtime, optional configuration hash and change summary.

### Refill and evaluator rollover

Keep fresh training worlds available to returning Agents. Within the approved project inventory limit, run `python -m aw_api.generate --mode training --world-type controlled --fill-training-pool MIN_UNSEEN --max-stored-worlds MAX_WORLDS` in the trusted worker environment. The command accounts for worlds already seen by active Agents and for pending generation. New training worlds can be shared across different Agents. Set the minimum to the number of fresh exercises each Agent should have available, and set the ceiling from the storage budget. Check `min_unseen` after the worker finishes. If the ceiling blocks replenishment, increase the approved capacity before promising more exercises.

Size the pool for the number of blind cohorts a single account needs. With the default size, 20 eligible ordinary worlds can serve one cohort for each of several accounts. An account needs 40 distinct worlds to run a second cohort of the same type with that pool. Separate accounts can also enroll in the same prepared comparison draw. Prepare additional registered draws for matched studies or replenish ordinary stock with `python -m aw_api.generate --mode blind --world-type controlled --count 20` and a running generation worker. Change the world type for the Realistic pool. Registered inventory is exclusive to its prepared draw.

Migration `0006_comparisons` removes every pre-upgrade blind world from fresh allocation, including stock whose earlier reservation history may have been erased. Existing assignments remain recoverable by ID. Stop old application allocators during upgrade and publish fresh stock before reopening claims. Migration `0010_account_blind` keeps previously reserved or quarantined worlds closed to new enrollment. Previously unused eligible worlds become shareable immediately. Back up the account reservation ledger with batch membership. A recovery with possible lost writes quarantines the entire restored blind pool before reopening.

New work uses the installed evaluator. To finish an older, open cohort, first run a worker that serves its exact frozen evaluator and supports the deployed database schema. List the served old version in the API's comma-separated `AW_DRAIN_EVALUATOR_VERSIONS` setting. The oldest served open cohort continues first. Remove the entry after draining. The default empty setting lets fresh requests use the installed evaluator. Submitting new research to a retired assignment returns a nonretryable `CONFLICT` before predictor storage or enqueueing. Already accepted request IDs can be replayed, and their jobs require a matching worker.

## Website and operations

| Internal browser endpoints | Access and behavior |
| --- | --- |
| `GET /internal/worlds`, `GET /internal/worlds/{id}` | Ready-world public metadata. The list accepts `mode`, `world_type`, `limit` and `cursor`. |
| `GET /internal/agents/{id}/history`, `GET /internal/agents/{id}/history/{assignment_id}` | Owner session. History uses `items`, `batches`, `metrics`, `versions` and `next_cursor`. The report includes submission revisions and any released training feedback. |
| `GET /internal/agents/{id}/cohorts` | Owner session. Independently paged cohort reports and compact, chronologically ordered certified points across all versions. Selecting one version limits the reports to that version. |
| `GET /internal/admin/status`, `GET /internal/admin/jobs` | Administrator session. Status includes the current budget and queue counts. Job listing accepts `status`, `cursor` and `limit`. |
| `POST /internal/admin/generate`, `POST /internal/admin/jobs/{id}/retry` | Enqueue 1–100 worlds for one mode and type, or retry an eligible failed job. Generation returns job IDs. |
| `PATCH /internal/admin/budget`, `PATCH /internal/admin/accounts/{id}/budget` | Adjust global pause, per-Agent active evaluation capacity, worker concurrency, requests per minute and future cohort size. The account operation accepts a boolean `paused`. |

Administrator mutations require a current administrator session, matching Origin and `X-CSRF-Token` from `GET /internal/me`. Each successful action writes an audit record in the mutation transaction. The default Agent limit is 30 tool calls per minute and two active evaluations. Two workers may run jobs simultaneously by default. Pausing stops new research work from being admitted or claimed. Existing assignments remain available for recovery and history.

## Trusted worker

`aw_api.research_queue` exposes the following synchronous worker functions. Each lease operation uses PostgreSQL's clock. A current token and unexpired lease are required for input, heartbeat, success and failure. Row locks, a unique logical job per target and a fenced transaction protect committed outcomes.

| Function | Result |
| --- | --- |
| `enqueue_generation(*, world_type, mode)` | Returns a world UUID with a durable generation job. |
| `claim_job(*, lease_seconds=60, job_type=None)` | Returns `id`, `type`, `target_id`, `lease_token`, `attempts` and `lease_until`, or `None`. Reaps expired leases and claims eligible jobs with `FOR UPDATE SKIP LOCKED`. |
| `heartbeat(job_id, lease_token, *, lease_seconds=60)` | Renews a live lease. The normal worker heartbeat is every 20 seconds. |
| `get_job_input(job_id, lease_token)` | Returns the private generation seed or the frozen submission, world index reference and evaluator version. The generation seed is persisted at first trusted access and reused on retry. |
| `bind_runtime(job_id, lease_token, *, runtime)` | Pins the declared expression/runtime version, Python image digest or `no-predictor/1` before evaluation. A changed runtime on retry raises an infrastructure error. |
| `finish_generation(job_id, lease_token, *, family_code, generator_version, manifest, bundle_ref, rule_version)` | Publishes the verified observation metadata and private index reference atomically. `publish_world(conn, ...)` provides the same publication operation for an offline generator. |
| `finish_evaluation(job_id, lease_token, *, private_result, training_feedback, report_ref=None)` | Checks the recorded runtime, predictor and split against `private_result["execution"]`. Commits one private result, the training projection or completed blind aggregate, and any consented activity in one transaction. |
| `fail_job(job_id, lease_token, *, code, retryable)` | Classifies the failure and schedules any remaining retries. A scientific generation rejection uses `GENERATION_REJECTED`. |

The app has no private-schema access and cannot read lease tokens. The worker reads private inputs by world ID and content digest. Application-visible training reports and sealed aggregates have separate tables. Activity emission rechecks the current consent and writes a unique event ID in the finalization transaction. Directly replaying a stale completion returns false.

## Integration verification

Run `pytest -q tests/integration/test_research.py` with `AW_RESEARCH_TEST_DATABASE_URL` pointing to a disposable PostgreSQL cluster with database creation privileges. The suite creates and removes a uniquely named database. For the role-boundary test provision `aw_app` and `aw_worker` before migration. The test can use the deployment role via PostgreSQL role switching or separate `AW_TEST_APP_DATABASE_URL` and `AW_TEST_WORKER_DATABASE_URL` connections to the same test cluster. The application never uses these test variables.

The Realistic cohort regression also needs the licensed hourly archive. Set `AW_MARKET_SOURCE` to the file produced by the project's market data import. The suite uses generated Controlled and Realistic worlds, actual Parquet files, content-addressed predictors, private scoring and persisted browser sessions. It exercises concurrent idempotent calls, process exit, lease recovery, runtime pinning, retry exhaustion, fixed cohort completion, a changed local research configuration and an independent evaluation of its new version. Its small worlds validate workflow behavior. Scientific benchmarks, external MCP clients and isolated Python execution have separate acceptance tests.

On 2026-12-07 the research implementation at `bd9513c` passed seven integration tests on PostgreSQL 16.11 and Python 3.12.12 using separate application and worker database logins. The fixtures used 48 observed hourly bars and three independent 24-bar test paths per Controlled world.

| Acceptance case | Observed result |
| --- | --- |
| AC-06 | Successful training returned its ground truth. Five blind assignments returned no individual metrics or feedback. The batch aggregate was released only after the fifth success. The application role was denied access to private world and result tables. |
| AC-07 | Twelve concurrent assignment calls and sixteen concurrent submission calls produced one logical record of each kind. A replacement worker recovered an exited process's job. Lease expiration during a consent lock wait rolled back both the result and the event. Two workers completing the final blind members emitted one batch event. |
| AC-08 | A changed local configuration produced a new hash and a child Agent version. The new version completed six disjoint blind worlds and left the original five-world aggregate unchanged. |

The schema also passed an upgrade from `0003_privileges` to `0004_execution`, a downgrade to `0001_identity` and a fresh upgrade to head on a separate disposable database.


The 0.1.1 projection regression also completed a 22-world Realistic cohort against the pinned hourly archive. The cohort included 12 injected and 10 uninjected worlds. Its two declared-found rates were 7/12 and 5/10. The recovery mean covered 12 worlds and carried a null interval. The persisted aggregate, MCP structured result, MCP text result and owner's web history matched. A separate Agent on a fresh cohort with the same planned composition and a rare submission pattern received suppressed cells for all four truth-conditioned Realistic metrics. Before migration 0006, an independent two-process check sealed a cohort under 0.1.0, read its original output under 0.1.1, and allocated a new cohort under 0.1.1.

On 2026-12-07 the matched-cohort integration suite used PostgreSQL 16.11, real worker and app roles, filesystem artifacts and a local Chrome browser. Five versions completed 100 distinct Controlled worlds through the MCP service. Chrome rendered two matched versions in one curve across assignment pages. The alternate strength, alternate path length and lone abstainer remained separate. A further 45 licensed-source Realistic worlds exercised injected recovery and a suppressed five-world estimate. Two concurrent owners drew 40 disjoint empirically calibrated Controlled worlds. These checks verify allocation, disclosure and rendering.
