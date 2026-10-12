# CoreService 文档索引

[当前项目结构](../../docs/project-structure.md) · [开发产物目录](../../docs/development-artifacts.md)

> 当前格式规则已按用户确认更新：不维护发布前历史兼容。参见[清理说明](implementation/pre-release-cleanup.md)；本文带日期的旧实施记录保留作过程记录。

当前目录状态：[工作区目录失效、历史保留与重新关联（rc.76）](implementation/workspace-availability.md)。状态由服务端主机检查；失效目录不自动创建，恢复或明确关联后才能继续执行。

当前文件执行方式：[直接使用工作区文件（rc.73）](implementation/direct-workspace.md)。旧文档中的独立工作副本流程属于历史设计；当前不转换或加载旧私有副本。

流式存储：[消息版本与搜索去重](implementation/stream-storage.md)。未引用的流式消息只保留最新持久状态，封存及冻结版本继续保留；数据库使用current-2格式，不转换旧数据。

当前会话权限：[会话独立权限与即时生效（rc.74）](implementation/session-permissions.md)。在输入框修改权限，适用于活动运行后续工具调用。

当前模型设置：[会话独立思考强度（rc.75）](implementation/session-model-settings.md)。在新轮次生效，保留模型默认值和已接受运行的冻结配置。

当前增强：[编码行为与上下文](implementation/coding-context.md) · [编码评测操作手册](implementation/coding-evaluation.md)。

当前 Build 执行：[v38 49分钟运行专项分析与优化](implementation/build-efficiency-v38.md)。基础机制见[v36工作区命令与批量编辑](implementation/build-efficiency.md)，格式失败处理见[验证报告恢复](implementation/verification-report-recovery.md)。默认直接实现，保留真实测试和独立验证；工作区外命令按具体操作申请授权。

新模式：[v40 任务边界与安全交接](implementation/build-modes-v40.md)。UltraBuild 动态协调 developer；DeepBuild 由主 Agent实施，辅助任务按需调查和验证。当前任务切换保留进度及原负责人，独立任务可以重新分工。设计依据：[用户确认的最终设计](architecture/build-modes-design.md)、[Deep Agents 评估](architecture/deepbuild-deepagents-evaluation.md)、[开发协作专项](architecture/developer-multi-agent-design.md)。[v39 实施说明](implementation/build-modes-v39.md)保留为历史记录。

UltraBuild 异步扩展：[v41 服务托管的子任务](implementation/ultrabuild-async-v41.md) · [任务与定向消息 API（rc.79）](api/async-agent-tasks.md)。同步／异步共用持久任务，主图内部等待由子任务事件唤醒，运行中消息在安全边界投递；固定文件归属、真实验证和安全切换继续生效。

并行命令：[主 Agent 独立副本执行、精确文件写回与 PowerShell 启动预检](implementation/concurrent-commands.md)。保留任务文件归属、恢复和最终整合验证，UltraBuild 显示实际并发容量并主动派发独立任务。

后续必需能力：[microVM 沙箱支持规划](architecture/microvm-sandbox-roadmap.md)。用户于 2026-10-12 确认后续必须支持，当前暂缓，不启动原型或编码；候选项目、工作量及验收要求已记录，选型和交付版本待定，见任务清单 MV01。

发布候选入口：[0.1.0rc2 编码能力增强](release/rc2.md) · [0.1.0rc1 历史材料](release/README.md)。

本目录包含 ZeekAgent 核心服务的需求、架构设计、API 规范与框架能力核验记录，不包含 UI 客户端。

用户已于 2026-09-06 明确授权开始服务实现。D01–D74 及配套契约作为实现基线，进度见 [实现任务清单](implementation/task-list.md) 和 [实施记录](implementation/progress.md)。当前功能、全部 API 和内置 Provider 见[当前能力清单](implementation/current-capabilities.md)。设计与运行时操作目录已对齐；具体实现、环境就绪与发布验收范围仍须分别核对。

| 专项文档 | 内容 |
|---|---|
| [用户执行的发布验收](implementation/user-acceptance.md) | 实机、真实账号、容器、钥匙环与结果记录要求 |
| [固定依赖安装工具链](implementation/installer-toolchain.md) | pip 版本、独立环境安装与 extras 兼容修复 |
| [SDK 源码构建](implementation/source-builds.md) | 显式来源/构建锁、旧引用兼容与真实 IBM 安装证据 |

