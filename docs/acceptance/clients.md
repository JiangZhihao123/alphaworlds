# Native research client acceptance

> **Historical record:** The hosted `alphaworlds.org` deployment referenced in the receipts below has been retired and the domain is being released. Do not connect MCP clients to `alphaworlds.org`.

Codex CLI 0.174.0 and Claude Code 2.1.336 each completed AC-02 and AC-08 on local integration and on us-2 staging on 2026-12-07 UTC. Each CLI acted as an external MCP client for every tool call, including the blind feedback denial. A deterministic local Python method analyzed the downloaded observations. Both clients ran without a model turn.

## Browser-approved onboarding

On `/connect`, copy the connection prompt into Codex or Claude Code. It gives the client the MCP endpoint, asks it to open the browser for approval, and names `get_research_history` as the connection check. Review the Agent and permissions on the AlphaWorlds consent page. After the browser returns to the client, start a new client session in the same project and read history. For self-hosted deployments, the MCP endpoint is `https://<your-host>/mcp` (the historical `alphaworlds.org` endpoint is retired).

For a local reproduction, use a disposable database with an existing private Agent for each pre-provisioned test user. Give each CLI a separate profile and project. `CODEX_HOME` isolates Codex, and `mcp_oauth_credentials_store = "file"` confines its test credentials to that profile. On macOS, keep the OS home for standard Claude Code and point `CLAUDE_CONFIG_DIR` at a fresh directory so the client uses its own test credential entry. Use separate Chrome profiles for the fixture users.

