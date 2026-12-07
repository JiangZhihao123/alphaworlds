# AlphaWorlds V0.1 预发布运维

## us-2 的资源与边界

2026-12-07 UTC 实测，us-2 为 x86_64 KVM 客机，4 vCPU、3979 MiB 内存，检查时约 2.2 GiB 可用，1 GiB swap 约 98% 已用。78 GiB 根卷已用 93%，初次检查有 5.9 GiB 可用。Docker 29.1.3、Compose 2.40.3、PostgreSQL 17.9 与宿主 Nginx 已在用。80、443、5432 及多个内部端口由已有服务占用。宿主没有 `/dev/kvm` 或嵌套虚拟化 CPU 标志。

共享 PostgreSQL 有 17 个可连接的非模板数据库，其中 11 个对 PUBLIC 授予 CONNECT，16 个授予 TEMPORARY。使用现有 PostgreSQL 17 二进制创建了项目实例 `alphaworlds-staging-pg`，只监听 Unix socket。该实例的 PGDATA、HBA、进程、连接数和内存额度都独立。初装占盘约 62 MiB，进程组约 28 MiB。API、可信 worker、Web 的内存上限分别为 384、640、224 MiB，CPU 上限分别为 0.5、0.5、0.3 核，PG 上限为 224 MiB、0.5 核。

| 位置 | 内容与权限 |
|---|---|
| `/srv/alphaworlds-staging` | pgdata、objects、runner、backups、status、releases。均专属本项目 |
| `/etc/alphaworlds-staging` | app.env、worker.env、migrate.env、ids.env 为 root 0600。另存 Compose、Nginx 配置与备份公钥 |
| `/usr/local/libexec/alphaworlds-staging` | 上线、监控、加密备份及恢复演练脚本 |
| `/run/alphaworlds-staging-pg` | socket 端口号 18443。容器中挂载到 /run/aw-pg |
| 操作机 `~/.local/share/alphaworlds-staging/` | recovery-key/ 仅本机 0700，checkpoints/ 留存加密副本 |

## 准备与配置

在已核实 us-2 主机公钥的操作机上，从审查过的项目根目录运行 `infra/ops/prepare-staging`。它复用本机专属 OpenPGP 恢复密钥，只上传公钥；安装项目 unit、角色和配置。重跑保留现有凭据。已有公钥不相符会终止。备份私钥需要另行离线保管，丢失将导致现有密文无法恢复。系统管理员变更 PostgreSQL 参数后，按参数类型对**项目实例**执行 reload 或在维护期重启。

| 进程 | 运行契约 |
|---|---|
| API | aw_app 登录，PUBLIC_BASE_URL、COOKIE_SECRET、AW_DOWNLOAD_SECRET、AW_ENV=staging、AW_STORAGE=filesystem；观测目录只读，预测器目录可写。真实 GitHub 登录使用同一 app.env 中的 GITHUB_CLIENT_ID、GITHUB_CLIENT_SECRET |
| 可信 worker | aw_worker 登录。AW_OBSERVATION_DIR、AW_PRIVATE_DIR 可写，AW_PREDICTOR_DIR、AW_MARKET_SOURCE 只读。私有报告和真值仅在此容器可见。入口为 python -m aw_api.worker |
| 迁移 | aw_migrate 登录并拥有项目库，用 alembic upgrade head 执行版本化的显式授权。应用和 worker 均非数据库所有者 |
| Web | Next Standalone，INTERNAL_API_URL=http://api:8000。无数据库、OAuth 或签名密钥 |
| 独立执行节点 | worker 容器 network_mode=none。仅 worker 映射 /run/aw-runner，OpenSSH 通过 /usr/bin/nc -U 读取 /run/aw-runner/socket/broker.sock。AW_SANDBOX_HOST、PORT、RUNTIME、KEY、KNOWN_HOSTS、SOCKET 使用 AW_SANDBOX_ 前缀设置于 worker.env。资格测试、反向 SSH 会话、专属强制命令身份与主机公钥由 runner 的部署流程维护。通道断开时须报告执行不可用 |

三套 DATABASE_URL 均使用 SQLAlchemy 的 postgresql+psycopg 驱动。容器目标是 Unix socket。不要输出 env 文件、展开后的 Compose 配置或 Docker inspect 的完整内容。新生成的 COOKIE_SECRET 和下载签名密钥相互独立。GitHub OAuth 回调为 `PUBLIC_BASE_URL/internal/auth/github/callback`。正式运行须配置真实项目的 OAuth 客户端及 HTTPS 域名。

