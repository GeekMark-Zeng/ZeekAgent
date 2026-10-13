---
status: current
reviewed: 2026-10-13
---

# CoreService 当前能力

状态：当前实现。核对日期：2026-10-13。历史实施、故障分析与发布候选的测试结果应按各自日期阅读；本页描述当前源码的行为。

本服务采用 Python 3.12、FastAPI、LangChain `create_agent`、LangGraph StateGraph、SQLite Saver/Store。Python 源文件直接位于 `CoreService/src/`；安装后的 Python 包名仍为 `zeekagent`，由打包配置映射。Studio 通过 Rust 桥接 HTTP/SSE 使用服务。

## 开发模式与协作

| 模式 | 内部名称 | 当前行为 |
|---|---|---|
| Build | `deepbuild` | 主 Agent 深入实施，保持一个主写入者，按需使用只读专家；不会强制增加独立 Plan 阶段 |
| UltraBuild | `ultrabuild` | 根据任务收益决定是否并行委派；有工作区且通过任务准入时支持服务托管异步任务和同步委派 |
| 规划 | `plan` | 分析与规划；只读操作及 `.plan/` 的 `write_file` 例外；实现须使用开发模式 |

新会话默认 Build；设置中的 `default_agent` 可改变新会话默认值。同一会话没有切换时沿用当前选择，切换后后续任务继承选择。活动开发任务通过安全交接切换 Build/UltraBuild：收束在途效果、保留进度、检查点、累计耗时和原文件负责人，不重新执行已结算操作。切回 UltraBuild 可以恢复原负责人。普通新消息默认判断是否属于原开发任务，只有不明确时请求用户选择。

开发任务中的文件归属以 `development_id` 为边界，多个 developer 不得拥有同一文件。子任务验收或模式切换不会随意重置归属；任务结束后下一独立任务重新划分。子 Agent 使用独立任务输入、摘要和上下文，兄弟会话的完整历史不会自动共享。

唯一子 Agent 并发设置为 `limits.subagents_per_run`，默认 5；主 Agent 不占此额度。全服务模型请求另受 `limits.concurrent_model_requests` 控制，默认 10，主/子/辅助请求共享。容量控制不同于“整轮总共只允许调用五次”。

持久异步通道要求工作区执行根和可用任务协调器；无工作区的 UltraBuild 专家委派走普通同步子图。Build 的新委派为同步只读，仍能在安全交接后查看和验收原 UltraBuild 任务。

### 内置 Agent

<a id="agents-tools"></a>

| 名称 | 类型 | 职责 |
|---|---|---|
| `deepbuild` | 主 | 深入实现与整合，界面显示 Build |
| `ultrabuild` | 主 | 自适应并行开发与协调 |
| `plan` | 主 | 分析与规划 |
| `developer` | 子 | 按明确任务合同实现自己拥有的文件 |
| `code-reviewer` | 子 | 只读审查正确性、安全与可维护性 |
| `architect` | 子 | 只读架构、接口与方案分析 |
| `tester` | 子 | 测试与验证，执行权限取决于当前调用边界 |
| `researcher` | 子 | 检索和研究官方资料 |
| `devops` | 子 | 部署、CI、脚本和运维；须由实际主 Agent 声明允许 |

内置定义共九个，但每个主 Agent 可以委派的角色不同。UltraBuild 当前允许 developer、code-reviewer、architect、tester、researcher；Build 允许 researcher、tester、code-reviewer；Plan 允许 code-reviewer、architect、researcher。自定义定义和有效覆盖以 `GET /api/v1/agents` 为准，内置列表不表示所有角色对所有模式都可用。子 Agent 不继续向下委派。

## 功能导航

