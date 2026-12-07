# Production launch evidence

The [production site](https://alphaworlds.org/) began serving public HTTPS at 13:38 UTC on 2026-12-07. The deployed application revision is `858e88fa53850d8650ace6bd274bdf1f843b7173`.

## Loopback preflight · 2026-12-07 UTC

The production API and Web containers started at 13:06:34 and the production worker at 13:07:05, using release `858e88fa53850d8650ace6bd274bdf1f843b7173`. At 13:09 both published ports listened on loopback. The homepage returned 200, readiness returned 200 with schema `0007_blind_archives`, and an anonymous MCP request returned 401. All three containers had the `unless-stopped` restart policy.

The approved origin was configured as `https://alphaworlds.org`. API, worker and backup configuration agreed on the production R2 endpoint. The API connected as `aw_app` with no private schema access. The worker connected as `aw_worker`, had no browser-session read permission, and could access the dedicated runner socket, pinned key material and its read-only market and calibration inputs. No evaluation or generation job was outstanding. The database held 42 ready worlds. Controlled and Realistic each had 20 unreserved ordinary blind worlds. The Controlled evidence binding matched `f5472cc136b597576d1e26d7baff187b51e641ee8c86ce1875aaa8c18e0fd6b2`. The full pre-admission checkpoint was `20261207T125809Z`. [Independent restore](../runbooks/production-recovery.md)

With all three services up, the host had 2.63 GiB free disk (97% occupied), 1,623 MiB available RAM and 1,022 MiB of 1,023 MiB swap in use. The API, Web and worker used approximately 112, 38 and 136 MiB, respectively.

## Pre-admission Nginx checks

At 13:12 UTC registration was pending and the .org authority had returned NXDOMAIN. Certbot's existing renewal timer was active. A challenge-only configuration for the exact hostname passed Nginx syntax validation in a private mount namespace. Live and candidate configurations produced the same eight warnings for unrelated pre-existing duplicate names. The production gateway had no active vhost for this domain.

At 13:15 UTC the warning check from `12e3328d` accepted the exact-host HTTP-01 candidate with all eight inherited warnings. In separate mount-namespace tests it rejected both an extra occurrence of an existing unrelated duplicate name and a duplicate of `alphaworlds.org`. The live Nginx master and worker process IDs matched before and after the tests.

At 13:24 UTC the HTTP server block from `c4004659` ran on the production host in an isolated network namespace. Nginx returned the exact challenge bytes from the designated Certbot webroot (200), returned 404 for a missing token, redirected an ordinary request to the canonical HTTPS URL with its query intact (308), and rejected a different Host (421). The live Nginx process IDs matched before and after.

## Public admission · 2026-12-07 UTC

| Time | Observed result |
| --- | --- |
| 13:35:59 | The .org registry delegated the apex to both Namecheap nameservers. Each authoritative server returned the single approved A address, an empty AAAA answer and the expected ownership TXT. The origin's default resolver and three public recursive resolvers agreed. |
| 13:37 | Two external DNS routes fetched the exact HTTP-01 probe bytes. The dedicated Certbot webroot was then used for initial issuance and renewal. |
| 13:38:28 | The production vhost was admitted. The origin presented a system-trusted Let's Encrypt YE1 certificate covering only `alphaworlds.org`, valid through 2027-03-07 12:39:30 UTC. |
| 13:38:47 | With normal DNS and trusted TLS 1.3, the homepage returned 200 and `/health/ready` returned 200 with `0007_blind_archives`. Anonymous POST to `/mcp` returned 401. HTTP redirected to the matching HTTPS path and query with 308. |
| 13:39:31 | A Certbot renewal dry-run scoped to `alphaworlds.org` succeeded against the staging CA. The saved deployment hook ran, preserved the Nginx master, replaced its workers and verified that the live leaf matched the stored production certificate. The renewal timer was enabled and active. |
| 13:40:22 | The operator's normal external network route repeated all four HTTP and HTTPS checks. An explicit bypass of that route still encountered a cached negative DNS answer at that time. |

Three existing HTTPS sites kept the same homepage status and leaf certificate in samples before, during and after the project vhost reloads. External checks of the same three sites matched their baseline after admission. Fingerprints for all 40 unrelated Nginx configuration sections and metadata for all 15 other certificate renewal configurations matched after issuance and the renewal exercise.

The production admission marker enabled monitoring of HTTP, the worker and full checkpoints. The backup and monitor timers were active. The shared volume remained 97% occupied with 2.62 GiB available, triggering the only reported alert. At this checkpoint GitHub credential provisioning and the real sign-in callback were still pending.

## External browser verification

Four signed-out Chrome tests passed against `https://alphaworlds.org` in 1.4 minutes. They exercised mobile and desktop navigation, the theme and keyboard controls, the live world catalogue and a published manifest, community pages, the privacy notice and terms, and the signed-out Agent, settings and Connect pages. Connect displayed the canonical MCP URL. A separate anonymous MCP `initialize` request received HTTP 401 with a Bearer challenge and request ID `91afc5c6-1208-4e3d-8be4-182a8e1bab79`.

In the first run Chrome passed the navigation test. Three Playwright API request fixtures used the workstation resolver, which still cached the earlier NXDOMAIN. The successful run used the workstation’s normal outbound HTTPS proxy for both Chrome and the request fixtures, with public hostname resolution and certificate verification enabled.

## 正式 GitHub 登录 · 2026-12-07 UTC

13:59:25，仅重建生产 API 后，首页及数据库就绪检查均返回 200，数据库版本为 `0007_blind_archives`，匿名 MCP 返回 401。Web 与 worker 的容器标识和启动时间与重建前一致。

生产源站和运维端外部网络分别于 13:59 和 14:00 通过公信 HTTPS 请求登录入口，均收到 GitHub 授权页的 302 跳转。两次均核对了回调地址 `https://alphaworlds.org/internal/auth/github/callback`、OAuth state 和 PKCE S256。源站还验证了登录流程使用的 Cookie 具备 Secure 与 HttpOnly 属性。

真实浏览器回跳、Agent 凭据和退出登录的验收由 OAuth 负责人记录在 [GitHub 验收记录](github.md#production-ac-01)。