按科研数据文档取得锁定的原始文件，从操作机执行下面的命令。install-market 校验完整 SHA-256 后以 root:awstagefiles 0440 发布；Web、API 和不可信预测器均不挂载此分区。

```sh
ssh -T us-2 'sudo -n /usr/local/libexec/alphaworlds-staging/install-market' < data/market/pool_hourly_data.parquet
```

## 使用门禁发布到回环地址

1. 将已审查版本整合到私有仓库 master。CI 使用临时 PostgreSQL 17、三套角色、锁定依赖、真实 FastAPI、Next、Nginx 和 Chromium。浏览器的公开页面测试可在空库运行；真实 GitHub 登录、外部 MCP 客户端和独立执行资格须额外验收。
2. 从 master 手动运行 `staging-images.yml`。它重新执行 CI，在 GitHub 托管 Linux 环境构建并检查 linux/amd64 server/web 镜像，写入提交 SHA，上传 1 天有效的私有镜像包。仅在已有 Actions 用量范围内运行。
3. 在持有现有 SSH 权限的操作机运行 `infra/ops/deploy-from-ci ACTIONS_RUN_ID`。脚本核查私仓、工作流、分支、成功状态、提交标签、架构和 SHA-256，再通过 SSH 导入镜像。us-2 免构建；导入前要求两倍镜像展开尺寸加 2 GiB 可用盘，启动前要求剩余至少 2 GiB 磁盘和 1 GiB 可用内存。
4. 应用脚本取得发布锁，制作加密备份，暂停本项目 worker，再以单独身份迁移。Compose 启动一个 API、一个可信 worker、一个 Web；独立的 Nginx 进程在 `127.0.0.1:18440` 上将 /internal、/mcp、/downloads、/health 交给 API，其余请求交给 Next。API 和 Web 的调试端口仅绑定宿主回环 18441、18442。检查首页、两项健康检查和未授权 MCP 的 401 后原子保存 release SHA。
5. 使用 `ssh -NT -L 127.0.0.1:18440:127.0.0.1:18440 us-2`，从操作机访问 `http://127.0.0.1:18440`。在此同源地址运行 Playwright、授权外部客户端、验证作用域与真实生成/评测。在项目宿主上可用以下命令创建一个小批次。检查 READY 与磁盘占用后再扩批。

```sh
sudo -i
export AW_RELEASE="$(cat /srv/alphaworlds-staging/status/deployed)"
docker compose --env-file /etc/alphaworlds-staging/ids.env -f /etc/alphaworlds-staging/compose.yml run --rm --no-deps worker python -m aw_api.generate --mode training --world-type controlled --count 1
```

失败的事务迁移会恢复原 worker。发布只接受前后版本兼容的迁移。新服务未通过 smoke 时会尝试原镜像并重测；恢复失败则停掉项目入口及容器，保留数据库和备份。需要手动回滚兼容版本时，对仍在宿主的已验证镜像执行 `sudo /usr/local/libexec/alphaworlds-staging/apply-staging PREVIOUS_FULL_SHA`。保留最近成功镜像，禁止在共享宿主上全局 prune。

## 备份、恢复与监控

每日 03:15 UTC 后十分钟内及每次迁移前，项目 timer 对数据库做一致性 pg_dump，自科研对象目录归档已发布的不可变字节，分别流式加密，以快照目录原子发布并保留 14 天。临时文件不参与归档。[账户擦除](account-erasure.md)与备份共用 `backups/.lock`，覆盖数据库快照到对象归档的窗口。每个加密文件在共享机上的上限为 512 MiB，备份前检查估计体积并预留 2 GiB。任务失败时不发布新快照。市场归档和身份数据也在加密范围内。

```sh
infra/ops/backup-drill                  # 生成新备份、取回加密副本并演练
infra/ops/backup-drill 20261207T100556Z # 复核初装时的历史备份
ssh us-2 'systemctl list-timers "alphaworlds-staging-*"'
ssh us-2 'sudo -n cat /srv/alphaworlds-staging/status/monitor'
ssh us-2 'sudo -n journalctl -t alphaworlds-staging-monitor --since today -o cat'
```

演练核对密文摘要，解密并验证 OpenPGP 完整性，在独立临时数据库事务恢复，校验操作标记与表数后只删除该临时库；文件恢复到本机 0700 临时目录，验证分区、标记和已封存的市场输入哈希，退出后清理明文。操作机保留加密副本。每日自动备份落在 us-2，本机副本随演练更新；宿主整盘丢失时，恢复点取决于最近的异机副本。24h RPO、4h RTO 是运营目标。本机丢失或原主机毁损的场景还需要独立保存的恢复密钥。

