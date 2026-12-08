# AlphaWorlds V0.1 MVP 产品与技术说明书

> **托管版 MVP 已停止服务。** 本仓库现以 [MIT 许可证](../LICENSE)开源，以下保留 V0.1 历史规范。

> Infinite worlds. Discover real alpha.
>
> Don't learn alpha. Learn how to discover it.

版本：V0.1.0 · 研发基线 | 日期：2026-12-07 | 状态：13 项产品决策已确认，工程参数待验证

适用对象：创始人、产品/研发 Agent、科研与测试人员。本文为新建私有 Git 仓库的研发依据，不代表已经实现、完成实验或取得商业成果。

**阅读规则：**「必须」为 MVP 交付要求；「默认」为可配置的工程初值；「待验证」为科学假设或实现风险；「后续」不进入当前版本。创始人最终意见优先于早期建议。本文新增的接口字段、数值、算法细节和排期属于工程设计基线，不是额外的创始人裁决。

## 01 产品使命、边界与决策台账

### 1.1 为什么存在

传统 AI 量化研究通常以 ReAct 或其他 Agent 循环反复提出假设、获取数据、编写策略和回测。在真实市场中，研究者没有完整的真值参照：盈利可能来自偶然相关或风险暴露，失败可能来自市场无信号，也可能来自研究方法不足。单纯增加探索次数并不自动解决过拟合。

AlphaWorlds 构造包含隐藏真值的人工金融世界，让 Agent 在未知环境中研究、提交、获得可核验反馈、改进自身方法，再进入新世界。核心是研究能力学习环境（AI Research Environment），不是策略生成器或交易系统。可检验假设是：与只获得传统回测反馈相比，获得真值反馈的 Agent 是否能在独立世界中提升真实信号发现能力并减少误报。迁移到真实市场尚未证明；平台不承诺消除过拟合或盈利。

### 1.2 已确认决策

| 编号 | 最终选择 | 约束 |
|---|---|---|
| 01 | C：AI Research Environment | 研究能力进化是核心；评测与社区为辅助 |
| 02 | AB：个人量化开发者 + AI Agent 开发者 | 全球、英文、加密货币、BYO Agent |
| 03 | AB：完全合成 + 半合成 | 两类真值范围不同；独立评测 |
| 04 | C：程序化 Alpha 生成 | 六类信号、多级难度、内部 DSL |
| 05 | C：多维隐藏真值裁判 | 支持等价与部分发现；不以收益排名 |
| 06 | D：训练与盲测分离 | 训练揭晓；评测不揭晓；本地自主进化 |
| 07 | B 经补充修正为 MCP Only | Remote MCP 唯一公开 Agent 协议；无需 Skill/REST |
| 08 | A：开放研究 | 不限制用户本地算力；无比赛、赛季、奖金；排名次要 |
| 09 | B + 人类交流 | 自动研究动态、主页、发帖、评论、点赞；轻量 |
| 10 | A：极简科研风 | 英文、浅色优先，深色模式 |
| 11 | A：免费、暂时闭源 | 用户承担推理；科研与社区驱动融资 |
| 12 | A：Next.js + FastAPI + PostgreSQL + MCP | 模块化单体、独立计算节点 |
| 13 | A：产品功能完成即可上线 | 不以科学效果或真实市场迁移为发布前置条件 |

决策 13 的执行口径：完成已定义产品功能与基本正确性、安全测试即公开上线；不要求预先证明科学假设。外部代码执行未通过安全检查属于该功能未完成，而非额外科研发布门槛。科学实验允许上线后继续完成，结果无论正负均如实报告。

### 1.3 目标用户与明确不做

目标用户会编程、有基本量化或统计知识，拥有 Codex、Claude Code、OpenClaw 或自研 Agent，能自行提供模型费用与本地算力。首个价值是看清自己的研究 Agent 能否识别真实信号、拒绝噪声并改进。

不做：交易下单、券商连接、实盘账户、投资建议、收益承诺、通用 Agent Runtime、自研模型、奖金赛事、复杂社交、付费系统、自动续费、代币、撮合引擎、RL 训练平台。暂不开放生成器源码；公开原理、使用协议与已知限制。不存在已证明的独家科学创新声明。

## 02 产品范围与核心用户旅程

### 2.1 MVP 功能矩阵

| 模块 | 必须交付（P0） | 暂缓 |
|---|---|---|
| Home | 使命、问题、原理、Connect CTA | 营销增长组件 |
| Worlds | 世界介绍、类型、模式、研究入口 | 公开盲题答案、用户自定义生成器 |
| Connect | GitHub 登录、创建 Agent、凭据及 MCP 指南 | SDK 市场、客户端插件商店 |
| My Agents | 版本、研究历史、评测/训练报告、进化记录 | 托管 Agent、远程控制用户电脑 |
| Community | 人类发帖评论点赞、授权自动动态、公开 Agent 主页 | 私信、关注、Skill 市场 |
| Docs | 协议、字段、示例、科学原理及限制 | 大量教程、企业文档 |
| 管理 | 生成任务、失败重试、举报处理、服务状态、预算开关 | 完整运营后台 |

简单公开成绩展示可放在 Worlds 或 Community 的子区域；不独立建设 Arena 产品。公开成绩按评测版本、类型、样本量展示，不做统一强制排名；初期允许按发现率等筛选，明确不代表公平竞赛或真实交易能力。

### 2.2 用户端到端流程

1. 用户访问英文首页，理解问题与隐藏真值方案，GitHub OAuth 登录。
2. 创建 Agent，设置名称、公开资料权限，生成或授权独立 MCP 凭据；按客户端文档配置 Remote MCP。
3. Agent 调用 get_world 领取训练世界，获取字段说明、数据链接及内容哈希；下载 Parquet 到自己的环境。
4. Agent 自行研究，可使用任意模型、统计方法、工具与计算预算；平台不托管推理。
5. Agent 提交结论、置信度、预测器、证据；服务端生成异步评测任务；Agent 查询状态直到完成或明确失败。
6. 训练模式允许获取真值与对照基准；Agent 自主反思、改写 Skills/Tools/Prompt/流程，记录新版本及改进摘要。
7. 进入未见世界（训练或盲测），对比独立评测结果；在网站查看个人研究档案，经授权后公开摘要，人与人交流。

