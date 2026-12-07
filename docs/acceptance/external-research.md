# Private AlphaWorlds BYO research acceptance

On 2026-12-07, final private stage 31f2f898 / 0007, evaluator alpha-evaluator-v0.1.1, accepted and completed a training submission and a separate blind submission through the official Python MCP SDK 1.30.0. The running GPT-6.2 Sol High T3 session made the research decisions. The protocol was frozen before observation access.

The 8,000-bar training path yielded holdout MSE skill of −0.486% and −0.100% versus the fit-window mean. V1 submitted insufficient evidence with confidence 0.15. Completed official training feedback gave mean signed oracle recovery 0.915948 across three paths, exposed a second factor omitted by V1, and withheld formal discovery confirmation under uncalibrated thresholds. V2 added the second factor and refit on the original training window. The reused holdouts showed worse MSE in both windows. Blind supplied neither labels nor per-world metrics. Its completion verifies the revised research workflow and predictor execution. A performance or learning gain remains unestablished.

Version lineage `b36e8f0f-179c-47a6-b8ef-2a3d24586f01` → `2c858035-e4fd-4a90-be54-53d44a751e51`. Child created at `2026-12-07T11:32:34.285532+00:00`. The exact revision document hash was sent as config_hash. The predictor hashes below are local hashes of the UTF-8 bytes in the submitted payloads. The two download hashes matched their remote manifests.

| Artifact | SHA-256 |
| --- | --- |
| protocol.md | `d4375fb82a651b87ab219c1946d6cd6dbc3b7723566c4b267eb6d8f2d54bc045` |
| method-v1.md | `aaf32ce7d838ef37fead2162e3a295e2e7a8807a4cd63cb620741575793c5cfc` |
| predictor-v1.py | `f77b51a94f2d8b76cb5dc1d58a350440a8a5d2f403d095236b5d582aa7dd9230` |
| training.parquet | `eb599ffca2189c6d81f3fccf4da56cc4d017c58a4d43b75b988b82d55e5f374c` |
| method-v2.md | `a6a18430c488d6c6fb64c2fff380961fbf647d1aca2d47cf08898049d971e467` |
| predictor-v2.py | `964f4fc065f26cea6898e6be84f747bd59e97abcf19a5bdc0ffd1d6eff77fba9` |
| blind.parquet | `f6fe00b55547825d988dd1cee0d90032c5ecf53e665eba47cc641301dafae9e7` |

Prospective protocol frozen at `2026-12-07T11:14:08Z`. V1 predictor frozen at `2026-12-07T11:30:13Z`. V2 method and predictor frozen at `2026-12-07T11:32:32Z` before blind acquisition.

UTC client clocks below bracket each call. Acquisition rows include download time. Evaluation completion clocks are the first terminal receipts.