| 能力 | 当前实现 | 入口 |
|---|---|---|
| 工作区与会话 | 注册工作区、目录可用性检查、关联、归档/删除；首条消息创建会话与首轮运行，后台生成标题 | [工作区可用性](../implementation/core-service/workspace-availability.md)、[会话启动](../implementation/core-service/session-start.md)、[生命周期](../history/core-service/features/resource-lifecycle.md) |
| 会话历史 | 消息、工具组、主/子调用、用量和中英文搜索；冻结历史分页 | [存储去重](../implementation/core-service/stream-storage.md)、[API](../reference/api/api-reference.md) |
| 消息分叉 | 冻结消息前缀，创建独立会话上下文；共享当前工作区文件，不复制在途审批或工具现场 | [分叉](../history/core-service/features/forks.md) |
| 任务控制 | 同会话排队、运行中引导、持久提问、取消、暂停/续跑、显式重试 | [继续](../history/core-service/context-execution-evolution.md)、[重试](../history/core-service/context-execution-evolution.md) |
| 异步子 Agent | 任务合同、文件归属、依赖、消息送达、租约恢复、安全取消、主图等待与自动唤醒 | [任务接口](../reference/api/async-agent-tasks.md)、[模式接口](../reference/api/build-modes.md) |
| 文件操作 | 读取、目录列举、文件/内容搜索、文本/Base64、摘要 CAS 写入、批量精确编辑、文件/目录删除 | [文件工具](../history/core-service/workspace-tool-evolution.md)、[文件效果](../history/core-service/workspace-tool-evolution.md) |
| Git | 只读状态/差异/日志；显式授权的 commit/pull/push，不擅自创建或切换分支 | [读取](../history/core-service/features/git-reads.md)、[写入](../history/core-service/features/git-writes.md) |
| 命令与进程 | Shell 或 `program`+`argv`，前台/后台进程、输出产物、停止与未知效果核对 | [命令隔离](../implementation/core-service/concurrent-commands.md)、[进程](../history/core-service/features/processes.md) |
| 权限与审批 | 当前会话权限实时应用，角色/工具/文件归属形成独立限制；持久审批与可撤销的精确授权 | [会话权限](../history/core-service/workspace-tool-evolution.md)、[审批](../history/core-service/features/approvals.md) |
| 实际上下文 | 按 Invocation 读取模型真实组装输入、版本/摘要/来源、估算和实际 Provider 用量 | [来源](../history/core-service/features/context-provenance.md)、[限制](../history/core-service/context-execution-evolution.md) |
| Skills 与目录指令 | 内置/用户/项目来源覆盖、严格解析、局部隔离、渐进加载、显式所选技能、作用域 AGENTS.md | [技能](../history/core-service/features/skills.md) |
| 记忆与压缩 | 记忆检索/独立 embedding、提取、自动摘要、工具输出预览、手动压缩与 clear | [记忆](../history/core-service/features/memories.md)、[压缩](../history/core-service/context-execution-evolution.md)、[clear](../implementation/core-service/context-controls.md) |
| 模型与 Provider | 用户声明模型能力、独立 SDK、发现缓存、显式测试、备用模型、思考强度、云身份和凭据 | [模型](../history/core-service/features/model-integration.md)、[SDK](../history/providers/sdk-runtimes.md)、[强度](../implementation/core-service/session-model-settings.md) |
| MCP 与 Plugin | 工具目录、受控连接、OAuth、安装计划、依赖冻结及配置启用 | [MCP](../history/core-service/features/mcp-connections.md)、[Plugin](../history/core-service/features/plugins.md) |
| 声明式工作流 | agent/branch/approval/mcp_tool/subgraph 五类节点、不可变版本、并行/汇合、有界循环、调试、对话调用 | [工作流](../history/core-service/workflow-evolution.md)、[转换](../history/core-service/features/workflow-conversion.md) |
| 导出与分享 | HTML/Markdown/JSON、可选附件，冻结内容；Gist 先预览、后显式发布 | [导出](../history/core-service/features/exports.md) |
| 数据恢复 | 当前格式的离线备份/验证/受控恢复；检查点继续与显式历史重放，不回滚外部效果 | [数据库恢复](../history/core-service/features/database-restoration.md)、[执行恢复](../history/core-service/context-execution-evolution.md)、[重放](../history/core-service/context-execution-evolution.md) |

## 工作区、命令与验证边界

文件工具直接访问已注册工作区；`WorkingCopy.storage_mode` 只接受 `workspace`。快照用于差异、收据、恢复和验证，不再提供旧式审核后将工作副本应用回原目录的流程。删除会话/工作区不会删除用户的项目目录。

`workspace_readonly` 不允许写入或执行命令，Plan 的计划文件例外不能覆盖会话只读；`workspace_full` 允许工作区读写和受边界约束的命令，具体工作区外访问申请操作授权；`full` 仍受 Agent、工具声明、文件归属、网络目标及未知效果限制。修改会话权限影响之后的派发，已经开始的进程需单独停止。

