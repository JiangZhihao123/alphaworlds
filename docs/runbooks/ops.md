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
| 操作机 `~/.local/share/alphaworlds-staging/` | recovery-key/ 为原有本机 0700 密钥目录，vault-receipts/ 保存从 us-2 核实的清单摘要，checkpoints/ 为旧演练缓存 |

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
4. 应用脚本持有项目发布锁，制作加密备份，并持有备份/对象锁直到切换完成。它关闭原网关、容器和项目 PG，在单独 socket 启动 PGDATA 的冷副本，在副本上迁移。候选 API/Web 没有发布端口，数据目录只读，候选 worker 不启动。检查不匹配版本的待执行评测、两项健康检查、首页及未授权 MCP 的 401。通过后，持久记录正向切换决定，停候选、提升已测库、启动正式 API/Web；回环网关通过同一组 HTTP 测试后才启动 worker。运维校验读写失败时脚本以非零状态退出。
5. 操作机通过 SSH 访问 `http://127.0.0.1:18440`。项目 Mac 登录后由 LaunchAgent `local.alphaworlds.staging-site` 维护这个回环转发，连接中断后会重连。其他已授权操作机可以使用 `ssh -NT -L 127.0.0.1:18440:127.0.0.1:18440 us-2`。健康检查为 `/health/ready`。在同源地址运行 Playwright 和外部客户端验收。在项目宿主上可用以下命令创建小批次，确认 READY 数量与磁盘占用后再扩批。

```sh
sudo -i
export AW_RELEASE="$(cat /srv/alphaworlds-staging/status/deployed)"
docker compose --env-file /etc/alphaworlds-staging/ids.env -f /etc/alphaworlds-staging/compose.yml run --rm --no-deps worker python -m aw_api.generate --mode training --world-type controlled --count 1
```

普通盲测世界跨账户只分配一次。配置好本版本的校准证据后，运维调度器可对 `controlled` 和 `realistic` 分别定期运行 `python -m aw_api.generate --world-type <类型> --fill-blind-pool <项目世界总量上限>`。命令检查已就绪、正在生成、已保留以及匹配批次的库存，只补足一个普通盲测批次。全局暂停时不入队，达到项目总量上限时返回实际库存。依据当前数据库、对象空间和请求额度设置上限。预注册的版本比较批次使用 [研究协议](../protocol/research.md) 中单独的配置和生成命令。

本流程为单应用实例预留短维护窗口。启动前须有至少 1 GiB 可用内存，以及两倍项目 PGDATA 体积之外的 2 GiB 可用空间。保持项目 PGDATA 自包含，排空旧 evaluator 的活动任务并停掉独立生成、管理及删除作业。保留最近成功镜像。发布工具自行获取发布锁；不要套第二层同一把锁。提前把该版本的 `AW_CONTROLLED_REFERENCE_FILE` 写入 root-only `/etc/alphaworlds-staging/releases/<完整 SHA>/worker.env`，使用同目录临时文件和原子 rename。回滚会重新读取旧 SHA 的配置。已有基础 worker.env 的同名值若专属于某个版本，须先移到该已部署 SHA 的配置下。当前单版本部署在候选库检查活动评测 job 的 evaluator；有不匹配任务即恢复旧版本，闲置的历史 open cohort 只计数。

候选迁移或 smoke 失败时，脚本关闭独立候选，丢弃未对用户开放的副本，按旧 SHA 在原库重新启动并做真实网关 smoke，再启用旧 worker。首次部署失败时仅恢复原项目数据库。原库的数据库标识、业务行、科学绑定、权限和对象均保留。已有活动之后需要回退应用时，目标镜像必须通过当前库克隆的 Alembic 升级和精确 schema 就绪检查；需要更改旧行为时走保留现有数据的向前修复版本。

断电或中断后首先检查 `releases/hold`、`releases/finished` 和项目日志，再执行 `sudo /usr/local/libexec/alphaworlds-staging/apply-staging --resume`。有 hold 时，正常 PG/网关的 systemd 条件阻止开机或 timer 提前打开服务。有 hold/commit 时恢复程序只向前完成切换；无 commit 时仍能取回原数据库和原 SHA。finished 表示已经选择了可接收写入的数据库；恢复只重新启动该版本，全程不执行 schema 降级。若正式网关或 worker 启动失败，修复项目配置后用 --resume 重新就绪；已有用户活动继续留在已选版本。维护和恢复期间不要另行启动项目容器、备份、生成及擦除。生产配置及外部门禁见 [生产部署](production.md)。

## 备份、恢复与监控

每日 03:15 UTC 后十分钟内及每次迁移前，项目 timer 对数据库做一致性 pg_dump，自科研对象目录归档已发布的不可变字节，分别流式加密，以快照目录原子发布。保留期从检查点 ID 的 UTC 时间起算 14 天，VPS 保留最近两个未过期完整检查点。临时文件不参与归档。[账户擦除](account-erasure.md)与备份共用 `backups/.lock`，覆盖数据库快照到对象归档的窗口。每个加密文件在共享机上的上限为 512 MiB，备份前检查估计体积并预留 2 GiB。任务失败时不发布新快照。市场归档和身份数据也在加密范围内。

```sh
infra/ops/backup-drill                  # 生成新备份、取回加密副本并演练
infra/ops/backup-drill 20261207T100556Z # 复核初装时的历史备份
ssh us-2 'systemctl list-timers "alphaworlds-staging-*"'
ssh us-2 'sudo -n cat /srv/alphaworlds-staging/status/monitor'
ssh us-2 'sudo -n journalctl -t alphaworlds-staging-monitor --since today -o cat'
```

