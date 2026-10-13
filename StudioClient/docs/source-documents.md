# CoreService source document inventory

All 152 Markdown documents linked by CoreService/docs/README.md were read to build this index. Hashes use LF-normalized text to identify the source baseline; exact request fields are generated from OpenAPI. Runtime constraints must also be checked against the service implementation.

| Source | Main sections | SHA-256 prefix |
|---|---|---|
| [项目结构](../../CoreService/docs/../../docs/project-structure.md) | 仓库入口; CoreService; StudioClient; 本机目录及新增文件规则 | c5a24ab75815 |
| [开发日志与临时产物](../../CoreService/docs/../../docs/development-artifacts.md) | 本次归档; 开发命令; 检查 Git 排除 | c98cca66ced2 |
| [发布前兼容代码清理](../../CoreService/docs/implementation/pre-release-cleanup.md) | 当前契约; 必须保留的当前能力; 数据目录和验证 | ca98ce7db623 |
| [工作区目录状态与重新关联（rc.76）](../../CoreService/docs/implementation/workspace-availability.md) | 目录失效与删除记录; 查询目录状态; 显式重新关联 | c122ded64801 |
| [直接使用工作区文件（rc.73）](../../CoreService/docs/implementation/direct-workspace.md) | 当前行为; 旧会话衔接; 接口兼容与职责; 权限模式 | e2fc4a9c505b |
| [流式消息存储与搜索去重](../../CoreService/docs/implementation/stream-storage.md) | 问题与处理; 必须保持的语义; 搜索存储; 相同实验的空间和性能对比; 验证和交付 | 67f012e26c69 |
| [会话权限与运行体验（rc.74）](../../CoreService/docs/implementation/session-permissions.md) | 使用方式; 数据与兼容; 首条消息与验证决定 | 6e1956c91b36 |
| [会话模型思考强度（rc.75）](../../CoreService/docs/implementation/session-model-settings.md) |  | 11b583cf11a0 |
| [编码行为与上下文增强](../../CoreService/docs/implementation/coding-context.md) | CE01：输入统计口径; 后续阶段; 框架依据; CE02：版本化执行规范; CE03：有界项目与环境简报 | 679b3241c142 |
| [编码行为评测](../../CoreService/docs/implementation/coding-evaluation.md) | 任务与验收; 执行; 失败与恢复; 本地验证 | 29ca23d88a41 |
| [Build 49 分钟运行专项分析与 v38 优化](../../CoreService/docs/implementation/build-efficiency-v38.md) | 时间花在哪里; 上下文与读写的实际情况; 可避免的绕行与本轮改动; 为什么不直接移除验证; Markdown 报告为何违约 | 28671f3175d5 |
| [Build 执行效率与验证边界（v36）](../../CoreService/docs/implementation/build-efficiency.md) | 优化依据与测量范围; 当前 LangGraph 节点流程; Build 默认直接实施，独立 Plan 按用户意图进入; 同一文件的批量 CAS 编辑; 仅改变模型请求的写入历史投影 | 2bf2f5ea157f |
| [Verification report recovery (S83)](../../CoreService/docs/implementation/verification-report-recovery.md) | Observed failure; Recovery behavior; Compatibility and verification | e0fa6ddcb384 |
| [Build 模式 v40：任务边界与安全交接](../../CoreService/docs/implementation/build-modes-v40.md) | 用户可见行为; 服务端边界; 执行效率与质量; 验证记录; 桌面分发 | 52e4693e6a25 |
| [UltraBuild 与 DeepBuild 最终设计](../../CoreService/docs/architecture/build-modes-design.md) | 1. 已确认的选择; 2. 会话、任务和执行段; 3. 任务边界和生命周期; 4. 两层文件保护; 5. 当前任务安全切换 | e85dcb0bae99 |
| [DeepBuild 参考 Deep Agents 的设计评估](../../CoreService/docs/architecture/deepbuild-deepagents-evaluation.md) | 一 Deep Agents 的哪些设计值得参考; 二 建议如何区分 DeepBuild 与 UltraBuild; 三 DeepBuild 什么时候使用子 Agent; 四 上下文与状态如何保持连续; 五 UltraBuild 也可以参考官方异步机制 | e83d83afdbe2 |
| [UltraBuild 开发协作详细设计草案](../../CoreService/docs/architecture/developer-multi-agent-design.md) | 一 已确认的要求与建议结论; 二 当前能力与需要补齐的机制; 三 主 Agent 如何判断是否委派; 四 任务合约与职责划分; 五 文件归属贯穿整个任务 | c06ac299b759 |
| [UltraBuild 与 DeepBuild：v39 实施说明](../../CoreService/docs/implementation/build-modes-v39.md) | 模式和兼容; 动态协调; 文件归属与读取; 验证与主 Agent修复; 首版边界 | e700deaf0264 |
| [UltraBuild v41：服务托管的异步子 Agent](../../CoreService/docs/implementation/ultrabuild-async-v41.md) | 执行通道; 通信与上下文; 恢复和质量; 验证与边界; 兼容性和未覆盖范围 | 387732cabf26 |
| [异步 Agent 任务监督接口（rc.79）](../../CoreService/docs/api/async-agent-tasks.md) |  | d4ee9ff08909 |
| [UltraBuild 并行命令与 PowerShell 启动边界](../../CoreService/docs/implementation/concurrent-commands.md) | 命令的三种范围; 输入、写回和恢复; PowerShell 问题与处理; UltraBuild 委派行为; 已知限制 | 4de27c1a21af |
| [microVM 沙箱后续支持规划](../../CoreService/docs/architecture/microvm-sandbox-roadmap.md) | 已确认范围和待定事项; 价值和能力边界; 候选项目和调研结论; 接入设计建议; 工作量估算 | a674688d01a3 |
| [CoreService 0.1.0rc2 编码能力增强候选](../../CoreService/docs/release/rc2.md) | 兼容性; 安装和交付; 验证与待验收 | 39afc18e6dd4 |
| [CoreService 0.1.0rc1 发布候选](../../CoreService/docs/release/README.md) | 候选版与正式发布; 构建与安装; 数据升级与恢复; 材料导航; 候选文件摘要 | c22f89f742e5 |
| [CoreService 实现任务清单](../../CoreService/docs/implementation/task-list.md) | SS01：流式消息存储与搜索去重（2026-10-12）; MV01 microVM 沙箱后续必需能力; SM01：会话模型思考强度（2026-09-20）; SP01：会话权限与交互修复（2026-09-20）; WS01：直接工作区执行（2026-09-20） | f4403e2169ef |
| [CoreService 实施记录](../../CoreService/docs/implementation/progress.md) | 2026-10-12 · SS01 流式消息存储与搜索去重; 2026-09-16 · CE01–CE05 编码行为与上下文增强; 2026-09-16 · CE06 rc2 集成收尾; 2026-09-15 · I07m3t DigitalOcean Gradient 原生接入; 2026-09-15 · I07h2 Cloudflare 官方模型发现 | c8488411c082 |
| [CoreService 当前能力、API 与内置 Provider 清单](../../CoreService/docs/implementation/current-capabilities.md) | 1. 范围与阅读方式; 2. 已有功能清单; 3. 内置 Agent、工具与命令; 4. 模型配置、思考强度与多模态; 5. 全部内置 Provider 接入目录 | a3cdb06f5720 |
| [用户执行的发布验收](../../CoreService/docs/implementation/user-acceptance.md) | 开始前; 验收矩阵; UA01：安装与核心 API; UA02：凭据; UA03：Docker 隔离 | 42ea0e77f5f0 |
| [固定依赖安装工具链](../../CoreService/docs/implementation/installer-toolchain.md) |  | 4d13f47cf994 |
| [按需 SDK 的显式源码构建](../../CoreService/docs/implementation/source-builds.md) |  | 644ad342ac4a |
| [首条消息创建会话](../../CoreService/docs/implementation/session-start.md) | 框架核对; 当前契约（rc.69）; 首轮无消息的检查结论; 交付与验证 | ce67f97acddf |
| [工作区与会话的归档、删除和清理](../../CoreService/docs/implementation/resource-lifecycle.md) | 接口; 生命周期与并发; 物理清理边界; 客户端兼容性; 升级与验证 | 8ad0e5dbc6c8 |
| [ZeekAgent CoreService 架构设计](../../CoreService/docs/architecture/architecture-design.md) | 1. 文档契约与范围; 2. 已确认的产品边界; 3. 技术栈与复用顺序; 4. 服务结构; 5. 领域对象与运行生命周期 | ecc8fe69bf7c |
| [CoreService 架构决策记录](../../CoreService/docs/architecture/architecture-decisions.md) | 1. 决策方法; 2. 已确认的约束; 3. 第一轮：运行与产品边界（全部已确认）; 4. 第二轮：持久化、执行和授权（全部已确认）; 5. 第三轮：官方组件与功能语义（全部已确认） | 74d7927f4242 |
| [CoreService 需求覆盖清单](../../CoreService/docs/requirements/requirements-coverage.md) | 阅读约定; 1. 核心架构; 2. 两种使用模式; 3. Agent 体系; 4. Provider 系统 | 6ff901578cd2 |
| [ZeekAgent 功能设计蓝图](../../CoreService/docs/requirements/pre-design.md) | 目录; 1. 核心架构; 2. 两种使用模式; 3. Agent 体系; 技术栈 | b223bfb717c2 |
| [CoreService 技术栈与依赖边界](../../CoreService/docs/architecture/technical-stack.md) | 1. 已确认的框架路线; 2. 已选辅助库; 3. 工作流条件解释器; 4. 网页搜索; 5. 凭据加密与 API 访问分离 | 934c7ef8a738 |
| [CoreService REST、SSE 与运行契约](../../CoreService/docs/architecture/api-runtime-contract.md) | 1. 通用约定; 2. 身份与不可混淆的边界; 3. 资源与路径; 4. 运行状态、引导与停止; 5. SSE、去重与快照续订 | d4db9fe46034 |
| [CoreService 存储、配置与工作流规格草案](../../CoreService/docs/architecture/storage-workflow-contract.md) | 1. 数据边界与约定; 2. 用户数据与项目目录; 3. 应用业务表; 4. 事务、文件与框架一致性; 5. 原始历史、记忆与可重建索引 | b6540a602ec3 |
| [api/breaking-changes.md](../../CoreService/docs/api/breaking-changes.md) | 发布前清理：仅支持当前格式（2026-10-12）; rc.76 → rc.77：开发协作策略与新默认模式; rc.74 → rc.75：会话独立思考强度; rc.50 → rc.51：独立 SDK 环境; rc.51 → rc.52：常用 SDK 与新增原生协议 | d235fa4a9567 |
| [OpenAPI 规范目录](../../CoreService/docs/api/openapi/README.md) |  | 1277ca6ee4a3 |
| [ZeekAgent CoreService V1 API 参考](../../CoreService/docs/api/api-reference.md) | 1. 范围与接入; 2. 请求、版本与幂等; 3. 返回、分页与错误; 4. 客户端调用流程; 5. 重要语义边界 | fc2e456e1d6d |
| [CoreService API 数据模型](../../CoreService/docs/api/api-models.md) | WorkflowNodeEventPayload; WorkflowNodeEvent; rc.57：Abso 路由配置; rc.58：Contextual 专用协议; rc.59：RunPod 队列协议 | 5b9588703182 |
| [CoreService SSE 事件参考](../../CoreService/docs/api/api-events.md) | 消息增量 envelope 示例; 订阅、游标和补发; 去重、尝试与代次; 典型生命周期; 可观察信息与兼容性 | fe14d0c815c1 |
| [LangGraph 核心能力核验](../../CoreService/docs/references/langgraph-capability-audit.md) | 1. 核验方式与范围; 2. 推荐图结构与复用边界; 3. 事件流与 SSE; 4. 审批、干预与调试; 5. 错误处理、重试与恢复 | 3d41ce00b198 |
| [LangChain 集成能力核验：记忆、压缩、Skills 与 MCP](../../CoreService/docs/references/langchain-integrations-audit.md) | 1. 核验方法与结论边界; 2. 需要修正的蓝图假设; 3. SQLite Store 与长期记忆; 4. 上下文压缩与 pin; 5. 无 Deep Agents 的 Skill、文件、Shell 与子 Agent 路线 | 60f881171905 |
| [OpenAPI 文档验证记录](../../CoreService/docs/api/openapi/validation-report.md) | 产物与覆盖; 实际执行的检查; 文档归类复核（2026-09-06）; 仍须实现阶段验证; I17d · rc.20 | 0a136e7e3578 |
| [剩余 V1 连续实施计划](../../CoreService/docs/implementation/delivery-plan.md) | 当前验收边界; 每阶段发布进度; 2026-09-15：AlephantAI 与发布收尾; 2026-09-15：KServe 与 Parallel 原生接入; 2026-09-15：PredictionGuard 原生参数与完整流式接入 | 9369d2cbd73a |
| [API 契约阶段验收](../../CoreService/docs/implementation/api-contract-audit.md) | 已完成范围; 字段行为; HTTP 行为; 仍需验收 | 190fcf8ed70d |
| [V1 需求验收台账](../../CoreService/docs/implementation/acceptance-ledger.md) | 发布前仍需取得的证据; 逐项对应; 本批发现与处理; RLS02 本机全量与交接结论 | eeb116b7a006 |
| [SSE 参数流与快照恢复](../../CoreService/docs/implementation/sse-recovery.md) | 实现边界; 模型输出完成边界; 断线与恢复验收; 关闭收尾修复; 验收限制 | 1a446a8d22b4 |
| [工作区资料迁移](../../CoreService/docs/implementation/workspace-transfer.md) | 可移植包; 冻结与完整性; 导入与恢复 | ff49fda9a39b |
| [显式 Git 写入](../../CoreService/docs/implementation/git-writes.md) | 内容与目标; 持久化与恢复; 验证与边界; Agent 工具（I10h） | 963c7cb48d4d |
| [检查点续跑与持久提问](../../CoreService/docs/implementation/run-continuations.md) | 当前交付; 原生提问; 错误之后再次提问（I26g3）; 后续仍需补齐 | 0cdf037af0a6 |
| [执行进程中断后的恢复](../../CoreService/docs/implementation/execution-recovery.md) | 启动核对; 恢复队列; 已验证范围; 原生检查点事务收尾 | 515057f957a0 |
| [离线数据库备份与恢复](../../CoreService/docs/implementation/database-restoration.md) | 备份范围; 命令与审核; 任务与授权恢复规则; 替换中断与回滚 | 7e64fd25ed92 |
| [检查点保留与依赖保护](../../CoreService/docs/implementation/checkpoint-retention.md) | 与原生 Saver 的边界; 验证范围 | cd0d99202642 |
| [本机 Shell 与受控进程](../../CoreService/docs/implementation/processes.md) | 当前实现; 输出与生命周期; 系统实现与配置; 成功核对与原生续跑（I26g4a）; 验证与剩余范围 | 40e670bcafe4 |
| [网络抓取与搜索](../../CoreService/docs/implementation/web-tools.md) | 请求与授权; 输出、产物与用量; 复用与验证边界 | c044721d6393 |
| [Linux 容器命令与 MCP 执行](../../CoreService/docs/implementation/containers.md) | 安装与配置; 当前执行边界; 原生复用与验证; 受控网络出口 | ae6e72c88b3d |
| [Agent 定义、来源与管理接口](../../CoreService/docs/implementation/agents.md) | 目录与继承; 管理接口; 主 Agent 运行绑定; 持久化与故障 | 254b1ee0253e |
| [Skill 来源与管理](../../CoreService/docs/implementation/skills.md) | 已实现; 验证与后续; 原生渐进加载与目录规则; 目录删除与作用域规则 | 8bf99769e94c |
| [Skill 导入、Plugin 与安装计划](../../CoreService/docs/implementation/plugins.md) | 来源与冻结; Plugin 格式; 发布、恢复与命名空间; 服务额度 | f61f39936a13 |
| [MCP 原生连接底座](../../CoreService/docs/implementation/mcp-connections.md) | 服务器配置管理; stdio 实际生命周期验证; 原生传输与实时凭据; 持久连接、后台审批与目录确认; 主 Agent 工具与持久询问（I19f） | dd956ae859de |
| [原生子 Agent 委派](../../CoreService/docs/implementation/subagents.md) | 选择与独立输入; 用户强制提及; 权限与并发; 记录与恢复 | 73f765a6e7e1 |
| [意图分析与规划路由](../../CoreService/docs/implementation/conversation-pipeline.md) | 配置; 原生结构化调用; 路由与权限; 2026-09-19：规划阶段与会话模式分离; 2026-09-19：意图输出预算与冻结兼容性（rc.71） | cb566d37aca0 |
| [自动验证与受限修复](../../CoreService/docs/implementation/verification.md) | 检查选择; 同一运行内的普通引导; 证据与失效; 修复与暂停 | 17fc52599204 |
| [自动摘要与工具输出预览](../../CoreService/docs/implementation/context-compression.md) | 当前行为; 配置; 验证与剩余边界; 大历史手动预览（版本 30） | 35a561844c21 |
| [工作区外文件访问](../../CoreService/docs/implementation/external-files.md) | 路径和权限; 搜索范围与记录; 外部普通文件修改（版本 31）; 外部文件成功核对（I26g4c） | c9489568fd26 |
| [官方 Store 语义记忆检索](../../CoreService/docs/implementation/semantic-memory.md) | 验证与后续工作; 后台投影清理 | d7f61e458bfa |
| [持久自动记忆提取](../../CoreService/docs/implementation/memory-extraction.md) | 新事实替代旧事实 | c2dbb982a253 |
| [记忆索引重建与恢复](../../CoreService/docs/implementation/index-rebuild.md) | 接受与作用域; 进度、取消与重启; 原生 Store 写入保护 | 54fce51e809c |
| [消息分叉与文件边界](../../CoreService/docs/implementation/forks.md) | API 流程; 历史与上下文; 文件证据; 授权与配置 | 654fef8fbc8a |
| [历史检查点预检与重放](../../CoreService/docs/implementation/replays.md) | 选择与预检; 文件与授权; 原生执行与上下文; 工作流检查点与重复重放（I14c） | 8becc8b7c35b |
| [ripgrep 分发清单](../../CoreService/docs/implementation/vendor-ripgrep.md) |  | 7261e6045d8e |
| [依赖锁定与兼容性验证](../../CoreService/docs/implementation/dependency-validation.md) | 2026-10-08 · 框架补丁升级与应用适配; I01 · 2026-09-06; I07b · 2026-09-06; I06b 后台执行 · 2026-09-06; I07f 备用模型 · 2026-09-06 | 3e63a12a5034 |
| [独立 SDK 环境与模型调用](../../CoreService/docs/implementation/sdk-runtimes.md) | 当前交付范围; 安装; Provider 配置; 运行与恢复边界; 验证与限制 | abbe4fe53caa |
| [SDK 目标机器依赖解析](../../CoreService/docs/implementation/sdk-resolution.md) | 使用流程; 解析和验证规则; 验证与边界; 2026-09-16：安装器修复 | d2b4d336f967 |
| [ModelScope 原生聊天接入](../../CoreService/docs/implementation/modelscope-sdk.md) | 安装和配置; 原生适配边界; 验证与未验收项 | d15c055945e0 |
| [1Claw Shroud 网关接入](../../CoreService/docs/implementation/shroud-provider.md) | 配置; 请求和权限; 契约和验证 | 51717da81c7a |
| [Interfaze 原生接入](../../CoreService/docs/implementation/interfaze-sdk.md) |  | b626c7ae5ae8 |
| [Writer 与 Yutori 原生 SDK](../../CoreService/docs/implementation/writer-yutori-sdk.md) | Writer; Yutori; 验证与兼容性 | f295891fe24b |
| [Hugging Face 远端推理接入](../../CoreService/docs/implementation/huggingface-sdk.md) |  | 039cdbc49c6c |
| [LiteLLM 原生接入](../../CoreService/docs/implementation/litellm-sdk.md) |  | f17246962bee |
| [同步原生 SDK 的受控传输](../../CoreService/docs/implementation/synchronous-sdk.md) |  | accfcc22cce8 |
| [Cohere V2 原生接入](../../CoreService/docs/implementation/cohere-sdk.md) | 调用与模型能力; 工具、用量与发现; 验证与契约 | ccad95023596 |
| [DigitalOcean Gradient 原生接入](../../CoreService/docs/implementation/gradient-sdk.md) | 受控原生执行; 验证与交付边界 | 8af373e9465e |
| [AlephantAI 原生接入](../../CoreService/docs/implementation/alephant-sdk.md) |  | d3f71a85e24c |
| [包装型 Provider：Kalibr 与 SpendGuard](../../CoreService/docs/implementation/model-wrappers.md) | 共同执行边界; Kalibr; SpendGuard; 验证与契约 | 2d0f8619479a |
| [原生云身份获取与刷新](../../CoreService/docs/implementation/cloud-identity.md) | 模式与配置; 身份运行环境; 验证与人工验收 | bb134967698b |
| [Apple 本机模型接入](../../CoreService/docs/implementation/apple-sdk.md) | Mac 验收步骤 | f888a124c7b1 |
| [OCI 原生推理与独立签名](../../CoreService/docs/implementation/oci-sdk.md) |  | d1f8d6694f88 |
| [Watsonx 原生接入与 IAM 认证](../../CoreService/docs/implementation/watsonx-sdk.md) |  | 2fa0e2d76171 |
| [Bedrock Converse 接入](../../CoreService/docs/implementation/bedrock-sdk.md) |  | 73ba8e85bcfa |
| [Vertex Gemini 与 Anthropic 接入](../../CoreService/docs/implementation/vertex-sdk.md) |  | 866efce05ad8 |
| [Kinetica SQLAssist 接入](../../CoreService/docs/implementation/kinetica-sdk.md) |  | 4bc40ca79387 |
| [RunPod 队列端点接入](../../CoreService/docs/implementation/runpod-sdk.md) |  | b15b79c93176 |
| [Contextual Generate 接入](../../CoreService/docs/implementation/contextual-sdk.md) |  | b1a3e2355933 |
| [Abso 路由接入](../../CoreService/docs/implementation/abso-sdk.md) |  | c8eb1aced625 |
| [Databricks 明确端点原生接入](../../CoreService/docs/implementation/databricks-sdk.md) |  | 54dcc31369a8 |
| [Azure AI 当前原生类接入](../../CoreService/docs/implementation/azure-ai-sdk.md) |  | 69ff4322433e |
| [SeekrFlow 原生请求与模型列表](../../CoreService/docs/implementation/seekrflow-sdk.md) |  | ecabe769be09 |
| [Diffbot RAG Chat 原生接入](../../CoreService/docs/implementation/diffbot-sdk.md) |  | daddde038d41 |
| [Xinference 远端原生客户端接入](../../CoreService/docs/implementation/xinference-sdk.md) |  | 199a4090c502 |
| [PredictionGuard 原生参数与完整流式接入](../../CoreService/docs/implementation/predictionguard-sdk.md) |  | 1cf10968e8a3 |
| [KServe 与 Parallel 原生接入](../../CoreService/docs/implementation/kserve-parallel-sdk.md) |  | 7128b7848860 |
| [Cloudflare 官方模型列表](../../CoreService/docs/implementation/cloudflare-discovery.md) |  | 02567b9f13d3 |
| [Cloudflare Workers AI 原生接入](../../CoreService/docs/implementation/cloudflare-sdk.md) | 配置与安装; 原生行为与能力; 阶段验证 | 161b334f9332 |
| [Pipeshift 原生接入](../../CoreService/docs/implementation/pipeshift-sdk.md) |  | fcf4f26482f4 |
| [AI21 Studio 原生接入](../../CoreService/docs/implementation/ai21-sdk.md) |  | dee55080d1be |
| [本地全服务回归与发布缺口](../../CoreService/docs/implementation/release-regression.md) | 2026-09-16：当前发布候选结论; 历史记录; 本轮回归结果; 业务写入排队; 任务清单核对 | 767a3ac41d97 |
| [模型配置与原生适配边界](../../CoreService/docs/implementation/model-integration.md) | 模型选择; Provider 管理; 模型发现与未知能力; 显式连接测试; 独立 embedding 与连接测试 | 317a64f35f8c |
| [前 33 个聊天模型集成核验](../../CoreService/docs/implementation/provider-native-evidence.md) | 可供注册表读取的字段; 必须单独处理的构造路径; 其余映射的交叉核验; 可复查的一手 API 与源码; 限制与未核实项 | 02a7d1c023ca |
| [社区聊天集成证据（ChatMoonshot 至 Tuning Engines）](../../CoreService/docs/implementation/provider-community-evidence.md) | 原生包与构造参数; 兼容协议条目; 非标准工厂; 依赖与平台证据; 不确定项与需如实暴露的状态 | 85d392b187b5 |
| [会话导出、Gist 分享与 Job 恢复](../../CoreService/docs/implementation/exports.md) | 已交付入口; D54/D55：导出与冻结; D56/D57：先预览，再发布; D58：未知结果核对与恢复; 配置与边界 | 86ec33c1f5f5 |
| [附件存储与图片输入](../../CoreService/docs/implementation/artifacts.md) |  | 4492d5459a19 |
| [变更提案、审核与可恢复合入](../../CoreService/docs/implementation/changesets.md) | 提案与审核; 明确选择后的应用; 冲突和中断后的继续; 存储与边界; 验证记录 | e8d78b405dbc |
| [文件工具与原生 Agent 执行](../../CoreService/docs/implementation/file-tools.md) | 当前读取工具; 输入和结果; 权限与取消; 历史与事件; Git 读取 I10e | ad8550daa2f7 |
| [内容搜索工具](../../CoreService/docs/implementation/content-search.md) | I10c：已交付范围; 文件选择与执行; I27a：依赖解析与后续打包 | 3264065ec8a6 |
| [上下文来源联合验收](../../CoreService/docs/implementation/context-provenance.md) | 客户端可用的数据; 已验证的组合 | 8ca5c49e0730 |
| [文件写入、快照与副作用核对](../../CoreService/docs/implementation/file-mutations.md) | 已交付 I10b / I09e; 参数及冲突检查; 持久顺序; 失败、取消和重复派发; 尚未完成 | 82ec91c012ac |
| [文件工具的文本与二进制传输](../../CoreService/docs/implementation/encoded-files.md) | I10d：已交付范围; 读取; 写入、覆盖与删除; 交付限制 | 99cc4fb7f23e |
| [Git 只读工具与会话副本](../../CoreService/docs/implementation/git-reads.md) | I10e：已交付范围; 输入与输出; 临时 Git 读取环境; 验收边界 | 9d32b5762b7e |
| [文件快照内容底座](../../CoreService/docs/implementation/file-snapshots.md) | 已实现：I09a; 已实现：I09b 工作副本准备; 持久性与仍未完成的边界; 框架边界与验证; 文件工具回执与缺失快照（I26g4b） | 24ab18e1f0fb |
| [清空有效上下文与消息操作](../../CoreService/docs/implementation/context-controls.md) | 当前范围; 清空与活动任务; 会话操作 | 131fc28b8fd5 |
| [模型输入估算与上下文超限暂停](../../CoreService/docs/implementation/context-limits.md) | I17b：已交付范围; 计数内容与限制含义; 超限与备用模型; Context 读回与验证边界 | 1f840da0e315 |
| [相关记忆注入与实际上下文读回](../../CoreService/docs/implementation/context-memory.md) | 已交付范围; D59：查询、范围与新鲜度; D60/D61：开关、额度与故障; D62：实际来源与用量; 继续承接 | e117f099c2f5 |
| [记忆事实、关键词索引与恢复](../../CoreService/docs/implementation/memories.md) |  | 9873545284a8 |
| [对话中的即时记忆写入](../../CoreService/docs/implementation/memory-tools.md) | 参数与返回; 开放范围与权限; 来源与恢复; 客户端 API 与兼容性; 验证与框架依据 | a819e4690dce |
| [配置生效、权限收紧与执行恢复验收](../../CoreService/docs/implementation/configuration-continuation.md) | 当前契约; 隔离 MCP 挂载修正; 可复现证据 | 621f2e31bf0b |
| [Fireworks、Together、xAI 与 Perplexity 原生接入](../../CoreService/docs/implementation/partner-sdk-adapters.md) | 安装与端点; Perplexity 两种协议; 复用范围与必要补充; API、模型发现与验证边界 | 2dad08e54f6e |
| [Cerebras、Nebius、SambaNova 与 Upstage 原生接入](../../CoreService/docs/implementation/additional-sdk-adapters.md) | 安装和配置; 原生调用与内容适配; API 与模型列表; 验证及剩余范围; 核验来源 | 40bd17e2f498 |
| [MistralAI、Baseten 与 ClovaX 原生接入](../../CoreService/docs/implementation/mistral-baseten-clova.md) | 安装和端点; 原生执行与兼容点; API、模型发现与验证; NVIDIA 的下一步边界; 核验来源 | 8ed890b7c897 |
| [NVIDIA 原生模型接入](../../CoreService/docs/implementation/nvidia-sdk.md) | 支持范围与安装; 模型与端点由服务配置确定; 受控异步传输; 内容和用量补充; API、验证与未覆盖范围 | 5bb6d9e2218c |
| [社区 Provider 与 LangChain 0.3 兼容](../../CoreService/docs/implementation/legacy-sdk-adapters.md) | 按需安装; 旧框架的输入与输出; 四种接入的具体边界; API、模型发现及验证; 核验来源 | ddaf2012669a |
| [十种社区 Provider 的原生 SDK 接入](../../CoreService/docs/implementation/expanded-community-sdk.md) | 安装矩阵; 原生执行与差异处理; API 与验收边界; 核验来源 | 84d914d9c546 |
| [Apertis、Amazon Nova 与 Sarvam 原生客户端接入](../../CoreService/docs/implementation/native-client-sdk.md) | 安装与端点; 客户端与权限; 消息、思考与工具; 用量与错误; API 与剩余验收 | 9b64abb78d56 |
| [Azure OpenAI 原生部署接入](../../CoreService/docs/implementation/azure-openai.md) | 接入范围; 配置和 API; 认证、冻结和发现边界; 契约和验证 | 544bc558ecf6 |
| [权限判定核心](../../CoreService/docs/implementation/permissions.md) | 已交付：I08c; 当前执行入口与验收边界; 验证 | f980a5e4bc0e |
| [审批记录与可复用授权](../../CoreService/docs/implementation/approvals.md) | 已交付：I08b; 执行边界; 存储与事件; 原生参数编辑 | f1f06c327c6b |
| [后台 Job 审批等待与续队列](../../CoreService/docs/implementation/job-approvals.md) |  | e4c7c292509c |
| [操作身份与副作用核对](../../CoreService/docs/implementation/operations.md) | Gist/Git 核对结果约束（I26g1）; MCP 回执与恢复（I26g3）; 接受变更与进程回执（I26g4a）; 工作副本文件工具（I26g4b）; 工作区外文件与命令快照（I26g4c） | 074da02c93ab |
| [对话中的工作流调用](../../CoreService/docs/implementation/workflow-tools.md) |  | 0b68179f3e51 |
| [工作流草案解析与转换](../../CoreService/docs/implementation/workflow-conversion.md) | 本地静态校验（I22c）; 会话推断（I24d） | d810bfd2c88b |
| [原生工作流运行底座](../../CoreService/docs/implementation/workflow-runtime.md) | 图与状态; 等待、失败与恢复; 调试与验证边界; 资源解析底座（I22d）; 来源管理（I22e） | 2a90c5512e14 |
| [服务与工作区配置管理](../../CoreService/docs/implementation/settings.md) | 权限配置接口（I26g2） | 5898dcb6cd0e |
| [内置命令与补全目录](../../CoreService/docs/implementation/commands.md) |  | fdb4c065c535 |
| [终止任务的显式重试](../../CoreService/docs/implementation/run-retries.md) |  | 4afa7ecc7f31 |
| [开发者扩展注册边界](../../CoreService/docs/implementation/extensions.md) |  | 0687154366d7 |
| [限制、额度与竞品依据](../../CoreService/docs/implementation/limits-and-budgets.md) | 本次决定; 竞品公开证据; 本项目主要限制清单; 文件位置与权限 | 98712a77a262 |
| [Shell 权限、工作副本与消息封存排查](../../CoreService/docs/implementation/shell-permissions.md) | 当前现场; 在客户端修改的位置; 工作文件删除语义; 本次修复 | 9e05dfe34e3c |
| [子任务运行期间通用命令受限：本次排查](../../CoreService/docs/implementation/task-effect-investigation.md) | 实际调用; 原因与边界 | 307dce0d9dc2 |