## 1. 快速入口与阅读顺序

| 阅读目的 | 建议顺序 |
|---|---|
| 了解当前服务能做什么 | [当前能力、全部 API 与内置 Provider](implementation/current-capabilities.md) |
| 首条消息创建会话 | [自动标题、原子首轮与客户端迁移](implementation/session-start.md) |
| 查看实现任务与提交进度 | [任务清单](implementation/task-list.md) → [实施记录](implementation/progress.md) |
| 归档、删除与物理清理 | [工作区与会话生命周期](implementation/resource-lifecycle.md) |
| 审阅完整方案 | [架构总览](architecture/architecture-design.md) → [已确认决策](architecture/architecture-decisions.md) → [需求覆盖矩阵](requirements/requirements-coverage.md) |
| 了解原始需求及范围变化 | [功能设计蓝图](requirements/pre-design.md) → [已确认决策](architecture/architecture-decisions.md) → [需求覆盖矩阵](requirements/requirements-coverage.md) |
| 准备实现核心服务 | [技术栈](architecture/technical-stack.md) → [架构总览](architecture/architecture-design.md) → [运行契约](architecture/api-runtime-contract.md) → [存储与工作流契约](architecture/storage-workflow-contract.md) |
| 检查 API 升级兼容性 | [破坏性变更记录](api/breaking-changes.md) → [OpenAPI 使用说明](api/openapi/README.md) |
| 对接 HTTP 与 SSE 接口 | [API 参考](api/api-reference.md) → [数据模型](api/api-models.md) → [SSE 事件](api/api-events.md) → [OpenAPI 使用说明](api/openapi/README.md) |
| 导入接口工具或分发规范 | 使用 [OpenAPI 单文件 JSON](api/openapi/openapi.json)；维护时从 [OpenAPI YAML](api/openapi/openapi.yaml) 及其分片开始 |
| 核查框架支持与验证边界 | [LangGraph 能力核验](references/langgraph-capability-audit.md) → [LangChain 集成核验](references/langchain-integrations-audit.md) → [API 规范验证记录](api/openapi/validation-report.md) |

## 2. 目录分类

```text
CoreService/docs/
├── README.md                    文档总索引
├── implementation/             实现任务清单与提交记录
├── requirements/               原始需求与覆盖追踪
├── architecture/               架构、决策、技术栈与内部契约
├── api/                        公共 API、数据模型与 SSE
│   └── openapi/                 机器规范、使用说明与验证记录
│       ├── openapi.yaml         模块化规范主入口
│       ├── openapi.json         可独立分发的单文件规范
│       ├── paths/               按业务模块拆分的路径定义
│       └── schemas/             按数据领域拆分的模型定义
└── references/                 官方框架能力与集成依据
```

### 2.0 实施：`implementation/`

