# CoreService source document inventory

All 76 Markdown documents linked by CoreService/docs/README.md were read to build this index. Hashes identify the source baseline; exact request fields are generated from OpenAPI. Runtime constraints must also be checked against the service implementation.

| Source | Main sections | SHA-256 prefix |
|---|---|---|
| [CoreService 实现任务清单](../../CoreService/docs/implementation/task-list.md) | 完成标准; M0：实施启动; M1：工程与首条对话执行链; M2：模型、权限与执行; M3：会话与生态集成 | 66c9dc145135 |
| [CoreService 实施记录](../../CoreService/docs/implementation/progress.md) | 2026-09-13 · I07m3c 常用原生 Provider 与能力变更历史; 2026-09-13 · I00a 当前服务能力完整盘点; 2026-09-13 · I07m3a 独立 SDK 环境与 ChatDeepSeek; 2026-09-13 · I07m2a 内置 Provider 目录与受控协议选择; 2026-09-13 · I07k / I07l 思考强度与模型图片声明 | 98aa3823dc98 |
| [CoreService 当前能力、API 与内置 Provider 清单](../../CoreService/docs/implementation/current-capabilities.md) | 1. 范围与阅读方式; 2. 已有功能清单; 3. 内置 Agent、工具与命令; 4. 模型配置、思考强度与多模态; 5. 全部内置 Provider 接入目录 | 2108751e801c |
| [ZeekAgent CoreService 架构设计](../../CoreService/docs/architecture/architecture-design.md) | 1. 文档契约与范围; 2. 已确认的产品边界; 3. 技术栈与复用顺序; 4. 服务结构; 5. 领域对象与运行生命周期 | a551d0813fb6 |
| [CoreService 架构决策记录](../../CoreService/docs/architecture/architecture-decisions.md) | 1. 决策方法; 2. 已确认的约束; 3. 第一轮：运行与产品边界（全部已确认）; 4. 第二轮：持久化、执行和授权（全部已确认）; 5. 第三轮：官方组件与功能语义（全部已确认） | 9378b7a82b17 |
| [CoreService 需求覆盖清单](../../CoreService/docs/requirements/requirements-coverage.md) | 阅读约定; 1. 核心架构; 2. 两种使用模式; 3. Agent 体系; 4. Provider 系统 | be8c597c6573 |
| [ZeekAgent 功能设计蓝图](../../CoreService/docs/requirements/pre-design.md) | 目录; 1. 核心架构; 2. 两种使用模式; 3. Agent 体系; 技术栈 | 9a803008b6fb |
| [CoreService 技术栈与依赖边界](../../CoreService/docs/architecture/technical-stack.md) | 1. 已确认的框架路线; 2. 已选辅助库; 3. 工作流条件解释器; 4. 网页搜索; 5. 凭据加密与 API 访问分离 | b821529ff905 |
| [CoreService REST、SSE 与运行契约](../../CoreService/docs/architecture/api-runtime-contract.md) | 1. 通用约定; 2. 身份与不可混淆的边界; 3. 资源与路径; 4. 运行状态、引导与停止; 5. SSE、去重与快照续订 | 93a184da009a |
| [CoreService 存储、配置与工作流规格草案](../../CoreService/docs/architecture/storage-workflow-contract.md) | 1. 数据边界与约定; 2. 用户数据与项目目录; 3. 应用业务表; 4. 事务、文件与框架一致性; 5. 原始历史、记忆与可重建索引 | f93af8f28775 |
| [API 兼容性与破坏性变更记录](../../CoreService/docs/api/breaking-changes.md) | rc.50 → rc.51：独立 SDK 环境; rc.51 → rc.52：常用 SDK 与新增原生协议 | 4650c75e6d4c |
| [OpenAPI 规范目录](../../CoreService/docs/api/openapi/README.md) |  | 0a8aa12bed49 |
| [ZeekAgent CoreService V1 API 参考](../../CoreService/docs/api/api-reference.md) | 1. 范围与接入; 2. 请求、版本与幂等; 3. 返回、分页与错误; 4. 客户端调用流程; 5. 重要语义边界 | fb5640cd9f28 |
| [CoreService API 数据模型](../../CoreService/docs/api/api-models.md) | WorkflowNodeEventPayload; WorkflowNodeEvent | 8e0b63f62d59 |
| [CoreService SSE 事件参考](../../CoreService/docs/api/api-events.md) | 消息增量 envelope 示例; 订阅、游标和补发; 去重、尝试与代次; 典型生命周期; 可观察信息与兼容性 | f14e4d517616 |
| [LangGraph 核心能力核验](../../CoreService/docs/references/langgraph-capability-audit.md) | 1. 核验方式与范围; 2. 推荐图结构与复用边界; 3. 事件流与 SSE; 4. 审批、干预与调试; 5. 错误处理、重试与恢复 | 3d41ce00b198 |
| [LangChain 集成能力核验：记忆、压缩、Skills 与 MCP](../../CoreService/docs/references/langchain-integrations-audit.md) | 1. 核验方法与结论边界; 2. 需要修正的蓝图假设; 3. SQLite Store 与长期记忆; 4. 上下文压缩与 pin; 5. 无 Deep Agents 的 Skill、文件、Shell 与子 Agent 路线 | 60f881171905 |
| [OpenAPI 文档验证记录](../../CoreService/docs/api/openapi/validation-report.md) | 产物与覆盖; 实际执行的检查; 文档归类复核（2026-09-06）; 仍须实现阶段验证; I17d · rc.20 | 58b0d8118aee |
| [剩余 V1 连续实施计划](../../CoreService/docs/implementation/delivery-plan.md) | 当前验收边界; 每阶段发布进度 | 95e7f4048a99 |
| [API 契约阶段验收](../../CoreService/docs/implementation/api-contract-audit.md) | 已完成范围; 字段行为; HTTP 行为; 仍需验收 | 1ccafeb238fd |
| [V1 需求验收台账](../../CoreService/docs/implementation/acceptance-ledger.md) | 发布前仍需取得的证据; 逐项对应; 本批发现与处理 | 39397a5555cd |
| [SSE 参数流与快照恢复](../../CoreService/docs/implementation/sse-recovery.md) | 实现边界; 断线与恢复验收; 关闭收尾修复; 验收限制 | 454174b6af03 |
| [工作区资料迁移](../../CoreService/docs/implementation/workspace-transfer.md) | 可移植包; 冻结与完整性; 导入与恢复 | ff49fda9a39b |
| [显式 Git 写入](../../CoreService/docs/implementation/git-writes.md) | 内容与目标; 持久化与恢复; 验证与边界; Agent 工具（I10h） | a21f3cfe4d3b |
| [检查点续跑与持久提问](../../CoreService/docs/implementation/run-continuations.md) | 当前交付; 原生提问; 错误之后再次提问（I26g3）; 后续仍需补齐 | d9cea8df71d0 |
| [执行进程中断后的恢复](../../CoreService/docs/implementation/execution-recovery.md) | 启动核对; 恢复队列; 已验证范围; 原生检查点事务收尾 | 7abb4e7dad7f |
| [离线数据库备份与恢复](../../CoreService/docs/implementation/database-restoration.md) | 备份范围; 命令与审核; 任务与授权恢复规则; 替换中断与回滚 | 7e64fd25ed92 |
| [检查点保留与依赖保护](../../CoreService/docs/implementation/checkpoint-retention.md) | 与原生 Saver 的边界; 验证范围 | 3ae4c45d4a6e |
| [本机 Shell 与受控进程](../../CoreService/docs/implementation/processes.md) | 当前实现; 输出与生命周期; 系统实现与配置; 成功核对与原生续跑（I26g4a）; 验证与剩余范围 | d6b3a6ee9599 |
| [网络抓取与搜索](../../CoreService/docs/implementation/web-tools.md) | 请求与授权; 输出、产物与用量; 复用与验证边界 | c044721d6393 |
| [Linux 容器命令与 MCP 执行](../../CoreService/docs/implementation/containers.md) | 安装与配置; 当前执行边界; 原生复用与验证; 受控网络出口 | ae6e72c88b3d |
| [Agent 定义、来源与管理接口](../../CoreService/docs/implementation/agents.md) | 目录与继承; 管理接口; 主 Agent 运行绑定; 持久化与故障 | 4cfcf46fee30 |
| [Skill 来源与管理](../../CoreService/docs/implementation/skills.md) | 已实现; 验证与后续; 原生渐进加载与目录规则; 目录删除与作用域规则 | 15009ae35039 |
| [Skill 导入、Plugin 与安装计划](../../CoreService/docs/implementation/plugins.md) | 来源与冻结; Plugin 格式; 发布、恢复与命名空间; 服务额度 | f61f39936a13 |
| [MCP 原生连接底座](../../CoreService/docs/implementation/mcp-connections.md) | 服务器配置管理; stdio 实际生命周期验证; 原生传输与实时凭据; 持久连接、后台审批与目录确认; 主 Agent 工具与持久询问（I19f） | 9686703d134e |
| [原生子 Agent 委派](../../CoreService/docs/implementation/subagents.md) | 选择与独立输入; 用户强制提及; 权限与并发; 记录与恢复 | 73f765a6e7e1 |
| [意图分析与规划路由](../../CoreService/docs/implementation/conversation-pipeline.md) | 配置; 原生结构化调用; 路由与权限 | dd1c5fe4c6ac |
| [自动验证与受限修复](../../CoreService/docs/implementation/verification.md) | 检查选择; 证据与失效; 修复与暂停 | a456da2659f8 |
| [自动摘要与工具输出预览](../../CoreService/docs/implementation/context-compression.md) | 当前行为; 配置; 验证与剩余边界; 大历史手动预览（版本 30） | d1beca3f5c20 |
| [工作区外文件访问](../../CoreService/docs/implementation/external-files.md) | 路径和权限; 搜索范围与记录; 外部普通文件修改（版本 31）; 外部文件成功核对（I26g4c） | 7d6b4cf2b3cd |
| [官方 Store 语义记忆检索](../../CoreService/docs/implementation/semantic-memory.md) | 验证与后续工作; 后台投影清理 | 6f54bc20b19a |
| [持久自动记忆提取](../../CoreService/docs/implementation/memory-extraction.md) | 新事实替代旧事实 | c2fa52688e7b |
| [记忆索引重建与恢复](../../CoreService/docs/implementation/index-rebuild.md) | 接受与作用域; 进度、取消与重启; 原生 Store 写入保护 | 54fce51e809c |
| [消息分叉与文件边界](../../CoreService/docs/implementation/forks.md) | API 流程; 历史与上下文; 文件证据; 授权与配置 | 872b5110e6a3 |
| [历史检查点预检与重放](../../CoreService/docs/implementation/replays.md) | 选择与预检; 文件与授权; 原生执行与上下文; 工作流检查点与重复重放（I14c） | f60da8af5543 |
| [ripgrep 分发清单](../../CoreService/docs/implementation/vendor-ripgrep.md) |  | 7261e6045d8e |
| [依赖锁定与兼容性验证](../../CoreService/docs/implementation/dependency-validation.md) | I01 · 2026-09-06; I07b · 2026-09-06; I06b 后台执行 · 2026-09-06; I07f 备用模型 · 2026-09-06; I09b 工作副本 · 2026-09-07 | 5d29c9a2c953 |
| [独立 SDK 环境与模型调用](../../CoreService/docs/implementation/sdk-runtimes.md) | 当前交付范围; 安装; Provider 配置; 运行与恢复边界; 验证与限制 | ea402750c049 |
| [模型配置与原生适配边界](../../CoreService/docs/implementation/model-integration.md) | 模型选择; Provider 管理; 模型发现与未知能力; 显式连接测试; 独立 embedding 与连接测试 | bf3527000f0c |
| [前 33 个聊天模型集成核验](../../CoreService/docs/implementation/provider-native-evidence.md) | 可供注册表读取的字段; 必须单独处理的构造路径; 其余映射的交叉核验; 可复查的一手 API 与源码; 限制与未核实项 | 7970824bccbf |
| [社区聊天集成证据（ChatMoonshot 至 Tuning Engines）](../../CoreService/docs/implementation/provider-community-evidence.md) | 原生包与构造参数; 兼容协议条目; 非标准工厂; 依赖与平台证据; 不确定项与需如实暴露的状态 | 8b914accd214 |
| [会话导出、Gist 分享与 Job 恢复](../../CoreService/docs/implementation/exports.md) | 已交付入口; D54/D55：导出与冻结; D56/D57：先预览，再发布; D58：未知结果核对与恢复; 配置与边界 | 86ec33c1f5f5 |
| [附件存储与图片输入](../../CoreService/docs/implementation/artifacts.md) |  | b51c96998631 |
| [变更提案、审核与可恢复合入](../../CoreService/docs/implementation/changesets.md) | 提案与审核; 明确选择后的应用; 冲突和中断后的继续; 存储与边界; 验证记录 | ab18562ae1b3 |
| [文件工具与原生 Agent 执行](../../CoreService/docs/implementation/file-tools.md) | 当前读取工具; 输入和结果; 权限与取消; 历史与事件; Git 读取 I10e | c7360c33220a |
| [内容搜索工具](../../CoreService/docs/implementation/content-search.md) | I10c：已交付范围; 文件选择与执行; I27a：依赖解析与后续打包 | fb199e08bc12 |
| [上下文来源联合验收](../../CoreService/docs/implementation/context-provenance.md) | 客户端可用的数据; 已验证的组合 | 301bcbe07375 |
| [文件写入、快照与副作用核对](../../CoreService/docs/implementation/file-mutations.md) | 已交付 I10b / I09e; 参数及冲突检查; 持久顺序; 失败、取消和重复派发; 尚未完成 | a7b915c3fa5e |
| [文件工具的文本与二进制传输](../../CoreService/docs/implementation/encoded-files.md) | I10d：已交付范围; 读取; 写入、覆盖与删除; 交付限制 | bbb123293208 |
| [Git 只读工具与会话副本](../../CoreService/docs/implementation/git-reads.md) | I10e：已交付范围; 输入与输出; 临时 Git 读取环境; 验收边界 | 9d32b5762b7e |
| [文件快照内容底座](../../CoreService/docs/implementation/file-snapshots.md) | 已实现：I09a; 已实现：I09b 工作副本准备; 持久性与仍未完成的边界; 框架边界与验证; 文件工具回执与缺失快照（I26g4b） | 91405d659606 |
| [固定消息与清空有效上下文](../../CoreService/docs/implementation/context-controls.md) | 固定消息; 清空与活动任务; 验证范围 | 3cccd100d9fa |
| [模型输入估算与上下文超限暂停](../../CoreService/docs/implementation/context-limits.md) | I17b：已交付范围; 计数内容与限制含义; 超限与备用模型; Context 读回与验证边界 | 2d594c6dd620 |
| [相关记忆注入与实际上下文读回](../../CoreService/docs/implementation/context-memory.md) | 已交付范围; D59：查询、范围与新鲜度; D60/D61：开关、额度与故障; D62：实际来源与用量; 继续承接 | 071c49be157d |
| [记忆事实、关键词索引与恢复](../../CoreService/docs/implementation/memories.md) |  | 44e39fafc677 |
| [权限判定核心](../../CoreService/docs/implementation/permissions.md) | 已交付：I08c; 当前执行入口与验收边界; 验证 | d55e7900b38b |
| [审批记录与可复用授权](../../CoreService/docs/implementation/approvals.md) | 已交付：I08b; 执行边界; 存储与事件; 原生参数编辑 | e8e180f605da |
| [后台 Job 审批等待与续队列](../../CoreService/docs/implementation/job-approvals.md) |  | e4c7c292509c |
| [操作身份与副作用核对](../../CoreService/docs/implementation/operations.md) | Gist/Git 核对结果约束（I26g1）; MCP 回执与恢复（I26g3）; 接受变更与进程回执（I26g4a）; 工作副本文件工具（I26g4b）; 工作区外文件与命令快照（I26g4c） | cded91b579cb |
| [对话中的工作流调用](../../CoreService/docs/implementation/workflow-tools.md) |  | 0b68179f3e51 |
| [工作流草案解析与转换](../../CoreService/docs/implementation/workflow-conversion.md) | 本地静态校验（I22c）; 会话推断（I24d） | 7c877a6d82f0 |
| [原生工作流运行底座](../../CoreService/docs/implementation/workflow-runtime.md) | 图与状态; 等待、失败与恢复; 调试与验证边界; 资源解析底座（I22d）; 来源管理（I22e） | ed9a8e162dd8 |
| [服务与工作区配置管理](../../CoreService/docs/implementation/settings.md) | 权限配置接口（I26g2） | e47db8cd1466 |
| [内置命令与补全目录](../../CoreService/docs/implementation/commands.md) |  | fdb4c065c535 |
| [终止任务的显式重试](../../CoreService/docs/implementation/run-retries.md) |  | 4afa7ecc7f31 |
| [开发者扩展注册边界](../../CoreService/docs/implementation/extensions.md) |  | 0687154366d7 |
