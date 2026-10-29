---
status: historical
reviewed: 2026-10-20
---

# ZeekAgent 与 Deep Agents 的底层实现对比

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


本文保留截至 2026-10-20 的固定版本源码调查和探针证据。后续已明确采用“参考机制、独立构建”的方向，不引入 Deep Agents SDK；当前待实施方案是[可复用 ZeekAgent 与动态多 Agent 架构](../architecture/create-zeek-agent.md)。下文关于 SDK 组件替换的分析仅说明当时的技术可行性，不构成依赖接入计划。当前产品行为仍以[执行体系设计](../../../design/architecture/agent-execution.md)及[代码实现](../../../implementation/core-service/single-execution.md)为准。

## 结论及其适用范围

ZeekAgent 已经使用 LangChain `create_agent` 和 LangGraph 的图、检查点、中断、消息、结构化输出及中间件。Deep Agents 0.7.28 的 `create_deep_agent` 最终也调用 `create_agent`；主要新增价值是把文件工具、上下文管理、子任务、Skills、Memory 和模型特定适配组合成可配置的执行骨架。把工厂函数换一个名字，并不会自动获得更可靠的工具调用、可复用的质量回执或更快的模型生成。

调查支持统一 ZeekAgent 分散的 Agent 装配，并保留权限、文件归属、隔离、集中集成、任务调度、质量证据及恢复。SDK 的工具命名、文件权限、压缩策略及子任务生命周期与当前产品存在实质差异，值得作为设计比较，而不应直接当作 ZeekAgent 的行为规范。

方向澄清后，目标是自己的 `create_zeek_agent` 完整组件与运行时角色准入，基础原语继续使用 LangChain/LangGraph。上一版 SDK 工厂或组件接入路线已被替代；本文保留其探针结果供理解边界，不要求实施 SDK 适配。

## 调查基线与证据强度

| 项目 | 本次基线 |
|---|---|
| ZeekAgent | 当前 `main`，业务源码提交 `396b4d27a27d220966830dfad664b50a68d1d397`；本轮仅新增调查与方案文档 |
| Python | CoreService 要求 `>=3.12,<3.13`；SDK 要求 `>=3.11,<4` |
| Deep Agents | Python 包 `deepagents==0.7.28`，PyPI 发布日期 2026-10-16 |
| 发布源码 | Git 标签 `deepagents==0.7.28` 对应提交 `9db018bf1b94c11f06ea4f33d69d133c34097e08` |
| 分发包 | wheel SHA-256：`3e2492475d9e6c728262df22a324edd9abb9a0d8d1cb3d4c2593088f63ab89a5` |
| 源码一致性 | wheel 中的 `graph.py`、filesystem、summarization、subagents、工具排除和 backend protocol 六个文件，与上述提交逐字节一致 |
| 行为验证 | 独立临时环境中运行 11 项真实 SDK 探针，全部通过；假模型、内存 backend，真实模型网络调用为 0 |
| 依赖验证 | 锁定当前 CoreService 已安装的 139 个包版本完成 SDK 安装解析 dry-run；解析涉及 56 个包，现有包版本变更为 0，新增 9 个包 |
| 未验证 | 正式应用中接入 SDK 后的完整服务商矩阵、故障恢复、客户端分发及真实任务速度；本次没有修改正式依赖或运行应用 |