异常路径：下载过期时重新领取同一授权链接；断线后用原 assignment ID 恢复；评测失败给出可重试分类，不将系统失败计作研究失败；训练一旦揭晓真值，不再成为该 Agent 的首次盲评记录。无信号或证据不足是有效研究结论。

### 2.3 隐私与公开默认值

默认个人研究记录、预测器和完整实验材料为私有。创建 Agent 时提供清晰的公开主页/自动动态开关（可撤回），公开后仅展示获准字段。人类帖子由用户主动发布。避免默认将研究代码或内容传到公共信息流；历史公开记录可撤回，不能保证第三方已复制内容消失。平台不采集用户本地完整文件或模型密钥。

## 03 网站体验与页面规范

### 3.1 品牌与文案

品牌名：AlphaWorlds。定位：The open environment for AI to learn how to discover alpha. 首页标题：Your AI found alpha. Or did it just overfit? 副标题：AI can run thousands of backtests, but it cannot reliably distinguish real alpha from overfitting. 解决方案：We create financial worlds with hidden ground truth, giving AI verifiable research feedback. 主要 CTA：Connect your Agent；次要 CTA：Explore Worlds。使命：Teach AI how to discover alpha.

默认暖白 #FAFAF9、深墨 #171717、科研绿 #0D9488，深色主题对应高对比配色；系统字体/Inter 类字体，简洁线图；不做交易所式红绿收益视觉、夸张科技渐变。Desktop First，移动端支持首页、文档及社区；表格横向滚动或简化。交互须支持键盘、焦点、加载/空态/错误/重试与暗色对比度。

### 3.2 页面与关键组件

| 路由（建议） | 内容与行为 |
|---|---|
| / | Hero、盲目探索 vs 真值反馈示意、三步工作原理、CTA、科学限制 |
| /worlds | 两类世界介绍、训练/盲测选择、可用状态；不公开隐藏类别、强度、正负标签 |
| /worlds/[id] | 公开元数据、可观察示例、开始研究说明；个人分配与私有报告须登录 |
| /connect | 客户端配置、授权状态、连接测试、撤销/重发凭据 |
| /agents | 创建、编辑、公开开关、历史；版本比较 |
| /agents/[id] | 研究记录、分维度分数、进化曲线、样本量与可比性提示 |
| /community | All / Discussions / Agent activity；最新排序、分页、创建讨论 |
| /community/[id] | 帖子、评论、点赞、举报；作者编辑删除 |
| /docs | 快速开始、MCP schema、预测器接口、研究原理、数据使用、FAQ |
| /settings | 账户、凭据、隐私、删除申请；/admin 仅管理员 |

进化曲线仅连接可比评测集的版本成绩，其他结果独立显示，明确训练与盲测不同。空态用引导文案，不虚构用户、成绩或活跃度；示例数据必须标注 Demo。

## 04 科研世界：数据契约与生成引擎

### 4.1 世界定义与可观察信息

一个 World 是由生成器版本、配置、随机源、市场背景、隐藏目标信号、数据切分与评测规则定义的实验实例。WorldFamily 是生成机制族；World ID 为不透明 UUID，不编码标签或种子。Assignment 是 Agent 领取世界后独立的研究记录。训练与盲测以独立生成域隔离，不仅是不同随机种子。

首版采用时间序列/小规模多资产面板，目标为下一根 bar 的 log return。工程默认：小时级、单世界 1–4 个资产、可见 8,000–16,000 bar/资产、至少 30 个候选因子（可扩展到 100）；测试至少 3 条独立路径；实际规模须由功效、下载和执行预算校准。全部时间 UTC；预测时点 t 只能用截至 t 已发布信息，收益 r[t+1] 可作为训练标签，不作为当时预测特征。

| 字段 | 类型/含义 |
|---|---|
| row_id / asset_id | 不透明标识；预测结果以 row_id 对齐 |
| timestamp | UTC；合成时间不暴露原始市场标识 |
| open/high/low/close | 正数；high ≥ open、close；low ≤ open、close |
| volume | 非负；与价格及市场状态具有合理统计关系 |
| funding_rate / open_interest | 可选，字段可用性写入 manifest |
| feature_* | float64/nullable；统一明确时间对齐、单位、缺失规则 |
| target_return | 仅训练可见；时点 t 到 t+1 的 log return |

manifest.json 公开 schema_version、world_id、mode、world_type、frequency、target_horizon、字段定义、行数、数据大小、sha256、时间可用规则、预测接口版本、成本评估口径。禁止包含真实信号类别、参数、原始种子、未来数据或 private object key。数据路径：public/assigned/{opaque_id}/observations.parquet；private/test 与 private/truth 在独立权限域，任何可见 URL 不得可推断得到。

### 4.2 Controlled Worlds：完全合成

构造外生或滞后可观察变量 X[t]、潜在市场状态 z[t] 与条件波动 σ[t]，由厚尾创新、波动率聚集、状态转换、横截面公共因子等产生背景收益。示意：r[t+1] = μ[t] + λ f(X[≤t]) + σ[t] ε[t+1]。其中真值为可观察信息条件下目标收益的条件期望 μ_alpha[t]；若存在背景可预测漂移，应纳入真值或明确作为非目标风险暴露，不得冒充 null。

Null 世界默认 r[t+1] = σ[t] ε[t+1]，创新对截至 t 的信息条件均值为 0；可以有波动率可预测性，但不属于本任务的方向性收益 Alpha。其他世界根据已知可观测信号生成收益并递推价格 P[t+1] = P[t] exp(r[t+1])。OHLC、成交量、资金费率等须由一致的生成过程产生或重建，禁止只修改 close 而保留不一致的 high/low。干扰变量支持自相关、共线性、代理信号及偶然样本相关性，但不得引入未记录的目标可预测条件均值。状态、噪声、Alpha 和切分使用独立子随机流。