演练核对密文摘要，解密并验证 OpenPGP 完整性，在独立临时数据库事务恢复，校验操作标记与表数后只删除该临时库；文件恢复到本机 0700 临时目录，验证分区、标记和已封存的市场输入哈希，退出后清理明文。宿主整盘丢失时，恢复点取决于外置盘上最近一次核验成功的检查点。24h RPO、4h RTO 是运营目标。原有 GPG 私钥仍在操作机受保护的目录中，密钥丢失会影响恢复。

外置盘路径为 `/Volumes/Extreme SSD/AlphaWorlds-staging-checkpoints/<UTC_ID>/`。每个目录仅有 `database.dump.gpg`、`objects.tar.gpg` 和 `SHA256SUMS`。VPS 的目录为 root:root 0700。操作机外置 APFS 已禁用文件所有权，目录设置为 0700，数据保密依靠文件级 GPG 加密。密钥和解密后的恢复文件留在外置盘之外。

在 VPS 安装本版本的 `infra/ops/backup` 和 `infra/ops/staging-vault.py` 到已有的项目 libexec 目录（root 所有，0755）。操作机首次登记时通过 `diskutil info '/Volumes/Extreme SSD'` 独立确认卷 UUID，再运行 `/usr/bin/python3 infra/ops/staging-vault.py install <已核对的卷UUID>`。该命令在操作机的项目目录安装脚本、固定 UUID，并注册 `~/Library/LaunchAgents/org.alphaworlds.staging-vault.plist`。登录时及每小时通过已有的 SSH 主机密钥验证连接 us-2。查看调度状态和上次成功时间：

```sh
launchctl print "gui/$(id -u)/org.alphaworlds.staging-vault"
tail -20 ~/.local/share/alphaworlds-staging/vault.log
```

每次先复核外置盘身份和既有收据。新检查点通过 SSH（或已有且与服务器清单一致的演练缓存）传入临时目录，两份密文分别核验 SHA-256 并用原密钥解密到空设备。落盘后再原子发布并保存清单摘要。回收每个未过期 VPS 副本时，VPS 在 `backups/.lock` 下重验最新两份完整检查点和待删 ID 的全部文件；操作机在同一锁窗口再次从指定实盘读取该 ID 的两个密文及清单，精确匹配后才确认删除。磁盘缺失、摘要变化或连接中断时，未经确认的服务器副本留存。VPS 每次备份前执行到期清除，即使备份空间校验随后失败也能处理已到期数据。操作机每次运行处理外置盘和本机旧演练缓存的到期数据。到期允许删除最后一份副本。

Mac 须登录并能访问指定实盘，SSH 路径及其本地代理须可用。Mac 或盘离线时异机恢复点会变旧，VPS 超过两份的未到期副本会累积；空间不足时新的备份会因 2 GiB 预留校验失败。重新挂载并联网后可用 `launchctl kickstart "gui/$(id -u)/org.alphaworlds.staging-vault"` 补跑，核对上次退出状态及回收数量。离线介质上的到期密文须在恢复访问后清除；确认各处都已到期再清理相关擦除日志。若收据与实盘不符，保全仍可读副本并核对原始 SHA256SUMS，恢复缺失或受损的准确字节后再重跑。恢复特定历史点可直接运行 `infra/ops/backup-drill <UTC_ID>`；更换故障 VPS 的离线恢复可用 `staging-vault.py locate <已登记的卷UUID> <UTC_ID>` 核验并定位目录。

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

## 2026-12-07 隔离发布演练

独立 Debian 13 VM 使用 systemd、Docker Compose 2.26.1、PostgreSQL 17、项目 Nginx、实际 linux/amd64 镜像（arm64 宿主经 Rosetta 执行）。旧版 d9d4f10 在 0004 实库生成一个受控训练世界，测试账号领取后提交表达式，worker 完成评测并保存私有报告。负对照候选用 f3b46a8 服务代码和真实 0005 迁移构建，仅在演练镜像中移除 MCP 路由。独立 socket 实测 schema 已到 0005，迁移登记了既有规则，两项容器健康检查均通过，候选没有宿主端口或 worker；正常 smoke 收到 MCP 404，拒绝候选。恢复后原网关就绪报告 0004，原 worker 运行。使用固定 pg_dump restrict key 比对完整逻辑转储，以及对象目录全部 8 个文件的路径和 SHA-256，逐项一致。随后正常候选提升 0005，历史绑定保持原值。

在同一 VM 的新 worker 镜像中实际生成 1,024 个参考世界，独立审计通过；使用 SHA 专属环境文件生成受控盲测世界并冻结私有证据 `6286393f42e4817a35af182e5d9f454216c7db6d1f048ce9deb5faffc694f411`。再触发普通 MCP 404，恢复后完整库转储、16 个对象及恢复文件、worker 的 SHA 专属参考输入均一致。该证据仅标识演练构建。正式应用仍需在自己的发布构建及节点上验收。

还验证了两侧的中断窗口。发布写入 hold 后、旧 worker 仍在运行时对发布进程施加 SIGKILL，--resume 先关闭原入口和容器，再恢复原库；worker 容器 ID 已更换，完整转储及所有对象一致。候选获准后强制真实网关启动失败，正式 API/Web 被停止、worker 未启动；在已选数据库提交一个新测试用户，修复网关后 --resume 保留该行及冻结证据。竞争发布被锁拒绝。同一旧版本的一个未完成评测 job 与一个闲置 open cohort 并存时检查拒绝发布；剩余同一个闲置 cohort 时检查通过。