主 Agent 在 developer 运行期间可以通过有限范围快照命令处理独立工作：`write_paths=[]` 丢弃副本中的修改；明确的 `write_paths` 在成功后逐文件检查归属和摘要再写回；未声明范围的通用效果保留独占限制。当前该快照通道要求 Windows 原生隔离、前台、无网络、不提权。其他平台或后端不自动退回无限制宿主执行。

验证依据真实文件、稳定输入和 Process 回执；报告 `passed` 不能替代成功的实际进程。修复后仅重做失败、受影响或过期检查；必要检查受阻时诚实记录未完成。独立快照测试只证明该输入版本，最终交付仍须对整合后的内容验证。报告格式错误最多进行两次无业务工具的格式补救，不重放已完成工具，不把补救失败标记为通过。

固定输入的 `run_validation` 当前仅支持 Windows `trusted_local` 原生隔离；其他平台及 `isolated` 容器后端明确受阻。通用 Docker 命令支持不能代替这一验证通道的后端支持，也不能把未运行检查标为通过。

## Provider 接入与模型能力

<a id="providers"></a>

随包目录当前为 `2026-09-16.15`，83 项接入均标记 `available`。这只表示代码适配器已实现，不表示 SDK 已安装、凭据可用、端点支持声明能力或真实账号已验收。完整条目与协议以 [provider_integrations.json](../../CoreService/src/data/provider_integrations.json) 和 Provider 目录 API 为准；每种特殊 SDK 的限制保留在对应接入文档。

执行模型配置必填 `context_window_tokens` 与 `max_output_tokens`，输入额度为两者之差。`ModelProfile` 不接受旧 `max_input_tokens` 配置；实际 `Context.max_input_tokens` 与发现候选的同名字段仍有各自用途。工具、图片、结构化输出和思考能力是具体模型声明，实际调用仍可能被服务商拒绝。

Provider 删除前检查当前配置、会话、Agent、活动 Run/Job 和工作流依赖。缺少凭据引用明确报告 `credential_missing`，不将其笼统归因为模型不支持。凭据使用系统钥匙环或环境变量引用，响应与日志不包含秘密。

## 存储与当前格式

数据库格式为 `current-3`。服务只打开当前格式；无旧格式转换、Alembic 升级链或历史工具版本分支。当前会话历史、断点、分叉、回放和任务内归属仍是必须保留的产品能力。

流式消息保存一个持久最新状态，对被上下文、分叉或其他恢复边界引用的版本保存不可变内容；普通增量不反复保留完整累计正文。持久搜索使用无正文副本的 contentless FTS，实时输出按需使用临时搜索索引。SSE、分页、快照、检查点仍有各自保留策略，数据库不是无限零增长。

## API、默认设置与验收边界

当前机器契约为 rc.81：160 个操作、120 条路径、324 个 Schema；完整请求/响应以[OpenAPI](../reference/api/openapi/README.md)和实际 `/openapi.json` 为准。[API 使用说明](../reference/api/api-reference.md)保留通用调用与恢复规则，不在本页重复维护全部接口和字段表。

| 设置 | 默认值 |
|---|---:|
| 主模式 | `deepbuild` |
| 同 Run 子 Agent 并发 | 5 |
| 全服务模型请求并发 | 10 |
| 工具超时 | 120 秒 |
| Run 活动时长上限 | 3600 秒 |
| 事件保留 | 7 天 |
| 每线程检查点目标 | 100 个，受依赖保护可超出 |
| 数据库备份目标 | 5 份，受保留规则约束 |
| 自动验证修复上限 | 3 次 |

<a id="boundaries"></a>

当前不提供 PTY/stdin、Python/JS 自由代码工作流节点、第二层子委派、云同步、市场、音视频解析、模型权重管理、microVM 隔离或全平台等价的原生命令隔离。microVM 已纳入后续路线。Windows 构建、本机测试或受控 Provider 替身通过不等于真实供应商账号、Docker、macOS/Linux 或独立环境全部通过；验收见[人工清单](../verification/core-service/user-acceptance.md)与[Provider 矩阵](../verification/provider-acceptance.md)。