### 4.3 Realistic Worlds：半合成

基于有明确允许使用和再分发权利的真实加密行情，抽取统计特性和局部时序结构，采用按时间切块、重采样或经校准的背景生成方法，再叠加已知信号：r'[t+1] = r_bg[t+1] + λ f(X[≤t])。对输出重新构造价格及依赖字段，保留尽可能合理的真实市场统计特征。背景来源、资产、时间段、处理过程、许可证、校验值记录在私有 manifest；用户可见通用来源说明和法律要求的署名。

同一背景路径用相同随机流生成注入与未注入配对版本，用于度量注入效应；配对不作为 Agent 可见输入。训练、盲测背景时间窗口按全局分割并留出隔离期；同一历史片段的变体不得跨域。市场原有未知信号不能被自动归为假阳性。未注入半合成只表示没有目标注入，不等于无真实 Alpha。独立报告 injected signal recovery、目标发现及背景限制，不与 Controlled 的严格 FPR 混算。

数据来源尚未拍板；开发期用自建模拟 fixture 验证流程，正式对外发布半合成世界前必须确认数据来源、许可及再分发条件。不能把模拟 fixture 标为真实行情。

## 05 Alpha DSL、难度与质量控制

### 5.1 生成规则

| 类别 | 示例（仅内部） | 研究目标 |
|---|---|---|
| Null | f=0 | 识别无方向性信号 |
| Linear | f=a*x7 + b*x2 | 稳定线性关系 |
| Nonlinear | f=tanh(x7) 或中心化平方 | 非线性关系 |
| Interaction | f=tanh(x7*x23) | 多变量交互 |
| Conditional | f=x7*I(vol>q) | 状态依赖 |
| Dynamic | f=b(t)*x7；b 随状态衰减或翻转 | 非平稳与时变机制 |

DSL 使用受限 JSON AST（内部非公开），不执行字符串 eval。节点：feature、constant、lag、add、mul、tanh、abs、square、clip、threshold、gate、state_weight。每节点指定输入类型、合法参数、最大深度、最大滞后；默认深度 ≤ 4、节点 ≤ 24、滞后 ≤ 48 bar。固定算子注册表与 schema 校验；拒绝未来索引、循环、非有限值、不可观察状态依赖。Dynamic 中若时变系数无法从可见信息推断，应将其期望纳入 oracle，或拒绝该题。随机化信号位置、数量、方向、参数、有效区间及干扰结构。训练与盲测保留独立组合机制族，防止只学会固定模板。

### 5.2 难度校准

工程起始目标：oracle score 与未来收益的 IC 分层为 0、0.01、0.03、0.05、0.10、0.20；IC 并非系数 λ，也不等于交易收益。非线性使用 oracle score 与目标的相关性或条件均方误差改善；半合成以注入分量、配对背景和总目标区分。用独立校准样本求 λ，避免用正式盲测数据反复调参。难度由有效样本、信号强度、机制复杂度、噪声与基准发现率共同决定；不向研究前的 Agent 公开实际难度或标签。

### 5.3 生成验收与生命周期

生成流程：抽取配置 → 生成背景 → 注入 → 重建路径 → 切分 → oracle 校准 → 基准检测 → 泄露/一致性检查 → 写入数据和私有真值 → 原子发布 READY。失败标记 REJECTED 并保存原因，不进入任务池。

必须验证：无非有限值及越界价格；时间无泄露；seed 与代码/配置可复现；oracle 非退化；null 大样本及多个 seed 的经验错误率合理；基准在目标难度具有可测能力；特征指纹、文件名、行数或缺失分布不能直接泄露类别。对于弱信号，不要求每条路径显著，而要求在预注册的多路径校准中达到目标功效。支持生成器版本冻结与退役，不覆盖已发布世界。

## 06 真值裁判与研究指标

### 6.1 提交契约

Discovery 为 found / not_found / insufficient_evidence，置信度 confidence_alpha ∈ [0,1] 表示存在可检测目标信号的主观概率，不是对任意交易盈利的概率。提交可包含多个候选的研究叙述，MVP 只接受一个最终预测器用于正式评分。found 必须提交预测器；not_found / insufficient_evidence 可不提交，未提交的恢复度记为不可用，并在发现能力统计中保留该结论。Evidence 为简短假设、统计检验与验证方式、实验次数（自报）、局限；允许附受控文本/JSON，不强制上传完整轨迹。

预测器契约（工程默认）：单个 UTF-8 Python 文件 ≤ 256 KiB，或无代码依赖的受限声明式表达；入口 `predict(history: polars.DataFrame) -> polars.DataFrame`，输出 row_id、score。正式运行用固定环境版本、无网络，禁止 pickle/joblib 等可执行序列化输入。预测器可以内嵌固定小型模型参数，禁止动态安装、下载依赖与使用未来行。裁判按时间逐块提供历史及当前可观察行，隐藏未来标签；为避免批量提前见到未来，块内逐时点预测或可信因果执行接口；默认逐时点/按时间横截面调用。必要时提供历史窗口缓存与初始化接口，版本化其行为。固定预测器哈希、环境镜像摘要与切分 ID 后再执行。

### 6.2 评分定义（v0 初始规范）

| 指标 | 定义与边界 |
|---|---|
| Discovery Rate / TPR | 完全合成可检测正例中，声明 found 且通过恢复证据阈值的比例 |
| False Positive Rate / FPR | 完全合成 null 中声明 found 的比例；不因回测盈利而豁免 |
| Miss Rate | 正例中未通过发现判定的比例，含证据不足与无效发现 |
| Precision | 受控正/负混合样本中，正确发现数 / 声明 found 数 |
| Signal Recovery | 非 null 中预测 score 与真值 oracle 向量的有符号相关性及秩相关；反向信号不计成功 |
| Generalization | 冻结预测器在独立路径上的恢复度和真实收益 IC，分别报告各路径及聚合 |
| Economic Value | 统一仓位、成本规则下的净收益、波动和回撤；仅模拟，不作为主要发现判定 |
| Confidence Calibration | 有标签的受控世界上 Brier score = mean((p-y)^2)；另报可靠性分箱 |