现场恢复先冻结项目写入，保留故障现场。在干净的隔离实例重建三个角色及环境，使用选定快照恢复应用库、实例权限、同一快照的对象文件和所有权。切换前取得最新的独立擦除日志，按[账户擦除的恢复步骤](account-erasure.md#restoring-a-checkpoint)重放删除记录。核对 Alembic 版本、附件 SHA、授权范围、训练/盲测隔离及健康检查后再切换。跨主机恢复须使用安全渠道重配 OAuth、执行节点等第三方凭据。不要覆盖唯一仍可读的源库。

监控每五分钟执行。磁盘超过 80%、超 25 小时无新备份、数据库/进程/HTTP 不健康、队列最老任务超过 10 分钟或五分钟内 HTTP 5xx 超过 5% 会使 systemd 检查失败，并在状态切换时写入本机告警日志。已部署状态增加 MCP 请求/2xx/最大延迟、观测下载、DB 连接及队列、生成和评测计数。网关日志仅含请求类别、状态和延迟。项目尚无外部告警接收人，R2 实际下载、执行超时细分和现金预算需要对应提供方的指标。

## 应急与公开发布

- 凭据泄露时撤销受影响 Agent token 或 OAuth 客户端凭据，轮换受影响的角色密码与 env，重建该服务。COOKIE_SECRET 轮换会影响现有会话，AW_DOWNLOAD_SECRET 轮换会使已签发的本地下载票据失效。使用脱敏的 trace/job ID 核查暴露范围。
- 执行节点或真值泄露事件立即停专属网关与 worker，切断 runner 通道，撤销项目执行身份或对象签名身份，保存受限审计证据。隔离受影响世界、标记污染的盲测结果，完成跨任务权限和重新签发验证后启用。
- 紧急暂停可用 `sudo systemctl stop alphaworlds-staging-gateway`，随后以当前 release 的 Compose 配置执行 `stop api worker web`。紧急暂停保留备份、状态库和已有任务。维护结束后从已验证 SHA 走发布脚本。公网 Nginx 与共享 PostgreSQL 不参与这些操作。
- 发布负责人逐一核查规范 AC-01 至 AC-12 的版本与实测证据。准备正式项目域名、TLS、GitHub OAuth、最小权限 R2、独立执行节点和离机恢复，确认监控接收与回滚能力后，才切换正式入口并做生产 smoke。正式域名设置 PUBLIC_BASE_URL 为实际 HTTPS origin，/mcp 与私有路由禁止缓存，私有对象按角色分桶。M6 科研效果不影响此门禁。

## 2026-12-07 UTC 初装验收

数据库三种登录角色均从项目 socket 通过 SCRAM 验证，无超级用户、CREATEDB、CREATEROLE、BYPASSRLS 权限，且不能访问 aw_ops schema 或维护库。PG socket 与角色权限、Compose 语法、systemd 单元、真实每日 timer 已核查。独立 Nginx 曾短时绑定 127.0.0.1:18440，对异常 Host 实际返回 421，对尚未启动的上游返回 502，journal 仅出现类别、状态和延迟。该入口在应用部署前保持停止。

首次加密快照 20261207T100556Z 的数据库和对象标记均恢复一致，临时库清理后计数为零。快照 20261207T102001Z 再次独立恢复成功，包含一张运维校验表、五个文件分区和两个文件，其中授权的市场 Parquet 为 14,313,055 字节，恢复后 SHA-256 为 `ed88166e388b3acf000783c354ba5888434f4c22a50c8e120cd8a6bb3dbdc58f`。完整产品数据恢复须在应用迁移、生成和提交后重测。实测 93% 磁盘告警和备份恢复后告警状态变化。共享 Nginx 与 PostgreSQL 均保持原有 2026-11-14 启动时间。

私仓资源名盘点时 Actions runner、环境、变量和 secrets 均为零。已启用的 Nginx 站点名、列出的证书名未匹配 AlphaWorlds。已有 Cloudflare 管理会话列出一个 R2 bucket，其名未匹配本项目。尚无已核实的正式域名、证书、项目 R2 凭据和常驻专用执行主机。另一个工作流在操作机独立 Lima 中验证 staging runner；可用性取决于操作机、外接盘及 SSH 隧道。