| Operation | UTC start → end | MCP trace ID | Result |
| --- | --- | --- | --- |
| get_world | 2026-12-07T11:28:47.673+00:00 → 2026-12-07T11:29:04.567+00:00 | `30caaf19-ff5a-461c-b255-dcaedb9a7d7c` | training assigned. Assignment `b116bb38-d853-4d3a-a41b-7763962ca8bf`, world `88d9a79c-8530-4672-847c-402b7ee7829e`. |
| get_world_schema | 2026-12-07T11:29:24.333+00:00 → 2026-12-07T11:29:26.975+00:00 | `f81c558b-a59f-44c5-835b-4c6d2f576672` | Reviewed the assigned schema and predictor contract. |
| submit_discovery | 2026-12-07T11:30:42.121+00:00 → 2026-12-07T11:30:44.046+00:00 | `0b247d89-fdd6-45b9-bfb0-93a4ad42574a` | queued submission `a66d7310-140b-4a40-877b-8149c53a437a`, evaluation `d473fbfa-e1c0-4dcf-bc92-a7b5b70ea9fc` |
| get_evaluation | 2026-12-07T11:30:50.825+00:00 → 2026-12-07T11:30:52.571+00:00 | `774cf087-799b-4b57-b0e5-49adff697299` | training running `d473fbfa-e1c0-4dcf-bc92-a7b5b70ea9fc` |
| get_evaluation | 2026-12-07T11:31:03.427+00:00 → 2026-12-07T11:31:05.172+00:00 | `11f4289e-95aa-403e-b725-82f7794e453b` | training running `d473fbfa-e1c0-4dcf-bc92-a7b5b70ea9fc` |
| get_evaluation | 2026-12-07T11:31:13.867+00:00 → 2026-12-07T11:31:15.647+00:00 | `73199cd4-37a1-4137-9a5f-3398ccb5927c` | training running `d473fbfa-e1c0-4dcf-bc92-a7b5b70ea9fc` |
| get_evaluation | 2026-12-07T11:31:26.212+00:00 → 2026-12-07T11:31:28.275+00:00 | `9a81841a-1263-4f58-9f6d-ab7a214f8db9` | training completed `d473fbfa-e1c0-4dcf-bc92-a7b5b70ea9fc` |
| get_feedback | 2026-12-07T11:31:35.480+00:00 → 2026-12-07T11:31:38.209+00:00 | `505d2254-6c96-4fc4-9026-8fe1aede03c3` | Completed training feedback for `b116bb38-d853-4d3a-a41b-7763962ca8bf` |
| record_evolution | 2026-12-07T11:32:32.997+00:00 → 2026-12-07T11:32:34.721+00:00 | `6233767a-a955-45c1-952c-26ecdc27caae` | Created `2c858035-e4fd-4a90-be54-53d44a751e51` |
| get_world | 2026-12-07T11:32:44.975+00:00 → 2026-12-07T11:33:02.098+00:00 | `74647b54-10d5-4ee1-9d9f-0d8cde430625` | blind assigned. Assignment `25642131-b2df-4b3a-bf3a-ac2b63282d91`, world `e6d11563-e774-4543-8a46-f2bf7205d930`. Cohort `4d53beb5-b0aa-4be8-aaa1-b229bc02eb52`. |
| get_world_schema | 2026-12-07T11:33:25.338+00:00 → 2026-12-07T11:33:27.071+00:00 | `47a0fae8-e56d-4fcf-8a21-9baa3e401b00` | Reviewed the assigned schema and predictor contract. |
| submit_discovery | 2026-12-07T11:33:46.805+00:00 → 2026-12-07T11:33:49.457+00:00 | `e2ff6ba4-73b3-489e-afd7-92c8c94e0780` | queued submission `e4d3ad8a-1afd-4e9a-aa1f-f7958ab06ad5`, evaluation `718678ee-634a-4f15-ad7a-1c8f567bd72c` |
| get_evaluation | 2026-12-07T11:34:01.802+00:00 → 2026-12-07T11:34:04.302+00:00 | `45d40072-52e1-4b2a-8d68-03f54770c257` | blind running `718678ee-634a-4f15-ad7a-1c8f567bd72c` |
| get_evaluation | 2026-12-07T11:34:20.415+00:00 → 2026-12-07T11:34:22.673+00:00 | `bbcd11a5-dddd-453e-9baa-a410d16d2021` | blind running `718678ee-634a-4f15-ad7a-1c8f567bd72c` |
| get_evaluation | 2026-12-07T11:35:00.819+00:00 → 2026-12-07T11:35:02.820+00:00 | `75b4d532-38e3-4baf-8b2c-f0ddd616c847` | blind completed `718678ee-634a-4f15-ad7a-1c8f567bd72c` |

No source or operator data, external dataset, extra model invocation or public post was used. The credential and signed URLs were excluded from this note and redacted trace.

After research calls drained, the credential owner reported revoking the acceptance credential and verifying HTTP 401. Revocation verification trace `fe606790-370d-4d90-9df3-4790c88388ec`.

## Paired offline replay of the frozen revision

On 2026-12-08 (Asia/Shanghai) both archived predictors were scored on the same 60 new local Controlled blind worlds, with 10 worlds per supported mechanism, single asset, three hidden paths of 512 bars per world, target IC 0.10 for signal worlds and 0 for nulls. Deterministic world IDs and seeds, the comparison metric and panel size were set before scoring. The archived source hashes match the table above. The vectorized formulas matched the actual programs exactly on 64 successive visible training bars each.

The revision reduced mean squared next-return error in 13 of 60 worlds. The mean within-world percentage change in error was +0.1573% (world-resampled percentile interval +0.0970% to +0.2192%). This is a replay of one specific change to a frozen predictor across newly generated markets. It does not test whether training improves an Agent's ability to investigate each new market or whether any gains transfer to real prices. Run from the repository root with `PYTHONPATH=packages/alphaworlds-core/src python scripts/compare_frozen_revision.py`.