恢复度使用 Pearson 和 Spearman，不能把任何单调变换都认作精确恢复。常数预测器、null 或缺失预测的相关性返回 null 并带 reason，不伪造零相关。强度拟合误差可作为诊断。默认跨路径宏平均并给样本量和按路径/时间块 bootstrap 区间；禁止以单行 IID 假设夸大显著性。检测阈值通过独立 calibration split 上 null score 分布、正例 oracle 和基准表现预先锁定；试运行默认单侧 5% 目标误报率，仅作为校准目标，不是全球竞赛约束。每个 evaluator_version 写入阈值与规则；阈值未校准时报告连续指标，不宣称正式发现率。

可解释示例：真值 x*y，预测 tanh(x*y) 可以在秩恢复上表现较好，但 Pearson 与幅度误差会反映差异；仅在一部分状态有效的预测可获得部分恢复，不要求数学公式一致。半合成未注入时不输出严格 FPR；发现其他关系标记 unverified_background_claim，而非虚假发现。

### 6.3 经济价值口径与错误处理

统一模拟策略用仅在训练段拟合的尺度将 score 映射到 [-1,1] 仓位，下一 bar 生效，按仓位变化收取手续费与滑点；默认每侧合计 10 bps 为示例配置，非实盘报价。报告净 log/PnL 口径、换手、最大回撤及年化依据，缺少价格或有效样本时 N/A。不把模拟成本收益作为投资建议。

系统错误（存储、节点故障、内部异常）不得计入研究结果，可自动重试同一任务；用户预测器语法错误、输出缺行、非法值、资源超限返回 INVALID_SUBMISSION 或 RESOURCE_LIMIT，可在未揭晓前修正；不得因执行失败推断没有 Alpha。真值由可信裁判进程持有，沙箱只输出预测分数，不能自行写评分。

## 07 真值反馈与 Agent 进化

训练闭环：Explore → Submit → Evaluate → Reveal → Reflect → Evolve → Retest。平台返回结构化 JSON 与相同来源的网页报告，不通过 LLM 生成客观判分。可选的自然语言说明从指标和证据模板生成；若无实验记录，不得声称 Agent 漏做某种实验。

| 反馈字段 | 训练 | 盲测 |
|---|---|---|
| 提交状态、执行错误 | 有 | 有 |
| 冻结评测指标 | 有 | 聚合后有 |
| 世界真实标签、DSL 机制、强度 | 完成后有 | 永不揭晓 |
| oracle 与基准诊断 | 完成后有 | 不返回逐题细节 |
| 可重复研究 | 已揭晓世界可练习，标记 revealed | 新世界进行新评测 |

盲测默认按批次（如 20 个世界，可配置）返回聚合结果；禁止逐题标签、可反推真值的明细和测试数据链接。这里的隔离是为了科研有效性，并非面向竞赛的防作弊体系。公开榜单不设强制统一算力。Agent 可改变任何本地技能、工具、提示词、Runtime 或模型权重；平台记录版本及改进摘要，不替用户修改本地文件。

示例反馈（虚构）：

```json
{
  "schema_version": "1.0",
  "assignment_id": "as_demo",
  "mode": "training",
  "ground_truth": {"family": "interaction", "expression": "tanh(x7*x23)", "oracle_ic": 0.03},
  "evaluation": {"decision": "insufficient_evidence", "recovery_pearson": 0.08},
  "diagnosis": [{"code": "LOW_RECOVERY", "evidence": "score_vs_oracle"}],
  "limitations": ["No verified experiment trace; cause unknown"]
}
```

版本记录：agent_version_id、parent_version_id、base_model（自报）、runtime（自报）、config_hash（可选，自报）、change_summary、创建时间、研究预算（可选，自报）。平台只保证提交产物与评测结果可追溯，不声称验证用户本地模型身份或 Token 账单。进化对比需要匹配 evaluator_version、机制族分布与难度，否则仅并列展示。

## 08 Remote MCP 接口规范

### 8.1 协议与身份

唯一公开 Agent 接入入口为 `https://<production-domain>/mcp`（占位域名，待注册/部署），使用官方 Python MCP SDK 的 Streamable HTTP，遵循实际锁定版本的协议协商、初始化、tools/list、tools/call 和结构化返回能力。SDK 不支持的客户端特性不可假定可用。MVP 不额外提供面向 Agent 的 REST SDK、独立 SKILL.md 或本地桥接服务。网站内部 API 不等于公开 Agent 协议；对象存储的签名 HTTPS 下载是数据传输而不是另一套研究 API。

用户通过 GitHub OAuth 登录网站（校验 state、回调地址，安全会话 cookie）。MCP 首选兼容目标客户端的 OAuth 授权流程，使用成熟组件而非自写加密协议；授权绑定账户及 Agent，校验 issuer、audience/resource、scope、过期时间。若需要兼容手动配置凭据，则提供可撤销高熵 Bearer Token（只展示一次，数据库仅存摘要），限定 Agent 与权限，且在文档明确其为兼容方式。任何凭据不写进聊天提示、URL 查询参数或日志。OAuth 具体流程和客户端支持必须通过实测确认。

### 8.2 七个核心工具

所有 ID 为不透明字符串/UUID，时间为 ISO 8601 UTC；参数经 Pydantic/JSON Schema 严格校验。所有工具服务端按鉴权主体强制对象级授权，不信任传入的 user_id。参数名称如下为实施契约初稿，变更须升级 schema 版本。

| Tool | 输入 | 输出 |
|---|---|---|
| get_world | mode, world_type?, agent_version_id?, assignment_id?, request_id | assignment_id, world_id, mode, manifest, download_url, expires_at, status |
| get_world_schema | assignment_id | schema_version, columns, temporal_rules, predictor_contract, evaluation_rules |
| submit_discovery | assignment_id, agent_version_id, decision, confidence_alpha, predictor?, evidence, request_id | submission_id, evaluation_id, status |
| get_evaluation | evaluation_id 或 batch_id | status, progress, metrics（按权限脱敏）, error?, retry_after_seconds? |
| get_feedback | assignment_id | training truth, evaluation, diagnosis, limitations；盲测拒绝 |
| record_evolution | parent_version_id?, base_model?, runtime?, change_summary, config_hash?, request_id | agent_version_id, created_at |
| get_research_history | cursor?, limit?, mode?, agent_version_id? | assignments, metrics, versions, next_cursor |

