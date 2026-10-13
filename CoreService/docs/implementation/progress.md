# CoreService 实施记录

0.1.0rc2 编码行为增强与本地集成验证已完成；0.1.0rc1 材料保留历史意义。增强内容见[编码行为与上下文](coding-context.md)，真实模型质量评测由用户执行，见[操作手册](coding-evaluation.md)。原版本的实机/账号门槛仍见[用户人工验收](user-acceptance.md)。

[返回文档总索引](../README.md) · [任务清单](task-list.md)

本文件按重要改动记录实现范围、验证、限制和提交标题。提交短哈希在后续记录中补充；本条记录与对应改动同次提交，可用标题在仓库 Git 历史中定位。

## 2026-10-12 · SS01 流式消息存储与搜索去重

用户要求修复此前清空旧数据后仍可复现的存储放大，并保持会话历史、断点恢复、分叉和回放。当前实现仅滚动更新无引用的流式最新状态；封存版本及被明确引用的部分版本独立保留。搜索采用关联规范快照的稳定整数主键和无正文副本的全文索引，流式搜索按需建立临时索引，导入和清理路径同步调整。数据库格式为 `current-2`，不提供旧格式转换。

分叉准备在同一读事务捕获前缀和文件边界，提交时原子保留精确版本，再登记引用；捕获正文不重复写入预览记录。累计快照放大以及准备后继续输出造成的两处版本丢失均先复现失败，再实施修复；历史来源、事件去重、失败部分输出和冻结分页继续保留。

相同51,200字节文本分200批写入的成对实验，数据库从12,161,024字节降至1,400,832字节，减少88.48%；三对实验的流式写入耗时中位数减少6.98%。这是存储路径的测量结果，不代表整个Agent任务提速比例。完整方法、边界和最终回归／打包验收以[流式消息存储与搜索去重](stream-storage.md)为准，原始报告留在Git忽略目录，未将实验数据写入用户默认目录。

## 2026-09-16 · CE01–CE05 编码行为与上下文增强

- CE01 `ca70a1d`：观察实际系统/对话/工具输入并分项估算；15 项测试通过。文档整理 `92c7096`。
- CE02 `5510324`：七角色版本化开发规范，冻结和覆盖语义保留；26 项相关测试通过。
- CE03 `baff78f`：限额、授权读取的项目/执行环境简报，实际来源读回；13 个不同场景通过。
- CE04 `e9ee831`：五个渐进加载 Skill，稳定身份、用户覆盖、只读与安装硬链接兼容；27 项测试通过。
- CE05 `4b343e2`：六题任务、独立功能验收、真实 HTTP 运行器和成对报告；18 项本地测试通过，用户自行执行真实模型评测。

各阶段结果是工程行为验证，不等同于真实模型编码成功率。CE06 负责一次完整回归、包内资源与干净安装检查，最终结果归 rc2 发布记录。

## 2026-09-16 · CE06 rc2 集成收尾

固定清单 3,478 项最终 3,470 通过、8 环境跳过，另新增 5 项边界验证通过；14 项初始失败均已定向复验，无未解决失败。全量 lint、三平台类型检查通过；wheel 安装、内置 Skill 硬链接、独立验收子进程、依赖检查与源码包重建通过，649 个归档条目一致。详情见[rc2 记录](../release/rc2.md)。

包版本 0.1.0rc2；HTTP 契约仍为 rc.67 / 151 操作 / 113 路径 / 313 Schema。提示版本、运行版本 34、默认 Skill 目录及降级影响已登记。真实模型评测新增 UA14，由用户执行。收尾提交标题：`release(core): validate coding context enhancement candidate`；产物清单记录实际提交。

## 2026-09-15 · I07m3t DigitalOcean Gradient 原生接入

- 目录由 60/23 变为 61 available / 22 pending、48 SDK、64 条目/协议组合，修订 2026-09-15.8；55 包完整 Windows 锁实际安装。
- 原生 pydo 与 Azure Core 受控传输、完整图片/工具/Schema/强度、严格用量及错误流保护。40 个不同新增场景与 25 项关联回归，共 65 项通过；真实账号与其他平台未验收，见[说明](gradient-sdk.md)。
- Ruff/mypy 通过；未运行全服务套件。
- API rc.56、151/113/305 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 22 项接入、云身份、联合回归与外部服务/平台终验继续。
- 补充修复：先复现 5 个错误流被当作空成功的场景，再统一拒绝 error 帧/无有效响应；14 项错误与正常工具流定向复验通过，兼容性记录已说明状态变化。
- 最终核对：14 个源码模块的三平台目标类型检查、Ruff、两份 OpenAPI/305 Schema、5,050 个本地链接/锚点及 48 份 SDK 锁通过；560 项 wheel 源码/数据逐字节一致，包内 CLI 可验证 Cloudflare/Gradient 锁。保留旧能力历史和 122 项需求 ID；类型检查不代表其他 OS 实机验收。
- 上一阶段提交：`f6e9bcd`；本阶段提交标题：`feat(core): add native Gradient inference and reject failed streams`。

## 2026-09-15 · I07h2 Cloudflare 官方模型发现

- 官方账号级 Model Search、明确分页、无元数据时读到空页、重复页/计数/总量保护、共享字节预算和每页实时授权已接入；不调用模型、不启动 SDK worker，不猜模型能力。
- 21 个新增场景和 12 项已有发现/HTTP 回归共 33 项通过；测试夹具重复开库问题修正后四项权限定向通过。Ruff/mypy 通过，未运行全服务套件，见[说明](cloudflare-discovery.md)。
- API 仍为 rc.56、151/113/305，原 Cloudflare 发现从 422 变为接受 202 Job；现有请求/响应结构不变，无数据库迁移。目录修订 2026-09-15.7，仍为 60/23、47 SDK、63 条目/协议组合。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备），其余 SDK/云身份和终验继续。上一阶段提交为 `d2d6386`；本阶段提交标题：`feat(core): discover official Cloudflare account models`。

## 2026-09-15 · I07m2e Cloudflare Workers AI 原生接入

- 目录由 59/24 变为 60 available / 23 pending、47 SDK、63 条目/协议组合，修订 2026-09-15.6；42 包完整 Windows 锁实际安装。
- 类型化账号与冻结校验、受控原生 REST、标准图片/工具/Schema、实时参数流、强度和严格用量。46 个不同新增场景与 54 项关联回归，共 100 项通过；真实账号与其他平台未验收，见[说明](cloudflare-sdk.md)。
- Ruff/mypy 通过；未运行全服务套件。
- API rc.56 新增 CloudflareOptions/ProviderDefinition.cloudflare，151 操作/113 路径不变，305 Schema；无数据库迁移，旧配置序列化保持兼容；目录缓存/降级边界见[兼容性记录](../api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 23 项接入、云身份、联合回归与外部服务/平台终验继续。
- 上一阶段提交：`144cf96`；本阶段提交标题：`feat(core): add account-scoped Cloudflare Workers AI support`。

## 2026-09-15 · I07m3s Pipeshift 原生接入

- 目录由 58/25 变为 59 available / 24 pending、46 SDK、62 条目/协议组合，修订 2026-09-15.5；63 包完整 Windows 锁实际安装。
- 受控同步原生客户端、完整输出上限/停止词/强度、图片与工具输入、实时参数流及原始用量校验。32 个不同新增场景与 22 项目录/API 回归，共 54 项通过；真实账号与其他平台未验收，见[说明](pipeshift-sdk.md)。
- Ruff/mypy 通过；未运行全服务套件。
- API rc.55、151/113/304 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 24 项接入、云身份、联合回归与外部服务/平台终验继续。
- 合并收尾：Ruff、7 个模块的三平台目标类型检查、两份 OpenAPI/304 Schema、4,986 个本地链接/锚点及 46 份 SDK 锁通过。实际 wheel 的 554 项源码/数据与工作区一致，包内 CLI 验证 AI21/Pipeshift 锁通过；能力页旧历史与 122 项需求 ID 保留。类型目标检查不代替其他 OS 实机验收。
- 上一阶段提交：`47db6a8`；本阶段提交标题：`feat(core): complete native Pipeshift SDK request handling`。

## 2026-09-15 · I07m3r AI21 原生接入

- 目录由 57/26 变为 58 available / 25 pending、45 SDK、61 条目/协议组合，修订 2026-09-15.4；49 包完整 Windows 锁实际安装。
- 标准图片保持结构、完整工具/Schema、并行参数流、明确强度和停止词、严格实际用量。26 个不同新增场景与 20 项目录回归，共 46 项通过；真实账号与其他平台未验收，见[说明](ai21-sdk.md)。
- Ruff/mypy 通过；未运行全服务套件。
- API rc.55、151/113/304 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 25 项接入、云身份、联合回归与外部服务/平台终验继续。
- 上一阶段提交：`be76df2`；本阶段提交标题：`feat(core): add native AI21 Studio SDK support`。

## 2026-09-15 · I07m3q 同步 SDK 传输底座

- 原生执行器中的同步 SDK HTTP 通过线程桥接进入既有受控通道；保留流式输出，提前关闭消费旧帧，主循环同步调用和未消费响应上的并发调用明确拒绝，退出释放等待线程。
- 12 项新增 HTTPX/HTTPX2 场景与 72 项已有 SDK 回归，共 84 项通过；Ruff/mypy 通过，未运行完整服务套件。见[传输说明](synchronous-sdk.md)。
- API rc.55、151/113/304 和目录 57/26 不变；后续接入尚未提前标为完成，发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）。
- 阶段提交标题：`feat(core): bridge synchronous SDK HTTP through the owner loop`。

## 2026-09-15 · I07m3p Cohere V2 原生接入

- 原生 ChatCohere/Cohere SDK、46 包 Windows 完整锁实际安装；服务拥有 HTTP 客户端，逐请求授权与凭据复核，SDK 隐式重试关闭。
- 完整嵌套工具 Schema、交错工具参数、实际工具计划历史、公开 thinking/引用、实际 token 与原生模型分页通过；不将 billed_units 或缺失用量当实际 token。思考配置支持 none/enabled，其他档位在 HTTP 前拒绝，见[接入说明](cohere-sdk.md)。
- 40 个不同新增场景及 65 个已有 Provider/协议/API 场景，共 105 项分批通过；未执行全服务套件。规范 rc.55 新增 cohere_chat，151 操作/113 路径/304 Schema 不变；严格枚举升级及回滚已记录，无数据库迁移。
- 当前 57/26、44 SDK、13 核心客户端、60 条目/协议组合。三阶段后正式发布剩余暂估 **11%–20%、6–11 开发人日**（环境齐备），其余 26 项接入、云身份、完整联合回归和真实服务/平台终验继续，尚未达到剩余 10% 以内。
- 收尾：Ruff、Windows/Linux/macOS 目标类型检查、两份 OpenAPI/304 Schema、4,937 个本地链接/锚点通过；能力页旧历史和 122 项需求 ID 保留。实际 wheel 的 548 项源码/数据逐字节一致，展开后的 CLI 验证 Cohere 锁通过；目标类型检查不代表其他 OS 实机运行。
- 前两阶段提交：Hugging Face `3ae44d8`、LiteLLM `3a7d1a4`。本阶段提交标题：`feat(core): add native Cohere V2 protocol support`。

## 2026-09-15 · I07m3o LiteLLM 原生 Chat

- 75 包完整 Windows 锁实际安装，固定集成 0.7.1/LiteLLM 1.100.1/OpenAI 2.54.0；首次安装失败后隔离导入可复现通过并重新安装成功，未确认首次失败根因。
- 原生 ChatLiteLLM 经受控客户端；显式流式模式，关闭自动 Responses bridge、动态成本表、token 计数、日志/遥测；模型名改写在 HTTP 前拒绝。公开 reasoning 保留，实际 Provider usage 与库内估算分开。
- 28 个不同新增场景、20 项目录回归共 48 项分批验证，包括带厂商前缀的工具续轮、gpt-5.4 的固定 Chat、两种保留前缀拒绝、部分/缺失/重复/矛盾用量；见[接入说明](litellm-sdk.md)。
- 当前 56/27、43 SDK、13 核心客户端、59 条目/协议组合；API rc.54、151/113/304 不变。正式发布剩余仍暂估 **12%–22%、7–12 开发人日**（环境齐备），其余专用/云身份与实机/账号终验继续。
- 阶段提交标题：`feat(core): add scoped native LiteLLM support`。

## 2026-09-15 · I07m3n Hugging Face 远端推理

- 原生 HuggingFaceEndpoint/ChatHuggingFace、官方 HTTP factory、42 包 Windows 锁已安装；模型及端点明确，不运行本地 pipeline 或下载模型权重，依赖继续按需安装。
- 验证时修复 SDK 客户端重复进入、嵌套扩展思考丢失及 422 未读响应体覆盖错误；Schema 跟随原生 json_object/value 语义。23 个不同新增场景和 20 项目录回归，共 43 项分批通过，见[接入说明](huggingface-sdk.md)。
- 目录 55/28、42 SDK、13 核心客户端、58 条目/协议组合；API rc.54、151/113/304 无字段或数据库变化，能力正文与末尾、任务及兼容性记录同步。
- 正式发布剩余仍暂估 **12%–22%、7–12 开发人日**（环境齐备）；其余接入、云认证及真实服务/平台终验继续。
- 阶段提交标题：`feat(core): add native Hugging Face endpoint support`。

## 2026-09-14 · I07m3m Writer 与 Yutori 原生接入

- 实际安装 Writer 36 包/Yutori 49 包完整锁；原生客户端经受控传输，凭据逐请求复核，核心环境不新增依赖。Writer 原生模型列表、按用户模型能力保留图片、工具参数 JSON/两种别名、流角色与严格 usage；Yutori 保留原生 Chat/公开 reasoning/流用量。
- 新增 41 个不同参数/专项场景（Writer 26，Yutori 15），另有 SDK/模型发现 21 项和目录 20 项既有回归，共 82 项分批验证；失败只复跑受影响场景。真实账号/其他平台仍待验收，见[本批说明](writer-yutori-sdk.md)。
- 目录 54 available / 29 pending、41 SDK、13 项核心客户端、57 条目/协议组合，修订 2026-09-14.12；API rc.54、151/113/304 无字段变化，能力正文/末尾和兼容性记录同步。
- 发布剩余继续暂估 **12%–22%、7–12 开发人日**（环境齐备），尚不能据实报告剩余不超过 10%；其余特殊接入、云身份、真实服务和最终跨平台验收继续。
- 验证收尾：三平台目标类型检查、ruff 与 4,872 个文档链接/锚点核对通过；实际 wheel 构建，541 项源码/数据与源码树逐字节一致，安装展开后的 CLI 可验证 Writer 锁。
- 阶段提交标题：`feat(core): add native Writer and Yutori adapters`。

## 2026-09-14 · I11f Windows 退出状态边界

- SDK 安装中断暴露守卫 DWORD 到 C int 的溢出；三个真实进程场景先复现超时和 OverflowError，再修复守卫退出边界。原 32 位退出码保留，不改变进程树归属或权限。
- 新增三个场景与原有八项进程/取消验证，共 11 项通过；API、数据库无变化，详见[补充证据](release-regression.md#windows-高位退出码补充)。本次发现源于后续安装，独立于前面的合并基线，不重新运行全服务。
- 发布剩余仍暂估 **12%–22%、7–12 开发人日**；Writer/Yutori 接入仍在下一阶段验证，本提交不提前宣布完成。
- 阶段提交标题：`fix(core): preserve unsigned Windows command exit statuses`。前一阶段业务排队/回归提交为 `ea95ab9`。

## 2026-09-14 · I25i / I26g5 业务写入与本地全服务基线

- 同服务业务写事务排队，取消不占位、直接/子任务嵌套写入明确拒绝；不重试外部效果，不修改原生 Saver/Store 内部。新增用例修复前 3 失败 / 1 通过，修复后事务/Shell 35 项与任务/审批/记忆/工作流 64 项，共 99 个不同场景通过。
- 全服务原始基线 2,528 项；单进程回收停顿后保留已确认结果，仅续跑未确认节点。新增七个 ModelScope 参数后，共 2,535 个不同基线场景；四个失败定向复核处理后，合并 2,527 通过 / 8 环境跳过。后加的 Shroud、Interfaze 和事务专项单列，不声称一次全量全部通过；详见[回归证据](release-regression.md)。
- 修正旧上下文额度测试的隐含 fixture 默认值；单进程 pytest 回收问题未宣称根治。九个已有实现的父任务核对后勾选，I07/I11/I19/I25/I26/I27 保留未完成，122 个需求 ID 不变。
- API rc.54、151/113/304、目录 52/31 不变，没有迁移。更新能力正文及末尾记录；新增嵌套写入保护属于内部事务错误，不新增 HTTP 契约。
- 仍暂估正式发布剩余 **12%–22%、7–12 开发人日**（环境齐备）。剩余 31 项接入、真实账号/容器/跨平台与最终分发继续，尚未达到剩余 10% 以内。
- 阶段提交标题：`fix(core): serialize local writes and reconcile release validation`。本轮先前提交：`a9af902` 依赖解析、`2aace2c` ModelScope、`1b9ddb8` Shroud、`6263384` Interfaze。

## 2026-09-14 · I07m3l Interfaze 原生流与边带

- 新增 ChatInterfaze，复用核心受控传输与独立原生 ChatOpenAI 派生类；42 包完整 Windows 锁实际安装，集成 1.0.0/SDK 1.0.3/OpenAI 2.54.0，核心依赖不变。
- 原生 SDK 处理顶层 reasoning/precontext 和分片标签；服务把公开 reasoning 映射成标准块，保留去重与正文分离，不修改供应商缓存/MOA 默认值。17 个不同专项场景通过，含真实进程、工具/Schema/图片/强度、错误/取消及 HTTP Run/Context。
- 当前 52 available / 31 pending，39 SDK、55 条目/协议组合。API 保持 rc.54、151/113/304；相关目录、任务与能力页末尾历史同步。真实账号及其他平台未验收，详见[Interfaze 接入](interfaze-sdk.md)。
- 本阶段沿用剩余暂估 **12%–22%、7–12 开发人日**，与并发/完整验收收拢一起复估；尚未认定达到剩余 10% 以内。
- 阶段提交标题：`feat(core): add native Interfaze streaming support`。

## 2026-09-14 · I07m2d Shroud 专用认证

- 复用核心 ChatOpenAI 接通 1Claw，新增 ShroudOptions、Agent ID/上游冻结与激活；真实 Agent key 每次派发前解析并放入专用头，不作为 Bearer，也不允许未批准覆盖。
- 13 个新增专项和 52 个已有目录/模型/Azure/API 场景，共 65 个不同场景通过，包含真实原生客户端、轮换、图片/强度、模型列表、配置拒绝、目标变更和持久 HTTP Run/Context。
- API rc.54 新增一个 Schema，151/113/304；旧字段省略及身份摘要兼容，新类型客户端迁移已记录。当前 51 available / 32 pending，13 项核心客户端、38 SDK，54 条目/协议组合。真实账号未验收，网关端凭据/计费由用户预配置；见[Shroud 接入](shroud-provider.md)。
- 本阶段正式发布仍暂估剩余 **12%–22%、7–12 开发人日**；完整回归与其他专用接入继续收拢，尚未认定达到剩余 10% 以内。
- 阶段提交标题：`feat(core): add typed Shroud gateway authentication`。

## 2026-09-14 · I07m3k ModelScope 原生聊天

- 新增 ModelScopeChatEndpoint，修正真实发行包名；完整 Windows 锁 68 包实际安装，固定集成 0.1.1、Community 0.3.31、OpenAI 集成 0.2.14/SDK 1.109.1，独立 Core 0.3.86。当前 50 available / 33 pending、38 SDK、53 条目/协议组合。
- 实际导入暴露上游漏报 Community 及连带初始化本地 embedding；通过固定版本、真实聊天模块加载和显式辅助依赖补齐，安装与执行复用同一工厂导入。已验证不初始化 torch/本地 pipeline，不下载模型权重。
- 原生图片/强度/用量通过后，复现旧 OpenAI 直接流转换导致公开 reasoning 丢失；使用原生流观察与上下文管理，保留其 SSE/工具/Schema 处理。18 个不同专项场景分批通过，实际 HTTP Run/Context 与重新求解辅助依赖通过。
- 核心 SDK/协议不变，API 保持 rc.53、151/113/303；源代码、目录、任务和能力页末尾历史同步。真实账号、其他平台及剩余 33 项继续，见[ModelScope 接入](modelscope-sdk.md)。完整回归另行记录，不把中断的单进程尝试算为全通过。
- 正式发布暂估剩余 **12%–22%、7–12 开发人日**（环境齐备）。较上阶段减少目标机器依赖规划及一个旧框架专用接入，其他 SDK/云身份与最终验收仍占主要工作；尚未达到剩余 10% 以内。
- 阶段提交标题：`feat(core): add isolated native ModelScope chat support`。

## 2026-09-14 · I07m3b1 SDK 目标机器依赖解析

- 新增显式 provider-runtime resolve，复用 pip 公开 dry-run/report 与当前机器平台标记；以已有计划固定版本作为约束，重新求解本机闭包与 wheel 哈希，沿用 SDKRuntimePlan 和 require-hashes 安装。解析不安装 SDK、不创建 Provider、不激活环境；失败/取消清理受控临时目录。
- docs-langchain/reference-langchain MCP 核对独立集成和 BaseChatModel，pip 官方资料核对报告版本/语义。只接受公共 PyPI wheel、实际 CPython 3.12 主机、完整 SHA-256 和固定版本，拒绝来源/元数据/平台不匹配、撤回或直接 URL 包。
- 33 个相关场景通过；实际联网暴露 Windows 子进程平台架构字段为空，先加失败复现，再显式提供非敏感 OS 架构值，单独失败用例修复通过。39 包 DeepSeek 计划已实际解析、安装、原生导入并完成模拟端点对话/用量验证，核心依赖未变。
- Ruff/mypy 通过。为核验之前多阶段累计改动，本轮已启动唯一一次完整测试套件，最终结果另记后续验收阶段；不将进行中的测试计为通过。宿主没有 Docker/WSL，未宣称其他 OS 或在线 Provider 已验收。
- API 仍为 rc.53、151/113/303；新增 CLI resolve，现有 validate/install JSON 输出不变。任务清单、能力页末尾历史和兼容性记录同步，范围见[SDK 解析](sdk-resolution.md)。
- 此阶段暂沿用正式发布剩余 **14%–26%、8–14 开发人日**（环境齐备）；接下来根据完整回归、需求收拢及后续 SDK 阶段重估，尚未达到用户要求的剩余 10% 以内。
- 阶段提交标题：`feat(core): resolve SDK hash plans on the target host`。

## 2026-09-14 · I07m2c Azure OpenAI 原生部署

- AzureChatOpenAI 复用核心原生客户端，接通显式资源根/API 版本/部署名与 API Key；图片、思考强度、工具续轮、结构化输出、取消、凭据轮换、工作区重新激活和 HTTP 对话已验证。当前 49 available / 34 pending、12 项核心客户端、37 个 SDK worker、52 种条目/协议组合。目录修订 2026-09-14.8；所有改动位于 CoreService。
- 通过 docs-langchain、reference-langchain、Microsoft Learn MCP 核对官方类/部署路由/认证，并检查固定 langchain-openai 1.6.0、openai 3.8.0 源码。复用 AzureChatOpenAI 与受控 AzureOpenAI/AsyncAzureOpenAI，不增加依赖或独立 SDK 环境；现代 v1 ChatOpenAI 路线保持明确分开。
- 新增 AzureOpenAIOptions；仅 Azure 类型接受并要求 azure_openai，api_version 校验实际日期与格式，模型名称为不可跳转的部署路径段。请求前锁定部署/API 版本和端点，实时凭据仅放 api-key；没有环境 AD token 或地址回退，也没有隐藏 SDK 重试。
- API 版本参与项目激活摘要与逐请求冻结目标校验，旧 Provider 未填写新字段时序列化和摘要保持兼容。聊天连接测试/Run/Context 使用同一工厂；独立 embedding 不受 Azure 聊天配置影响。Azure 部署发现返回明确 422，未接入管理身份时不伪造模型列表。
- 119 个不同定向场景分批通过；Ruff、6 个改动源码模块的 mypy、两份 OpenAPI 与全部 303 Schema、运行时操作盘点及实际 wheel/CLI 核验通过。新增测试先暴露 SDK 认证互斥问题，修复后通过；另复现并去除旧 Azure 日期 API 不支持的多余 store 参数。仅运行受影响集合，没有执行全服务测试套件。
- 设计 API rc.53：151 操作/113 路径不变，303 Schema；机器规范仅新增 AzureOpenAIOptions、修改 ProviderDefinition 及版本。任务/能力/API/兼容性/验收与分发文档同步，能力页文末追加本次历史。严格客户端新字段迁移和旧服务回滚限制见[兼容性记录](../api/breaking-changes.md)。
- 正式发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）；其余 34 项 Provider、Entra/其他云认证、平台锁与旧依赖组合、全服务回归及真实外部服务/跨平台终验继续。
- 阶段提交标题：`feat(core): add native Azure OpenAI deployment routing`。具体使用见[Azure 接入](azure-openai.md)。

## 2026-09-14 · I07m3j Apertis、Nova、Sarvam 专用客户端

- Apertis、Amazon Nova、Sarvam 三种专用客户端、三份 Windows 完整锁已实际安装；公开思考、分片并行工具、Sarvam 认证/消息、Apertis 错误状态与版本约束已接入，缺失或矛盾用量不补零、不重复结算。当前 48 available / 35 pending、37 个 SDK worker、51 种条目/协议组合。目录修订 2026-09-14.7，全部改动位于 CoreService。
- docs-langchain MCP 及 reference-langchain MCP 核对目录/类来源，实际 wheel 补充精确构造和解析证据。安装组合为 Apertis 0.2.0/apertis 0.3.0、Amazon Nova 1.0.1/OpenAI 2.54.0、Sarvam 0.1.2/sarvamai 0.1.33，均使用独立 Core 1.6.3；三份锁分别 35/38/35 个 wheel，核心依赖未修改。
- 用已核验版本替换 Apertis 默认 HTTP 客户端，Nova 使用原生根客户端，Sarvam 使用环境对象和公开 HTTPX 注入。专用请求头每次由核心解析，轮换/撤销保留；SDK 内部重试关闭，Sarvam Schema 走公开 additional_body_parameters，需端点支持。
- 先复现公开 reasoning 丢失、Sarvam 图片/多段文本损失、Apertis 分片并行工具类型错误和流身份重复拼接，再用官方消息转换、Pydantic 类型扩展和受控消息观察补齐；保留原生 SSE/工具/Agent 循环。Apertis/Sarvam 类型引用在 worker 内作用并恢复，安装与运行时均校验两层版本。
- 先复现部分用量补零/校验失败、重复计数及 Sarvam 丢弃末尾 usage；流结束仅结算完整一致计数，冲突/缺失保持不可用，最多保存两组诊断样本。Apertis 错误状态通过公开 APIError 保留，避免读取未缓冲错误正文掩盖真实状态。
- **218 个不同定向场景**分批通过：三家 21 个通用 SDK 场景、21 个客户端专项场景，以及 176 个既有模型/SDK、HTTP、目录、旧消息、安装和 embedding 回归；失败后只复跑失败或后续改动涉及的集合，不重复累加。
- [本批说明](native-client-sdk.md)、任务 I07m3j、能力正文及文末历史、安装矩阵、需求台账、API 参考和兼容性记录同步。无新公共字段/路径/协议或数据库迁移，仍为 rc.52 的 151/113/302。
- Ruff、8 个受影响源文件 mypy、4705 个文档本地链接/锚点、302 个 Schema 与 151 个 API 操作对齐检查通过。最终 wheel 的目录、37 份 SDK 锁和桥接模块共 48 个文件与源码逐字节一致；独立解释器从 wheel 成功读取三份新增安装计划。代码/数据保持英文且单文件少于 1500 行。没有运行全量套件，本阶段已覆盖新增客户端、共享认证/消息/安装以及既有模型和 embedding 的受影响范围。
- 验证使用实际 SDK 与模拟 HTTP，不代表真实账号、全部官方模型目录、其他 OS 或 Docker 验收。Sarvam 未确认官方完整列表 API，不使用 SDK 静态模型枚举伪造在线目录。其余 35 项接入、云身份/平台锁/自动解析及全服务和真实环境终验继续；发布剩余仍暂估 **14%–26%、8–14 开发人日**（环境齐备）。
- 提交：`feat(core): add Apertis Nova and Sarvam native clients`。

## 2026-09-14 · I07m3i 十种社区 Provider 与完整依赖验证

- 接入 Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx，十份 Windows x64/Python 3.12 完整锁已实际安装；Duel/NetMind 复用隔离 LangChain 0.3，Telnyx 使用原生 OpenAI 1.109.1 依赖组合，核心依赖不变。当前 45 available / 38 pending、34 个 SDK worker、48 种条目/协议组合。目录修订 2026-09-14.6；代码、测试、锁和文档均只修改 CoreService。
- docs-langchain MCP 核对目录，reference-langchain MCP 核对 BaseChatOpenAI；社区未收录类以同版本发布 wheel 补充证据。七个新环境使用 Core 1.6.3/OpenAI 集成 1.6.2/OpenAI 3.13.0；Duel/NetMind 使用 0.3.86/0.3.35/2.54.0；Telnyx 使用 1.6.3/1.1.9/1.109.1。
- 源码发现 NetMind/GreenNode/EmpirioLabs 缺少 Schema 根客户端，Telnyx 的 before validator 忽略普通 HTTP 注入；通过现有受控资源分支显式提供完成与根客户端。原生模型、流/工具/Schema 解析继续复用；SDK 重试关闭，核心授权/凭据/冻结目标保持原边界。
- 实际运行先复现 Brainiall/Duel 丢失公开 reasoning，再为同类原生缺口复用局部转换。EmpirioLabs 虽保留 additional_kwargs，但现代消息块缺少 reasoning；补齐标准投影并验证不重复。图片、明确模型与参数、工具续轮、结构化输出、取消、限流及 Thalam 归属头经真实 SDK/模拟 HTTP 检验。Duel/NetMind 的旧消息、原历史保持与孤立工具块拒绝另有专项验证。
- NetMind 完整依赖为 122 个 wheel，GreenNode 为 69 个，其余八份为 39–41 个；保留发布包必需依赖，全部在独立环境实际安装，未降级核心或启动 Jupyter/模型服务。安装下载显式采用已有代理环境引用；最初直连过慢的安装已中止并通过正常安装入口重建，未将代理加入模型连接配置。
- **202 个不同定向场景**分批通过：十家新增 SDK 的 70 个运行场景，以及 132 个旧消息/API/目录/安装/默认参数场景。失败后只复跑失败或受修复影响的集合，重复场景不累加；覆盖新增 SDK、全部受影响 HTTP/目录/安装入口、默认参数及旧消息语义。
- 任务 I07m3i、[本批接入](expanded-community-sdk.md)、能力正文/文末历史、SDK 安装矩阵、需求台账、API 参考和兼容性记录同步，无新增 HTTP 字段/路径/协议或数据库迁移。
- Ruff、2 个受影响源文件 mypy、4686 个文档本地链接/锚点、302 个 Schema 与 151 个 API 操作对齐检查通过。最终 wheel 的目录、34 份 SDK 锁及桥接模块共 44 个文件与源码逐字节一致；独立解释器从 wheel 成功读取十份新增安装计划，全部计划身份与已安装环境一致。代码/数据保持英文且单文件少于 1500 行；未运行全量测试，本阶段已覆盖新增 SDK 与受影响的模型、HTTP、目录和安装集合。
- 测试使用实际安装 SDK 与模拟 HTTP，不代表真实账号、官方完整模型目录、macOS/Linux 或 Docker 验收。其余 38 项特殊 SDK/云身份、自动解析/平台锁及全服务/真实环境/跨平台终验继续；发布剩余仍暂估 **14%–26%、8–14 开发人日**（环境齐备），不以本批目录数量机械降低估算。
- 提交：`feat(core): add ten native community SDK providers`。

## 2026-09-14 · I07m3h 社区 SDK 与首批 LangChain 0.3 兼容

- AIMLAPI、Crusoe、Featherless AI、Doubleword 原生接入，四份 Windows x64/Python 3.12 完整哈希锁已安装；首批两个 LangChain 0.3 组合已验证，核心依赖不变。154 个不同定向场景分批通过；当前 35 available / 48 pending、24 个 SDK worker、38 种条目/协议组合，详见[接入说明](legacy-sdk-adapters.md)。目录修订 2026-09-14.5，SDK 较大依赖在安装阶段下载，不打进核心 wheel。
- 通过 docs-langchain/reference-langchain 及实际发布 wheel 核对构造和版本：AIMLAPI 0.1.3、Featherless 0.1.2 使用 Core 0.3.86/OpenAI 集成 0.3.35；Crusoe 0.2.2、Doubleword 0.2.1 使用 Core 1.6.3/OpenAI 集成 1.6.2。四份锁分别 48/41/40/44 个 wheel，OpenAI SDK 均为 2.54.0；未修改核心 uv.lock/requirements.lock.txt。
- 实际 SDK 首次测试复现旧 output_version/profile 参数、标准图片格式和 Schema 根客户端缺口。按原生字段选择内部参数，通过官方消息转换函数投影本次输入，保留工具 ID/参数/结果与源历史；为资源型客户端补齐受控 roots。Crusoe 显式映射原生基址字段，避免其构造绕过 HTTP 注入。
- AIMLAPI 保留默认请求头，非模拟占位身份保证真实凭据即便等于 dummytoken 也必须派发并报告真实错误。AIMLAPI/Crusoe/Doubleword 公开 reasoning 缺失先复现再复用局部钩子；Featherless 原生转换直接复用。Doubleword 仅实时接口，不主动请求 stream_options；未返回用量保持 unknown。
- **154 个不同定向场景分批通过**：28 个四种新 SDK 通用场景；98 个旧框架专用、API、目录、安装与伙伴内容场景；28 个 Fireworks/Perplexity/Nebius/Together 既有 SDK 回归。覆盖图片/思考强度/公开 reasoning、输出额度、工具续轮、Schema、取消/撤销、限流、HTTP Run/Context/发现和旧消息投影；失败后只复跑失败或受修复影响范围，不累加重复。
- 任务 I07m3h、能力正文及文末历史、安装矩阵、索引、需求台账、API 参考及兼容性记录同步。无新公共字段/路径/协议值或数据库迁移，仍是 rc.52 的 151/113/302。
- Ruff、4 个受影响源文件 mypy、4667 个文档本地链接/锚点、302 个 Schema 与 151 个 API 操作对齐检查通过。实际构建 wheel，目录/24 份 SDK 锁/桥接模块共 34 个文件与源码逐字节一致，独立解释器从 wheel 成功读取四份新增安装计划。代码/数据保持英文且单文件小于 1500 行；全量套件未运行，本阶段覆盖新增 SDK、共享构造/内容转换和 API/安装受影响范围。
- 使用真实安装的 SDK 与模拟 HTTP，不代表真实账号、官方完整模型目录、macOS/Linux 或 Docker 已验收。其余 48 项接入、其他旧依赖组合/云身份、自动解析/平台锁和全服务/真实环境/跨平台终验继续；完整发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备），父项保持未完成。
- 提交：`feat(core): add community providers and legacy SDK compatibility`。

## 2026-09-14 · I07m3g NVIDIA 原生模型与受控传输

- 实现 ChatNVIDIA 标准 NIM Chat 接入，目录为 **31 available / 52 pending**、20 个 SDK worker、34 种条目/协议组合，修订 2026-09-14.4。NVIDIA 1.4.3 的 Windows x64 / Python 3.12 完整锁共 42 个 wheel，实际安装及导入检查通过；核心依赖不变，SDK 依赖按需下载。
- 经 docs-langchain/reference-langchain 和实际 wheel 核对：构造默认 finalizer 会发现模型并应用别名/静态地址；原生没有构造前公共客户端注入。采用限于独立 worker 的短期版本绑定钩子，复用原生模型/低层客户端校验，排除发现/改址并恢复钩子。安装计划与实际运行均检查 1.4.3，不把该内部兼容点推广至未来版本。
- 原生 async session 操作通过有界适配转为既有受控 HTTPX，SDK 继续解析流、思考、工具及 Schema；同步请求拒绝，真实密钥留在核心。每行上限 4 MiB，验证 UTF-8 分片、CRLF、无末尾换行、超限及关闭；202/307 不轮询或跟随，实际 HTTP 状态单独分类，流内未知错误不猜状态或暴露正文。
- 首轮 13 个通用 NVIDIA 场景中 11 通过、图片格式和工具续轮元数据两项失败；复用官方消息转换修复，保留工具 ID/参数/结果。随后复现原生对部分用量补零，保留原始部分记录并让完整标准用量保持 unavailable；完整计数仍沿用原生转换。结构化输出验证真实 Schema，不要求框架默认省略的 strict 字段出现。
- **106 个不同定向场景分批通过**：13 个 NVIDIA 通用运行/错误场景、13 个专用目标/传输/版本/用量场景、80 个 API/目录/环境/其他 SDK 内容场景。HTTP 验证包含 Run、Context、公开 reasoning、完整用量和显式发现 Job；失败后只复跑失败/受修复影响的场景，重复不累加。
- [NVIDIA 接入](nvidia-sdk.md)、任务 I07m3g、安装矩阵、需求台账、能力正文及文末历史、API 兼容性记录同步。旧 NVIDIA 待办文档保留阶段证据并链接最新实现。无新 HTTP 字段、路径、协议值或数据库迁移，仍为 rc.52 的 151/113/302。
- Ruff、5 个受影响源文件 mypy、4648 个文档本地链接/锚点、302 个 Schema 与 151 个 API 操作对齐检查通过。实际构建最终 wheel，目录/20 份 SDK 锁/桥接模块共 30 个文件与源码逐字节一致，独立解释器从 wheel 成功读取 NVIDIA 安装计划；SDK 依赖未打进核心 wheel。代码/数据保持英文且单文件小于 1500 行。未运行全量套件，本阶段覆盖新增 NVIDIA、共享目录/安装与相关原生 SDK HTTP 场景；用量兼容钩子完成后另复核工具续轮，重复场景不累加。
- 模拟 HTTP 配合真实 SDK，不作为真实托管账号/自建 NIM/其他 OS/Docker 验收。旧 VLM 资产/202 接口、其余 52 项 SDK、特殊认证、旧依赖/平台锁及完整发布终验继续；正式发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备），父项不全部勾选。
- 提交：`feat(core): add brokered NVIDIA SDK integration`。

## 2026-09-14 · I07m3f MistralAI、Baseten 与 ClovaX

- 新增三个原生 SDK，目录现为 **30 available / 53 pending**、19 个 worker、33 种条目/协议组合，修订 2026-09-14.3。通过 docs-langchain/reference-langchain、官方文档及实际 wheel 核对 MistralAI 1.1.6、Baseten 0.2.4、ClovaX/langchain-naver 0.1.1。
- 三份 Windows x64 / Python 3.12 完整锁分别含 43/40/40 个 wheel，已实际安装并通过导入校验；核心依赖不变，较大依赖在安装阶段下载。Mistral 原生客户端直接消费受控 HTTPX，Baseten/ClovaX 注入各自原生 OpenAI 客户端，继续逐请求校验目标/凭据并禁用内部重试。
- 首次 27 个原生 SDK 场景中，19 通过、8 失败：Mistral 的 7 类 HTTP 错误状态位于 response.status_code，旧桥接未提取；ClovaX 思考仅在 thinking_content 附加字段。复现后补状态读取与已有公开 reasoning 转换钩子，8 个失败场景随后全部通过。Mistral 使用真实原生 thinking 内容块和携带非空 choices 的用量事件；九字符工具 ID 转换沿用 SDK 并核对函数/结果匹配。
- **124 个不同定向场景分批通过**：27 个新增 SDK/错误场景，76 个 API/目录/环境/专用内容场景，21 个已有 SDK 限流/错误分类回归。覆盖图片、强度/默认值、输出额度、流关闭、取消/撤销、函数循环、Schema、Run/Context/公开 reasoning 历史及模型发现 Job；失败后只复跑受影响集合。
- 原生 ClovaX 导入时修改其环境中的 langchain_openai 模块；独立 worker 保持该影响不进入核心进程。Baseten 不开放 performance client 或自动 /predict 改址；三种模型发现继续复用受控 /models。测试使用实际 SDK 与模拟 HTTP，不作为真实付费账号/官方完整模型目录/其他 OS/Docker 验收。
- 同时核对 NVIDIA 1.4.3：构造时部分路径同步发现模型并改写模型/推理地址，异步使用 aiohttp，部分错误丢失类型。需要独立原生传输与构造权限边界，未注册 worker、未发布其安装锁，继续 pending；具体后续工作记录在[本批说明](mistral-baseten-clova.md)。
- 更新任务 I07m3f、能力正文及文末历史、安装表、需求台账和 API 兼容性说明；无新 HTTP 字段/枚举/路径或数据库迁移，仍为 rc.52 的 151/113/302。
- Ruff、3 个受影响源文件 mypy、4629 个文档本地链接/锚点、全部 302 个 Schema 与 151 个 API 操作对齐检查通过。实际构建最终 wheel，目录/19 份 SDK 锁/桥接模块共 28 个文件与源码逐字节一致，独立解释器从 wheel 成功校验三份新增计划；SDK 依赖未打进核心 wheel。改动代码/数据保持英文且单文件小于 1500 行；未运行全量套件，本阶段执行新增及共享受影响的 SDK/HTTP/安装集合。
- 正式发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）；其余 53 项 SDK、云身份、旧依赖/平台锁、完整服务及真实环境/跨平台终验继续，未勾选 I07m/I25/I26/I27 全部范围。
- 提交：`feat(core): add Mistral Baseten and ClovaX SDK adapters`。

## 2026-09-14 · I07m3e Cerebras、Nebius、SambaNova 与 Upstage

- 接入四个原生 SDK，83 项目录现为 **27 available / 56 pending**，16 个 worker、30 个条目/协议组合。新增四份 Windows x64 / Python 3.12 完整哈希锁，实际安装成功；SDK 依赖仍按需下载，核心 uv.lock/requirements.lock.txt 不变。
- 通过 docs-langchain/reference-langchain、官方集成及实际 wheel 核对：Cerebras 0.8.2、Nebius 0.1.3、SambaNova 1.1.1（sambanova 1.12.1）、Upstage 0.7.7。SDK 的 langchain-core 1.6.3 与核心隔离；四份锁分别 39/39/36/46 个 wheel。没有将独立依赖环境称为 OS 沙箱。
- 真实 SDK 测试先复现 Nebius Schema 缺少根客户端、SambaNova 图片未转换、Cerebras/Nebius reasoning 遗失和 Upstage 缺少标准 reasoning 块；补公开客户端注入及最小内容适配。显式请求流式用量，避免模拟端点主动返回 usage 掩盖实际请求遗漏。未设强度保持原生默认，Cerebras 非 low/medium/high 档位在派发前失败。
- 共享回归发现 Perplexity 工具续轮失败：AI 的标准 tool_call 块进入图片转换器。同一消息在 HEAD 的原转换器也可复现，确认是既有缺口；交由原生 SDK 的工具消息转换解决，SambaNova 同类消息保持调用/结果 ID。不复制流解析或 Agent 循环。
- **116 个不同定向场景分批通过**：新增四 SDK 的 28 个运行场景、67 个 API/目录/环境/专用内容场景、21 个已有 SDK 运行回归。另复核 Nebius 构造变更影响的四项与修改后的工具续轮，重复项不累加；失败后仅复跑失败/相关修改集合。安装临时输出回调最初参数不符、报告默认编码错误均只修正本次命令，不修改生产安装器。
- HTTP 验证覆盖四种新增 Run、Context、公开 reasoning 历史及模型发现 Job。列表复用现有受控 /models；全部远端响应是模拟数据，没有调用真实付费账号，不代表官方全部模型、Docker 或跨平台已验收。Upstage 文档解析/原生分词器下载不开放。
- [接入说明](additional-sdk-adapters.md)、当前能力正文及文末追加记录、任务 I07m3e、安装矩阵与 API 兼容性已同步。没有 HTTP 路径、字段或协议枚举变化，仍是 rc.52 的 151/113/302；新目录状态及旧版本降级限制单独记录。
- Ruff、4 个受影响源文件 mypy、4610 个文档本地链接/锚点、302 个 Schema 与 151 个 API 操作对齐检查通过；改动代码/数据保持英文且单文件小于 1500 行。实际构建最终 wheel，核对目录/16 份锁/SDK 桥接模块共 25 个文件逐字节一致，独立解释器从 wheel 成功读取四份新增安装计划。全量套件未运行，本阶段已覆盖新增和共享受影响的 SDK、HTTP 与安装集合。
- 正式发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）。其余 56 项 SDK、特殊云认证、旧依赖/其他平台锁及全服务/真实环境/跨平台终验继续，父项未全部勾选。
- 提交：`feat(core): add Cerebras Nebius SambaNova and Upstage SDK adapters`。

## 2026-09-14 · I07m3d Fireworks、Together、xAI 与 Perplexity

- 新增四个原生 SDK worker 接入和 Windows x64/Python 3.12 完整哈希锁，实际安装成功。目录 revision=2026-09-14.1，现为 23 available / 60 pending，12 个 SDK、26 个条目/协议组合；Perplexity 显式支持 Chat/Responses 两路线，函数工具使用 Responses 模型。
- 通过 docs-langchain/reference-langchain、PyPI 元数据及实际 wheel 源码核对构造和消息转换。Fireworks 1.6.1 使用 fireworks-ai 1.2.11；Together 0.4.0、xAI 1.3.0；Perplexity 1.4.1 使用 perplexityai 0.43.5。SDK 的 langchain-core 1.6.3 与核心环境隔离，未修改核心 uv.lock/requirements.lock.txt。
- 首次原生测试发现 Fireworks SDK 会追加 /v1，收窄到正确的 /v1/chat/completions 路径并明确 inference 根；未扩大受控 HTTP 的主机/路径权限。Fireworks/Together 转换遗漏公开 reasoning、Perplexity 标准图片导致原生校验失败，先用真实 SDK 复现再补最小内容适配。Perplexity reasoning_steps 原生虽保留元数据但未进入公开消息块，再补标准 reasoning 投影并验证公共历史读回。原有流解析/工具绑定/JSON Schema/异常转换仍由 SDK 执行，没有重写 Agent 循环。
- 新增四种 SDK 的 28 个运行场景分批通过；API/目录/环境及专用内容 54 项、原有 SDK 和 HTTP 回归 69 项通过，共 **151 个不同定向场景**。覆盖图片、思考强度、公开 reasoning、工具循环、结构化结果、取消、目标撤销、限流且无隐式重试、五种条目/协议 HTTP Run 与 Context；失败后只运行失败或相关变动集合。原 Ollama 测试的输入窗口断言改为使用配置值，适应 I16i 已调整的模拟模型额度。
- 四份锁分别为 46/47/47/35 个 wheel，安装成功后从核心 wheel 中读取安装计划并核对引用。实际构建和检查 SDK 锁/辅助模块内容，SDK 本身和模型权重未打进核心 wheel。实际 SDK 调用使用模拟 Provider，不作为云账号、官方全部模型目录或其他平台验收；Fireworks 账号级/Perplexity 专用模型发现仍未新增。
- 更新任务、[接入说明](partner-sdk-adapters.md)、当前能力正文/文末历史、安装矩阵和 API 兼容性记录。API 结构仍为 rc.52、151/113/302；没有新路径、公共字段或协议枚举，不自动迁移已有自定义端点配置。
- Ruff、五个受影响源文件 mypy、4591 个本地文档链接/锚点、全部 302 个 Schema 与 API 操作对齐检查通过；最终 wheel 的目录、12 份 SDK 锁及桥接模块与源码逐字节一致。所有改动代码/数据保持英文且单文件小于 1500 行。全量套件未运行，本阶段覆盖新增和原有 SDK、公开 HTTP、目录与安装受影响集合。
- 正式发布剩余暂估 **14%–26%、8–14 开发人日**（环境齐备）。其余 60 项特殊 SDK、其他平台锁、旧 LangChain 组合、真实服务及跨平台终验继续；I07m3d 完成，不勾选 I07m 全部范围。
- 提交：`feat(core): add Fireworks Together xAI and Perplexity SDK adapters`。

## 2026-09-14 · I26g4d 配置、权限与重启恢复联合验收

- 新增实际 FastAPI/LangGraph 组合验证：等待审批时排队旧任务，再修改会话模式/模型、模型 Profile 强度/窗口/输出额度并 clear；同进程和实际服务重启分别核对旧 Run 的线程/代次/配置摘要、真实请求、上下文来源及原始文件效果。已接受队列保持原配置，新接受 Turn 才使用新设置和 epoch。
- 并发接受与 Session 修改验证 409、不生成陈旧 Turn、无请求派发及原幂等键可重试；显式 null 在服务/项目两级跳过会话模型，省略仍选择会话模型。Provider 禁用/端点改变后，重启答复不会联系原目标或备用模型。用户/项目硬限制收紧后，原审批不能写文件；权限放宽不扩大已排队只读 Run，新 Turn 可以写入。
- 先通过两个 API 场景复现缺口：活动 Run 原用户或 Agent 权限为只读，后来放宽，隔离 MCP 可写连接错误返回 201。修复 live_scope，将活动 Run 的完整冻结权限层纳入与实时层共同检查；复用同一检查覆盖连接接受与批准后实际启动，并增加启动前拒绝场景。保持未来 Session Plan 不改变活动 Build 的既有行为。
- **13 个新增场景**（10 个配置恢复、3 个容器边界）及 **44 个不同既有场景**，共 **57 项分批通过**。队列测试最初将“工具不能执行”误当作“名称必须从模型列表移除”，改为核对工具错误、文件未产生及新 Run 实际成功，保留既有工具可见性语义。失败后仅重跑失败/新场景；全量套件未运行，范围集中于本批权限修正及相关配置/审批/恢复路径。
- 这是 API 权限行为收紧：部分新连接 201→403，已批准启动也须遵守冻结上限；已同步 breaking-changes、API 参考、模块化 YAML、单文件 JSON 和运行时 OpenAPI 说明。字段/路径/Schema/数据库不变，仍为 rc.52、151 操作/113 路径/302 Schema，内部 Run 工具版本保持 33。
- 新增[配置恢复验收](configuration-continuation.md)，更新任务 I26g4/I26g4d、需求台账和能力文末历史。框架依据经 docs-langchain/reference-langchain 核对原生重执行/幂等及 Command.resume；未增加恢复循环。
- 静态验证：Ruff、两个受影响源文件 mypy、4575 个文档本地链接/锚点及改动文件的英文/1500 行限制通过；两份 OpenAPI 经标准验证器校验成功，302 个 Schema 与运行时 151 个操作逐项核对。JSON 相比上次提交仅连接说明变化，与模块化 YAML 对应字段一致。
- 发布剩余暂估 **15%–27%、8–15 开发人日**（环境齐备）。后续集中于其余 64 项 SDK、其他平台锁、全服务和真实环境/跨平台正式交付；测试引擎不作为真实 Docker 验收证据。
- 提交：`fix(core): enforce frozen permissions for MCP container startup`。

## 2026-09-14 · I16i 原生对话即时记忆写入

- 完成 R06-03 的实际工具链：Build 及显式声明的可写自定义主 Agent 通过 remember_memory 即时写入官方 Store。用户/项目范围绑定会话，引用必须来自当前 Turn 的真实用户文本；来源版本和稳定工具调用身份进入审计摘要。Plan、子 Agent、工作流和旧版本 Run 不增加工具。
- 复用 StructuredTool/create_agent、MemoryService 与 MemoryJournal，未引入新框架或数据库迁移。冻结/实时工具和权限交集、当前代次及锁等待后复核阻止新增越权写入；已接受写入意图按原日志完成恢复。自动提取/注入开关与显式写入独立。
- Store 写入前后故障均进入 recovery_required，恢复同一原生调用只产生一个 Memory；用户删除后的旧调用返回已删除状态，不重新创建。成功回执重新读取 Store，下一实际模型输入按既有相关性/预算规则使用新事实。
- 新增 **22 个**原生行为场景；已有记忆 API、Agent API、记忆上下文与三协议回归 **46 个**；因共用模拟模型额度调整，补验模型集成、HTTP 执行、备用模型及自定义 Agent **43 个**。合计 **111 个不同场景分批通过**。首次运行发现部分测试把权限写在错误配置字段、以及项目意图阶段未提供模拟分类输出，修正测试设置；同时补充缺失项目 scope 的明确工具错误。失败后仅重跑受影响或失败集合。
- 新增工具描述使原 2048 token 的通用模拟模型额度触发既有保护；将测试基准输入额度改为 16384，并同步用量读回断言。生产上下文容量、估算、压缩和暂停规则未改。框架 MCP 核对、测试与局限见[即时记忆写入](memory-tools.md)；不把模拟 Provider 算作真实模型意图效果验收。
- 更新任务 I16/I16i、验收 R06-03、能力正文及文末历史、API 参考/来源说明和独立兼容性记录。工具共 25 个，API 仍为 rc.52 的 151/113/302；内部工具版本 33 的降级限制已记录。
- Ruff、8 个源文件 mypy、4551 个文档本地链接/锚点、API 操作对齐及改动源码的英文/1500 行限制检查通过。全量套件未运行：本阶段执行了新增工具与共享记忆/模拟模型受影响集合，没有扩展至无关模块。
- 完整发布剩余继续暂估 **16%–28%、8–16 开发人日**（环境齐备）。该缺口已完成，其余 64 项 SDK、I26g4d 配置/权限/恢复组合、真实外部服务、跨平台与容器终验仍须推进，不按一个工具机械下调总估算。
- 提交：`feat(core): add explicit agent memory writing tool`。

## 2026-09-14 · I26g4e Agent 工具目录一致性

- 继续处理任务清单中已确认的目录缺口。静态注册集合补齐 git_commit/git_push/git_pull/run_workflow，内置 Build、独立自定义及 extends:builtin 定义的 effective_tools 不再遗漏这些工具，也不再误报 unavailable_agent_tools。未知名称继续单独告警，显式 tools: [] 仍清空继承列表。
- 先以三个 API 场景复现旧行为失败，再修正注册集合。修改只涉及目录投影，不修改模型工具执行器、运行版本、角色规则、审批或权限策略；保留 GET/ETag 稳定及原有版本冲突契约。
- Agent API 与 Git 写工具 **28 项通过**，覆盖三种目录场景、CRUD/覆盖、Plan、旧运行版本、局部文件范围、批准/拒绝/撤销及远端写入。工作流权限三个回归最初超时；加入暂停状态诊断后确认是测试模型 2048 token 额度被 2100 token 的后续输入超过，生产上下文保护正常生效。将工作流执行测试的模型额度设为 8192，保持服务限制代码不变，并保留对异常暂停的明确诊断。
- 工作流非法/禁用/身份变化目标及普通/引导/固定版本恢复共 **6 项通过**。本阶段共 **34 个不同定向场景分批通过**，失败后只运行失败模块及受测试夹具影响的主流程，没有运行完整套件。测试使用本机 Git 和模拟模型端点，不作为真实远端账号/跨平台验收。
- 受影响源码 mypy、相关文件 Ruff 与差异检查通过；更新任务清单、Agent/API 字段说明、能力正文及文末追加记录。公共接口结构不变，OpenAPI 保持 rc.52、151 操作/113 路径/302 Schema，Provider 仍为 19 available / 64 pending；兼容性文档补充目录版本与 ETag 注意事项。
- I26g4e 完成。I16i 即时记忆写入、I26g4d 配置/权限/恢复组合、其余 SDK 与外部环境终验继续；本项范围较小，发布剩余估算维持 **16%–28%、8–16 开发人日**（环境齐备）。
- 提交标题：fix(core): align agent tool catalog with implemented tools。

## 2026-09-13 · I07m3c 常用原生 Provider 与能力变更历史

- 按用户要求接入常用 Provider：Gemini Developer API、Ollama、Groq、OpenRouter、Qwen/QwQ、Moonshot，保留并回归已有 OpenAI/Anthropic/DeepSeek。新增七个 worker 适配，目录现为 19 available / 64 pending、21 个协议组合；不把 Azure/Bedrock 等其他特殊云认证或全部 83 项视为完成。
- 通过 docs-langchain/reference-langchain MCP 和实际 wheel 源码核对原生构造；分别使用 Google GenAI、Ollama、Groq、OpenRouter 及 OpenAI 派生类的公开客户端入口。核心 HTTP 继续承担目标授权和凭据，worker 仅使用占位身份；Google 禁止隐式 Vertex/ADC，Ollama 不自动下载模型。
- Gemini/Ollama 分别新增 google_genai/ollama_chat，模型发现使用官方只读 SDK；Groq 自带 openai/v1 前缀，发现与执行均采用该原生路径。reasoning_effort、总窗口/输出额度、工具及结构化 Schema 按 SDK 映射，保持实际模型/用户图片声明优先。
- 本机实际下载并校验完整依赖锁，安装/复用八个独立环境；新增锁含 35–47 个 wheel，核心依赖未升级。CLI 支持所有已实现 SDK 的 validate/install；构建 wheel 核对新增共享目录、worker、发现模块及八份锁的字节。
- 原生测试发现并处理 Groq 路径前缀、Schema 非流式 AIMessage 与跨进程错误分类；先复现不接受完整 AIMessage 和未知原生 HTTP 错误，再补适配。校正测试中的 Groq usage/reasoning 原生字段、Gemini 原生字段及 JobAccepted 标识；API 用独立业务目录避免前次测试遗留队列被下一次测试领取。
- **177 个不同定向场景分批通过**：57 个新增原生 SDK 行为，45 个配置/目录/API/环境场景，75 个既有原生模型、SDK、发现、连接测试、embedding、思考和接口契约回归。失败后只复跑失败项；没有运行全量套件。测试使用实际 SDK 进程及模拟 HTTP，不宣称真实云账号、Ollama 推理引擎或跨平台运行验收通过。
- Ruff、487 源文件的 Windows/Linux/macOS mypy、两份 OpenAPI 和 302 个 Schema、151 个操作集/83 项目录/锁/文件大小检查通过。协议扩展对严格客户端有破坏性影响，已在[独立兼容性文档](../api/breaking-changes.md)记录；接口数量仍 151/113/302，无数据库迁移。
- 更新[当前能力文档](current-capabilities.md)正文并在末尾追加本批前后变化、API 影响、验证、剩余范围和提交标题；在总索引及任务清单明确今后每次能力/API 改动均须追加，不覆盖历史。
- I07m3c 完成；I07m2b/I07m3b/I07m4、I16i/I26g4d/I26g4e 及 I25–I27 仍保留。发布剩余暂估 **16%–28%、8–16 开发人日**（环境齐备，外部等待另计）。
- 提交标题：feat(core): adapt common native providers and record capability changes。

## 2026-09-13 · I00a 当前服务能力完整盘点

- 按用户要求输出[当前能力、API 与内置 Provider 清单](current-capabilities.md)，以 f9f7105 / rc.51 代码为基线，覆盖服务配置、会话/执行、主/子 Agent、上下文/图片/记忆、文件/Git/进程/容器/网络、审批/副作用、MCP/OAuth、Skill/Plugin、工作流/调试、导出/迁移及运维分发。
- 完整列出 151 个 HTTP 操作、113 条路径，并链接请求/响应参考；列出随包 83 项 Provider 原名、ID、包及状态，明确 12 项已接通、71 项待适配和 14 个协议组合。七个内置 Agent、24 个固定工具、12 个命令、五类工作流节点和 CLI 单独列出；依赖就绪与真实账号验收不混作实现完成。
- 发现原 R06-03 台账用记忆 API 测试代表 Agent 即时写入，实际运行工具没有此入口。修正证据范围，新增 I16i，将 I16 父项恢复为未完成；保留已完成的记忆子项。
- 发现 Agent.effective_tools 的静态登记集合遗漏已接入的三个 Git 写工具和 run_workflow，新增 I26g4e，能力文档说明目录读回限制。本次仅盘点，没有改动应用代码或借文档变更修复运行行为。
- 更新总索引和任务清单，修正旧的 API 数量/Schema 数量/版本。核对操作集与运行时/设计一致、Provider 清单与随包资源一致、Agent/工具/命令名称；五份变更文档的 892 个本地链接/锚点通过，修正一处历史失效决策锚点。仅文档变更，不运行应用测试或全量套件，不访问真实 Provider。
- 无 API 字段、路径或行为变化，不新增破坏性变更。最近发布剩余估算仍为 18%–30%、9–17 开发人日（环境齐备）；新暴露缺口在后续实施时评估，不因文档完成而下调。
- 提交标题：docs(core): inventory current capabilities APIs and builtin providers。

## 2026-09-13 · I07m3a 独立 SDK 环境与 ChatDeepSeek

- 继续剩余 SDK 工作，并按用户新增要求建立[API 兼容性/破坏性变更记录](../api/breaking-changes.md)。本批保持既有有效请求、protocol 枚举、旧配置序列化和激活指纹；新增 SDK 资源的严格客户端类型升级要求单独记录，不用“新增字段”掩盖客户端影响。
- 首个 ChatDeepSeek 原生 worker 已接入。核心 BaseChatModel 代理复用 LangGraph/create_agent、原生工具绑定与消息结构；worker 使用自己的 langchain-deepseek，不把全部依赖装进核心环境，不使用 Deep Agents 或 pickle。当前目录为 12 项 available、71 项 pending。
- HTTP 由原有核心客户端发送，worker 启动前和每个实际请求前均检查 Provider 授权；实时凭据只在核心解析。消息/响应使用有界内部通道，保留图片、公开 reasoning、工具调用及参数、结构化输出和用量。内部临时身份不属于客户端配对；依赖隔离不等于操作系统沙箱。
- 复用 NativeExecutor 的进程树所有权和原有 wheel 哈希安装器。SDK 环境按完整锁摘要标识，成功安装/导入后原子发布 manifest，未完成目录不可执行，完成目录不原地升级。新增 validate/install CLI、显式代理环境引用、超时覆盖及可选安装日志；Windows x64 锁随 wheel 发布，安装时才下载依赖。
- 实际下载并校验 39 个 wheel：langchain-deepseek 1.1.0、langchain-core 1.6.3、langchain-openai 1.6.2、openai 3.13.0 等；核心仍为 langchain-core 1.6.2、langchain-openai 1.6.0、openai 3.8.0，核心依赖锁未改。首次直连在本机网络下超时，未发布 manifest；显式选择现有代理后同锁成功，重复安装复用成功。初次 SDK 测试在安装未完成时因缺少环境报错，不计为功能失败复现或通过证据。
- 实际进程测试复现并修复握手时过早等待服务端连接关闭、重复读取已缓存 HTTP 响应和供应商异常子类失去原生限流分类；上下文溢出、网络超时与核心权限拒绝分别保留。另先复现 ToolMessage.artifact 中非 JSON 对象阻止调用，再按原生模型输入语义保留本地产物、仅传模型可见内容，不改变原消息。
- 最终 **97 项定向测试通过**，覆盖 SDK 原生进程、环境/配置身份、完整 HTTP 对话与 Context、早期流/取消/作用域关闭、工具循环、结构化输出、原生错误及旧 Provider/插件依赖安装/原生三协议。开发只运行受影响集合，失败后局部复跑；没有运行全量套件，没有调用真实 DeepSeek 账户，没有把旧 LangChain 0.3 或其他操作系统算作已验证。
- 实际构建 wheel，核对 worker、共享通道及 SDK 锁字节；独立 Python 从 wheel 导入 CLI 并校验内置锁成功，没有回落源码路径。Ruff、三目标 484 源文件 mypy、两份 OpenAPI 及全部 Schema 通过；修改文件均不超过 1500 行限制。
- OpenAPI rc.51 保持 151 操作/113 路径/302 模型，仅 ProviderDefinition 新增 sdk_runtime_ref。SDK 引用随 Run 冻结并参与项目激活；缺失/错误环境有就绪诊断，任意解释器路径被拒绝。兼容性文档、安装说明、API 参考、任务清单和索引同步。
- I07m3a 完成，I07m2b/I07m3b/I07m4、I25/I26/I27 和 I26g4d 仍未完成。整体发布剩余暂估 **18%–30%、9–17 开发人日**（环境齐备），后续继续旧依赖组合、其他平台锁及其余 SDK 构造与联合验收。
- 提交标题：feat(core): run native DeepSeek in a locked SDK environment。

## 2026-09-13 · I07m2a 内置 Provider 目录与受控协议选择

- 继续剩余 I07m。将官方聊天目录全部 83 项发布为内置类型资源，保留原目录名称、真实包/类、文档链接、特殊依赖约束和显式历史别名。通过 docs-langchain 再读取当前完整名称目录，并与随包数据核对；通过 reference-langchain 核对继续采用原生 BaseChatModel 入口。
- 新增 GET /provider-integrations 和 GET /provider-integrations/{integration_id}；有限目录一次返回，不加载可选 SDK、不联网探测、不自动创建已配置 Provider。ETag 按返回内容计算，调用方得到独立副本，不能改变进程内目录。没有多模态静态能力字段参与执行判定。
- 11 项条目、13 个协议组合已接入现有受控客户端：ChatOpenAI 两协议，ChatAnthropic 和 ChatAnthropicTools，vLLM、Auxen、DaoXE、FuturMix、Snowflake Cortex REST API、TokenMix、Tuning Engines，以及 Synthorai 两协议。历史 AnthropicTools 显式使用当前 ChatAnthropic，不导入已移除类。其余 72 项返回 pending，尚不开放伪装成可执行的配置。
- ProviderDefinition 可选 integration_id；未知、pending 或协议不匹配时 422，不创建/启用半成品。显式 base_url 保持必填，目录地址只是建议，不覆盖用户端点或具体模型的 vision/思考设置。所有选择继续走原生消息转换、每请求实时授权/凭据解析和客户端清理。
- 接入类型加入冻结目标及项目激活指纹。外部文件改换类型后必须重新启用，重新启用也不能把旧运行的冻结类型重定向；旧 Provider 省略/null 字段不序列化，原激活指纹和冻结配置摘要保持不变。
- 新目录/API/配置/13 协议选择/图片与思考映射/授权冻结测试及接口盘点共 **22 项通过**；Provider CRUD、发现、连接测试、冻结配置、模型强度和原生协议的六模块回归 **62 项通过**，合计 **84 个不同场景**。没有跑全量套件，也没有调用这 11 家真实端点或安装 72 项可选 SDK。
- 使用现有 build_backend 实际构建 wheel，校验目录资源字节与源码一致；隔离 Python 进程从 wheel 导入模块并读取 83 项/11 项可用协议类型，未回落源码导入。仅增加 package-data，不改变核心依赖锁，不把大型或冲突 SDK 打进核心环境。
- API/OpenAPI rc.50 增至 **151 操作、113 路径、302 模型**；新增两种目录响应与 ProviderDefinition 字段，人工文档和索引同步。456 行分发 JSON 与模块化 YAML 等价；两份规范、全部 Schema、修改文件格式及三目标 479 源文件 mypy 通过。任务清单只完成 I07m2a，I07m2/I07m3/I07m4 保持未完成。
- 整体发布剩余估算维持 **20%–35%、10–20 开发人日**（环境齐备，不含等待账号/引擎/平台），下一阶段为独立 SDK 运行与安装及特殊工厂。I25/I26/I27 和 I26g4d 继续保留。
- 提交标题：feat(core): expose builtin provider catalog and managed protocol selections。

## 2026-09-13 · I07k / I07l 思考强度与模型图片声明

- 本阶段落实模型 reasoning_effort 与图片能力优先规则，仅修改 CoreService。新增全目录内置 Provider 的范围保留在 I07m，不用完成两项配置能力代表全部 83 项已接入。
- ModelProfile 新增 reasoning_effort 和 reasoning_effort_levels。用户可声明具体模型档位，空列表为未知；请求值与非空列表校验，配置强度要求 reasoning=true。省略/null 强度不传参数，空字段不进入旧 Profile 序列化，保留冻结配置摘要。
- 继续复用 ChatOpenAI/ChatAnthropic：原生映射分别为 Chat reasoning_effort、Responses reasoning.effort、Anthropic output_config.effort。自定义端点可按对应协议接收，服务不静默忽略或替换不支持的值；LangGraph/create_agent 无需自建思考节点。仅交付模型级设置，没有增设会话/单轮覆盖字段。
- Run 接受冻结具体 Profile；更改配置后，已接受运行仍发送旧强度，新运行采用新值。Context 记录实际调用请求的强度，null 保持未指定/旧记录含义，不推算供应商最终档位。
- 用户明确要求目录多模态 false 不能硬禁用：现有工厂已将用户声明完整传给原生 profile，本次补充公开字段说明和原生 Agent 行为回归。用 SDK 静态 image_inputs=false 的标识连接模拟端点，vision=true 后图片实际发送；不声称该真实模型支持图片。三协议的上传/格式校验/原始产物测试、切换历史图片及备用模型能力测试通过。
- 通过 docs-langchain/reference-langchain 及已安装原生包核对思考参数、模型资料覆盖和全部目录条目；33 项原生与 50 项社区/兼容入口共 83 项已记录准确包、类、参数和特殊约束。多项最新 SDK 仍依赖旧 LangChain；后续独立环境、特殊工厂、凭据/传输边界和真实平台验收由 I07m2–m4 完成。没有安装全部 SDK 或调用真实账户。
- 先复现新增强度字段未被接受；原生请求/旧配置组 **31 项通过**，新增 API/冻结/静态能力覆盖/上传/契约组 **37 项通过**，Provider/冻结配置/历史图片切换/fallback 回归 **50 项通过**。三组共有 **107 个不同场景**，11 个原生强度场景在前两组有重叠，不重复累计；新增两个测试文件含 16 个场景。开发仅运行相关集合，未运行全量套件。
- API/OpenAPI rc.49 保持 149 操作/111 路径/300 模型。新增字段、实际请求语义和图片声明优先已同步；452 行分发 JSON 与模块化 YAML 等价，变化限定版本及两个模型。两份规范、300 个 Schema、74 份 Markdown 文件链接和全部 122 个需求 ID/顺序校验通过。Ruff、修改文件格式与三目标 478 源文件 mypy 通过。
- 任务清单勾选 I07k/I07l，I07m 只勾选研究证据子项。新增全目录运行支持后，整体发布剩余暂估 **20%–35%、10–20 开发人日**（环境齐备），取代扩展前 6%–12% 的估算；首批原生 SDK 桥接验收后再调整。原 I25/I26/I27 和 I26g4d 仍未完成。
- 提交标题：feat(core): configure reasoning effort and honor model capabilities。

## 2026-09-13 · I07j 总上下文窗口配置

- 用户要求区分思考强度、最大输入额度与最大上下文窗口。本次实现总窗口配置；核实 reasoning 仅为能力声明，服务尚未开放 reasoning_effort 入口。docs-langchain/reference-langchain 和已安装 ChatOpenAI/ChatAnthropic 确认原生模型支持该参数，具体档位取决于 Provider/模型；无需改写 LangGraph 执行器。
- 新 ModelProfile.context_window_tokens 表示输入/输出共享总窗口，input_token_limit 统一计算总窗口减本次 max_output_tokens。主/子 Agent、备用模型、意图、摘要、结构化 Job、记忆提取和历史分块使用此额度；自动压缩不重复预留输出。窗口等于或小于输出上限拒绝。
- 原 max_input_tokens 保持既有输入额度含义；新旧字段二选一，不接受显式 null。省略字段不进入序列化，旧 Provider 文件和冻结 Run 配置摘要保持原样，不自动改写已保存运行。配置变更只影响后续新运行。
- Context 新增 context_window_tokens/max_output_tokens，原 max_input_tokens 返回实际输入额度。观察器携带真实候选 Profile，摘要/意图减小输出时按本次实际值记录，不使用模型原始输出上限冒充。模型目录提供容量说明；LangChain 的原生 profile 窗口资料与服务输入派发额度分别映射。
- API/冻结配置 **15 项通过**；三协议、窗口拒绝/允许、候选独立容量、Job 精确边界和摘要真实预留等 **29 项通过**。八个共用模块初轮 47 通过/7 失败：修正新增测试的图片参数，以及新空值校验误伤旧模型内部赋值的问题后，仅复跑相关失败及新增赋值场景，共 19 项通过。
- 契约/Provider/发现/记忆回归初轮 40 通过/1 失败。该记忆测试的 2048 输入夹具在第二轮触发摘要，模拟端点不提供摘要；以 HEAD 原源码在独立进程中只读导入，同一用例仍失败，确认是既有夹具容量问题。仅为该三轮记忆用例提供足够容量，并让异常暂停立即给出断言；单项再验通过。没有修改服务以绕过容量检查，也未在仓库保留基线核对脚本。
- 本批 18 个模块共 **141 个不同场景**已分批通过，包含 21 个新增/扩展的窗口场景；局部重跑不累加覆盖。未运行全量套件。测试使用本地原生 SDK/StateGraph 与模拟端点，未宣称验证真实供应商的精确 token 数。
- API/OpenAPI rc.48 保持 149 操作/111 路径/300 模型，ModelProfile 两种配置和 Context 真实额度已同步；452 行 JSON 与模块化 YAML 等价，两份规范及全部 Schema 校验通过。Ruff、修改文件格式、三目标 478 源文件 mypy、文档文件链接及 122 个需求 ID/顺序检查通过。
- 已更新任务清单和验收台账。整体发布剩余估算维持 **6%–12%、3–6 开发人日**（环境齐备），I26g4d 及真实联调/跨平台终验继续；本次额外配置能力不替代这些验收。
- 提交标题：feat(core): configure shared model context windows。


## 2026-09-13 · I26g4c 外部文件证据与命令快照核对

- 继续剩余清单，完成工作区外文件回执和命令快照验证。会话配置/权限/恢复等剩余组合转列 I26g4d，I26g4/I25/I26/I27 总项仍未完成。仅修改 CoreService，未改动本次开始前已有的 StudioClient 提交。
- 先通过 HTTP 复现 external_file 的 null 回执被错误接受，以及 unknown 操作的前后产物无法从 Run 查询。新增共享回执约束，绑定冻结身份、绝对路径/根目录、expected_digest 和写入编码内容；原文可用时重算精确编辑。错误结果可修正，不消耗 unknown 或幂等键。
- 文件证据核对可用状态、完整字节、Operation/Run/file_stage；人工上传文件经验证后，在核对事务内发布带 reconciled_from 的规范工具产物，原材料/新产物/证据一起保留，重复请求不重复发布。Run 产物列表可发现操作原前后证据及规范结果。
- 默认要求完整文件证据；显式 artifact_status=unavailable 可声明原本存在的文件侧缺失，其余引用继续核验。编辑原文缺失时不能完整证明替换计算，保留人工确认的摘要和明确缺口。核对不读取当前目标；原生 StateGraph 验证创建/覆盖/编辑/删除的完整和缺失证据恢复，均不覆盖后来用户编辑。
- 先复现命令快照记录已删除仍可成功核对。现共用 SnapshotContentStore 及副本文件工具的记录/归属校验，验证清单产物和所有文件内容；提交前复核快照元数据、操作保留关系和产物元数据，原子保护依赖。缺少快照/清单为 404，错误归属 422，损坏内容 503，核对期间变更 409。无法提供的前后字段可分别省略，坏引用不自动降级，也不补造历史快照。
- 定向测试分批 **40、47、9、66、3 项通过**，含局部重叠，共覆盖 158 个不同场景。范围是外部文件写入/核对、Shell 原生恢复/快照、副本文件证据、进程/Gist/MCP/变更核对、Artifact 和 API 盘点。新增外部文件测试文件 23 个参数化场景，Shell 扩展 7 个场景并补充保留断言。未运行全量套件；类型修正、失败复现和重复验证不算新增覆盖。
- 通过 docs-langchain/reference-langchain 再核对节点重入及 StateSnapshot，继续使用原生检查点和业务效果台账，不改变中断顺序、不引入 Deep Agents。测试使用当前 Windows 的真实文件和进程、本地模型/远端协议模拟，不作为其他操作系统或在线账号联调证据。
- API/OpenAPI rc.47 保持 149 操作/111 路径/300 模型，更新回执语义、产物发现和来源说明；452 行 JSON 与模块化 YAML 等价，两份规范校验通过。Ruff 和三目标 478 源文件 mypy 通过。全部 300 个 Schema、文档文件链接、122 个需求 ID/顺序及修改文件格式检查通过；最大 Python 文件 1198 行。
- 完整发布剩余估算 **6%–12%、3–6 开发人日**（环境齐备，不含等待账号/引擎/操作系统）。下一阶段 I26g4d；真实外部服务、Docker、其他系统运行及最终交付仍未完成。
- 提交标题：fix(core): verify external file evidence and command snapshots。

## 2026-09-11 · I26g4b 副本文件回执与缺失快照恢复

- 继续 I26g4b，完成工作副本四类文件工具的核对和历史快照缺口处理。原有范围中的会话配置/权限等组合，以及工作区外文件、命令快照引用验收，明确保留在 I26g4c；I26g4 总项没有提前标为完成。
- 先复现缺失结果、错误摘要/快照/产物、目录删除条目数/类型或子树摘要不符，以及完整快照中字节损坏仍被核对为成功。新增共享文件回执定义，正常输出、成功核对与重复调用使用同一字段约束，错误不会消耗 unknown 或原幂等键。
- 完整快照检查工作区、操作保留归属、产物 Run/快照来源、清单和全部文件字节；包括本次未修改的文件。全部冻结变更路径逐一核对状态，目录删除还对照完整子树摘要。字节读取在写事务外执行，提交前重新检查快照元数据/所属关系及产物元数据，快照/产物保护与结果一起提交。
- 显式 snapshot_status=unavailable 可说明一侧或两侧无法提供可验证快照，各缺失侧的三个引用须全部为 null；另一侧仍严格校验。没有自动降级、重新捕获、推算或伪造旧快照。用户确认文件效果后，原执行线可以继续，结果保留缺口，后续新消息可以捕获新的实际文件边界。
- 补查发现 unknown 操作的快照产物此前不能从 Run 产物 API 发现。现按运行及操作的前后快照关联，分页返回清单和目标文件产物；不逐项列出快照中其他文件。新产物 origin.snapshot_role 标识 manifest/file，旧元数据缺省角色仍可查，内容摘要与已记录元数据不被改写。
- 原生 StateGraph 覆盖 write_file/edit_file/delete_file/delete_directory 的完整/缺失后快照两种情况；已确认写入或删除只执行一次，后来编辑/重建内容保留。另实际创建分叉，确认新消息对应的是新捕获的用户编辑状态，丢失的旧快照 ID 仍无记录。
- 14 个相关模块 **160 项通过**，覆盖文件回执、原生续跑/分叉/阶段快照、内容存储、既有写入、Gist/MCP/进程/变更核对和 API 盘点。随后双侧缺失和“字节完整但冻结状态不符”两项补充测试通过。产物可发现性补充后，查询、附件、分叉、原生恢复及进程的 **38 项定向回归通过**，与首组有重叠，不累加为独立覆盖；两个新测试文件共 33 个参数化场景。测试中的字节摘要导入、无参数夹具及领域模型读回修正不计新增覆盖。没有运行全量套件。
- 通过 docs-langchain/reference-langchain 核对节点重入、持久化边界与 StateSnapshot，继续复用 LangGraph Saver 和现有 SnapshotContentStore；不引入 Deep Agents。查看早期文件工具提交，确认 changes、快照 ID 和产物 Run 归属从初版即已保存，既有完整回执不要求新增 snapshot_status。
- API/OpenAPI rc.46 保持 149 操作/111 路径/300 模型；更新规范目录中滞后的版本说明。452 行 JSON 与模块化 YAML 全量等价，两份规范和全部 Schema 校验通过；Ruff、修改文件格式及三目标 476 源文件 mypy 通过。
- 当前完整发布剩余估算 **7%–13%、3–6 开发人日**（环境齐备，不包含等待外部账号/引擎/操作系统）。I25/I26/I27 及真实环境终验仍未完成，下一阶段为 I26g4c。
- 提交标题：fix(core): verify file receipts and preserve missing snapshot boundaries。

## 2026-09-11 · I26g4a 接受变更与受控进程核对

- 继续 I26g4，先完成接受文件变更和进程结果这一可独立验收阶段；专用文件工具快照及其余会话/权限组合明确保留在 I26g4b，未把 I26g4 总项标为完成。
- 先复现修改、删除、重命名、二进制变更的缺失/错误身份/错误目标状态回执仍被接受，以及 executable=false 被数值 0 冒充。核对、执行和放弃后的收尾改为共用冻结结果与规范 JSON 校验，错误 422 不消耗 unknown 或幂等键；修正后原 Job 成功，之后的用户编辑或重新创建文件不被覆盖。
- 先以原核对入口复现错误 Process ID 和布尔退出码被接受。受控进程现验证其 Operation/Run/generation/Invocation、命令摘要、执行环境、退出字段和两条日志；日志字节在写事务外验证，事务内复核元数据及已结束的 Process。错误/部分/另一条流或另一进程的日志拒绝，缺失/损坏字节分别为 404/503，过程变化或仍运行为 409。
- 保留“用户确认结束但无完整回执”的既有语义：省略/null 规范化为正确 Process ID 与明确 null/unknown，不猜退出码或日志。人工上传的日志在核对事务中发布新的不可变进程输出，origin.reconciled_from 保留原材料，原/新产物及证据一起保护；重复请求不再生成产物，Run 产物查询和真实 ZIP 导出可以读回。
- 原生 Shell 回执丢失测试发现工具层会把异常吞为普通错误回复，使节点结束并丢失恢复结果的机会；前台等待及已经释放句柄后的持久 unknown 现在都传回图执行器。核对后复用原 Process 返回完整状态/日志预览，实际命令只执行一次。旧成功操作的 null 回执另行先复现恢复停滞，再通过 Operation→Process 稳定关联兼容读取，不改写历史核对记录。
- 15 个相关模块共 **110 项通过**，包含接受/放弃变更、实际本机命令、进程与输出、Shell 网络权限、Gist/MCP 核对、Job 恢复及 API 盘点。最后补齐旧空回执后，Shell 原生续跑及进程恢复另 **7 项通过**，与前组有重叠，不累加为独立覆盖。三个新测试文件含 30 个参数化场景。没有运行全量套件；初始测试故障注入对象修正及诊断重试不算新增验证。
- 已通过 docs-langchain/reference-langchain 核对节点重入、原生错误续跑与 StateSnapshot；保持原中断顺序、原生框架和既有台账，不引入 Deep Agents。真实文件与本机进程测试在当前 Windows 运行；模拟网络不作为实际 Docker/在线账号证据。
- API/OpenAPI rc.45 保持 149 操作/111 路径/300 模型，452 行 JSON 与模块化 YAML 等价；两份规范和全部 Schema 校验通过。Ruff、修改文件格式、Windows/Linux/macOS 三目标 474 源文件 mypy 通过，未修改 UI 或 CoreService 之外的代码。
- 本阶段完成后，完整发布剩余估算 **8%–14%、4–7 开发人日**（环境齐备，不含等待账号/平台时间）。下一阶段 I26g4b 处理专用文件工具快照和剩余复杂语义；I25/I26/I27 总体验收仍未完成。
- 提交标题：fix(core): validate apply and process reconciliation results。

## 2026-09-11 · I26g3 MCP 回执验证与错误后提问恢复

- 承接本轮第一阶段提交 72dec68，完成第二个独立阶段。先复现最终 MCP ToolMessage/协议轮次的非法 JSON、错误工具身份及错误结果类型仍能把 unknown 写为 succeeded；现在成功核对先读取并验证产物，再提交状态，失败可修正后沿用原幂等键重提。
- 核对和结果复用共用原生 ToolMessage、CallToolResult、InputRequiredResult 解码；轮次要求明确布尔 input_required，兼容 SDK 字段名和协议别名。通过 docs-langchain/reference-langchain 与所选包源码确认：只支持 elicitation，拒绝仅状态续传、sampling 和 roots，未另造协议执行器。
- 附件缺失/损坏、错误归属和提交前元数据变化均保持 unknown。字节校验在业务写事务外执行，事务内复核元数据；结果附件即使不在 evidence_artifact_ids 中也建立保留引用，成功请求的重试不重新核对或派发。
- 原生恢复测试进一步复现：错误节点保留旧审批 interrupt，重新递交其批准值会误答之后的 MCP 提问。错误续跑使用框架已保存的答案，真实的新问题继续生成受管答复；新答案落库后再中断的场景也已先复现并修复，不能把 answer_received 当成已经消费。
- 最终工具结果、普通轮次和提问轮次均能完成同一 Run 的显式恢复；已确认的远端调用只执行一次，提问答复仅发出下一轮。真实原生 StateGraph/MCPAdapter/FastMCP 使用本地协议服务，未调用在线 MCP 或 Provider 账号。
- 13 个相关模块 **94 项通过**，覆盖操作/附件、Gist、MCP、工作流节点、容器模拟、历史及原生续跑；最后修复新答案边界后，提问、离线恢复和工作流调试另 **12 项通过**，与前一组有重叠，不累加为独立覆盖。两个新测试文件包含 25 个参数化场景；失败复现和调试重试不计新增覆盖。接口盘点另 2 项通过，未运行全量套件。
- API/OpenAPI rc.44 保持 149 操作/111 路径/300 模型；452 行 JSON 与模块化 YAML 等价，两份标准校验及全部 Schema 通过。Ruff、修改文件格式、Windows/Linux/macOS 三目标 474 源文件 mypy 通过；文档文件链接和 122 个需求 ID/顺序核对通过，Python 最大文件 1198 行。
- I26g3 已完成，下一阶段 I26g4 核查其他执行器回执及会话配置/权限/恢复组合。整体剩余估算 **9%–15%、4–7 开发人日**（环境齐备）；I25/I26/I27 仍未完成，真实容器/在线服务及其他操作系统验证不由静态检查或本地模拟替代。
- 提交标题：fix(core): validate MCP receipts and preserve interrupt recovery。

## 2026-09-11 · I26g2 权限接口与动态工具边界

- 用户要求本轮扩大实施批次，本阶段先完成权限 API、动态 MCP/工作流和审批编辑，提交后继续 MCP 结果核对。
- 先复现内置/用户覆盖 Plan 暴露 read_only_hint MCP 并进入审批；依据已确认 Plan 不使用 MCP 的边界，从内置声明、有效目录和实际执行准入修复，包括直接调用 MCP 工作流节点。只读声明不改变 Plan 权限。
- 先复现 Schema 允许的 false→0 编辑被 Python 相等判断拒绝；改用规范 JSON 比较。原生 MCP 完成新提案、再次批准，只派发整数 0，原 false 不执行。
- 先复现 HTTP 设置接口缺少 permissions。服务/项目 PATCH 现支持 automatic_level、max_level、allowed_tools 的部分更新与严格验证，项目读回保留 user/workspace 独立层，不能用项目 full/null 覆盖用户硬限制。收紧在派发前生效，不需要重启；原 Run 冻结上限保留。
- 原生审批等待期间分别撤销服务器、当前 Agent、服务工具列表及项目文件写入上限，已有批准均不能触发对应效果。现有上下文/工作流运行器、MCPAdapter 和 JSON Schema 验证器继续复用；已通过 docs-langchain/reference-langchain 核对原生工具及 HITL 模式，未引入 Deep Agents。
- 11 个相关模块共 **130 项通过、2 项跳过**；跳过是当前 Windows 缺少符号链接创建权限的既有两项用例。新增/扩展场景 14 项；修复前失败与修复后专项分开运行，不累加为独立覆盖。没有运行全量套件。
- OpenAPI rc.43 保持 149 操作/111 路径，新增 ToolPermissionSettings 后共 300 模型；452 行 JSON 与模块化 YAML 等价。Ruff、修改文件格式、三目标 473 文件 mypy 和规范校验通过。权限/审批/MCP 说明及任务清单已同步。
- 本阶段剩余发布估算 **10%–16%、4–7 开发人日**（环境齐备）。继续 I26g3，其他平台、真实容器/Provider/OAuth/Gist/搜索验收不计为已完成。
- 提交标题：fix(core): expose permission settings and enforce dynamic tool boundaries。

## 2026-09-11 · I26g1 需求证据与成功操作核对

- 建立全部 122 个稳定需求 ID 的[验收台账](acceptance-ledger.md)，关联实现、阶段说明、代表测试和剩余环境证据。保持原 ID/顺序及 V2/UI/Extension 预留边界；台账表示现有证据入口，不能解释为本批重跑或完成所有需求终验。修正操作、权限、审批和导出文档中已经过时的“尚未接入”说明。
- 先复现 Gist 缺失/不完整/错误 URL/错误可见性以及 Git 错误 HEAD 回执被 Operation resolutions 接受为 succeeded。此时后续 Job 无法消费结果、核对入口又不再接受修正，形成恢复死路。
- 将 ShareJobResult/GitJobResult 及冻结范围校验移到核对事务内，核对与执行器消费共用校验器。Gist 绑定预览可见性及 HTTPS Gist 回执；Git 绑定 operation_id、branch、已准备提交或冻结本地/远端 HEAD。错误返回 422，不修改 unknown、资源版本、核对记录、保留引用或幂等响应；修正后可以继续同一 Job。
- 核对本身不访问远端或执行动作。普通操作和 confirmed_not_executed/abort 保持原契约；历史异常成功记录不自动重写，其他执行器的结果边界继续验收。
- 最终一次定向回归覆盖 9 个模块，共 **67 项通过**，包含 10 项新增/扩展的回执场景。Gist 使用本地 HTTP 模拟；Git commit/push/pull 在真实本地仓库/裸远端完成效果后模拟丢失回执，修正核对并续跑，没有再次派发效果。一般操作、审批、Job 恢复、原生 Git 工具及接口盘点回归通过；未运行全量套件。
- OpenAPI rc.42 同步两处语义描述；149 操作/111 路径/299 模型不变。451 行单文件 JSON 与模块化 YAML 等价，两份规范及全部 Schema 校验通过。台账 122 个 ID/顺序、链接和既定范围核对通过；Ruff、修改文件格式、Windows/Linux/macOS 三目标 473 源文件 mypy 通过。
- I26g1 完成，I26g/I25/I26/I27 总项继续保留未完成，下一阶段为 I26g2 动态输入、实时权限和其他核对边界。整体剩余估算仍为 **12%–18%、4–8 开发人日**（环境齐备，不包含等待账号/容器/其他操作系统的时间）；新增证据索引不直接折算为完成率。
- 提交标题：fix(core): validate reconciliation receipts before committing success。

## 2026-09-11 · I26f SSE 参数流与快照恢复

- 通过 docs-langchain/reference-langchain 核对原生 v3 消息事件和 ToolCallChunk。先以三种协议的真实 SDK/StateGraph 复现部分参数没有持久内容块，再接入 tool_call.delta；沿用官方协议解析，累计快照转换为追加/显式替换，不新增 Agent 执行器或 Operation。
- 参数、消息版本、事件和幂等标记原子提交；身份晚到时发布完整前缀，重复片段不重复追加，冲突批次回滚。最终按工具 ID 保留 block_id，补齐漏消费的最终参数并标记 source=final；失败/取消保留原始部分文本。三协议、七项存储边界及并行主子归属验证已加入持续测试。
- 联合验收两个原生提问和一个文件审批：关闭重开、事件过期 410、双客户端答复、冻结问题分页、其他会话并行后，原任务从相同 Invocation/检查点继续，实际写入仅成功一次；输入和问题的最终状态从资源读回，全部实际事件按 ServerEvent 校验。
- 联合测试发现关闭会直接取消已离开图执行阶段的业务收尾，曾导致 SQLite 后续写锁失败；固定时序测试确认正在完成的事务被丢弃。调度器现在等待业务边界结束，晚到的主 Agent/工作流准备检查关闭标志后进入恢复状态，不启动模型或节点。三个关闭回归场景通过。
- API rc.41 增加参数事件的 message_id/block_id、arguments_reset/source 说明，149 操作/111 路径/299 模型不变。模块化 YAML 与 451 行 JSON 等价，两份 OpenAPI 及全部 299 个 Schema 通过校验；JSON 仅版本与修改模型两行变化。
- 最终一次定向回归覆盖 19 个测试模块，共 **133 项通过**，包含 14 项新增测试及本次扩展的并行委派检查。范围包括 SSE/快照、消息持久化、主/子 Agent、原生审批/问题、HTTP 工作流、关闭、检查点取消及接口盘点。开发阶段的单项重试和诊断重复不另计覆盖；没有运行全量套件。
- Ruff 检查、修改文件格式及 Windows/Linux/macOS 三目标的 471 源文件 mypy 通过，Python 最大文件 1198 行。全库格式检查发现未修改文件的既有格式差异，本批未整理无关文件；三平台类型检查不作为三平台实际运行证据。
- 已更新 I26f、文档索引和发布计划，I26g 继续核验 122 项稳定需求及复杂行为。当前估算剩余约 **12%–18%、4–8 开发人日**（环境齐备，不含等待账号/引擎/平台时间）；I25/I26/I27 总体验收仍未完成。
- 提交标题：fix(core): persist tool argument streams and settle shutdown boundaries。

## 2026-09-10 · I26e 字段边界与 HTTP 契约

- 核对 209 个同名模型的实际字段及共有字段基础 JSON 类型，新增持续契约检查。先复现 12 处可省略字段错误声明为 nullable，复用既有 Schema 适配修正；Catalog/Workflow 的缺省字段继续省略，Command/Compression/Debug/Git 的既有 null 拒绝规则不变。
- 先复现 OAuth 可写入显式 null、无时区时间及数字时间戳，修复为公共输入在加密或钥匙环操作前返回 422；原生 OAuth 内部的未知字段及现有密文格式保留。Skill 目录名可省略，显式 null 拒绝。错误仍不回显 secret 正文。
- 能力接口在执行器启用时实际报告五类已实现工作流节点；禁用时为空。405 错误保留 Allow，获准浏览器 Origin 可以读取文件名、分段范围与 Allow；所有运行时 OpenAPI 响应补充实际保证的 X-Request-ID，保留 FastAPI 原生 Schema 生成和缓存。
- OpenAPI rc.40 补全 GitJobResult.diagnostics 及 OAuth 时间说明；149 操作/111 路径/299 模型不变。模块化 YAML 与 451 行 JSON 一致，两份 OpenAPI 标准校验及全部模型 Schema 校验通过。
- 22 项字段/能力专项分批通过；凭据加密、原生 OAuth、Skill、命令、压缩、工作流调试、Git、服务及统一契约的 133 项相关回归通过。两组含重叠能力测试，不按总和计算独立覆盖。Ruff 与三平台 469 文件 mypy 通过；限定为本阶段受影响集合，未运行全量套件。
- 用户要求每阶段报告剩余发布进度，已写入交付计划。本阶段后工程估算剩余约 15%–20%、5–9 开发人日（环境齐备，不含等待时间）；不以测试数量或父任务复选框换算。I26f 为下一阶段，I25/I26/I27 整体发布验收继续保留未完成。
- 提交标题：fix(core): align API field boundaries and transport metadata。

## 2026-09-10 · I26d 接口调用契约对齐

- 对全部 149 个操作逐一比较路径/方法、operationId、参数及必填标记、请求正文必填/媒体类型、成功状态码及媒体类型，新增持续检查，防止设计接口静默忽略客户端参数。
- 先复现 MCP 工具列表忽略 session_id：现在根据会话持有的 ready/idle 连接筛选共享目录，未连接返回空、未知会话 404、空参数 422，不连接远端。分页身份包含筛选条件，断连后既有快照保持稳定，不把目录可见性当作执行授权。
- OpenAPI 补齐服务设置、工作区配置、断点集合及固定消息集合四个修改操作必需的 Idempotency-Key，人工参考同时补全。API rc.39，保持 149 操作/111 路径/299 模型；JSON 451 行与全部模块化 YAML 等价，两个标准验证和 299 个 Schema 校验通过。
- 12 项 MCP 新增/既有验证通过，统一契约测试通过；修正单文件规范生成时对示例局部引用和 discriminator 映射的处理后才发布文件，未留下生成脚本。调用契约对齐不替代所有模型的逐字段行为和真实外部服务验收。
- Ruff 和三平台 468 文件 mypy 通过；仅运行受影响的 MCP/契约集合，未重复全量测试。
- 提交标题：fix(core): align API invocation contracts and MCP session filtering。

## 2026-09-10 · I25h 离线数据库恢复与防重放

- 新增 `zeekagent database` 的 backup/validate/restore/status/activate/recover 六个命令，沿用 SQLite backup API、独立目录锁、应用迁移及官方 Saver/Store setup。恢复到原数据目录，先验证清单/摘要/完整性/外键，再暂存迁移；保留原数据库/WAL/SHM 救援副本。
- 文件替换日志先落盘；替换前后中断可以继续或恢复原始文件集合，包含原数据库已经损坏的情况。完成后用精确报告身份和摘要审核启用；正常启动在任何业务/框架写连接之前检查恢复保护，旧 SSE/分页缓存失效。
- 所有恢复的非终止 Run/Job 阻止自动派发，未知操作保留核对门槛，未执行审批重新待审并撤销 Grant。原生检查点和 Store 正文保留；已保存答案/continuation 不能自动恢复任务。先复现待核对 Run 无法补答的死锁，再仅为备份恢复的 Run 开放已有问题 answer，仍须显式 resume。
- 联合检查先复现旧 prepared 配置写入在服务启动时覆盖当前文件；恢复时把这些配置/资源写入设为 conflict 并释放占用，报告列出路径/摘要，不自动写回文件或暴露正文。需要的修改使用管理接口重新发起。
- 25 项新增专项分批通过（21 项文件/CLI/迁移/中断校验、4 项实际原生运行/队列/配置恢复）；38 项运行/审批/问题/升级回归通过，配置修复及其回归 29 项通过，其中包含上述 1 项新用例。Windows 文件刷新模式问题已在失败用例中复现并修复；测试注入的递归引用及同名模块冲突也已修正。
- Ruff、Windows/Linux/macOS 三种目标的 468 文件 mypy、两个实际 CLI 帮助入口通过，Python 最大文件 1198 行。按影响范围验证，未重复全量套件。API 字段不变，规范仍为 rc.38。
- I25h 已完成并更新恢复说明、任务清单、交付计划和文档索引；数据库外文件/远端效果须人工核对，实际其他系统、真实容器/Provider/Gist 及最终逐项验收继续在 I25–I27 承接。
- 提交标题：feat(core): add guarded offline database restoration。

## 2026-09-10 · 交付状态校正

- 保留需求矩阵的全部 122 个唯一 ID 和原始能力，移除“未授权开始实现/全部未实现”的过时状态说明，明确以实施清单及最新记录表示进度。
- 明确 I25h 属于实现缺口：离线备份恢复、事件 epoch 更新以及备份后外部效果/旧任务防重放处理尚待完成，不能只列为测试未完成。
- 文档修改未改变接口或代码；核对 122 个 ID 保持原顺序且唯一，未运行测试。
- 提交标题：docs(core): clarify remaining restore and delivery work。

## 2026-09-10 · I17k 来源与模型切换联合验收

- 主/子 Agent 联合请求验证记忆、Skill、作用域规则、消息来源和调用关系；父输入只含子摘要，源版本/摘要与产物对应，估算分项和 Provider 用量分别记录。
- 先复现历史图片换模型导致失败、固定工具组被丢弃；版本 32 对未固定旧图片使用可见省略说明，固定不兼容来源以 protected_context_incompatible 暂停。富工具图片采用同一投影规则，切回兼容模型恢复原图，历史和产物不变。
- 先复现文本摘要模型无法预览包含图片/工具组的历史；普通/大历史预览改用引用结构校验，真实模型绑定和权限不变，不执行历史工具。固定摘要来源展开保留兼容性保护。
- 12 项专项分批通过，29 项上下文/协议回归、26 项手动/大历史/摘要复用回归通过。图像预算测试用标准库生成有效 PNG，无新增图像依赖。Ruff 与三平台 462 文件 mypy 通过；未重复全量测试。
- I17 服务内实现及联合验收已完成；实际外部服务、整体契约和跨平台最终交付由 I25–I27 承接。API 字段未改变，规范仍为 rc.38。
- 提交标题：fix(core): preserve context provenance across model capability changes。

## 2026-09-10 · I18c 目录删除的规则来源

- 联合检查复现目录删除遗漏后代 AGENTS.md，且下一模型边界未记录目录删除路径。现在效果前有界发现整棵子树的目录规则，先呈现再重试；原生状态保存路径，异步线程负责发现，实际规则记录为不可变来源。
- 新测试确认删除前模型已看到父/深层规则，无关兄弟规则不注入；删除后仍可从历史 Context 的精确版本/摘要读回两份规则产物。13 项目录/指令回归通过。
- 进一步复现非法 Git 路径在后续来源整理中使整个 Run 失败；改为保留原有工具错误并跳过失效来源。失败用例、删除后来源审计和配置规则的 4 项补充验证通过。
- Ruff 与三平台 462 文件 mypy 通过。只运行受影响测试，未重复全量套件；完整上下文联合验收仍继续。
- 提交标题：fix(core): load descendant instructions before directory deletion。

## 2026-09-10 · I10k 工作区外受控文件修改

- 版本 31 为具有 full 上限的主 Agent 接入外部 write_file/edit_file/delete_file；无工作区也可调用。参数沿用摘要 CAS 和文本/二进制约定，审批前不读取原正文；保留项目原目录审核和服务数据资源入口。
- 复用原生工具/interrupt、权限交集、精确 Grant、FileWrites 执行器和 Operation。前后内容保存为 Operation 所属 Artifact，不虚构工作副本或目录快照；同目标跨会话串行，未知效果阻止其他会话覆盖，确认收据恢复不会覆盖后来的用户修改。
- 20 项专项分批通过：13 项效果/保护，5 项授权/编辑/恢复，新增跨会话竞争与默认 Build 工具注册；未知效果用例补充跨会话阻塞。敏感路径复用读取分类，修改后的凭据与收据另有 3 项复核通过。
- 相关文件/产物/网络回归首轮 71 通过、4 失败；复现无工作区默认 Build 暴露无权执行的写工具，导致小模型上下文溢出。限制为全部有效上限 full 才注册外部写工具，并新增可观察工具集合测试。原 4 项失败和其余默认运行队列回归共 17 项通过；另一个 1 秒运行上限测试在打开模型流之前便正常暂停，无法验证流关闭。测试改为 5 秒并显式等待模型流开启，随后按实际暂停/关闭状态验证，不改变生产运行上限。
- Ruff 与 Windows/Linux/macOS 三平台 462 文件 mypy 通过，所有 Python 文件不超过 1500 行。API 字段不变，规范仍为 rc.38；真实外部服务、容器和其他系统运行验收继续保留未完成。本批未重复此前全量测试。
- 提交标题：feat(core): journal authorized external file mutations。

## 2026-09-10 · I17j 大历史手动压缩

- 版本 30 在历史总量超过 16 MiB 时按元数据冻结、完整轮次投影和逐条摘要；持久预览只保存精确来源分组，二叉归并及用量累计不累积所有叶子摘要或用量对象。单个轮次仍受 16 MiB 原始/展开投影上限保护。
- 发布和应用用元数据指纹重验完整历史、Context 修订及固定版本；模型调用期间不持有数据库读取连接。图片为引用，引用产物不作为摘要文本展开，原始工具组兼容性仍由原生输入投影检查。
- 6 项新增验证分批通过，包含超过 16 MiB 的实际历史、服务重建后应用、修改/固定竞争和容量/近期边界。16 项手动/运行中/跨 Run 摘要回归通过；用量累计调整后 2 项已知/未知用量测试复核通过。
- Ruff、三平台 461 文件 mypy 通过；HTTP API 字段未改变，规范仍为 rc.38。未重复此前全量测试。外部写入、来源联合验收和真实环境交付验证继续保留未完成。
- 提交标题：feat(core): stream large manual compression previews from frozen sources。

## 2026-09-10 · I10j 工作副本子目录删除

- 版本 29 的 delete_directory 完整盘点子目录，显式纳入隐藏/忽略文件、二进制和空目录；保存前后快照后由深到浅删除。拒绝根目录、Git 管理数据、链接和特殊文件，沿用既有容量及超时上限。
- D47 的 workspace_full 直接执行；自动权限不足时逐次原生审批。准备摘要、审批恢复及执行前复核防止目录变化；部分效果进入 unknown/recovery_required，确认收据重放不会删除用户后来重建的内容。
- 7 项首批目录验证及 3 项原生审批验证通过；审批测试首次失败源于独立测试夹具未初始化用户身份，补齐与服务启动相同的初始化后通过。文件工具/审批/收据重放的 39 项回归通过；Ruff 与三平台 460 文件 mypy 通过。本批按影响范围验证，未重复此前全量测试。
- 提交标题：feat(core): delete working-copy directories with durable snapshots。

## 2026-09-10 · I10i 外部文件读取

- 版本 28 为四个读取工具接入工作副本相对路径和显式外部路径；无工作区也可使用受约束的读取工具。保持硬权限交集，批准前不读取正文，普通授权可精确复用，已知凭据/外部目录全文搜索逐次确认；工作副本 workspace_full 保持 D47。
- 原生参数编辑只读取新目标；根目录替换、撤销及不匹配的旧指纹阻止访问。search_files 支持 path 并继承副本上层忽略规则。权限意图和实际只读 Attempt 分开记录，不伪装成文件副作用。
- 复现畸形路径导致整个 Run 失败，改为受控工具错误。17 项新增及 36 项既有文件/审批回归分批通过，1 项权限相关跳过；执行前硬上限拒绝不先探测外部目标。无工作区不叠加不存在的项目自动级别。
- 编码读取、现有 Run 和自定义 Agent 另有 47 项定向回归通过；Ruff 与三平台 460 文件 mypy 通过。本批未重复此前已执行的全量测试。
- 提交标题：feat(core): authorize scoped external file reads。

## 2026-09-10 · I25g 后台检查点保留

- 每执行线按目标保留，活动/待核对 Run 及未知 Operation 阻止清理；已结束执行保护所有确认点、命名空间最新点、原生父依赖和重放预览。未使用的过期预览释放保护，已接受重放继续保留。
- 官方 API 无单检查点删除，使用锁定版本/结构验证的最小 SQLite 数据适配器，事务中成对删除 checkpoint 与 writes；未知格式、Delta 状态及缺失依赖拒绝清理。预览最终保存检查存在性，捕获竞争返回 410。
- 读取只覆盖超目标执行线，缓存稳定检查签名，原生 alist 提取身份/依赖；GET checkpoints 显示保留原因。OpenAPI rc.38 描述 protected_by 保留标记，数量仍为 149 操作/111 路径/299 模型。
- 12 项专项及 21 项原有恢复/重放回归分批通过。真实容器、在线服务与其他操作系统验收仍未完成，任务清单不据此整体勾选。
- 提交标题：feat(core): retain checkpoints with recovery dependency protection。

## 2026-09-10 · I17i / I25f 大历史装配与存储收尾

- 版本 27 为原始历史装配溢出增加分段摘要：冻结消息版本、逐条读取、有界二叉合并、完整来源产物与最终重新校验；近期窗口可在容量不足时降级，当前轮次和固定前缀保留。每次实际模型调用改读来源元数据，固定来源才按预算恢复正文。
- 复现并修复原生 Saver 取消提交留下写锁；使用官方事务实现并等待其收尾，失败回滚。默认业务连接池在历史投影/图中断混合场景复现锁失败，改为 NullPool 操作后关闭后通过；原生连接保持独立专用。
- 复现原始字节溢出误标失败，改为 context_projection_limit 暂停，字节与 token 限额分别报告。关闭自动摘要、新固定来源和摘要期间改变固定集合均保留原文；预装配不会通过递归重试不断调用模型。
- 分批验证：40 项存储/恢复联合回归，30 项上下文验证，4 项检查点事务验证，5 项预装配边界，18 项摘要/固定/运行中压缩回归，16 项真实进程退出/工作流/恢复回归；重复覆盖不作独立用例累加。Ruff 与 Windows/Linux/macOS 三平台 457 文件 mypy 通过。全量测试此前已执行，本批采用相关模块验证。
- 提交标题：feat(core): preflight large histories and settle checkpoint transactions。

## 2026-09-10 · I17h 自动摘要图片引用

- 复现历史图片 base64 被序列化成文本摘要输入的问题；版本 26 使用原消息版本/摘要及图片产物引用替代编码，工具产物重复载荷不再进入引用文本。摘要提示明确不推断未提供的画面。
- 原始消息和图片产物保持完整；真实模型请求验证摘要不含编码且含图片 ID，固定原消息仍经产物加载器展开，跨 Run 摘要复用保留来源。
- 23 项摘要/固定/手动压缩相关测试通过，Ruff 与 454 文件 mypy 通过。未重复此前全量测试；超大历史装配与完整来源图继续实施。
- 提交标题：fix(core): summarize historical images through source references。

## 2026-09-10 · I17g 运行中手动压缩

- 兼容的活动普通对话返回 next_model_call，在模型边界核对原始来源版本和完整前缀；只替换已有输入，不注入不存在的历史。已派发请求与原始消息保持不变，暂停仍需显式恢复。
- 新固定来源优先恢复原文；摘要产物读取/校验失败保留原文并记录可见诊断。根工作流、重放、子 Agent 和版本 25 之前的运行保持 next_turn。
- 19 项压缩、固定来源、跨 Run 复用及原生状态更新回归通过；Ruff、453 文件 mypy 和两份 OpenAPI 校验通过。未重复此前已运行的全量测试；真实环境验收仍未完成。
- 提交标题：feat(core): apply manual compression at live model boundaries。

## 2026-09-10 · I16h 索引重建与 API 契约核对

- API 路径/操作标识核对确认既有 146 项均有实现；结构检查发现设计中的 index_rebuild Job 尚未接入。增加重建、列表、取消三个接口，复用通用 Job 读取/恢复，支持用户与项目范围、冻结 embedding Provider、首次派发冻结来源版本、持久进度和已提交向量复用。Provider 依赖保护、删除竞争、排队取消和活动 worker 停止均已验证。
- 复现当前原生 SQLite Store 部分写入后只留下元数据，恢复错误判定已完成的问题。语义写入增加应用私有意图，正常完成才清除；未结算缓存不得复用，维护通过原生 adelete 清理。旧格式缓存隔离，权威事实保留；中断用量不当成零。
- 18 项新增 API、生命周期和恢复验证分批通过。既有服务、Provider、Job、记忆和语义回归首轮 99 通过/1 失败：后台初次维护与分页测试造数竞争，导致清理计数不稳定。该分页场景改用独立原生 Store，保留完整分页/数据保护断言后通过；未重复整个回归集合。
- API/OpenAPI 为 rc.36，149 操作/111 路径/299 模型；补充 Capabilities.implemented_operations 与 CatalogItem.diagnostics 的文档。Ruff、三平台 mypy（452 文件）、OpenAPI 标准和模型 Schema 验证通过。完整套件本轮此前已执行一次，本批仅运行受影响集合。I16 功能分支完成，真实 Provider 与全服务验收继续由 I25–I27 承接。提交标题：`feat(core): add resumable scoped memory index rebuild jobs`。

## 2026-09-10 · I11e 容器受控网络出口

- 工具版本 24 的隔离 Shell 和 stdio MCP 可声明精确目标。Shell 在命令创建前审核域名/端口/私网范围，普通目标可记住 Grant，实际连接和转发继续复核授权。MCP 将目标纳入持久启动审核，配置变化后重新连接；普通宿主执行拒绝无法兑现的网络隔离声明。
- 容器保持 network=none，root 监督器等待私有代理就绪后启动非 root 命令；Docker exec 双向流承载有界控制帧，核心服务使用现有 HTTPCore 目标地址检查和固定连接。没有宿主端口映射或 Docker socket 挂载，禁用 SDK 自动继承宿主代理配置。连接数、双向传输总量和空闲超时可配置。
- 真实回环测试覆盖 HTTP、CONNECT 二进制传输、未声明端口、私网限制、撤销、传输限额及原生 MCP → 代理 → HTTP 的调用链。原生 Shell 审批测试验证拒绝无执行、私网逐次审核、普通 Grant 跨运行复用及宿主声明拒绝。先复现容器正常结束导致代理 EOF 被误判为命令失败，再按真实容器状态修复；运行中丢失代理仍失败关闭。
- 22 项新增验证和 56 项既有 MCP、Shell、编辑审批、工作流及容器回归分批通过；共用流重构的 16 项验证包含在后续回归中，不重复计数。4 项真实容器测试因未配置实际引擎/镜像而跳过，不把模拟 Docker 与本机回环协议称为真实隔离验收。
- Ruff、三平台 mypy（448 文件）、YAML/JSON OpenAPI 校验通过。规范为 rc.35、146 操作/109 路径/297 模型。完整套件本轮此前已执行一次，本批仅运行受影响集合。提交标题：`feat(core): add reviewed container network egress`。
- 已再次实际运行 sandbox status，本机容器前置条件仍不可用；真实容器测试保留跳过，未安装系统引擎或自动拉取镜像。

## 2026-09-10 · I16g 陈旧语义投影维护

- 服务维护周期使用原生 Store API 清理删除/更新/替代事实的旧索引及过时 Provider 配置 namespace，保留权威事实、有效索引和来源。无需搜索请求触发，也不产生 embedding 用量；故障后下一维护周期重试。
- 复现独立 Store 连接缺少外键级联：删除索引键后，在不生成新向量的情况下重新创建键，旧向量再次进入搜索。为事实 Store 与索引 Store 独立连接启用外键约束，复现测试通过。
- 7 项专项测试覆盖原生向量删除、实际后台周期、超过一页的 namespace 删除及异常父 namespace 不影响有效子索引；57 项既有记忆、语义、替代和服务回归通过。Ruff/mypy 通过；本批仅运行受影响集合，未重复本轮完整套件。显式后台重建任务和最终验收仍未完成。提交标题：`feat(core): prune stale semantic projections in background maintenance`。

## 2026-09-10 · I16f 自动记忆替代

- 原生结构化提取增加有证据的 supersedes：按本段用户文字召回并冻结有限候选，旧任务保留原分段规则。模型不能指定未提供、其他范围或比证据更新的目标；发布前再次读取权威 Store。
- 旧事实保留并标记 superseded，新事实保存指向旧事实的关系；共用一条持久写入日志，两个 Store 结果及业务版本完成后再发布。写入中断、重复执行、用户编辑/删除和等价新事实冲突均有明确行为。
- 初次测试发现候选使用逐词 AND 搜索无法召回自然句中的旧事实，改为复用有界 OR 相关检索并明确禁用 embedding。另修正测试误把未定义的列表 status 查询当成过滤能力；通过实际状态和检索结果验证。
- 8 项新增替代/竞争/恢复用例及 40 项既有记忆、自动提取、相关检索、语义索引与重启回归分批通过。Ruff/mypy 通过；完整套件本轮已经执行一次，本批只运行受影响集合。后台索引管理和最终验收仍未完成。提交标题：`feat(core): replace outdated memory facts with durable source checks`。

## 2026-09-10 · I25e MCP 历史控制交叉验收

- 接着复现固定消息和检查点重放预览同样遗漏完整 MCP 结果加载器的问题，两个 HTTP 入口均返回 503。补齐已有不可变产物加载器，不用工具预览文本替代原始结构化结果。
- 两项复现测试及五项既有固定/重放回归通过；Ruff 与 mypy 通过。本批仅修复这两个读取入口，未重复完整套件。提交标题：`fix(core): restore MCP results in context pins and replay previews`。

## 2026-09-10 · I19l 隔离 stdio MCP 与文件边界

- 使用原生 MCP ClientSession/MCPAdapter，经 Docker attach 的有界双向通道启动持久服务器。绑定不可变镜像、会话副本/独立空目录及显式环境引用；启动审批、实时权限复核、默认只读/显式可写挂载与连接关闭已接入。API/OpenAPI rc.34 同步 workspace_access。
- 先复现中途关闭的半帧读取、部分发送及取消创建资源泄漏窗口，随后验证清理等待线程结束并移除已创建容器。调用、撤销、超量返回和未来会话模式不追溯改变当前 Run 的行为通过定向验证。
- 完整 Agent 调用中发现测试模型上下文容量不足导致暂停，修正测试模型后通过。进一步复现含 MCP 结果的分叉预览缺少完整结果加载器，以及持久可写连接存活时错误发布精确文件边界；均已修复。服务文件锁只串行受控调用，不能把外部进程的空闲状态当成停止写入。
- 新增 17 项协议/清理/权限/HTTP/Agent 测试分批通过；既有 MCP、Shell、工作流的 64 项回归及分叉/验证阶段的 20 项回归通过。3 项真实容器测试因未配置实际引擎/镜像而跳过，其中新增双向流、只读挂载及显式环境验证。模拟 Docker 引擎使用真实原生 MCP 子进程，不代表操作系统隔离验收。
- Ruff、三平台 mypy（440 文件）、YAML/JSON OpenAPI 校验通过。完整套件本轮已执行一次，后续仅运行受影响集合，未重复全套。容器受控网络出口、其他 V1 剩余功能和 I25–I27 最终验收仍继续。提交标题：`feat(core): run session MCP servers in isolated containers`。

## 2026-09-09 · I14c 工作流检查点目录及历史重放

- 先复现工作流根检查点被标记为不兼容；目录现识别已支持的编译版本。工作流预览不要求聊天模型，新 Run 保留工作流版本/执行线与来源，继续复用文件摘要和显式预览审批。
- 使用原生 Saver 分支保留调度前沿，重新绑定业务 Run 所有权，不克隆已缓存的任务写入/答案；后续节点重新决策，已完成前缀不重跑，也不生成虚假的本次完成事件。
- 已复现从原生 fork 再次 Command(update) 可能直接复用旧结果的边界，核对官方 docs-langchain/reference-langchain 及锁定源码后，改为独立检查点分支。重复重放及普通对话回归通过。
- 按检查点时间冻结历史引导版本，排除后来的引导，并继承前次重放的冻结引导。原生模型实际输入核对通过，修复 Context 未携带源检查点的审计遗漏。
- 工作流重放/引导专项 3 项、普通对话重复重放 1 项、既有检查点/重放/所有权/工作流运行与调试 29 项通过，共 33 项；Ruff、三平台 mypy（438 文件）通过。完整套件本轮已运行一次，本批不重复，只验证受影响范围。
- 提交标题：`feat(core): replay workflow checkpoints on independent native branches`。继续 MCP 隔离、工作区外文件、活动运行压缩及最终交付验收。

## 2026-09-09 · I22i 工作流不可变 Skill 与资源

- 工作流版本现在固定节点及其子 Agent 的 Skill 定义、版本和资源内容。捕获复用包读取器并核对前后完整内容，单包与组合限制均生效；资源文件单独变化也改变编译摘要。保留旧版本/旧产物，并登记 Skill 和 Plugin 组件删除引用。
- 节点配置与内部委派使用冻结资源，读取不依赖已修改的源文件；实时 Skill 禁用及 Agent 允许范围仍生效。普通与冻结文件共用 UTF-8/Base64 字节投影，避免产生两套分页语义。旧依赖没有此字段时维持原有版本身份。
- 原生工作流模型专项 2 项通过；版本/依赖/工厂/文件读取回归 61 项通过、1 项宿主权限跳过；组合限额、Skill API、工作流 Agent/工具/委派回归 20 项通过。组合大小调整后单独重跑限额用例通过。Ruff、三平台 mypy（436 文件）通过；完整套件已在本轮执行过一次，本批仅运行受影响集合。
- I22–I24 的已确认功能分支完成，任务清单已勾选；全服务其他模块和 I25–I27 的最终验收仍未完成。提交标题：`feat(core): freeze workflow skill definitions and resource contents`。

## 2026-09-09 · I10h Agent Git 写工具

- 版本 23 接入 git_commit/git_push/git_pull。工具固定当前会话 worktree，复用 Git Job 的准备、效果执行、成功收据与 index 同步方法；控制面仍分别归属 Run 和 Job。Plan、旧版本、只读或局部文件写范围不增加能力。
- 本机真实 Git 验证提交只更新副本，审批拒绝/实时权限撤销不写入。远端读取先审批，随后冻结远端 HEAD 再审批具体写入；支持 bare remote 推送/快进、地址变更拒绝及远端不可用，未访问前不登记虚假成功。
- 先复现提交已生效但结果写入失败使 Run 错误完成，再修复为隔离 Operation 并进入 recovery_required。另验证已知成功提交的 index 同步失败后恢复，只补 index，HEAD 不重复变化。
- 12 项新增工具/恢复/权限范围测试分批通过；既有 Git Job 与只读 Git 的 15 项回归、Agent 目录及工作流绑定的 35 项回归通过。初次测试 fixture 未初始化本机用户身份，补齐与服务启动一致的初始化后通过。Ruff 与三平台 mypy（433 文件）通过。完整套件已在本轮执行一次，后续仅运行受影响测试，未重复全套。
- 本机 bare remote 验证不代表外部认证或其他平台已验收；原有工作区审核不会自动触发 commit/push。提交标题：`feat(core): add reviewed native Git mutation tools`。

## 2026-09-09 · I24g 对话工作流工具与共享 Agent 容量

- 版本 22 冻结可用工作流目录、确切版本/摘要与输入 Schema，复用原生每次调用子图和主 Run 检查点；不创建额外后台 Run。输出来自实际执行，保存完整产物与公开子运行消息，主模型接收摘要及引用。
- 修复嵌套原生事件命名空间过滤，支持并行调用各自的输入、问题与事件。恢复时收到引导先应用安全边界，不丢失原生中断的已答值；已完成工具结果后恢复普通递增代次行为。实时禁用、未公布版本及编译身份变化会阻止执行。
- 工作流节点和普通/内部子 Agent 共享容量，父 Agent 等待委派时释放名额，结束后重新取得；取消不泄漏。保留所有祖先权限和独立模型上下文。
- `workflow-tool-final.log` 22 项专项通过；`workflow-guidance-shared-regression.log` 30 项后续引导/委派/记忆/命令/网络回归通过。之前主执行链 `workflow-tool-main-regression.log` 55 项通过。新增完成后引导测试首次误计 execute/complete 两阶段事件，明确断言 complete 后通过。Ruff、三平台 mypy（432 文件）及源码 1500 行上限检查通过。
- 设计 OpenAPI rc.33 澄清工作流工具期间的引导语义，数量不变；模块化 YAML 与分发 JSON 均通过标准验证。
- 本轮跨模块完整套件已执行一次：1510 通过、6 跳过、3 失败。三个强制退出用例的父进程载入版本 20，而测试启动的新进程在持续开发期间读到版本 22，旧父进程无法反序列化新版配置；在统一源码的新进程重跑该文件后 3 项全部通过。后续仅运行受影响集合，未将上述结果描述为最终源码全套验收，也未重复完整套件。
- 提交标题：`feat(core): run frozen workflows inside native agent tool calls`。完整 V1 尚未完成，继续其余执行分支与交付验收。

## 2026-09-09 · I19k 获批目录的按需会话连接

- 版本 21 的首次工具使用/已断开连接重建，复用现有会话连接 Job 与启动审批；等待期间返回明确工具错误，包含连接 ID、Job ID 和读取地址，不提前执行工具，也不假报成功。初次目录发现仍需显式连接/批准，未获批工具不向模型注册。
- 同一会话待处理连接由现有服务合并；用户批准启动并完成连接后可再次调用，工具操作本身仍单独审批。协议请求已开始后不自动重连或重发，未知启动结果继续要求核对。
- 非法参数不生成连接任务。先复现冻结服务器目标在首个模型调用后改变仍创建新目标任务的问题，再补充运行前和连接接受事务两层目标核对，并验证两者之间的竞争窗口。
- 37 项定向测试通过，包括首次使用/重建、启动后重试和独立工具审批、参数拒绝、目标变更与竞争，以及 MCP/工作流原有回归；Ruff、三平台 mypy（429 文件）通过。完整回归仍在运行，未重复执行。

## 2026-09-09 · I22h 子图总展开规模保护

- 先复现重复子图在未核对总展开规模时已经进入原生编译的问题。依赖目录去重不能代表实际展开数量，连续双引用会快速放大图规模。
- 在创建原生图之前，按已验证的版本 DAG 记忆化计算子图成本，同一子图的每个引用均累计，超过配置 max_items 即拒绝；计算本身不展开完整图，也不改变合法工作流编译摘要。
- 16 项规模/工厂/版本定向验证与 mypy 通过。最初的无保护大型复现过于耗时，终止该定向进程并改为验证编译准入边界；完整回归进程未停止、未重复运行。

## 2026-09-09 · I27c 固定 ripgrep 跨平台分发

- 获取并验证官方 ripgrep 15.2.0 的 Windows x64、macOS x64/arm64、Linux x64 资产，记录归档和二进制摘要，包含原始许可及 PCRE2 10.45 许可。
- PEP 517 后端委托 setuptools 并仅修正四个原生资产的 wheel 可执行位，保留文件内容和 RECORD；缺少目标资产时拒绝发布。将 setuptools 加入开发测试依赖，锁共 143 包，生产依赖保持不变。
- 30 项构建/搜索定向验证通过；离线构建约 8.1 MB wheel 和源码归档，安装后 Windows 原生搜索通过，四平台摘要/字节数/许可及 wheel 权限检查通过。完整跨模块回归仍在运行，不重复发起完整套件；Linux/macOS 实际运行及整体 V1 交付仍待完成。

## 2026-09-09 · I19j MCP 工具目录变更通知

- 复用原生 FastMCP MessageHandler 处理旧协议通知；协商为 2026-07-28 且服务器声明工具目录通知时，使用 MCP SDK subscriptions/listen。测试发现新协议不投递旧式直接通知，已改为显式订阅并验证原生服务器。
- 连接所有者合并通知并刷新有界目录；新摘要先持久化再替换内存工具，旧批准失效。正在执行的调用继续保留结果，已经排队但绑定旧摘要的调用拒绝派发，包括队列满时；订阅或保存失败关闭连接并发布诊断。
- 47 项定向验证通过：新/旧原生通知、同目录不重复发布、队列竞争、保存失败、HTTP 目录读回与旧批准拒绝，及 MCP 连接/主 Agent/工作流回归。Ruff 与三平台 mypy（429 文件）通过；未运行完整套件。懒连接、隔离执行及整体交付验收继续实施。

## 2026-09-09 · I21c 开发者扩展注册预留

- 按蓝图 V1 范围提供工具、Agent 模式、命令和工作流节点的声明注册接口，独立命名空间、原子重复检查与数据隔离；entry_points 仅发现元数据，不导入第三方模块。
- 编写入口组、注册协议、完整名称及执行边界文档并加入索引；没有将声明登记接入模型工具或扩大 V1 节点类型。I21 实现清单关闭，跨模块验收仍由 I26 承接。
- `extensions-tests.log` 4 项通过，Ruff/mypy（428 文件）通过。该批次仅增加独立接口，未运行完整套件。

## 2026-09-09 · I23e 工作流 Agent 内部委派

- 编译时冻结可委派子 Agent、显式模型/备用模型及资源引用；继承模型留待 Run 解析。子资源变更参与编译摘要，保留版本阻止删除依赖。空的新增字段不改变旧版本身份。
- 节点复用 Delegation 原生子图，保留独立输入、调用记录、摘要和公开事件，子 Agent 不再次委派。节点并行与子委派分别共享有界容量，避免父节点占用子容量造成死锁；所有实际模型请求继续受服务总并发控制。
- 冻结权限保留祖先上限，派发时核对祖先启用状态和实时权限收缩。已复现继承模型无工具能力仍成功入队的问题，现对主模型及备用模型提前拒绝，并在节点派发复核。
- 55 项定向验证通过：内部委派、原有并行/审批/取消委派、工作流引导/版本/依赖、显式子模型与备用模型、模型能力入队验证。Ruff 与 Windows/Linux/macOS mypy（427 文件）通过；未运行完整套件。继续 run_workflow、MCP 隔离及整体交付验收。

## 2026-09-09 · I24f 工作流安全边界引导

- 先复现模型调用中收到引导仍返回旧结果的问题。版本 20 使用 LangChain 原生 before_model/after_model 与 hook_config 跳回模型，保留已完成节点、检查点、待答问题和 Run 代次；普通 Agent 原有代次切换不变。
- 引导由已应用 RunInput 关联的真实历史消息投影，支持现有文本/图片转换和 Context 来源审计。未派发工具建议经过来源检查；新指令到达时撤回过时原生模型建议或返回明确工具错误，原始历史保留。Shell/网络实际派发边界也复核。
- 39 项定向验证通过：工作流 Agent/HTTP 恢复、旧结果和工具建议替换、派发时引导、普通 Agent 引导，以及审批编辑/Shell/网络回归。Ruff、Windows/Linux/macOS mypy（427 文件）通过；本批未运行完整套件。
- API/OpenAPI rc.32 明确工作流引导的稳定代次和类型化 State 边界，数量保持 146/109。内部委派、run_workflow、MCP 隔离和整体交付验收继续实施。

## 2026-09-09 · I08g 原生工具审批参数编辑

- I26c 提交 `bbbe0bd`。通过 docs-langchain/reference-langchain 核验 interrupt 的任务内恢复顺序；沿用原生 checkpoint 与 Command 恢复，业务层只衔接参数 Schema、CAS 和新操作身份。
- 文件写入、Shell 和 Agent MCP 可返回 edit 能力；旧审批变为 superseded，按持久编辑链消费恢复值，为新参数重新准备/判断权限，仍需审批时生成新请求版本。公开字段提供完整参数、Schema 及 edited_from_approval_id，模型和持久 MCP 产物保留实际编辑说明。
- 6 项文件编辑/非法参数/服务重启/并行工具测试通过，真实 Shell 与 MCP 编辑各一项通过；51 项相关审批、操作台账、工具和可移植包回归通过。旧 Run 的工具版本不增加能力，新 Run 使用版本 19。
- OpenAPI rc.31 同步可选字段与异步新审批语义，工作区包 Schema 同步 Operation 的来源字段；端点数量保持 146/109。其余运行能力与最终验收继续实施，本批未运行完整套件。
- 提交标题：`feat(core): resume edited tool approvals with fresh effect identities`。

## 2026-09-09 · I26c 可恢复工作区导入与历史重建

- I26b 提交 `d73d3c8`。接通 importWorkspace，冻结本地/Git/Artifact 来源、目标名称及配置摘要；声明保持未启用，重名支持拒绝或重命名，配置值冲突不覆盖。完整源 ZIP 作为保留审计产物。
- 导出补齐轮次、Run 和消息上下文链接。导入重建会话/轮次/运行/子运行/尝试/消息/附件 ID，保留父级和 pin，源未完成状态封存，原生 checkpoint 不迁移；公开 Operation 留在源包。Store 使用原有写日志，历史发布与 Job 完成同事务，模拟发布中断后恢复不重复创建。
- 64 项迁移、Agent/Skill/工作流、记忆及历史回归通过。补充五类节点导入测试复现 Pydantic 对可省略字段的赋值校验问题，改为重建并校验完整声明后通过；执行模式保留调整的历史测试单独通过。Ruff、三平台 mypy（424 源文件）通过；未运行全量套件。
- 运行时实测 146 操作/109 路径，与设计端点数量一致。OpenAPI rc.30 同步迁移语义，另提供经过 Draft 2020-12 验证的工作区包 JSON Schema。完整 V1 的剩余运行分支、跨模块恢复和外部环境验收继续实施。
- 提交标题：`feat(core): import portable workspace data with resumable history publication`。

## 2026-09-09 · I26b 可移植工作区导出

- I10g 提交 `903c3fc`。接入 exportWorkspace Job，冻结六类选择内容和全部选中附件；源文件、摘要与执行位登记为保留产物。提供 `zeek.workspace/1` 格式，工作流和 Skill 保留完整声明与资源。
- 扩展生成产物支持无会话的 Job，继续校验 Job 归属；工作区 Job 的 artifact_ids 回填实际下载产物。配置移除 Provider 凭据引用和旧资源身份，不打包活跃权限或原生 checkpoint。
- 4 项导出链路和 5 项工作流/包一致性校验通过；42 项会话导出、附件和 Job 回归通过。Windows mypy（419 源文件）与 Ruff 通过；未运行完整套件。工作区导入与其他剩余运行能力继续实施。
- 提交标题：`feat(core): export frozen portable workspace bundles`。

## 2026-09-09 · I10g 显式 Git 写入后台任务

- I20b 提交 `9456089`。接通 commit/push/pull Job，冻结仓库身份、HEAD、暂存内容和远端对象；工作副本提交保留排除内容，原目录只提交暂存内容。主分支强推使用逐次审批和精确 lease，pull 只允许干净目录快进。
- 引入工作区/工作副本预留、原生 Git 管理目录锁、Operation 台账与核对后恢复。先复现并修复副本提交后 index 未刷新、空仓库生成空提交；准备 index 登记保留产物，未知推送核对成功后不再次发送。
- 9 项真实 Git 生命周期测试通过；25 项 changeset/副本/Job 审批回归通过，新增核对成功恢复测试修正必填说明字段后单独通过。Ruff、Windows/Linux/macOS mypy（415 源文件）通过；按相关集合验证，未运行全量套件。
- OpenAPI rc.29 修正 Git 接口误用业务 If-Match 的旧描述，以 expected_head 作 Git 并发前置条件。规范仍为 146 操作/109 路径/296 模型；Agent Git 写工具及工作区迁移继续实施。
- 提交标题：`feat(core): execute explicit Git jobs with durable review and recovery`。

## 2026-09-09 · I20b 安装、Plugin 管理与运行接入

- I20a 提交 `5428789`。接入八项 REST 操作及 installation Job，原包归档登记为保留产物，计划绑定源/作用域/目标/依赖。显式 execute 确认 digest 后才准备文件和独立环境，组件与 Job 完成共同提交。
- Plugin 保留原始标准名称，使用完整作用域命名空间。总开关不覆盖组件偏好；工作流模板可读回、编译精确内容并启用，包内引用解析到本包对象；移除保留历史，重装使用新身份。
- 先复现再修复：Windows 文件身份缓存、移动后发布失败造成 Skill 提前可见、链接祖先检查之前创建目录、MCP 组件移除后清理仍读取已删除服务器。已分别验证来源捕获、隐藏待发布目录、身份恢复及连接/OAuth 收束。
- 75 项安装/资源/设置/升级回归与 31 项 MCP/OAuth/Skill 回归通过；另验证真实 wheel 下载/哈希锁/独立环境、错误哈希不激活、失败计划替换和旧 Job 不覆盖、新身份重装。Ruff、三平台 mypy 检查 409 个源文件通过，源文件均不超过 1500 行。未运行全量套件。
- OpenAPI rc.28 为 146 操作/109 路径/296 模型，运行时 143 操作/106 路径；增加安装额度、归档引用、Job 引用和工作流模板读回字段。剩余 REST 为工作区导入/导出与 Git 写操作；其他运行能力及最终验收继续实施。
- 提交标题：`feat(core): install reviewed packages and manage plugin resources`。

## 2026-09-09 · I20a 包来源采集与严格校验

- I21b 提交 `fdd2150`。新增本地目录、ZIP、上传产物与指定 Git 提交来源，Git 使用现有受控原生进程执行器，不 checkout、不执行包内代码；限制输出、临时存储、条目和总时间，取消时收束子进程。
- 严格校验插件 manifest、Skill frontmatter、MCP 显式传输/执行模式和完整 V1 工作流；拒绝包外引用、链接/特殊文件、跨平台重名、未知字段、缺失组件和 V2 code 节点。执行位参与包摘要，不能通过解包恢复 setuid 等权限位。
- 本机测试发现 Windows DirEntry.stat 的设备/inode 均为零，不能用于文件身份核对；改用 Path.stat 后真实目录采集通过。工作流解析会填充合法默认值，测试以规范化结构等价判断，并核对原始包字节未改变。
- 验证：包/组件集合 30 通过、1 项默认值断言修正后通过；真实本地/产物/Git 来源 2 项通过。Ruff、mypy 检查 397 个源文件通过；仅运行相关集合，未运行全量测试。
- 安装计划、独立依赖环境、原子激活、目录接入与 API 尚在实施。本批没有安装任何第三方依赖或启动包内服务器。
- 提交标题：`feat(core): validate and capture declarative plugin package sources`。

## 2026-09-09 · I21b 内置命令与补全

- I17f 提交 `1a88c46`。12 个内置命令复用现有业务服务，补全覆盖 Agent、Model、Skill、MCP 与命令；目录只读取本地资源，支持查询和冻结分页，完整模型名可直接解析。
- 命令请求先登记稳定子动作标识，分叉时同时冻结所选消息版本。会话修改增加同事务幂等结果，覆盖“动作成功、命令响应存储失败”间隙；同键不同输入在间隙期间也拒绝。
- 验证：17 项命令与目录测试、56 项参数/引用/会话/配置/上下文回归通过；Ruff、Windows/Linux mypy 检查 393 个源文件通过。未运行全量套件。
- OpenAPI rc.27 补充命令的 CAS 412 响应及手动压缩 usage/effective_at，模块化规范与分发 JSON 校验等价；设计 146 操作/109 路径/295 模型，运行时实测 135 操作/100 路径。剩余 11 项 REST 操作集中在 Plugin/安装计划、工作区迁移与 Git。
- 提交标题：`feat(core): implement built-in commands and scoped completion catalogs`。

## 2026-09-09 · I17f 手动压缩预览与应用

- I17e 提交 `a4a3e80`。接入 compressContext 的原生摘要预览、持久产物与来源冻结；应用重新核对修订、固定集合、历史摘要、作用域、有效期和字节完整性。0032 迁移保存完整预览和唯一应用结果。
- 明确未来投影语义：不写入虚假观测记录，不删除消息；随后接受的 Run 冻结手动选择，自动摘要关闭时仍生效。手动摘要优先于自动缓存，不受自动缓存条数限制影响。
- 验证：3 项固定/新增轮次/clear 变化保护及 26 项接口/读回/过期/幂等/实际下一调用/配置/升级回归通过。首轮测试配置使用不足以容纳摘要开销的小模型，调整专用测试容量；Provider 模拟响应无用量，验证 null/unavailable，而非假设正数。
- 本批仍只运行受影响集合；超大历史、运行中压缩及其余清单继续实施。
- 提交标题：`feat(core): expose persistent manual context compression previews`。

## 2026-09-09 · I17e 跨运行摘要复用

- 增加 0031 摘要索引迁移，复用原生摘要消息及精确来源，不修改原始历史。下一 Run 在读取大段正文前验证摘要，实际上下文继续记录原消息来源。
- 缓存仅替换有效历史的连续前缀；源版本、摘要、会话/epoch、固定状态与产物完整性均参与校验。子 Agent 摘要不登记到主上下文缓存，历史 replay 继续使用原冻结投影。
- 摘要自身计入字节限制。手动压缩、超大历史装配优化与旧图片处理继续实施。
- 验证：9 项原生摘要及跨轮次调用回归、20 项来源/固定/损坏/顺序/大小及上下文测试通过；mypy 检查 383 个源文件通过。只运行相关集合，未运行全量测试。
- 提交标题：`feat(core): reuse verified native summaries across conversation runs`。

## 2026-09-09 · I22g 工作流版本发布与校验 API

- I23d 提交：`cddca44`。接入 create/get/listWorkflowVersion 与 validateWorkflow；校验使用实际业务工厂，编译不派发模型或工具。创建 Workflow 时可直接编译启用，原有默认禁用草案路径保留。
- 来源替换、当前版本指针、编译快照、依赖引用及幂等结果通过同一配置写入日志协调；版本请求绑定父资源 ETag，重试返回原响应，相同编译复用不可变版本。保留旧版本，固定子图通过来源/版本提示/摘要精确选择。
- 保留版本引用接入 Agent/Provider/MCP/Workflow 删除保护，即使当前草案不再引用，历史可执行版本的依赖仍受保护。显示元数据在写入前校验，不能留下无法恢复的准备记录。
- 显式模型的备用模型按能力检查并冻结、记录依赖；继承模型保留主运行的备用模型。内部 delegate_task 的子资源尚未绑定，工厂暂明确拒绝这类工作流 Agent，避免生成缺少实际工具的编译版本。
- 验证：版本/管理 19 项、版本引用/显示/复用 3 项、资源与文件回归 50 项、备用模型/Agent/工厂 20 项，共 92 项通过；Ruff、三平台 mypy、构建通过。未运行全量服务测试。
- 实测运行时 OpenAPI 为 120 个操作、89 条路径。工作流运行队列、状态/输入/SSE、HTTP 调试、内部委派和 run_workflow 工具继续实施，I22/I23/I24 主项保持未完成。
- 提交标题：`feat(core): publish immutable workflow versions and validation APIs`。

## 2026-09-09 · I23d 独立 MCP 节点与统一业务编译入口

- I23c 提交：`28e8e8e`。独立 MCP 节点复用 McpTools 的连接、实时权限、审批和逐请求收据，记录独立 workflow Invocation/tool Attempt；已完成调用复用结果，不重新发送。
- 原生 structured_content 优先作为输出；普通文本符合声明时直接使用，否则严格解析 JSON 并验证类型；多块/多模态内容保留 content 集合。重复键、非有限数字、错误状态及不匹配结果明确失败，不进行模型推测转换。
- WorkflowGraphFactory 绑定实际 Agent/MCP 适配和显式固定子图，核对依赖集合、摘要及子图重编译身份；WorkflowExecutionContext 通过原生 get_runtime 传入服务能力，缺少运行上下文时不能派发外部节点。编译参数独立复制，后续对象修改不改变绑定。
- 验证：结果投影 11 项、实际 MCP 审批/单次调用 1 项、网络工具回归 20 项、工厂及显式子图 3 项，共 35 项通过；Ruff/mypy、构建通过。测试 MCP 使用真实原生协议与受控 HTTP 传输，模型响应受控替换；未运行全量服务测试。
- 此批未增加 HTTP 操作；版本发布、工作流运行/调试调度及内部委派继续实施。
- 提交标题：`feat(core): bind managed MCP and runtime capabilities into workflows`。

## 2026-09-09 · I23c 工作流 Agent 运行适配

- I22f 提交：`fb95402`。复用 Delegation 的原生 create_agent、模型/工具观察、独立 Invocation、审批恢复及清理路径；增加内部结构化 JSON Schema 支持和工作流输出包装，不新增模型协议客户端。
- 内部 workflow_parent 标记区分显式工作流编排与普通子 Agent 委派，默认省略以保持既有配置序列化；父级实时启禁、角色、工具与权限继续取交集，父级 Plan 不因节点选择 Build 而放宽。普通委派明确清除此标记。
- 已验证真实原生模型输入/输出（HTTP 模型响应受控替换），输出记录归属独立 Invocation。先复现非法结构输出未进入节点错误策略的问题，再修复为已知节点失败；未知效果、权限错误和原生中断不作这种转换。
- 另先复现文档节点名含 `:`/`|` 时原生编译报错，再增加稳定原生名称映射与逻辑节点元数据，保持文档名称和引用不变，断点映射同步处理。
- 验证：工作流 Agent 3 项、非法输出及既有委派/验证/MCP 25 项、父级权限 2 项、命名修复及原生图 19 项，共 49 项通过；Ruff、三平台 mypy 通过。仅运行相关集合，未运行全量服务测试。
- 限制：独立 MCP 节点、工作流 Agent 内部再次委派、版本发布/运行调度与 HTTP 调试继续实施；管理操作数保持 116。
- 提交标题：`feat(core): execute typed workflow agents through the native runner`。

## 2026-09-09 · I22f 不可变工作流版本存储

- I22e 提交：`1debb0f`。增加 0028_workflow_versions 升级、独立编译版本表和直接依赖引用表，保留资源版本序号、文档/编译摘要、完整依赖快照及 Agent/Provider/MCP/子图引用。
- 读回重算文档与依赖摘要，递归加载精确子图版本；禁止版本身份不符、递归循环、超深及超量闭包，不用当前文件替换历史定义。依赖摘要算法集中复用，解析和持久化读回保持一致。
- 验证：实际 native compile 结果的 SQLite 保存/读取、损坏定义拒绝、身份隔离、子图闭包及已有目录/升级共 16 项通过；Ruff/mypy 通过。没有运行全量服务测试。
- 本批尚未注册版本发布/读取 API；管理 API 保持 116 个。实际 Agent/MCP 执行适配、版本发布与工作流运行继续实施。
- 提交标题：`feat(core): persist immutable workflow compilation snapshots`。

## 2026-09-09 · I22e 工作流来源目录与管理 API

- I22d 提交：`e342cef`。接入 list/create/get/patch/deleteWorkflow，复用资源目录、冻结分页、ETag 和幂等日志；新增源文件发现、用户/项目覆盖、版本递增和配置事件，启动时恢复准备中的写入。
- 文件保持裸 WorkflowDocument YAML，名称/说明使用 display 元数据；执行语义摘要排除 display，实际源字节摘要仍完整保留。新文件仅作为禁用草案发现，执行定义变化清除当前可执行版本，损坏的已知文件保留可见禁用资源并产生诊断。
- 测试复现幂等表字段接入错误后修复，并复现“仅修改名称却覆盖损坏的源文档”后修复为冲突拒绝，保留用户未完成的文件编辑。引用删除保护覆盖当前工作流来源，后续执行版本引用保护继续接入。
- 验证：文件 9 项、目录 5 项、初始 API 9 项、损坏来源修复 1 项、服务与引用删除 30 项，共 54 项通过；Ruff、Windows/Linux/Darwin mypy 通过。复用基础组件的定向回归已覆盖，本批未运行全量服务测试。
- 运行时 OpenAPI 实测 116 个操作、86 条路径。可执行版本发布、启用、运行与 HTTP 调试仍待接通，不把草案创建视为工作流已可交付。
- 提交标题：`feat(core): manage versioned workflow source resources`。

## 2026-09-09 · I22d 工作流资源模型和目录依赖解析

- I23b 提交：`b38eb44`。增加 Workflow/Version/Source/Validation/分页模型与内部依赖快照，复用现有 Agent、模型和 MCP 目录；固定子图交由精确版本查找接口解析并校验 I/O。
- Agent 工具受其声明限制，MCP 要求目录批准且工具启用；子 Agent 不引入 MCP。显式模型检查结构化输出/工具能力，model_ref=null 留待绑定主运行模型。Agent 所用 MCP 与独立 MCP 节点使用分离的作用域集合。
- 先复现节点可选字段写成 null 后不能恢复 WorkflowVersion 的问题，再修复为保留省略语义，同时保留必填可空 model_ref。另以测试复现目录对象修改影响已解析快照，修复为独立深拷贝。
- 验证：模型/转换 30 项、目录依赖 8 项、原生工作流回归 16 项，共 54 项通过；快照修复仅重跑对应测试并通过。Ruff/mypy 通过。未运行全量服务测试。
- 限制：尚未注册新的工作流管理接口，运行 API 仍为 111 个；递归子图闭包、文件目录/事务发布、真实运行适配和 HTTP 调试继续实施。
- 提交标题：`feat(core): resolve immutable workflow resource dependencies`。

## 2026-09-09 · I23b 原生工作流运行底座

- I22c 提交：`293f0ca`。实现真实 StateGraph、Send 信号、原生 all/any 汇合、条件路由、审批、循环门及 reducer 通道；原生 compile 成功后计算编译身份，外部节点缺少 runnable/资源身份时拒绝编译。
- 外部执行和结果处理分成两个持久步骤，替代失败输出不会重新派发已经记录的调用；显式 retry 使用新的原生任务身份，未知外部效果直接交由恢复处理，不能走 skip。普通审批拒绝按 terminate/pause 处理，循环到达上限后需逐次明确允许额外一次迭代。
- 增加逐 invocation/迭代记录、最终输出校验和逻辑节点断点映射。真实嵌套 StateGraph 可被 get_subgraphs 发现并从内部审批恢复；SQLite 关闭、重新编译和重开后继续原执行，不重做已完成节点。
- 测试先复现调用方文档修改影响已编译运行、未声明 State 字段可通过校验的问题，再修复为深拷贝冻结和定位拒绝。输入/初始 State 也独立复制，节点开始前核对累计 State。
- 验证：运行底座 11 项，以及原生子图/并行/SQLite/超时与静态回归 57 项，共 68 项通过；Ruff、Windows/Linux/Darwin mypy 通过。未运行全量服务测试，本批范围集中于工作流。
- 限制：测试外部节点使用显式测试 runnable；实际 Agent/MCP 业务适配、资源/版本管理、运行与调试 API 继续实施，I22/I23/I24 保持未完成。
- 提交标题：`feat(core): compile durable workflows with native LangGraph execution`。

## 2026-09-09 · I22c 工作流绑定与执行路径静态证明

- I19i 提交：`ee5ea15`。新增本地校验入口，覆盖 Schema 包含、绑定作用域、State/reducer、审批输出、条件路径与汇合、交叉循环及证明预算；不调用外部资源，不生成占位编译身份。
- 通过 docs-langchain 与 reference-langchain 核实原生 all/any 汇合语义，保留 any 跨 super-step 重复激活的实际行为。
- 验证：新增绑定/执行路径及既有转换/结构/条件/reducer 共 116 项定向回归通过；Ruff、mypy 通过。此改动集中于工作流校验，未运行全量服务测试。
- 资源解析、不可变版本、五类节点运行及调试继续实施；I22/I23/I24 主项仍未勾选。
- 提交标题：`feat(core): validate workflow binding types and execution paths`。

## 2026-09-06 · I00 实施启动

- 用户明确要求开始编码、先列任务清单、重要改动完成后记录并提交；不再沿用设计阶段的待实现授权状态。
- 建立 I00–I27 清单，覆盖既有 V1 功能、API/模型契约及跨平台交付；V2 与客户端边界保持既定决定。
- 所有新文件限定在 `CoreService/`。当前仓库提交基线为 `8b526a7`，启动时工作区干净。
- 已核对目录、技术栈、已确认决策与需求分组；正在按模块读取完整规格和核验实际依赖。
- 验证：本次只新增实施文档与导航，不运行应用测试。
- 提交标题：`docs(core): record implementation plan and authorization`。

后续状态以任务勾选和实际验证结果为准，不能由“接口已设计”推断“服务已实现”。

## 2026-09-06 · I01 工程与框架依赖

- I00 提交：`c0897ff`。
- 建立 Python 3.12、uv/setuptools 包、精确依赖锁、类型标记和 ruff/mypy/pytest 配置；本地辅助工具与缓存留在被忽略的 CoreService 目录内。
- 核对两个 LangChain MCP 来源，并以实际包验证嵌套图 v3 流、Saver/Store 同库重开、interrupt 恢复、新 MCPAdapter 工具调用及受限 JSONLogic；没有引入 Deep Agents。
- 验证：`pytest tests/compatibility -q` 4 项通过，ruff/mypy/锁一致性/构建通过。只运行新增的兼容测试集合，没有额外运行全量套件。
- 限制：当前是工程基础，尚无业务 HTTP 接口；外部服务、其他操作系统和 OAuth 等验证未完成，详见 [依赖验证记录](dependency-validation.md)。
- 提交标题：`build(core): establish pinned Python and LangGraph foundation`。

## 2026-09-06 · I02 可启动服务与本机协议边界

- I01 提交：`d3b5cc4`。
- 增加 `zeekagent` / `python -m zeekagent` 启动入口，默认回环端口 8765；环境变量与命令行配置、用户数据目录、lifespan 管理的 SQLAlchemy/Saver/Store 独立连接和 WAL 初始化已接通。
- 实现 `getHealth`、`getCapabilities`，响应按设计 schema 校验；另提供运维 `/readyz` 和仅包含当前实现的 `/openapi.json`。没有为未实现业务注册占位成功接口；未开启 Swagger/ReDoc UI。
- 检查实际连接来源、Host、精确浏览器 Origin，禁用代理头信任；提供受限 CORS、请求 ID、统一错误、JSON 大小上限及重复键/非有限数值拒绝。校验失败和内部错误不回显请求敏感值。
- 验证：新增 26 项 API/配置场景。首次运行中的断言问题修正后仅重跑对应集合；内部 500 错误缺少 CORS 的问题先用测试复现，再修复并定向复测。相关场景现均通过；ruff/mypy、锁定环境同步及两个 CLI 入口验证通过。
- 本轮只运行受影响 API 测试及修复集合，未重复兼容测试或全量套件。已知依赖警告为 Starlette 对 AnyIO 旧别名的弃用提示，未影响当前结果。
- 限制：尚无业务迁移、资源写入、运行队列或模型执行；能力数组据实保持为空。HTTP 请求体当前只开放 JSON，文件上传随产物接口接入。单数据目录实例锁和业务事务随 I03 实现。
- 提交标题：`feat(core): add local FastAPI service and transport boundaries`。

## 2026-09-06 · I03 持久化基础与迁移

- I02 提交：`fae3377`。
- 增加应用独有的 Alembic `0001_foundation` 迁移及 `zeek_schema_version`，不手工建框架表。迁移放在 Python 包内，确保 wheel 安装后可定位；这是对原顶层 migrations 目录规划的打包调整。
- 增加 `filelock 3.32.5` 作为原生跨进程锁的薄集成；同数据目录仅一个服务实例，关闭后释放。未自行编写平台锁实现。依据：[filelock](https://py-filelock.readthedocs.io/en/latest/)、[Alembic 连接共享](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)。
- 应用/框架升级前使用 SQLite backup API 生成包含 WAL 内容的一致备份与 SHA-256 清单；成功初始化后保留最近配置数量的自有备份，不清理无关文件。不自动降级数据库，不将备份生成等同完整恢复接口。
- 业务写事务使用 `BEGIN IMMEDIATE`；提供资源版本 CAS、按方法/路径/幂等键去重、请求体与语义头摘要、事务内事件及提交后通知。事件 sequence 删除后不复用，epoch 跨普通重启保持。
- 增加独立的分页快照缓存表；首次查询固定有序内容和页大小，游标绑定查询摘要，默认 900 秒到期，返回 410 后重新查询。事务中清理过期缓存，原始业务记录不随快照过期删除。
- 验证：19 项持久化测试通过；因共享连接/启动路径与跨模块改动，在本次提交准备阶段仅运行一次完整套件，49 项通过。ruff/mypy、wheel 构建通过；将 wheel 独立安装到临时目录后，从安装包实际运行迁移及框架存储初始化，验证通过，临时目录已清理。
- 限制：具体工作区/会话仓储由 I04 接入；事件订阅、运行恢复和完整备份恢复接口由后续任务承接。本轮没有新增公共业务操作数量。
- 提交标题：`feat(core): add transactional storage and safe database upgrades`。

## 2026-09-06 · I04 工作区、会话与原始历史

- I03 提交：`60a566f`。
- 增加 `0002_conversations` 迁移，保存工作区、会话、轮次、原始消息、消息不可变版本和会话消息视图；FTS5 仅为检索投影，不代替原始消息。
- 接入工作区/会话创建、列表、读取、版本化修改，支持无工作区会话、归档过滤、明确清空 nullable 字段及稳定分页。目录注册的只读准备在写事务外完成；幂等重放不会再次依赖源目录仍然存在。
- 接入轮次/消息读回、历史分页、按角色/调用过滤及中文/英文关键词搜索；中英文直接相邻时分别规范化，查询中的逻辑字样按关键词处理，SQL 值全部参数绑定。
- 当前提供 15 个设计内操作、11 条路径。运行时 OpenAPI 与能力目录一致，必需幂等/版本头有明确描述；另保留就绪和 OpenAPI 运维入口。发起运行接口随 I05 接入，没有用虚构 Run ID 返回成功。
- 验证：新增 19 项资源与历史场景。设计 schema 检查先发现并复现公开摘要缺少 `sha256:` 前缀、FastAPI 子路由未进入能力目录的问题，修复后只重跑对应失败集合；内部幂等摘要格式保持兼容。
- 提交前因跨资源、共享摘要与事务准备路径改动，运行一次完整套件，68 项通过；ruff/mypy、运行时 OpenAPI 标准校验通过。当前最大源文件 386 行。
- 限制：工作副本、实际模型执行、子 Agent、分叉、压缩、生态管理和工作流仍按后续清单实现；当前会话配置可保存模型引用，但执行前的 Provider 能力解析尚未接入。
- 提交标题：`feat(core): persist workspaces sessions and searchable history`。

## 2026-09-06 · I05a 持久事件补发基础

- I04 提交：`37d5b01`。
- 增加按服务/会话/Run 范围读取的有界事件日志，游标固定 epoch、序号和过滤范围并校验 HMAC；签名材料为内部游标元数据，与客户端认证及 Provider 凭据无关。
- 普通重启保留游标有效性；保留清理后保存下界，SQLite 自增上界在全部事件删除后仍有效。过期返回 410 和对应恢复链接，篡改/跨过滤范围使用返回 400。
- 读取事务在发送网络数据前结束，每批最多 128 条；提交后通知采用广播事件，避免多个消费者相互清除唤醒。保留清理只删除连续前缀，心跳不消耗业务序号。
- 复用 FastAPI 的公开 `format_sse_event` 与 `EventSourceResponse`，仅增加发送超时和生成器关闭。慢发送由 Starlette 归类为客户端断开；头已发送后只关闭流，不伪装 HTTP 错误正文。
- 验证：事件日志及受影响事务测试 28 项通过；3 项 SSE 传输场景通过，首次发现 Starlette 将发送超时转换为 `ClientDisconnect` 后修正断言，仅重跑失败项。ruff/mypy 通过。本次仅运行相关集合，未重复完整套件。
- 限制：本次为 I05 的可独立提交部分，未增加 HTTP 操作；首次订阅和自动重连优先级已通过 grilling 提出 Q36/Q37，等待确认后接入路由，运行队列继续实现。
- 提交标题：`feat(core): add durable event replay and bounded SSE transport`。

## 2026-09-06 · I05b 持久运行队列与输入控制

- I05a 提交：`ab45cff`。
- 增加 `0003_runs` 迁移，保存独立 Graph Thread、不可变 Run 配置、运行队列、输入和问题；数据库唯一槽保证同会话串行，不同会话可同时领取。
- Turn、原始用户消息、queued Run 和创建事件同事务接受，幂等重放不重复产生历史；配置在接受时冻结，会话之后修改默认模式/模型不改变已接受 Run。
- 实现取消、终态防迟到回调、等待期间保留槽、未领取取消不夺取其他 Run 的槽，以及中断 worker 的保守恢复标记。已保存队列可在普通重启后领取。
- 引导先保存 pending，在执行边界一次应用并递增代次；答案须匹配同代次未解决问题及输入 schema，不单独递增目标代次。重复请求重放原接受结果；原始历史保留输入来源。
- 验证：新增 12 项运行场景；取消后遗留 pending 输入先用测试复现，再修复为同事务拒绝并清空。提交准备阶段因共享历史表和迁移改动运行一次完整套件，96 项通过；ruff/mypy 通过。
- 限制：本次为业务运行控制，后台实际执行器与 HTTP 接口继续接入；自动恢复可确认安全任务需要 I06/I08 的 checkpoint/Operation 核对，当前中断活动 worker 保守进入 recovery_required，待审状态保持待审。
- 提交标题：`feat(core): persist run scheduling and safe-boundary inputs`。

## 2026-09-06 · I07a 凭据与模型执行前置

- I05b 提交：`f8d8bac`。为接通真实模型执行，先实现 I07 的凭据依赖，再组合队列与内层 Agent；这不减少 I05/I06 的待办范围。
- 增加 `0004_credentials`，提供凭据创建、读取元数据、版本化撤销三个 API，当前运行时 OpenAPI 共 18 个操作、13 条路径。
- 只支持环境引用或系统钥匙环：钥匙环使用明确的系统后端，Fernet 认证加密 DB payload 并绑定凭据 ID、用途和工作区；OAuth payload 同样加密。原主密钥不可读时拒绝创建替代密钥。
- 环境变量实时解析，不把值保存进 DB、幂等响应或事件；撤销只撤销服务引用，不删除宿主变量。秘密输入使用 SecretStr/writeOnly，公开读取和错误不回显秘密。
- 增加只读幂等重放查询，确保重复凭据导入可直接返回原接受结果，不再次依赖系统钥匙环；新导入的秘密摘要参与请求一致性检查，实际值不进入幂等记录。
- 验证：新增 12 项凭据/API 场景通过；受影响事务、迁移及基础 API 的 45 项回归通过。ruff/mypy、运行时 OpenAPI 标准验证通过。本批只运行相关集合，没有再次运行完整套件。
- 限制：系统钥匙环行为通过注入的测试 Vault 验证协议及失败边界，尚未写入真实系统钥匙环或完成三平台集成验收；没有引入明文/口令备选。Provider 配置、发现/测试、模型流和 OAuth 授权流程继续实现。
- 提交标题：`feat(core): add scoped encrypted credentials and environment references`。

## 2026-09-06 · I05c SSE HTTP 与恢复快照

- I07a 提交：`6289081`。
- 按用户确认的 D36/D37 接入事件订阅：无游标时 Run 回放、服务/会话实时；非空 Last-Event-ID 优先，不要求它与初始 URL after 相等，无效选中游标不回退。人工文档、运行契约、模块化 OpenAPI 与分发 JSON 同步。
- 增加 Run 读回、轮次 Run 列表和一致业务快照。快照中的消息为会话原始视图，超出首批时提供冻结分页；业务事件游标与快照同事务捕获，checkpoint 核对状态单独标记。
- 将保留清理放进服务拥有的维护任务，SSE 按批读取并在网络发送前释放连接；批量、心跳、发送超时和清理间隔可配置。
- 实测当前 FastAPI 对声明为 EventSourceResponse 的端点会进入生成器处理路径；本实现显式返回原生 SSE 编码响应，避免对 coroutine 重复包装，同时保留发头前错误校验。
- 断连时 SQLAlchemy 连接未归还的警告已用严格回收检查复现；增加 AnyIO CancelScope 保护有界读取与连接关闭，网络发送和等待不在保护范围。AnyIO 原本已在锁中，现显式列为直接依赖，版本仍为 4.15.1。
- 验证：新增 15 项 HTTP/SSE/快照场景；修复后按失败项复测。因本批涉及 lifespan、取消、共享历史读取及分页，提交前运行一次完整套件，123 项通过，无连接回收警告；ruff/mypy、设计两种 OpenAPI 与运行时规范校验通过。当前实际提供 22 个操作、17 条路径。
- 限制：Run 主动发起与实际模型/工具执行继续接入；问题/输入恢复扩展 D38 已获确认，将在下一独立变更加入快照和只读分页。审批与调用快照随其真实业务写入模块接入，不宣称本批已实现这些执行能力。
- 提交标题：`feat(core): expose reconnectable event streams and run snapshots`。

## 2026-09-06 · I05d 问题与输入恢复

- I05c 提交：`5f897c5`。
- 用户确认 D38，补充 RunQuestion、RunQuestionPage、RunInputPage；RunSnapshot 包含持久问题和完整输入状态，增加两个只读分页操作。它们不依赖 SSE 保留期。
- 明确区分问题 pending、answer_received、answered、superseded、cancelled；输入继续使用原有状态，读回不会再次应用。快照首批与 questions/inputs/message 续页、业务事件游标在同一事务视图捕获。
- 完整设计升级至 `1.0.0-rc.2`：143 个操作、106 条路径、274 个模型。更新模块化 YAML、分发 JSON、字段文档、接口参考、架构决定和总索引；保持既有 122 项需求 ID。
- 验证：新增 5 项恢复场景及受影响的 2 项快照场景，共 7 项通过；ruff/mypy 通过。两种设计规范完全一致，OpenAPI 标准、274 个 schema 和 3 个受影响示例校验通过。运行时规范验证通过，实际提供 24 个操作、19 条路径。
- 本次只运行输入恢复与快照集合，没有重复 I05c 已通过的完整套件。下一步继续 Provider、模型默认值和实际图执行；Q39 已提出，尚未将建议当作已确认选择。
- 提交标题：`feat(core): recover durable run questions and inputs from snapshots`。

## 2026-09-06 · 运行时钟与领取顺序修正

- I05d 提交：`0a0436f`。
- 核对存储契约发现两处边界：状态切换按 UTC 时间差累计预算，系统时钟前跳会虚增运行时间；同会话领取优先按时间排序，时钟后跳可能颠倒 Turn 顺序。分别先写反例并确认失败。
- 增加 `0005_run_clocks`，按进程实例 epoch 保存单调纳秒锚点，累计毫秒与锚点同事务更新；等待状态不计时，重启不能把另一个单调时钟基准或停机时间计入任务。提供实际执行器可定期调用的累计入口。
- 领取时先排除同会话仍有更早 ordinal 的 queued Run，再在不同会话之间选取候选。UTC 时间继续作为展示信息，不改变会话轮次顺序。
- 验证：两个失败反例修复后通过；另验证精确累计、重复采样不重复计费、等待不累计及重启 epoch，加上受影响的运行/迁移回归，合计 20 项通过。ruff/mypy 通过。本次只运行相关集合，未重复完整套件。
- 提交标题：`fix(core): stabilize run timing and queue order across clock changes`。

## 2026-09-06 · I07b 主模型选择与原生协议适配

- 上一提交：`61b21df`。
- 用户确认 D39，补充服务默认模型和完整优先级；配置读取返回具体选择来源，显式 null 跳过会话选择。同步 ServiceSettings/SettingsPatch 与设计规范 `1.0.0-rc.3`，操作/路径/模型数量保持 143/106/274。
- 增加 Provider 与能力声明 DTO、受限 YAML 配置读取和三协议异步模型工厂。原生 SDK 每次发送前经必需授权回调及实时凭据解析，不借用宿主环境中的其他密钥，不自动跟随重定向；撤销对后续请求生效。
- 模型重试复用原生中间件，SDK 重试关闭；权限拒绝即使被 SDK 包装也不会当瞬时连接故障重试。Anthropic 起始输入用量与客户端所有权差异集中在薄适配中，仍使用原生协议转换。
- 验证：新增模型配置 19 项、三协议 10 项行为测试。开发中先复现 YAML 别名展开、环境认证、用量和权限重试边界，再定向修复；本批涉及共享启动配置、领域模型与 SDK 依赖，提交前运行一次完整套件，161 项通过，仅有此前已记录的 4 项依赖警告。
- ruff 源码/测试检查与 mypy 通过；两种设计规范一致，标准校验、274 个 schema 和受影响示例通过。运行时仍为 24 个操作/19 条路径。原始蓝图代码片段的格式未修改。
- 限制：未连接真实 Provider，尚未开放实际发起执行入口；Provider 管理、全量配置、全局并发/预算、fallback、持久模型输出与图运行在后续批次完成。详见[模型适配边界](model-integration.md)。
- 提交标题：`feat(core): add native model adapters and explicit model selection`。

## 2026-09-06 · I05e 接受时冻结有效配置

- I07b 提交：`52dcdfc`。
- 增加运行配置准备器，在短写事务外读取用户/项目配置；同一次读取解析 D39 模型、能力、服务预算与搜索/记忆覆盖，并保存来源摘要。Run 保存的具体配置不受后续文件修改影响。
- 准备后检查 Session version，防止把旧模式/模型与新会话状态混合接受；冲突返回可重试 409，未产生 Turn、消息或 Run。幂等重放优先返回已接受结果，不依赖原配置文件仍然存在。
- 无效或 null 预算对象明确报错，不静默回退为无限额。凭据引用保留为引用，实际秘密不进入配置快照。
- 验证：新增 7 项接受/冻结场景；模型选择及运行队列受影响回归 35 项。首次定向运行修正测试方法名后只复测两个失败项，合计 42 项通过。ruff/mypy 通过。使用 `python -m pytest` 保证定向运行可导入共享测试契约；本批未重复完整套件。
- 本批提供调度器可注入的配置准备器，实际 HTTP 发起运行仍随图执行器接入，不增加占位 API。
- 提交标题：`feat(core): freeze effective model and limits at turn admission`。

## 2026-09-06 · I06a 调用、尝试与输出持久化

- I05e 提交：`15fda7c`。
- 增加 `0006_execution` 迁移与 Invocation/Attempt 资源：同一执行标识重复记账返回原记录，重试建立独立 Attempt。事务内 ordinal 固定派发顺序，避免系统时钟回拨颠倒历史。
- 流文本与 Provider 公开 reasoning 按块分别保存；一批更新生成一版消息，与对应 SSE 增量事件同事务提交。片段标识去重，冲突批次整体回滚；最终版本封存摘要，失败/取消的部分输出保留，旧代次输出标为 superseded。
- 每个实际模型尝试独立保存用量，重复完成不再次累计；未知用量不当作零，未知或混合币种不推定可相加费用。调用状态和 Run 用量投影保持独立，不因迟到输出重启任务。
- 增加 listAttempts/listInvocations/getInvocation，RunSnapshot 包含真实调用及冻结续页。运行时共 27 个操作、22 条路径；设计规范已有这些操作，无需新增协议范围。
- 验证：新增 16 项执行/输出/分页/费用场景。时钟顺序和未知币种费用先确认失败再修复；因迁移、共享消息版本和快照读回均有变化，提交前运行一次完整套件，182 项通过。随后补充费用边界并只复测相关两项，不重复完整套件。ruff/mypy 与运行时 OpenAPI 校验通过。
- 任务清单已勾选 I06a，I06b、I05/I06/I07 整项继续保留未完成；真实后台模型执行、工具及恢复继续接入，不把本批读写基础标为完整 Agent 交付。
- 提交标题：`feat(core): persist execution attempts and streamed message history`。

## 2026-09-06 · I06b 原生图流与模型生命周期适配

- I06a 提交：`ca524d8`。
- 将外层 StateGraph/内层 create_agent 的原生 v3 模型输出映射到已实现的消息与尝试记录；正常协议块按批写入，非流式模型返回的原生 AIMessage 也能投影公开文本/reasoning。只解释框架事件，不重写供应商协议解析器。
- 原生回调负责实际模型尝试与用量，v3 消费负责展示输出。完成回调与最终清理串行，避免取消期间互相封存同一尝试；重复历史投影不当作新的输出。
- 通过原生 awrap_model_call 扩展点管理在途模型 handler；取消先停止并等待这些请求，再关闭图流与业务投影。受控 HTTP 响应测试验证连接释放和部分输出保留，不依赖睡眠长度猜测模型是否已完成。
- 核对 docs-langchain 的 v3/自定义中间件文档及 reference-langchain 的 AsyncGraphRunStream/awrap_model_call，并以已安装版本确认：非流式回退仍可能产生 AIMessage；节点主动抛 CancelledError 会转换为 NodeCancelledError。关闭后的新派发使用明确的服务错误，不能误报成功。
- 验证：三种真实 SDK 协议格式经过外层图、原生 Agent、SQLite Saver 与业务投影的 3 项测试通过；重试、失败部分输出、在途 HTTP 取消、停止后禁止派发及公开 reasoning 共 5 项通过。开发中的失败仅定向复测，ruff/mypy 通过。本批仅运行这 8 项相关组合测试，未重复 I06a 的完整套件。
- 限制：协议响应由本地 MockTransport 提供，未访问外部 Provider；本批仍未开放后台发起运行入口。任务清单中 I06b 保持未完成，继续接入服务队列、上下文、预算和 checkpoint 核对。
- 提交标题：`feat(core): bridge native graph streams with durable model lifecycle`。

## 2026-09-06 · D40 硬预算范围调整

- 上一提交：`59fd78f`。
- 用户选择 V1 只保留用量展示，token／费用硬预算移到 V2。删除 V1 Limits 的 token_budget/cost_budget；配置遇到这些字段明确拒绝，避免接受后却不执行限制。
- 保留用量/费用事实与估算/未知状态、运行时长、并发、工具超时和模型上下文窗口保护。冻结配置测试改用运行时长验证，历史记录不改写为当时已采用 D40。
- 同步架构决定、需求矩阵、任务清单、字段文档和两种 OpenAPI，完整设计升级为 `1.0.0-rc.4`，仍为 143/106/274；运行时仍为 27/22。
- 验证：2 项 V2 字段拒绝、能力读回及 7 项冻结配置场景共 10 项通过；ruff/mypy、两种设计规范一致性/OpenAPI 标准、274 个 schema 及受影响示例检查通过。范围调整仅运行相关集合，未重复完整套件。
- 提交标题：`refactor(core): defer token and cost hard budgets to v2`。

## 2026-09-06 · 输入投影与引导顺序修正

- D40 提交：`7193522`。
- 上下文接入前，分别复现图片引导写入原始历史时丢失 detail，以及系统时钟回拨使两条引导反向生效的问题。
- 图片投影保留请求的 detail；引导复用 Run 已持久保存的 pending_input_ids 接受顺序，不依赖 UTC 或已过期的 SSE 记录，不增加重复排序存储。投影不一致时先要求核对，不能猜测执行顺序。
- 验证：两个失败反例修复后通过，问题/输入恢复及运行控制受影响集合共 23 项通过；ruff/mypy 通过，顺带修正上一批测试函数的格式。仅运行相关集合，未重复完整套件。
- 任务清单同步该修复；后台图执行与上下文集成继续进行。
- 提交标题：`fix(core): preserve steering order and image input detail`。

## 2026-09-06 · I06b 当前运行的模型输入投影

- 上一提交：`a3bfb46`。
- 在同一数据库读取视图中限定 Run 所属轮次及冻结 context_epoch；后续排队消息不提前注入，子调用详情不挤入主上下文，主调用摘要保留。投影使用原生 HumanMessage/AIMessage/ToolMessage，不修改原始历史。
- 未完成/失败/被替代消息、孤立或缺失结果的工具组不当作已完成输入；不补造工具成功结果。工具参数、结构化结果和错误状态按公开记录转换，Provider 特有内容省略时给出来源诊断。
- 图片必须经过明确的 Artifact 解析器，先校验 Vision 能力并保留 detail；缺失解析依赖明确报错。数据库读取逐条受字节上限约束，解析后的图片与总模型输入也受同一可配置投影大小保护，避免引用展开绕过内存限制。
- 验证：13 项轮次隔离、子调用边界、消息状态、工具组、公开 reasoning、图片/大小场景通过。图片展开绕过总量限制先复现，再修复；开发失败仅在本模块定向复测。ruff/mypy 通过，未重复完整套件。
- 限制：完整 Artifact 读取、原生摘要/分层/pin、上下文资源 API 和实际后台执行继续实现；本批未增加 HTTP 操作，也不将字节保护等同已移到 V2 的 token/费用硬预算。
- 提交标题：`feat(core): prepare scoped and compatible model conversation input`。

## 2026-09-06 · I06b 后台对话与运行控制接入

- 上一提交：`34c20ae`。外层 StateGraph、内层原生 create_agent 与 v3 适配已连接服务拥有的后台队列；增加 createTurn、cancelRun、submitRunInput，实际运行时共 30 个操作、23 条路径。
- 接受请求只负责持久入队，客户端关闭不终止执行；同会话按轮次 FIFO，跨会话受全局并发上限控制。引导在安全边界进入新代次，下一轮才采用会话模型/模式更改。
- 在途模型取消先停止并等待原生 handler，再关闭图流和 HTTP 客户端、封存部分输出与尝试。活动时长使用单调时钟，达到上限暂停；关闭服务保存恢复状态，重启领取已持久接受的排队任务。checkpoint 与当前 Run、代次和配置摘要核对后发布确认记录。
- 开发中先复现并修复：busy_action=reject 忽略排队工作；关闭期间监视任务互相等待；暂停任务取消后不释放槽；OpenAPI 合并丢失必需幂等头；配置文件的全局并发未在启动时加载。修复后分别定向复测。
- 全局并发、事件保留与备份限制在服务启动时加载；每轮时长等配置接受时冻结。主运行用 LangSmith 官方 context 明确关闭未配置的远程 tracing，LangSmith 0.12.2 从传递依赖改为直接依赖，锁仍为 146 个包。
- 验证：新增 17 项后台/HTTP 行为场景。因本批修改 lifespan、共享运行控制、配置与原生图集成，提交前运行一次完整套件，226 项通过，仅有 4 项已知依赖警告。ruff 检查/格式和 mypy 通过；两种设计 OpenAPI 一致、标准与 274 个 schema 校验通过，运行时 OpenAPI 也通过。
- 任务清单已勾选 I06b，并更新 README 和模型启动示例。I05/I06/I07 整项保持未完成：当前是无工具的对话图，意图/验证/修复明确记录跳过原因；Provider 管理与项目显式激活、文件/命令、完整上下文及中断恢复等继续实现。协议测试使用原生 SDK 加模拟 HTTP 响应，未向真实 Provider 发送请求。
- 提交标题：`feat(core): run persistent conversations with background graph execution`。

## 2026-09-06 · I07c 配置文件变更协调

- 后台对话提交：`060d3e1`。增加 `0007_configuration_mutations` 与文件变更协调器，先持久保存意图，再原子替换来源文件，最后在同一业务事务中完成资源投影及变更结果。每个文件仅允许一个待核对意图，重复完成返回已保存结果。
- 用原始字节摘要检测来源变化，临时文件写完并刷新后替换；保留已有访问模式，新文件采用私有临时文件权限。只定位用户 `config.yaml` 或工作区 `.zeek/config.yaml`，拒绝链接根和非普通文件，读写均限制 4 MiB。
- OS 写入开始后取消需等待其结束，保留尚未发布的意图供恢复；文件已成为目标内容时不重写。恢复遇到外部编辑转为 conflict，保留外部内容并允许基于新版本重新保存。数据库完成失败回滚投影，原意图仍可重放。
- 验证：10 项配置变更场景、4 项迁移/备份回归通过；ruff/mypy 通过。删除了一个被已有领域验证提前拒绝的重复测试；没有再跑上一批刚完成的全量 226 项测试，因为本批仅新增独立协调器及迁移，既有运行路径尚未接入。
- 本批未增加 HTTP 操作，I07c 已在任务清单勾选。Provider 管理下一步使用该协调器发布来源与启用记录，不能把基础能力视为 Provider CRUD 已完成。
- 提交标题：`feat(core): journal atomic configuration file changes for recovery`。

## 2026-09-06 · I07d Provider 来源管理与显式激活

- 配置协调器提交：`b5941a2`。增加 `0008_providers`，将来源文件投影为稳定 ID、版本化 Provider 与不可变历史版本；提供创建、有效目录、读回、PATCH、删除及声明模型分页，共 6 个操作。运行时现为 36 个操作、26 条路径。
- 用户/项目同名定义按已确认覆盖顺序选择；ID 可明确引用对应来源，显式重命名保持已发现 ID。读取不改写文件，保存使用受控 YAML 和前一批协调器，保留其他配置项；未发布的文件意图不能被普通目录读取抢先当作成功配置。
- 项目文件中 enabled=true 只表示声明，必须经显式 API 启用或启用式创建；批准绑定端点/协议/凭据引用和作用域。后续目标变更使旧批准失效，停用与凭据变更在每次派发前重判；没有发送自动连接测试请求。
- Provider 删除前检查当前默认模型、会话、非终态 Run 与 fallback 引用，历史版本保留。系统钥匙环/环境凭据缺失返回可读诊断，秘密不写入来源文件。
- 先复现并修复两处边界：模型列表改变误使已接受任务失效；ETag 检查后、读取写入基准前的外部编辑可能被旧定义覆盖。现冻结 Provider 稳定身份/模型能力，派发仅重新检查实时执行条件；保存同时核对资源摘要和原始文件字节摘要。
- 验证：新增 18 项 Provider 场景，涵盖 HTTP/CAS、分页、并发创建、故障恢复、作用域激活、引用保护和外部修改。因本批接入 lifespan、共享模型选择与派发权限，提交前运行一次完整套件，254 项通过，仅有 4 项已知依赖警告。ruff/格式/mypy 与两种设计规范一致性、OpenAPI/274 schema 校验均通过。
- 任务清单已勾选 I07d，README 与模型接入文档同步当前接口。I07 整项仍待远端发现、连接测试与 fallback；真实供应商网络、账户及平台联调未进行。
- 提交标题：`feat(core): manage provider sources and explicit workspace activation`。

## 2026-09-06 · I07e 后台 Job 持久基础

- Provider 管理提交：`099ad62`。新增 `0009_jobs`、Job 服务和受限后台派发器；接受记录与事件同事务，按接受 ordinal 领取，每次领取有新的 worker token，迟到完成不能覆盖新尝试。
- 完成前严格校验结果种类及必填结果；重复完成不重复发布状态事件。超时先等待 handler 清理再记录失败，服务关闭等待在途 handler 结束；可重试的安全读取重新排队，结果不确定的动作保留 recovery_required。
- 此基础为模型发现和显式连接测试准备；发现结果的未知能力结构已提出 Q41，尚待用户确认。独立审计通过 docs-langchain/reference-langchain 与已安装 SDK 核实：OpenAI 列表不提供完整能力，Anthropic 能力也可能缺失；不能把未知填为 false 或虚构容量。
- 验证：9 项 Job 场景与 4 项迁移/备份回归通过，Job/JobAccepted/JobEvent 通过设计 schema 校验；ruff/mypy 通过。本批新增独立模块，尚未接入共享应用 lifespan，因此只运行相关集合，未重复上一批 254 项完整套件。
- 任务清单已勾选 I07e；当前实际 API 数量保持 36/26，未开放没有真实处理器的后台执行接口。
- 提交标题：`feat(core): persist background jobs with exclusive dispatch and recovery`。

## 2026-09-06 · I07f 原生备用模型链与模型归属

- 后台 Job 提交：`44a7c47`。复用 ModelFallbackMiddleware 进行顺序模型替换和协议缓存标记清理，外围 handler 门控控制错误边界及图片/工具/结构化输出能力；没有复制原生循环或重新实现供应商协议。
- 在接受时从同一组来源文件冻结备用模型顺序及能力，按具体 Provider 身份和模型去重，不递归展开备用链。原生模型工厂附带本次选定模型的回调元数据；Attempt 与用量记录使用它，不把备用调用记到主模型名下。
- 每个候选统一使用首次请求后三次重试。先复现并修复“全部瞬时失败被终结而非暂停”，以及“本地可重试存储错误会触发另一模型请求”；权限/存储/取消/引导不借备用路径绕过。失败尝试的未知用量继续保留未知。
- Attempt、AttemptEventPayload、UsageEventPayload 增加可空 model_ref，旧记录或非模型尝试可未知；设计升级至 `1.0.0-rc.5`，仍为 143/106/274。运行时操作数量维持 36/26；Q41 的发现结构继续保留待确认。
- 验证：新增 12 项备用链/能力/取消/存储错误场景及 2 项非模型身份校验。因本批修改共享尝试日志、模型配置、原生运行和公开 schema，提交前运行一次完整套件，277 项通过，仅有 4 项已知依赖警告。ruff/格式/mypy、两种 OpenAPI 一致性及全部 schema 校验通过。
- 任务清单勾选 I07f，模型接入与依赖核对文档同步。完整上下文窗口管理、执行线恢复、远端发现/连接测试及真实供应商联调仍由剩余任务承接。
- 提交标题：`feat(core): run native model fallbacks with explicit attempt attribution`。

## 2026-09-06 · I07g 显式聊天连接测试

- 上一提交：`2e66bf0`。接入 POST Provider tests 与 GET Job：通过原生三协议适配执行一次短请求，持久保存有效性、诊断和真实用量；重复幂等请求不重复调用模型，多个模型时要求明确选择。
- Job 执行器与 Run 共用全局模型信号量，客户端断开不取消测试；关闭等待 I/O 收束，结果未知的测试进入 recovery_required，不自动重发。先复现并修复待处理 Job 未被 Provider 删除依赖检查覆盖的问题。
- 本批已支持聊天测试；embedding 明确返回依赖未就绪，后续随 I16 接入。模型测试不使用重试/fallback，也不改写模型能力声明。
- 用户本轮明确接受 Q41，已记录 D41 并更新任务清单：发现数据允许未知能力，执行配置继续严格校验；独立发现结构及其 API 变更在下一批完成。
- 验证：新增 11 项协议/幂等/诊断/生命周期/并发/依赖场景。因修改共享 lifespan 和全局并发，提交前运行一次完整套件，288 项通过；ruff/mypy、运行时 OpenAPI 校验通过。当前实现 38 个操作、28 条路径；未进行真实供应商联调。
- 提交标题：`feat(core): execute durable provider connection probes`。

## 2026-09-06 · I07h D41 模型发现与独立缓存

- 上一提交：`740a073`。落实 D41：新增 DiscoveredModel，未知上下文/能力为 null，端点明确的 false 保留；ModelProfile 继续严格作为执行配置，发现不改写 config.yaml，也不自动启用模型。
- 使用官方 OpenAI/Anthropic SDK 的列表与分页，提取其公开字段；共用经过回归的受控 SDK 客户端，实时重判端点、启用状态和凭据。限制 GET 模型列表路径、不跟随重定向、累计响应字节和重复分页；编码响应明确拒绝，防止解压绕过上限。
- 增加 `0010_discoveries`。Job 结果与缓存同事务发布，失败保留旧缓存，旧 Job 迟到不覆盖更新的发现；缓存绑定目标与作用域，读取只组合声明/缓存，同名声明优先。
- 设计升级到 1.0.0-rc.6，增加 1 个模型，维持 143 个操作、106 条路径；总 schema 为 275。模型目录及发现结果的字段文档、索引、两种 OpenAPI 和架构同步。运行时增加发现操作，现为 39 个操作、29 条路径。
- 验证：新增 11 项发现、未知值、分页、边界与缓存事务场景。因提取共享 SDK 客户端并修改 Job 结果发布和公开结构，提交前运行一次完整套件，299 项通过；ruff/mypy、模块化与单文件 OpenAPI 一致性、标准及 275 schema 校验通过。供应商响应由 MockTransport 提供，未进行真实账户联调。
- 任务清单勾选 I07h。I07 整项仍保留未完成，embedding 等剩余执行适配继续承接，后续权限、工具、记忆及工作流任务继续按清单推进。
- 提交标题：`feat(core): discover provider models without guessing capabilities`。

## 2026-09-06 · I15a 附件存储与原生图片输入

- 上一提交：`f043099`。新增 `0011_artifacts`、按 SHA-256 存储的原子 blob 与不可变元数据，发布事务同时记录幂等响应和 artifact.created。上传严格检查 multipart 字段与请求总大小，识别图片签名/UTF-8 文本；不透明导入包不解析执行。
- 新增上传、元数据、单区间下载和运行引用分页四个接口，运行时达到 43 个操作、33 条路径。下载与模型读取校验摘要/长度，文件名不参与存储路径；缺失/损坏返回明确错误。
- 图片加载接入真实后台图与三协议原生适配，投影总大小、视觉/MIME 能力和备用模型兼容性在请求前执行。测试发现标准图片转换丢失 detail，采用原生支持的 image_url 形式保留 OpenAI 参数，Anthropic 由原生集成转换。
- 用户已确认 Q42/Q43，记录 D42/D43：embedding 期望维度与可选请求参数分开，embedding 测试使用独立配置且禁止 model_ref。适配器与对应机器契约在下一批实现。
- 验证：新增 20 项附件/协议/兼容性场景；受影响集合 32 项通过。因改动共享请求中间件、运行上下文和迁移，提交前完整回归一次，319 项通过，4 项已知依赖警告。ruff/格式/mypy、275 schema 与两种设计 OpenAPI 一致性、运行时 OpenAPI 标准校验通过。模型响应为 MockTransport，未宣称真实供应商联调。
- 清单勾选 I15a，增加[附件交付说明](artifacts.md)。I15 整项继续保留未完成，导出/Gist、生成产物和保留依赖后续承接。
- 提交标题：`feat(core): persist artifacts and execute native image inputs`。

## 2026-09-06 · I07i 独立 embedding 与 D42/D43

- 上一提交：`c8ea6e6`。复用 OpenAIEmbeddings 与官方 SDK raw response，独立配置端点/模型/凭据，原始文本与 float 编码；不引入 Deep Agents、第三方 tokenizer 或自建向量算法。
- D42 的 request_dimensions 仅显式配置时发送，必须等于 dimensions；响应在 SDK 类型转换前校验输入数量、顺序索引、向量宽度和有限数值，拒绝布尔坐标。SDK 返回的 input/total usage 旁路记录，缺失保持未知，不猜费用。
- D43 embedding 测试无需聊天 Profile，禁止 model_ref；接入现有持久 Job/共享并发、幂等和停机核对。实时复核 embedding 目标与独立凭据，仅允许指定 POST /embeddings，不跟随重定向或自动重试；响应有累计字节上限。
- 设计升级至 `1.0.0-rc.7`，143 操作/106 路径/275 schema 数量不变；模块化与单文件规范、数据模型说明、模型接入文档、索引和任务清单同步。运行时仍为 43 操作/33 路径。
- 验证：新增 15 项 embedding 测试，覆盖三个父聊天协议、维度参数、非法向量、未知用量、独立实时凭据、目标变更、响应限额、失败无重试和模型选择拒绝。因修改共享客户端/策略/Provider schema/lifespan，提交前完整回归一次，334 项通过，4 项已知依赖警告；ruff/格式/mypy、两种 OpenAPI 一致性与 schema 校验通过。未调用真实供应商。
- 清单勾选 I07i，I16 的记忆事实/索引、自动提取和上下文注入继续实施。Q44 已向用户提出记忆 embedding Provider 选择规则，CRUD/关键词不依赖该答复，可继续推进。
- 提交标题：`feat(core): execute independent native embedding probes`。

## 2026-09-06 · I16a 官方 Store 记忆与关键词恢复

- 上一提交：`5ac8e42`。新增 `0012_memories`，通过官方 Store 公共异步方法保存唯一事实；稳定 user_id 与用户/项目 namespace 持久化，API 时间/版本存在 value，避免原生替换写入重置创建时间。
- 接入手动创建、读取、CAS 修改、删除和关键词搜索五个 HTTP 操作。作用域按已定规则推导，原生 Store 值、永久保留标记、来源与置信度可读回；不以自动提取开关限制手工写入。
- 业务意图 → Store → 索引/事件/幂等完成，跨连接不持业务写锁。失败意图按同 key 重放，启动可恢复；删除先写 suppression，Store 删除失败也立即排除旧事实。先复现并修复空来源摘要误匹配无关记忆的问题。
- FTS5 复用中英文规范化分词，仅召回 key，结果重新读取 Store 并检查 active/未完成意图/抑制。关键词投影可以重建；缺失 Store 事实不伪装成索引命中。内部冻结分页仍尊重后续显式删除。
- Q44 语义索引 Provider 和 Q45 列表 HTTP 默认范围仍待答复，没有擅自采用默认选项。自动提取、语义索引、列表 HTTP 及上下文注入继续保留未完成，见[记忆交付边界](memories.md)。
- 验证：新增 16 项记忆行为/故障场景，包括真实 Store 写入前后中断、重启恢复、删除失败抑制、CAS 竞态、中文检索和索引重建。因共享 lifespan 与数据库迁移，本批完整回归一次，350 项通过，4 项已知依赖警告；ruff/格式/mypy、设计一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 48 操作/36 路径。
- 清单勾选 I16a，I16 整项继续保留未完成；未进行外部 embedding 调用。
- 提交标题：`feat(core): persist native memories with recoverable keyword indexing`。

## 2026-09-06 · I08a 操作台账与未知结果核对

- 上一提交：`5c56080`。新增 `0013_operations`、强类型 Operation/ExecutionContext、稳定所有者/逻辑键、规范化参数摘要及执行尝试身份。同身份变更参数拒绝，已确认结果幂等重读，unknown 不允许直接重复派发。
- 接入运行操作分页、单操作读取、结果核对三个 HTTP 操作。核对同时验证 ETag/正文版本、摘要和真实证据 Artifact，保存不可变核对记录与 retention pins；核对不自动执行、恢复任务或授予权限。
- 启动先检查 running 与已有 unknown 操作，再启动 Run/Job 调度器。未知副作用的任务进入 recovery_required，覆盖 Job 的普通 restart 策略；先复现并修复“已经记录 unknown 的 Job 在重启时被重新排队”的漏洞。
- 该台账仅供受控执行器记录状态，不是权限服务。审批/Grant、真实工具执行、原生 interrupt 恢复继续承接；Q46 权限配置与 Q47 大范围删除标准待答复。审计还确认 ApprovalEvent 的 Job 所有者空值契约需在审批批次修正，不需用户再次决定。
- 验证：新增 11 项操作身份、结果幂等、证据核对、旧尝试和 Run/Job 恢复场景。因共享 lifespan、迁移和调度恢复，本批完整回归一次，361 项通过，4 项已知依赖警告；ruff/格式/mypy、两种设计规范一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 51 个操作、39 条路径。
- 清单勾选 I08a，增加[台账边界说明](operations.md)，I08 整项仍未完成。
- 提交标题：`feat(core): journal operations and reconcile unknown effects`。

## 2026-09-06 · I22a 工作流草案解析与格式转换

- 上一提交：`192d616`。新增五类 V1 节点、Binding、错误策略、循环和 WorkflowDocument 严格结构模型；JSON/YAML 中 code 节点返回专门的 V1/V2 诊断。
- 接入 graph/JSON 与 YAML 草案互转，保留 display、用户 schema、声明字段和依赖。结果明确 requires_confirmation，不创建 Run/Job/WorkflowVersion，也不生成占位 compiled digest；conversation 推断返回明确依赖未就绪。
- YAML 拒绝重复键、别名、构造标签、日期对象与非有限数。工作线程解析前扫描深度与结构预算，两个限制可用环境变量配置；转换响应同时受字节上限保护。未使用来源字段给出可见诊断。
- 先复现并修复布尔 false 被 Literal[0] 当循环初值 0 接受的问题。JSON Schema 检查仅为元语法，图语义/资源/权限尚未完整校验，不能称为可执行版本。
- 根据 docs-langchain/reference-langchain 与已安装库核验，已提出 Q48–Q53：条件语言、join、初始 State、循环 reducer、state_writes 和 Schema 子集，均待用户答复；Q44–Q47 也仍待答复，统一记录在[决策文档](../architecture/architecture-decisions.md#已确认的实施语义d44d53)。
- 验证：新增 22 项转换、五类节点、危险 YAML、幂等、结构限额、错误诊断和解析期间健康响应场景。因共享 AppSettings/lifespan 与新增复杂公开结构，本批完整回归一次，383 项通过，4 项已知依赖警告；ruff/格式/mypy、两种规范一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 52 个操作、40 条路径。
- 清单勾选 I22a，增加[草案转换说明](workflow-conversion.md)，I22–I24 完整验证/编译/执行仍未完成。
- 提交标题：`feat(core): parse and convert declarative workflow drafts`。

## 2026-09-06 · D44–D53 确认与 I16b 记忆列表

- 上一提交：`ce63adb`。记录本轮全部决定，取消 Q44–Q53 待答标记。D47 按用户修改覆盖 D10：workspace_full 内文件操作免高危确认，包括批量/递归删除及权限配置文件内容修改；不采用原 10 文件阈值建议。强制权限和配置激活、真实路径范围、工作副本审核合入按分别已定的规则生效。
- D45 记忆列表已接入 HTTP：省略 workspace_id 只列用户级，指定时只列该项目；复用既有冻结分页和显式删除抑制。API 说明及两种 OpenAPI 同步，运行时达到 53 操作/40 路径。
- 验证：受影响记忆 API 16 项通过，覆盖列表用户/项目隔离、无效工作区及设计响应 schema；ruff/mypy 通过。改动只新增路由委托，沿用已验证服务逻辑，因此未重复完整套件。
- D44 的语义索引、D46/D47 权限入口及 D48–D53 工作流静态语义继续按未完成清单推进，不把决策确认记作功能完成。
- 提交标题：`feat(core): apply confirmed decisions and expose scoped memory lists`。

## 2026-09-06 · I22b/I23a 已确认工作流语义

- 上一提交：`06dc121`。D49/D50 的 join、initial_state 已加入模型与两种 OpenAPI，设计升级至 `1.0.0-rc.8`，操作/路径/schema 数仍为 143/106/275；运行时维持 53 操作/40 路径。
- D53 受限 Schema profile 验证本地非递归引用、类型/界限和允许关键词，展开受预算保护，不加载远程/文件。初始 State 不依赖 schema.default；D52 写入叶子只接受 from/value，skip 的静态替代输出必须符合输出 schema。
- D49 图结构校验多前驱 join、边和目标、循环身份/回边；移除回边后为 DAG，回边须确实闭合前向路径。尚未完成跨节点绑定类型、交叉循环与互斥汇合证明，不对外伪装完整可执行验证。
- D48 复用 python-jsonlogic 的原生注册表、类型检查和求值；严格 boolean 条件与标量比较、拒绝布尔/数字混用，限制变量为静态 input/state 路径。未实现完整 JS 操作符或自定义解释器。
- D51 reducer 提供确定性合并/稳定 ID 排序；replace 沿用 LangGraph 原生通道。真实 StateGraph 验证多分支数据保留和同一步多写拒绝，尚未接入完整工作流编译器。
- 验证：工作流受影响集合累计 64 项通过（55 项条件/结构/转换、8 项 reducer、1 项新增回边检查），ruff/格式/mypy 与 OpenAPI 校验通过。本批集中于工作流模块且未修改共享 lifespan/数据库，未重复完整套件；上轮完整回归为 383 项。
- 清单勾选 I22b/I23a，完整 I22–I24 仍未完成。提交标题：`feat(core): enforce confirmed workflow state and condition rules`。

## 2026-09-06 · I08b 审批资源、精确 Grant 与运行快照

- 上一提交：`154299a`。增加迁移 0014、严格审批/Grant 模型和六个 API；审批从已有 Operation 构造，首个有效决定通过 CAS 生效，正文 request_version 与资源 ETag 分别校验。相同幂等请求重放，未提供的编辑/授权范围拒绝。
- 普通请求可生成服务提供范围内的精确 Grant，撤销保留审计；匹配核对当前作用域、目标、执行上下文和来源链。高危请求不生成可复用 Grant。当前仅提供 approve/reject，恢复响应如实为 resume_queued=false。
- Run 快照与审批列表共享固定分页视图；审批过期、引导换代、Run/Job 结束同步失效并移除 pending 引用。先复现并修复未决审批仍能成功结束 Run，以及 Job 审批事件错误要求非空 Run 字段的问题。
- rc.9 修正 ApprovalEvent 所有者分支；完整设计仍为 143 操作/106 路径/275 schema，运行时达到 59 操作/45 路径。
- 验证：审批定向 12 项通过，新增终止保护回归后，本批因迁移与共享生命周期执行一次完整套件，438 项通过、4 项已知依赖警告。Ruff/格式/mypy、源文件语言/行数检查、模块化 YAML/单文件 JSON 一致性及两种 OpenAPI 标准校验通过。
- 清单新增 I08b，边界见[审批记录与授权](approvals.md)。权限策略、实际工具派发、编辑重审、Grant 派生和原生 checkpoint 恢复继续实施；不把审批记录当作已执行授权。
- 提交标题：`feat(core): persist approvals and revocable exact grants`。

## 2026-09-06 · I08c 强制限制与自动授权判定

- 上一提交：`0f03c51`。独立 PermissionPolicy 返回 allow/deny/ask 及原因；可信动作事实与模型工具参数分开，强制工具/文件范围限制先于自动级别判断。
- D47 工作区内所有文件操作免高危确认，不引入删除数量阈值或文件类型限制。Plan 只给予 write_file 的 .plan/ 文件例外；路径解析检查父目录穿越和全部源/目标，最终链接删除与跟随链接操作区分。
- 网络/MCP 目标用途、配置激活和 Git 写入显式意图保持各自已定规则，full 自动文件权限不激活外部目标。实际配置读取、工具风险分类、Grant/审批及沙箱派发尚未接入此核心，清单只勾选 I08c。
- 验证：最终定向测试 32 项通过、2 项符号链接测试因宿主权限跳过；Ruff/格式/mypy 通过。此批仅新增未接线的独立策略及测试，未修改共享运行链，因此不重复前一批已通过的 438 项完整套件。边界见[权限判定核心](permissions.md)。
- 提交标题：`feat(core): evaluate permission ceilings and workspace file scope`。

## 2026-09-06 · I15b/I15c/I25a 冻结会话导出、精确 Gist 发布和 Job 恢复

- 上一提交：`d37fc31`。通过 grilling 确认并记录 D54–D58：附件 ZIP、接受时冻结、Gist 文本及服务额度、预览生命周期和显式 Job 恢复。核心服务新增五个 HTTP 操作，未增加 UI。
- 导出在接受事务中冻结持久消息版本、公开执行记录与附件引用，再由 Job 生成 HTML/Markdown/JSON 或确定性 ZIP。主对话/子摘要与显式详情选择、图片/其他产物独立选择、清单和完整性校验已接入。稳定生成 Artifact ID 和保留引用避免中断重放重复登记。
- 分享预览完整保存文本文件、description、public/secret、摘要及到期时间；同一预览只有一个发布 Job。GitHub 凭据按用途/作用域在网络派发前实时解析；固定 GitHub 端点、单次 POST、禁止重定向、响应有界。明确拒绝和未知效果分别记录，未将不确定网络结果自动重试。
- D58 增加 Job 操作分页和带版本/幂等的显式恢复。未知效果须先通过原 Operation resolutions 提供证据核对；确认成功后回填保存结果而不重发，仅确认未执行者重新派发。共享 Job 接受事务支持冻结源与任务同事务，迁移 0015 持久化预览与唯一发布引用。
- OpenAPI rc.10：完整设计 145 操作/108 路径/277 schema；运行时 64 操作/50 路径。API 参考、模型、配置默认值、架构决定、总索引和任务清单同步更新。
- 验证：新增导出 13、分享 16、Job 恢复 3 项定向测试通过；受影响 Job/附件 28 项通过。本批涉及共享 Job/lifespan、配置与迁移，完整套件仅执行一次，502 项通过、2 项符号链接权限跳过、4 项已知依赖警告。Ruff/格式/mypy（148 源文件）、语言/行数检查、两种 OpenAPI 标准及语义一致性、文档本地引用检查通过。
- 没有实际向 GitHub 发布，也未将 MockTransport 验证描述为真实账号联调。完整保留清理、工具生成来源、跨平台/原生 Agent 恢复和其余核心模块仍按未完成清单承接；详见[导出、分享与恢复](exports.md)。
- 提交标题：`feat(core): export and share frozen conversations with recoverable jobs`。

## 2026-09-07 · I16c/I17a 相关 Store 记忆与实际输入来源

- 上一提交：`73acd79`。通过 grilling 确认 D59–D62；新增共享 Top-K、每次请求重新检索、独立开关/预算/故障降级，以及实际上下文只读语义。记忆工具、自动提取与语义索引未冒充已完成。
- 基于 LangChain 原生 awrap_model_call/ModelRequest.override 注入不可信事实，保留系统块；用户/当前项目合并关键词召回，Store 权威读回、去重/状态/删除抑制后按完整记忆条目估算预算。三协议、原生重试与 fallback 均验证实际请求与来源。
- 迁移 0016 保存每个模型 attempt 的实际消息/记忆来源版本及摘要、输入摘要、模型标识、声明上限、估算、诊断和独立 provider usage。两个上下文 GET 首次调用前返回 404，不额外调用模型；后续记忆更改不重写历史来源。
- 先复现后修复：Store aget 异常错误返回通用 500；检索期间的新引导仍触发旧模型输入；上下文捕获期间取消遗留 running 模型尝试。检索后重新核对代次/待处理输入，模型尝试在新的异步捕获前即纳入取消清理。
- 规范 rc.11：设计仍为 145 操作/108 路径，新增 ContextSource 后为 278 schema；运行时 66 操作/52 路径。清单勾选 I16c/I17a，详细边界见[相关记忆与上下文](context-memory.md)。
- 验证：第一批新增记忆/上下文/三协议/fallback 定向 15 项通过；引导修复及既有上下文/Driver/记忆回归 34 项通过。因共享模型调用链与迁移，全量仅运行一次，518 项通过、2 项符号链接权限跳过、4 项已知依赖警告。随后补充取消期间捕获的复现/修复，最终相关运行链 18 项通过，按测试政策未重复全量。Ruff/格式/mypy（154 源文件）、两种 OpenAPI 标准/语义一致性及语言/行数检查通过。
- 未验证真实 Provider 或其他宿主平台；独立记忆估算不替代完整输入窗口保护。I16/I17 整项继续承接语义索引、自动提取、pin/摘要/clear 与其他上下文来源。
- 提交标题：`feat(core): inject scoped memories and record model input provenance`。

## 2026-09-07 · I09a 不可变文件清单与共享内容存储

- 上一提交：`e5cc062`。推进 I09 前通过 grilling 核对既有契约并提出 Q63–Q68，尚待用户答复；独立完成不依赖这些选择的内容存取底座，没有擅自确定采集或安装策略。
- 新增冻结的 FileManifest/SnapshotFile/SnapshotBlob 内部模型和 SnapshotContentStore，复用附件 BlobStore。规范排序、SHA-256、原始字节/执行位/空目录、内容去重、冲突路径及完整性检查均有实际实现。
- 通过两项 LangChain MCP 核对原生图状态与宿主文件版本的职责边界；原生 Saver 保持不变。当前不执行工作区遍历/恢复，不登记公共 Snapshot 或 Artifact 元数据，不将仅有内容 blob 描述为完整可恢复文件锚点。
- 验证：文件快照定向 32 项通过；Ruff/格式/mypy（156 源文件）通过。此批仅新增未接线的内部模块，无共享运行链、配置或迁移变化，因此未运行完整套件。清单仅勾选 I09a，I09 整项保持未完成，API 规范与实际操作数均不变。
- 提交标题：`feat(core): add immutable file snapshot content manifests`。


## 2026-09-07 · I09b 稳定采集与持久工作副本准备

- 上一提交：`463f919`。用户确认 Q63–Q68；同步 D63–D68、工作副本配置和异步基线语义。新增迁移 0017、WorkingCopy GET、working_copy JobResult 与启动/会话创建的副本准备接线。
- 会话、准备任务和副本身份同事务创建；Run 领取前检查副本 ready。稳定基线复用附件内容存储并登记 Artifact、Snapshot 及保留引用，重启后继续使用已落库内容。失败保留会话并经既有 Job resume 显式重试，取消先收束线程再重新排队。
- 普通 Git/linked worktree 使用 detached/no-checkout + read-tree；dirty tracked、未跟踪非忽略、删除和二进制由服务物化原始内容。unborn/子目录回退快照，子模块/嵌套仓库/稀疏/LFS 明确失败。pathspec 1.1.1 从既有锁提升为直接依赖，锁仍为 146 个包；不引入 Deep Agents。
- Windows 真实测试暴露 DirEntry 身份字段为零、文件句柄与路径 ctime 定义不同，已按 Path.lstat 和句柄稳定字段修正。另先复现再修复旧归档会话重新启用未补建副本，以及 Git 恢复错误使用被替换的原目录的问题。
- 验证：原生采集/物化第一批 14 项通过，新增稳定采集/子模块/硬链接 4 项通过、1 项符号链接权限跳过；API 准备/恢复/排队/纯聊天场景通过。因共享 Job/Run/lifespan 和迁移，本批完整套件仅运行一次，576 项通过、3 项宿主符号链接权限跳过、4 项既有依赖警告（9 分 13 秒）。之后的旧会话修复执行 27 项受影响测试、Git 源目录修复执行 2 项定向回归，全部通过，未重复全量。
- Ruff/格式/mypy（165 源文件）、语言/行数、模块化 YAML/单文件 JSON 等价与两种 OpenAPI 标准校验通过。规范 rc.12 为 145 操作/108 路径/280 schema；运行时 67 操作/53 路径。
- I09b 勾选，完整 I09 继续承接审核/冲突应用、分叉和工具前后快照。失败尝试目录/Git 管理记录的回收仍归 I25；不把 Windows 本机验证描述为 macOS/Linux 或容器验收。
- 提交标题：`feat(core): prepare durable isolated working copies for sessions`。


## 2026-09-07 · I09c/I09d 不可变提案、审核与可恢复合入

- 上一提交：`2f50de5`。用户接受 Q69–Q74，并授权后续实现细节自主决定；记录 D69–D74，不再为字段和常规异常分支反复提问。
- 迁移 0018 保存 ChangeSet/ChangeFile、采集预留和工作区合入权。创建提案改为持久后台 Job，版本/幂等绑定副本；采集预留阻止新 Run，完成后提供不可变前后内容、目录/执行位、结构依赖、唯一同内容 rename、文本 diff 和完整 Artifact 引用。
- 审核只更新当前提案；原目录与副本不受 reject 改写。apply 严格绑定所选前置状态，整批预检零写入、中途冲突停止；显式目录操作拒绝未审核子项，成功路径更新累计基线并保留初始快照。逐项 Operation 记录两端状态，不执行 commit/push。
- 未知效果先核对再 resume，成功收据复用、确认未执行者才重试。补充 abandon 接口：所有未知项核对后取消中断任务，只结算成功项并释放占用。增加 refresh_target_base 显式采集原目录当前状态并重新审核，刷新本身不写项目文件。
- 先复现后修复原目录被替换时应返回整批冲突而非遗留失败任务；保存成功收据时取消会遗留 running Operation，现将该窗口纳入未知结果收束。已成功写入后发生的新用户编辑不会被恢复覆盖。
- 定向验证覆盖冻结审核、拒绝/重审、部分基线、预存/中途冲突、rename 两端、目录替换/未审核子项、Git 空目录、内容/diff 下载、采集预留、旧提案、事件规范、未知恢复及显式放弃。
- 因共享 Job/Run/lifespan、迁移和文件副作用，本批仅执行一次完整套件：601 项通过、3 项宿主符号链接权限跳过、4 项既有依赖警告（11 分钟）。随后显式刷新与取消窗口的 2 项定向验证通过，最终六个受影响模块复跑 52 项通过、1 项权限跳过；按测试政策未重复全量。
- Ruff/格式/mypy（176 源文件）、语言/文件行数、OpenAPI 标准及模块化/单文件等价校验通过。规范 rc.13 为 146 操作/109 路径/284 模型；运行时 74 操作/59 路径。所有代码、测试和文档限于 CoreService，文件合入测试仅操作临时项目。
- 清单勾选 I09c/I09d；Agent 文件工具/分叉调用方、后台进程写入租约、保留清理和其他宿主平台验收仍按后续任务承接。详见[审核与应用](changesets.md)。
- 提交标题：`feat(core): review and apply immutable changesets with recoverable effects`。

## 2026-09-07 · I08d/I10a 原生只读文件执行与权限复核

- 上一提交：`463f981`。继续落实未完成清单，按用户授权自主确定常规实现细节，未增加需要逐项确认的问题。
- 主 Agent 通过原生 create_agent/ToolNode 和 StructuredTool 注册 read_file/list_directory/search_files，复用 awrap_tool_call；框架能力由 docs-langchain/reference-langchain MCP 和当前安装包签名核验。没有引入 Deep Agents 或自定义 ReAct 调度。
- 新 Run 冻结用户/项目 settings.permissions，两层硬限制独立保存，实际派发前重读当前配置并取交集，限制收紧立即生效、放宽不扩张当轮权限。执行检查运行代次、取消、待处理引导及就绪副本身份；当前只注册受信任本机会话副本只读工具。
- 读取、列举和 pathspec 嵌套 gitignore 搜索有明确大小/数量/深度/时间边界；拒绝越界、Git 管理目录、链接、junction 和 Windows 路径别名。先复现 `.git./config` 绕过，再修复路径别名验证。取消时等待读取线程退出，才结束 Run。
- 每个工具调用保存 Attempt、结果消息和事件；下一轮可重建完整原生工具消息组。同轮后续模型请求前协调流投影、封存完整助手输出并保存来源映射；进一步先复现并修复回答 source_ids 与下一轮 Context 缺失工具来源的问题。
- 无副作用读取不制造 Operation，tool.execution.operation_id 可为 null；同步 API 文档及 rc.14 的模块化/分发规范。设计数量维持 146 操作/109 路径/284 模型；运行时维持 74 操作/59 路径。
- 定向验证包括 Build/Plan 实际 SDK 协议工具往返、并行结果、独立副本内容、历史复用、实时禁用、冻结防扩权、隔离模式无本机回退、无效参数/越界错误、线程取消，以及上下文版本/摘要。最终上下文修正的四个受影响模块 34 项通过；没有连接真实 Provider 或宣称已完成其他宿主平台验收。
- 因本批涉及共享运行调度、配置快照及流投影，执行一次完整回归：632 项通过、4 项宿主符号链接权限跳过、4 项既有依赖警告，耗时 11 分 22 秒。全量启动后补充的回答/后续轮次来源修正使用上述 34 项定向集合验证，按测试政策不重复全量。
- Ruff/格式检查、mypy（180 源文件）、源代码语言/文件大小与文档链接检查通过；OpenAPI 两种格式等价、标准与全部 Schema 校验通过。全部改动限定 CoreService，Git 提交从仓库根目录执行。
- 已勾选 I08d/I10a，更新索引、权限与模型接入说明，详见[只读文件工具](file-tools.md)。写入/编辑/删除、ripgrep、Git/网络、Shell/容器、会话/Agent 权限和批准后原生恢复继续保留未完成。
- 提交标题：`feat(core): execute native read-only tools with durable permission checks`。

## 2026-09-07 · I10b/I09e 普通文件写入与前后快照

- 上一提交：`c05527c`。继续完成未勾选任务，沿用用户对实现细节自主决策的授权，没有新增逐项确认问题。
- 原生 ToolNode/StructuredTool 接入 write_file、edit_file、delete_file；Build 可修改普通文件，Plan 仅开放 .plan/ 中的 write_file。read_file 返回原始文件摘要；创建要求不存在，覆盖/精确编辑/删除校验 expected_digest，重复字符串替换需显式 replace_all。复用现有受控应用执行器完成父目录创建、独占文件创建、fsync/替换和文件 unlink。
- 接受时冻结 file_tool_version=2；旧配置按 1 保留读取能力，升级不自动扩张旧 Run。实际派发再次校验冻结/当前权限、服务硬上限、运行代次/引导和副本身份；修改副本配置内容不会激活原项目配置。本批同一主调用内的文件工具串行，避免前后快照与其他读写交叉。
- 受控写前/写后目录快照复用稳定采集、内容存储和 Artifact 保留引用；Operation 保存稳定调用身份和成功收据。返回两份快照/manifest 和目标前后文件 Artifact，成功目标（删除时为旧文件）可在 Run 产物列表下载。工具生成的 .env/缓存目标明确进入后续快照与提案采集，其他排除规则和 Git 管理目录保护保留。
- 领取 Operation 后的失败、取消或写后快照问题转 unknown，立即保留 Run 为 recovery_required，后续模型/修改停止。先复现并修复领取已提交但返回值丢失的取消窗口，避免遗留 running Operation 和普通 failed Run。成功收据重放不会覆盖之后的用户编辑，改变同一调用参数会拒绝。
- 新增 21 项文件写入/重放定向用例通过；覆盖 Build/Plan、摘要冲突、唯一/全量替换、硬上限、旧 Run 能力、忽略目标审核、产物下载、部分效果和取消窗口。既有原生读取工具的受影响回归也已通过。全部文件操作验证仅使用临时项目和模拟模型响应，没有联系真实 Provider。
- 因本批修改共享执行链、Operation 和快照发布，执行一次完整套件：654 项通过、4 项宿主符号链接权限跳过、1 项引导测试失败（11 分 54 秒）。报告确认失败为合法的 Run 版本竞争 412：测试原先假定读取版本后立即提交必定成功。现让测试确定性地使用过期版本，并按契约重新读取版本重试；该用例补测通过，未放宽服务 CAS。
- 最后复现并修复相同内容去重时文件产物可能沿用其他路径名称的问题，快照发布可指定目标名称优先，同时保留 Blob 去重。新增用例通过；最终文件写工具与审核模块 26 项定向回归通过。按测试政策未重复完整套件，当前没有未解决的测试失败。
- Ruff/格式、mypy（183 源文件）、源代码语言/非 Markdown 文件行数、文档链接检查通过。OpenAPI 模块化/分发一致、标准与 284 个 schema 校验通过；API rc.14 维持 146 设计操作/109 路径，运行时 74 操作/59 路径。澄清登记前拒绝的工具调用允许 null operation_id，没有新增 REST 路由。
- 清单勾选 I10b/I09e，更新索引、模型接入、权限及[文件写入交付边界](file-mutations.md)。目录/根目录删除、任意消息文件锚点/分叉、完整批准/Run 恢复、ripgrep/Git/网络和 Shell/容器仍未完成，I09/I10 整项不勾选。
- 提交标题：`feat(core): journal file mutations with controlled snapshots`。

## 2026-09-07 · API 参考中文化校对

- 按用户要求校对整份 api-reference.md，翻译全部操作摘要、参数说明和通用规则，保留英文路径、字段、模型标识及协议示例。覆盖 146 个操作，不只修改文档后半部分。
- 修正总表中过时的 SSE 游标说明：非空 Last-Event-ID 优先于 after；更新决策引用范围至 D01–D74。未改动机器契约或实现逻辑。
- 比较修改前后 operationId 顺序、全部链接及代码示例，均保持一致；扫描英文自然语言残留和 diff 空白问题通过。纯文档改动不新增测试，也不运行应用全量测试。
- 提交标题：`docs(core): translate API reference descriptions into Chinese`。

## 2026-09-07 · I10c/I27a 内容搜索与依赖解析

- 文档校对提交：`14057be`。随后继续实现 search_content，复用原生 StructuredTool、权限/运行边界、工具记录与工作线程收束。
- 从现有目录扫描器获取普通文件候选，遵循嵌套 gitignore；按路径、文件/总输入大小、命令行长度及匹配数量分批。ripgrep 禁用配置加载和目录遍历，不经过 Shell，解析 JSON 并校验返回行与副本实际内容。
- vendor 按平台查找并验证固定版本/真实摘要，随后 PATH，缺失时有限固定文本回退；不假装支持回退正则或忽略大小写。新 Run 冻结 file_tool_version=3，旧运行不扩权。没有添加外部运行依赖或下载 ripgrep 二进制。
- Windows PATH 实际验证 ripgrep 15.2.0。先复现并修正 CRLF 前额外回车处理；验证忽略规则、Unicode、作用域/截断、参数注入防护、损坏 vendor、无候选时的无效表达式、输出格式错误、进程超时回收、实时禁用及 Native Agent 持久结果。
- 五个受影响模块 64 项定向测试通过；最终进程深度限制和 Windows 查找修正后，内容搜索及 Agent 集成 28 项通过。修改集中于文件工具扩展与版本冻结，未修改共享存储或生命周期，本批不运行全量测试。Ruff/格式及 mypy（186 源文件）通过。
- 清单勾选 I10c/I27a，文档索引和交付边界同步。未附带平台二进制/许可证/真实清单，未宣称其他平台或隔离执行已完成，I10/I27 整项保留未完成。
- 先复现再修复 Windows 当前目录同名程序遮蔽 PATH 的问题，依赖查找只接受绝对 PATH 目录和原生可执行文件名。源码包/wheel 构建成功，核对新模块与源码一致，构建缓存未进入分发包；平台二进制仍未附带。
- 提交标题：`feat(core): add bounded ripgrep content search`。

## 2026-09-07 · I10d 显式二进制读写与字节分页

- 上一提交：`d5b1c56`。按用户要求继续未完成清单，补齐当前文件工具的任意字节传输；实现、测试和文档均限于 CoreService。
- 通过 docs-langchain/reference-langchain 核对原生 StructuredTool/Pydantic 参数模型。Build/Plan 的 read_file 增加 Base64 字节分页、整个原始文件摘要与可选跨页摘要前置条件，禁止混合行/字节分页；文本模式保留既有结果结构。
- Build write_file 增加显式 utf-8/base64 编码，严格校验字母表、填充和填充位，按解码后字节限制文件大小。继续复用摘要冲突检查、权限实时复核、父目录创建、Operation、前后快照和原始字节 Artifact。二进制变更进入既有审核且不生成伪文本 diff。
- 新 Run 冻结 file_tool_version=4，旧运行保留原有输入结构；Plan 的写入仍为原文本结构和 .plan/ 路径例外。没有新增依赖、REST 路由或 OpenAPI 资源变更，也没有绕过原目录审核或增加文件高危确认。
- 六个受影响模块共 69 项测试通过，覆盖完整字节值、空文件/BOM/换行、4 MiB 上限、严格编码、页边界/跨页变化、生成产物下载与审核、读取摘要后的覆盖和删除、旧 Run/Plan 契约、实时禁用，以及已有文件读写/搜索/收据重放回归。使用临时项目和模拟模型协议；未联系真实 Provider。
- Ruff/格式、mypy（188 源文件）、语言/代码文件行数、文档链接和 Git 空白检查通过。修改集中于文件编码适配和能力版本，未修改共享存储、生命周期或调度，本批不运行完整套件；既有两项 LangGraph v3 实验性警告保留。
- 清单勾选 I10d，新增[二进制读写交付边界](encoded-files.md)，更新总索引及文件/内容搜索文档。I10 整项继续保留未完成，目录删除、Git/网络、Shell/容器和完整恢复仍按原清单推进。
- 提交标题：`feat(core): support bounded binary file reads and writes`。

## 2026-09-07 · I10e 会话 Git 状态、差异与历史

- 上一提交：`116b030`。继续完成未勾选清单，新增 git_status、git_diff、git_log；仅为就绪 Git worktree 的受信任本机 Build/Plan 注册。新运行冻结 file_tool_version=5，旧运行和 snapshot 副本不自动获得 Git 查询。
- 通过 docs-langchain/reference-langchain 核对 StructuredTool/输入模型，继续使用既有 ToolNode、工具串行锁、冻结/实时权限、Attempt/消息/SSE。Git 原生参数、环境、porcelain 及对象目录机制经官方文档核验。
- 每次查询使用临时 Git 管理目录/配置和索引，只读共享对象；清除继承 GIT_* 路由，关闭原仓库/全局/系统配置、外部 diff/textconv/fsmonitor、可选索引更新与联网。检查工作副本、Git 指针反向绑定、HEAD/索引变化；子进程有界输出、超时终止并等待退出。
- 状态保留索引/工作目录两列；diff 区分 head/staged/unstaged，明确不含未跟踪内容；日志支持字面路径、摘要分页及 expected_head 防跨执行线拼接。SHA-1/SHA-256、二进制提示、截断和无法续页的原因均已实现，没有原目录写入或 Git commit/push。
- 定向测试先发现并修复默认日志附加 `.` 路径过滤导致空提交消失的问题；随后原生运行复现 Windows 长副本路径下 Git 将 HEAD 当作候选文件名并报 Filename too long，增加明确的修订/路径分隔符 `--` 后 Build/Plan 均通过。
- 八个受影响模块共 107 项通过，2 项因宿主无法创建符号链接而跳过，保留两项既有 LangGraph v3 实验性警告；覆盖真实 Git 状态/差异/历史、配置不执行、索引保护、SHA-256、输出/超时收束、原生 Agent 往返、版本冻结、实时禁用，以及已有文件工具和权限回归。另补充 Windows 超过 260 字符的实际工作文件路径用例，1 项通过。
- Ruff/格式、mypy（191 源文件）、源码语言/文件行数、文档链接和 Git 空白检查通过。此批未修改共享存储、服务生命周期或调度，按测试政策执行相关集合，不运行完整套件。未连接真实 Provider，其他宿主平台/容器仍待 I27 验收。
- 更新任务清单并勾选 I10e，新增[Git 只读交付边界](git-reads.md)及索引，更新各文件工具的版本说明。设计 API 仍为 rc.14、146 操作/109 路径/284 模型，运行时 REST 无新增；I10 的 Git 写入、网络工具和 I11 执行器仍未完成。
- 提交标题：`feat(core): add isolated read-only Git tools for session copies`。

## 2026-09-08 · I17b 模型输入估算与上下文超限暂停

- 上一提交：`02ac243`。继续推进未完成清单，在原生模型输入观察边界增加冻结容量检查，覆盖系统/历史、相关记忆、工具定义与响应格式。重试、工具后的模型调用和备用候选分别检查，没有新增依赖或自定义 Agent 循环。
- 通过 docs-langchain/reference-langchain 及当前安装包核对 count_tokens_approximately 与 ContextOverflowError。先用真实 AIMessage 复现空列表内容携带独立 tool_calls 时大参数只计为少量 token，再补充仅用于计数的工具块；实际请求不改写，已嵌入的调用不重复计数。
- 本地超限在登记模型 Attempt/Context/助手流之前阻止 HTTP 派发；图 Attempt 保存模型引用、估算与容量，Run 暂停。Provider 标准溢出同样暂停，不重试相同输入。已有历史、工具结果、文件效果与最后实际 Context 保留，未伪装成自动压缩或已支持完整 resume。
- 主模型超限不自动换模；因瞬时错误已进入的备用链可跳过容量不足候选，权限/配置错误仍立即停止。Context 增加现有 diagnostics 字段内的消息/工具/格式估算明细，provider usage 独立；输入摘要仍对应原生消息组。模型输入额度与输出上限分别配置，估算不保证 Provider 精确窗口或账单。
- 定向六模块 44 项通过，覆盖三协议记忆、大工具定义/结果、计数视图、冻结配置、容量不足候选/更大备用模型、原生远端溢出与既有模型/记忆回归。共享运行测试夹具使用 16384 输入额度，避免普通工具回归使用仅适合小请求的 2048 容量；专门的超限用例仍显式使用小额度。
- 本批涉及共享模型观察、错误收束与备用链，提交前完整套件仅执行一次：761 项通过、4 项宿主符号链接权限跳过、4 项既有依赖警告，耗时 15 分 59 秒；没有未解决失败，未重复全量。Ruff/格式、mypy（192 源文件）、语言/文件行数和文档链接检查已通过。wheel/源码包构建成功，新模块与源码一致；OpenAPI 仍通过标准校验，保持 rc.14 的 146 操作/109 路径/284 模型。
- 清单勾选 I17b，新增[输入估算交付边界](context-limits.md)，同步索引、模型/记忆接入、运行契约和 API 模型说明。自动摘要、pin/压缩/clear、完整暂停恢复及真实 Provider 精确边界仍保留未完成。
- 提交标题：`feat(core): pause model runs that exceed declared input limits`。

## 2026-09-08 · 连续实施：检查点 continue 与持久提问

- 用户要求一次性推进剩余 V1；新增连续实施计划，保留完整范围和最终验收标准。本阶段先交付 I05a/I25b，后续阶段继续推进，不代表剩余任务已经完成。
- 迁移 0019 新增独立恢复队列，保留原会话槽；resume 的 continue 校验资源版本、代次、最新确认检查点和副作用记录，沿用同一主 Invocation 并创建新 Attempt。已成功的文件修改不重做，也不覆盖之后的用户编辑。
- 原生图测试发现显式 checkpoint_id 的历史重放语义会重新开始父节点内的子图。修正为先核对指定锚点和最新状态，再以最新线程状态继续执行；恢复模型/工具上下文及服务消息来源映射，测试检查实际后续请求确实携带此前工具结果。
- file_tool_version=6 增加 ask_user；有/无工作区的受支持模型都可提出持久问题，隔离模式仍不注册本机文件工具。问题以稳定工具调用身份去重，原生 interrupt 暂停；HTTP 合法答复从业务记录推导恢复值，不能以任意 resume_values 绕过问题。
- 答复自动续跑保留累计运行时长，用户显式 continue 可给予下一个时间区间。启动补齐已收答案但未排队的窗口，实际重启测试确认不会重复提问。历史 replay、原生文件审批、审批编辑及崩溃遗留 Attempt 核对继续承接。
- 相关八模块最终 83 项通过，另验证服务重启与注入时钟下的累计时间边界。Ruff/格式、mypy（199 源文件）通过；运行时和设计 OpenAPI 标准验证通过，当前暴露 75 个操作/60 条路径，完整设计仍为 146/109/284。隔离模式测试按新增纯提问能力更新，仍明确禁止本机文件工具。
- 当前连续实施尚在进行，本阶段执行受影响的运行、文件、输入、HTTP 与存储集合；最终执行链集成后再统一全量验收，不把此阶段回归描述为完整 V1 验收。测试使用临时数据库和模拟模型协议，没有连接真实 Provider。
- 提交标题：`feat(core): resume native checkpoints and persist human questions`。

## 2026-09-08 · I08e 文件审批与原生续跑

- 前一阶段提交 `7591222`：检查点 continue 与持久提问。
- 文件写操作先保存稳定 Operation、具体参数/变更与写前快照，再执行原生 interrupt；批准后沿用原提案，拒绝返回工具错误且不写文件。
- 审批决定与满足恢复条件的队列写入在同一事务完成；幂等响应记录真实 resume_queued，多个未决请求不会提前继续。原生映射只来自同 Run/generation 的已保存审批。
- 批准后重新检查冻结/实时权限和目标/父目录状态；工作区自动权限扩大不消除既有拒绝，D47 workspace_full 行为保持不变。
- 验证：新增 5 项 HTTP/原生图审批场景通过；受影响审批、文件读写、问题和检查点回归 51 项通过。Ruff/mypy 通过（199 个源文件）。本阶段运行定向回归，完整套件留待执行流程集成后运行，未重复全量测试。
- 参数编辑、Grant 派生、其他执行工具与崩溃遗留 Attempt 仍在连续实施，不将文件审批等同完整 I08。
- 提交标题：`feat(core): resume reviewed file operations through native interrupts`。

## 2026-09-08 · I11a 本机命令与受控进程

- 上一提交：`b9333be`。版本 7 接入 run_shell/get_process/stop_process，保留旧 Run 工具冻结；任意宿主命令使用明确的本机执行上限和逐次原生审批，不扩大 Plan/isolated 能力，也不改变 D47 文件免确认规则。
- 迁移 0020 和三个 Process API 保存运行/代次/操作身份、停止状态及输出引用。并发接受在事务中限额，停止接口使用版本/代次/幂等并返回 Location/ETag；客户端不能凭 OS PID 控制进程。
- 前台返回有界预览，后台返回稳定 Process ID；原始 stdout/stderr 分流为不可变块与完整产物，支持字节偏移、跨块 UTF-8 与非法尾字节。完整输出进入 Run 产物及导出/分享冻结范围，不重复打包流式块。
- Shell 保留前后受控快照，后台从 starting 起占用副本写入范围。修复了竞争文件写入将已知运行进程误判为未知效果的问题；等待方取消时先清理后台任务，主 Run 不在子进程仍运行时释放会话。
- Windows 使用 pywin32 Job Object，可信 guard 在建立归属后才启动用户命令；Linux/macOS 使用私有结果管道和保留的进程组首进程，避免使用 macOS 缺失的 waitid。已核对 Microsoft Learn 的 Job/管道接口以及两个 LangChain MCP 的原生中断语义，没有自建 Agent 循环。
- 本批完整套件仅运行一次：793 项通过、4 项符号链接权限跳过、4 项既有依赖警告，耗时 17 分 35 秒。随后发现的导出引用、能力报告和响应头缺口先复现再修复：对应四模块 65 项通过，夹具来源地址修正后失败的 1 项单独通过；进程/工具最终集合 20 项通过。平台包装调整后受影响 Git/采集/搜索/资源/进程集合 91 项通过、1 项符号链接跳过，没有重复完整套件。
- Ruff/格式、Windows/Linux/macOS mypy（211 源文件）、源码语言/1500 行上限和文档链接检查通过；运行时及设计 OpenAPI 标准校验通过，实际范围为 78 操作/63 路径，设计 rc.14 仍为 146/109/284。pywin32 增加为 Windows 显式条件依赖，在安装阶段下载；核心 wheel 不内嵌该库。wheel/源码包构建通过。
- 真实验证使用本机 Windows 进程及模拟模型协议。当前未找到 Docker/Podman；容器执行器、其他宿主运行、完整崩溃恢复、Git 写入、网络工具以及后续 Agent/工作流任务仍按连续计划推进，不代表完整 V1 交付。
- 提交标题：`feat(core): add managed native shell execution and process APIs`。

## 2026-09-08 · I25c 执行中断核对与恢复调度

- 上一提交：`5151dcd`。启动领取任务前封存失去所有者的 Attempt/Invocation，保留部分消息并排除其有效上下文；未确认用量保持未知，完整消息与已确认用量不改写。重复启动不重记尝试用量。
- 核对原生最新检查点的运行、代次和配置身份；无未知效果时恢复 paused 或已保存的问题/审批等待状态。原生中断已保存但 Run 等待状态尚未提交的窗口也可恢复，副作用仍独立核对。
- 检查点读取失败标记 mismatch，单条等待检查点过期转为待恢复，不阻止服务启动。失去工作进程的 claimed 恢复项封存，尚未领取的请求保留。
- 先复现再修复暂停后引导无法继续、恢复领取越过副本就绪门槛、晚到未知效果阻塞其他会话的问题；未知效果阻塞该次恢复，后续核对后仍需显式重新提交 resume。
- 真实子进程使用 os._exit 模拟模型输出中断和等待状态提交前退出，两者均可沿同一 Run 继续；另删除测试检查点模拟过期，验证其他会话仍能完成。用量/消息幂等、未就绪副本、未知效果、引导及既有运行/审批回归共 56 项通过，保留 3 项既有依赖警告。
- 本阶段运行受影响的九个测试模块；上一阶段刚完成一次 793 项通过的完整回归，本阶段不重复全量，后续跨模块验收继续按批次执行。Ruff/格式及三平台 mypy（212 源文件）通过，wheel/源码包构建通过；没有增加 REST 操作数量。
- I25 仍有历史重放、完整文件锚点、工作流/外部执行器及保留策略验收；任务清单勾选 I25c，并增加[执行恢复说明](execution-recovery.md)。
- 提交标题：`fix(core): reconcile interrupted execution and isolate blocked continuations`。

## 2026-09-08 · I10f 受控网络工具与全文产物

- 上一提交：`98738c1`。版本 8 注册 web_fetch/web_search/read_artifact，保持旧 Run 冻结。无工作区 Plan 也能使用受控读取；没有扩大隔离模式的宿主文件/命令权限。
- HTTPX/HTTPCore 复用公开自定义传输接口：检查解析地址、连接固定 IP、保留 TLS/SNI，派发前实时授权；禁用隐式重定向/代理/压缩与重试，限制响应大小和超时，取消释放连接。私网访问逐次高危确认，普通完整目标可保存/撤销精确 Grant。
- 抓取每个重定向目标独立审批和记录收据；原生多次 interrupt 重放保留已完成审批次序，避免重新请求第一跳或错误消耗恢复值。完整文本/JSON 保存为不可变产物并由工具消息引用；分页读取校验会话所有权和全文摘要。
- Tavily 复用实际原生工具及 api_wrapper；测试复现其 before-validator 将 SecretStr 字符化导致密钥被替换的问题，已改为在原生验证边界传入原字符串。Brave 复用受控异步传输直连官方固定 API，不再为该工具引入 langchain-community/NumPy 等可选依赖。锁定 141 个包，核心 wheel 仍不内嵌依赖。
- 新传输/搜索测试 27 项通过，随后增加 DNS 后授权撤销场景 1 项通过；原生运行链 10 项通过。八个受影响模块回归 84 项通过，隔离模式工具目录预期因新只读工具更新后单项重跑通过；没有重复完整套件，上阶段已完成 793 项全量回归。
- Ruff/格式及三平台 mypy（219 源文件）通过，wheel/源码包构建通过。本阶段没有新增 REST 操作，真实 Tavily/Brave 账号与容器网络未联调；I10/I11 其余内容仍在实施。
- 提交标题：`feat(core): add reviewed web tools and complete output artifacts`。

## 2026-09-08 · I11b 进程收据恢复

- 上一提交：`2571939`。先用三个失败用例复现：收据已写入但 Process 投影中断、派发前中断无法复用进程、用户核对成功后资源仍永久待恢复。
- 新增独立进程恢复投影，读取持久操作事实；已验证的 stdout/stderr 收据恢复原始退出信息，无完整收据的人工成功核对保留未知退出信息。启动及待恢复资源读回均可修复，重复恢复不增加版本、不重新执行。
- 未开始的效果允许显式继续时重用同一 Process ID，并串行化同一服务的进程领取窗口；并发调用同一操作实际只写一次文件。仍未知的效果禁止重发，不使用遗留 PID 控制系统进程。
- 三个复现用例修复后与并发、Process API、原生 Shell 共 17 项定向测试通过。使用实际 Windows 子进程；未运行全量，因为本批只调整进程持久投影与领取，原生执行器未修改。Ruff/mypy 检查通过。
- 提交标题：`fix(core): restore process receipts and resume undispatched commands`。

## 2026-09-08 · I11c Linux 容器执行器与安装入口

- 上一提交：`222baf6`。新版本 9 在隔离会话接入受控文件代理和容器 Shell；ProcessService 使用明确的执行器协议，隔离操作缺少容器执行器时直接拒绝，不使用 NativeExecutor 回退。
- Docker SDK 仅连接明确的本机 socket/named pipe。镜像固定实际 image ID，只挂载会话副本，根文件系统只读，配置内存/CPU/PID/临时目录限制及无网络命名空间；非 root 子命令由 PID 1 监督器管理，超时、失联租约和退出均收束后代。
- 沿用现有 Operation、前后快照、Process 和 stdout/stderr 产物。后台、取消、输出大小、清理失败及重启核对进入同一恢复流程；启动只清理具有持久所有权的容器，清理后仍未知的文件效果不自动确认。
- 通过两个 LangChain MCP 核对原生 DockerExecutionPolicy 和 ShellToolMiddleware 的能力及人工中断限制，采用 Docker SDK 薄适配，未引入 Deep Agents。Docker SDK 7.2.0 作为 sandbox extra 在安装阶段下载；zeekagent-sandbox prepare 显式下载镜像并输出固定 ID 配置，服务执行时不拉取镜像。
- 容器执行/原生路由/文件与进程回归 40 项通过，2 项真实容器测试因未提供引擎/镜像配置跳过；安装入口 2 项通过，后续停止前派发、服务能力、配置冻结及文件写入集合 57 项通过。初次回归夹具误用 DockerClient 上下文管理器导致等待用例挂起，已结束本次测试进程、修正夹具并加入等待超时后完成上述回归。
- Ruff、Windows/Linux/macOS mypy（227 源文件）、311 个 Python 文件的语言/1500 行上限检查和 wheel/源码包构建通过。本阶段使用受影响集合，没有重复之前 793 项的完整回归。当前本机安装诊断实际报告无可用容器引擎，真实容器/跨平台及按目标开放出口仍未验收；I11 整项不勾选。
- 提交标题：`feat(core): add local Linux container execution and installer diagnostics`。

## 2026-09-08 · I12a Agent 来源目录与管理接口

- 上一提交：`7591ed9`。内置 Build/Plan 与五个子 Agent 使用 Python 定义；用户/项目 YAML 按固定顺序覆盖，extends 仅继承同名内置，列表整项替换，旧 model 别名带诊断读取。重复或无效高层来源不能意外启用低层定义，显式禁用不因修复文件而丢失。
- 增加五个 Agent API：稳定 ID/来源、有效工具目录、冻结分页、CAS 更新、幂等创建、原始内容保留的启禁及删除引用保护。明确来源引用阻止删除，裸名在存在同角色低层定义时允许恢复到低层。实际模式绑定和委托仍在后续实施，不把资源目录当作子 Agent 调度完成。
- 迁移 0021 添加通用资源/不可变版本表，并扩展原配置日志支持独立 YAML 替换/删除；复用原子替换、摘要冲突、文件写入后恢复及事务发布，不重复实现 Provider 写入机制。修复了继承字段序列化导致版本无故增加及 OpenAPI 响应丢失字段定义的问题。
- 本批完整回归只运行一次：889 项通过、6 项跳过、4 项既有依赖警告，耗时 20 分 25 秒。随后补齐删除依赖保护，相关四模块 31 项通过；再先复现并修复显式禁用丢失与新无效源回退问题，4 项受影响场景通过，没有重复全量。
- 独立原生 LangGraph Send 用例证明并行子图拥有不同 namespace、共享官方 Saver，并从两个独立 interrupt 仅继续一次；此框架契约为后续调度实现提供证据，不表示业务委托工具已注册。
- wheel 和源码包构建通过；新建独立 Windows 虚拟环境，按 uv.lock 约束安装 wheel 后实际启动，health=ok、内置目录 7 项、83 个已实现操作，且基础环境没有 Docker SDK；随后从 wheel 的 sandbox extra 安装 Docker SDK 7.2.0 成功。新增 requirements.lock.txt 作为分发安装约束，避免单独装 wheel 时重新选择未验证版本。
- Ruff/类型检查、源码语言/1500 行上限与 3062 条本地文档链接检查通过。当前运行时范围 83 操作/65 路径，完整设计规范仍为 146/109/284。I12/I27 整项继续保留未完成。
- 提交标题：`feat(core): manage layered agent definitions and durable source versions`。

## 2026-09-08 · I12b 主 Agent 运行绑定

- 上一提交：`a576ddc`。会话/轮次接受裸名、完整来源名或 ID 的主 Agent；接受时冻结解析后的提示、权限、模型与来源版本。D39 现在实际使用主 Agent 显式模型，子 Agent 不能用作主模式；旧 Run 保留原冻结行为。
- 原生 create_agent 使用冻结提示与工具目录，模型和工具派发实时校验来源启用状态及权限收紧。Agent permission 作为硬上限加入交集，普通审批不能突破；Plan 的 `.plan/` 写入例外继续生效。默认 Build 的 workspace_full 不授予宿主原生命令权限，显式 full 覆盖与逐次命令审批的用法已记录。
- Context 增加实际 Agent 来源版本/摘要并同步 OpenAPI；会话与在途 Run 引用保护 Agent 删除，Agent 模型引用保护 Provider 删除。可写来源被禁用后，尚未派发的无工具模型调用也会停止。
- 四组受影响回归合计 94 项通过，覆盖主 Agent HTTP 执行、权限、Provider、记忆输入、配置、审批续跑、Plan 写入和实际崩溃恢复。其中取消测试复现读取版本与后台更新竞争，按公开 CAS 契约重读版本后重试，未放宽服务版本校验。
- Ruff、三平台 mypy（240 源文件）、模块化/单文件 OpenAPI 等价校验和 wheel/源码包构建通过。本批未重复上一阶段的 889 项完整回归；实际子委托、父级权限和强制提及仍继续实施。
- 提交标题：`feat(core): bind custom main agents and enforce live permission ceilings`。

## 2026-09-08 · I12c 原生子 Agent 与父级执行边界

- 上一实现提交：`f95a8d0`；`6ff3281` 随后恢复 OpenAPI 原紧凑格式并验证语义等价，单文件保持 434 行。当前新增版本 11 的 delegate_task，复用原生 create_agent 调用级子图、官方 Saver 与工具节点并行，不引入 Deep Agents。
- 接受时冻结专业 Agent/模型/备用模型；实际子调用只接收具体任务与必要信息，独立消息和 Context 记录来源与用量。共享默认五个并发许可及全服务模型许可，V1 子 Agent 不委派下一层；无工具能力模型不接收工具 schema。
- 父/子冻结和实时权限共同约束派发。声明文件范围、整个副本 Shell 范围、保守文件操作串行、Plan 例外不转授与父级工具撤销均接入。后台进程等待自己的调用、禁止控制同 Run 的其他子进程；摘要和实际产物引用通过已有 Invocation/消息/事件接口读回。
- 先复现并修复三类恢复问题：在途子模型引用不再被源变更绕过 Provider 删除保护；取消续跑不再把旧审批 checkpoint 误读为新暂停；工具执行前先完整持久化模型消息，避免真实进程退出后丢失工具归属。worker_interrupted 子图尝试经显式恢复重开原 Invocation，不误当作已完成失败收据。
- 扩展 117 项回归中 116 项通过，连续执行暴露一项取消清理超时；修改嵌套任务的停止归属、合并重复停止请求，并保持 Process 清理任务不被等待方重复取消后，相关 13 项全部通过。随后执行/上下文/导出/实际崩溃及重复停止共 45 项通过。先前一次不带逐用例输出的回归长时间无进展，核对命令行后只结束该 pytest 进程，改用逐用例输出完成上述定位。
- 本批采用受影响集合，没有重复上一阶段 889 项完整套件。原生框架能力通过 docs-langchain/reference-langchain MCP 及实际框架测试交叉核对；真实模型账号、容器引擎和其他操作系统未声称联调完成。强制提及和 I13 阶段调度继续实施。
- 提交标题：`feat(core): execute native specialists with durable delegation and parent limits`。

## 2026-09-08 · I11d Windows 启动器归属竞态

- 上一提交：`2bd374b`。后续连续回归再次复现取消异常，发现仅收束协程不能解决 Windows 虚拟环境 python.exe 重定向器提前创建实际解释器的问题。显式延迟 Job 关联后，旧实现稳定出现“取消后仍写入文件”，证明存在真实进程归属缺口。
- guard 改由 sys.base_prefix 下的实际 python.exe 以隔离标准库模式启动；先关联该解释器，再通过私有管道放行用户命令。用户选择的命令与虚拟环境不变，缺少基础解释器直接失败。
- 原生执行器八项测试通过，覆盖延迟关联、标准流、退出码、环境过滤、停止/超时/取消、输出限额和拥有者崩溃。Python venv 与 Microsoft Job 规则已通过官方文档及 Microsoft Learn MCP 核对；没有以增加取消超时掩盖竞态。
- 本次只提交独立 guard 修复及对应测试/记录；强制提及与更早发出所属进程停止信号的调度改动仍在下一批验证。未运行全量，因为本修复局限于 guard 启动路径，已执行完整原生执行器相关集合。
- 提交标题：`fix(core): start Windows process guards with the base interpreter`。

## 2026-09-08 · I12d 强制提及与图片委派

- 上一提交：`ecd5677`。版本 12 在接受轮次时解析显式 Agent 引用和正文中的有效已知 @，拒绝越权/歧义引用，排除代码、引用、URL、邮箱及转义。外层 StateGraph 使用 Send 分派必需子任务，主模型不依赖工具调用能力；按原请求顺序持久汇总，再把报告及来源注入主模型 Context。
- 引导在新代次生效，按持久消息顺序读取；Overwrite 清理上一代次汇聚值，同代次中断恢复保留已完成分支。answer 的新委派字段明确拒绝，避免把请求静默当作问题答案；API/OpenAPI 已同步约束。
- 子 Agent 可显式接收当前会话/上下文且不晚于本 Run 的用户图片，保留 detail，校验真实格式、模型能力及展开字节限额；旧版本 11 工具参数不增加 images。模型不能通过猜测产物 ID 读取未引用或排队未来轮次中的图片。
- 连续取消回归除启动器问题外还暴露派发拒绝与取消的竞争：现在先向所属进程发出停止信号再等待图清理，最终状态按持久取消事实收束，不将停止后的模型拒绝误标为普通失败。临时诊断代码已移除。
- 强制分派/子委派/图片边界/原生执行器共 39 项通过；随后运行输入、提问、检查点、实际崩溃、Shell、进程/执行 API 共 74 项通过。图片字节限额用例最初被主模型不支持图片的前置条件挡住，已改为直接验证受控图片投影接口；没有为通过测试放宽模型能力校验。此前失败后仅重跑受影响集合，没有重复完整套件。
- Ruff、三平台 mypy（245 源文件）、284 个 JSON Schema 与模块化/分发 OpenAPI 一致性校验通过；wheel/源码包构建通过，单文件 OpenAPI 保持 434 行。运行时仍为 83 操作/65 路径；一般意图、规划与自动验证继续实施，不把本阶段当作整个服务交付。
- 提交标题：`feat(core): enforce user-directed specialist routing and image boundaries`。

## 2026-09-08 · D05 Plan 子 Agent 前置检查

- 上一提交：`146058d`。逐条核对 I13 阶段规则时发现，用户覆盖 Plan 的 sub_agents 后，可写子定义仍会进入其目录；此前虽能在写入时阻断效果，却未满足“启动前拒绝可写子 Agent”的已确认规则。
- 先用失败用例复现，再在冻结目录时排除可写子定义，并在子派发策略中再次校验。显式提及在创建 Run 前返回 403，不能通过自定义 Plan 覆盖扩大委派角色。
- 两项受影响 Plan 行为测试通过；未运行全量，因为只收紧已确认的 Plan 子定义资格，不改变其他模式的执行链。
- 提交标题：`fix(core): reject writable specialists during Plan admission`。

## 2026-09-08 · I13a 意图分析与规划路由

- 上一提交：`bd3bc83`。版本 13 接入独立原生结构化分类、可选模型及备用链、明确跳过原因、只规划和先规划后执行的 StateGraph 路由。规划使用受限文件工具视图，不扩大 Build/Plan 或子 Agent 权限。
- 当前轮次文本和已生效输入按持久顺序分类，图片仅表示数量，少量历史回复作为明确标记的摘录；实际输入与用量仍记录。分类 JSON 进入公开阶段结果，不污染普通助手对话。原生问题暂停恢复保留已完成分类。
- 设计升级 rc.15：146 操作、109 路径、286 模型；新增 PipelineSettings/IntentDecision 和阶段 details/intent。模块化 YAML 与 436 行 JSON 分发一致，两种 OpenAPI 标准验证通过；运行时仍为 83 操作、65 路径。
- 意图、规划、续跑、实际崩溃、Provider、Agent、记忆和配置的本轮定向回归 54 项通过；随后对这一批及此前累计运行时改动执行一次完整回归：948 通过、6 跳过、4 警告，耗时 22 分 41 秒。跳过包含依赖当前宿主能力或实际容器引擎的场景，不算已验收。阶段接入前后的 Ruff 与三平台 mypy（248 源文件）通过。
- 完整回归运行期间仅新增了独立的下一批验证模块，未修改被测运行时；这些新模块尚未接入，不包含在上述 954 个收集用例中。其调度与快照的 8 项定向测试已通过，后续继续接入真实执行和恢复，不提前勾选 I13 整项。
- 提交标题：`feat(core): route structured intent through native planning stages`。

## 2026-09-08 · I13b 验证、受限修复与持久证据

- 上一提交：`b009e6c`。版本 14 根据实际变更和项目检查配置调度原生验证图：tester 先完成，review/lint 随后通过 Send 并行。自动文档检查不强跑测试；检查引用仍受父子权限和实时禁用约束。
- 每份报告绑定受保护的文件快照和配置摘要，校验直接读取及所属 Process 收据，缺少证据不伪造成功。变化后标记 stale 并仅重跑失败或受影响项；命令依赖采用保守失效。默认最多三次修复，精确原始修改集合由工具强制约束，修复 Agent 不获得 Shell/网络/再次委派工具。
- 缺少前提、持续变化或达到次数时通过持久问题暂停，用户接受未完成项后生成只读汇总。已验证真实 Windows 命令审批续跑只派发一次；生成测试文件后暂停、恢复，测试文件仍不会被误纳入原始修复范围。
- 新增 Invocation.structured_result 和 PhaseSummary.generation，验证/修复轮次与引导代次分别保存。先复现并补齐 ToolStrategy 的原生确认消息；恢复检查还复现用户结束答复遗漏，已将实际答复和来源注入最终模型输入。修复测试最初未提供既有文件所需摘要，正确被 CAS 拒绝，测试补充摘要后验证真实范围边界，没有放宽写入检查。
- 验证图与实际快照的 8 项测试通过；接入运行链的 91 项回归通过，涵盖原生两种输出策略、子调用、强制提及、续跑、实际崩溃及 API。随后受影响的 41 项通过，答复保留复现修复和生成测试文件恢复各 1 项通过。没有重复刚完成的 948 项全量套件；本批使用直接受影响集合。
- Ruff、三平台 mypy（257 源文件）、289 个 Schema、两种 OpenAPI 标准验证和 wheel/源码包构建通过。设计 rc.16 保持 146 操作/109 路径，单文件规范为 439 行；运行时仍为 83 操作/65 路径。新增字段通过已有调用、阶段、历史和事件读回，不把这些数量当作其余接口已完成。
- 提交标题：`feat(core): verify changes with durable evidence and bounded native repairs`。

## 2026-09-08 · I14a 冻结消息分叉与独立工作副本

- 上一提交：`c0f72cd`。版本 15 与迁移 0022 增加文件操作代次、消息版本锚点和冻结预览；接入 previewFork/createFork/getSessionTree 三个操作。分叉创建独立 Session/Thread，复用持久 Job、内容存储和 Git worktree/快照 materialize，不克隆活动调用或审批。
- 预览冻结原始前缀及投影、上下文 epoch、具体文件边界和摘要，返回 manifest 下载链接。无工作区允许显式 null 文件边界，空有效前缀允许 null 投影边界。子会话保存原版本关联及保留依赖，部分输出和未闭合工具组不伪装为已完成模型输入。
- 文件操作开始时使当前精确关联失效；没有未决效果且采集代次一致时才重新建立关联。Git 快照保留捕获时的提交基点，原仓库之后新增提交不会改变分叉；独立文件副本及新 Run 实际上下文已验证。普通网络授权只有在环境不变、没有旧副本绑定且祖先链有效时继承，后续祖先撤销仍生效。
- 先复现并修复预览之后新增的父会话文件边界可能进入子会话的问题；只继承预览已列出的快照。额外校验所选快照摘要，消息关联按批次写入。测试初版的 Git 用例重复创建目录、基础 API 用例遗漏必填 execution_mode，修正夹具后通过，未改变生产验证规则。
- 文件操作/Shell/操作台账/副本的 46 项回归通过；分叉 API、边界、授权、Git 与新执行上下文共 14 项通过，快照摘要检查另 1 项通过。随后完整套件收集 984 项：976 通过、6 跳过、2 失败；失败来自审批专用模拟模型不能返回新验证阶段所需的结构化报告。该夹具显式关闭独立验证阶段后，相关 5 项通过，未重复全量。
- Ruff、三平台 mypy（267 源文件）、291 个 Schema、两份 OpenAPI 标准验证及 wheel/源码包构建通过。设计 rc.17 为 146 操作/109 路径/291 模型，分发 JSON 为 441 行；实际运行时为 86 操作/68 路径。文档同时保留原响应模型的前向兼容扩展规则。
- 历史 checkpoint 列表、replay 预检及原线程上的新 Run 回放仍继续实现；不把消息分叉当作历史执行现场恢复，I14 整项继续保持未完成。
- 提交标题：`feat(core): fork frozen history into isolated snapshot-backed sessions`。

## 2026-09-08 · I14b 根检查点目录与历史重放

- 上一提交：`fae2777`。迁移 0023 保存冻结恢复预览；实现既有 listCheckpoints、previewResume 和 resume 的 replay 分支。复用官方 Saver 公共接口及原生 Command，从根检查点派生同 Thread 的新 Run/Turn，保留原 Run 终态及历史记录。
- 预览返回完整 Operation 与 ChangeFile、配置和文件影响摘要、来源代次与有效期；接受和派发前复核当前副本，不回滚文件，不迁移旧问题答复或逐次审批。活动或排队执行需要先完成/取消，未知效果仍需核对。已接受 Run 保护原检查点及冻结预览，过期预览不改变排队内容。
- 重放输入排除后续原会话消息，实际 Context 增加 checkpoint_sources；空初始检查点结合轮次、代次及已应用输入重建。先复现时钟变动可能让之后的引导进入较早代次，再以业务代次和调用归属排除后续内容，向前/向后时钟场景均已通过。
- 运行恢复等 48 项回归通过；子调用、真实进程崩溃、验证及 Context 的 51 项中 50 通过，发现父取消后子调用仍为 running 的清理竞态。清理改为服务持有并等待完成，重复取消不会中断持久终态收束；原失败测试修复后通过，进一步 25 项清理/重放/子调用/验证恢复通过。
- 最终接口与完整副作用/文件差异结构核对后，14 项重放 HTTP 和执行测试通过。复用既有 previewResume 契约，不增加重复端点；设计 rc.18 仍为 146 操作/109 路径/291 模型，分发 JSON 保持 441 行。运行时为 88 操作/70 路径。
- Ruff、三平台 mypy（277 源文件）、源码语言/行数检查、两份 OpenAPI 标准校验与 wheel/源码包构建通过。本批运行直接受影响集合，没有重复上一批 984 项完整套件；真实外部服务、工作流调试和全量保留验收仍由后续任务承接。
- 提交标题：`feat(core): replay retained checkpoints with frozen impact previews`。

## 2026-09-08 · I17c 固定集合与未来上下文清空

- 上一提交：`f5f3d63`。迁移 0024 增加固定集合的独立修订和按 epoch 保存的选择，接入 getContextPins/setContextPins/clearContext。固定工具结果时补齐整个调用组；分叉截断的旧固定组明确列入排除清单，读取仍可使用。
- Context 使用会话内单调修订，避免新旧输入重复版本号导致错误 CAS。clear 返回 kind=projection 的空未来投影，GET 仍只返回实际 observed 记录；原始历史和记忆保留，已接受任务继续使用原 epoch。
- 活动工具轮次测试先复现旧 Run 后续消息被写入新 epoch，随后按 Invocation/Run 冻结配置选择入库 epoch；相关 27 项上下文回归通过。分叉中的未闭合固定组先复现读取失败，修复后相关用例通过。
- 因涉及公共消息入库、Context 与迁移，本批运行一次完整套件：1010 项中 1003 通过、6 跳过、1 超时，耗时 27 分 39 秒。超时发生在 expired-checkpoint 崩溃恢复测试的 8 秒新任务等待；未修改生产代码或放宽断言，单独复核通过。没有把首次全量结果写成全通过，也没有重复全量。
- 完整回归期间独立完成原生 SummarizationMiddleware 桥、20/50 用户轮次与 token 分区、完整产物引用的工具文本预览基础组件；这部分尚未接入自动模型调用或压缩预览。其框架与策略测试共 11 项通过，包括失败不产生占位摘要、完整工具组、实际预算缩短近期范围及恰好适配窗口的固定内容。
- Ruff、三平台 mypy、源码语言/行数检查、两份 OpenAPI 标准校验及 wheel/源码包构建通过。当前源码含上述独立基础模块共 289 文件；设计 rc.19 保持 146 操作/109 路径/291 模型，分发 JSON 为 441 行。实际运行时为 91 操作/72 路径。
- 自动摘要调用、持久压缩预览/应用、超限交互、完整来源与旧图片转换继续实施，I17 整项保持未完成。提交标题：`feat(core): add versioned pins and future-epoch context clearing`。


## 2026-09-08 · I17d 实际自动摘要与工具产物预览

- 上一提交：`30e2267`。运行版本 16 接入主/子 Agent 自动摘要、默认 2000 字符工具预览及完整产物，保留原始消息。用户轮次重排与工具组所有权检查修复已先复现；新模型状态通过原生 ExtendedModelResponse 更新。
- 摘要调用复用模型权限、原生重试/备用模型和实际用量记录，独立摘要模型可配置；单并发信号量的实际链路通过。分段摘要逐段记录实际引用来源，合并时联合来源，不把未注入的记忆算入摘要请求。检查点摘要产物可重新读回来源，新固定来源从原始版本展开。
- 本批最终定向回归 40 项通过，涵盖主运行、子 Agent、输入窗口、固定/clear、排序、摘要三种输出能力、分段、原生状态更新和工具预览。此前窗口/委派回归 25 项及恢复检查 2 项通过；工具产物测试初版使用了错误的 size_bytes 属性，改为实际 byte_length 后通过，未改生产行为迎合测试。
- Ruff、三平台 mypy（297 源文件）通过。设计 rc.20 新增 ContextSettings，为 146 操作、109 路径、292 模型，分发 JSON 为 442 行；运行时操作数量不变。手动预览/应用、跨 Run 摘要复用、超大历史装配、旧图片与完整来源图继续实施，不勾选 I17 整项。
- 本批运行直接受影响集合，未重复上批全量；上批完整套件的崩溃等待超时与不改代码的单项复跑结果仍保留在前一记录。真实在线 Provider、Docker 和其他系统验收仍未宣称完成。
- 提交标题：`feat(core): run native context summaries and preserve complete tool artifacts`。


## 2026-09-08 · I16d 官方 Store 语义索引

- 上一提交：`b3a8938`。D44 的服务级 embedding Provider 选择、独立索引摘要、官方 AsyncSqliteStore 正文 put/search、按需更新和候选事实重读已接入。用户/项目共享 Top-K，仅当前允许作用域参与查询；查询向量在单次请求内复用。
- 已验证索引与权威事实分离，检索期间删除不被网络等待阻塞，旧索引结果在返回前被排除；模型变更生成独立 namespace，不混用旧向量。显式关键词查询不派发 embedding。配置引用中的 embedding/提取/摘要 Provider 删除受依赖检查保护。
- 原生记忆回归 18 项通过，随后语义/检索/Context/Provider 的 39 项回归通过，新增边界最终 7 项通过。初版测试错误假定随机 ID 的索引建立顺序，改为验证完整输入集合；生产排序规则未修改。Ruff、类型检查和规范验证随本批完成；不重复上一批全量，使用直接受影响集合。
- 设计 rc.21 保持 146 操作、109 路径、292 模型；新增 MemorySettings.embedding_provider_ref 和 MemorySearchResult.usage。运行时操作数量仍为 91/72。自动提取、后台索引重建管理及陈旧投影物理清理继续实施，I16 整项仍未完成。
- 提交标题：`feat(core): retrieve semantic memories through the native SQLite Store`。


## 2026-09-08 · I16e 持久自动提取

- 上一提交：`f7d18ed`。新增原生后台结构化模型执行和自动提取 Job，成功任务与入队在同一事务内完成；按已保存消息版本增量去重，排队主任务优先完成。固定提取模型/备用模型、分段准备、持久结果复用和事实幂等写入已接入。
- 删除记忆增加来源标识抑制，自动写入不清除人工抑制；保留直接输入来源，以阻止同一旧来源的措辞改写复活。三次暂时失败通过所属会话的 Job 事件和可查询诊断呈现，权限/参数错误不盲目重试。
- 接入 listMemoryJobs 的 session_id/status 过滤与冻结分页；Job 结果包含实际/未知用量和诊断。已验证完整关闭再启动服务后恢复同一 Job，成功主任务未重放；不确定的前一次模型用量保留未知。
- 定向跨模块回归 46 项通过；随后三种原生输出、增量、长输入（2048/4096 窗口）、结果复用、删除来源抑制、配置依赖、过滤事件和实际服务重启共 12 项通过。Ruff 和三平台 mypy（301 源文件）通过。因本批修改 Run 完成、Job 调度及 Store 写入公共链路，已启动一次完整回归，结果待补记。
- 设计 rc.22 保持 146 操作、109 路径、292 模型；实际接口增为 92 操作、73 路径。知识替代、后台索引维护、记忆工具/命令仍继续实施，I16 整项不提前勾选。
- 预定提交标题：`feat(core): persist incremental memory extraction and source suppression`。

### I16e 全量回归与修复补记

- 一次完整回归收集 1050 项：1039 通过、6 跳过、5 失败，耗时 30 分 01 秒；未重复全量套件。随后定向修复与验证，不能将原始全量结果写成全部通过。
- 修复自动摘要错误地用最小备用模型窗口限制主模型：现在逐个当前实际候选判断，摘要默认模型也沿用当前候选及其后续备用链。原有小备用模型跳过测试先在全量中失败，修复后通过。
- 修复已分页或已有独立预览限额的工具结果被再次截断而破坏 JSON、丢失页边界：保留这些工具的原生结构；其他长 JSON 输出使用有效的预览信封。旧检查点中的已截断结构结果从所属会话的完整产物恢复。新增 JSON/旧预览恢复用例均先复现失败，再修复。
- 搜索超时用例的模拟进程改为已有 guard_interpreter 提供的基础 Python，避免 Windows 虚拟环境启动器另派生解释器后继承文件句柄；生产 ripgrep 仍是关闭预处理器的单进程调用。崩溃恢复用例不改生产代码先复跑通过；其健康新任务等待改为 20 秒，其他测试保持 8 秒默认，原状态/请求次数断言未放宽。
- 备用模型、网络、摘要、窗口与搜索相关 51 项通过；JSON 预览相关 19 项及完整产物恢复相关 27 项通过。窗口/结构修复按当前受影响模块验证，不把模拟传输视为真实外部服务验收。
- 全量运行期间新增的 Skill/AGENTS 独立解析模块尚未接入核心链路，不包含在这 1050 项中，其 11 项独立测试通过，将在下一批提交。

### I18a：Skill 文件、来源与管理接口

- 标准 frontmatter、兼容诊断、有界资源发现、来源覆盖和作用域 AGENTS 读取底座落地；新增六个既有设计操作，运行时达到 98 个操作、76 条路径。
- Skill 写入复用配置日志、版本和幂等；删除归档整个目录。先复现外部编辑导致待写入槽永久阻塞，再修复冲突释放，并验证归档后发布失败的恢复。
- `skills-recovery.log`：Skill/指令底座、管理与 Agent 接口 34 项通过；ruff 通过，mypy 检查 308 个源码文件通过。本次属于局部配置模块改动，未重复上一批完整套件。
- 同步任务清单和索引；实际 Skill 激活、模型来源注入及导入尚待后续，不将解析和 CRUD 计作 I18 全部完成。

### I18b：原生 Skill 激活与作用域指令

- 新 Run 冻结 Skill 定义，内置 Agent 使用有效目录；原生中间件先注入摘要，use_skill/read_file 加载正文和资源。激活进入原生状态，可从保存历史重建；clear 不继承上一轮激活。当前启禁/Agent 声明仍在派发前检查。
- 用户和工作副本 AGENTS.md 按目录作用域加载。新规则尚未呈现时受控文件写入暂缓，实际模型看到规则后重新执行；纯文本模型获得上下文但不注册工具。实际指令生成不可变 Artifact，Context 增加 Skill/指令来源。
- 先复现审计自定义字段泄漏至 Provider 内容块，再移至原生消息本地元数据；以正文摘要核对实际注入，保留记忆中间件透传。OpenAPI rc.23 两种形式标准校验通过，保持 146/109/292，分发 JSON 442 行。
- `skill-runtime-regression.log` 23 项通过；`skill-instruction-provenance.log` 13 项通过；`skill-lifecycle.log` 10 项通过；`instruction-text-model.log` 6 项通过；`skill-graph-integration.log` 子调用/强制提及/规划/摘要/clear/配置接口 68 项通过。ruff、三平台 mypy（310 源码文件）及离线 wheel/sdist 构建通过。按受影响模块验证，未重复上一批完整套件；真实 Provider 与其他平台执行仍未验收。
- 导入安装及 Plugin/MCP 联动继续实施，I18 总项保持未完成。

### I15d：分叉继承产物的受控读取

- 修复分叉历史已经保留附件引用，但 read_artifact 仍只检查原会话 ID、错误拒绝子会话读取的问题。先通过完整分叉 API 复现，再加入精确的 artifact/session 保留关系校验。
- 子会话可继续分页读取明确继承的文本；不能读取同一父会话中未继承的其他产物。导入包仍不能作为对话文本读取。
- `fork-artifact-fix.log`：分叉、继承读取与网络工具 18 项通过；ruff/mypy 通过。局部权限修复只运行受影响集合，未运行完整套件。

### I19a：MCP 原生持有连接与调用生命周期

- 复核 docs-langchain/reference-langchain 和已安装 MCPAdapter，使用单一持有任务进入/退出原生连接；排队调用捕获各自上下文，不因不同调用任务丢失 LangGraph interrupt。
- 验证跨任务连接复用、在途取消、排队拒绝、连接建立中关闭、目录限额和现代 InputRequiredResult 询问/Command 恢复。旧式 ctx.elicit 服务端推送在现代协议中明确拒绝，已记录差异，未伪装成通用支持。
- `mcp-lifecycle.log` 真实进程内 FastMCP 与框架契约 10 项通过；ruff/mypy（311 源码文件）通过。此底座尚未接入服务 API 与真实外部传输，本次只运行受影响模块，未运行完整套件。

### I19b：MCP 服务器配置与管理接口

- 五个管理操作接入既有设计路径；mcpServers 兼容读取、显式传输、默认禁用、用户/项目覆盖、重命名稳定 ID、源文件摘要、CAS、幂等和发布中断恢复均落地。创建未知本机命令仍是配置写入，不执行或探测该命令。
- 环境/认证引用、JSON 重复键、URL/HTTP 头及 PKCE 校验；外部源错误与修复反映在 health。配置保存和实际连接授权保持独立。
- `mcp-management.log` 28 项通过；`mcp-catalog-integration.log` 27 项通过；`mcp-reference-validation.log` 20 项通过；三平台 mypy（316 源码文件）、ruff 及源码行数检查通过。局部配置与连接模块采用定向集合，未运行完整套件。
- 顺带补齐 Agent effective_tools 中 use_skill 注册状态：先复现其已可执行但目录仍遗漏的问题，再修复并通过 16 项 Agent API 回归（`skill-catalog-fix.log`）。
- 运行时达到 103 操作/78 路径；设计 rc.23 仍为 146/109/292。连接资源、认证、工具审批与实际 Run 接入仍继续实施。

### I08f / I19c：后台审批交接与真实 stdio 关闭

- Job 审批等待持久化并释放 lease；审批决定原子排回同一 Job，提前批准不会多派线程，多审批等待全部批准。调度时排除仍在收尾的相同 Job ID。Run 原有续跑回调保留，并增加 Job 决定路由。
- `job-approval-integration.log`：30 项后台/Run 审批、Job 核对恢复及调度通过。
- 真实 Python stdio 服务先复现适配器退出后 keep_alive 进程残留，修复为官方 Client.close 完整释放。另先复现适配器构造失败导致启动等待不结束，再纳入统一异常释放。`mcp-complete-lifecycle.log` 9 项通过，含真实 Windows stdio；聚合客户端要求按服务器分别持有。
- ruff、mypy（317 源码文件）及三平台静态检查通过；本批采用受影响集合，未重复完整套件。MCP 连接资源/认证及安装业务处理器仍继续实施。

### 后台审批引用读回补记

- 先复现 Job 的 approval_ids 未记录已创建审批，随后在创建审批的同一事务中更新 Job 版本、关联 IDs 与事件。已解决的审批仍可通过这些关联回查历史。
- `job-approval-ids-fix.log`：18 项 Job/Run 审批回归通过；ruff/mypy 通过，未运行完整套件。

### I19d：原生传输构造与实时凭据

- HTTP/stdio/SSE 显式构造；HTTP 每请求重新授权及解析 Credential/环境引用，撤销后零新增远端请求，禁止跨来源派发、协议路由头覆盖和隐式重定向。isolated/OAuth 缺少受管执行入口时明确拒绝，不静默使用宿主或明文 token 存储。
- MCPAdapter 客户端加官方 as_langchain_tool 在单次目录发现中保留输出 Schema；官方参考 MCP 已核验该公开转换函数。
- `mcp-transport-validation.log` 18 项通过，包含 FastMCP ASGI 原生 HTTP 协议栈和真实 Windows stdio。凭据撤销在 SDK 层呈现连接关闭错误，断言同时证明没有发送请求，不把库错误类型误写成直接的业务异常。
- ruff、三平台 mypy（318 源码文件）通过；运行时仍为 103 操作/78 路径。本次只运行传输受影响集合，未运行完整套件；连接资源、OAuth、SSE 长连接与容器整合继续实施。

### I19e：持久 MCP 连接与工具目录确认

- 迁移 0025、连接/目录五个 API、会话与服务器唯一资源、后台启动 Job 及审批接入；未批准前无网络请求。关闭待审任务、关闭/禁用连接、服务器删除依赖保护和目录变化撤销确认已验证。
- 预检在启动记账前完成；启动之后的未知结果阻止新连接绕过核对。已核对成功的历史启动返回 disconnected，不重建句柄；仅未执行者可在同 Job 中恢复。真实后台调度测试覆盖从 HTTP 创建、审批、发现、确认工具到关闭。
- 修复真实失败路径中 SDK 重复报告原连接异常导致关闭阶段再次失败：保持启动错误可见，同时完成底层传输释放。API 与原生传输组合 `mcp-managed-integration.log` 26 项通过；`mcp-final-integration.log` MCP/Job/迁移/调度 32 项通过；`mcp-reconciliation.log` 后续三项通过；`mcp-definition-final.log` 22 项通过；后台自动执行单项通过。
- ruff、三平台 mypy（323 源码文件）、源码 1500 行限制检查、离线 wheel/sdist 构建通过。OpenAPI rc.24 YAML/JSON 及全部 Schema 验证通过：146 操作、109 路径、293 模型，分发 JSON 443 行；运行时 108 操作/81 路径。
- 按本批受影响模块验证，未重复完整套件。Agent MCP 工具派发、询问桥接、OAuth、隔离/SSE 和异常资源恢复仍未完成，继续实施。

### I19f：主 Agent MCP 执行、协议请求持久化与原生询问

- Run 配置版本 18 冻结目录/来源，稳定函数别名和显式选择器，当前 Agent/工具/目录/上下文/审批在每个协议请求前复核；子 Agent 不注册 MCP。原生结果持久产物支持跨轮及固定来源恢复。
- 官方 MCP 文档/源码确认中断恢复会从首轮重发；在公开 Client.session 调用边界保存每轮 Operation 和结果，保持官方转换与 interrupt，实现接受/拒绝/取消回答而不重发已确认轮次。持久 RunQuestion 和输入 API 复用已有恢复队列，JSON 回答校验拒绝歧义与外部 Schema 请求。
- `mcp-agent-integration.log` 56 项通过；`mcp-context-integration.log` 44 项通过。表单本地引用先在 `mcp-form-repro.log` 复现 1 失败/7 通过，再修复 Schema 根作用域。
- ruff、三平台 mypy（329 源码文件）、源码行数检查及 `mcp-agent-build.log` wheel/sdist 构建通过；运行时仍 108 操作/81 路径。按影响范围运行测试，未重复完整套件。懒连接、OAuth、隔离/SSE、目录实时通知及完整重启验收仍继续实施。
- 后续 `mcp-effect-failures.log` 两项通过：模拟远端已执行但响应丢失时，仅记录一次请求并进入未知结果核对；Plan 不暴露缺少只读声明的工具。

### I25d：MCP 检查点与问题落库之间的恢复间隙

- 先模拟原生 MCP 检查点完成后、RunQuestion 写入前工作线程中断，复现 Run 一直停留 recovery_required。恢复流程现在识别原生 MCP 中断，按同一稳定 ID/Schema 重建问题并回到 waiting_input。
- 普通请求仍仅允许运行中提问；经检查点身份验证的启动恢复使用独立内部标志。存在未知效果时不补建可继续执行的等待状态，格式不兼容的单个运行也不阻止其他运行恢复。
- `mcp-question-gap-fix.log`：MCP 主调用/三种回答/跨轮/响应丢失/Plan 与执行恢复共 18 项通过。ruff/mypy 通过；只运行受影响集合，未运行完整套件。

### I19g：OAuth 原生存储与凭据刷新边界

- 迁移 0026、MCP SDK TokenStorage、精确服务器配置绑定；客户端注册密钥与 token 均存加密 Credential，原始绑定表不保存密钥。增加版本化密文替换，环境引用不可写，撤销与替换竞争后保持撤销。
- 到期时间保存为绝对时间。`oauth-storage.log` 首次 17 通过、1 失败，复现原生 Provider 初始化未将已存到期时间恢复进运行 context；补充公开 context 到期适配后，`oauth-expiry-fix.log` 5 项通过，`oauth-rotation.log` 4 项通过。
- 这是 OAuth 存储与 SDK 接入底座；授权 API、回调、运行时共享刷新与生命周期仍继续实施。本批按影响范围验证，没有运行完整套件。

### I19h：OAuth API、原生协议握手与实际连接刷新

- 三个授权/回调 API、稳定回调别名及独立 state、DCR/PKCE/issuer 原生校验、配置化有效期和并发上限、既有 Client/传输目标检查接入；动态服务器状态、停服恢复、禁用/删除依赖和仅重命名保留事务。
- 令牌用于实际 FastMCP 协议连接；强制到期只刷新一次，保留省略的 refresh token/scope，撤销后零新增外发请求。显式环境令牌无需钥匙环；互动授权在外发前检查加密设施。显式端点支持无元数据的预注册客户端，并拒绝 URL 中的秘密及安全参数覆盖。
- 先复现长内部幂等键导致注册失败、仅重命名取消授权、删除遗漏待授权依赖，再修复并验证。`oauth-integration.log` 32 项通过；`oauth-final-runtime.log` 32 项通过；改为原生 MCP 握手触发授权后的 `oauth-native-handshake.log` 15 项通过；`oauth-storage-edges.log` 7 项、`oauth-body-limits.log` 2 项通过。
- 直接锁定 MCP SDK 2.1.1，uv.lock/requirements.lock.txt 同步。OpenAPI rc.25 补充 callback_url、iss 和 MCP 事件资源引用；设计仍 146 操作/109 路径/293 模型，运行时 111 操作/84 路径。本批只运行受影响集合，未运行完整套件；其余交付与真实外部账户验收继续实施。
- 最终静态检查：ruff、Windows/Linux/macOS 的 mypy（339 源码文件）通过；OAuth 原生握手改动后的 wheel/sdist、OpenAPI YAML/JSON 与全部 Schema 均复核。未运行完整套件。

### I19i：legacy SSE 真实回环验证

- 原生 FastMCP SSE 服务与服务持有的本机 TCP 监听器验证连接复用、头传递、取消及完整关闭；通过真实 SSE 完成显式端点 OAuth/PKCE，令牌只交换一次。
- `mcp-sse-complete.log` 3 项通过，ruff 通过；本批只新增传输验收测试和文档，未运行完整套件。无新增协议实现，外部部署及其他操作系统验收继续保留。

### I24a：工作流运行与持久输入恢复

- 精确版本 Run 接受入口复用原会话队列、历史和幂等事务；新增无模型配置路径，保留继承模型的必要校验。
- 原生图使用统一运行时长、取消、检查点和执行记录；工作流中断映射到持久结构化问题，答案与重启恢复沿原执行线继续，成功输出仅保存一次。
- `workflow-runs-lifecycle.log` 4 项 HTTP 测试通过，覆盖审批回答、非法答案、完整重启/重复提交和取消后队列继续；`workflow-run-regression.log` 23 项通过。ruff 和 mypy（364 源码文件）通过；按影响范围测试，未运行完整套件。调试、引导代次衔接和其余任务继续实施。

### I24b：工作流调试和可恢复 State 编辑

- 五个调试 API，独立 CAS 断点、原生 super-step、显式子图检查与断点、公开 State 投影及类型化分支。工作流根 Invocation 声明实际 state/node_breakpoints 能力。
- 0029 迁移记录断点及编辑准备日志。通过原生 aupdate_state 和编辑标识跨连接恢复，禁止准备期间续跑，旧检查点仍可读取；失败节点替代不绕过审批或作废并行问题。
- `workflow-debug-regression.log` 34 项通过，`workflow-debug-final.log` 6 项通过，`workflow-debug-parallel.log` 1 项通过。ruff、Windows/Linux/macOS mypy（370 文件）通过。运行时 OpenAPI 126 操作/94 路径；未运行完整套件，继续剩余能力及最终验收。

### I24c：原生工作流节点事件

- 使用公开 StreamTransformer 的 tasks 模式与 before_builtins 钩子，投影真实根/显式子图节点进度；不将 Agent 内部模型任务投影成工作流节点。工作流恢复时按原生任务和状态去重，根检查点完成记录可补齐完成事件。
- 事件存储故障进入 recovery_required；确认检查点后可继续并保留唯一完成事件。先复现调试暂停过早公开导致旧 continuation 尚未消费的竞态，再把 paused 发布移到执行记录和续跑记录封存之后。
- `workflow-events-regression.log` 首轮 28 通过、1 个单步竞态失败；`workflow-events-recovery-fix.log` 修复后的单步及新增存储故障恢复共 2 项通过。此前根/子图事件与 SSE 载荷验证通过。按影响范围测试，未运行完整套件。
- OpenAPI rc.26 新增 workflow.node 的两个模型，设计为 146 操作/109 路径/295 模型；YAML/JSON 已同步，运行时接口数量不变。

### I24d：会话转工作流草案

- conversion 的 conversation 来源返回持久 Job，冻结消息边界/来源/模型配置，原生结构化模型生成 YAML 后执行完整本地校验，不自动保存资源或运行。Job 事件带来源会话，结果准备记录支持重新领取时复用。
- 首次测试复现嵌套 Job 文档丢失 from/$defs 序列化别名，修复后 `workflow-draft-serialization.log` 35 项通过。`workflow-drafting-regression.log` 26 项通过、1 个测试使用错误方法名；更正为公开 claim_next 后 `workflow-draft-reclaim.log` 1 项通过。覆盖边界冻结、code 拒绝、幂等、来源保护、用量、记忆及原生图兼容。
- OpenAPI 的 WorkflowConversionJobResult 补充 usage，202 响应已进入运行时规范。未运行完整套件，继续未完成任务。

### I21a：服务与工作区配置 API

- 四个设置 API，来源合并、独立配置视图/0030 迁移、嵌套字段保留、版本/幂等和原子文件恢复。工作区默认 Agent 在会话未明确 mode 时使用，Origin 文件配置也经过本机范围校验。
- 进程资源需要重启时明确返回诊断；单个工作区写入无法恢复不阻止服务设置及其他作用域。配置读写保留原文件其他节。
- `settings-lifecycle.log` 8 项通过，`settings-origins.log` 2 项通过，`settings-scope-recovery.log` 2 项通过，`settings-regression.log` 73 项通过。工作区底表字段读取错误已在相应用例中复现并修复；未运行完整套件。运行时 130 操作/96 路径。

### I05b：终止 Run 显式重试

- 同一 Turn 保留历史并创建新 Run/线程，retry_of_run_id 关联来源；模式与模型可覆盖，原始 checkpoint 不复制。工作流重试复用固定版本绑定，生成新的流程状态与审批问题。
- 接受前及事务内检查来源归属、终止状态、会话空闲和未知效果；复用统一配置准备、入队与幂等事务。记录用户明确发起的重试动作，保留旧结果作为上下文证据。
- `run-retries-regression.log` 25 项通过，来源资格预检调整后 `run-retry-admission.log` 补充验证。未运行完整套件，继续未完成工作。

### I24e：根工作流的主对话可见性

- 先复现 workflow 根结果被当作子 Agent 消息过滤，导致后续模型输入遗漏。现在依据 parent_id 与 subagent 类型识别嵌套执行；根 workflow 保留为主对话，真正的子执行继续隔离。
- 同步上下文、固定消息、导出、分叉、重放和记忆提取的来源筛选。默认导出不再遗漏根结果，也不把根工作流放进子 Agent 摘要。
- `workflow-root-context-fix.log` 1 项 HTTP 链路通过；`workflow-root-visibility-regression.log` 29 项导出/固定/记忆/分叉/重放回归通过。ruff/mypy 通过，未运行完整套件。


## 2026-09-15：AlephantAI 与发布收尾

2026-09-15 I07m3u：AlephantAI 原生 SDK、42 包 Windows 完整锁已安装；15 项原生/HTTP 场景和 22 项目录/契约回归通过。目录 62 available / 21 pending、49 SDK、65 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

继续执行 RLS01–RLS04；完整发布验收尚未完成，当前不更新为可发布。实际账号、容器与平台项目见[用户验收](user-acceptance.md)。本阶段只运行受影响测试，最终全量按固定清单分组执行。


## 2026-09-15：KServe 与 Parallel 原生接入

2026-09-15 I07m3v：KServe 与 Parallel 原生接入。30 项原生/HTTP、32 项参数/来源/版本和 22 项目录契约回归通过。 目录 64 available / 19 pending、51 SDK、67 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

复用固定原生请求构造与受控 OpenAI SSE 解析，完整保留图片、工具、公开 reasoning、原始用量和 Parallel 来源信息。KServe 固定 openai_chat 并使用根下 /v1，不自动探测或回落张量协议；Parallel 端点可能忽略参数，不承诺服务端硬上限。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 19 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[KServe 与 Parallel 原生接入](kserve-parallel-sdk.md)。


## 2026-09-15：PredictionGuard 原生参数与完整流式接入

2026-09-15 I07m3w：PredictionGuard 原生参数与完整流式接入。32 项原生/HTTP/参数/用量/版本场景和 24 项目录与共享适配回归通过。 目录 65 available / 18 pending、52 SDK、68 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatPredictionGuard 原生模型类与参数构造，复用受控 OpenAI 兼容传输补齐上游图片、工具和用量缺口。输出上限映射 max_completion_tokens，禁止构造时探测和 SDK 图片下载，官方 /models 可读；未新增 API 字段。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 18 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[PredictionGuard 原生参数与完整流式接入](predictionguard-sdk.md)。


## 2026-09-15：Xinference 远端原生客户端接入

2026-09-15 I07m3x：Xinference 远端原生客户端接入。31 项原生/HTTP/参数/版本场景和 22 项目录契约回归通过。 目录 66 available / 17 pending、53 SDK、69 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 xinference-client 原生 Chat handle 与 SSE 解码，明确 model UID、服务根和受控 HTTP，不构造集群发现客户端。49 包锁只安装客户端，不安装服务器/权重。复现并修复未读错误响应覆盖 HTTP 分类，7 项错误边界单独复验通过。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 17 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Xinference 远端原生客户端接入](xinference-sdk.md)。


## 2026-09-16：Diffbot RAG Chat 原生接入

2026-09-16 I07m3y：Diffbot RAG Chat 原生接入。31 项原生/HTTP/参数/用量/版本场景和 22 项目录契约回归通过。 目录 67 available / 16 pending、54 SDK、70 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatDiffbot 与固定原生 RAG payload 构造，受控兼容客户端补齐模型选择、结构化消息和完整流投影。默认根来自已安装 diffbot-python 常量，不开启知识图谱/抓取管理 API。实际模型能力与端点支持仍须在线核实。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 16 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Diffbot RAG Chat 原生接入](diffbot-sdk.md)。


## 2026-09-16：SeekrFlow 原生请求与模型列表

2026-09-16 I07m3z：SeekrFlow 原生请求与模型列表。31 项原生/HTTP/参数/版本、5 项专用列表和 33 项模型发现/目录契约回归通过。 目录 68 available / 15 pending、55 SDK、71 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 seekrai 的请求构造和 SSE 行解析，修正旧 LangChain 输入与工具/图片丢失路径。核心按原生契约发送原始 Authorization key；聊天 /inference/chat/completions，列表 /flow/pt-models，禁止管理写入。61 包锁已安装，实际账号能力仍需验收。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 15 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[SeekrFlow 原生请求与模型列表](seekrflow-sdk.md)。


## 2026-09-16：安装器修复

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

见[固定安装工具链](installer-toolchain.md)。未运行完整服务套件；剩余 15 项原生接入、最终联合回归和发布验证继续。


## 2026-09-16：Azure AI 当前原生类接入

2026-09-16 I07m3aa：Azure AI 当前原生类接入。35 项原生/HTTP/参数/版本/结构化流场景和 22 项目录契约回归通过。 目录 69 available / 14 pending、56 SDK、72 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

目录历史类名在固定发行包中映射到 AzureAIOpenAIApiChatModel；使用当前官方 OpenAI API 类、明确资源端点和受控客户端，不依赖已退役 Inference SDK。72 包锁已安装，普通和结构化流均保留原始用量；自动 Entra 获取/刷新与项目管理仍未接入。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 14 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Azure AI 当前原生类接入](azure-ai-sdk.md)。


## 2026-09-16：Databricks 明确端点原生接入

2026-09-16 I07m3ab：Databricks 明确端点原生接入。33 项原生/HTTP/参数/版本/工作区隔离场景和 22 项目录契约回归通过。 目录 70 available / 13 pending、57 SDK、73 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用 ChatDatabricks 的原生输入构造和受控 OpenAI 客户端，model 指定实际 serving endpoint，base_url 明确给出工作区 serving-endpoints 根。保留标准消息、公开 custom_outputs 和原始用量；不初始化默认 WorkspaceClient 或自动 OAuth/网关切换。155 包完整锁已安装。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 13 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Databricks 明确端点原生接入](databricks-sdk.md)。


## 2026-09-16：Abso 明确双模型路由

2026-09-16 I07m3ac：Abso 明确双模型路由。24 项原生/HTTP/路由/用量/版本场景及 22 项目录契约回归通过。 目录 71 available / 12 pending、58 SDK、74 条目/协议组合；API rc.57 新增 AbsoOptions；151 操作/113 路径不变，306 Schema。

保留原生消息转换，接通明确 fast_model/slow_model、受控异步完整响应、图片/工具/思考/结构化输入和原始用量。40 包完整锁已安装；新增路由参与项目激活和运行冻结。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 12 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Abso 明确双模型路由](abso-sdk.md)。


## 2026-09-16：Contextual 原生 Generate 接入

2026-09-16 I07m3ad：Contextual 原生 Generate 接入。18 项原生/HTTP/版本/自定义端点场景及 22 项目录契约回归通过。 目录 72 available / 11 pending、59 SDK、75 条目/协议组合；API rc.58 新增 contextual_generate；151 操作/113 路径/306 Schema 不变。

接通原生异步 Generate、系统指令/完整历史、完整响应及未知用量；41 包完整锁已安装。官方接口与用户声明的扩展能力分开说明，模型发现明确返回不支持。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 11 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Contextual 原生 Generate 接入](contextual-sdk.md)。


## 2026-09-16：RunPod 原生队列端点接入

2026-09-16 I07m3ae：RunPod 原生队列端点接入。27 项原生/HTTP/版本/任务边界场景及 22 项目录契约回归通过。 目录 73 available / 10 pending、60 SDK、76 条目/协议组合；API rc.59 新增 runpod_jobs；151 操作/113 路径/306 Schema 不变。

接通原生输入构造、一次提交/同任务轮询、完整结果投影与核心取消；41 包完整锁已安装。未知用量不按字符估算，未确认远端取消记录诊断；真实 Worker 能力由用户配置。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 10 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[RunPod 原生队列端点接入](runpod-sdk.md)。


## 2026-09-16：Kinetica 原生 SQLAssist 接入

2026-09-16 I07m3af：Kinetica 原生 SQLAssist 接入。11 项原生/HTTP/版本场景、14 项协议/错误回归及 22 项目录契约回归通过。 目录 74 available / 9 pending、61 SDK、77 条目/协议组合；API rc.60 新增 kinetica_sql；151 操作/113 路径/306 Schema 不变。

复用原生消息转换和双层 SQLAssist 响应封装，明确端点/Bearer 凭据；52 包完整锁已安装。不隐式读取数据库 context 或执行 SQL，未知用量不补零，扩展能力按实际服务器声明。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 9 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Kinetica 原生 SQLAssist 接入](kinetica-sdk.md)。


## 2026-09-16：Vertex Gemini/Anthropic 明确云目标接入

2026-09-16 I07m3ag：Vertex Gemini/Anthropic 明确云目标接入。22 项原生场景、19 项 HTTP/协议/错误/版本回归及 22 项目录契约回归通过。 目录 76 available / 7 pending、63 SDK、79 条目/协议组合；API rc.61 新增 VertexOptions 和两个协议；151 操作/113 路径不变，307 Schema。

接通两个原生入口、项目/区域/API 版本冻结与受控 Bearer、思考签名/公开思考/实际用量；两份 72 包完整锁已安装。Gemini 不删除思考签名，Anthropic 使用原生标准块转换；自动 ADC 和管理目录仍独立待办。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 7 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Vertex Gemini/Anthropic 明确云目标接入](vertex-sdk.md)。


## 2026-09-16：Bedrock 原生 Converse 接入

2026-09-16 I07m3ah：Bedrock 原生 Converse 接入。17 项原生/错误场景、5 项 HTTP/协议/版本回归及 22 项目录契约回归通过。 目录 77 available / 6 pending、64 SDK、80 条目/协议组合；API rc.62 新增 BedrockOptions 和协议；151 操作/113 路径不变，308 Schema。

接通原生 Converse 消息/Schema 与 Boto 二进制事件流，受控 API Key、明确区域、ARN/基础模型提示；46 包完整锁已安装。不隐式创建管理客户端，不按未知模型名降级为非流式，自动 AWS 身份仍独立待办。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 6 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Bedrock 原生 Converse 接入](bedrock-sdk.md)。


## I27e：受控源码构建

2026-09-16 I27e：显式 SDK 源码构建已完成。锁 1.1 明确 source_builds/build_requirements，来源和构建工具使用完整哈希；旧 1.0 行为/引用不变。43 项不同定向验证通过，64 个旧 SDK 引用保持有效；三个 IBM COS 2.14.3 源码包已实际构建，Watsonx 的 54 个运行依赖通过 pip check 和原生导入。目录仍为 77 available / 6 pending；HTTP API rc.62、151/113/308 不变。Watsonx 推理与最终发布验收继续实施。

详见[源码构建](source-builds.md)。该阶段没有运行完整测试套件，开发范围为安装/解析模块；最终统一回归仍由 RLS02 承接。


## 2026-09-16：Watsonx 原生接入与 IAM 认证

2026-09-16 I07m3ai：Watsonx 原生接入与 IAM 认证。14 项原生/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景及 22 项目录契约回归通过。 目录 78 available / 5 pending、65 SDK、81 条目/协议组合；API rc.63 新增 WatsonxOptions 和协议；151 操作/113 路径不变，309 Schema。

接通基础模型和部署端点，原生消息/工具、图片、思考强度及 SSE；核心服务换取并缓存短期 IAM token，凭据变更重新校验。54 个运行依赖与独立构建工具锁已安装，基础模型目录按明确操作发现，部署 ID 手动配置。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 5 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Watsonx 原生接入与 IAM 认证](watsonx-sdk.md)。


## 2026-09-16：OCI 原生推理与独立签名

2026-09-16 I07m3aj：OCI 原生推理与独立签名。18 项原生/签名/错误/Schema 场景、8 项配置/API 场景及 22 项目录契约回归通过。 目录 80 available / 3 pending、67 SDK、83 条目/协议组合；API rc.64 新增 OCIOptions 和两种协议；151 操作/113 路径不变，310 Schema。

两个 OCI 条目复用原生消息、工具和 Schema 转换；独立认证进程使用官方 Signer 签署原始请求字节，支持 JSON API Key、安全令牌及显式配置文件。两份 67 包依赖锁已安装，推理 worker 不接收私钥，不隐式加载 ADS 或管理目录。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 3 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[OCI 原生推理与独立签名](oci-sdk.md)。


## 2026-09-16：Apple 本机模型与外部工具执行桥接

2026-09-16 I07m3ak：Apple 本机模型与外部工具执行桥接。9 项适配层场景、5 项配置/平台场景及 22 项目录契约回归通过；Mac 原生运行待用户实机验收。 目录 81 available / 2 pending、68 SDK、84 条目/协议组合；API rc.65 新增本机协议与 URI；151 操作/113 路径/310 Schema 不变。

接通本机 system 模型；完整历史显式编码，工具选择使用受限 JSON，工具执行留在核心。35 包 macOS arm64 哈希锁已解析，当前 Windows 未安装或运行 Apple 原生框架，不能写成实机通过。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 2 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Apple 本机模型与外部工具执行桥接](apple-sdk.md)。


## 2026-09-16：Kalibr 与 SpendGuard 包装型 Provider

2026-09-16 I07m3al：Kalibr 与 SpendGuard 包装型 Provider。5 项 Kalibr 原生场景、4 项已安装 SpendGuard SDK/Sidecar 方法替身场景、5 项冻结解析场景、3 项 HTTP 场景及 22 项目录契约回归通过。 目录 83 available / 0 pending、70 SDK、86 条目/协议组合；API rc.66 新增包装选项和两种协议；151 操作/113 路径不变，312 Schema。

补齐两种包装型接入，底层模型从已配置引用冻结，逐次独立授权，原始图片/工具/强度/用量通过核心原生模型传递；活动 Job/Run 与当前配置均保护叶子 Provider 引用。禁止路由方扩展目标或工具，Sidecar 变更决策不会绕过核心权限。两份 59/46 包锁已安装。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 0 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Kalibr 与 SpendGuard 包装型 Provider](model-wrappers.md)。


## 2026-09-16：原生云身份

2026-09-16 I07m3am：原生云身份获取与刷新完成；50 项针对性验证通过。API rc.67，151 操作/113 路径/313 Schema；83 项目录接入不变。真实账号与托管环境验收交由用户执行，最终完整回归和发布包检查继续。

见[实现与身份模式](cloud-identity.md)。


## 2026-09-16：候选包与验收交接

2026-09-16 RLS03/RLS04：准备 0.1.0rc1 候选版；Windows 全新环境安装 123 个发行包且依赖检查通过，69 个 SDK 环境依赖检查通过。留存 0.1.0.dev0 wheel 创建真实工作区/会话/Store 记忆后升级，完成 HTTP、重启及 backup/validate/restore/activate 演练。源码包可独立重建 wheel，核对 630 项源码/数据/原生资产和 70 份 SDK 锁。新增 UA01–UA13 手册、83 项真实 Provider 矩阵及第三方来源记录。完整固定清单回归仍在执行；用户实机/账号验收未标通过。


## 2026-09-16：发布候选收尾

2026-09-16 RLS02–RLS04 收尾：固定清单 3,442 项全部执行，合并结果 3,434 通过、8 项环境跳过；另新增 OpenAPI YAML/JSON 契约测试 1 项通过，共 3,435 个不同场景通过。无未执行项、无重复计数的基线场景、无未解决失败。组合执行的一项 5 秒等待超时已单独复核通过；首次失败和复核都保留，不写成一次零失败运行。

Windows 干净安装、旧版本升级、恢复、源码包重建和安装后 worker/ripgrep 验证已完成；维护者按 UA01–UA13 验收适用环境并确认发布。当前没有已知待开发的 V1 代码项，没有变更原定 V2/UI 范围，也没有实际向外部平台发布。


## 2026-09-19：ST01–ST03 首条消息创建与自动标题

按用户要求废除公共空会话创建方式：POST sessions 必须带首条 input，禁止 title，返回 SessionStarted 中的 session/run/title_usage。先用 LangChain 原生 create_agent/结构化输出生成标题，再原子保存会话、首条消息、Turn、queued Run、副本准备任务和幂等响应。标题失败/取消不留空会话；成功幂等重放不重复调用。标题调用不启用业务工具、项目/记忆注入或远程 tracing。框架证据和边界见[首条消息设计](session-start.md)。

已有测试需要预置历史会话时，改用明确的内部种子帮助函数；没有注册测试兼容 HTTP 路由。公共旧正文由独立 HTTP 测试确认拒绝。评测工具改为一次提交首条消息，记录 session_request_key 与独立标题用量；不再承诺工作副本核验早于模型执行。CoreService 外的 StudioClient 尚须迁移，不在本轮代码范围内。

19 个新增首条消息场景均已分批定向验证；另 34 项资源历史、评测和契约相关验证通过（与新场景含重叠，不相加宣称独立总数）。两处边界修复先复现失败再通过：显式关闭标题远程 tracing、拒绝 Unicode 换行标题。完整源码 mypy（545 文件）、ruff、314 个 Schema、设计/运行时 OpenAPI、两个 HTTP 示例及修改文档本地文件链接检查通过。

完整回归仍在进行：单进程内存增长到约 5 GiB 后停止，保留已确认的前 360 项成功；剩余固定清单分组续跑，不重新执行整套测试、不将中断前未确认项算通过。最终结果在下一条记录补全。本阶段提交标题为 `feat(core)!: create titled sessions from first messages`；无数据库迁移、无真实付费模型请求、未重新构建或替换旧 rc2 发布包。


## 2026-09-19：ST04 契约与完整回归收尾

源代码提交 `252bf8b74c9e734d9f7e594ea3cd11def5ff3a98` 完成验收。固定清单 **3,502 个不同用例：3,494 通过、8 环境跳过、0 失败/错误**。先保留初始进程已确认的前 360 项，再将剩余 3,142 项分为 53 个独立进程组（每组最多 60 项、两个组并行）续跑；各组均正常结束，清单、JUnit 数量及去重汇总一致。中断前额外打印的未纳入前缀结果不重复计数。因共享接受逻辑和多模块测试准备方式变更而执行完整清单，没有重跑整套测试。

运行命令基于 `.venv/Scripts/python.exe -m pytest -q`，SDK 集成显式使用已安装的 `ZEEK_TEST_SDK_DATA`；续跑按固定 node ID 分组并输出 JUnit。原始过程日志和清单位于本机 仓库根目录 `.dev/core-service/{logs,reports}/imported/tmp/st-batches/`，临时调度脚本已删除，不作为项目工具留下。首条消息的 19 个场景包含在最终清单中，不额外累加早期定向次数。

| 未执行的环境验收 | 数量 | 原因与后续 |
|---|---:|---|
| `tests/integrations/test_container_external.py` | 4 | 未指定 `ZEEK_TEST_SANDBOX_IMAGE` 对应的已安装不可变 Linux 镜像；按 UA03 在实际容器环境补验 |
| `test_file_reads` / `test_workspace_capture` / `test_permissions` 中符号链接场景 | 4 | Windows 当前权限不能创建测试符号链接；在具备权限的环境补验 |

API 规范为 rc.68，151 操作/113 路径/314 Schema；旧 SessionCreate 从公共契约移除。设计/运行时 OpenAPI 校验、YAML/JSON 一致性、Schema 和示例校验、静态类型、lint 及代码文件行数检查通过。任务清单 ST01–ST04 全部完成；能力清单、迁移文档、调用示例和人工验收步骤已同步。没有数据库迁移，也没有额外待实现的本次 CoreService 功能。StudioClient 须按新版请求/响应迁移；真实模型标题质量按用户安排验收。旧 rc2 产物和其历史验收记录保留，本轮没有重新发布安装包。


## 2026-09-19：STA 首轮优先与异步标题

用户报告首条消息无回复及标题生成慢。原服务已停止、无 run_id，用户授权按代码检查。已先用阻塞标题模型的测试复现：rc.68 在标题返回前不创建 Run，慢标题会挡住 Agent 首轮。未复现接受后的消息丢失；正常首轮、工作副本就绪后执行、历史落库和 Run SSE 晚订阅补发均通过本地测试，不将其等同于确认原现场根因。

改为同一事务接受 Session、原始首条消息、Run 与持久 session_title Job，201 不再等待标题模型；临时标题取首条文本摘要。标题 Job 等首轮结束或让出人工处理后领取，等待不占 worker/模型额度，即使总模型并发为 1 也优先执行本轮。后台成功后原子更新 Session、Job 与事件；失败只记录 Job 诊断，不影响首轮，支持中断恢复和显式重试。手动改名在事务中留下保护标记，避免后台覆盖，包括相同文本的改名；尚未开始时可直接跳过模型调用。沿用 LangChain StructuredJobModel 与原生结构化输出，不引入新框架或依赖。

SessionStarted 增加 title_job_id；接受时 title_usage 为 unavailable/null，最终用量在 Job.result.usage。新增 GET sessions/{session_id}/title-job，丢失创建响应后仍可发现标题任务；无任务历史会话返回 404。复用 job.status / configuration.changed；客户端不能在 run.finished 后停止所有标题观察。API rc.69：152 操作、114 路径、315 Schema，无数据库结构迁移；兼容性、能力清单、OpenAPI、API 模型/参考与验收示例同步。评测工具记录标题 Job ID，不等待标题完成才评分。

验证去重后 **114 项通过，无失败/跳过**：首条消息/标题 25 项，Job 调度与恢复、Provider 依赖、评测和契约 52 项，SSE/Run/工作副本关联回归 37 项。分批原始输出为 22、2、52、38、4 个通过（包含已统计的重复元数据/契约检查，不直接相加）。初始失败复现日志保留，修复后通过；没有重复整套测试。因变更集中于标题 Job 与创建契约，运行受影响的定向集合，未重新运行 3,500 余项全量测试。

mypy 检查 547 个源码文件通过，ruff、设计与运行时 OpenAPI、315 个 Schema、示例、模块化 YAML/JSON 一致性及修改文档本地文件链接检查通过。没有使用真实付费模型，真实标题质量仍由用户验收。实现/记录提交标题：`fix(core): prioritize first replies and generate session titles asynchronously`。所有改动限于 CoreService，没有修改客户端工作区内容。


## 2026-09-19 · RLC01–RLC05 工作区与会话生命周期

实现工作区归档/恢复与逻辑删除，删除工作区级联逻辑删除所属会话；单独会话删除立即隐藏并接受 session_delete Job，清理私有消息版本、索引、上下文/运行记录、原生 LangGraph checkpoints/writes、无剩余引用附件及托管工作副本。保留共享分叉历史、文件快照与原目录，支持同一路径重新登记；升级到 0034 前自动备份并验证外键。

清理计划与数据库变更持久化后，再清理文件与框架检查点；失败 Job 使用既有恢复入口。读写门禁覆盖 HTTP、Run 和 Job 执行，等待期间查询/取消可通行，防止未登记的共享 blob 被回收。工作区级任务的未知 Operation 也阻止删除；此分支先用失败测试复现，再修正。SSE 非法作用域继续返回原 400，删除状态过滤不改变参数校验顺序。

API rc.70：154 操作、114 路径、316 Schema。新增两个 DELETE；WorkspacePatch 支持 archived，列表支持 deleted 维护过滤；生命周期字段、新 Job 联合分支、分页失效、旧创建幂等响应 410 和数据库回退影响都已写入[兼容性文档](../api/breaking-changes.md)。能力清单末尾已追加本次变更，Provider 目录未改变。

验证为 **134 项不同定向场景，全部通过，无遗留失败或跳过**。包括 14 项会话/工作区生命周期、1 项旧库迁移、2 项托管文件/Git 清理场景，以及 117 项既有会话、分叉、Job、执行、字段契约、数据库恢复、checkpoint 取消、SSE 与 OpenAPI 回归。测试开发中的失败仅重跑失败项；没有运行完整测试套件。

全量 ruff、mypy 通过；模块化规范与紧凑 JSON 一致，OpenAPI 和全部 316 Schema 校验通过，154 个 operationId/方法/路径与运行时一致，4,922 个本地文档路径有效。源代码文件均不超过 1,500 行，改动仅位于 CoreService。Windows 临时 Git 仓库确认只注销托管 worktree 并保留原文件；真实用户数据未执行删除。旧 rc2 发布包未重建或替换。

提交标题：`feat(core): add workspace archive and durable session deletion`。本记录与实现同次提交，可按标题定位。

## 2026-09-19：Build 内部规划阶段错误声明 Plan 模式

用户反馈选择 Build 后助手仍称自己处于 Plan，并要求再次切换。真实持久记录显示本轮冻结配置为 Build，意图为 `code_change` 且 `needs_plan=true`，规划已完成并进入执行；规划文件有成功写入回执。代码确认内部 planner 使用固定 `system_prompt("plan")`，将临时工具限制错误描述为本轮模式，并要求等待切换。先新增真实模型请求回归确认旧实现失败，再使 planner 使用 `configuration.policy_mode`，显式区分内部规划阶段和用户模式；Build 主指令同时明确覆盖旧助手消息中的 Plan 声明。

不修改模式接受/冻结、意图分类、LangGraph 路由、规划写入权限或 HTTP/SSE 结构。实际 Plan 仍等待明确切换 Build；已接受和排队的 Run 不因会话默认模式变化而改写。文件写入仍通过原有回执和 Artifact 保留证据；计划位于托管副本，客户端应通过公开接口展示。本次没有写入用户真实数据，也没有重新执行用户任务。

验证命令：`.venv/Scripts/python.exe -m pytest tests/runtime/test_planning_mode.py tests/runtime/test_intent_pipeline.py tests/runtime/test_configuration_continuation.py -q`，**22 项通过**。覆盖 Build/Plan 模型输入、只规划写入范围、先规划后执行、提问续跑，以及审批/重启/排队的冻结配置边界。受影响 Python 文件 `ruff check` 和 `ruff format --check` 通过；因改动集中于规划系统指令，未运行全量套件。提交待本批次统一处理。

## 2026-09-19：意图分析输出预算耗尽（rc.71）

用户提供 `run_e895818b5e5a4f1580fa52ce2cfaa379` 及客户端 `Graph execution failed.` 截图。真实 Run 的意图分析请求冻结输出上限为 512，Provider 回报输出恰为 512 token，只有推理内容，没有结构化 JSON 决策，原生结构化解析失败后尚未进入本轮执行。模型配置的输出上限较大不会覆盖独立意图预算；现场并非再次误入 Plan 模式。

意图默认输出上限修正为 4096，仍使用 `min(意图预算, 候选模型上限)`；不更改用户/项目显式配置、不增加自动请求重试、不修改旧 Run 冻结配置、不绕过结构化结果校验。API rc.71 同步默认值，154 操作/114 路径/316 Schema 不变，无数据库迁移。新一轮读取当前配置；恢复旧 Run 仍保留原预算。现场用户配置没有显式 pipeline 项，重启新版并提交新轮次后采用新默认值。

Run、图 Attempt 和阶段错误统一使用安全诊断：区分结构化响应无效、多结果及明确截断；意图阶段还记录阶段预算，并在网关报告正常停止、但用量已达到所有候选上限且没有合法决策时说明预算耗尽。不将异常原文、模型正文或 Provider 敏感元数据填入错误字段；公开内容仍沿原有内容记录保存，未知异常保留通用兜底。

默认预算回归先确认旧 512 预算下 Run 失败，再修改默认值；诊断回归先确认两项泛化错误失败。最终37个不同定向用例通过：预算/意图路由/冻结配置23项、诊断与Driver13项、OpenAPI一致性1项。预算测试中两项夹具最初未使用异步响应函数，修正后只重跑失败项并通过；后续复核覆盖新的意图阶段诊断传播。单文件OpenAPI标准校验、设计/运行时默认值比对、受影响源码ruff/格式和mypy通过。仅执行受影响范围，没有运行全量套件、调用真实付费模型或自动重试用户任务。

## 2026-09-19：继承模型输出预算与继续计划路由（rc.72）

根据用户的额度依据问题核对 Claude Code、Cline、OpenCode 官方资料，结论不是竞品无限制，而是本项目意图阶段 512/4096 未经过兼容性基准验证。取消默认额外额度，省略/null 使用模型自身 max_output_tokens；显式正整数与模型上限取小，不再固定最大4096，旧 Run/用户配置原样保留。公开服务设置支持显式设16000后用null清除；154操作/114路径/316Schema不变，无数据库迁移。完整分类及证据见[限制依据](limits-and-budgets.md)。

只读核对新截图所在 Run，needs_plan=false 被 moderate 复杂度覆盖，导致重复规划和实现文件拒写。IntentDecision.plan_first 现在尊重 needs_plan，复杂度不再覆盖；intent=plan、需要规划的新变更及真实 Plan 权限继续保留。Shell 的其他权限拒绝未被绕过，未重试真实用户任务。

3项回归先失败：默认预算仍被限4096、显式16000配置拒绝、已有计划仍进入planner。修正后预算/路由15项、规划模式/冻结续跑及公开设置13项、OpenAPI一致性1项，共29个不同定向用例通过。受影响源码ruff/格式、mypy通过；未运行全量套件，测试集中于修改的配置、模型请求和图路由。两端通过公开API与生成契约协作，没有新增跨端内部调用。

## 2026-09-19：Shell能力声明与流式消息封存修复

只读核对run_48ded1a6d4a44598a19b69ead12db2b8：全局/工作区max_level=full，而Build与tester为workspace_full；初次委派writable_paths=[]，后续为["."]。前者没有整份副本执行范围，后者仍不满足本机Shell的Agent/父Agent上限。没有进程回执，不应把这些拒绝称为测试执行失败。没有修改真实权限配置或重试用户任务；修改入口与清理语义见[专项说明](shell-permissions.md)。

新增统一Shell权限诊断：模型请求省略已知被硬上限/委派范围禁止的run_shell，并注入可读原因，Context记录shell_unavailable；实际工具执行继续重新校验冻结与实时权限、后端、Run状态等，未削弱审批或委派隔离。

最后一个模型Attempt已成功、消息已completed，但子图/Run随后报The model message is already sealed。两项回归分别复现缓冲增量残留在最终消息封存之后，以及并发收尾在消息追加途中封存。GraphEventProjection统一锁定消费/flush/finalize，先排空缓冲再封存，已流式输出不重复追加全文。MessageStreams的不可变终态保护保持原样。

4项新增服务回归先失败，修复后全部通过；本批共58个不同定向用例：投影/能力/流式图12项，Shell/委派/验证/工具消息28项，项目上下文与窗口18项。受影响源码及测试ruff、格式与4个源码文件mypy通过。未跑完整套件，验证集中于修改路径及共享中间件的上下文影响；未调用真实付费模型。HTTP/SSE结构仍为rc.72，无数据库迁移。

## 2026-09-20：直接工作区执行（rc.73）

用户要求取消工作副本，并核实旧文件位置与权限档位。新建 WorkspaceFileService 绑定注册原目录，只记录基线快照；Agent 文件、计划、Shell 和 Git 均使用原工作区，保留当前分支。生产应用使用新服务，旧目录实现只用于已有任务和历史恢复。

同一工作区不同会话排队；捕获/Git/历史应用与活动 Run、进程及未知效果互斥。旧会话下一轮前比较基线、历史目录与原目录；已恢复改动才切换绑定，冲突返回两个目录及路径，不自动覆盖。删除会话只清理服务管理的数据。直接工作区禁止重新应用冻结提案；分叉仅复制对话历史，file_snapshot_ref=null，共享当前文件。

API rc.73 新增 WorkingCopy.storage_mode，保留公开兼容标识和路径，154操作/114路径/316 Schema；没有新增前后端内部调用或数据库表迁移。权限档位、Plan/Build范围和本机Shell逐次审批不变。语义见[专项说明](direct-workspace.md)。

新的目录绑定、共享执行与旧会话衔接回归先失败后修复；13项直接工作区/API/真实文件工具/审批后Shell/Git定向用例通过；原有受影响API批次59项在13个旧行为断言更新后全部通过。完整服务端回归与最终交付检查正在收尾，后续仅复跑失败项。

WS01追加：只读Git最初仅接受detached linked worktree，新回归复现普通工作区Git简报缺失。现在支持普通仓库与已有工作树的本地分支/packed refs，查询仍使用受控临时Git配置与索引，读取前后核对原元数据；直接工具回执scope=workspace并带当前branch。两个简报场景及一个真实Agent status/diff/log场景通过，原索引逐字不变。

完整回归同时发现旧生命周期门禁将空ID误报404；跳过空标识的可见性查询，交由原路由返回422，已有非空未知/删除资源仍隐藏。相应用例先失败后修复通过。索引范围测试改用真实可见工作区，确保检验scope校验，而不是先被既有的不存在资源404拦截；业务实现未放宽。

单进程回归因测试夹具的gc.collect累积开销在439个已完成用例后停止。保留已完成结果，只继续固定清单的3120个剩余用例；被中断的最后一个夹具单独重新完成。未重新启动整套回归，失败用例只做定向复跑。完整清单3559项，加Git读取3项、目录缺失1项和直接评分2项，共3565个不同场景；最终结果待收尾记录。

WS01回归追加：工作流Job的target可以是graph/yaml字符串，既有可见性检查错误地将其当成对象，导致GET Job报500；现只遍历对象型嵌套归属，同时保留顶层会话/工作区校验。两个现有失败场景复跑通过。关闭执行器的转换测试补建真实会话，避免被不存在资源的404提前拦截。

评测HTTP运行器也移除“必须独立副本”的假设：storage_mode=workspace时严格绑定本次新建的评测目录，对照内存里的固定题目清单限制改动，并继续保护用户笔记、公共测试和评分期间的源文件。报告记录storage_mode，直接工作区的original_unchanged为null；旧服务兼容路径仍检查原始目录不变。真实服务问候案例与评分模块13项通过（使用替身模型，不代表真实模型质量）。另有工作区被移走时返回明确409的回归先失败后通过。

WS01导出检查：公开workspace-bundle.schema.json漏同步已有Session/Workspace生命周期字段，导致真实导出包不能通过发布的Schema。同步这两个定义后，带编辑审批的导出包验证通过；未改变归档格式版本或放宽additionalProperties。

WS01最终验证：固定3559项清单全部处理，追加6项新回归，汇总 **2479个不同场景通过、1086项按环境条件跳过、0项未解决失败**。9个初次失败分别针对旧流程断言、夹具前置数据、空ID、Job目标类型、评测目录假设和发布Schema完成修复/定向复测；没有重跑完整清单。跳过主要来自未配置的原生SDK专用测试环境，另有平台/外部环境条件，不等于这些接入完成实机验证。全部改动Python通过ruff/格式/mypy；单文件OpenAPI标准校验通过，模块化契约一致性在清单内通过。

实际旧任务的10个源码、测试和计划文件已在确认无活动Run且目标为空后复制回用户注册原目录，逐文件SHA-256一致，原历史目录保留；没有修改真实权限或重试模型任务。服务端独立提交，客户端仅依据公开HTTP/SSE与storage_mode更新界面，交付包结果在StudioClient/docs/release-artifacts.md记录。


## 2026-09-20：SP01 会话权限与执行响应

权限迁移至 Session.permission_level（rc.74、数据库0035），POST默认workspace_full，PATCH支持当前活动Run即时修改。主/子Agent、MCP、工作流、文件/Shell/Git/记忆等派发读取当前会话授权，模型工具列表随之更新；保留角色、Plan、委派范围与专用操作规则。历史内置执行角色的旧默认上限不再阻止会话提升权限。导入会话初始化为独立只读，分叉复制当前选择后互不联动。

模型、原生SDK及HTTP客户端冷初始化移出事件循环，保留资源所有权和关闭。首发持久化耗时约0.30秒的记录不能证明用户全部等待时间来自持久化；新增冷初始化阻塞复现测试，修复后后台初始化期间其他异步工作可以继续。验证暂停提供明确原因、决策标记和结束选项。

定向范围共228个不同场景最终通过，覆盖首发、权限、主/子Agent、工作流/MCP、外部读写、Shell、迁移/分叉、验证图及三类模型协议。已有6项断言/兼容失败分别处理会话权限入口替代旧内置上限，以及无工作区旧会话误用工作区自动授权层；失败后仅复跑对应场景。额外复现并修复历史内置祖先默认值阻挡权限提升。新增缺陷/功能测试均先确认失败，再实施修复。Ruff、类型检查及公开契约同步通过。未再次运行完整项目套件，真实Provider账号延迟、容器实机环境不由替身模型测试代表。

服务端与客户端分别提交，客户端仅通过公开Session/Invocation/Message HTTP资源和SSE工作；完整行为见[会话权限](session-permissions.md)。

## 2026-09-20：SM01 会话模型思考强度

SessionFromMessage、Session与SessionPatch增加可选reasoning_effort。首轮和之后接受的运行从会话偏好构造主模型Profile副本，复用既有Provider强度映射与能力校验；共享Provider定义保持原样。null继承模型默认；当前运行和已排队运行继续使用接受时冻结值，Context记录实际值。分叉复制会话设置，导入随原有模型引用一起清除偏好。

数据库0036为旧会话新增可空列，保留模式、模型和权限；公开API升级rc.75，154操作/114路径/316模型。同步创建/PATCH/读取Schema与工作区导出包Schema，新增字段对严格客户端和回滚的影响已记录。

五项新增主路径先失败再实现；迁移/分叉/导出及现有首轮、模型强度、冻结配置、导入回归合计64个不同场景通过。首次分叉测试缺少共享fixture导入，修复后定向复跑通过；首轮测试等待实际模型进入后再读取ETag，避免把执行器正常版本推进误判为保存失败。Ruff、11个受影响源码文件类型检查（修正一个JsonValue列表类型后定向复查）及YAML/JSON标准校验通过。未跑全量套件；本次验证使用临时数据库与替身HTTP模型，不修改用户运行或调用付费Provider。

服务端独立提交，客户端通过公开HTTP/SSE和Tauri Channel对接，完整语义见[会话模型设置](session-model-settings.md)。

## 2026-09-22：普通实机会话的消息完成与验证基线修复

在NewTes真实开发会话中定位两处服务问题。末条主模型尝试成功后，消息仍保持streaming直到验证结束，实际延迟约2分21秒；根因是原生message-finish先于模型完成回调时，没有第二次封存触发。现通过两个完成信号会合，在投影锁内排空缓冲并封存，模型回调先释放自身锁，保留晚到增量保护。流式投影/原生协议12项、工具消息/验证图14项，共26项通过；新增反向时序复现先失败后修复。

同一Run普通steer进入generation 2后，新文件树被当作验证基线，generation 1的18次成功文件操作因而得到original_paths=[]。现恢复身份匹配、已确认根检查点中的原始Run基线；保留实际修改，排除净还原路径，独立新Run重新开始。验证报告及进程收据仍保持代次隔离，不复用旧验证通过结果。保留/还原两个实际文件回归先失败后修复；基线身份7项、steer2项、验证pipeline5项、恢复1项、快照1项、continuation4项，共20项通过。

两项修复合计46个不同定向场景通过，Ruff/格式检查及5个受影响源码文件Mypy通过。没有修改公共HTTP/SSE Schema、API rc.75或权限策略，没有新增额度/循环次数限制；未重复全量服务测试。实机运行最终以succeeded结束并如实保留未执行Shell验证的限制，修复后的打包与客户端复核由Studio交付记录承接。

## 2026-10-08：FW01 LangChain / LangGraph 升级与适配

定向升级 LangChain 1.4.3、langchain-core 1.6.7、LangGraph 1.2.14、langgraph-sdk 0.4.6、langchain-openai 1.6.7、langchain-anthropic 1.7.5；同步 uv 与发行锁，保留 Python、SQLite 包和供应商独立环境原有锁。

接入并行中断状态修复与原生工作流回答格式，保留服务端校验。补齐 LangChain 为无效工具调用生成的错误结果记录，保存原始参数及完整调用组，恢复下一轮上下文，不虚构工具执行。旧检查点实际升级恢复通过；216 个不同服务端场景与 4 项打包测试通过，首次失败的环境原因、旧夹具修正及定向复测见[依赖验证记录](dependency-validation.md)。567 模块 Mypy、Ruff、依赖和客户端契约检查通过。

公共 API 仍为 rc.75，没有数据库迁移或前后端内部依赖。内置服务与 Windows 安装包已更新；未重跑全量套件或调用真实付费 Provider。

## 2026-10-09：WL01 工作区目录状态与重新关联

新增服务端目录状态查询及版本化重新关联，API rc.76，156操作／116路径／318模型，无数据库迁移。目录不存在、拒绝访问、身份更换与无法确认分别返回状态，保留历史；既有轮次及首条消息在目录失效时拒绝启动。重新关联保留工作区身份、会话和历史快照，更新直接目录绑定，检查版本、活动／未知操作、重复目录及服务存储边界。首次消息准备期间发生关联变更也会拒绝旧配置提交。详见[目录状态说明](workspace-availability.md)。

11项新增API场景覆盖历史保留、首发、关联／重放、版本和活动冲突、已搬走的其他工作区目录、目录身份、权限与未知结果；相关会话准入、生命周期、直接工作区、运行时及公开契约共68个不同场景最终通过。初始两项旧测试位于仓库下的临时目录，被Git向上发现误判为仓库，移到独立临时目录复测通过；另两项文件写入因沙箱拒绝NTFS硬链接进入恢复状态，正常宿主权限复测通过，未改动文件执行逻辑。新增缺陷均先失败再修复，后续仅复跑失败项。

Ruff／格式和类型检查通过。按目录状态、关联和受影响执行入口定向验证，未运行全量套件；所有测试使用临时目录及替身模型，没有修改用户工作区、删除用户历史或调用付费Provider。客户端由公开HTTP/SSE读取状态，保留前后端分离。

## 2026-10-12：SK01 无效技能来源隔离

修复一个共享技能格式不受支持导致首发消息被整个目录校验拒绝的问题。无效来源只阻止当前作用域同名、同级及低优先级技能进入有效目录；有效全局来源继续正常发布，避免其他工作区可用性及版本受到影响。整体目录扫描失败仍拒绝解析，严格格式校验与诊断保留，不增加旧格式兼容。

65项定向回归、Ruff、格式、Mypy和随包源码一致性检查通过。精确首发复现与工作区版本污染均先失败后修复；最终实机读取当前用户目录返回200、7个有效技能。公开接口和数据库格式不变，未重复全量测试。详见[技能来源](skills.md)。


## 2026-10-13 — S106 消息固定能力移除

按用户确认完整移除消息固定的客户端和服务端能力，数据库 current-3 要求干净数据目录，无旧格式兼容；契约 rc.81 移除两个接口与两个模型。当前用户输入、完整工具组、不可变摘要来源、历史、分叉和回放保护仍保留。详见[上下文控制](context-controls.md)及[Shell 错误排查](task-effect-investigation.md)。

## 2026-10-13 — SH01 并行命令和启动边界

主 Agent 可在子任务运行时执行隔离副本命令，并受控写回精确声明的主 Agent 文件。保持任务内固定归属、完整审批、全部文件写前校验、未知效果恢复和模式安全切换；原命令和写回分别保存回执，恢复不重复执行。命令输出完整捕获，不能借忽略规则隐藏越界修改，已发布的忽略文件仍进入后续快照和分叉。

PowerShell 业务脚本执行前先做无业务效果的隔离启动探测；直接 program/argv 调用避开不需要的 Shell。实机多个 PowerShell 版本仍受映射盘初始化问题影响，未扩展整盘权限或静默转宿主。外部程序仅获其可执行文件读取授权，不能顺带读取同目录其他文件。UltraBuild 默认并发容量仍为 5，模型可见实际容量，提示词鼓励及早并行派发独立任务。

相关运行、恢复、权限、并发与原生隔离定向测试通过，客户端 20 项命令展示测试通过；服务端 601 个源文件类型检查、lint、变更文件格式检查和前端构建通过。未运行全量套件；一项 Windows 符号链接测试因权限跳过。详细行为、证据及限制见[并行命令说明](concurrent-commands.md)。公共 API／数据库格式未改变，无数据重置或旧格式适配。

## 2026-10-13 — 源码目录扁平化

706 个受版本控制的包文件（其中 602 个 Python 模块）直接移至 `src/`，逐文件 SHA-256 与移动前一致。通过 Setuptools `package-dir` 保持统一的 `zeekagent` 包命名空间，开发可编辑安装、CLI、资源读取和 wheel 使用同一包定义。同步 MANIFEST、Ruff 本项目包识别、Mypy 按安装包检查、SDK 测试与客户端打包路径；独立 SDK 探测直接加载工作进程模块，与生产工作进程的依赖隔离方式一致。

112 项现有定向测试覆盖服务初始化、HTTP 契约、技能发现与运行时加载、模型通信、SDK 环境、原生进程、沙箱 CLI 和框架恢复契约；全部通过。4,070 项测试成功收集，未执行全量套件；本次服务代码内容未变，按目录、安装和资源访问边界验证。另用已有隔离 SDK 解释器执行当前源码的 SpendGuard 四种结果及云身份刷新探测，5 项通过，网络使用既有模拟响应。

Ruff、Mypy 检查通过；从源码包构建的 wheel 与原源码包均完整包含相同的 706 个包文件，五份原生可执行资源保留执行权限。153 个更新后的源码文档链接可解析。开发环境已重新安装，移除的目录和生成缓存未保留为转发层；项目结构和开发命令见[维护说明](../../../docs/project-structure.md)与 [README](../../README.md)。临时证据位于忽略目录 `.dev/core-service/reports/src-layout/`。
