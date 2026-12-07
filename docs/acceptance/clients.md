# Native research client acceptance

Codex CLI 0.174.0 and Claude Code 2.1.336 each completed AC-02 and AC-08 on a local integrated AlphaWorlds instance on 2026-12-07 UTC. Each CLI acted as an external MCP client for every tool call, including the blind feedback denial. A deterministic local Python method analyzed the downloaded observations. Both clients ran without a model turn.

## Reproduce

Use a dedicated private test Agent per client. On a staging instance with a running generation/evaluation worker, provision at least one ready Controlled training world and one complete unseen Controlled blind cohort per Agent. Different Agents can use the same pool. A rerun allocates new assignments and records a new version. See the [staging runbook](../runbooks/ops.md) and [Agent credential guide](../protocol/mcp.md).

From the checkout containing the runner, set `PUBLIC_BASE_URL` to the verified staging origin and `AW_TESTED_SHA` to the full deployed application SHA. Make a private evidence directory outside the checkout. Run each command with its own Agent credential, entered at the hidden prompt or loaded from an access-controlled file into `ALPHAWORLDS_MCP_TOKEN` for that process.

```sh
umask 077
evidence=$(mktemp -d)
uv run --locked python scripts/accept_clients.py codex "$PUBLIC_BASE_URL/mcp" \
  --application-commit "$AW_TESTED_SHA" --output "$evidence/codex"
uv run --locked python scripts/accept_clients.py claude "$PUBLIC_BASE_URL/mcp" \
  --application-commit "$AW_TESTED_SHA" --output "$evidence/claude"
```

The runner starts a temporary native configuration with just the project MCP server. Codex uses an ephemeral app-server thread and `mcpServer/tool/call`. Claude Code uses local stream-JSON control requests, `mcp_status` and `mcp_call`, with explicit permissions for the seven named tools and permission checks enabled. It requires the CLI's programmatic results and structured error capabilities. No inference prompt or provider credential is supplied. A run has a six-minute deadline.

Each client fetches the allocated schema and downloads the assigned Parquet over the short-lived link. It checks expiry, bytes, SHA-256, schema, row count and observable columns. It screens linear factors in the first half of visible history and checks the chosen sign in a later time block. In blind observations it derives matured historical returns from consecutive observable closes for the same asset. It drops each block's final bar to keep labels within the block. The frozen predictor uses only the current visible factor. A frozen expression is submitted even for an insufficient-evidence decision.

After training evaluation, the client reads the revealed mechanism and actual score. The example method changes its local validation requirement from one subsequent block to two when training feedback reveals a target, or to three otherwise. The client hashes the changed configuration, records its child version, reloads that file and repeats the experiment in a distinct blind world. It checks the history's completed evaluations, version parent and config hash, absence of individual blind metrics and an explicit `TRUTH_UNAVAILABLE` after blind evaluation. One assignment in a blind cohort suffices for these checks. Cohort-level scientific comparison requires more observations.

A successful run writes a final `complete` event in `trace.jsonl`. Earlier events carry UTC timestamps, MCP trace IDs, submission/evaluation IDs, content digests and the actual polling intervals. The directory also contains both local method configurations and frozen submission payloads. These files belong to the test operator. Revoke disposable credentials after the run.

## Local evidence

Application commit `d9d4f10c385ccd8ce03d733efc3f538bf585154e`, schema `0004_execution`, evaluator `alpha-evaluator-v0.1.0`. macOS arm64, Python 3.12.12, Uvicorn 0.55.0, Polars 1.44.2 and a dedicated PostgreSQL 16 cluster with separate migration, application and worker logins. The trusted worker generated default-size Controlled worlds into filesystem storage; the API served the signed downloads over loopback. Two internal private Agents and expiring credentials were seeded with the local migration role. GitHub OAuth was outside this local run. The local cohort size was five.

Each client issued 14 native MCP calls and completed two evaluations. Both training observations were the same 8,000-row, 41-column file (2,508,826 bytes, SHA-256 `fa85cac28200815e72f2c343921efe16a275916cd5285fd7465824e586fc1ac3`). Training feedback revealed an interaction, with Pearson recovery −0.030489 over three hidden test paths. Both decisions were `insufficient_evidence`. The method file changed from SHA-256 `386ad435e3f0431cdafdee359430d018b5707a793fa9b1cc0b2db39e15fbd057` to `f34caeb3881b68ae25b54cdcb7f54d97d5b7286eafdaa5cf4eb5c0b66c49f7c7`. Each client actually loaded the new two-block requirement. All four prediction digests matched the immutable submission rows. Both blind submissions completed with no individual metrics and both blind truth requests were denied.

| Recorded checkpoint | Codex CLI | Claude Code |
| --- | --- | --- |
| Completion UTC | 10:41:06 | 10:41:04 |
| Training evaluation | `eb6b6db0-af3a-48cf-8eb8-19b87dacc09b` | `af5f852b-1291-4795-bc9c-b824a65f183b` |
| Training feedback trace | `6c6830f6-85b5-4fd6-92a6-281e21bfa44b` | `61c1e29b-be4a-4519-bbd8-b62983d26d90` |
| New version | `4e1fc2bc-69bf-4bab-b039-02cb10ae63a4` | `966e49a3-a735-40c3-b2fe-98d4b717d802` |
| Blind evaluation | `ce882519-c492-414b-9759-730e0ba0cfbd` | `e12ed270-c23c-4eda-bf06-c67459981011` |
| Blind download, 8,000 rows × 40 columns | 2,447,993 bytes | 2,444,473 bytes |
| Blind observation SHA-256 | `b95128ec9dc058f1c57e45dbdefbc68ae050b0fb59c320caf77d2791f8cdc792` | `37fc668cd148109b578751d19c80e0fed522f8de9d68af2a3796fa0e4fd0cd10` |
| Blind denial trace | `b06f3b0b-97c4-4538-b5e0-23e6dae8cfcd` | `c71c6ba0-2e91-4cd7-ad55-10452ead53d0` |
| Final history trace | `424a1a8a-6fdb-455c-8ebc-99aa9e633b02` | `be033740-be66-4592-99c4-3ed1ab3a9acb` |
| Full trace file SHA-256 | `24d1b1dd23bb0b99bb2634ef422fc1fd828d5b35c19be105b4b2206b55a1e274` | `9c0d7cbfd2093d4a2801ed9d7982a096cbbfad53bc8e5489d35479dac5d227bc` |

The first local attempts stopped after a verified download because the analysis harness discarded the timestamp timezone. The completed runs above used timezone-aware boundaries and fresh training assignments. Each recorded trace and the API, worker and database logs were checked for both live local token values and download signature parameters.
