---
status: expired
reviewed: 2026-10-13
---

# 2026-10-13 文档整理与验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

本轮统一项目说明位置，修正文档与当前源码的差异，并保留设计、讨论和阶段实施证据。不修改 Agent 执行、权限、文件归属或业务存储行为。

## 范围与入口

整理前共有 193 份普通项目 Markdown，分散在根 README、根 docs、CoreService README/docs 与 StudioClient README/docs。原文档树包含 306 个已跟踪文件，其中 192 篇文章和 114 个 API/视觉资源；根 README 保留为简短入口，不再放独立说明。

现在统一到根 `Docs/`，包含 174 篇源文章和一份自动索引：39 篇当前说明、134 篇历史记录、1 篇已确认未来路线；索引本身不计入源文章。以[文档中心](../legacy-documentation-home.md)、[完整目录](../../INDEX.md)和[结构规则](../../STRUCTURE.md)作为入口。原始需求、稳定 Rxx/Dxx 编号、确认设计和实验数字继续可追溯；[时间线](../history/TIMELINE.md)将设计、讨论、决定和实施连接起来。

运行时 Skill、工具指令 AGENTS 和分发许可文件保留加载位置，不混入普通项目指南。临时日志、迁移清单及核对报告保留在被忽略的 `.dev/`。

## 合并与替代

| 原文主题 | 唯一维护位置 |
|---|---|
| Build 效率分析与 v38 改进 | [效率历史](../history/core-service/build-efficiency.md) |
| 模式 v39/v40、异步 v41 与原确认方案 | [模式演进](../history/core-service/build-mode-evolution.md)；当前行为另见[执行机制](../implementation/core-service/agent-execution.md) |
| CoreService 任务清单和进展 | [服务实施历史](../history/core-service/implementation.md) |
| Studio 任务、进展和测试台账 | [客户端实施历史](../history/studio-client/implementation.md) |
| 视觉、模型菜单与设置审查 | [视觉验收历史](../history/studio-client/visual-acceptance.md) |
| 文件读写、编码、搜索、权限和命令演进 | [工作区工具演进](../history/core-service/workspace-tool-evolution.md)；当前行为见[工作区与工具](../implementation/core-service/workspace-and-tools.md) |
| 上下文、记忆、压缩、恢复和回放阶段记录 | [上下文与执行演进](../history/core-service/context-execution-evolution.md)；当前行为见[上下文与存储](../implementation/core-service/context-and-storage.md) |
| 工作流运行与工具阶段记录 | [工作流演进](../history/core-service/workflow-evolution.md) |
| 客户端开发、运行和运维三份指南 | [开发运行手册](../guides/development.md) |
| Provider 预设、参数与编辑说明 | [Provider 与模型](../../guides/providers-and-models.md) |
| 两端 API 操作清单与客户端映射 | [自动生成操作目录](../../reference/api/operations.md)、[当前客户端入口](../overview/studio-capabilities.md) |
| 人工字段参考与 rc 追加片段 | [当前自动生成字段参考](../../reference/api/api-models.md)；原独有注释保留为[历史手册](../history/contracts/api-models-annotated.md) |
| 分散总索引及源码文档哈希表 | [完整目录](../../INDEX.md) |

八组阶段记录合并时移除 21 段完全相同的长段落，独有内容、来源章节和当时验证数字保留。使用指南重新编写为当前行为；历史维护记录和候选发布报告不承担现行使用说明的职责。

## 主要事实修正

- API 以 rc.81 的 160 个操作、120 条路径、324 个模型为准；原生 IPC 移除的目录探测不再列为现行入口。
- 数据库仅支持 `current-3`，没有 Alembic/旧数据库升级链；历史迁移记录明确限定其时点。
- 界面 Build 的内部标识仍为 `deepbuild`；UltraBuild 并发默认 5，模型请求并发默认 10。当前直接修改工作区，任务内文件归属不随安全模式切换释放。
- 模式切换可事务性转交待答复和待审批；未知副作用、活动命令及未确认执行不能假装已完成。
- 持久异步协作需要工作区和协调准入；`run_validation` 当前限 Windows `trusted_local`，不能把 Docker 通用命令能力当作相同验证后端。
- 上下文、Token 和轨迹跟随当前 Agent；上下文 observed 表示模型调用入口已观测输入，不能证明远端收到或推理成功。独立执行详情和消息固定能力已删除。
- Sidecar uv 查找顺序为 `STUDIO_UV → 仓库 bootstrap uv → PATH`。Python 源码位于 `CoreService/src/`，安装模块名仍为 `zeekagent`。

