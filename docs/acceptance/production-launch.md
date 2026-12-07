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

## 2026-12-07 · 正式站原生 MCP 浏览器授权及 SEO

15:11:24 UTC，生产准入 `b0628d54b67bb66aed8b40c8d37c39c6002e82a2`。API、worker 和 Web 直接复用[私有 staging 实测](staging.md)的 Linux AMD64 镜像。15:11:28 UTC，外部网络使用公信 HTTPS 确认数据库就绪版本为 `0008_mcp_oauth`。匿名 MCP 返回 401 并包含正式资源发现地址。授权服务器发布注册、授权、令牌和撤销端点，支持 PKCE S256。

15:08:26 UTC 开始维护，只暂停项目入口与写入。新完整检查点 `20261207T150829Z` 在外置 SSD 核对了 218 项摘要，数据库、科研输入和对象索引可解密，并核对独立擦除日志。在隔离的 PostgreSQL 17 冷副本上，旧版 API/Web 及 MCP 按 0007 正常启动。0007 和 0008 分别在临时数据库执行了实际灾备隔离 SQL。迁移角色在副本通过后升级原生产库。冻结前、候选库与正式准入前的 33 张既有业务表摘要一致，保留 42 个世界、2 条分配、2 次提交、2 次评测及 2 个 Agent 版本。worker 复核了自身数据库角色、市场文件、数值环境与已冻结的科学证据。原库保留同一数据目录，15:12:00 UTC 完成临时副本清理。

仅更新本项目的 Nginx 站点。维护和正式切换均使用平滑 reload，主进程保持运行。三个对照站的状态和证书保持一致，其他 40 个配置段与 15 份证书续期配置的指纹均通过核对。公网 HTTP 继续保留路径与查询并 308 转向 HTTPS，缺失的 HTTP-01 挑战路径返回 404。复核时生产定时备份与监控均处于活动状态，可用磁盘 2.85 GiB，可用内存 1.53 GiB；唯一告警为既有共享磁盘占用率超过 80%。

在普通外部网络用爬虫 User-Agent 获取了五个公开页面。它们的 canonical、Open Graph 和 Twitter 元数据均指向正式站，首页包含 WebSite JSON-LD；站点地图列出的 URL 与五个公开页面完全对应，`llms.txt` 指向相同的公开入口。设置页和带 Agent 查询参数的 Connect 页面均返回 noindex。以上为 HTTP 输出实测，搜索引擎收录需由搜索引擎自身确认。

### 正式客户端回执与回退材料

15:12:17 至 15:18:54 UTC，Codex 和 Claude 分别用默认回调，经真实浏览器授权访问各自已有的私有 QA Agent。新进程各发现 7 个工具，读取到 1 条分配、0 个批次和 1 个版本。两个客户端均获授读写研究权限，本轮只调用历史读取。只读数据库复核确认两项授权的实际回调均与各自注册的协议、主机和路径相符，S256 challenge、访问与刷新令牌签发、使用和撤销均为 2/2。两款客户端的旧连接在撤销后均被拒绝读取历史，客户端没有显示 HTTP 状态码。世界、分配、提交、评测与 Agent 版本的全站计数在窗口前后分别为 42、2、2、2、2。

15:18:55 UTC 复核，staging 的 server/Web 本机均保留 `858e88fa` 与 `88763fa1` 镜像，生产的 server/Web 均保留上一正式版 `858e88fa`。staging 与生产迁移前的 0007 加密检查点分别为 `20261207T144823Z` 和 `20261207T150829Z`。旧镜像要求 0007 数据库；0008 开放后的新写入须保留在已选数据库，后续修复应向前兼容。生产在开放前已用真实 0007 冷副本启动上一版并复验就绪、首页与匿名 MCP。

三份旧镜像传输包合计 347,807,979 字节（331.70 MiB）。移走 us-2 上的重复文件前已逐份比对 SHA-256。保留的副本位于操作机外置 SSD 的 `/Volumes/Extreme SSD/AlphaWorlds-build/releases/`：

| 版本子目录 | 保留文件 |
| --- | --- |
| `d9d4f10c385ccd8ce03d733efc3f538bf585154e` | `server.tar.gz`、`web.tar.gz` |
| `31f2f898caa410bfc50f981c05a815cc446ca518` | `web.delta.tar.gz` |