| 文档 | 内容与用途 |
|---|---|
| [当前能力、API 与内置 Provider](implementation/current-capabilities.md) | 按 rc.72 代码盘点已有功能、154 个操作、83 项接入状态、工具/命令及实际缺口 |
| [实现任务清单](implementation/task-list.md) | 重要改动、依赖顺序、验收标准、任务状态与需求追踪分配 |
| [剩余 V1 连续实施计划](implementation/delivery-plan.md) | 完整范围、依赖顺序与最终交付判定 |
| [API 契约阶段验收](implementation/api-contract-audit.md) | 调用契约、基础字段类型与 null 边界、错误/下载头及尚未覆盖的语义 |
| [V1 需求验收台账](implementation/acceptance-ledger.md) | 122 项稳定需求的实现/测试入口、已确认后续范围及仍缺失的发布证据 |
| [SSE 与快照恢复验收](implementation/sse-recovery.md) | 工具参数流、双客户端问题/审批恢复、执行归属与关闭收尾 |
| [工作区资料迁移](implementation/workspace-transfer.md) | 六类资料的冻结导出、可移植 ZIP 与完整性验证 |
| [显式 Git 写入](implementation/git-writes.md) | 暂存/副本提交、指定远端、强推审批与未知结果核对 |
| [检查点续跑与提问](implementation/run-continuations.md) | 同执行线 continue、持久问题、错误后旧答案与新提问的恢复边界 |
| [执行中断后的恢复](implementation/execution-recovery.md) | 遗留尝试/部分消息封存、原生等待恢复、过期隔离与恢复队列 |
| [离线数据库备份与恢复](implementation/database-restoration.md) | 备份校验、暂存迁移、阻止旧任务/配置重放、审核启用和替换中断回滚 |
| [检查点保留](implementation/checkpoint-retention.md) | 最近检查点目标、子图/恢复依赖保护、过期预览与清理竞争 |
| [本机 Shell 与受控进程](implementation/processes.md) | 原生命令审批、前后台运行、输出产物、查询/停止与进程树收束 |
| [网络抓取与搜索](implementation/web-tools.md) | 目标审批、DNS 连接固定、Tavily/Brave、完整产物与分页读取 |
| [Linux 容器命令执行](implementation/containers.md) | 可选依赖与镜像安装、非 root 子命令、资源限制、租约和遗留容器核对 |
| [Agent 定义与管理接口](implementation/agents.md) | 内置/用户/项目来源、继承与整列表替换、启禁、版本及资源文件恢复 |
| [Skill 来源与管理](implementation/skills.md) | 标准文件、分层发现、版本、管理接口与目录归档恢复 |
| [Plugin 与安装计划](implementation/plugins.md) | 冻结包导入、独立依赖、命名空间、统一发布及中断恢复 |
| [MCP 原生连接底座](implementation/mcp-connections.md) | 服务持有连接、跨任务调用、取消收束与原生 elicitation |
| [原生子 Agent 委派](implementation/subagents.md) | 调用级子图、独立输入、父级权限、文件范围、并发、提问/审批与崩溃恢复 |
| [意图与规划路由](implementation/conversation-pipeline.md) | 原生结构化分类、独立意图模型、只规划边界及先规划后实现 |
| [自动验证与受限修复](implementation/verification.md) | 项目检查、快照证据、最多三次修复及暂停恢复 |
| [自动摘要与工具输出预览](implementation/context-compression.md) | 实际摘要调用、完整产物、轮次分层、原生状态与来源恢复 |
| [外部文件访问](implementation/external-files.md) | 读写权限、原生审批、Grant、前后证据核对、缺口声明和跨会话效果保护 |
| [官方 Store 语义检索](implementation/semantic-memory.md) | 独立 embedding Provider、正文索引、共享 Top-K、实时权威事实核对 |
| [持久自动记忆提取](implementation/memory-extraction.md) | 增量来源、分段、重启续队列、去重、删除抑制与失败通知 |
| [索引重建与恢复](implementation/index-rebuild.md) | 按作用域重建、进度/取消、同任务恢复、原生 Store 半成品保护 |
| [消息分叉与文件边界](implementation/forks.md) | 冻结历史、明确文件边界、独立副本、会话树与授权重校验 |
| [历史检查点与重放](implementation/replays.md) | 根检查点列表、影响预检、原线程新 Run、当前文件保护及历史上下文来源 |
| [实施记录](implementation/progress.md) | 每项重要改动的实现内容、验证证据、限制和关联提交 |
| [ripgrep 跨平台分发](implementation/vendor-ripgrep.md) | 固定官方二进制、许可证、摘要与通用 wheel 可执行权限 |
| [依赖锁定与兼容验证](implementation/dependency-validation.md) | 实际安装版本、公开接口运行验证、构建结果及尚未验证的平台/外部依赖 |
| [独立 SDK 安装与调用](implementation/sdk-runtimes.md) | 哈希锁安装、受控 HTTP、首个 ChatDeepSeek worker 和当前验证范围 |
| [SDK 目标机器解析](implementation/sdk-resolution.md) | 原生 pip 求解、版本约束、完整哈希计划、安装与跨平台验收边界 |
| [ModelScope 原生聊天](implementation/modelscope-sdk.md) | 固定旧 SDK、辅助依赖、聊天模块加载与公开思考兼容 |
| [1Claw Shroud 网关](implementation/shroud-provider.md) | Agent API Key、类型化上游、冻结与激活、rc.54 迁移 |
| [Interfaze 原生接入](implementation/interfaze-sdk.md) | 原生流/公开边带、依赖锁与实际调用验证 |
| [Writer 与 Yutori 原生 SDK](implementation/writer-yutori-sdk.md) | 原生模型发现、图片/工具/流兼容和独立依赖 |
| [Hugging Face 远端推理](implementation/huggingface-sdk.md) | 原生远端客户端、模型能力与按需依赖 |
| [LiteLLM 原生接入](implementation/litellm-sdk.md) | 固定端点/模型/协议、原始用量与独立依赖 |
| [同步 SDK 受控传输](implementation/synchronous-sdk.md) | 原生执行器、线程流、关闭及并发边界 |
| [Cohere V2 原生接入](implementation/cohere-sdk.md) | 原生协议、思考开关、工具参数流、模型分页与 rc.55 迁移 |
| [DigitalOcean Gradient 原生接入](implementation/gradient-sdk.md) | 固定 SDK、同步传输、工具/图片/用量边界 |
| [AlephantAI 原生接入](implementation/alephant-sdk.md) | 网关、独立依赖锁及原生接口验证 |
| [Kalibr 与 SpendGuard 包装型 Provider](implementation/model-wrappers.md) | 原生构造、依赖锁、协议与验收边界 |
| [原生云身份](implementation/cloud-identity.md) | Azure/Google/AWS/Databricks 身份来源、安装和刷新 |
| [Apple 本机模型与外部工具执行桥接](implementation/apple-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [OCI 原生推理与独立签名](implementation/oci-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Watsonx 原生接入与 IAM 认证](implementation/watsonx-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Bedrock 原生 Converse 接入](implementation/bedrock-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Vertex Gemini/Anthropic 明确云目标接入](implementation/vertex-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Kinetica 原生 SQLAssist 接入](implementation/kinetica-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [RunPod 原生队列端点接入](implementation/runpod-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Contextual 原生 Generate 接入](implementation/contextual-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Abso 明确双模型路由](implementation/abso-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Databricks 明确端点原生接入](implementation/databricks-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Azure AI 当前原生类接入](implementation/azure-ai-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [SeekrFlow 原生请求与模型列表](implementation/seekrflow-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Diffbot RAG Chat 原生接入](implementation/diffbot-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Xinference 远端原生客户端接入](implementation/xinference-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [PredictionGuard 原生参数与完整流式接入](implementation/predictionguard-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [KServe 与 Parallel 原生接入](implementation/kserve-parallel-sdk.md) | 原生构造、依赖锁、协议与验收边界 |
| [Cloudflare 官方模型列表](implementation/cloudflare-discovery.md) | 账号级分页、缓存、未知能力与取消/权限边界 |
| [Cloudflare Workers AI 原生接入](implementation/cloudflare-sdk.md) | 固定 SDK、同步传输、工具/图片/用量边界 |
| [Pipeshift 原生接入](implementation/pipeshift-sdk.md) | 固定 SDK、同步传输、工具/图片/用量边界 |
| [AI21 原生接入](implementation/ai21-sdk.md) | 固定 SDK、同步传输、工具/图片/用量边界 |
| [本地全服务回归与发布缺口](implementation/release-regression.md) | 合并基线、业务写入排队、任务核对及正式发布缺项 |
| [模型配置与原生适配](implementation/model-integration.md) | 83 项内置接入目录、已接通协议、模型窗口/思考/图片配置及 SDK 剩余边界 |
| [原生 Provider 构造证据](implementation/provider-native-evidence.md) | 官方目录前 33 项的包、类、参数与特殊客户端构造 |
| [社区及兼容 Provider 证据](implementation/provider-community-evidence.md) | 后 50 项的真实包、协议入口、旧依赖冲突和平台约束 |
| [导出、分享与 Job 恢复](implementation/exports.md) | 冻结历史导出、ZIP、Gist 精确预览/发布及未知结果恢复 |
| [附件与图片输入](implementation/artifacts.md) | 上传/下载、完整性和三协议图片投影的已交付边界 |
| [变更提案、审核与合入](implementation/changesets.md) | 不可变提案、目录/文件审核、累计基线、冲突和可恢复文件操作 |
| [文件工具与原生执行](implementation/file-tools.md) | 原生读写工具、权限配置/实时复核和持久上下文 |
| [内容搜索与依赖解析](implementation/content-search.md) | ripgrep、固定文本回退、搜索边界和后续二进制打包 |
| [上下文来源联合验收](implementation/context-provenance.md) | 主/子来源、估算分项、模型切换及固定保护 |
| [文件写入、快照与核对](implementation/file-mutations.md) | 摘要冲突检查、Plan 写范围、前后产物及未知副作用暂停 |
| [文本与二进制读写](implementation/encoded-files.md) | Base64 字节分页、显式编码、完整文件摘要与原始字节产物 |
| [Git 只读工具](implementation/git-reads.md) | 会话副本状态、差异和历史、配置/索引隔离与查询边界 |
| [文件快照内容底座](implementation/file-snapshots.md) | 不可变清单、内容去重/完整性及待接入的工作副本边界 |
| [固定消息与清空上下文](implementation/context-controls.md) | 独立固定版本、完整工具组、活动执行的 epoch 边界及实际输入审计 |
| [模型输入与超限暂停](implementation/context-limits.md) | 完整请求估算、冻结容量、Provider 溢出与暂停后的历史保留 |
| [相关记忆与实际上下文](implementation/context-memory.md) | 每次模型调用前的 Store 检索、预算/降级、真实来源与用量读回 |
| [记忆存储与恢复](implementation/memories.md) | 官方 Store、可重放写入、删除抑制和中英文关键词索引 |
| [对话即时记忆](implementation/memory-tools.md) | remember_memory 工具、用户引用来源、权限、作用域与恢复幂等 |
| [配置与恢复边界](implementation/configuration-continuation.md) | 活动/排队配置冻结、权限变化、重启恢复和 MCP 可写挂载修正 |
| [后续四种原生 SDK](implementation/partner-sdk-adapters.md) | Fireworks、Together、xAI、Perplexity 的协议、按需安装及内容适配边界 |
| [Cerebras、Nebius、SambaNova 与 Upstage](implementation/additional-sdk-adapters.md) | 独立依赖锁、原生结构化输出、图片/公开 reasoning 补充与验收边界 |
| [MistralAI、Baseten 与 ClovaX](implementation/mistral-baseten-clova.md) | 原生 HTTPX、兼容端点、公开思考输出及该阶段适配边界 |
| [NVIDIA 原生接入](implementation/nvidia-sdk.md) | 精确模型/端点、版本锁、受控异步传输、图片/工具转换及流边界 |
| [社区 SDK 与旧框架兼容](implementation/legacy-sdk-adapters.md) | AIMLAPI、Crusoe、Featherless、Doubleword 与首批 LangChain 0.3 隔离适配 |
| [十种社区 Provider 接入](implementation/expanded-community-sdk.md) | Hubris 至 Telnyx 的原生桥接、完整依赖、旧消息与客户端适配 |
| [Apertis、Nova、Sarvam 客户端](implementation/native-client-sdk.md) | 专用认证/构造、版本约束、分片工具、公开思考与用量一致性 |
| [Azure OpenAI 部署接入](implementation/azure-openai.md) | 原生 AzureChatOpenAI、API Key、显式部署/API 版本及 rc.53 兼容性 |
| [权限判定核心](implementation/permissions.md) | D46/D47、强制限制交集、Plan 写目录和真实路径判定的已交付边界 |
| [审批记录与授权](implementation/approvals.md) | 六个审批/Grant API、首个有效决定、撤销、快照与尚未接入的执行边界 |
| [后台 Job 审批与续队列](implementation/job-approvals.md) | 非 Agent 作业持久等待、原子续队列和审批/线程收尾竞态 |
| [操作身份与核对](implementation/operations.md) | 副作用台账、尝试身份、未知结果阻止重试及证据核对 |
| [对话工作流工具](implementation/workflow-tools.md) | 固定版本、原生嵌套恢复、真实结果产物、共享并发与引导边界 |
| [工作流草案转换](implementation/workflow-conversion.md) | 五类结构模型、安全解析及未编译草案的 JSON/YAML 互转 |
| [原生工作流运行底座](implementation/workflow-runtime.md) | StateGraph 编译、汇合、审批/循环、失败处理、显式子图及检查点验证边界 |
| [服务与工作区设置](implementation/settings.md) | 配置来源、独立版本、部分更新、可恢复文件写入及重启生效范围 |
| [内置命令与补全目录](implementation/commands.md) | 12 个命令、稳定子动作恢复、五类作用域补全与冻结分页 |
| [终止任务显式重试](implementation/run-retries.md) | 同 Turn 新 Run、当前副本、未知效果门槛与工作流重新开始 |

### 2.1 需求：`requirements/`

| 文档 | 内容与用途 |
|---|---|
| [功能设计蓝图](requirements/pre-design.md) | 原始需求来源，包含功能、交付与后续规划；本次归类仅移动文件，保留原文 |
| [需求覆盖矩阵](requirements/requirements-coverage.md) | 追踪 122 项稳定需求 ID、交付阶段、验收观察点及关联决策，检查功能是否遗漏 |

### 2.2 架构：`architecture/`

| 文档 | 内容与用途 |
|---|---|
| [架构设计](architecture/architecture-design.md) | 核心服务边界、模块划分、LangGraph 运行方案、部署与实施顺序 |
| [架构决策记录](architecture/architecture-decisions.md) | D01–D74 已确认决策及取舍；查阅用户对原蓝图的修订 |
| [技术栈与依赖边界](architecture/technical-stack.md) | 已选技术、包职责、排除项及实现阶段的版本锁定与验证要求 |
| [microVM 沙箱支持规划](architecture/microvm-sandbox-roadmap.md) | 后续必须支持、当前暂缓；本地分发候选、工程估算、文件归属与恢复验收边界 |
| [REST、SSE 与运行契约](architecture/api-runtime-contract.md) | 资源语义、状态转换、并发控制、审批、事件补发与恢复边界 |
| [存储、配置与工作流契约](architecture/storage-workflow-contract.md) | 数据表、目录、配置覆盖规则、工作流模型与编译约束 |

开发者扩展接口见[扩展注册边界](implementation/extensions.md)。V1 提供声明注册与入口元数据发现，不自动加载第三方 Python。

### 2.3 API：`api/`

| 文档 | 内容与用途 |
|---|---|
| [完整 API 参考](api/api-reference.md) | 151 个操作、113 条路径的请求、响应、参数、错误与调用规则 |
| [API 数据模型](api/api-models.md) | 302 个设计模型的字段、联合类型、条件约束与示例 |
| [SSE 事件参考](api/api-events.md) | 事件格式、载荷、关联字段、订阅与断线重连行为 |
| [OpenAPI 使用说明](api/openapi/README.md) | 模块化规范与单文件规范的使用、维护和校验方式 |
| [OpenAPI YAML 主入口](api/openapi/openapi.yaml) | OpenAPI 3.1.0 / API 1.0.0-rc.69 的模块化源规范，依赖同目录下的 `paths/` 与 `schemas/` |
| [OpenAPI JSON 单文件](api/openapi/openapi.json) | 与模块化规范等价的分发副本，可单独导入支持 OpenAPI 3.1 的工具 |
| [规范验证记录](api/openapi/validation-report.md) | 规范、引用、示例及目录迁移检查结果，以及实现阶段仍需验证的事项 |

### 2.4 框架能力核验：`references/`

| 文档 | 内容与用途 |
|---|---|
| [LangGraph 能力核验](references/langgraph-capability-audit.md) | 图编排、流、中断、恢复与中间件的官方支持依据和边界 |
| [LangChain 集成能力核验](references/langchain-integrations-audit.md) | Provider、Store、SQLite、MCP、OAuth、Skill 与摘要等集成依据和边界 |

## 3. 文档关系与维护规则

- 原始蓝图提供需求来源；后续已确认的修订查阅架构决策记录，覆盖矩阵负责追踪承接情况。
- 架构设计说明整体实现方式，运行契约说明执行语义，存储与工作流契约说明持久化和编译约束。
- 精确的公共请求与响应结构按对应版本 OpenAPI 定义；修改接口时同步 API 参考、数据模型、SSE 事件和相关契约，保持 YAML 与 JSON 一致。
- 每次能力或 API 改动，更新[当前能力清单](implementation/current-capabilities.md)并在文档末尾追加日期、前后行为、API/兼容性、验证及提交记录；已有历史保留，破坏性变更另记迁移文档。
- 框架核验记录提供核验时的官方证据，不代表依赖组合已在本项目中运行验证；最新产品决定以架构决策记录为准。
- 新文档放入对应分类目录，并更新本索引。跨文档链接使用相对路径；移动 OpenAPI 文件时同步检查 `$ref` 与 discriminator mapping。
- 文档和规范检查不能替代服务实现后的功能、兼容性与故障恢复测试。当前完成度按实施清单和验收记录判断，不以接口数量代替可交付状态。

最近盘点日期：2026-09-18。

- [限制、额度与竞品依据](implementation/limits-and-budgets.md)：区分模型容量、阶段策略、资源限制和文件权限；记录默认值及本次取消的意图硬上限。

- [Shell权限与消息封存排查](implementation/shell-permissions.md)：权限入口、持久工作副本删除语义、不可用工具声明与封存竞态修复。

- [子任务运行期间通用命令受限排查](implementation/task-effect-investigation.md)：真实环境探测命令、文件执行权拦截及本轮不修改的边界。