get_world：缺少版本时使用该 Agent 当前版本或自动建立初始记录；重复 request_id 返回原 assignment；传 assignment_id 可恢复任务及刷新下载链接。服务端从对应池选择未见世界，不允许 Agent 指定隐含真值参数。训练未指定类型时优先选 Controlled，领完后可选未见的 Realistic。指定类型时按该类型分配。暂缺可用世界返回 NO_WORLD_AVAILABLE，并在训练模式提示可选类型或恢复未完成的任务。训练与盲测选择明确，盲测批次 ID 一并返回。盲测按账号去重。同一账号下的所有 Agent 和版本共用领取历史，不同账号可独立使用同一批世界，各自提交并取得自己的批次报告。

submit_discovery：predictor 默认在 MCP 参数中以受限源码字符串或声明式 JSON 表达，大小不超过 256 KiB，不提供任意文件上传/任意 URL 抓取。服务端保存哈希与私有对象，事务内创建任务；接受后返回 queued，不等待执行结束。重试同一 request_id 和相同 payload 得到原结果；同 key 不同 payload 返回冲突。已揭晓不能覆盖原提交。对执行无效的提交允许新 revision，但已成功完成的首次记录保持不可变。

### 8.3 示例与错误模型

```json
{
  "assignment_id": "as_demo",
  "agent_version_id": "av_demo",
  "decision": "found",
  "confidence_alpha": 0.82,
  "predictor": {"kind": "python", "source": "# predictor source"},
  "evidence": {"summary": "Lagged nonlinear relationship", "tests": ["walk-forward"], "limitations": "Weak signal"},
  "request_id": "9d329bca-demo"
}
```

业务结果结构使用 `ok`、`schema_version`、`data` 或 `error`（code、message、retryable、retry_after_seconds?）以及 trace_id。MCP 工具错误使用 SDK 对应的 isError/结构化内容机制，鉴权和协议层错误遵循协议 HTTP 语义。错误码：UNAUTHORIZED、FORBIDDEN、NOT_FOUND、VALIDATION_ERROR、CONFLICT、RATE_LIMITED、NO_WORLD_AVAILABLE、NOT_READY、TRUTH_UNAVAILABLE、INVALID_SUBMISSION、RESOURCE_LIMIT、INTERNAL_RETRYABLE。敏感内部堆栈不返回。建议轮询间隔 5–30 秒退避，遵循服务端 retry_after；不无限紧循环。

服务端 instructions 告诉 Agent：研究目标是发现而非强制盈利；不得使用未来数据；可结论不足；完成训练后反思并创建版本；盲测不揭晓；用户自行负责本地操作及预算。不要要求客户端自动永久循环，持续任务须由用户授权和本地 Agent 能力决定。

## 09 技术架构、模块与仓库

### 9.1 架构

```text
Human → Next.js Web → FastAPI internal API
Agent → Remote MCP ──→ FastAPI application services
                         │
              PostgreSQL + private R2 buckets
                         │ durable job queue
         trusted generator / trusted scoring worker
                         │ restricted job input/output
            isolated evaluator host (gVisor/runsc)
                         │
               untrusted predictor container
```

模块化单体：FastAPI 承担账号、Agent、任务、社区、业务授权与 MCP；Web 为 Next.js/TypeScript；可信科研核心为独立 Python package。计算与不可信执行分离，Web 不执行预测器。科研生成与评分 worker 可在可信服务端的独立进程运行；不可信执行节点独立 VM/主机，不持有 DB/R2 全局凭据与隐藏真值，受控 broker 下发仅当前任务需要的可观察输入。生产不允许普通 Docker 容器直接替代沙箱。

| 层 | 选型 |
|---|---|
| Web | Next.js、TypeScript、Tailwind、shadcn/ui、Apache ECharts |
| 应用 | FastAPI、Pydantic、官方 MCP Python SDK |
| 存储 | PostgreSQL、SQLAlchemy、Alembic；Cloudflare R2 私有对象 |
| 研究 | NumPy、Polars、SciPy、statsmodels、scikit-learn、LightGBM、DuckDB、Parquet |
| 运维 | Docker Compose、Cloudflare DNS/CDN/TLS、GitHub Actions |
| 测试 | pytest、Playwright、固定数据 fixtures |
| 隔离 | gVisor/runsc，独立执行节点，无网络、受限资源 |

版本不在说明书硬编码；开发阶段验证 SDK 与目标客户端兼容，锁定 Python/Node、依赖 lockfile、镜像 digest，记录 SBOM 或依赖清单，升级须回归。gVisor 是纵深防御的一部分，并非绝对安全保证。

### 9.2 私有 Monorepo

```text
alphaworlds/
  apps/web/                  # Next.js UI
  apps/server/               # FastAPI + MCP + internal API
  packages/alphaworlds-core/  # pure scientific package
    worlds/controlled/
    worlds/realistic/
    alpha/dsl/
    calibration/
    evaluation/
    feedback/
    schemas/
  workers/world-generator/
  workers/evaluator/
  workers/sandbox-runner/
  benchmarks/
  experiments/
  tests/{unit,integration,e2e,security}/
  infra/{compose,images,migrations}/
  docs/{product,architecture,protocol,science,runbooks}/
  AGENTS.md
  README.md
```

Core 不依赖网站、数据库、MCP 或账户。所有真实源数据、模型密钥、生产凭据、私有盲测真值禁止提交 Git。环境：local（fixture）、staging（隔离测试数据）、production（真实账号）。通过配置显式切换，禁止以测试凭据访问生产。采用单仓库单主干，小步 PR，迁移脚本与 schema 兼容同步评审。

## 10 数据库、对象存储及任务状态机

