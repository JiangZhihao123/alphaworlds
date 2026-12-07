# Private staging acceptance

All times are UTC on 2026-12-07. Private staging on us-2 moved from `d9d4f10` (schema 0004) to `31f2f898` (schema 0007), then to `88763fa1f4da97ed4872142dc4473524c5db3aa3` at 11:37. The final rollout followed client drain, credential revocation and sign-out. The migration role upgraded an isolated PostgreSQL 17 copy before admission. The gateway served the home page, readiness reported `0007_blind_archives`, anonymous MCP returned 401 and an invalid Host returned 421. API and Web were healthy. The network-isolated worker connected under its own database role. All three listeners were loopback-only. Both final policy pages rendered on the gateway. The privacy notice requires separate, explicit permission to train a commercial model on private research history.

## Product recovery

Each encrypted checkpoint was copied off-host, checksum-verified and decrypted. The database restored into a fresh isolated PG17 database and the object archive into a temporary directory. Observation, private index, path, predictor and report digests matched their database or manifest references. Both drills also verified the licensed market file.

| Checkpoint | Restored tables / files | Restored worlds / private paths | Completed training / blind evaluations |
| --- | ---: | ---: | ---: |
| 11:09:42 · schema 0004 | 31 / 114 | 21 / 63 | 2 / 2 |
| 11:36:15 · schema 0007, immediately before the final UI rollout | 35 / 339 | 64 / 192 | 4 / 3 |

The second restore preserved seven runtime pins and seven private reports, the frozen scoring reference and all twenty historical blind reservations. The application role could not read private truth or the raw blind archive. The worker role could not read browser sessions. No temporary database or plaintext drill directory remained. The encrypted checkpoint retention window is 14 days. The operator vault and VPS copy counts are recorded below.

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

## Encrypted staging vault and shared-disk recovery

At 11:52 UTC the hourly operator LaunchAgent completed its first locked verification and duplicate-discard run after the initial operator transfer. All eight checkpoint IDs were present on the UUID-pinned external SSD in `/Volumes/Extreme SSD/AlphaWorlds-staging-checkpoints/` (418,174,971 bytes across the ciphertexts and manifests). Initial transfer reused four existing operator drill copies and streamed the other four from us-2. Every manifest matched the SSH source, both ciphertexts per checkpoint passed SHA-256 verification and all 16 decrypted successfully with the existing operator key. A subsequent streamed inspection of the SSD's 11:09:42 snapshot found 31 database table-data entries and 114 archived files. The full isolated restore for this ID is recorded above.

Six duplicate directories were removed after individual locked verification. The root-private VPS directory `/srv/alphaworlds-staging/backups` kept `20261207T112632Z` and `20261207T113615Z`. Its allocated size fell from 418,295,808 to 283,848,704 bytes, reclaiming **134,447,104 bytes (128.22 MiB)**. Shared-root availability moved from 3,075,166,208 to 3,209,601,024 bytes (96% used). The gateway, daily backup timer and schema 0007 readiness check remained healthy on release `88763fa1`.

The latest archive was 206,782,433 bytes. Fourteen daily copies of that size alone would occupy 2,894,954,062 bytes. At the measured post-reclamation free space, the backup preflight required 2,457,570,094 bytes (current object tree, database size, 32 MiB allowance and the 2 GiB reserve). This is a point-in-time capacity check on a shared volume. A 16-day isolated fixture exercised daily rotation, retaining the latest two server copies and all fourteen in-window off-site snapshots. Other fixtures covered the exact UTC expiry instant, altered files or manifests, missing storage, wrong volume identity, partial deletion and preservation of unrelated files. Four pre-existing encrypted drill copies remain on the operator's internal disk until their scheduled expiry.

