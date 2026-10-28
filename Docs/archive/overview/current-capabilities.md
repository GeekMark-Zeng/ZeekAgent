---
status: expired
reviewed: 2026-10-17
---

# CoreService 当前能力

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

状态：当前实现。核对日期：2026-10-17。历史实施、故障分析与发布候选的测试结果应按各自日期阅读；本页描述当前源码的行为。

本服务采用 Python 3.12、FastAPI、LangChain `create_agent`、LangGraph StateGraph、SQLite Saver/Store。Python 源文件直接位于 `CoreService/src/`；安装后的 Python 包名仍为 `zeekagent`，由打包配置映射。Studio 通过 Rust 桥接 HTTP/SSE 使用服务。

## 开发模式与协作

| 模式 | 内部名称 | 当前行为 |
|---|---|---|
| Build | `deepbuild` | 主 Agent 深入实施，保持一个主写入者，按需使用只读专家 |
| UltraBuild | `ultrabuild` | 根据任务收益决定是否并行委派；有工作区且通过任务准入时支持服务托管通用任务及候选变更集成 |

不再提供独立 Plan 模式或 planner 子 Agent。讨论和方案分析在普通会话中完成，`.plan/` 与其他工作区路径使用相同权限；用户明确只要求讨论时不授权实施。

Build／UltraBuild 支持[自动任务约束](../implementation/core-service/task-constraints.md)：识别明确文件、目录和排除项，含糊范围询问用户；运行中收紧或恢复范围保留原任务、子 Agent 文件归属和效果回执。语义识别不等于绝对可靠的权限证明，会话只读权限继续保留。

新会话默认 Build；设置中的 `default_agent` 可改变新会话默认值。同一会话没有切换时沿用当前选择，切换后后续任务继承选择。活动开发任务通过安全交接切换 Build/UltraBuild：收束在途效果、保留进度、检查点、累计耗时和原文件负责人，不重新执行已结算操作。切回 UltraBuild 可以恢复原负责人。普通新消息默认判断是否属于原开发任务，只有不明确时请求用户选择。

开发任务中的文件归属以 `development_id` 为边界，多个实现任务 不得拥有同一文件。子任务验收或模式切换不会随意重置归属；任务结束后下一独立任务重新划分。子 Agent 使用独立任务输入、摘要和上下文，兄弟会话的完整历史不会自动共享。

唯一子 Agent 并发设置为 `limits.subagents_per_run`，默认 5；主 Agent 不占此额度。全服务模型请求另受 `limits.concurrent_model_requests` 控制，默认 10，主/子/辅助请求共享。容量控制不同于“整轮总共只允许调用五次”。

通用委派共用持久任务通道；没有工作区时只读分析也可运行，实现仍要求工作区及精确文件合同。

### 内置 Agent

<a id="agents-tools"></a>

| 名称 | 类型 | 职责 |
|---|---|---|
| deepbuild | 主 | 深入实施、只读协作及整合，界面显示 Build |
| ultrabuild | 主 | 按收益组织通用工作任务，受控集成并行变更 |

六个旧内置子 Agent 已删除。工作任务由主 Agent 在派发时定义 title 和 purpose；用户／工作区自定义模板及工作流节点保留。完整机制见[通用工作 Agent](../implementation/core-service/generic-work-agents.md)。

## 功能导航