原始确认设计、初期技术栈和决策台账保留历史快照；microVM 标为已确认后续需求，当前未实现。

## 验证记录

| 检查 | 本轮结果及范围 |
|---|---|
| 文档索引 | 174 篇源文档元数据、仓库内链接及内容漂移检查通过；当前文章的 78 个本地锚点另行核对无缺失 |
| 资源保留 | 114 个 API/视觉资源与迁移前 SHA-256 完全相同；未改机器契约或正式截图 |
| 索引工具 | 8 项行为测试通过，覆盖分组/状态、内容漂移、换行、失效链接、引用链接、目录边界和符号链接 |
| 契约生成 | 原有 3 项契约测试及 3 项生成测试通过；新增根目录输出和字段参考行为先失败再修正，完整 324 模型目录与当前规范一致，生成漂移检查通过 |
| CoreService 受影响回归 | 61 项通过：API 清单、OpenAPI YAML/JSON、Provider 证据路径、工作流转换、工作区导出及编辑审批 |
| 前端与静态检查 | 19 项 Provider 契约测试、TypeScript 检查、修改的 Python 文件 Ruff 检查通过 |
| 包元数据与内置服务 | 源码归档和 wheel 构建成功；Sidecar 重新准备并验证导入，4 项打包/启动检查通过 |

未运行完整服务或客户端套件：本批是文档、契约生成支持及引用路径调整，没有修改业务执行逻辑，已覆盖受影响路径和实际打包入口。历史报告中的旧测试结果不计入本轮验证；外部模型账号、跨平台执行、浏览器视觉和发布安装包没有在本轮重新验收。LangChain MCP/v3 beta 提示仍是上游已知提示，不能写成新的失败。

## 核查中发现的现存实现差异