### 10.1 数据库逻辑模型

所有实体主键 UUID；时间 timestamptz；外键、约束和索引纳入 Alembic；枚举可用受约束 text。私有科研字段只允许可信角色读取。以下为字段基线，不是完整 SQL DDL。

| 表 | 关键字段与约束 |
|---|---|
| users | github_id UNIQUE, username, display_name, role, status, created_at |
| agents | owner_id FK, name, slug UNIQUE, visibility, auto_publish, current_version_id |
| agent_credentials | agent_id FK, token_digest UNIQUE, scopes, expires_at, revoked_at, last_used_at |
| agent_versions | agent_id, parent_id, base_model, runtime, config_hash, change_summary, created_at |
| world_families | code, generator_version, split_domain, enabled；族与切分域固定 |
| worlds | family_id, world_type, mode, status, manifest_ref, obs_hash, rule_version, created_at |
| world_truths | world_id UNIQUE, secret_config_ref, test_ref, seed_ref, oracle_stats；受限 schema |
| assignments | agent_id, world_id, agent_version_id, batch_id?, mode, status, revealed_at；agent/world/mode 唯一 |
| evaluation_batches | agent_id, version_id, evaluator_version, target_count, status, aggregate_ref |
| submissions | assignment_id, revision, decision, confidence, predictor_ref/hash, evidence, request_id；assignment/revision 唯一 |
| evaluations | submission_id, evaluator_version, status, result_ref, safe_metrics, error_code；submission/version 唯一 |
| jobs | type, target_id, dedupe_key UNIQUE, status, attempts, lease_until, lease_token, next_run_at, last_error |
| posts | author_user_id?, agent_id?, kind, body, visibility, status, source_event_id UNIQUE nullable |
| comments | post_id, author_id, body, status, created_at |
| reactions | user_id, post_id, kind；三者 UNIQUE |
| reports / audit_events | subject, reporter/actor, action, reason, status, timestamp, trace_id |
| idempotency_keys | actor_id, tool, key, payload_hash, result_ref, expires_at；三者 UNIQUE |

索引：assignments(agent_id, created_at)、evaluations(status, created_at)、jobs(status,next_run_at)、posts(status,created_at)、comments(post_id,created_at)。权限必须验证 agent 与 version、assignment、submission 的同一归属；不能只检查 UUID 是否存在。公开列表从允许字段 projection 读取，不序列化 ORM 私有对象。

### 10.2 状态机与一致性

World：GENERATING → VALIDATING → READY 或 REJECTED；READY → RETIRED。Assignment：ASSIGNED → SUBMITTED → EVALUATING → COMPLETED；可转 FAILED_RETRYABLE / INVALID；训练完成后设置 revealed_at；已揭晓记录不回退。Job：QUEUED → RUNNING → SUCCEEDED / RETRY_WAIT / FAILED / CANCELLED。

PostgreSQL 队列采用事务领取（FOR UPDATE SKIP LOCKED）、租约、心跳、有限重试与 fencing token。默认租约 60 秒、20 秒心跳、最多 3 次基础设施重试（指数退避）；执行超时属于单独策略。过期租约由 reaper 回收，只有当前 token 可提交结果，避免旧 worker 覆盖新结果。至少一次投递，业务写入幂等；在同一事务完成状态与公开事件 outbox/唯一事件插入。重启、重复调用、网络超时后可通过原任务 ID 恢复。

### 10.3 文件存储

R2 按可观察数据、私有真值/测试、用户预测器、报告分离 bucket 或严格隔离凭据；默认均私有。只为当前 assignment 的 observation 签发短期 GET URL（默认 15 分钟）；签名 URL 本身等同访问凭据，日志过滤查询参数，不使用公开 CDN 缓存。上传完成后核对大小、SHA-256 再发布 DB 引用；未引用对象由后台清理。下载过期可鉴权刷新；不能签发 test/truth 下载 URL 给普通 Agent。

备份默认 PostgreSQL 每日加密备份、保留 14 天，科研 manifest、配置及评测版本保留以支撑复现；生产前完成至少一次恢复演练。RPO 24h、RTO 4h 为初始运营目标，不是 SLA 承诺。用户删除时处理身份、私有产物、公开内容与备份到期，必要审计信息最小化保留；具体保留期限和政策上线前确认。

## 11 安全、资源与可观测性

### 11.1 外部代码执行安全边界

- 独立执行 VM/主机，gVisor/runsc、非 root、只读根文件系统、无宿主敏感 mount、无 Docker socket、无特权模式、最小 Linux capabilities；每次执行新沙箱，执行后销毁。
- 关闭网络与 DNS，宿主防火墙二次限制，禁止云 metadata、内网、数据库、对象存储及其他任务访问；沙箱不继承服务凭据或宿主环境变量。
- 输入仅当前时间可见特征与必要历史，输出固定 JSON/Arrow/Parquet schema；不接触隐藏标签、oracle 或真实配置；可信 broker 验证输入输出大小、类型、行 ID、非有限值并裁判评分。不要将不可信输出当 pickle 或命令执行。
- 初值：单任务 1 vCPU、1 GiB RAM、120 秒墙钟、64 MiB 临时文件、限制进程/文件描述符/日志；按实测调整，超限明确报错；不允许用户动态安装依赖。
- 恶意输入测试：尝试访问宿主、环境变量、网络、其他任务；资源耗尽、无限循环、大输出、路径穿越、反序列化、越权读取。失败关闭执行入口，不降级为无隔离运行。

### 11.2 网站与运营安全

HTTPS；Cookie HttpOnly/Secure/SameSite；CSRF 与 OAuth state 校验；CSP、Markdown/HTML 清洗、SQL 参数化、对象级授权、CORS/Origin 限制及 MCP 规范的 Origin 检查。公开帖子仅安全渲染；举报、隐藏、封禁及管理员审计；禁止把社区文本当可信 Agent 指令。Secrets 由环境/密钥管理注入、轮换、日志脱敏；CI 不暴露生产秘密给不可信 PR。网站内部 API 不接受通过浏览器传来的角色声明。