版本及源码依据：[PyPI 0.7.28](https://pypi.org/project/deepagents/0.7.28/)、[固定版本的图工厂](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py)。在线指南会继续更新，涉及默认值及扩展行为时以此次固定源码和探针为准。

本地调查材料位于被 Git 忽略的 `.dev/core-service/research/deepagents-20261020/`，包括 wheel、元数据、源码摘要、11 项结果及依赖解析报告；不包含业务数据、凭据或真实任务历史。正式文档保留版本、摘要和可复核结果，不把临时虚拟环境或第三方源码提交到仓库。

## 两套实现真正处于哪一层

ZeekAgent 当前链路：

```text
HTTP/SSE 与会话输入
  → Run / Invocation / Attempt、冻结配置与执行日志
  → RunDriver：资源、取消、事件投影及检查点恢复
  → LangGraph 主图
      → 上下文 / 意图 → create_agent 实现循环
      → 子任务结算 → 验证 ↔ 修复
      → 交付授权 → 无工具最终答复或原答复提交 → 结束
  → 通用任务调度、受控文件/命令、隔离快照与质量回执
```

Deep Agents 0.7.28 默认工厂链路：

```text
模型、tools、backend、profile 及中间件配置
  → 文件系统中间件
  → 默认 general-purpose 子 Agent 与 task 工具
  → 父任务通知、摘要、缺失工具结果补丁
  → 可选异步任务、profile 扩展、Skills
  → 服务商提示缓存、可选 Memory / 人工审批
  → 不支持内容处理
  → LangChain create_agent → LangGraph 编译图
```

第二条描述工厂的装配列表，不表示所有钩子都按同一个方向执行。`before_model`、`after_model` 和 `wrap_model_call` 的嵌套关系不同；迁移必须核对最终模型请求和工具执行，不能只比较列表顺序。[装配源码](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L895)

Deep Agents 可以嵌入我们现有外层 LangGraph。真正需要回答的是由谁拥有每一项状态和副作用，而不是二选一使用 LangGraph 或 SDK。

## 能力对照与复用判断

“直接复用”指使用公共 SDK/API，仍需适配测试；“适配后复用”指保留 ZeekAgent 权威，通过受控入口使用组件；“保留”不代表保留当前所有代码形态。

| 能力 | ZeekAgent 当前实现 | Deep Agents 0.7.28 | 判断 |
|---|---|---|---|
| 模型与工具循环 | 原生 `create_agent`，多处分别装配 | 同一个 `create_agent` 加默认中间件 | 直接复用基础框架；统一装配，删除重复构造 |
| 图与持久恢复 | 原生 LangGraph，业务 Run 与事务化 saver | 接受外部 checkpointer/store | 保留产品生命周期和 saver；SDK 可以作为内层图 |
| 重试与模型备用 | 原生重试及 fallback 的安全封装 | 可配置中间件；部分 profile 自带模型特定处理 | 复用公共原语，保留错误分类和取消语义，避免叠加重试 |
| 文件读取与搜索 | 固定视图、范围授权、分页、摘要、来源 | 内置文件工具与 BackendProtocol | 先保留项目文件工具；内部归档可评估 backend 适配 |
| 写入、删除、命令 | 操作身份、预期摘要、回执、权限和沙箱 | backend 文件方法及字符串 execute | 保留；SDK backend 本身不提供当前业务契约 |
| 并行文件修改 | 精确归属、租约、私有工作副本、受控发布 | 同一次模型响应内的同路径冲突限制 | 不是等价保护，不能替换归属与隔离 |
| 同步子任务 | 通用工作 Agent、持久任务合同与状态 | `task` 调用子图，默认 general-purpose | 保留任务服务；不启用第二套默认任务入口 |
| 后台协作 | 持久调度、依赖、取消、恢复及结果接收 | AgentProtocol 异步子 Agent 客户端 | 协议不同；保留现有调度，后续接协议才有复用价值 |
| 自动摘要 | 真实模型容量、来源保护、手动摘要与摘要复用 | profile 驱动的摘要、历史归档和溢出处理 | 一个压缩控制者；引擎可适配，策略不能直接照搬 |
| 工具大内容归档 | 不可变 ArtifactService、来源和摘要校验 | 文件归档及读取回引 | 可适配内部归档，不能绕过项目写入与回执 |
| 消息存储增量 | 自定义 MainState/WorkerState、原生 saver | 默认 DeepAgentState 使用 DeltaChannel | 有价值但不自动继承；需要状态与恢复专项验证 |
| Skills | 冻结来源、插件完整性、按权限读取 | 渐进发现及技能工具披露 | 可复用披露方式，保留来源、完整性及权限服务 |
| 项目指令 | 按路径装载嵌套 AGENTS 与来源 | Memory 可从文件装载上下文 | 保留当前路径范围和优先级；避免重复装载 |
| 长期记忆 | 有范围、来源、检索与替换的业务服务 | 文件型 Memory 中间件 | 概念不同，不直接替换语义记忆服务 |
| 人工决策与追问 | 原问题身份、结构化回答、权限交集、恢复原工具 | 工具审批与 LangGraph interrupt | 复用底层中断；保留业务问题和权限决定 |
| 结构化输出 | 原生策略、模型能力组合、无效调用有界修复 | 可传 response_format 和模型中间件 | 复用框架；保留能力矩阵、错误分类和修复边界 |
| 缺失工具结果 | 已完成、未执行及结果未知分类 | PatchToolCalls 生成错误 ToolMessage | 只能用于已证实未执行的调用；不能代替核对副作用 |
| 质量门禁 | 快照、检查合同、过程回执、差异复验 | Rubric 可让另一个模型审视输出 | 保留；Rubric 不提供当前可外部核验的执行证据 |
| 最终交付 | 明确阶段、交付授权、消息发布去重 | 普通 Agent 结束及可选评价钩子 | 保留产品交付边界，不以 SDK 返回文本判定完成 |
| 提示缓存 | 当前模型与转换路径上的能力适配 | 装配服务商缓存中间件 | 优先复用公开 LangChain 集成，验证实际请求和命中 |
| 可观测性 | SSE、模型速率、阶段、工具与来源身份 | 原生 callbacks / streaming / LangSmith 元数据 | 复用事件源，保留产品投影及审计身份 |

## 工厂和工具扩展：不能忽略的装配限制

当前源码有 9 处 `create_agent` 调用，不应全部换成重型执行骨架：

| 入口 | 用途 | 目标 |
|---|---|---|
| `runtime/main_graph.py` 实现节点 | 主 Agent 开发循环 | 统一受控执行工厂 |
| `runtime/task_executor.py` | 通用工作任务 | 同一工厂，注入原任务身份和能力交集 |
| `runtime/repair.py` | 验证后调整 | 同一工厂，保留主 Agent 策略自主性与原归属 |
| `runtime/verification_execution.py` | 执行已选定验证命令 | 同一装配入口的最小能力集合，不默认开放开发工具 |
| `runtime/main_graph.py` 最终答复 | 无工具交付 | 轻量装配，保留交付授权，不加载文件/子任务工具 |
| `runtime/intent.py`、`job_models.py`、`summary_runner.py` | 结构化决策、后台处理、摘要 | 按需共享模型装配；不带默认 task、Memory 和文件工具 |
| `application/provider_capability_probe.py` | 服务商实际能力探针 | 保持最小探针，避免默认骨架干扰能力结论 |

SDK 支持自定义 `AgentMiddleware`，同 `.name` 的中间件可替换原装配位置，新名字则插入核心栈之后。这个公共行为提供扩展空间，但仍需验证执行顺序和状态合并。[自定义装配源码](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L211)

本次验证发现三条会让简单替换方案失效的限制：

1. `FilesystemMiddleware` 属于受保护的骨架，不能通过 `excluded_middleware` 直接移除；构造它时显式提供工具集合，必须包含 `read_file`，`tools=[]` 无效。
2. `excluded_tools` 最后按名称排除工具，也排除自定义同名工具。不能先排除 SDK `read_file`，再以相同名称加入我们的 `read_file` 绕过限制。
3. 默认 general-purpose 子 Agent 会带来 `task` 工具；应通过公开的 `GeneralPurposeSubagentProfile(enabled=False)` 明确禁用，再保留原通用任务服务。仅不传 `subagents` 不等于没有默认子 Agent。

如采用完整 SDK 工厂，需要通过公共中间件替换，或为文件工具设计经过验证的命名与 backend 适配；不能调用私有装配函数、猴子补丁或悄悄删除权限钩子。[受保护骨架](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L248)、[文件中间件构造](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/filesystem.py#L1891)、[最终工具排除](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L974)

## 文件、命令、权限与隔离

SDK 的 BackendProtocol 是良好的存储抽象，支持同步/异步读取、编辑、搜索、上传和下载；SandboxBackendProtocol 再增加命令执行。它适合接内存、文件系统、存储或远程沙箱。但是 `awrite(file_path, content)` 没有 ZeekAgent 当前的 operation/attempt/tool_call 身份及目标 CAS 摘要参数，`execute(command, timeout)` 也不等同于我们的受控 program/argv 请求。[BackendProtocol](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/backends/protocol.py#L404)

ZeekAgent 的 `application/file_mutations.py` 将文件调用与 `OperationService`、预期摘要、权限及执行来源连接；任务工作副本、读取视图、发布和集成分别由 `task_workspace.py`、`task_read_view.py`、`task_publication.py`、`change_publication.py` 等负责。这些是副作用的业务边界，不能退化为 backend 里直接 `write_text()`。

SDK 文件权限默认允许没有匹配规则的路径，权限规则主要覆盖其内置文件工具；不会因此限制任意自定义工具、MCP 或命令行的行为。我们的任务约束与权限交集必须仍在实际副作用入口重新检查，不能只在模型看到的工具列表中隐藏工具。[权限指南](https://docs.langchain.com/oss/python/deepagents/permissions)

SDK 会拦截同一次模型响应中对同一文件的后续并行变更，防止一个工具批次自相覆盖。它不拥有跨主 Agent、后台任务、重启和租约世代的文件归属，因此不能替代 `task_file_policy.py`、租约 fence 或集中发布。[同批变更检测](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/filesystem.py#L199)

SDK `max_execute_timeout=3600` 是一次命令的上限，不是整项任务自动暂停的时限。接入时仍应沿用当前单工具时限与有界重试，不恢复已经删除的整项运行 3600 秒限制。

适配 backend 的合理首个范围是服务管理的上下文归档，不是项目文件写入。归档要经现有 ArtifactService，保留 session、来源、摘要与读取授权，存储到受管理的数据区域；不能把 SDK 溢出文件或历史转储落入用户项目目录。将来 micro sandbox 可以接执行接口，不要求这次同时改沙箱实现。

## 上下文、消息与重复读取

ZeekAgent 不是完全自研摘要算法。`native_summary.py` 已使用 LangChain `SummarizationMiddleware` 生成选定历史前缀的摘要；自研部分主要是决定何时压缩、保护哪些事实、怎样记录和复用来源，以及如何恢复。

| 细节 | 当前实现 | SDK 默认及迁移影响 |
|---|---|---|
| 模型容量 | `ModelFactory` 已设置原生 profile 的 `max_input_tokens`、`max_output_tokens` 和能力 | SDK 可以读到真实容量，不能把差异归因为当前没有设置 profile |
| 触发依据 | `ContextCompressionMiddleware` 核对实际候选模型容量、当前输出参数及系统/工具输入 | 有有效 profile 时默认达到 85% 触发，保留约 10%；不能照搬为当前策略 |
| 无容量声明 | 当前走自己的模型声明及校验 | SDK 默认 170,000 token 触发、保留 6 条消息，不是动态真实窗口 |
| 摘要输入 | 当前选中前缀交给原生摘要，显式不裁剪该前缀 | SDK 公开构造器默认摘要输入裁剪至 4,000 token；工厂默认 `None`，二者不同 |
| 历史保存 | 原始消息、结构化摘要及来源身份可追溯 | SDK 保留原消息，另记录摘要事件及有效模型视图；需要映射来源和读取授权 |
| 工具大内容 | 不可变产物和摘要校验，按真实容量决定展开 | SDK 默认按阈值转文件，不具备当前完整业务来源契约 |
| 已写源码 | `write_history.py` 仅在成功且来源可核对时压缩重复源码 | 不能由泛化参数截断取代；失败或未知操作不能被摘要冒充成功 |
| 复验读取 | `review_read_context.py` 对同一输入视图中相同摘要/范围的读取去重 | SDK 通用归档不等于当前范围准确的重复读取优化 |

SDK 默认值依据：[容量默认策略](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/summarization.py#L263)、[构造器](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/summarization.py#L548)、[工厂](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/summarization.py#L1811)。

两套自动摘要同时运行会产生重复模型调用、错误边界和不可追溯的来源。迁移必须只有一个 ContextController 决定有效输入；保留当前容量与保护策略，独立比较 SDK 的归档/摘要执行组件是否真能替换旧组件。文件转引、摘要或只在输入视图隐藏重复内容不是新增 Token 配额。

SDK 默认 `DeepAgentState.messages` 使用 `DeltaChannel`，但我们传入自定义 AgentState 子类并不会自动变成增量存储。即使换成 DeltaChannel，也还要检查外层 MainState、子图复制、checkpoint saver 和序列化成本；它减少的首先是状态存储工作，不代表模型收到更少 Token。[默认状态](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L75)、[自定义状态选择](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L1007)

## 子任务、并行和上下文传递

SDK 同步 `task` 的基本单位是一次子 Agent 调用。默认子任务有独立消息上下文，可并行批量调用，但工具调用在取得子图结果前不返回。独立消息不意味着独立磁盘或独立权限；fork 还可能继承更多父上下文与非私有状态。[子任务实现](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/subagents.py#L647)

ZeekAgent 当前任务单位则是持久合同：目标、输入、依赖、读写集合、归属、租约、候选环境、状态、结果接收和集成回执。`agent_task_scheduler.py` 在恢复时复接既有任务，而不是因为父图继续就重新创建工作副本或再次执行。`TaskExecutor` 可以使用统一的 Agent 工厂，但合同、调度和集成不应交给裸 `task`。

SDK 的异步子任务走 AgentProtocol，支持启动、查询、更新及取消，可以连接自托管服务，并不强制使用云端。当前 ZeekAgent `/api/v1` 不是该协议。直接同时保留两套任务客户端会引入两份状态、取消信号、问题身份和恢复入口；没有明确协议需求时不值得增加这一层。[异步子任务指南](https://docs.langchain.com/oss/python/deepagents/async-subagents)

合理复用边界是“现有调度器调用一个统一编译出的工作 Agent”。是否协作、如何拆分和遇到架构问题是否重设计仍由主 Agent 根据实际收益决定，不恢复内置 architect/developer/tester/reviewer，也不增加强制串行阶段。

## 质量、交付与异常恢复

Deep Agents 的可选 Rubric 使用模型评价输出，可进行有界改进，但不能替代我们绑定真实源码快照、检查定义和过程回执的验证。额外叠加一个默认 judge 反而可能增加模型耗时；本方案不启用。[Rubric 指南](https://docs.langchain.com/oss/python/deepagents/rubric)

ZeekAgent 当前 `verification_selection.py`、`verification_reuse.py`、`verification_delta.py` 等根据检查定义、输入快照、环境和有效回执选择复验；源文件没变也不代表回执一定可复用，源文件变化也不代表全量检查都需重跑。迁移时保留这个判定，只统一检查执行入口和报告装配。

当前交付门禁还有 SDK 默认工厂没有承担的产品职责：实现返回、子任务结算、质量结果、交付授权和最终消息发布是不同边界。`delivery_stage.py` 绑定 Run、generation 和配置摘要，`delivery_publication.py` 对已保存答复去重发布。主 Agent 仍自主选方案；完成状态和外部效果由服务核验。不能重新回到“实现模型说完成就展示最终交付，后面再启动验证”。

SDK `PatchToolCallsMiddleware` 会为没有结果的工具调用补一个错误 ToolMessage，使模型理解工具未正常完成。这只是输入修补，不能知道文件是否已写入、命令是否已生效或远端请求是否成功。把这类补丁当成恢复机制会造成重复副作用。[补丁实现](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/patch_tool_calls.py)

我们的恢复必须继续区分：已有成功回执直接复用；已证实未执行才允许原调用继续；结果未知先核对；不可安全核对时保留检查点并说明原因。`continuation.py`、`run_continuations.py`、`resume_signals.py` 和操作服务负责这项业务。LangGraph 对中断前副作用同样要求幂等，框架持久化不等于外部副作用天然恰好一次。[LangGraph 中断与幂等](https://docs.langchain.com/oss/python/langgraph/interrupts#side-effects-called-before-interrupt-must-be-idempotent)

`ManagedSqliteSaver` 已包装原生 AsyncSqliteSaver，在业务事务、取消和任务租约 fence 中协调检查点写入。SDK 可以接收它；不应为接入 SDK 改成普通内存 saver，也不能仅凭传入 `checkpointer` 就认为业务恢复等价。

SDK 工厂把图递归保护设为 9,999；当前 `graph_budgets.py` 对 Agent 执行段设置 10,000，并单独计算验证调度的保护条件。这些是防止失控循环的最后边界，不是 Token 配额或整项任务的时长限制。迁移必须保留明确的错误类别、检查点和上层反馈，不能再次让验证调度消耗 Agent 的同一份步数后只报通用失败。

## 模型适配、提示词和知识装载

`ModelFactory` 已把真实上下文、输出能力、视觉、工具调用和结构化输出写入原生 profile。服务商 worker 的独立 SDK 环境、凭据授权、能力组合校验、实际候选模型切换和取消链仍由现有 integrations 层承担；SDK 接收 BaseChatModel，不应绕过这层重新按字符串创建默认模型。

`SafeModelFallback` 已复用 LangChain `ModelFallbackMiddleware`，不是另一套从头编写的备用模型循环。保留它对取消、非临时错误和能力不兼容的处理。SDK profile 若又附加重试，应消除重试相乘，确保权限拒绝和停止请求不会被当作瞬时网络故障重试。

`UnsupportedContentMiddleware` 在显式不支持时替换内容，缺失能力声明不能当作严格的能力验证。涉及必需图片或其他不可替代输入时，应保持 ZeekAgent 的明确失败和解释，不让替换占位符悄悄改变任务语义。SDK worker 代理类型还可能影响服务商特定分支，必须核对最终实际 HTTP 请求。[内容处理源码](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/middleware/unsupported_content.py)

SDK 的提示缓存装配使用服务商中间件。可优先复用公开的 LangChain Anthropic 缓存中间件，不依赖 SDK 私有 append helper。缓存标记需穿过当前转换和 worker 边界，并在原生 usage 中测量命中；不能缓存会产生副作用的工具结果或声称所有服务商都可获益。

SDK v0.7 不再默认附加旧版通用基础提示词，任务清单也不是默认启用。ZeekAgent 仍需维护精简且一致的用户语言、阶段、自主策略、工具正确用法及业务约束指导。应删除重复表达，而不是增加第二套默认长提示词。HarnessProfile 及模型 profile 的全局注册还可能影响并发运行，生产接入要在开始前解析和冻结，不在运行中反复修改全局注册表。

还需核对自动匹配的模型 profile，而不只是 SDK 的基础栈。0.7.28 针对特定 Nemotron 3 Ultra 模型内置 `NemotronProgressBudgetMiddleware`，默认按最近用户输入后的 16 次模型消息、48 个工具结果或连续 3 次相同工具调用触发保护，并返回合成 AIMessage；同一 profile 还增加工具/限流重试、策略提示及 `FinalAnswerGuardMiddleware`，后者可能要求模型再答一次。这些不是所有模型的统一默认，却说明“只换工厂，不会改变调用数或自主流程”并不成立。我们不能把这类合成文本当成正式质量结果，也不默认引入模型轮数配额或额外最终润色。[特定模型 profile 源码](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/profiles/harness/_nvidia_nemotron_3_ultra.py#L1021)

该版本 `create_deep_agent` 没有单次调用的 `harness_profile=` 参数，而是按模型解析进程级注册项；公开注册是合并，不是用空 profile 清除原行为。不能设计一个实际不存在的参数，也不能在每个运行前临时重注册、结束后恢复来模拟隔离。公共 API 无法满足每次运行的冻结要求时，应坚持组件式接入。[工厂签名](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/graph.py#L278)、[profile 公开接口](https://github.com/langchain-ai/deepagents/blob/9db018bf1b94c11f06ea4f33d69d133c34097e08/libs/deepagents/deepagents/profiles/__init__.py)

SDK Memory 是文件上下文；当前 `memory_context.py` / `memory_tools.py` 则承担语义检索和来源治理。SDK Skills 可提供渐进披露，但当前 `skill_context.py` 的插件完整性、冻结版本及授权读取必须保留。项目嵌套 AGENTS 的路径装载也不能直接退化为一次读全部文件。详情参考 [Skills](https://docs.langchain.com/oss/python/deepagents/skills) 与 [Memory](https://docs.langchain.com/oss/python/deepagents/memory)。

## 11 项真实 SDK 探针结果

| 探针 | 实际结果 | 对方案的约束 |
|---|---|---|
| 默认子 Agent | 默认工具中出现 `task` | 接入时明确禁用默认 GP，不重复建任务体系 |
| 默认规划工具 | 默认没有 `write_todos` | 不能声称接 SDK 必须增加 Plan 或规划模式 |
| 默认消息通道 | 默认状态使用 DeltaChannel | 存储优化值得评估 |
| 自定义状态通道 | 普通 AgentState 子类使用 BinaryOperatorAggregate | 不能声称传现有状态即可得到 Delta |
| 空文件工具集合 | `tools=[]` 报缺少 `read_file` | 不能用空工具构造方式规避 SDK 文件骨架 |
| 排除文件中间件 | 受保护骨架校验拒绝 | 需要公共替换契约或组件式路线 |
| 排除后加同名工具 | 自定义 `read_file` 未执行，返回工具不可用 | 按名称排除不是内置工具专用开关 |
| 未匹配权限路径 | 只有其他路径 deny 时，虚拟文件仍可写 | SDK 文件规则不能成为唯一授权权威 |
| 摘要 profile | 无 profile 为 170,000；有效 profile 为 0.85 / 0.10 | 不照搬固定阈值和保留比例 |
| 摘要构造器与工厂 | 前者默认 4,000，后者不裁剪选中摘要输入 | 必须显式配置，不能只核对类名 |
| 缺失工具回执补丁 | 补合成错误结果，没有核对任何外部效果 | 不可用作已完成操作的恢复或重试依据 |

上述全部通过。本次只证实 SDK 的这些可观察行为，不证明接入 ZeekAgent 后自动满足我们的约束。探针结果文件为 `sdk-probes.json`；后续实施应把真正采用的组件契约转为仓库内正式兼容性测试，而不是永久依赖临时脚本。

依赖 dry-run 新增包为 `deepagents 0.7.28`、`langchain-google-genai 4.4.2`、`wcmatch 11.1`、`bracex 3.1`、`filetype 1.2.0`、`google-genai 2.31.0`、`google-auth 2.62.0`、`pyasn1-modules 0.4.2`、`pyasn1 0.6.4`。这仅证明当前解释器与已安装约束可以解析，不能替代正式 lock 更新、worker 环境验证、许可证与打包检查。

## 性能判断和当前真正的改造价值

第一收益是减少重复装配和行为漂移：主执行、工作任务、修复和验证命令不再各自决定工具、上下文、回调和错误处理。它主要改善稳定性与维护成本，不应该承诺直接缩短 97% 的模型生成时间。

能影响模型耗时的路径是：减少重复的提示词和源码；按职责披露工具；保留可复用的验证证据；使已满足的质量义务不再触发另一轮模型；对适用服务商稳定缓存前缀；需要时才委派独立任务。上述优化在现有 create_agent 上也可以实现，不能全记为 SDK 替换收益。

DeltaChannel、更少的状态复制和缓存的静态工具描述主要降低本地装配与持久化成本。它们需要分别测量，不与模型输入 Token、输出 tok/s、TTFT、后台任务等待或实际命令时间混为一谈。

本次没有执行真实任务对照，不给出未经验证的提速比例。后续应固定模型、服务商、任务难度和环境能力，对首次实现、增量修复、复验、交付及中断恢复分别记录模型调用数、输入/缓存/输出 Token、重复读取、阶段耗时和副作用次数，同时核对同等质量与权限边界。

## 代码定位与后续阅读

| 需要核对的职责 | 当前代码 |
|---|---|
| 生命周期及外层图 | [driver](../../../../CoreService/src/modules/agent/internal/runtime/driver.py)、[main_graph](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) |
| 工作任务与调度 | [task_executor](../../../../CoreService/src/modules/agent/internal/runtime/task_executor.py)、[scheduler](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_scheduler.py)、[coordinator](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_coordinator.py) |
| 工具装配与写入权威 | [file_tools](../../../../CoreService/src/modules/agent/internal/runtime/file_tools.py)、[file_mutations](../../../../CoreService/src/modules/execution/internal/application/file_mutations.py)、[operations](../../../../CoreService/src/modules/execution/internal/application/operations.py) |
| 归属、私有视图及发布 | [task_file_policy](../../../../CoreService/src/modules/agent/internal/runtime/task_file_policy.py)、[task_read_view](../../../../CoreService/src/modules/execution/internal/runtime/task_read_view.py)、[task_publication](../../../../CoreService/src/modules/agent/internal/runtime/task_publication.py) |
| 压缩及来源 | [context_compression_middleware](../../../../CoreService/src/modules/context/internal/runtime/context_compression_middleware.py)、[native_summary](../../../../CoreService/src/modules/context/internal/runtime/native_summary.py)、[context_tool_middleware](../../../../CoreService/src/modules/context/internal/runtime/context_tool_middleware.py) |
| 质量及交付 | [verification_stage](../../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py)、[verification_reuse](../../../../CoreService/src/modules/agent/internal/runtime/verification_reuse.py)、[delivery_stage](../../../../CoreService/src/modules/agent/internal/runtime/delivery_stage.py) |
| 模型及能力 | [models](../../../../CoreService/src/modules/capabilities/models/internal/integrations/models.py)、[sdk_models](../../../../CoreService/src/modules/capabilities/models/internal/integrations/sdk_models.py)、[model_capabilities](../../../../CoreService/src/modules/capabilities/models/internal/integrations/model_capabilities.py) |
| 恢复及原问题回答 | [continuation](../../../../CoreService/src/modules/agent/internal/runtime/continuation.py)、[resume_signals](../../../../CoreService/src/modules/agent/internal/application/resume_signals.py)、[run_inputs](../../../../CoreService/src/modules/execution/internal/application/run_inputs.py)、[checkpoint_saver](../../../../CoreService/src/modules/storage/internal/persistence/checkpoint_saver.py) |

当前修改、删除条件及实施门禁见[可复用 ZeekAgent 设计](../architecture/create-zeek-agent.md)。[上一版 SDK 改造方案](../architecture/deepagents-harness-migration.md)及[早期 DeepBuild 评估](../discussions/deepagents-evaluation.md)保留为过期历史，不再作为实施路线，也不重新引入模式区分或固定内置子 Agent。