此时 us-2 共享卷实测可用 3,055,484,928 字节（2.85 GiB），占用率 97%。旧传输包继续放在外置盘，为 staging 快照和后续生产备份保留连续运行余量。

15:42:41 UTC，生产既有的小时拉取任务成功将 `20261207T150829Z` 纳入操作机的 14 天保留流程。15:43:02 UTC 再次确认受管副本的 218 项摘要全部匹配外置盘验证副本，源站清单摘要也相同；随后收回约 136 MiB 的临时验证文件。正式加密检查点仍存于源站与操作机原配置的内置卷。上述三份旧传输包仍在外置 SSD。

### 首轮宣传前的基线

2026-12-07 15:57 UTC，从公网复核首页、Connect、五页站点地图、OAuth 发现和数据库就绪状态。匿名 MCP 返回 401。15:59 UTC 的生产库只读查询以两条已记录的验收评测定位到同一个内部账号。排除该账号后，累计注册账号和已完成训练均为 0。内部两次训练均已完成，42 个世界就绪，其中 40 个普通盲测世界可领取，队列待办为 0。生产和预发布的四个备份、监控定时器均处于活动状态。当时尚未采集网页访客和宣传来源，历史访问量无法回填。[两次验收评测](clients.md#production-training-receipt)

### 第一方访问与首次训练统计

`c6f1a70` 的独立注册验收使用本地 GitHub 身份提供方、PostgreSQL 16.11、实际 Remote MCP 和评分 worker。按「完成首训的账号数 / 该来源的注册账号数」计算，第一个账号注册时为 0/1。第一次成功后为 1/1，第二个 Agent 再完成训练仍为 1/1。第二人注册后为 1/2，擦除首个账号后为 0/1，匿名访问计数保持原数。独立 Chrome 158 对同一来源的两个全新浏览器上下文测得 9 次浏览和 2 个访客日。只禁止本站 Cookie 时，连续两次浏览增加 2 次浏览、0 个访客日。真实预渲染在激活后才计数。管理员网页和只读命令返回相同的注册与训练汇总。[指标口径及推广链接](../runbooks/production.md#read-promotion-traffic)

在 `0008_mcp_oauth` 及 `0009_traffic` 的一次性数据库上分别执行了恢复隔离脚本。新库逻辑转储恢复后保留了 2 次浏览、1 个访客日。worker 对统计表和注册来源均无读取权限。主线的统计、身份与 MCP 回归 31 项通过，账户擦除及旧检查点重放另有 1 项通过。

2026-12-07 16:37 UTC，Chrome 从预发布的 `/?utm_source=qa` 打开首页后点击 Connect。数据库在同一渠道记录首页 1 次浏览、1 个访客日，Connect 1 次浏览、0 个新增访客日。访问隐私页和带有 DNT/GPC 请求头的独立浏览器均未增加记录。整个样本期间浏览器发出的网页请求均指向本站。16:37:41 UTC 读回的七天运营报表五项均为 0，匿名报表接口返回 401，管理员页面含 `noindex` 且未渲染数据表。

2026-12-07 16:44:38 至 16:44:49 UTC，独立 Chrome 从正式站首页的 QA 推广链接进入 Connect。本站统计接口对两次上报均返回 204。生产库把两页归到同一个 QA 来源，合计 2 次浏览、1 个访客日。每日标记带有 `Secure`、`HttpOnly` 和 `SameSite=Lax`，到下一个 UTC 零时过期。访问隐私页及带 DNT/GPC 请求头的浏览未增加访客日或浏览量，后者没有收到 Cookie。本次浏览的网页请求均发往本站。

16:45:01 UTC，生产只读角色回读最近 7 个 UTC 日期的报表，浏览量、访客日、Connect 浏览量、注册数和完成首训的账号数均为 0。匿名报表接口返回 401 并禁止缓存，管理员页面没有输出统计表。生产环境现有账号为普通用户，此次通过运维只读命令核对汇总。已复核公开隐私说明、五页站点地图、Connect 提示词和 MCP OAuth 发现地址。[正式站隐私说明](https://alphaworlds.org/privacy#traffic)