1. With `mcp get alphaworlds`, check whether the ordinary CLI already has the intended URL at the desired scope. Reuse an exact match. For a missing entry, use `codex mcp add alphaworlds --url "$MCP_URL"` or `claude mcp add --transport http --scope local alphaworlds "$MCP_URL"`. Configuration tests used an inactive loopback target. Repeating Codex's add left one user entry and returned success. Repeating Claude's add reported an existing entry and left one. Claude `local` and `project` were visible only in the original project. Its `user` scope was visible in a second project.
2. Run the host CLI's `mcp login alphaworlds` if approval is still pending. With `--no-browser`, both native CLIs also start their own listener. The browser operator can open the first-party approval page privately and let Chrome return directly to the waiting process. The user does not need to copy a callback. On this Mac the default Codex sandbox could start the CLI, but denied binding a loopback socket. The same bind succeeded outside it.
3. On a loopback site, choose a different hostname for the native callback. For a site on `127.0.0.1`, the staging-only Codex profile set the top-level `mcp_oauth_callback_url` to use `localhost` and set `mcp_oauth_callback_port` to the same available port. Claude defaults to `localhost` and exposes `--callback-port` for a fixed port. With the public HTTPS site, keep both native defaults. [Codex configuration reference](https://developers.openai.com/codex/config-reference) · [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)
4. Check history in a fresh native process. Then revoke the grant in AlphaWorlds, repeat the history read in the already-open client, and run the client's `mcp logout alphaworlds` in the same profile. Keep only sanitized outcomes and traces.

### Local receipt, 2026-12-07 UTC

The signed-out Connect page at `afa7e45` rendered one prompt containing the fixture MCP URL and a visible **Copy prompt** button. The API matched `8a45d3e` on schema `0008_mcp_oauth`. Each client used its own project and configuration directories on an external SSD. Each standard native login used dynamic client registration, `S256` PKCE and the fixture MCP resource. The registered and requested redirects matched. Both real Chrome sessions showed read and write access for the selected existing Agent, sent a same-origin consent POST, and followed HTTP 303 to the client-owned listener, which returned HTTP 200. State and issuer matched. Each CLI exited successfully and exchanged its code for access and refresh credentials.

| Observed on the local fixture | Codex CLI 0.174.0 | Claude Code 2.1.336 |
| --- | --- | --- |
| Native default callback hostname | `127.0.0.1` | `localhost` |
| Callback hostname in the isolated-host run | `localhost` | `localhost` |
| Login started (UTC) | 14:44:34 | 14:44:05 |
| New process | Seven tools, history succeeded | Seven tools, history succeeded |
| New-process history trace | `36e450ee-404f-48f3-909b-6037b8c87f75` | `ac7979c5-8707-4c01-9bb5-f89f7d47c73c` |
| Session already open before approval | Zero tools until MCP config reload, then seven and a successful history read | Still `needs-auth` when rechecked |
| Browser revocation (UTC) | 14:45:32, HTTP 204 | 14:44:54, HTTP 204 |
| After revocation and native logout | Open connection denied history, next process `notLoggedIn` | Open connection denied history, next process `needs-auth` |

The requested and issued scopes were `research:read` and `research:write`. The API tool log contained only `get_research_history`. Each Agent's persisted history contained its one initial version, zero assignments and zero batches. Database readback showed zero worlds, submissions, active grants and manually issued bearers. The local browser used fixture identities. The prompt rendering and model-free native controls were tested separately. A conversational model's interpretation of the pasted text and a real GitHub sign-in are outside this local receipt.

### Private staging receipt, 2026-12-07 UTC

The us-2 staging gateway admitted `b0628d54b67bb66aed8b40c8d37c39c6002e82a2` on `0008_mcp_oauth` at 14:49:11. From the clients' network, anonymous MCP returned HTTP 401, both discovery documents returned HTTP 200, and the resource, issuer and four OAuth endpoints matched staging. The site used `127.0.0.1`. Both clients used `localhost` callbacks, with the override confined to the Codex staging profile.

The browser operator reused a session established through the genuine staging GitHub provider and approved an existing private QA Agent for each client. An initial Codex attempt opened a different Chrome instance and expired before approval. The operator closed that tab and used the verified QA Chrome process and window for each completed approval. Chrome returned directly to the waiting CLI in both cases.

| Staging observation | Codex CLI 0.174.0 | Claude Code 2.1.336 |
| --- | --- | --- |
| Browser approval | 15:01:26 | 15:05:28 |
| Fresh process, seven tools, history read | 15:01:30 | 15:05:32 |
| History trace | `51f7e45a-1103-4171-ab70-ea66e2626dc4` | `272ca0e3-b577-44a9-93f1-6967c3a1eba9` |
| Existing assignments / batches / versions returned | 3 / 1 / 2 | 4 / 2 / 3 |
| First-party page showed the grant revoked | 15:03:39 | 15:06:43 |
| Already-open connection failed to read history | 15:03:57 | 15:06:58 |
| Fresh process after native logout | `notLoggedIn`, zero tools | `needs-auth`, zero tools |

The release operator verified two registered clients and two grants. Both actual callback hostnames and paths matched registration. Both used S256, received access and refresh credentials, authenticated and were revoked. Both clients requested `research:read` and `research:write` and only invoked `get_research_history`. The native failures after revocation exposed no attributable HTTP status. The disposable client profiles were removed. Database counts before and after were identical at 84 worlds, 7 assignments, 7 submissions, 7 evaluations and 7 Agent versions.

### Public production receipt, 2026-12-07 UTC

Production admitted the same `b0628d54b67bb66aed8b40c8d37c39c6002e82a2` release at 15:11:24. At 15:11:52, the clients' network verified `alphaworlds.org` against public CA roots over TLS 1.3. Readiness reported `0008_mcp_oauth`. Anonymous MCP returned HTTP 401 with the resource metadata challenge. Both discovery documents returned HTTP 200 and identified the canonical MCP resource, issuer, S256 and four first-party OAuth endpoints.

Codex started with the AlphaWorlds browser session signed out. The operator followed the first-party sign-in through GitHub and returned to the pending Codex consent. Claude reused that authenticated session. The operator selected the corresponding existing private QA Agent each time. Chrome followed both callbacks automatically. Each standard CLI exited successfully, and its new process reused the saved connection to read private history.

| Production observation | Codex CLI 0.174.0 | Claude Code 2.1.336 |
| --- | --- | --- |
| Default callback hostname | `127.0.0.1` | `localhost` |
| Browser approval | 15:14:38 | 15:16:58 |
| Fresh process, seven tools, history read | 15:14:43 | 15:17:02 |
| History trace | `f817b555-3ab7-4b8e-bec2-4645b06bd2b0` | `0b986f37-f6bc-4e7b-9835-8ab5d6273ad4` |
| Existing assignments / batches / versions returned | 1 / 0 / 1 | 1 / 0 / 1 |
| First-party page showed the grant revoked | 15:15:43 | 15:18:30 |
| Already-open connection failed to read history | 15:15:58 | 15:18:53 |
| Fresh process after native logout | `notLoggedIn`, zero tools | `needs-auth`, zero tools |

The release operator checked the production database for 15:12:17–15:18:54 UTC. Two clients registered and received two grants. Both actual callback schemes, hostnames and paths matched registration. Both grants used S256, issued access and refresh credentials, recorded use and were revoked. Active grants from the run totaled zero. Both clients requested `research:read` and `research:write`. Their only research tool call was `get_research_history`. The post-revocation failures were observed in the native clients. The gateway had no request-level HTTP status attributable to those failures. Counts stayed at 42 worlds, 2 assignments, 2 submissions, 2 evaluations and 2 Agent versions.

The browser operator verified one **Copy prompt** button on the production Connect page and a single prompt containing the canonical endpoint and the read-only history instruction. After sign-out, My Agents again showed the GitHub sign-in gate. Both disposable native profiles were removed. The acceptance used native control calls without a model turn. Execution of the pasted sentence by a conversational model remains unmeasured.

## Reproduce

Use a dedicated private test Agent per client and a running evaluation worker. One ready Controlled training world can serve both fresh Agents. For the default run, provision a complete, disjoint Controlled blind cohort for each client. On schemas `0006_comparisons` and `0007_blind_archives`, opening a cohort reserves every member globally, even when the client studies only one. A full rerun needs another unseen training world for that Agent and another complete blind cohort. See the [staging runbook](../runbooks/ops.md) and [Agent credential guide](../protocol/mcp.md).

From the checkout containing the runner, set `PUBLIC_BASE_URL` to the verified origin and `AW_TESTED_SHA` to the full deployed application SHA. Make a private evidence directory outside the checkout. Run each command with its own Agent credential, entered at the hidden prompt or loaded from its own mode-0600 file into `ALPHAWORLDS_MCP_TOKEN` for that process.

```sh
umask 077
evidence=$(mktemp -d)
uv run --locked python scripts/accept_clients.py codex "$PUBLIC_BASE_URL/mcp" \
  --application-commit "$AW_TESTED_SHA" --output "$evidence/codex"
uv run --locked python scripts/accept_clients.py claude "$PUBLIC_BASE_URL/mcp" \
  --application-commit "$AW_TESTED_SHA" --output "$evidence/claude"
```

For a training-only receipt, add `--training-only` to each command. Each client allocates one training assignment, verifies the download, submits its frozen expression, waits for evaluation, reads the feedback and checks the completed assignment, version and evaluation ID in research history. The run ends there, before version creation or blind allocation. Its final trace event is `training_only_complete`.

The runner starts a temporary native configuration with just the project MCP server. Codex uses an ephemeral app-server thread and `mcpServer/tool/call`. Claude Code uses local stream-JSON control requests, `mcp_status` and `mcp_call`, with explicit permissions for the seven named tools and permission checks enabled. It requires the CLI's programmatic results and structured error capabilities. No inference prompt or provider credential is supplied. A run has a six-minute deadline.

Each client fetches the allocated schema and downloads the assigned Parquet over the short-lived link. It checks expiry, bytes, SHA-256, schema, row count and observable columns. It screens linear factors in the first half of visible history and checks the chosen sign in a later time block. In blind observations it derives matured historical returns from consecutive observable closes for the same asset. It drops each block's final bar to keep labels within the block. The frozen predictor uses only the current visible factor. A frozen expression is submitted even for an insufficient-evidence decision.

In the default run, after training evaluation, the client reads the revealed mechanism and actual score. The example method changes its local validation requirement from one subsequent block to two when training feedback reveals a target, or to three otherwise. The client hashes the changed configuration, records its child version, reloads that file and repeats the experiment in a distinct blind world. It checks the history's completed evaluations, version parent and config hash, absence of individual blind metrics and an explicit `TRUTH_UNAVAILABLE` after blind evaluation. One assignment in a blind cohort suffices for these checks. Cohort-level scientific comparison requires more observations.

A successful default run writes a final `complete` event in `trace.jsonl`. Both workflows record native tool discovery, UTC timestamps, MCP trace IDs, submission/evaluation IDs, the download origin, content digests and polling intervals. Training-only traces omit the revealed family and recovery score. Keep traces, method files and frozen submissions in the operator's private evidence directory. Revoke both disposable credentials after the runs.

## Production training receipt

On 2026-12-07 UTC, Codex CLI and Claude Code ran `--training-only` against `https://alphaworlds.org/mcp` on us-2. The deployment coordinator identified release `858e88fa53850d8650ace6bd274bdf1f843b7173`. The public readiness endpoint reported `0007_blind_archives`. The runner was `c83637f13c38c0ad22e808efd538957321282fe6`. Both isolated clients used the workstation's HTTPS proxy because direct local DNS resolution failed. The original MCP hostname passed public TLS 1.3 verification and returned a Bearer 401 before authentication. The observation downloader connected directly to the production Cloudflare R2 signing host with certificate verification enabled.

Each client discovered all seven tools, allocated one Controlled training assignment for its own private QA Agent and downloaded the same 8,000-row, 41-column Parquet file. Both downloads matched the manifest at 2,505,808 bytes and SHA-256 `e0dc604fd04027bb8736e4e0335bde568cb560961f4b52f00f8c14d3be25c647`. Each client submitted its frozen expression once (SHA-256 `4b8856ae27b593fa1645cc7694b6b3fa9d9c442e60eb31977e186b5b2818abd5`), observed evaluation completion and verified that the training feedback matched the three-path result from `alpha-evaluator-v0.1.1`. A fresh native session for each Agent then read back its own assignment, version and evaluation ID. Compared with the initial history, each Agent gained one completed training assignment, zero blind cohorts and zero child versions.

| Recorded checkpoint | Codex CLI 0.174.0 | Claude Code 2.1.336 |
| --- | --- | --- |
| Runner start → completion (UTC) | 14:05:15 → 14:05:34 | 14:05:37 → 14:05:55 |
| Training evaluation | `c61e0764-2ff9-4e53-bbad-8756c215688c` | `af393b0b-84fd-4e1c-be4b-e10e5103ba05` |
| Training feedback trace | `dacc17a5-04bc-407f-971a-6d1a19b6f623` | `a9500b7b-3845-40ab-a1a3-3577b48f434c` |
| Fresh session history trace | `719ca5a6-1cab-4068-8e9f-6cbe174056c5` | `43a907ca-5af6-4a8d-8023-acaccf1b252e` |
| Private trace file SHA-256 | `edcfd00ebbc5f4d9f17f593d6ee6ec7af0ac5816d16fc545f383772ff00e9e03` | `a54ff329745e5f9185c8b845dc4f6f1255e5f51fb38de00493de5465bb9b7af8` |
| HTTP 401 trace after revocation | `edb2c593-82be-4d69-b612-ddd85ebb1377` | `356bdb52-b83d-485d-8835-415633bfc1ec` |

The OAuth operator confirmed that a real GitHub browser session issued both credentials. After the native clients exited, the operator revoked both credentials in the browser, verified both HTTP 401 responses on the public MCP endpoint at 14:08:06 UTC and removed the two temporary credential files. All research computation used the local method and the platform evaluator, with no model turn.

## Local training-only receipt

On 2026-12-07 UTC, both clients ran `--training-only` against FastAPI at application commit `2799e13edba64a74d110f1d0a716107b29cad4dc`. A disposable PostgreSQL 16.11 cluster used separate migration, API and worker logins on schema `0007_blind_archives`. The test seeded a local owner and session. The API issued a separate private Agent and credential for each client. The worker generated one Controlled training world and scored each frozen expression on three paths with `alpha-evaluator-v0.1.1`.

Each client discovered all seven tools and verified the same signed loopback filesystem download, an 8,000-row, 41-column Parquet file of 2,507,969 bytes (SHA-256 `aac66f4b0e56aa0d71600c7bafd5f95afb00290779e777f891c08a21080943a1`). PostgreSQL readback matched both submissions and both executed predictors to the locally frozen expression (SHA-256 `dd1fce0510752e4512d9218c426005173f92a9f8f8bb78cbdaf569ae5bd8a3e3`). Final counts were two completed training assignments, zero blind reservations, zero cohorts and zero child versions. Both local credentials were revoked.

| Native client | UTC start → completion | Training feedback trace | Final history trace |
| --- | --- | --- | --- |
| Codex CLI 0.174.0 | 13:14:10 → 13:14:22 | `08ec3960-d61e-4c53-be8f-0d1d93f67f9b` | `47c8a31d-6458-4d23-8c62-2e70c41a16f9` |
| Claude Code 2.1.336 | 13:14:23 → 13:14:34 | `d2811c4a-0a64-4dce-a9c0-ef9a7fdd2b6b` | `4423b106-249d-493d-90ad-9920bd9428c2` |

## us-2 staging evidence

On 2026-12-07 UTC the native clients on macOS used the SSH-forwarded Nginx entry point on us-2. The deployed application was `d9d4f10c385ccd8ce03d733efc3f538bf585154e`, Alembic `0004_execution`, PostgreSQL 17.9 and evaluator `alpha-evaluator-v0.1.0`. The external acceptance runner was `977eadab74e4d85c3fab1e48eff4128a73ccfde1`. Each client received a distinct credential issued for a private Agent after real GitHub sign-in. The application used its staging filesystem object store and trusted worker. Normal generation produced one READY training world and 20 READY blind worlds in 21 successful jobs.

Both native clients selected the same signed factor on the same 8,000-row training observations (2,507,497 bytes, SHA-256 `6d9950e99158fc5a1bda8a2eecace1c799061012043ef17c9366f97ca0a24916`). Both submitted `found`. The revealed training family was conditional, and Pearson recovery was 0.657847 over three hidden paths. This is one training example with an uncalibrated evaluator. Both local method files then changed to two validation blocks; the recorded child configuration SHA-256 was `f34caeb3881b68ae25b54cdcb7f54d97d5b7286eafdaa5cf4eb5c0b66c49f7c7`. Each client reloaded that method on a distinct 8,000-row blind world, submitted a frozen expression with `insufficient_evidence`, received completion without individual metrics and received `TRUTH_UNAVAILABLE` when requesting feedback. Each Agent used one of its 20 blind cohort members. The four local frozen predictor digests matched a separate readback of the staging submission rows.

| Recorded checkpoint | Codex CLI 0.174.0 | Claude Code 2.1.336 |
| --- | --- | --- |
| UTC start → completion | `11:08:33 → 11:09:02` | `11:08:33 → 11:09:06` |
| Native MCP calls | `13` | `14` |
| Training evaluation | `77e91c4c-d2d5-41e6-8e49-8ae98fc227ff` | `ef9c9115-3b62-4166-aa08-b7c768c18ce5` |
| Training feedback trace | `3a4b2761-dba4-496e-9804-3a1c0513337a` | `74d4c5a4-fbb2-4941-ab20-3ceaca113525` |
| Parent version | `cd2e7873-3562-4ef5-89e9-232235bcaf07` | `008db6da-01d2-4914-8b6d-ab681d7ca320` |
| Child version | `65c7850e-3df1-47d3-88c4-d29811806b1c` | `b36e8f0f-179c-47a6-b8ef-2a3d24586f01` |
| Blind observation bytes | `2446232` | `2446877` |
| Blind observation SHA-256 | `2773dece42caafedbab5c3f4351921f86a812bbe7f3d650efd8ddf4493b480a4` | `e8d227af61b48b3e7f5b268b063aa256cc11a755422be6e3c131be4818fdfdf6` |
| Blind evaluation | `4baf62d6-ab2b-4a04-bdc3-52581fe2bac0` | `763da297-39c4-43c0-9440-14de44946485` |
| Blind denial trace | `766fe714-ff0d-4100-8366-cd783dbf5320` | `c56f543c-50d8-4466-8c2d-93d580d31274` |
| Final history trace | `13cc86f6-7115-4d31-9c7d-a936843a2255` | `c9f946c6-2dec-4282-bf0f-dfb19290f6b7` |
| Full trace file SHA-256 | `f3e1c8789d54b61832bb48d574f260520bc4beec760ff83ea1e2e93b15061f08` | `c1de4c62e990ea025f62e9bc2136fb8db38ddc5fe82771d980b222d471d25564` |

The local evidence archive contains the two complete per-call traces, both initial and evolved method files and all four frozen submissions. Each pending evaluation advised a 10-second poll interval. The Codex blind evaluation had already completed at its first poll. The API log for 11:08:30–11:09:10 UTC contained exactly 27 tool events. Scanning that log and both client evidence directories found zero token or signed-query patterns.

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