The LaunchAgent runs at operator login and hourly thereafter. Successful off-site updates require the logged-in Mac, pinned SSD, local SSH proxy, verified us-2 host and original recovery key. If the SSD or its contents change, in-window VPS copies accumulate and a future backup can fail the reserve check. The 14-day retention rule applies to all locations, including the last off-site copy. Disconnected media expire on reconnection. [Installation, recovery and verification](../runbooks/ops.md#备份恢复与监控)

## Restored-cohort fix on 7 December, 12:04 UTC

Private staging admitted `858e88fa53850d8650ace6bd274bdf1f843b7173` on schema `0007_blind_archives`. A completed, uncertified matched cohort can now close with an empty public comparison key after restore. The release suite exercised this case with 20 worlds. The staging rollout used existing records and the guarded migration. Both gateway paths served the homepage, readiness passed, and anonymous MCP returned 401.

The candidate worker verified its shipped Python sources against the release commit and revalidated the frozen Linux reference using an existing Controlled blind world. Its numerical environment, independent audit and canonical evidence digest matched the qualification above. Before and after cutover, full-row digests matched for eleven tables covering all 84 worlds, seven completed evaluations, their private scores and runtime pins, the blind archives and the job history. Eligible ordinary stock was 20 Controlled and 20 Realistic. The admitted worker read the release-specific reference from local storage.

The project had zero outstanding jobs at admission, 3.07 GiB of free disk and 1,830 MiB of available RAM. Each incremental image import passed its own free-space threshold of twice the image size plus 2 GiB. The pre-cutover checkpoint at 12:03:29 passed off-host ciphertext and manifest verification in the enrolled staging vault. The `88763fa1` server and Web images remain available for recovery.

The following Linux AMD64 images are tagged locally for a separately approved production release. Both use the full commit above as their tag.

| Repository | OCI manifest digest |
| --- | --- |
| `alphaworlds-production-server` | `sha256:658c9d3980a1f05d0de6d4ac9ab7d9e238c9aa00ec22922cc6529e22e090f1d6` |
| `alphaworlds-production-web` | `sha256:743783f252c6d299626e363e77e27be88f32a74e374e4c2b2460d1f468cff3e1` |

## 2026-12-07 · 原生 MCP OAuth 与公开页面

14:49:11 UTC，私有 staging 网关准入 `b0628d54b67bb66aed8b40c8d37c39c6002e82a2`，就绪检查返回 `0008_mcp_oauth`。迁移角色先在独立 PostgreSQL 17 冷副本上升级，候选 API、Web 和匿名 MCP 检查通过后，正式网关启动，随后启动 worker。API 和 worker 使用同一 Linux AMD64 server 镜像。server 与 Web 的 OCI manifest 分别为 `sha256:b25febcf88fdb689de9f519c553f859eecd983d990bf71397ced170584fe1463`、`sha256:b8798663f4c607fb872b4fc43de6d08fac6c6d482853382f8ce87cfaa6f9fd17`。

迁移前的加密检查点为 `20261207T144823Z`。14:52:18 UTC，外置盘完成密文校验与试解密。准入前后对 33 张既有业务表逐行计算摘要，结果一致，保留了 84 个世界、7 次评测、各 20 个可分配的 Controlled 和 Realistic 普通盲测世界。新 worker 以自己的数据库角色从一个已有世界复核了数值环境、独立审计和冻结的科学证据 `f5472cc136b597576d1e26d7baff187b51e641ee8c86ce1875aaa8c18e0fd6b2`。检查期间没有生成或分配世界。

操作机经 SSH 转发和源站回环网关均实测首页、Connect、文档、站点地图、分享图片及 `llms.txt` 返回 200。匿名 MCP 返回 401 并指向本站受保护资源元数据，授权服务器公布了注册、授权、令牌、撤销端点和 PKCE S256。`robots.txt` 禁止抓取全站，正常响应与错误响应均带 `noindex, nofollow`。就绪后主机可用磁盘 2.67 GiB，可用内存 1.41 GiB。导入前逐项核实外置盘 SHA-256 后，释放了 3 份旧传输副本和零容器引用的 `31f2f898` Web 镜像；`858e88fa`、`88763fa1` 与现存加密备份保留。