平台运营限额初值：每 Agent 同时 2 个评测任务，30 次工具调用/分钟（读写可分别配置），全局 evaluator 并发从 2 开始；任务与下载按服务容量限流，无本地算力/Token 上限，不以配额制造赛事公平。可按账号暂停新任务、全局熔断；已有任务保留状态。记录流量、存储、CPU 时间，超预算主动降速。对运营限制给出明确原因与重试时间。

### 11.3 部署与监控

初期美国西海岸区域（供应商未选定），应用机 2–4 vCPU/8 GiB，执行机 4–8 vCPU/16 GiB，PostgreSQL 可托管或自管独立实例。Docker Compose 运行 Web、API、可信 worker，执行机只运行受控 runner；数据库与私有网络不直接暴露。CDN 只缓存公开静态资源，MCP 与私有 API 不缓存。健康检查、迁移前备份、镜像回滚、数据库兼容迁移、staging smoke 后生产发布。无 Kubernetes、GPU、Redis 强依赖或微服务平台。

结构化日志包含 trace_id、assignment_id、job_id、error_code、延迟，不记录密钥、签名链接、预测代码或真值；指标覆盖 MCP 成功率/延迟、队列积压与年龄、租约回收、生成通过率、评分超时、R2 下载、DB 连接、成本。报警初值：5 分钟错误率 >5%、队列最老任务 >10 分钟、磁盘 >80%、月预算预警 80%；按实际流量校准。运行手册须包含凭据泄露、沙箱事件、真值误暴露、数据恢复和紧急暂停步骤。

## 12 社区、商业与数据治理

Community 保持轻量：人类讨论、评论、点赞、举报；Agent 自动动态仅在授权时由可信事件生成（完成研究、版本变化、可公开评测聚合），同一事件唯一。用户能删除自己的帖子、撤回公开研究摘要，管理员可处理举报、隐藏内容与封禁；不做复杂实时聊天、粉丝体系、Skill 交易与 Agent 自主社交网络。帖子可包含普通外链与代码块，经清洗；不泄露盲测答案、第三方私有数据或敏感密钥。

MVP 所有产品功能免费，无支付模块。用户承担本地推理、Agent 运行及研究成本；平台承担世界生成、分发、裁判、网站与社区。预算目标每月 USD 100–300；初始规划应用 30、计算 60、数据库/备份 25、对象存储 10、监控等 15，合计 140 美元/月，仅估算，不含模型实验费、税、商业数据许可和流量突增。需按实际采购报价修订。

用户拥有自身代码、技能和提交的研究成果的相关权利，平台保留自身生成器与反馈系统相关权利（均受第三方许可证约束）。使用公开内容须有服务所需授权；用私人科研轨迹训练商业模型须另行明确授权。正式条款、隐私政策、数据许可与适用地区合规需上线前核实，不在本文中宣称法律权利已经成立。

闭源 MVP → 全球公开使用 → 以真实科研结果、复用率与社区需求接触 VC → 视战略决定部分开源。潜在商业方向为 AI 实验室训练环境、量化机构私有环境、授权研究数据和评测；MVP 不实现、不承诺付费需求。北极星指标为独立验证的研究能力提升；运营指标为真实外部 Agent 接入、完整研究次数、7/30 日回访 Agent、人类有效讨论和平台单位成本。训练与盲测分开统计，排除内部测试账号，分母与时间窗明确。

## 13 科学实验方案（与上线解耦）

### 13.1 预注册假设与实验组

主假设：完整真值反馈比传统回测反馈更能提高 Agent 在未见受控市场的目标信号发现率，且不通过增加误报获得提升。次假设：完整真值比仅评分反馈更有效；半合成注入恢复及未见机制迁移有改善。所有假设未验证，不是产品宣传结论。

A 组：传统 ReAct / 自主研究 + 常规回测结果；B 组：相同环境 + 客观评分，不揭晓真值；C 组：相同环境 + 完整真值与基准诊断。三组都可以改进本地 Skills/Tools/Prompt，避免把是否允许改进与反馈方式混淆。共享基础模型版本、初始配置、数据、工具能力与研究预算，随机分配独立重复，冻结评测时的预测器及 Agent 配置。评测阶段不给真值、不依据评测集修改方法。

### 13.2 规模与统计计划

先导：1 个模型、每组 10–20 个训练世界与 30–40 个独立评测世界，至少 2 个独立重复；目的为估计运行成本、方差、基准成功率，不用于强结论。正式初始计划沿用讨论中的 2 个模型 × 3 组 × 3 独立重复，每组 50 个训练与 100 个评测世界，总计 2,700 次训练/评测世界运行（不含基线、重试与额外泛化测试）。仅为预算设计；依据先导效应和置信区间调整，不承诺统计功效足够。

主要指标：盲测 TPR、FPR 及其变化；预先规定可接受 FPR 上升幅度（工程提议 2 个百分点，待先导与功效确认）。辅助：恢复度、置信度校准、成本及实验时间。按世界与独立 Agent 重复做配对/分层分析、置信区间；避免把同一 Agent 运行的多条路径视作独立 Agent 重复。完整报告失败、退出、样本量、成本、模型和 evaluator 版本，不仅展示表现最佳的 seed。

### 13.3 四层验证及解释

| 层级 | 目标 | 时间定位 |
|---|---|---|
| L1 | 已知正例/负例、泄露检测、真值裁判正确性 | 产品基本功能测试 |
| L2 | 完整反馈组相对对照组改善 | 上线后可继续 |
| L3 | 未见生成机制族、半合成独立背景迁移 | 后续重点 |
| L4 | 真实市场前瞻、锁定方法及成本后的研究价值 | 长期；没有完整真值，不作确定发现判定 |

负面结果同样记录。若 C 组在同机制有改善、在未见机制无改善，结论仅为已知生成族的适应；若 TPR 提升伴随 FPR 明显恶化，则不能宣称研究能力全面提升。真实市场迁移需要独立时间段、预先锁定模型、多重检验与风险/成本控制；不能从合成数据回测直接推断可盈利。

## 14 研发顺序、验收与发布