| 能力 | 当前实现 | 入口 |
|---|---|---|
| 工作区与会话 | 注册工作区、目录可用性检查、关联、归档/删除；首条消息创建会话与首轮运行，后台生成标题 | [工作区可用性](../../implementation/core-service/workspace-availability.md)、[会话启动](../../implementation/core-service/session-start.md)、[生命周期](../history/core-service/features/resource-lifecycle.md) |
| 会话历史 | 消息、工具组、主/子调用、用量和中英文搜索；冻结历史分页 | [存储去重](../implementation/core-service/stream-storage.md)、[API](../reference/api/api-reference.md) |
| 消息分叉 | 冻结消息前缀，创建独立会话上下文；共享当前工作区文件，不复制在途审批或工具现场 | [分叉](../history/core-service/features/forks.md) |
| 任务控制 | 同会话排队、运行中引导、持久提问、取消、暂停/续跑、显式重试 | [继续](../history/core-service/context-execution-evolution.md)、[重试](../history/core-service/context-execution-evolution.md) |
| 异步子 Agent | 任务合同、文件归属、依赖、消息送达、租约恢复、安全取消、主图等待与自动唤醒 | [任务接口](../../reference/api/async-agent-tasks.md)、[模式接口](../reference/api/build-modes.md) |
| 模块验证流水线 | 有界分析任务按需明确并行串行与调用关系，模块交付即检查，关联组提前联调，最终核对稳定整体版本；原负责人修复及任务共享预算 | [实现与边界](../implementation/core-service/module-verification.md)、[已批准决策](../design/discussions/ultrabuild-module-verification.md) |
| 文件操作 | 读取、目录列举、文件/内容搜索、文本/Base64、摘要 CAS 写入、批量精确编辑、文件/目录删除 | [文件工具](../history/core-service/workspace-tool-evolution.md)、[文件效果](../history/core-service/workspace-tool-evolution.md) |
| Git | 只读状态/差异/日志；显式授权的 commit/pull/push，不擅自创建或切换分支 | [读取](../history/core-service/features/git-reads.md)、[写入](../history/core-service/features/git-writes.md) |
| 命令与进程 | Shell 或 `program`+`argv`，前台/后台进程、输出产物、停止与未知效果核对 | [命令隔离](../implementation/core-service/concurrent-commands.md)、[进程](../history/core-service/features/processes.md) |
| 权限与审批 | 当前会话权限实时应用，角色/工具/文件归属形成独立限制；持久审批与可撤销的精确授权 | [会话权限](../history/core-service/workspace-tool-evolution.md)、[审批](../history/core-service/features/approvals.md) |
| 实际上下文 | 按 Invocation 读取模型真实组装输入、版本/摘要/来源、估算和实际 Provider 用量 | [来源](../history/core-service/features/context-provenance.md)、[限制](../history/core-service/context-execution-evolution.md) |
| Skills 与目录指令 | 内置/用户/项目来源覆盖、严格解析、局部隔离、渐进加载、显式所选技能、作用域 AGENTS.md | [技能](../history/core-service/features/skills.md) |
| 记忆与压缩 | 记忆检索/独立 embedding、提取、自动摘要、工具输出预览、手动压缩与 clear | [记忆](../history/core-service/features/memories.md)、[压缩](../history/core-service/context-execution-evolution.md)、[clear](../../implementation/core-service/context-controls.md) |
| 模型与 Provider | 用户声明模型能力、独立 SDK、发现缓存、显式测试、备用模型、思考强度、云身份和凭据 | [模型](../history/core-service/features/model-integration.md)、[SDK](../history/providers/sdk-runtimes.md)、[强度](../../implementation/core-service/session-model-settings.md) |
| MCP 与 Plugin | 工具目录、受控连接、OAuth、安装计划、依赖冻结及配置启用 | [MCP](../history/core-service/features/mcp-connections.md)、[Plugin](../history/core-service/features/plugins.md) |
| 声明式工作流 | agent/branch/approval/mcp_tool/subgraph 五类节点、不可变版本、并行/汇合、有界循环、调试、对话调用 | [工作流](../history/core-service/workflow-evolution.md)、[转换](../history/core-service/features/workflow-conversion.md) |
| 导出与分享 | HTML/Markdown/JSON、可选附件，冻结内容；Gist 先预览、后显式发布 | [导出](../history/core-service/features/exports.md) |
| 数据恢复 | 当前格式的离线备份/验证/受控恢复；检查点继续与显式历史重放，不回滚外部效果 | [数据库恢复](../history/core-service/features/database-restoration.md)、[执行恢复](../history/core-service/context-execution-evolution.md)、[重放](../history/core-service/context-execution-evolution.md) |

## 工作区、命令与验证边界

文件工具直接访问已注册工作区；`WorkingCopy.storage_mode` 只接受 `workspace`。快照用于差异、收据、恢复和验证，不再提供旧式审核后将工作副本应用回原目录的流程。删除会话/工作区不会删除用户的项目目录。

`workspace_readonly` 不允许写入或执行命令；`workspace_full` 允许工作区读写和受边界约束的命令，具体工作区外访问申请操作授权；`full` 仍受 Agent、工具声明、文件归属、网络目标及未知效果限制。修改会话权限影响之后的派发，已经开始的进程需单独停止。