当前 `subagent.event` 的任务生命周期/消息送达载荷与 OpenAPI 的单一调用载荷模型不完全一致，已在[SSE 参考](../../reference/api/api-events.md#已知契约差异subagentevent)注明源码证据和消费者边界。它是本次审查发现的现存契约问题；本轮未修改业务事件或 Schema，不将其写为已修复。

## 原路径追踪

下表列出整理前每篇普通文章的去向。多个来源指向同一目标表示已合并或由唯一维护页面替代；目标页状态和核对日期以完整索引为准。

| Original article | Current destination |
|---|---|
| `CoreService/README.md` | [Docs/guides/core-service.md](../../guides/core-service.md) |
| `CoreService/docs/README.md` | [Docs/README.md](../legacy-documentation-home.md) |
| `CoreService/docs/api/api-events.md` | [Docs/reference/api/api-events.md](../../reference/api/api-events.md) |
| `CoreService/docs/api/api-models.md` | [Docs/history/contracts/api-models-annotated.md](../history/contracts/api-models-annotated.md) |
| `CoreService/docs/api/api-reference.md` | [Docs/reference/api/api-reference.md](../reference/api/api-reference.md) |
| `CoreService/docs/api/async-agent-tasks.md` | [Docs/reference/api/async-agent-tasks.md](../../reference/api/async-agent-tasks.md) |
| `CoreService/docs/api/breaking-changes.md` | [Docs/reference/api/breaking-changes.md](../reference/api/breaking-changes.md) |
| `CoreService/docs/api/build-modes.md` | [Docs/reference/api/build-modes.md](../reference/api/build-modes.md) |
| `CoreService/docs/api/openapi/README.md` | [Docs/reference/api/openapi/README.md](../../reference/api/openapi/README.md) |
| `CoreService/docs/api/openapi/validation-report.md` | [Docs/reference/api/openapi/validation-report.md](../reference/api/openapi/validation-report.md) |
| `CoreService/docs/architecture/api-runtime-contract.md` | [Docs/history/design/api-runtime-contract.md](../history/design/api-runtime-contract.md) |
| `CoreService/docs/architecture/architecture-decisions.md` | [Docs/design/decisions/original-decisions.md](../design/decisions/original-decisions.md) |
| `CoreService/docs/architecture/architecture-design.md` | [Docs/history/design/architecture-design.md](../history/design/architecture-design.md) |
| `CoreService/docs/architecture/build-modes-design.md` | [Docs/design/architecture/build-modes.md](../design/architecture/build-modes.md) |
| `CoreService/docs/architecture/deepbuild-deepagents-evaluation.md` | [Docs/design/discussions/deepagents-evaluation.md](../design/discussions/deepagents-evaluation.md) |
| `CoreService/docs/architecture/developer-multi-agent-design.md` | [Docs/design/discussions/developer-collaboration.md](../design/discussions/developer-collaboration.md) |
| `CoreService/docs/architecture/microvm-sandbox-roadmap.md` | [Docs/roadmap/microvm-sandbox.md](../roadmap/microvm-sandbox.md) |
| `CoreService/docs/architecture/storage-workflow-contract.md` | [Docs/history/design/storage-workflow-contract.md](../history/design/storage-workflow-contract.md) |
| `CoreService/docs/architecture/technical-stack.md` | [Docs/design/architecture/technical-stack.md](../design/architecture/technical-stack.md) |
| `CoreService/docs/implementation/abso-sdk.md` | [Docs/history/providers/abso-sdk.md](../history/providers/abso-sdk.md) |
| `CoreService/docs/implementation/acceptance-ledger.md` | [Docs/verification/core-service/acceptance-ledger.md](core-service/acceptance-ledger.md) |
| `CoreService/docs/implementation/additional-sdk-adapters.md` | [Docs/history/providers/additional-sdk-adapters.md](../history/providers/additional-sdk-adapters.md) |
| `CoreService/docs/implementation/agents.md` | [Docs/history/core-service/features/agents.md](../history/core-service/features/agents.md) |
| `CoreService/docs/implementation/ai21-sdk.md` | [Docs/history/providers/ai21-sdk.md](../history/providers/ai21-sdk.md) |
| `CoreService/docs/implementation/alephant-sdk.md` | [Docs/history/providers/alephant-sdk.md](../history/providers/alephant-sdk.md) |
| `CoreService/docs/implementation/api-contract-audit.md` | [Docs/verification/core-service/api-contract-audit.md](core-service/api-contract-audit.md) |
| `CoreService/docs/implementation/apple-sdk.md` | [Docs/history/providers/apple-sdk.md](../history/providers/apple-sdk.md) |
| `CoreService/docs/implementation/approvals.md` | [Docs/history/core-service/features/approvals.md](../history/core-service/features/approvals.md) |
| `CoreService/docs/implementation/artifacts.md` | [Docs/history/core-service/features/artifacts.md](../history/core-service/features/artifacts.md) |
| `CoreService/docs/implementation/azure-ai-sdk.md` | [Docs/history/providers/azure-ai-sdk.md](../history/providers/azure-ai-sdk.md) |
| `CoreService/docs/implementation/azure-openai.md` | [Docs/history/providers/azure-openai.md](../history/providers/azure-openai.md) |
| `CoreService/docs/implementation/bedrock-sdk.md` | [Docs/history/providers/bedrock-sdk.md](../history/providers/bedrock-sdk.md) |
| `CoreService/docs/implementation/build-efficiency-v38.md` | [Docs/history/core-service/build-efficiency.md](../history/core-service/build-efficiency.md) |
| `CoreService/docs/implementation/build-efficiency.md` | [Docs/history/core-service/build-efficiency.md](../history/core-service/build-efficiency.md) |
| `CoreService/docs/implementation/build-modes-v39.md` | [Docs/history/core-service/build-mode-evolution.md](../history/core-service/build-mode-evolution.md) |
| `CoreService/docs/implementation/build-modes-v40.md` | [Docs/history/core-service/build-mode-evolution.md](../history/core-service/build-mode-evolution.md) |
| `CoreService/docs/implementation/changesets.md` | [Docs/history/core-service/features/changesets.md](../history/core-service/features/changesets.md) |
| `CoreService/docs/implementation/checkpoint-retention.md` | [Docs/history/core-service/features/checkpoint-retention.md](../history/core-service/features/checkpoint-retention.md) |
| `CoreService/docs/implementation/cloud-identity.md` | [Docs/history/providers/cloud-identity.md](../history/providers/cloud-identity.md) |
| `CoreService/docs/implementation/cloudflare-discovery.md` | [Docs/history/core-service/features/cloudflare-discovery.md](../history/core-service/features/cloudflare-discovery.md) |
| `CoreService/docs/implementation/cloudflare-sdk.md` | [Docs/history/providers/cloudflare-sdk.md](../history/providers/cloudflare-sdk.md) |
| `CoreService/docs/implementation/coding-context.md` | [Docs/history/core-service/features/coding-context.md](../history/core-service/features/coding-context.md) |
| `CoreService/docs/implementation/coding-evaluation.md` | [Docs/history/core-service/features/coding-evaluation.md](../history/core-service/features/coding-evaluation.md) |
| `CoreService/docs/implementation/cohere-sdk.md` | [Docs/history/providers/cohere-sdk.md](../history/providers/cohere-sdk.md) |
| `CoreService/docs/implementation/commands.md` | [Docs/history/core-service/features/commands.md](../history/core-service/features/commands.md) |
| `CoreService/docs/implementation/concurrent-commands.md` | [Docs/implementation/core-service/concurrent-commands.md](../implementation/core-service/concurrent-commands.md) |
| `CoreService/docs/implementation/configuration-continuation.md` | [Docs/history/core-service/features/configuration-continuation.md](../history/core-service/features/configuration-continuation.md) |
| `CoreService/docs/implementation/containers.md` | [Docs/history/core-service/features/containers.md](../history/core-service/features/containers.md) |
| `CoreService/docs/implementation/content-search.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/context-compression.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/context-controls.md` | [Docs/implementation/core-service/context-controls.md](../../implementation/core-service/context-controls.md) |
| `CoreService/docs/implementation/context-limits.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/context-memory.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/context-provenance.md` | [Docs/history/core-service/features/context-provenance.md](../history/core-service/features/context-provenance.md) |
| `CoreService/docs/implementation/contextual-sdk.md` | [Docs/history/providers/contextual-sdk.md](../history/providers/contextual-sdk.md) |
| `CoreService/docs/implementation/conversation-pipeline.md` | [Docs/history/core-service/features/conversation-pipeline.md](../history/core-service/features/conversation-pipeline.md) |
| `CoreService/docs/implementation/current-capabilities.md` | [Docs/overview/current-capabilities.md](../overview/current-capabilities.md) |
| `CoreService/docs/implementation/database-restoration.md` | [Docs/history/core-service/features/database-restoration.md](../history/core-service/features/database-restoration.md) |
| `CoreService/docs/implementation/databricks-sdk.md` | [Docs/history/providers/databricks-sdk.md](../history/providers/databricks-sdk.md) |
| `CoreService/docs/implementation/delivery-plan.md` | [Docs/history/core-service/features/delivery-plan.md](../history/core-service/features/delivery-plan.md) |
| `CoreService/docs/implementation/dependency-validation.md` | [Docs/verification/core-service/dependency-validation.md](core-service/dependency-validation.md) |
| `CoreService/docs/implementation/diffbot-sdk.md` | [Docs/history/providers/diffbot-sdk.md](../history/providers/diffbot-sdk.md) |
| `CoreService/docs/implementation/direct-workspace.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/encoded-files.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/execution-recovery.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/expanded-community-sdk.md` | [Docs/history/providers/expanded-community-sdk.md](../history/providers/expanded-community-sdk.md) |
| `CoreService/docs/implementation/exports.md` | [Docs/history/core-service/features/exports.md](../history/core-service/features/exports.md) |
| `CoreService/docs/implementation/extensions.md` | [Docs/history/core-service/features/extensions.md](../history/core-service/features/extensions.md) |
| `CoreService/docs/implementation/external-files.md` | [Docs/history/core-service/features/external-files.md](../history/core-service/features/external-files.md) |
| `CoreService/docs/implementation/file-mutations.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/file-snapshots.md` | [Docs/history/core-service/features/file-snapshots.md](../history/core-service/features/file-snapshots.md) |
| `CoreService/docs/implementation/file-tools.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/forks.md` | [Docs/history/core-service/features/forks.md](../history/core-service/features/forks.md) |
| `CoreService/docs/implementation/git-reads.md` | [Docs/history/core-service/features/git-reads.md](../history/core-service/features/git-reads.md) |
| `CoreService/docs/implementation/git-writes.md` | [Docs/history/core-service/features/git-writes.md](../history/core-service/features/git-writes.md) |
| `CoreService/docs/implementation/gradient-sdk.md` | [Docs/history/providers/gradient-sdk.md](../history/providers/gradient-sdk.md) |
| `CoreService/docs/implementation/huggingface-sdk.md` | [Docs/history/providers/huggingface-sdk.md](../history/providers/huggingface-sdk.md) |
| `CoreService/docs/implementation/index-rebuild.md` | [Docs/history/core-service/features/index-rebuild.md](../history/core-service/features/index-rebuild.md) |
| `CoreService/docs/implementation/installer-toolchain.md` | [Docs/history/providers/installer-toolchain.md](../history/providers/installer-toolchain.md) |
| `CoreService/docs/implementation/interfaze-sdk.md` | [Docs/history/providers/interfaze-sdk.md](../history/providers/interfaze-sdk.md) |
| `CoreService/docs/implementation/job-approvals.md` | [Docs/history/core-service/features/job-approvals.md](../history/core-service/features/job-approvals.md) |
| `CoreService/docs/implementation/kinetica-sdk.md` | [Docs/history/providers/kinetica-sdk.md](../history/providers/kinetica-sdk.md) |
| `CoreService/docs/implementation/kserve-parallel-sdk.md` | [Docs/history/providers/kserve-parallel-sdk.md](../history/providers/kserve-parallel-sdk.md) |
| `CoreService/docs/implementation/legacy-sdk-adapters.md` | [Docs/history/providers/legacy-sdk-adapters.md](../history/providers/legacy-sdk-adapters.md) |
| `CoreService/docs/implementation/limits-and-budgets.md` | [Docs/history/core-service/features/limits-and-budgets.md](../history/core-service/features/limits-and-budgets.md) |
| `CoreService/docs/implementation/litellm-sdk.md` | [Docs/history/providers/litellm-sdk.md](../history/providers/litellm-sdk.md) |
| `CoreService/docs/implementation/mcp-connections.md` | [Docs/history/core-service/features/mcp-connections.md](../history/core-service/features/mcp-connections.md) |
| `CoreService/docs/implementation/memories.md` | [Docs/history/core-service/features/memories.md](../history/core-service/features/memories.md) |
| `CoreService/docs/implementation/memory-extraction.md` | [Docs/history/core-service/features/memory-extraction.md](../history/core-service/features/memory-extraction.md) |
| `CoreService/docs/implementation/memory-tools.md` | [Docs/history/core-service/features/memory-tools.md](../history/core-service/features/memory-tools.md) |
| `CoreService/docs/implementation/mistral-baseten-clova.md` | [Docs/history/providers/mistral-baseten-clova.md](../history/providers/mistral-baseten-clova.md) |
| `CoreService/docs/implementation/model-integration.md` | [Docs/history/core-service/features/model-integration.md](../history/core-service/features/model-integration.md) |
| `CoreService/docs/implementation/model-wrappers.md` | [Docs/history/providers/model-wrappers.md](../history/providers/model-wrappers.md) |
| `CoreService/docs/implementation/modelscope-sdk.md` | [Docs/history/providers/modelscope-sdk.md](../history/providers/modelscope-sdk.md) |
| `CoreService/docs/implementation/native-client-sdk.md` | [Docs/history/providers/native-client-sdk.md](../history/providers/native-client-sdk.md) |
| `CoreService/docs/implementation/nvidia-sdk.md` | [Docs/history/providers/nvidia-sdk.md](../history/providers/nvidia-sdk.md) |
| `CoreService/docs/implementation/oci-sdk.md` | [Docs/history/providers/oci-sdk.md](../history/providers/oci-sdk.md) |
| `CoreService/docs/implementation/operations.md` | [Docs/history/core-service/features/operations.md](../history/core-service/features/operations.md) |
| `CoreService/docs/implementation/partner-sdk-adapters.md` | [Docs/history/providers/partner-sdk-adapters.md](../history/providers/partner-sdk-adapters.md) |
| `CoreService/docs/implementation/permissions.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/pipeshift-sdk.md` | [Docs/history/providers/pipeshift-sdk.md](../history/providers/pipeshift-sdk.md) |
| `CoreService/docs/implementation/plugins.md` | [Docs/history/core-service/features/plugins.md](../history/core-service/features/plugins.md) |
| `CoreService/docs/implementation/pre-release-cleanup.md` | [Docs/history/core-service/features/pre-release-cleanup.md](../history/core-service/features/pre-release-cleanup.md) |
| `CoreService/docs/implementation/predictionguard-sdk.md` | [Docs/history/providers/predictionguard-sdk.md](../history/providers/predictionguard-sdk.md) |
| `CoreService/docs/implementation/processes.md` | [Docs/history/core-service/features/processes.md](../history/core-service/features/processes.md) |
| `CoreService/docs/implementation/progress.md` | [Docs/history/core-service/implementation.md](../history/core-service/implementation.md) |
| `CoreService/docs/implementation/provider-community-evidence.md` | [Docs/reference/providers/provider-community-evidence.md](../reference/providers/provider-community-evidence.md) |
| `CoreService/docs/implementation/provider-native-evidence.md` | [Docs/reference/providers/provider-native-evidence.md](../reference/providers/provider-native-evidence.md) |
| `CoreService/docs/implementation/release-regression.md` | [Docs/verification/core-service/release-regression.md](core-service/release-regression.md) |
| `CoreService/docs/implementation/replays.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/resource-lifecycle.md` | [Docs/history/core-service/features/resource-lifecycle.md](../history/core-service/features/resource-lifecycle.md) |
| `CoreService/docs/implementation/run-continuations.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/run-retries.md` | [Docs/history/core-service/context-execution-evolution.md](../history/core-service/context-execution-evolution.md) |
| `CoreService/docs/implementation/runpod-sdk.md` | [Docs/history/providers/runpod-sdk.md](../history/providers/runpod-sdk.md) |
| `CoreService/docs/implementation/sdk-resolution.md` | [Docs/history/providers/sdk-resolution.md](../history/providers/sdk-resolution.md) |
| `CoreService/docs/implementation/sdk-runtimes.md` | [Docs/history/providers/sdk-runtimes.md](../history/providers/sdk-runtimes.md) |
| `CoreService/docs/implementation/seekrflow-sdk.md` | [Docs/history/providers/seekrflow-sdk.md](../history/providers/seekrflow-sdk.md) |
| `CoreService/docs/implementation/semantic-memory.md` | [Docs/history/core-service/features/semantic-memory.md](../history/core-service/features/semantic-memory.md) |
| `CoreService/docs/implementation/session-model-settings.md` | [Docs/implementation/core-service/session-model-settings.md](../../implementation/core-service/session-model-settings.md) |
| `CoreService/docs/implementation/session-permissions.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/session-start.md` | [Docs/implementation/core-service/session-start.md](../../implementation/core-service/session-start.md) |
| `CoreService/docs/implementation/settings.md` | [Docs/history/core-service/features/settings.md](../history/core-service/features/settings.md) |
| `CoreService/docs/implementation/shell-permissions.md` | [Docs/history/core-service/workspace-tool-evolution.md](../history/core-service/workspace-tool-evolution.md) |
| `CoreService/docs/implementation/shroud-provider.md` | [Docs/history/providers/shroud-provider.md](../history/providers/shroud-provider.md) |
| `CoreService/docs/implementation/skills.md` | [Docs/history/core-service/features/skills.md](../history/core-service/features/skills.md) |
| `CoreService/docs/implementation/source-builds.md` | [Docs/history/core-service/features/source-builds.md](../history/core-service/features/source-builds.md) |
| `CoreService/docs/implementation/sse-recovery.md` | [Docs/history/core-service/features/sse-recovery.md](../history/core-service/features/sse-recovery.md) |
| `CoreService/docs/implementation/stream-storage.md` | [Docs/implementation/core-service/stream-storage.md](../implementation/core-service/stream-storage.md) |
| `CoreService/docs/implementation/subagents.md` | [Docs/history/core-service/features/subagents.md](../history/core-service/features/subagents.md) |
| `CoreService/docs/implementation/synchronous-sdk.md` | [Docs/history/providers/synchronous-sdk.md](../history/providers/synchronous-sdk.md) |
| `CoreService/docs/implementation/task-effect-investigation.md` | [Docs/verification/core-service/task-effect-investigation.md](core-service/task-effect-investigation.md) |
| `CoreService/docs/implementation/task-list.md` | [Docs/history/core-service/implementation.md](../history/core-service/implementation.md) |
| `CoreService/docs/implementation/ultrabuild-async-v41.md` | [Docs/history/core-service/build-mode-evolution.md](../history/core-service/build-mode-evolution.md) |
| `CoreService/docs/implementation/user-acceptance.md` | [Docs/verification/core-service/user-acceptance.md](core-service/user-acceptance.md) |
| `CoreService/docs/implementation/vendor-ripgrep.md` | [Docs/history/core-service/features/vendor-ripgrep.md](../history/core-service/features/vendor-ripgrep.md) |
| `CoreService/docs/implementation/verification-report-recovery.md` | [Docs/history/core-service/features/verification-report-recovery.md](../history/core-service/features/verification-report-recovery.md) |
| `CoreService/docs/implementation/verification.md` | [Docs/history/core-service/features/verification.md](../history/core-service/features/verification.md) |
| `CoreService/docs/implementation/vertex-sdk.md` | [Docs/history/providers/vertex-sdk.md](../history/providers/vertex-sdk.md) |
| `CoreService/docs/implementation/watsonx-sdk.md` | [Docs/history/providers/watsonx-sdk.md](../history/providers/watsonx-sdk.md) |
| `CoreService/docs/implementation/web-tools.md` | [Docs/history/core-service/features/web-tools.md](../history/core-service/features/web-tools.md) |
| `CoreService/docs/implementation/workflow-conversion.md` | [Docs/history/core-service/features/workflow-conversion.md](../history/core-service/features/workflow-conversion.md) |
| `CoreService/docs/implementation/workflow-runtime.md` | [Docs/history/core-service/workflow-evolution.md](../history/core-service/workflow-evolution.md) |
| `CoreService/docs/implementation/workflow-tools.md` | [Docs/history/core-service/workflow-evolution.md](../history/core-service/workflow-evolution.md) |
| `CoreService/docs/implementation/workspace-availability.md` | [Docs/implementation/core-service/workspace-availability.md](../../implementation/core-service/workspace-availability.md) |
| `CoreService/docs/implementation/workspace-transfer.md` | [Docs/history/core-service/features/workspace-transfer.md](../history/core-service/features/workspace-transfer.md) |
| `CoreService/docs/implementation/writer-yutori-sdk.md` | [Docs/history/providers/writer-yutori-sdk.md](../history/providers/writer-yutori-sdk.md) |
| `CoreService/docs/implementation/xinference-sdk.md` | [Docs/history/providers/xinference-sdk.md](../history/providers/xinference-sdk.md) |
| `CoreService/docs/references/langchain-integrations-audit.md` | [Docs/design/research/langchain-integrations-audit.md](../design/research/langchain-integrations-audit.md) |
| `CoreService/docs/references/langgraph-capability-audit.md` | [Docs/design/research/langgraph-capability-audit.md](../design/research/langgraph-capability-audit.md) |
| `CoreService/docs/release/README.md` | [Docs/history/releases/core-service/README.md](../history/releases/core-service/README.md) |
| `CoreService/docs/release/provider-acceptance.md` | [Docs/verification/provider-acceptance.md](provider-acceptance.md) |
| `CoreService/docs/release/rc2.md` | [Docs/history/releases/core-service/rc2.md](../history/releases/core-service/rc2.md) |
| `CoreService/docs/release/third-party.md` | [Docs/reference/third-party.md](../../reference/third-party.md) |
| `CoreService/docs/requirements/pre-design.md` | [Docs/design/requirements/pre-design.md](../design/requirements/pre-design.md) |
| `CoreService/docs/requirements/requirements-coverage.md` | [Docs/design/requirements/requirements-coverage.md](../design/requirements/requirements-coverage.md) |
| `StudioClient/README.md` | [Docs/guides/development.md](../guides/development.md) |
| `StudioClient/docs/api-coverage.md` | [Docs/reference/api/operations.md](../../reference/api/operations.md) |
| `StudioClient/docs/architecture.md` | [Docs/design/architecture/studio-client.md](../design/architecture/studio-client.md) |
| `StudioClient/docs/builtin-providers.md` | [Docs/guides/providers-and-models.md](../../guides/providers-and-models.md) |
| `StudioClient/docs/conversation-trace.md` | [Docs/implementation/studio-client/panels-and-trace.md](../../implementation/studio-client/panels-and-trace.md) |
| `StudioClient/docs/design/brand.md` | [Docs/design/studio-client/brand.md](../../design/studio-client/brand.md) |
| `StudioClient/docs/design/design-qa.md` | [Docs/history/studio-client/visual-acceptance.md](../history/studio-client/visual-acceptance.md) |
| `StudioClient/docs/design/s59-model-picker-qa.md` | [Docs/history/studio-client/visual-acceptance.md](../history/studio-client/visual-acceptance.md) |
| `StudioClient/docs/development.md` | [Docs/guides/development.md](../guides/development.md) |
| `StudioClient/docs/feature-coverage.md` | [Docs/overview/studio-capabilities.md](../overview/studio-capabilities.md) |
| `StudioClient/docs/ipc-protocol.md` | [Docs/reference/studio-ipc.md](../../reference/studio-ipc.md) |
| `StudioClient/docs/main-build-verification.md` | [Docs/verification/studio-client/main-build-verification.md](studio-client/main-build-verification.md) |
| `StudioClient/docs/menu-icon-audit.md` | [Docs/history/studio-client/visual-acceptance.md](../history/studio-client/visual-acceptance.md) |
| `StudioClient/docs/model-parameter-support.md` | [Docs/guides/providers-and-models.md](../../guides/providers-and-models.md) |
| `StudioClient/docs/native-crash-diagnostics.md` | [Docs/verification/studio-client/native-crash-diagnostics.md](studio-client/native-crash-diagnostics.md) |
| `StudioClient/docs/operations.md` | [Docs/guides/development.md](../guides/development.md) |
| `StudioClient/docs/panel-layout.md` | [Docs/implementation/studio-client/panels-and-trace.md](../../implementation/studio-client/panels-and-trace.md) |
| `StudioClient/docs/progress.md` | [Docs/history/studio-client/implementation.md](../history/studio-client/implementation.md) |
| `StudioClient/docs/provider-management.md` | [Docs/guides/providers-and-models.md](../../guides/providers-and-models.md) |
| `StudioClient/docs/release-artifacts.md` | [Docs/verification/studio-client/release-artifacts.md](studio-client/release-artifacts.md) |
| `StudioClient/docs/run-and-debug.md` | [Docs/guides/development.md](../guides/development.md) |
| `StudioClient/docs/runtime-ui-diagnostics.md` | [Docs/verification/studio-client/runtime-ui-diagnostics.md](studio-client/runtime-ui-diagnostics.md) |
| `StudioClient/docs/service-compatibility-audit.md` | [Docs/verification/studio-client/service-compatibility-audit.md](studio-client/service-compatibility-audit.md) |
| `StudioClient/docs/settings-ui-audit.md` | [Docs/history/studio-client/visual-acceptance.md](../history/studio-client/visual-acceptance.md) |
| `StudioClient/docs/source-documents.md` | [Docs/INDEX.md](../../INDEX.md) |
| `StudioClient/docs/tank-battle-smoke.md` | [Docs/verification/studio-client/tank-battle-smoke.md](studio-client/tank-battle-smoke.md) |
| `StudioClient/docs/tasks.md` | [Docs/history/studio-client/implementation.md](../history/studio-client/implementation.md) |
| `StudioClient/docs/testing.md` | [Docs/history/studio-client/implementation.md](../history/studio-client/implementation.md) |
| `StudioClient/docs/ui-communication-audit.md` | [Docs/verification/studio-client/ui-communication-audit.md](studio-client/ui-communication-audit.md) |
| `StudioClient/docs/ui-operation-map.md` | [Docs/reference/api/operations.md](../../reference/api/operations.md) |
| `StudioClient/docs/user-guide.md` | [Docs/guides/studio-client.md](../guides/studio-client.md) |
| `docs/development-artifacts.md` | [Docs/guides/development-artifacts.md](../../guides/development-artifacts.md) |
| `docs/history/2026-09-19-commit-index.md` | [Docs/history/maintenance/2026-09-19-commit-index.md](../history/maintenance/2026-09-19-commit-index.md) |
| `docs/history/2026-09-19-maintenance-baseline.md` | [Docs/history/maintenance/2026-09-19-maintenance-baseline.md](../history/maintenance/2026-09-19-maintenance-baseline.md) |
| `docs/project-structure.md` | [Docs/overview/project-structure.md](../../overview/project-structure.md) |
| `docs/verification/2026-10-12-cleanup.md` | [Docs/verification/shared/2026-10-12-cleanup.md](shared/2026-10-12-cleanup.md) |
| `docs/verification/2026-10-12-service-startup.md` | [Docs/verification/shared/2026-10-12-service-startup.md](shared/2026-10-12-service-startup.md) |
| `README.md` | [Repository entry](../../../README.md) |