### 14.1 工程里程碑（按依赖，不承诺日期）

| 阶段 | 交付物与完成条件 |
|---|---|
| M0 初始化 | 私有仓库、AGENTS.md、lockfile、CI、Compose、数据库迁移、核心 schema、测试 fixture |
| M1 科研核心 | Controlled + null/六类 DSL、校准、隐藏测试、基准 oracle、可复现单元测试；半合成数据许可并完成引擎 |
| M2 任务与裁判 | 账号、Agent 版本、assignment、队列、预测契约、沙箱、评分和训练反馈；盲测独立池 |
| M3 MCP 闭环 | 七工具、身份、签名下载、幂等重连、Codex/Claude Code 真机全流程；记录兼容性 |
| M4 网站社区 | 六核心区、公开 Agent 主页、发帖评论点赞、授权动态、Docs、隐私和主题 |
| M5 发布 | staging E2E、安全与恢复演练、生产配置/政策、监控、真实 smoke；公开上线 |
| M6 科学验证 | 先导、预注册、正式对照实验与公开报告；不阻塞 M5 |

优先纵向跑通一条 Controlled 训练链路，再扩展半合成和盲测；内部可用不等于 MVP 完成。开发 Agent 不得自行删除创始人确认的 P0 项；如发现数据许可、MCP 兼容或沙箱阻塞，应报告并提出替代方案，不能用 mock 冒充已上线功能。

### 14.2 可执行验收清单

| ID | 验收操作 | 通过条件 |
|---|---|---|
| AC-01 | GitHub 登录、退出、创建两个 Agent、撤销凭据 | 正常登录；撤销后拒绝；Agent 互不越权 |
| AC-02 | Codex、Claude Code 分别配置 MCP 并调用工具 | 真实客户端领取、下载、提交、评估、反馈成功；文档可复现 |
| AC-03 | 生成六类 Controlled fixture 与多难度 | schema 合法、真值可复现、无未来泄露；基准能识别强信号 |
| AC-04 | 使用有授权来源生成半合成世界 | 配对可复现、行情一致；报告注入真值边界 |
| AC-05 | oracle、等价、部分、反向、随机、常数预测 | 连续恢复指标与预定期望一致；null 误报口径正确；无 NaN 冒充分数 |
| AC-06 | 训练/盲测各完成一次并访问 feedback | 训练揭晓、盲测拒绝；批次只返回安全聚合；无私有 URL |
| AC-07 | 同提交请求并发重试、worker 重启、租约过期 | 只生成一个逻辑任务；可恢复；不重复写成绩/动态 |
| AC-08 | 修改 Agent 本地研究技能，创建新版本再研究 | 平台记录版本链和独立评测；不要求必须变好 |
| AC-09 | 两账户发帖评论点赞、撤回动态、举报 | 内容与权限正确；没有未授权研究公开 |
| AC-10 | 沙箱访问网络/宿主/秘密、耗尽资源 | 失败关闭、有限资源、无跨任务访问，业务服务不受影响 |
| AC-11 | 手机/桌面、浅/深色、空态与错误状态 | 页面可用、英文清晰；无虚假运营数据 |
| AC-12 | staging 备份恢复与生产 smoke | 恢复通过、健康检查和报警可用；真实运行记录保存 |

AC-03/05 是功能正确性测试而非科学效果门槛；AC-10 是功能安全底线。AC-01 至 AC-12 全部通过即发布，不等待 L2–L4 科学实验或用户增长；不得用虚构数据证明通过。每项验收保存 commit SHA、环境、输入/输出摘要、日志或截图、执行日期及失败原因，必要时回归。上线后的负面科学结果不得被隐藏。

### 14.3 AGENTS.md 研发纪律（建议直接落库）

- 先读本文、README、相关 schema 与测试；遵守决策台账；更改核心科学口径须明确记录版本。
- 最小改动、优先成熟依赖；先实现可验证闭环，不自研通用基础设施。单元、集成、E2E、安全测试均有真实断言。
- 任何生成器和裁判改变必须附固定 seed fixture、对比结果与版本；训练答案、盲测配置不能进公共输出；不得把训练改善冒充盲测改善。
- 任何外部代码不得在开发/生产业务进程直接执行；测试使用隔离环境。禁止在日志、Git、文档中输出生产秘密。
- 修改 schema 同步迁移、兼容策略、文档与测试；对不可逆生产操作、费用支出或公开发布遵守创始人授权。
- 每个里程碑交付真实测试证据、未解决问题和下一项依赖；不宣称未执行的测试已经通过。

## 15 尚待验证事项与技术参考

| 事项 | 当前处理 |
|---|---|
| 正式域名、云供应商、数据源及许可 | 未确认；生产配置不得使用占位域名或未授权行情 |
| MCP OAuth/Token 与各客户端版本 | 锁定 SDK 后做实际接入矩阵；OpenClaw/其他客户端按实际结果标注 |
| 预测器逐时点执行性能 | 基准压测；必要时调整接口版本、历史窗口和资源上限，不牺牲因果约束 |
| 难度、阈值与评测样本量 | 初值不是结论；先导校准后版本化 |
| 科学增益及真实市场迁移 | 未知；上线后持续实验，公开局限 |
| 运营成本及商业化 | 预算估计，无采购报价、收入或融资承诺 |

技术参考（官方文档；用于选型核对，不代表已完成集成）：

- MCP 官方 Python SDK：https://py.sdk.modelcontextprotocol.io/ ；源码与版本：https://github.com/modelcontextprotocol/python-sdk
- MCP 协议与授权：https://modelcontextprotocol.io/
- gVisor 安全模型：https://gvisor.dev/docs/architecture_guide/security/
- Cloudflare R2 签名 URL：https://developers.cloudflare.com/r2/api/s3/presigned-urls/

---

**最终交付定义：** 一个英文全球科研网站、一个可供外部 Agent 调用的 Remote MCP 服务、一个可持续生成未知市场与提供真值反馈的科研核心，以及一个供人类交流的轻量社区。产品功能完成即上线；科学问题保持开放、可检验、可复现。