主 Agent 在通用实现任务运行期间可以通过有限范围快照命令处理独立工作：`write_paths=[]` 丢弃副本中的修改；明确的 `write_paths` 在成功后逐文件检查归属和摘要再写回；未声明范围的通用效果保留独占限制。当前该快照通道要求 Windows 原生隔离、前台、无网络、不提权。其他平台或后端不自动退回无限制宿主执行。

验证依据真实文件、稳定输入和 Process 回执；报告 `passed` 不能替代成功的实际进程。修复后仅重做失败、受影响或过期检查；必要检查受阻时诚实记录未完成。独立快照测试只证明该输入版本，最终交付仍须对整合后的内容验证。报告格式错误最多进行两次无业务工具的格式补救，不重放已完成工具，不把补救失败标记为通过。

子 Agent 的模型恢复耗尽或报告格式补救失败会将脱敏错误和已保存结果返回上层。最终验证允许主 Agent 在源码修复预算之外调整策略；同一失败不反复自动调整，不同失败最多三轮，随后保存进度等待用户决策。取消、权限边界和结果未知的操作仍按原规则处理，详见[错误回传与运行边界](../implementation/core-service/agent-execution.md#子-agent-失败与上层策略调整)。

固定输入的 `run_validation` 当前仅支持 Windows `trusted_local` 原生隔离；其他平台及 `isolated` 容器后端明确受阻。通用 Docker 命令支持不能代替这一验证通道的后端支持，也不能把未运行检查标为通过。

## Provider 接入与模型能力

<a id="providers"></a>

随包目录当前为 `2026-09-16.15`，83 项接入均标记 `available`。这只表示代码适配器已实现，不表示 SDK 已安装、凭据可用、端点支持声明能力或真实账号已验收。完整条目与协议以 [provider_integrations.json](../../../CoreService/src/data/provider_integrations.json) 和 Provider 目录 API 为准；每种特殊 SDK 的限制保留在对应接入文档。

执行模型配置必填 `context_window_tokens` 与 `max_output_tokens`，输入额度为两者之差。`ModelProfile` 不接受旧 `max_input_tokens` 配置；实际 `Context.max_input_tokens` 与发现候选的同名字段仍有各自用途。工具、图片、结构化输出和思考能力是具体模型声明，实际调用仍可能被服务商拒绝。

Provider 删除前检查当前配置、会话、Agent、活动 Run/Job 和工作流依赖。缺少凭据引用明确报告 `credential_missing`，不将其笼统归因为模型不支持。凭据使用系统钥匙环或环境变量引用，响应与日志不包含秘密。

## 存储与当前格式

数据库格式为 `current-8`。服务只打开当前格式；无旧格式转换、Alembic 升级链或历史工具版本分支。当前会话历史、断点、分叉、回放和任务内归属仍是必须保留的产品能力。

流式消息保存一个持久最新状态，对被上下文、分叉或其他恢复边界引用的版本保存不可变内容；普通增量不反复保留完整累计正文。持久搜索使用无正文副本的 contentless FTS，实时输出按需使用临时搜索索引。SSE、分页、快照、检查点仍有各自保留策略，数据库不是无限零增长。

## API、默认设置与验收边界

当前机器契约为 rc.85：163 个操作、123 条路径、340 个 Schema；完整请求/响应以[OpenAPI](../../reference/api/openapi/README.md)和实际 `/openapi.json` 为准。[API 使用说明](../reference/api/api-reference.md)保留通用调用与恢复规则，不在本页重复维护全部接口和字段表。

| 设置 | 默认值 |
|---|---:|
| 主模式 | `deepbuild` |
| 同 Run 子 Agent 并发 | 5 |
| 全服务模型请求并发 | 10 |
| 工具超时 | 120 秒 |
| Run 累计活动时长 | 不设总时限；保留单次工具超时和有界重试 |
| 事件保留 | 7 天 |
| 每线程检查点目标 | 100 个，受依赖保护可超出 |
| 数据库备份目标 | 5 份，受保留规则约束 |
| 自动验证修复上限 | 3 次 |

<a id="boundaries"></a>

当前不提供 PTY/stdin、Python/JS 自由代码工作流节点、第二层子委派、云同步、市场、音视频解析、模型权重管理、microVM 隔离或全平台等价的原生命令隔离。microVM 已纳入后续路线。Windows 构建、本机测试或受控 Provider 替身通过不等于真实供应商账号、Docker、macOS/Linux 或独立环境全部通过；验收见[人工清单](../verification/core-service/user-acceptance.md)与[Provider 矩阵](../verification/provider-acceptance.md)。
