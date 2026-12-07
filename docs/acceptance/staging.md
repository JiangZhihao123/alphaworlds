# Private staging acceptance

All times are UTC on 2026-12-07. Private staging on us-2 moved from `d9d4f10` (schema 0004) to `31f2f898` (schema 0007), then to `88763fa1f4da97ed4872142dc4473524c5db3aa3` at 11:37. The final rollout followed client drain, credential revocation and sign-out. The migration role upgraded an isolated PostgreSQL 17 copy before admission. The gateway served the home page, readiness reported `0007_blind_archives`, anonymous MCP returned 401 and an invalid Host returned 421. API and Web were healthy. The network-isolated worker connected under its own database role. All three listeners were loopback-only. Both final policy pages rendered on the gateway. The privacy notice requires separate, explicit permission to train a commercial model on private research history.

## Product recovery

Each encrypted checkpoint was copied off-host, checksum-verified and decrypted. The database restored into a fresh isolated PG17 database and the object archive into a temporary directory. Observation, private index, path, predictor and report digests matched their database or manifest references. Both drills also verified the licensed market file.

| Checkpoint | Restored tables / files | Restored worlds / private paths | Completed training / blind evaluations |
| --- | ---: | ---: | ---: |
| 11:09:42 · schema 0004 | 31 / 114 | 21 / 63 | 2 / 2 |
| 11:36:15 · schema 0007, immediately before the final UI rollout | 35 / 339 | 64 / 192 | 4 / 3 |

The second restore preserved seven runtime pins and seven private reports, the frozen scoring reference and all twenty historical blind reservations. The application role could not read private truth or the raw blind archive. The worker role could not read browser sessions. No temporary database or plaintext drill directory remained. The on-host encrypted checkpoint retention is 14 days.

## Linux scoring reference

The `31f2f898caa410bfc50f981c05a815cc446ca518` worker ran the 1,024-world qualification on native Linux x86-64 before the first v0.1.1 Controlled blind world was minted. Under the half-core worker limit, it took 188.1 seconds and peaked at 200,284 KiB. In four audit groups of 256, the null reference fired 7 times and the decoy 12 times. The positive baseline and oracle each fired 256 times. The immutable evidence binding is `f5472cc136b597576d1e26d7baff187b51e641ee8c86ce1875aaa8c18e0fd6b2`.

The final `88763fa1` server image had identical ordered root filesystem layers, science sources and numerical dependencies. Its worker revalidated the saved reference against a matching world profile and audit. Both releases used the same frozen binding. The full qualification ran on `31f2f898`. [Scoring procedure](../runbooks/scoring.md)

## Inventory and headroom at handoff

At 11:40 the database held 84 ready worlds. The 21 v0.1.0 Controlled worlds dated from 10:54. Their original records and evaluations remained available for audit, and all 20 historical blind worlds were globally reserved. For v0.1.1 the worker produced two Controlled and one Realistic training worlds. After the external research run reserved a full Controlled cohort, a single bounded refill created twenty Controlled worlds. All 64 pre-refill world rows matched their original contents.

| Current ordinary blind pool | Ready | Globally reserved | Unreserved and eligible |
| --- | ---: | ---: | ---: |
| Controlled | 40 | 20 | 20 |
| Realistic | 20 | 0 | 20 |

All 84 generation jobs and seven evaluations had succeeded. The shared volume had 3.0 GiB available and reported 97% use, above the 80% alert threshold. Available RAM was 1,918 MiB and the 1 GiB swap was fully used. Worker, API and Web used approximately 149, 112 and 39 MiB. Cleanup preview examined 64 entries and found zero eligible. The hourly staging timer was active with a 64-entry limit and a 24-hour grace period. [Operations](../runbooks/ops.md) · [Cleanup](../runbooks/artifact-cleanup.md)
