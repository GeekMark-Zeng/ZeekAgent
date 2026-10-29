---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService 当前能力、API 与内置 Provider 清单

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

> 当前格式规则已按用户确认更新：不维护发布前历史兼容。参见[清理说明](features/pre-release-cleanup.md)；本文带日期的旧实施记录保留作过程记录。

[返回文档索引](../../legacy-documentation-home.md) · [任务清单](implementation.md) · [实施记录](implementation.md) · [API 详细参考](../../reference/api/api-reference.md)

2026-10-11补充：新Build运行冻结v38，tester支持受委派范围与CAS约束的原生编辑／删除，命令明确私有TEMP的每次调用生命周期，验证后的64KiB快照可归档旧编辑链；既有验证和审批保持。结构化报告延续v37的有界恢复，并追加经过白名单过滤的请求合约／响应结束诊断。API维持rc.76，无迁移；旧冻结运行不追溯更换配置。74项受影响场景及静态检查通过，真实历史离线请求体积减少10.37%，未将其解释为端到端耗时降幅。详见[专项分析](build-efficiency.md)和[客户端交付记录](../studio-client/implementation.md)。

核对日期：**2026-10-10**。实现基线：RLS01–RLS04 加 CE 编码增强（提交见文末变更记录），包版本 `0.1.0rc2`，设计 API 版本 `1.0.0-rc.76`，内置接入目录修订 `2026-09-16.15`。本页描述当前源码能力；旧实施文档中的分阶段数字和“尚未接入”文字需结合其后续记录阅读。

> 文件执行方式以[直接工作区](workspace-tool-evolution.md)为准，旧工作副本仅保留恢复兼容。

> 会话权限以[会话独立权限](workspace-tool-evolution.md)为准：输入框选择，对活动运行的后续派发立即生效。

## 1. 范围与阅读方式

CoreService 是 **Python 3.12 + FastAPI + LangGraph/LangChain 的本机单用户 Agent 后台服务**，同时提供对话执行和声明式工作流执行。不包含 TUI、桌面、Web 或 IDE 客户端；客户端可通过 HTTP 操作资源，通过 SSE 接收进度。

| 盘点项目 | 当前结果 | 含义 |
|---|---|---|
| 公共业务 API | **156 个操作，116 条路径** | 按 HTTP 方法与完整路径计数；已与运行时 OpenAPI 逐项比对 |
| 设计数据模型 | **318 个 Schema** | 设计规范中的模型数，不等于业务功能数；运行时生成模型的拆分方式可能不同 |
| 内置主 Agent | **2 个** | Build、Plan；另支持自定义主 Agent |
| 内置子 Agent | **5 个** | code-reviewer、architect、tester、researcher、devops |
| 已实现的固定名称 Agent 工具 | **25 个** | 实际暴露受 Agent、模型能力、工作区、权限及运行版本约束；MCP 动态工具另计 |
| 内置命令 / 补全类别 | **12 个 / 5 类** | 服务提供执行与候选数据，客户端负责交互呈现 |
| V1 工作流节点类型 | **5 类** | agent、branch、approval、mcp_tool、subgraph |
| 内置 Provider 接入条目 | **83 项** | 包含 SDK、协议接入和历史别名，不能理解为 83 家独立厂商 |
| 已接通 / 尚待适配的条目 | **83 / 0** | `available` 表示已有执行适配；不保证本机依赖、账号、模型和端点均已就绪 |
| 编码评测工具 | **6 个诊断任务** | 独立验收、真实 HTTP 运行器、成对报告比较；[操作手册](features/coding-evaluation.md)，不将本地替身测试算真实模型得分 |

阅读入口：[功能清单](#features) → [内置 Agent、工具与命令](#agents-tools) → [模型配置](#models) → [全部 Provider](#providers) → [全部 API](#apis) → [运维与默认值](#operations) → [未完成及后续范围](#boundaries)。

接口已接入、原生框架/模拟端点测试通过、真实外部账号验收通过是不同状态。**当前为 0.1.0rc2 增强候选；验证结果见[rc2 记录](../releases/core-service/rc2.md)，真实模型质量和实机/账号验收由维护者执行。** 本页不把接口数量或目录数量换算为完成率。

<a id="features"></a>

## 2. 已有功能清单

新增会话使用首条消息一次创建，立即返回首轮 Run、临时标题及 title_job_id；后台标题不阻塞主任务，手动改名优先。旧空会话创建已移除。[迁移要求](../../reference/api/breaking-changes.md#rc67--rc68首条消息创建会话)。当前源码包含 rc2 之后的此项变更，旧 rc2 分发包不包含它。

### 2.1 本机服务、配置与数据

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 统一后台服务 | 一个服务管理多个工作区，同一会话可由多个客户端连接；客户端断开后已接受任务继续执行 | [健康](../../../reference/api/operations.md#gethealth)、[能力报告](../../../reference/api/operations.md#getcapabilities) |
| 本机访问 | 默认监听 `127.0.0.1:8765`；限制回环地址、Host 和浏览器 Origin；不使用客户端配对凭据或登录 | [服务配置](../../../reference/api/operations.md#getservicesettings) |
| 用户与项目配置 | 用户数据目录默认 `~/.zeek`；项目共享声明在 `.zeek/`；解析覆盖关系、来源摘要、版本和诊断 | [读写服务设置](../../../reference/api/operations.md#patchservicesettings)、[读写工作区配置](../../../reference/api/operations.md#patchworkspaceconfiguration) |
| 配置更新与冻结 | PATCH 按契约更新；新 Run 冻结模型、Agent、权限及资源版本；权限收紧在后续派发边界复核；进程资源类设置明确提示重启 | [配置实现](features/settings.md) |
| Windows 进程退出状态 | 高位 32 位退出码完整保留，守卫退出不因有符号边界溢出而拖到超时 | [退出码验证](../../verification/core-service/release-regression.md#windows-高位退出码补充) |
| 持久化与并发控制 | 用户目录统一 SQLite；业务表、原生 Saver 和 Store 分工；WAL、迁移、持久写入日志、文件摘要冲突检查及重启恢复；同服务业务写事务异步排队，原生 Saver/Store 和外部连接仍遵守 SQLite 锁约束 | [存储契约](../design/storage-workflow-contract.md) |
| 客户端一致性 | 请求幂等、ETag/条件更新、固定分页视图、明确错误状态与诊断；同幂等键不同请求拒绝 | [API 通用规则](../../reference/api/api-reference.md) |

### 2.2 工作区、会话与历史

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 工作区管理 | 注册、查询、改名、归档/恢复；删除工作区级联逻辑删除会话；单独会话删除后台清理私有数据并保留共享引用 | [工作区管理](../../../reference/api/operations.md#listworkspaces) |
| 会话管理 | 创建、列表、查询、标题/归档状态及默认模型/模式更新；支持有工作区和无工作区会话 | [会话管理](../../reference/api/api-reference.md#createsession) |
| 配置生效边界 | 模型、模式、思考强度、窗口及上下文 epoch 在接受时冻结；活动/排队/重启续跑不受之后默认值修改影响，权限收紧与目标撤销仍即时复核 | [配置恢复验收](features/configuration-continuation.md) |
| 会话树 | 保存父子分叉关系，返回可供客户端展示的树 | [会话树](../../../reference/api/operations.md#getsessiontree) |
| 完整历史 | 保存消息版本、角色、主/子调用关联、工具记录及用量；按会话分页、按 ID 读取、中英文搜索 | [历史消息](../../../reference/api/operations.md#listmessages)、[搜索](../../../reference/api/operations.md#searchmessages) |
| 消息分叉 | 先预览并冻结已保存消息边界，再创建独立会话历史；共享当前工作区文件，检查内容完整性和继承授权 | [分叉预览](../../../reference/api/operations.md#previewfork)、[创建分叉](../../../reference/api/operations.md#createfork) |
| 分叉边界 | 新分叉file_snapshot_ref必须为null，不恢复历史文件；不克隆正在执行的工具、审批或子图现场 | [分叉语义](features/forks.md) |
| 资料迁移 | 工作区配置、会话、记忆、Agent、Skill、工作流六类资料可选导出/导入；冻结 ZIP、摘要校验、冲突处理和分步恢复 | [导出](../../../reference/api/operations.md#exportworkspace)、[导入](../../../reference/api/operations.md#importworkspace)、[迁移内容](features/workspace-transfer.md) |

无工作区会话也可在满足权限时通过受控工具读写外部普通文件；不能沿用早期“无工作区一律不能操作文件”的描述。会话目前通过归档管理，API 清单中没有永久删除会话或删除工作区的操作。

### 2.3 任务调度、对话与子 Agent

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 发起和排队 | 提交用户 Turn，服务持有 Run 队列；同会话一个主执行槽，跨会话并行，排队请求按接受顺序处理 | [提交轮次](../../../reference/api/operations.md#createturn)、[查询执行](../../../reference/api/operations.md#getrun) |
| 运行中引导 | 在下一模型/工具安全边界接收已持久化引导；取消、排队和回答分别表达；不会把新输入插入已发送的模型请求 | [运行输入](../../../reference/api/operations.md#submitruninput)、[取消](../../../reference/api/operations.md#cancelrun) |
| 提问与回答 | `ask_user` 产生持久问题，选项为建议且允许自由文本；回答校验后沿原执行线恢复；问题和输入可独立分页读回 | [问题列表](../../../reference/api/operations.md#listrunquestions)、[输入列表](../../../reference/api/operations.md#listruninputs) |
| 原生 Agent 循环 | 外层 StateGraph 与内层 create_agent；模型、工具、中断、检查点、结构化输出和资源生命周期接入原生框架 | [对话执行](features/conversation-pipeline.md) |
| 意图与规划 | 可独立配置意图模型，输出意图、复杂度、预估文件、规划/验证需求及建议子 Agent；简单任务可跳过并记录原因 | [意图与规划](features/conversation-pipeline.md) |
| Plan / Build | Plan 只规划，仅允许 `write_file` 写 `.plan/`，须显式切换 Build 才能实现；Build 可先规划再完成已授权目标 | [Agent 定义](features/agents.md) |
| 子 Agent | 一层委派、独立任务输入和上下文、单独模型/用量/工具记录；支持多个 `@agent` 强制提及，名称错误明确提示；父级权限不放宽 | [子 Agent](features/subagents.md)、[调用列表](../../../reference/api/operations.md#listinvocations) |
| 验证与修复 | 按实际变更、项目检查配置和用户要求选择测试、审查与 lint；保留跳过理由；最多自动修复三次，修复范围受先前变更文件约束 | [验证与修复](features/verification.md) |
| 执行结果 | 主回复、阶段状态/摘要、子 Agent 摘要、真实工具产物、变更提案和各次调用用量可读回 | [调用详情](../../../reference/api/operations.md#getinvocation)、[运行快照](../../../reference/api/operations.md#getrunsnapshot) |
| 明确重试 | 终态 Turn 可显式创建新 Run，保留历史和来源关联；未知副作用须先核对；工作流重试沿固定版本重新开始 | [重试](../../../reference/api/operations.md#retryturn)、[重试边界](context-execution-evolution.md) |

### 2.4 流式输出、观测与恢复

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| SSE 输出 | 正文、Provider 公开 reasoning、工具参数增量、工具输入/结果/错误、子调用、阶段、审批、用量、MCP 状态和工作流节点事件 | [事件订阅](../../../reference/api/operations.md#streamevents)、[完整事件契约](../../../reference/api/api-events.md) |
| 断线续传 | 非空 `Last-Event-ID` 优先于 `after`；所选游标无效时错误，不静默回退 | [SSE 恢复](features/sse-recovery.md) |
| 首次订阅 | 指定 `run_id` 回放该运行仍保留的全部事件；服务级/会话级未带游标从当前时刻开始 | [运行快照](../../../reference/api/operations.md#getrunsnapshot) |
| 事件过期恢复 | 一致快照与游标补齐业务状态、待答问题、输入、审批及调用记录；分页用于读取完整集合 | [快照及输入恢复](features/sse-recovery.md) |
| 用量记录 | 保存实际模型/工具 Attempt、公开 token 用量及可获得的费用信息；估算与 Provider 数据分开，缺失值保持未知 | [尝试列表](../../../reference/api/operations.md#listattempts)、[数据模型](../../../reference/api/api-models.md#usage) |
| 检查点续跑/重放 | 列出保留根检查点；同执行线继续与历史重放分开；历史重放先预检，再显式创建执行，检查当前配置和文件影响 | [检查点](../../../reference/api/operations.md#listcheckpoints)、[预检](../../../reference/api/operations.md#previewresume)、[恢复](../../../reference/api/operations.md#resumerun) |
| 崩溃/取消恢复 | 封存遗留 Attempt 和部分消息、识别原生等待、恢复已接受队列；未确认副作用阻止自动重派发 | [执行恢复](context-execution-evolution.md)、[操作核对](features/operations.md) |

### 2.5 上下文、图片与附件

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 多模态输入 | V1 支持文本和图片；图片通过 Artifact 上传后按 ID 引用；支持 PNG/JPEG/GIF/WebP 的类型识别与模型格式声明检查 | [上传附件](../../../reference/api/operations.md#uploadartifact)、[图片输入](features/artifacts.md) |
| 实际模型投影 | 十八协议及已接入 SDK 使用原生消息转换，保持原始历史/图片；具体模型 `vision` 与用户设置决定资格，目录静态标注不作硬限制 | [模型配置](#models) |
| 模型切换 | 下一轮使用新模型；按新模型投影历史；不兼容历史内容有诊断，固定内容不能静默丢失；当前新图片不得悄悄省略 | [来源与兼容性](features/context-provenance.md) |
| 附件与产物 | 不可变字节、SHA-256 校验、元数据、运行引用、下载及单区间 Range；文本文件和不透明导入/证据包可保存 | [元数据](../../../reference/api/operations.md#getartifact)、[下载](../../../reference/api/operations.md#getartifactcontent)、[产物列表](../../../reference/api/operations.md#listrunartifacts) |
| 项目简报 | 非问候请求按实际读权限注入有界目录/清单/Git 和执行环境事实；哈希及实际输入快照可查，空间不足明确省略 | [项目上下文](features/coding-context.md) |
| 环境与规则输入 | 按实际执行准备目录/运行环境信息、Agent 定义、用户/项目及子目录 AGENTS.md；只注入目标作用域的规则 | [Skill 与作用域指令](features/skills.md) |
| 输入分项诊断 | 系统/对话/工具/输出格式的本地 token 估算与实际观察到的工具名；区分缺失参数和空工具集，计费仍看 Provider 用量 | [增强说明](features/coding-context.md) |
| 上下文读回 | 最近一次实际模型输入的来源、版本、摘要、记忆检索及 token 估算分项；主/子调用可分别查看；无捕获记录返回 404 | [会话 Context](../../../reference/api/operations.md#getsessioncontext)、[调用 Context](../../../reference/api/operations.md#getinvocationcontext) |
| 自动摘要 | 原生摘要中间件、独立可选摘要模型、有界分段/合并、大历史处理、摘要产物与来源验证、兼容缓存复用 | [自动摘要](context-execution-evolution.md) |
| 手动压缩 | 先生成精确预览，再按版本/摘要/有效期应用；应用不再调模型，不删除原历史；适用活动对话在后续调用边界采用 | [手动压缩](../../../reference/api/operations.md#compresscontext) |
| 固定和清空 | pin 保护消息及完整工具组；clear 清除有效上下文/激活状态而保留历史；原始来源和过去调用审计保留 | [固定](../../reference/api/api-reference.md#setcontextpins)、[清空](../../../reference/api/operations.md#clearcontext) |
| 长工具结果 | 模型看有界预览，完整输出存产物，按页继续读取；固定内容和工具调用/结果配对受保护 | [工具输出预览](context-execution-evolution.md) |

上传成功不等于附件自动成为模型输入：图片需显式引用，文本文件可通过文件/产物工具读取。不提供音频、视频或 PDF 等格式的通用解析管线，也不把文件签名检查描述为完整图片解码或恶意内容检测。

### 2.6 长期记忆

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 权威事实存储 | 原生 LangGraph Store 保存用户/项目 namespace 中的 JSON 事实、类别、置信度、来源、状态与版本 | [记忆管理](../../../reference/api/operations.md#creatememory)、[存储边界](features/memories.md) |
| 手动管理 | 创建、列表、读取、修改、删除；显式重新记住可解除对应抑制；手动能力独立于自动提取开关 | [记忆 API](../../../reference/api/operations.md#listmemories) |
| 关键词/语义搜索 | 无 embedding 时中文/英文关键词和过滤仍可用；显式选择 embedding 后支持语义检索；索引结果重读 Store 校验 | [搜索](../../../reference/api/operations.md#searchmemories)、[语义检索](features/semantic-memory.md) |
| 自动相关注入 | 每次实际模型调用前按本轮原始文本及已生效引导/回答检索；用户与当前项目共享 Top-K，正文去重，无文本不猜测 | [记忆注入](context-execution-evolution.md) |
| 注入预算与降级 | 独立 `retrieval_enabled`；完整条目按排名装入预算，超大条目跳过并记录；自动检索故障有诊断并可无记忆继续，显式读取仍报错 | [配置](../../../reference/api/operations.md#patchservicesettings) |
| 永久保留与删除 | `never_forget` 禁止自动过期，不意味着每轮必注入；手动删除记录抑制，避免旧会话重新提取回来 | [记忆更新](../../../reference/api/operations.md#patchmemory) |
| 自动提取 | 默认关闭；启用后成功任务产生持久增量提取 Job，可独立选模型；来源冻结、分段、去重/替代、版本竞争、失败重试/通知和重启恢复 | [提取任务](../../../reference/api/operations.md#listmemoryjobs)、[自动提取](features/memory-extraction.md) |
| 索引维护 | 显式按作用域重建、进度、取消、同任务恢复、部分索引保护及陈旧语义投影清理 | [索引任务](../../../reference/api/operations.md#rebuildmemoryindex)、[重建边界](features/index-rebuild.md) |

**已接入主 Agent 的 `remember_memory` 工具。** 用户明确要求记住时，可在本次对话工具循环中写入 Store，独立于自动提取；支持用户/当前项目作用域、真实用户引用来源、写入权限及故障恢复。Plan、子 Agent、工作流和旧工具版本不开放；来源校验不替代模型对用户意图的理解。见[即时记忆写入](features/memory-tools.md)。

### 2.7 文件、工作副本与变更审核

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 直接工作区 | 原目录直接执行，不创建项目副本或Git工作树；保留受控快照与文件回执 | [执行目录](../../../reference/api/operations.md#getworkingcopy)、[快照](features/file-snapshots.md) |
| 文件读取与搜索 | 分页读取、目录列表、路径 glob、内容搜索；嵌套 gitignore、真实路径/文件身份和有界输出校验 | [文件工具](workspace-tool-evolution.md)、[内容搜索](workspace-tool-evolution.md) |
| 文件写入 | 写入、精确编辑、删除普通文件及工作区子目录；摘要前置条件、前后快照、空目录/执行位、文本编码和 Base64 二进制 | [写入](workspace-tool-evolution.md)、[编码](workspace-tool-evolution.md) |
| 外部文件 | 无工作区或工作区外普通文件可受控读取/修改；精确授权、撤销、参数编辑、跨会话协调与未知结果核对 | [外部文件](features/external-files.md) |
| 变更提案 | 异步冻结新增、修改、删除、唯一内容重命名、二进制及结构依赖；每文件 diff/前后产物可查 | [生成提案](../../../reference/api/operations.md#createchangeset)、[文件变化](../../../reference/api/operations.md#listchangefiles) |
| 接受/拒绝与合入 | 仅用于历史任务文件恢复；原目录预检、冲突暂停、成功项结算、显式中断放弃。直接工作区禁止重复应用 | [审核](../../reference/api/api-reference.md#decidechanges)、[应用](../../reference/api/api-reference.md#applychanges)、[放弃](../../reference/api/api-reference.md#abandonchangeapply) |
| 文件效果核对 | 不可变前后证据；无法证明时保留未知，明确快照缺口；确认收据后恢复避免重复写入 | [操作核对](../../../reference/api/operations.md#resolveoperation) |

### 2.8 Git、Shell、容器与网络工具

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| Git 读取 | 工作区的状态、差异、本地历史与当前分支；隔离临时索引/配置，禁用外部程序和隐式联网 | [Git 只读工具](features/git-reads.md) |
| Git 写入 | 显式 Git Job 和 Agent 的 commit/push/pull；绑定仓库、HEAD、远端及预期结果，强推等逐次确认；受控入口执行 | [Git 写操作](../../../reference/api/operations.md#creategitoperation)、[Git 写入](features/git-writes.md) |
| 本机命令 | `run_shell` 前台/后台执行、超时、输出产物、受控进程 ID、查询/停止及进程树收束 | [进程查询](../../../reference/api/operations.md#listrunprocesses)、[停止](../../../reference/api/operations.md#stopprocess)、[命令执行](features/processes.md) |
| 隔离执行 | `isolated` 使用 Linux 容器；可选 Docker 依赖、镜像准备、非 root 执行、资源/挂载/出网限制、租约与遗留容器核对 | [容器执行](features/containers.md)、[CLI](#operations) |
| 网页抓取 | HTTP(S) 抓取、每跳重定向授权、DNS/地址检查及连接固定、完整内容产物和有界预览 | [网络工具](features/web-tools.md) |
| 联网搜索 | Tavily 默认，Brave 可选；独立搜索凭据、结果/用量和产物；无凭据时诊断，不影响可授权的单独抓取 | [搜索配置](../../../reference/api/operations.md#patchservicesettings) |
| ripgrep 分发 | 固定二进制/摘要/许可证随 wheel 分发；优先内置，其次系统 rg，最后有明确能力边界的 Python 回退 | [分发说明](features/vendor-ripgrep.md) |

接受文件变更只应用内容；commit/push 需要明确指令。`trusted_local` 不是文件系统沙箱；Python 依赖环境也不是操作系统隔离。PTY/交互终端尚不支持。

### 2.9 权限、审批与副作用记录

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 权限交集 | `workspace_readonly`、`workspace_full`、`full`；用户、项目、Agent、父调用、工作流节点和工具范围逐层相交 | [权限设置](features/settings.md#权限配置接口i26g2)、[判定语义](workspace-tool-evolution.md) |
| 工作区文件免确认 | `workspace_full` 范围内受控文件/文档操作不另加高危确认，含已接入的目录删除；仍检查路径、并发内容、Plan 和其他硬限制 | [D47 判定](workspace-tool-evolution.md) |
| 审批 | 提供具体目标、参数、文件/依赖预览；approve/reject，支持的动作可 edit 参数；首个有效决定生效，多客户端结果一致 | [审批列表](../../../reference/api/operations.md#listapprovals)、[提交决定](../../../reference/api/operations.md#decideapproval) |
| 可记住授权 | 普通操作按精确指纹/范围生成 Grant，支持查询、过期、撤销及分叉重校验；高危动作不能靠旧 Grant 普遍放行 | [Grant](../../../reference/api/operations.md#listgrants)、[撤销](../../../reference/api/operations.md#revokegrant) |
| 实时复核 | 审批后继续也检查当前目标、凭据、资源启禁和权限；批准不能扩大冻结/父级硬限制 | [审批恢复](features/approvals.md) |
| Operation 台账 | 记录副作用身份、参数摘要、执行尝试、成功/失败/未知及证据；未知效果必须核对，不能盲目重试 | [运行操作](../../../reference/api/operations.md#listrunoperations)、[读取/核对](../../../reference/api/operations.md#resolveoperation) |
| 后台 Job | 发现、测试、安装、导出、分享、迁移等由服务执行；可持久审批等待；核对未知效果后按当前版本显式恢复同一任务 | [Job](../../../reference/api/operations.md#getjob)、[Job 操作](../../../reference/api/operations.md#listjoboperations)、[恢复](../../../reference/api/operations.md#resumejob) |

`workspace_full` 不自动授权任意本机 Shell、系统修改、凭据读取或 Git 远端写入；也不覆盖 Plan 硬边界。实际审批能力以资源返回的 `allowed_decisions` 为准。

### 2.10 Agent、Skill 与 Plugin 管理

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 默认开发规范 | 七角色采用 zeek.coding/1，补齐探索、修改、验证、审查和交付标准；随 Run 冻结，自定义定义保留覆盖 | [执行规范](features/coding-context.md) |
| Agent 定义 | 内置 Python + 用户/项目 YAML；自定义主/子 Agent；同名 `extends: builtin` 补未声明字段，工具/Skill/子 Agent 列表整项替换 | [Agent CRUD](../../../reference/api/operations.md#listagents)、[继承规则](features/agents.md) |
| Skill 标准 | 目录/SKILL.md、frontmatter、正文及资源；新导入严格校验，已存在生态文件可诊断宽容读取 | [Skill CRUD/校验](../../../reference/api/operations.md#listskills)、[来源](features/skills.md) |
| 渐进加载 | 初次只注入适用名称/描述；`use_skill` 或 `read_file` 读取 Skill 入口加载正文，资源进一步按需读取；allowed-tools 不授予权限 | [Skill 运行](features/skills.md) |
| 多层来源 | Skill 支持内置、旧兼容路径、用户通用/Zeek、项目通用/Zeek；Agent 来源为内置、用户 Zeek、项目 Zeek；保留覆盖和冲突诊断 | [Skill 来源](features/skills.md)、[Agent 来源](features/agents.md) |
| 冻结安装计划 | 本地目录/SKILL.md/ZIP、上传产物、明确 Git 来源；包结构与摘要校验，展示实际冻结包，再显式执行 | [Skill 导入计划](../../../reference/api/operations.md#planskillimport)、[安装执行](../../../reference/api/operations.md#executeinstallationplan) |
| Plugin 组合包 | Skill、MCP 配置、工作流模板组合；独立命名空间，多包并存；裸名不唯一时要求完整名 | [Plugin 管理](../../../reference/api/operations.md#listplugins)、[导入计划](../../../reference/api/operations.md#planpluginimport) |
| Plugin 依赖与生命周期 | 完整 wheel 哈希锁、独立 Python 环境、失败不激活、重启发布恢复；总开关与组件开关相交，移除受引用资源有保护 | [安装与依赖](features/plugins.md) |
| 开发者 Extension | 四类声明：tool、agent_mode、command、workflow_node；Python entry point 元数据发现、命名空间及 Schema 校验 | [扩展边界](features/extensions.md) |

Extension 当前只提供声明注册，不会自动加载第三方实现，不会因此新增可执行工具、命令、Agent 模式或工作流节点。现随包提供调试、审查、API 变更、数据迁移及验证五个开发 Skill，支持禁用/同名覆盖和按需正文加载；实际可用 Skill 通过 `GET /api/v1/skills` 查询。

### 2.11 MCP 与外部凭据

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| MCP 管理 | 用户/项目服务器配置 CRUD，stdio、Streamable HTTP、旧 HTTP+SSE；本机或隔离 stdio，明确目标和环境引用 | [服务器管理](../../../reference/api/operations.md#listmcpservers) |
| 连接生命周期 | 服务持有、按会话隔离/复用；显式连接/关闭、按需连接、健康/空闲清理、取消/重连和停机收束 | [连接](../../../reference/api/operations.md#createmcpconnection)、[实现](features/mcp-connections.md) |
| 动态工具目录 | 原生发现、目录版本、变更通知、逐工具启禁和审批；禁用/目录变化在派发前复核 | [工具列表](../../../reference/api/operations.md#listmcptools)、[工具更新](../../../reference/api/operations.md#patchmcptool) |
| Agent / 工作流调用 | 主 Agent 使用允许的动态 MCP 工具，工作流支持独立 MCP 节点；原生结果、结构化内容、提问和副作用记录 | [MCP 运行](features/mcp-connections.md)、[工作流](workflow-evolution.md) |
| OAuth | 原生 metadata/DCR、授权码+PKCE、授权事务、浏览器回调、令牌交换/刷新、失效与重新授权 | [发起授权](../../../reference/api/operations.md#createmcpauthorization)、[回调](../../../reference/api/operations.md#completeauthorizationcallback) |
| 凭据管理 | Provider、MCP、搜索、GitHub 等凭据使用系统钥匙环支撑的本地加密或环境变量引用；读回不返回秘密值；可撤销 | [凭据创建](../../../reference/api/operations.md#createcredential)、[读取/撤销](../../../reference/api/operations.md#getcredential) |

V1 普通子 Agent 不获得 MCP；Plan 禁止 MCP，即使某个远端工具声明只读。OAuth 是服务访问外部 MCP 的授权，不是客户端登录。无系统钥匙环时可使用环境变量引用，不提供口令解锁或明文落盘备选。

### 2.12 声明式工作流与调试

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 工作流资源 | YAML/JSON 图文档、CRUD、启禁、来源和显示元数据；草案与可执行版本分离 | [工作流管理](../../../reference/api/operations.md#listworkflows) |
| 校验与转换 | 输入/State/输出 Schema、节点/边/引用、受限 JSONLogic、资源/子图依赖与摘要检查；YAML/图结构互转 | [校验](../../../reference/api/operations.md#validateworkflow)、[转换](../../../reference/api/operations.md#convertworkflow) |
| 固定版本 | 发布不可变版本及资源依赖闭包，版本列表/读回；保留版本引用保护 Agent/Provider/MCP/子工作流 | [版本发布](../../../reference/api/operations.md#createworkflowversion) |
| 五类节点 | Agent、条件分支、人工审批、单个 MCP 工具、显式子图；原生 StateGraph/Send/interrupt 和 SQLite checkpoint | [运行底座](workflow-evolution.md) |
| 图执行语义 | 并行派发、all/any 汇合、声明 reducer、有界循环、节点超时、输入/输出校验及错误策略 | [工作流运行](../../../reference/api/operations.md#runworkflow) |
| 故障处理 | 暂停、显式重试、合法替代输出、静态 skip、终止；未知副作用/权限错误不能被普通跳过绕过 | [继续](../../../reference/api/operations.md#resumerun)、[状态更新](../../../reference/api/operations.md#updatedebugstate) |
| 调试 | 公开 State、前/后断点、嵌套显式图路径、原生 super-step 单步、可编辑字段和失败节点输出替代 | [调试状态](../../../reference/api/operations.md#getdebugstate)、[断点](../../../reference/api/operations.md#setbreakpoints)、[单步](../../../reference/api/operations.md#stepworkflow) |
| 对话中运行 | `run_workflow` 绑定精确版本；结果产物和主回复衔接，父权限、共享并发、原生恢复和安全边界引导 | [工作流工具](workflow-evolution.md) |
| 从对话生成草案 | 冻结历史，由模型识别步骤并生成候选工作流；需要用户审阅、保存/编译，不自动激活 | [转换](../../../reference/api/operations.md#convertworkflow)、[草案转换](features/workflow-conversion.md) |

人工审批节点的回答不等于给工具授予权限。单步推进的是原生图 super-step，可能同时推进并行节点，不能解释为只执行一条 Python 语句。Python/JS 代码节点不在 V1；拖拽画布、State 面板和时间轴由客户端实现。

### 2.13 会话导出与 Gist 分享

| 能力 | 当前行为 | 相关 API / 说明 |
|---|---|---|
| 三种格式 | HTML、Markdown、JSON；默认主对话和子 Agent 摘要，JSON 可选择公开工具/子运行详情 | [会话导出](../../../reference/api/operations.md#exportsession) |
| 附件打包 | 无附件为单文件；选图片或产物为 ZIP，稳定 ID、相对链接和清单；缺失/校验失败则导出失败 | [导出实现](features/exports.md) |
| 冻结历史 | 接受导出请求/生成分享预览时冻结已保存内容；后续聊天不改变任务输出 | [冻结规则](features/exports.md) |
| Gist 预览 | 默认公开，可选择可见性；主文档和 UTF-8 文本产物；图片/二进制在排除清单列明，发布前可审核精确内容 | [分享预览](../../../reference/api/operations.md#previewshare) |
| Gist 发布与恢复 | 显式发布，预览默认 30 分钟、一次发布 Job；未知网络结果进入核对状态，同任务恢复不盲目新建 | [发布](../../../reference/api/operations.md#createshare)、[Job 恢复](../../../reference/api/operations.md#resumejob) |

<a id="agents-tools"></a>

## 3. 内置 Agent、工具与命令

### 3.1 七个内置 Agent

| 名称 | 角色 | 内置职责与限制 |
|---|---|---|
| `build` | 主 Agent | 完成开发任务，可声明文件、Git、Shell、Skill、子委派、工作流和 MCP；实际权限逐层检查 |
| `plan` | 主 Agent | 分析与规划；只读工具及 `.plan/` 的 `write_file` 例外；仅委派只读角色，不使用 MCP |
| `code-reviewer` | 子 Agent | 正确性、安全与可维护性审查，不编辑文件 |
| `architect` | 子 Agent | 架构、API、Schema 与取舍分析，不编辑文件 |
| `tester` | 子 Agent | 写入/运行相关测试，分析失败；默认有 write_file，无 edit_file |
| `researcher` | 子 Agent | 搜索、抓取权威资料、读取产物和 Skill |
| `devops` | 子 Agent | 部署、CI、脚本与运维文档，允许其声明的写入和命令工具 |

内置来源见 [builtin/agents.py](../../../../CoreService/src/builtin/agents.py)。Build 默认权限是 `workspace_full`；声明 `run_shell` 不等于可直接运行任意本机命令。主/子 Agent 可分别选择模型；默认 Skill 声明为适用目录，实际资源仍须存在并启用。

### 3.2 二十五个固定名称工具

这些是模型通过 Agent 调用的工具，**不存在统一的公共 `POST /tools/execute` API**。客户端通过提交任务触发 Agent，或使用已列出的资源 API；动态 MCP 工具名和数量由连接目录决定。

| 工具 | 能力 | 关联资源 / 主要边界 |
|---|---|---|
| `read_file` | 读取文本/编码字节及 Skill 资源 | 有界分页、真实路径、权限和完整性 |
| `write_file` | 创建或覆盖文本/二进制文件 | 摘要前置条件、快照；Plan 仅 `.plan/` 文档 |
| `edit_file` | 精确文本替换 | 冲突检测，Plan 不开放此写例外 |
| `delete_file` | 删除普通文件 | 前后证据与权限 |
| `delete_directory` | 删除工作区中的子目录 | 全树盘点、规则加载、摘要和逐项效果记录 |
| `list_directory` | 列出目录内容 | 路径/身份及条目上限 |
| `search_files` | 按路径模式搜索 | 作用域与 gitignore |
| `search_content` | 内容/正则搜索 | ripgrep；回退能力明确报告 |
| `git_status` | 查看工作区 Git 状态 | 受控只读入口 |
| `git_diff` | 查看 Git 差异 | 工作树/索引/提交比较按工具 Schema |
| `git_log` | 查看本地提交历史 | 不隐式访问远端 |
| `git_commit` | 显式提交工作区变更 | 冻结 HEAD、索引和授权 |
| `git_push` | 向明确远端推送 | 目标复核、高危确认与未知结果核对 |
| `git_pull` | 从明确远端拉取 | 干净目录和快进等契约限制 |
| `run_shell` | 前台/后台命令 | 本机或隔离环境、审批、超时、输出产物 |
| `get_process` | 查询受控进程及日志 | 不查询任意系统 PID |
| `stop_process` | 停止受控进程树 | 校验进程归属 |
| `web_search` | Tavily / Brave 搜索 | 独立凭据与目标授权 |
| `web_fetch` | 抓取 HTTP(S) 页面 | 每跳授权、受控网络和完整产物 |
| `read_artifact` | 分页读取文本产物 | 当前会话归属及 UTF-8 边界 |
| `ask_user` | 提问并持久等待回答 | RunQuestion + inputs API |
| `delegate_task` | 一层子 Agent 委派 | 独立上下文、父权限、数量及文件范围 |
| `use_skill` | 渐进加载 Skill 正文 | 不授予额外工具权限 |
| `run_workflow` | 调用已配置工作流版本 | 固定依赖、父权限与原生嵌套恢复 |
| `remember_memory` | 用户明确要求后即时写入长期记忆 | Build/可写自定义主 Agent；真实用户引用、当前作用域、Store 日志和版本 33 |

**目录读回语义：** `Agent.effective_tools` 已正确包含声明中的 `git_commit`、`git_push`、`git_pull`、`run_workflow`，不再为这四项产生未实现告警；未知工具仍单独报告，继承定义和显式空列表按原规则处理。该字段说明声明中哪些工具已经登记，实际调用仍受模型能力、冻结版本、角色、工作区、授权和实时限制约束，不能作为执行许可。

### 3.3 十二个内置命令

客户端可显示 `/` 前缀；`POST /api/v1/commands/execute` 的 `name` 使用下表不带 `/` 的值。命令复用资源服务及权限规则，均要求幂等键；有版本前置条件的命令还需 `expected_version`。

| 命令 | 当前行为 |
|---|---|
| `plan` | 修改会话为 Plan，下一轮生效 |
| `build` | 修改会话为 Build，下一轮生效 |
| `model` | 选择会话模型，下一轮生效 |
| `tree` | 读取会话树 |
| `fork` | 返回指定或最后保存消息的分叉预览，实际创建仍经 forks API |
| `export` | 创建会话导出 Job，默认 Markdown |
| `clear` | 清除有效上下文，保留历史 |
| `help` | 返回全部或指定命令说明 |
| `agents` | 返回作用域内 Agent 候选与诊断 |
| `skills` | 返回作用域内 Skill 候选与诊断 |
| `mcp` | 返回作用域内 MCP 候选与诊断，不自动连接 |
| `permissions` | 查看配置权限层、会话执行模式及相关 Grant |

`GET /catalogs/{kind}` 支持 `agents`、`models`、`skills`、`mcp`、`commands` 五类补全，可按会话与查询词过滤、固定分页；不会为了补全调用模型或访问 Provider 发现接口。详见[命令参数与恢复](features/commands.md)。

<a id="models"></a>

## 4. 模型配置、思考强度与多模态

Provider 是用户/项目配置的端点实例；ProviderIntegration 是随服务提供的接入类型；ModelProfile 是端点下具体模型的执行配置。三个概念分别管理，不能把发现列表或 SDK 的静态能力资料直接当作已验证的执行配置。

| 配置能力 | 当前支持 |
|---|---|
| 协议 | `openai_chat`、`openai_responses`、`anthropic_messages`、`google_genai`、`ollama_chat`、`cohere_chat`、`contextual_generate`、`runpod_jobs`、`kinetica_sql`、`google_vertex`、`anthropic_vertex`、`bedrock_converse`、`watsonx_chat`、`oci_chat`、`oci_deployment`、`apple_foundation`、`kalibr_router`、`spendguard`；ChatXXXX 类名不限制底层 API |
| 自定义端点 | 前三种协议可省略/null `integration_id`；Gemini/Ollama/Cohere 原生协议须选择对应内置 SDK；`base_url` 始终明确填写；内置目录建议地址不覆盖用户地址 |
| 模型选择顺序 | 本轮显式 → 会话 → 主 Agent 显式 → 工作区 → 服务默认；本轮显式 null 跳过会话选择；完全缺失则提示配置 |
| 能力声明 | 具体模型的 vision、图片格式、tool_calling、structured_output、reasoning 等；用户声明优先于过时的目录/SDK 资料 |
| 总上下文窗口 | `context_window_tokens` 为共享输入/输出窗口，可用输入额度 = 总窗口 − 本次 `max_output_tokens` |
| 旧输入额度 | `max_input_tokens` 保留兼容，与总窗口二选一；已经是输入额度，不再次扣减输出 |
| 思考强度 | 模型级 `reasoning_effort`；可选 `reasoning_effort_levels` 校验范围；需声明 `reasoning=true`；空列表表示未知 |
| 强度默认值 | 省略/null 不向端点传强度，使用端点默认；不猜测最终档位，不静默更换无效值 |
| 强度生效边界 | Run 接受时冻结；新运行使用新配置；主/子、摘要、意图和 fallback 各使用自己的 Profile；暂无会话/单轮强度覆盖字段 |
| 图片输入 | 按实际模型与用户设置发送；目录标为“不支持多模态”不能硬禁用；适配器无法编码或端点拒绝时报告真实错误 |
| 模型发现 | 显式 Job 通过所选协议列出远端模型；Gemini 使用原生分页列表，Ollama 读取本地模型列表，Groq 使用原生路径前缀；未知字段保持 null，缓存不覆盖手动声明，不自动生成 Profile |
| 连接测试 | 显式最小聊天或 embedding 测试，记录真实响应/失败诊断和用量；不会仅因启用或读目录就调用模型 |
| 备用与重试 | 原生瞬时错误重试及冻结 fallback 链；权限/参数等错误不跨模型盲目重试；每次尝试记录具体模型 |
| embedding | 独立 OpenAI 兼容端点/凭据/model；`dimensions` 表示期望返回宽度，显式 `request_dimensions` 才发送同名请求字段；两者须一致 |
| embedding 测试 | 使用 Provider 的 embedding 配置，同时传聊天 `model_ref` 拒绝；不自动猜测 embedding Provider |

思考强度映射如下，保持 LangChain 原生模型调用方式，不需要新增 LangGraph 思考节点：

| 协议 | 发往端点的字段 |
|---|---|
| `openai_chat`（OpenRouter 除外） | `reasoning_effort` |
| `openai_chat` + `chatopenrouter` | `reasoning.effort` |
| `openai_responses` | `reasoning.effort` |
| `anthropic_messages` | `output_config.effort` |
| `google_genai` | 原生 thinking 配置；已锁 SDK 序列化为 `generationConfig.thinkingConfig.thinking_level` |
| `ollama_chat` | `think`；并用 `num_ctx` 设置总窗口、`num_predict` 设置输出上限 |
| `cohere_chat` | thinking.type；none → disabled，enabled → enabled，其他档位拒绝；未配置保持模型默认 |

Cerebras、Nebius、SambaNova、Upstage 原生路线均传 reasoning_effort；Cerebras 的锁定 SDK 仅接受 low/medium/high，其他值明确失败。SambaNova 图片复用标准 OpenAI 格式转换；另外三家的公开 reasoning 转为标准消息块，见[本批适配](../providers/additional-sdk-adapters.md)。

Context 只记录本次实际请求值和公开来源。Provider 返回的 reasoning 文本与 token 数可观测，但不承诺取得模型未公开的内部思考。未知 token/费用不填零；V1 没有硬预算拦截，也没有全厂商价目表自动维护功能。

配置入口是 [POST Provider](../../../reference/api/operations.md#createprovider)、[PATCH Provider](../../../reference/api/operations.md#patchprovider) 的 `definition.model_profiles`。完整字段、约束与示例见 [ModelProfile](../../../reference/api/api-models.md#modelprofile) 和[模型集成](features/model-integration.md)。

<a id="providers"></a>

## 5. 全部内置 Provider 接入目录

以下 **83 项完整取自随包的 [provider_integrations.json](../../../../CoreService/src/data/provider_integrations.json)**，没有从实时网页猜测当前服务能力。它们都是 `built_in=true`；`available/pending` 是执行适配状态，属于不同维度。

目录 API：[GET /provider-integrations](../../../reference/api/operations.md#listproviderintegrations)、[GET /provider-integrations/{integration_id}](../../../reference/api/operations.md#getproviderintegration)。返回原名、稳定 ID、接入种类、包/导入类、文档链接、别名、协议、建议端点和依赖限制；目录有限且一次返回，不加载可选 SDK、不联网探测、不自动安装或创建 Provider。

### 5.1 已接通的 83 项

共 **86 种“接入条目 × 协议”组合**。这里的“已接通”仍要求实际端点、模型声明、凭据、权限以及所需环境满足条件。

| 序号 | 目录原名 | integration_id | 目录包名 | 已支持协议 | 执行路线 / 前置条件 |
|---|---|---|---|---|---|
| 1 | AzureChatOpenAI | `azurechatopenai` | `langchain-openai` | `openai_chat` | 核心原生 Azure 客户端；API Key、资源根、显式 API 版本与部署名；不需要独立 SDK |
| 2 | ChatOpenAI | `chatopenai` | `langchain-openai` | `openai_chat`、`openai_responses` | 复用所选协议的受控原生客户端 |
| 3 | vLLM | `vllm` | `langchain-openai` | `openai_chat` | 连接现有 vLLM 推理服务器 |
| 4 | ChatAnthropicVertex | `chatanthropicvertex` | `langchain-google-vertexai` | `anthropic_vertex` | 独立原生 SDK；72 包锁、明确项目/区域、原生 Anthropic Vertex 与标准思考块 |
| 5 | ChatVertexAI | `chatvertexai` | `langchain-google-vertexai` | `google_vertex` | 独立原生 SDK；72 包锁、明确项目/区域、Gemini REST SSE 与思考签名 |
| 6 | ChatAnthropic | `chatanthropic` | `langchain-anthropic` | `anthropic_messages` | 复用所选协议的受控原生客户端 |
| 7 | ChatAnthropicTools | `chatanthropictools` | `langchain-anthropic` | `anthropic_messages` | 显式别名到 ChatAnthropic |
| 8 | ChatGoogleGenerativeAI | `chatgooglegenerativeai` | `langchain-google-genai` | `google_genai` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；Gemini Developer API v1beta |
| 9 | ChatBedrock | `chatbedrock` | `langchain-aws` | `bedrock_converse` | 独立原生 SDK；46 包锁、明确区域/API Key、Converse 二进制流与模型 ARN |
| 10 | ChatOllama | `chatollama` | `langchain-ollama` | `ollama_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；须已有 Ollama 服务与模型 |
| 11 | ChatDatabricks | `chatdatabricks` | `databricks-langchain` | `openai_chat` | 独立原生 SDK；155 包锁、明确 serving endpoint、受控凭据与公开 custom_outputs |
| 12 | ChatGroq | `chatgroq` | `langchain-groq` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；base_url 为服务根，SDK 添加 /openai/v1 |
| 13 | ChatHuggingFace | `chathuggingface` | `langchain-huggingface` | `openai_chat` | 独立原生远端 SDK；42 包锁，不初始化本地 pipeline/模型权重，受控 HTTP factory |
| 14 | ChatLiteLLM | `chatlitellm` | `langchain-litellm` | `openai_chat` | 独立原生 SDK；75 包锁，固定 Chat 端点/模型，禁用自动协议切换，只采信实际 Provider 用量 |
| 15 | AzureAIChatCompletionsModel | `azureaichatcompletionsmodel` | `langchain-azure-ai` | `openai_chat` | 独立原生 SDK；72 包锁、官方当前 OpenAI API 类别名、受控凭据与完整流用量 |
| 16 | ChatFireworks | `chatfireworks` | `langchain-fireworks` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；base_url 为 /inference 根，SDK 添加 /v1 |
| 17 | ChatMistralAI | `chatmistralai` | `langchain-mistralai` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；具体模型/用户声明决定能力 |
| 18 | ChatOpenRouter | `chatopenrouter` | `langchain-openrouter` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref |
| 19 | ChatCohere | `chatcohere` | `langchain-cohere` | `cohere_chat` | 独立原生 V2 SDK；46 包锁，完整工具 Schema、思考开关与原生模型分页 |
| 20 | ChatXAI | `chatxai` | `langchain-xai` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；本阶段使用 Chat Completions |
| 21 | ChatNVIDIA | `chatnvidia` | `langchain-nvidia-ai-endpoints` | `openai_chat` | 独立原生 SDK；固定 1.4.3；明确模型/端点，标准 NIM Chat 路线，无隐式发现或旧 VLM/202 轮询 |
| 22 | ChatDeepSeek | `chatdeepseek` | `langchain-deepseek` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref |
| 23 | ChatWatsonx | `chatwatsonx` | `langchain-ibm` | `watsonx_chat` | 独立原生 SDK；54 包源码锁、项目/空间、IAM 或 Bearer、基础模型目录发现 |
| 24 | ChatPerplexity | `chatperplexity` | `langchain-perplexity` | `openai_chat`、`openai_responses` | 独立原生 SDK；两种协议显式选择；函数工具需 Responses 及相应模型 |
| 25 | ChatCerebras | `chatcerebras` | `langchain-cerebras` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；强度与图片依具体模型声明 |
| 26 | ChatBaseten | `chatbaseten` | `langchain-baseten` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；具体模型/用户声明决定能力；Model APIs 或明确的兼容部署基址 |
| 27 | ChatOCIGenerativeAI | `chatocigenerativeai` | `langchain-oci` | `oci_chat` | 独立原生 SDK；67 包锁、明确 compartment/dialect、官方请求签名 |
| 28 | ChatOCIModelDeployment | `chatocimodeldeployment` | `langchain-oci` | `oci_deployment` | 独立原生 SDK；67 包锁、明确部署根、官方签名与固定推理路由 |
| 29 | ChatTogether | `chattogether` | `langchain-together` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；保留公开 reasoning |
| 30 | ChatSambaNova | `chatsambanova` | `langchain-sambanova` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；强度与图片依具体模型声明 |
| 31 | ChatQwen | `chatqwen` | `langchain-qwq` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref |
| 32 | ChatQwQ | `chatqwq` | `langchain-qwq` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref |
| 33 | ChatUpstage | `chatupstage` | `langchain-upstage` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；强度与图片依具体模型声明；仅聊天，不启用文档解析/分词器下载 |
| 34 | ChatMoonshot | `chatmoonshot` | `langchain-moonshot` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref |
| 35 | ChatClovaX | `chatclovax` | `langchain-naver` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；具体模型/用户声明决定能力；CLOVA Studio 的 /v1/openai 路线 |
| 36 | ChatAI21 | `chatai21` | `langchain-ai21` | `openai_chat` | 独立原生 Studio SDK；49 包旧版锁，受控同步 HTTP、完整图片/工具/参数流 |
| 37 | ChatParallel | `chatparallel` | `langchain-parallel` | `openai_chat` | 独立原生 SDK；42 包锁、原生构造及来源信息，服务端可能忽略部分参数 |
| 38 | ChatCloudflareWorkersAI | `chatcloudflareworkersai` | `langchain-cloudflare` | `openai_chat` | 独立原生 SDK；42 包锁，类型化账号、受控 Chat REST、完整参数与公开输出 |
| 39 | ChatNebius | `chatnebius` | `langchain-nebius` | `openai_chat` | 独立原生 SDK；先安装并指定 sdk_runtime_ref；强度与图片依具体模型声明 |
| 40 | ChatAmazonNova | `chatamazonnova` | `langchain-amazon-nova` | `openai_chat` | 独立原生 SDK；Nova API key，明确模型/端点；不启用系统工具 |
| 41 | ChatGradient | `chatgradient` | `langchain-gradient` | `openai_chat` | 独立原生 SDK；55 包锁，模型访问 key、明确推理根、受控同步流和完整参数 |
| 42 | ChatAimlapi | `chataimlapi` | `langchain-aimlapi` | `openai_chat` | 独立原生 SDK；LangChain 0.3 专用锁；受控根客户端，禁止隐式模拟回复 |
| 43 | ChatWriter | `chatwriter` | `langchain-writer` | `openai_chat` | 独立原生 SDK；36 包固定锁，按模型声明保留图片，原生 Writer 模型发现 |
| 44 | Apertis | `apertis` | `langchain-apertis` | `openai_chat` | 独立原生 SDK；集成 0.2.0/SDK 0.3.0 固定版本；受控传输与分片消息兼容 |
| 45 | ChatHubris | `chathubris` | `langchain-hubris` | `openai_chat` | 独立原生 SDK；明确模型/基址及 sdk_runtime_ref；受控原生 HTTP |
| 46 | ChatInterfaze | `chatinterfaze` | `interfaze-langchain` | `openai_chat` | 独立原生 SDK；明确模型/端点及 sdk_runtime_ref；保留原生公开边带并投影 reasoning |
| 47 | ChatContextual | `chatcontextual` | `langchain-contextual` | `contextual_generate` | 独立原生 SDK；41 包锁、专用 Generate、完整文本响应；扩展能力以实际端点为准 |
| 48 | ChatCrusoe | `chatcrusoe` | `langchain-crusoe` | `openai_chat` | 独立原生 SDK；将明确 base_url 映射到 crusoe_api_base，完整客户端注入 |
| 49 | ChatOpenZoo | `chatopenzoo` | `langchain-openzoo` | `openai_chat` | 独立原生 SDK；明确模型/基址及 sdk_runtime_ref；受控原生 HTTP |
| 50 | ChatPredictionGuard | `chatpredictionguard` | `langchain-predictionguard` | `openai_chat` | 独立原生 SDK；42 包旧 core 锁、原生参数及受控兼容流，图片/工具/用量完整 |
| 51 | ChatBrainiall | `chatbrainiall` | `langchain-brainiall` | `openai_chat` | 独立原生 SDK；明确模型/基址及 sdk_runtime_ref；受控原生 HTTP |
| 52 | ChatXinference | `chatxinference` | `langchain-xinference` | `openai_chat` | 独立原生 SDK；49 包客户端锁、明确模型 UID、受控原生 REST Chat |
| 53 | ChatKinetica | `chatkinetica` | `langchain-kinetica` | `kinetica_sql` | 独立原生 SDK；52 包锁、SQLAssist 生成、双层响应与明确 Bearer；不自动执行 SQL |
| 54 | ChatRunPod | `chatrunpod` | `langchain-runpod` | `runpod_jobs` | 独立原生 SDK；41 包锁、队列任务、同 ID 轮询与取消、完整响应；Worker 决定能力 |
| 55 | ChatSarvam | `chatsarvam` | `langchain-sarvamcloud` | `openai_chat` | 独立原生 SDK；集成 0.1.2/SDK 0.1.33 固定版本；服务根地址，核心管理专用认证头 |
| 56 | ChatKServe | `chatkserve` | `langchain-kserve` | `openai_chat` | 独立原生 SDK；39 包锁、明确 OpenAI 模式、/v1 路由与原生请求构造 |
| 57 | ChatFeatherlessAI | `chatfeatherlessai` | `langchain-featherless-ai` | `openai_chat` | 独立原生 SDK；LangChain 0.3 专用锁；标准图片/工具消息兼容 |
| 58 | ChatAbso | `chatabso` | `langchain-abso` | `openai_chat` | 独立原生 SDK；40 包锁、明确双模型路由、完整响应投影与受控凭据 |
| 59 | ChatDiffbot | `chatdiffbot` | `langchain-diffbot` | `openai_chat` | 独立原生 SDK；45 包锁、明确 RAG Chat 模型、原生 payload 与完整流投影 |
| 60 | ChatYutoriNavigator | `chatyutorinavigator` | `langchain-yutori` | `openai_chat` | 独立原生 SDK；49 包固定锁，只调用 Navigator 聊天接口 |
| 61 | ChatDoubleword | `chatdoubleword` | `langchain-doubleword` | `openai_chat` | 独立原生 SDK；仅实时 Chat 类，不启用批处理；不主动请求 stream_options |
| 62 | ModelScopeChatEndpoint | `modelscopechatendpoint` | `langchain-modelscope-integration` | `openai_chat` | 独立原生 SDK；固定版本和完整辅助依赖；只加载聊天类，不初始化本地 embedding/pipeline |
| 63 | ChatAppleFoundationModels | `chatapplefoundationmodels` | `langchain-apple-foundation-models` | `apple_foundation` | 本机 Apple Silicon/macOS 26+；35 包 Mac 锁、完整历史与工具选择桥接，实机待验收 |
| 64 | SpendGuardChatModel | `spendguardchatmodel` | `spendguard-sdk[langchain]` | `spendguard` | 独立原生 SDK；46 包锁、本地 Sidecar、TOKEN 额度决策与冻结底层模型 |
| 65 | ChatAlephantAI | `chatalephantai` | `langchain-alephantai` | `openai_chat` | 独立原生 SDK；42 包完整锁、显式网关和受控客户端；图片/工具/思考按实际模型配置 |
| 66 | ChatPipeshift | `chatpipeshift` | `langchain-pipeshift` | `openai_chat` | 独立原生 SDK；63 包旧版锁，完整发送参数，保留原始用量与图片/工具 |
| 67 | ChatDuel | `chatduel` | `langchain-duel` | `openai_chat` | 独立原生 SDK；LangChain 0.3 专用锁；明确选择模型，不使用默认路由模型 |
| 68 | ChatNetmind | `chatnetmind` | `langchain-netmind` | `openai_chat` | 独立原生 SDK；LangChain 0.3 专用锁；完整依赖含 Jupyter，不启动 Notebook |
| 69 | ChatNeuralwatt | `chatneuralwatt` | `langchain-neuralwatt` | `openai_chat` | 独立原生 SDK；明确模型/基址及 sdk_runtime_ref；受控原生 HTTP |
| 70 | ChatSeekrFlow | `chatseekrflow` | `langchain-seekrflow` | `openai_chat` | 独立原生 SDK；61 包锁、原始认证头、完整 Chat 与原生模型列表 |
| 71 | ChatThalam | `chatthalam` | `langchain-thalam` | `openai_chat` | 独立原生 SDK；明确模型/基址及 sdk_runtime_ref；受控原生 HTTP |
| 72 | ChatGreenNode | `chatgreennode` | `langchain-greennode` | `openai_chat` | 独立原生 SDK；完整依赖含 greennode；显式受控完成资源及根客户端 |
| 73 | ChatEmpirioLabs | `chatempiriolabs` | `langchain-empiriolabs` | `openai_chat` | 独立原生 SDK；显式受控完成资源及根客户端，保留公开 reasoning |
| 74 | ChatKalibr | `chatkalibr` | `langchain-kalibr` | `kalibr_router` | 独立原生 SDK；59 包锁、显式 tenant/goal、受控决定接口和冻结候选模型 |
| 75 | ChatTelnyx | `chattelnyx` | `langchain-telnyx` | `openai_chat` | 独立原生 SDK；OpenAI 1.109.1/集成 1.1.9 专用锁；受控完成资源及根客户端 |
| 76 | 1Claw | `1claw` | `langchain-openai` | `openai_chat` | 核心 ChatOpenAI；显式 Shroud Agent ID/上游与专用认证；上游凭据/计费由网关预配置 |
| 77 | Auxen | `auxen` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |
| 78 | DaoXE | `daoxe` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |
| 79 | FuturMix | `futurmix` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |
| 80 | Snowflake Cortex REST API | `snowflake-cortex-rest-api` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |
| 81 | Synthorai | `synthorai` | `langchain-openai` | `openai_chat`、`anthropic_messages` | 复用所选协议的受控原生客户端 |
| 82 | TokenMix | `tokenmix` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |
| 83 | Tuning Engines | `tuning-engines` | `langchain-openai` | `openai_chat` | 复用所选协议的受控原生客户端 |

ChatAnthropicTools 是显式历史别名，实际使用当前 ChatAnthropic。协议型服务复用已受控的 LangChain 客户端；vLLM 需要已运行的推理服务，不会安装 vLLM 服务端或下载模型权重。Synthorai 的两种协议分别使用对应原生客户端。

AzureChatOpenAI 已通过核心依赖接入传统带日期版本的部署 API，使用显式 API Key、`azure_openai.api_version` 和部署名；图片/思考强度按具体模型配置，通过 cloud_identity 支持 Entra CLI/应用密钥/托管与工作负载身份；不隐式查询管理端部署。见[Azure 接入](../providers/azure-openai.md)。

ModelScopeChatEndpoint 已接入独立原生 SDK，修正发行包名并补齐上游漏报的辅助依赖；固定版本只加载聊天模块，图片/公开思考/工具/结构化输出和原生进程已验证，见[ModelScope 接入](../providers/modelscope-sdk.md)。

1Claw 通过核心 ChatOpenAI 接通 Shroud 网关，Agent 身份/上游参与冻结和激活，专用认证头逐次注入；配置与前置条件见[Shroud 接入](../providers/shroud-provider.md)。

ChatInterfaze 已接入独立原生 SDK，公开 reasoning 与 precontext 按原生语义保留，分片标签不会泄入正文；见[Interfaze 接入](../providers/interfaze-sdk.md)。

### 5.2 接入状态与环境就绪

当前目录没有 pending 条目。available 表示代码适配已存在；需要对应的已安装依赖、真实端点/模型、身份以及平台才能调用。接入逐项人工结果另行记录。

表中包名用于定位实现依赖，不是“将全部包装进 CoreService”的安装建议。部分 SDK 依赖旧版 LangChain，部分需要专用云身份、项目/区域/部署参数、本地推理服务或特定操作系统；例如 Azure AI 专用客户端、AWS/Google/OCI 身份、macOS 的 Apple Foundation Models，不能只填写一个通用 API key 就假定可用。完整构造证据见[前 33 项](../../reference/providers/provider-native-evidence.md)及[后 50 项](../../reference/providers/provider-community-evidence.md)，准确 `import_path` 以目录 API 为准。

MistralAI、Baseten、ClovaX 见[原接入范围](../providers/mistral-baseten-clova.md)。NVIDIA 的构造和传输边界已在 I07m3g 接入，明确模型/端点、原生流/工具和受控 HTTP 已验证；旧 VLM 资产与 202 轮询仍不支持，见[NVIDIA 接入](../providers/nvidia-sdk.md)。

AIMLAPI、Crusoe、Featherless AI 和 Doubleword 的构造、旧版消息兼容及实时执行限制见[本批接入](../providers/legacy-sdk-adapters.md)。新增接入的模型发现沿用受控 /models，不代表真实账号的全部目录已经验收。

本批十种社区接入、Telnyx 专用依赖组合和 NetMind/GreenNode 较大依赖见[完整安装与调用说明](../providers/expanded-community-sdk.md)。Thalam 原生归属头保留，SDK 内置示例模型和静态名称不替代用户选择或官方在线列表。

Apertis、Amazon Nova、Sarvam 的专用构造、认证、分片工具及用量边界见[本批接入](../providers/native-client-sdk.md)。Nova 使用独立 API key；Bedrock Converse 已通过独立原生 SDK 接通；Sarvam 使用服务根地址与 api-subscription-key。


Writer 与 Yutori 已接通原生客户端。Writer 使用根地址和专用聊天/模型列表路径，图片能力不按固定模型名限制，工具参数保持合法 JSON；Yutori 仅调用 Navigator 聊天，不提供浏览器执行端。公开 reasoning、用量和边界见[本批接入](../providers/writer-yutori-sdk.md)。

Hugging Face 已接通远端原生客户端、标准图片、公开思考和严格 usage；结构化输出沿用原生 HF 格式，见[接入说明](../providers/huggingface-sdk.md)。

LiteLLM 已接入明确的 Chat 端点；保留 Provider 原始用量，库若改写模型名则派发前拒绝。协议/模型前缀与默认诊断见[接入说明](../providers/litellm-sdk.md)。

Cohere 原生 V2、完整工具 Schema、交错工具参数、实际 token 与原生模型分页已接通；具体思考开关及验证边界见[接入说明](../providers/cohere-sdk.md)。

AI21 已接通原生同步 SDK，标准图片保持结构、完整工具/Schema、并行参数流、明确强度和停止词、严格实际用量；见[接入说明](../providers/ai21-sdk.md)。

Pipeshift 已接通原生同步 SDK，受控同步原生客户端、完整输出上限/停止词/强度、图片与工具输入、实时参数流及原始用量校验；见[接入说明](../providers/pipeshift-sdk.md)。

Cloudflare Workers AI 已接通原生 SDK，类型化账号与冻结校验、受控原生 REST、标准图片/工具/Schema、实时参数流、强度和严格用量；见[接入说明](../providers/cloudflare-sdk.md)。

Cloudflare 已支持官方账号级模型搜索和分页，未知能力保持未知，失败缓存与每页权限校验复用既有服务；见[模型发现](features/cloudflare-discovery.md)。

DigitalOcean Gradient 已接通原生 SDK，原生 pydo 与 Azure Core 受控传输、完整图片/工具/Schema/强度、严格用量及错误流保护；见[接入说明](../providers/gradient-sdk.md)。

原生流出现明确错误或始终没有有效 Chat 响应时，会结束为失败，避免空成功；AI21/Cloudflare/Gradient 的补充修复及迁移见[Gradient 阶段](../providers/gradient-sdk.md)。

### 5.3 已有的 SDK 按需安装能力

- 已有 **70 个原生 SDK 接入**：DeepSeek、Groq、OpenRouter、Qwen、QwQ、Moonshot、Gemini Developer API、Ollama、Fireworks、Together、xAI、Perplexity、Cerebras、Nebius、SambaNova、Upstage、MistralAI、Baseten、ClovaX、NVIDIA、AIMLAPI、Crusoe、Featherless AI、Doubleword、Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx、Apertis、Amazon Nova、Sarvam、ModelScope、Interfaze、Writer、Yutori、Hugging Face、LiteLLM、Cohere、AI21、Pipeshift、Cloudflare Workers AI、DigitalOcean Gradient、AlephantAI、KServe、Parallel、PredictionGuard、Xinference、Diffbot、SeekrFlow、Azure AI、Databricks、Abso、Contextual、RunPod、Kinetica、Vertex Gemini、Anthropic Vertex、Bedrock、Watsonx、OCI Generative AI、OCI Model Deployment、Apple Foundation Models、Kalibr、SpendGuard。`provider-runtime validate/install <integration_id>` 校验/安装所选完整哈希锁，安装阶段下载依赖。
- 69 份 Windows 与 1 份 macOS arm64 x64 / Python 3.12 锁随包提供；核心和 SDK 环境独立，成功后原子发布并可复用。Gemini/云 SDK 凭据留在核心，Ollama 需要已有服务和模型；安装器不下载模型权重。
- 同步 SDK 的线程到事件循环传输底座已接通，默认关闭，仅供逐项审核的接入使用；保留流、关闭和核心授权边界，见[同步传输](../providers/synchronous-sdk.md)。
- 已验证原生 SDK 进程的文本、图片、思考参数、工具循环、结构化输出、取消、HTTP 错误分类和禁用隐式重试；Groq 的 Schema 输出使用原生非流式调用，完成后作为一个输出块转发。
- Gemini/Ollama/Writer/Cohere 模型发现使用原生 SDK，只读列表请求复用核心授权；模型能力缺失继续保持未知。Gemini 本阶段支持 Developer API v1beta，不扩张为 Vertex AI、文件上传或远端缓存管理。
- Apertis 0.2.0/apertis 0.3.0、Sarvam 0.1.2/sarvamai 0.1.33 的私有类型兼容同时校验集成包与底层版本；三种本批客户端仅结算完整一致用量，缺失/冲突保持不可用。
- NVIDIA 安装计划及运行时只接受已审核的 SDK 1.4.3；使用受控异步传输，禁止隐式发现、端点改写和 202 轮询。原生图片/工具元数据差异已补齐，部分用量不补零。
- AIMLAPI/Featherless 及 Duel/NetMind 的 LangChain 0.3 组合已验证，旧输入格式由官方消息转换函数投影；核心环境不降级。目标机器自动依赖解析已实现并在 Windows 实际验证；其他平台实机、其余旧 LangChain 组合和 SDK 仍待完成。桥接每次模型调用启动 worker，不提供常驻大模型服务。上述使用真实安装的 SDK 和模拟 Provider，不代表真实云账号或 macOS/Linux 验收。

Perplexity 可显式使用 Chat/Responses 两条路线，函数工具需 Responses；公开步骤保留原结构并进入 reasoning 消息块。Fireworks/Together 的原生 reasoning 转换缺口已补齐。模型发现仍须端点提供对应列表 API，本批未新增 Fireworks 账号级或 Perplexity 专用模型目录。详见[新增四种原生接入](../providers/partner-sdk-adapters.md)与 [SDK 安装与调用](../providers/sdk-runtimes.md)。

<a id="apis"></a>

## 6. 全部公共业务 API：151 个操作

以下完整列出当前 rc.56 的方法、路径、用途及 `operationId`。表中所有路径均为实际完整路径；点击操作名可跳转到请求体、响应、参数和错误说明。每个方法单独计数，不把同一路径的 GET/POST 合并成一个功能。

通用约定：创建/执行类操作按规范提供 `Idempotency-Key`；修改/删除/决策类操作按各接口要求提供 `If-Match` 或版本字段。异步任务接受成功不等于执行成功，应继续读取 Job/Run 和 SSE。不要自行推导某个路径存在 DELETE、全局 Job 列表或通用工具执行入口。

### 6.1 服务与配置（4 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/health` | 读取服务健康和诊断 | [getHealth](../../../reference/api/operations.md#gethealth) |
| GET | `/api/v1/capabilities` | 读取实际协议、执行后端及已实现操作 | [getCapabilities](../../../reference/api/operations.md#getcapabilities) |
| GET | `/api/v1/service/settings` | 读取服务设置 | [getServiceSettings](../../../reference/api/operations.md#getservicesettings) |
| PATCH | `/api/v1/service/settings` | 更新服务设置 | [patchServiceSettings](../../../reference/api/operations.md#patchservicesettings) |

> 目录失效、历史保留与显式重新关联见[工作区目录状态](../../../implementation/core-service/workspace-availability.md)。

### 6.2 工作区（11 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/workspaces` | 列出已注册工作区 | [listWorkspaces](../../../reference/api/operations.md#listworkspaces) |
| POST | `/api/v1/workspaces` | 注册工作区 | [createWorkspace](../../../reference/api/operations.md#createworkspace) |
| GET | `/api/v1/workspaces/{workspace_id}` | 读取工作区 | [getWorkspace](../../../reference/api/operations.md#getworkspace) |
| GET | `/api/v1/workspaces/{workspace_id}/availability` | 检查服务端目录状态 | [getWorkspaceAvailability](../../../reference/api/operations.md#getworkspaceavailability) |
| POST | `/api/v1/workspaces/{workspace_id}/reassociate` | 重新关联目录并保留会话身份 | [reassociateWorkspace](../../../reference/api/operations.md#reassociateworkspace) |
| PATCH | `/api/v1/workspaces/{workspace_id}` | 改名、归档或恢复工作区 | [patchWorkspace](../../../reference/api/operations.md#patchworkspace) |
| DELETE | `/api/v1/workspaces/{workspace_id}` | 逻辑删除工作区及所属会话 | [deleteWorkspace](../../../reference/api/operations.md#deleteworkspace) |
| GET | `/api/v1/workspaces/{workspace_id}/configuration` | 读取解析后的工作区配置 | [getWorkspaceConfiguration](../../../reference/api/operations.md#getworkspaceconfiguration) |
| PATCH | `/api/v1/workspaces/{workspace_id}/configuration` | 更新工作区配置 | [patchWorkspaceConfiguration](../../../reference/api/operations.md#patchworkspaceconfiguration) |
| POST | `/api/v1/workspaces/{workspace_id}/imports` | 导入可移植工作区资料 | [importWorkspace](../../../reference/api/operations.md#importworkspace) |
| POST | `/api/v1/workspaces/{workspace_id}/exports` | 导出可移植工作区资料 | [exportWorkspace](../../../reference/api/operations.md#exportworkspace) |

### 6.3 会话、分叉与检查点（8 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/sessions` | 列出会话 | [listSessions](../../../reference/api/operations.md#listsessions) |
| POST | `/api/v1/sessions` | 首条消息立即创建会话/首轮，标题后台生成 | [createSessionFromMessage](../../../reference/api/operations.md#createsessionfrommessage) |
| GET | `/api/v1/sessions/{session_id}` | 读取会话 | [getSession](../../../reference/api/operations.md#getsession) |
| GET | `/api/v1/sessions/{session_id}/title-job` | 找回会话标题任务 | [getSessionTitleJob](../../../reference/api/operations.md#getsessiontitlejob) |
| PATCH | `/api/v1/sessions/{session_id}` | 更新会话默认值或归档状态 | [patchSession](../../../reference/api/operations.md#patchsession) |
| DELETE | `/api/v1/sessions/{session_id}` | 隐藏会话并提交物理清理 Job | [deleteSession](../../../reference/api/operations.md#deletesession) |
| GET | `/api/v1/sessions/{session_id}/tree` | 读取会话树 | [getSessionTree](../../../reference/api/operations.md#getsessiontree) |
| POST | `/api/v1/sessions/{session_id}/fork-previews` | 预览消息边界分叉 | [previewFork](../../../reference/api/operations.md#previewfork) |
| POST | `/api/v1/sessions/{session_id}/forks` | 创建独立消息分叉 | [createFork](../../../reference/api/operations.md#createfork) |
| GET | `/api/v1/sessions/{session_id}/checkpoints` | 列出保留的根检查点 | [listCheckpoints](../../../reference/api/operations.md#listcheckpoints) |

### 6.4 消息与搜索（3 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/sessions/{session_id}/messages` | 分页读取会话消息 | [listMessages](../../../reference/api/operations.md#listmessages) |
| GET | `/api/v1/messages/{message_id}` | 读取已保存消息 | [getMessage](../../../reference/api/operations.md#getmessage) |
| GET | `/api/v1/messages/search` | 搜索持久化历史 | [searchMessages](../../../reference/api/operations.md#searchmessages) |

### 6.5 轮次、执行、输入与调用（15 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/sessions/{session_id}/turns` | 列出会话轮次 | [listTurns](../../../reference/api/operations.md#listturns) |
| POST | `/api/v1/sessions/{session_id}/turns` | 提交新用户轮次并接受执行 | [createTurn](../../../reference/api/operations.md#createturn) |
| GET | `/api/v1/turns/{turn_id}` | 读取轮次 | [getTurn](../../../reference/api/operations.md#getturn) |
| GET | `/api/v1/turns/{turn_id}/runs` | 列出轮次的执行记录 | [listTurnRuns](../../../reference/api/operations.md#listturnruns) |
| POST | `/api/v1/turns/{turn_id}/runs` | 显式重试已终止执行 | [retryTurn](../../../reference/api/operations.md#retryturn) |
| GET | `/api/v1/runs/{run_id}` | 读取 Run | [getRun](../../../reference/api/operations.md#getrun) |
| GET | `/api/v1/runs/{run_id}/attempts` | 列出实际执行尝试 | [listAttempts](../../../reference/api/operations.md#listattempts) |
| GET | `/api/v1/runs/{run_id}/inputs` | 列出持久化运行输入 | [listRunInputs](../../../reference/api/operations.md#listruninputs) |
| POST | `/api/v1/runs/{run_id}/inputs` | 提交引导或问题答案 | [submitRunInput](../../../reference/api/operations.md#submitruninput) |
| POST | `/api/v1/runs/{run_id}/cancel` | 取消 Run | [cancelRun](../../../reference/api/operations.md#cancelrun) |
| POST | `/api/v1/runs/{run_id}/resume-previews` | 预检历史检查点重放 | [previewResume](../../../reference/api/operations.md#previewresume) |
| POST | `/api/v1/runs/{run_id}/resume` | 继续或重放保留检查点 | [resumeRun](../../../reference/api/operations.md#resumerun) |
| GET | `/api/v1/runs/{run_id}/invocations` | 列出 Agent 与工作流调用 | [listInvocations](../../../reference/api/operations.md#listinvocations) |
| GET | `/api/v1/invocations/{invocation_id}` | 读取调用详情 | [getInvocation](../../../reference/api/operations.md#getinvocation) |
| GET | `/api/v1/runs/{run_id}/questions` | 列出持久化待答/已答问题 | [listRunQuestions](../../../reference/api/operations.md#listrunquestions) |

### 6.6 会话导出与分享（3 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| POST | `/api/v1/sessions/{session_id}/exports` | 导出会话 | [exportSession](../../../reference/api/operations.md#exportsession) |
| POST | `/api/v1/sessions/{session_id}/share-previews` | 预览 Gist 发布内容 | [previewShare](../../../reference/api/operations.md#previewshare) |
| POST | `/api/v1/sessions/{session_id}/shares` | 发布已确认的 Gist 预览 | [createShare](../../../reference/api/operations.md#createshare) |

### 6.7 附件与产物（4 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}/artifacts` | 列出运行引用的产物 | [listRunArtifacts](../../../reference/api/operations.md#listrunartifacts) |
| POST | `/api/v1/artifacts` | 上传图片、文本或不透明导入/证据材料 | [uploadArtifact](../../../reference/api/operations.md#uploadartifact) |
| GET | `/api/v1/artifacts/{artifact_id}` | 读取产物元数据 | [getArtifact](../../../reference/api/operations.md#getartifact) |
| GET | `/api/v1/artifacts/{artifact_id}/content` | 下载不可变字节或单个字节区间 | [getArtifactContent](../../../reference/api/operations.md#getartifactcontent) |

### 6.8 副作用台账与核对（4 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}/operations` | 列出运行副作用记录 | [listRunOperations](../../../reference/api/operations.md#listrunoperations) |
| GET | `/api/v1/operations/{operation_id}` | 读取副作用记录 | [getOperation](../../../reference/api/operations.md#getoperation) |
| POST | `/api/v1/operations/{operation_id}/resolutions` | 提交未知操作结果的核对证据 | [resolveOperation](../../../reference/api/operations.md#resolveoperation) |
| GET | `/api/v1/jobs/{job_id}/operations` | 列出后台 Job 副作用记录 | [listJobOperations](../../../reference/api/operations.md#listjoboperations) |

### 6.9 受控进程（3 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}/processes` | 列出运行的受控进程 | [listRunProcesses](../../../reference/api/operations.md#listrunprocesses) |
| GET | `/api/v1/processes/{process_id}` | 读取受控进程状态 | [getProcess](../../../reference/api/operations.md#getprocess) |
| POST | `/api/v1/processes/{process_id}/stop` | 停止受控进程树 | [stopProcess](../../../reference/api/operations.md#stopprocess) |

### 6.10 快照与 SSE（2 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}/snapshot` | 读取一致业务快照及恢复游标 | [getRunSnapshot](../../../reference/api/operations.md#getrunsnapshot) |
| GET | `/api/v1/events` | 订阅持久 SSE 事件 | [streamEvents](../../../reference/api/operations.md#streamevents) |

### 6.11 审批与授权（6 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/approvals` | 列出动作审批 | [listApprovals](../../../reference/api/operations.md#listapprovals) |
| GET | `/api/v1/approvals/{approval_id}` | 读取审批详情 | [getApproval](../../../reference/api/operations.md#getapproval) |
| POST | `/api/v1/approvals/{approval_id}/decisions` | 批准、拒绝或编辑受支持动作 | [decideApproval](../../../reference/api/operations.md#decideapproval) |
| GET | `/api/v1/grants` | 列出可复用授权 | [listGrants](../../../reference/api/operations.md#listgrants) |
| GET | `/api/v1/grants/{grant_id}` | 读取授权详情 | [getGrant](../../../reference/api/operations.md#getgrant) |
| DELETE | `/api/v1/grants/{grant_id}` | 撤销可复用授权 | [revokeGrant](../../../reference/api/operations.md#revokegrant) |

### 6.12 工作副本、变更与 Git（9 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/working-copies/{copy_id}` | 读取会话执行目录 | [getWorkingCopy](../../../reference/api/operations.md#getworkingcopy) |
| GET | `/api/v1/working-copies/{copy_id}/changesets` | 列出记录的文件变更 | [listChangeSets](../../../reference/api/operations.md#listchangesets) |
| POST | `/api/v1/working-copies/{copy_id}/changesets` | 冻结可供审核的变更提案 | [createChangeSet](../../../reference/api/operations.md#createchangeset) |
| GET | `/api/v1/changesets/{changeset_id}` | 读取变更提案 | [getChangeSet](../../../reference/api/operations.md#getchangeset) |
| GET | `/api/v1/changesets/{changeset_id}/files` | 列出逐文件变更 | [listChangeFiles](../../../reference/api/operations.md#listchangefiles) |
| POST | `/api/v1/changesets/{changeset_id}/decisions` | 接受或拒绝所选变更 | [decideChanges](../../reference/api/api-reference.md#decidechanges) |
| POST | `/api/v1/changesets/{changeset_id}/apply` | 恢复已审核的历史任务文件至原目录 | [applyChanges](../../reference/api/api-reference.md#applychanges) |
| POST | `/api/v1/workspaces/{workspace_id}/git-operations` | 执行明确的 Git 写操作 | [createGitOperation](../../../reference/api/operations.md#creategitoperation) |
| POST | `/api/v1/changesets/{changeset_id}/abandon` | 放弃已核对的中断合入 | [abandonChangeApply](../../reference/api/api-reference.md#abandonchangeapply) |

### 6.13 Agent 定义（5 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/agents` | 列出有效 Agent | [listAgents](../../../reference/api/operations.md#listagents) |
| POST | `/api/v1/agents` | 创建 Agent 定义 | [createAgent](../../../reference/api/operations.md#createagent) |
| GET | `/api/v1/agents/{agent_id}` | 读取 Agent 来源、版本及声明 | [getAgent](../../../reference/api/operations.md#getagent) |
| PATCH | `/api/v1/agents/{agent_id}` | 修改 Agent 定义或启禁状态 | [patchAgent](../../../reference/api/operations.md#patchagent) |
| DELETE | `/api/v1/agents/{agent_id}` | 移除可写 Agent 来源 | [deleteAgent](../../../reference/api/operations.md#deleteagent) |

### 6.14 内置接入与 Provider 配置（10 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/provider-integrations` | 列出全部内置接入类型 | [listProviderIntegrations](../../../reference/api/operations.md#listproviderintegrations) |
| GET | `/api/v1/provider-integrations/{integration_id}` | 读取一个内置接入类型 | [getProviderIntegration](../../../reference/api/operations.md#getproviderintegration) |
| GET | `/api/v1/providers` | 列出已配置 Provider | [listProviders](../../../reference/api/operations.md#listproviders) |
| POST | `/api/v1/providers` | 创建 Provider 配置 | [createProvider](../../../reference/api/operations.md#createprovider) |
| GET | `/api/v1/providers/{provider_id}` | 读取 Provider | [getProvider](../../../reference/api/operations.md#getprovider) |
| PATCH | `/api/v1/providers/{provider_id}` | 更新或启禁 Provider | [patchProvider](../../../reference/api/operations.md#patchprovider) |
| DELETE | `/api/v1/providers/{provider_id}` | 移除未被引用的 Provider 来源 | [deleteProvider](../../../reference/api/operations.md#deleteprovider) |
| GET | `/api/v1/providers/{provider_id}/models` | 读取声明模型和缓存发现条目 | [listProviderModels](../../../reference/api/operations.md#listprovidermodels) |
| POST | `/api/v1/providers/{provider_id}/models/discover` | 创建远端模型发现 Job | [discoverProviderModels](../../../reference/api/operations.md#discoverprovidermodels) |
| POST | `/api/v1/providers/{provider_id}/tests` | 创建聊天或 embedding 测试 Job | [testProvider](../../../reference/api/operations.md#testprovider) |

### 6.15 Skill（7 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/skills` | 列出 Skill | [listSkills](../../../reference/api/operations.md#listskills) |
| POST | `/api/v1/skills` | 创建 Skill | [createSkill](../../../reference/api/operations.md#createskill) |
| GET | `/api/v1/skills/{skill_id}` | 读取 Skill 来源及资源声明 | [getSkill](../../../reference/api/operations.md#getskill) |
| PATCH | `/api/v1/skills/{skill_id}` | 更新 Skill 或启禁状态 | [patchSkill](../../../reference/api/operations.md#patchskill) |
| DELETE | `/api/v1/skills/{skill_id}` | 移除可写 Skill 来源 | [deleteSkill](../../../reference/api/operations.md#deleteskill) |
| POST | `/api/v1/skills/validations` | 校验 Skill 声明 | [validateSkill](../../../reference/api/operations.md#validateskill) |
| POST | `/api/v1/skills/import-plans` | 生成冻结 Skill 导入计划 | [planSkillImport](../../../reference/api/operations.md#planskillimport) |

### 6.16 MCP 连接、工具与 OAuth（13 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/mcp-servers` | 列出 MCP 服务器 | [listMcpServers](../../../reference/api/operations.md#listmcpservers) |
| POST | `/api/v1/mcp-servers` | 创建 MCP 服务器配置 | [createMcpServer](../../../reference/api/operations.md#createmcpserver) |
| GET | `/api/v1/mcp-servers/{server_id}` | 读取 MCP 服务器 | [getMcpServer](../../../reference/api/operations.md#getmcpserver) |
| PATCH | `/api/v1/mcp-servers/{server_id}` | 更新 MCP 服务器或启禁状态 | [patchMcpServer](../../../reference/api/operations.md#patchmcpserver) |
| DELETE | `/api/v1/mcp-servers/{server_id}` | 移除 MCP 服务器 | [deleteMcpServer](../../../reference/api/operations.md#deletemcpserver) |
| GET | `/api/v1/mcp-servers/{server_id}/connections` | 列出按会话归属的连接 | [listMcpConnections](../../../reference/api/operations.md#listmcpconnections) |
| POST | `/api/v1/mcp-servers/{server_id}/connections` | 为会话连接服务器 | [createMcpConnection](../../../reference/api/operations.md#createmcpconnection) |
| DELETE | `/api/v1/mcp-servers/{server_id}/connections` | 关闭指定会话连接 | [closeMcpConnection](../../../reference/api/operations.md#closemcpconnection) |
| GET | `/api/v1/mcp-servers/{server_id}/tools` | 列出已发现 MCP 工具 | [listMcpTools](../../../reference/api/operations.md#listmcptools) |
| PATCH | `/api/v1/mcp-tools/{tool_id}` | 针对精确目录版本更新工具启禁 | [patchMcpTool](../../../reference/api/operations.md#patchmcptool) |
| POST | `/api/v1/mcp-servers/{server_id}/authorizations` | 发起外部 MCP OAuth 授权 | [createMcpAuthorization](../../../reference/api/operations.md#createmcpauthorization) |
| GET | `/api/v1/authorizations/{authorization_id}` | 读取外部 OAuth 事务 | [getAuthorization](../../../reference/api/operations.md#getauthorization) |
| GET | `/api/v1/authorizations/{authorization_id}/callback` | 处理经校验的 OAuth 回调 | [completeAuthorizationCallback](../../../reference/api/operations.md#completeauthorizationcallback) |

### 6.17 工作流与版本（11 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/workflows` | 列出工作流 | [listWorkflows](../../../reference/api/operations.md#listworkflows) |
| POST | `/api/v1/workflows` | 创建工作流 | [createWorkflow](../../../reference/api/operations.md#createworkflow) |
| GET | `/api/v1/workflows/{workflow_id}` | 读取工作流来源和当前状态 | [getWorkflow](../../../reference/api/operations.md#getworkflow) |
| PATCH | `/api/v1/workflows/{workflow_id}` | 更新工作流元数据或启禁状态 | [patchWorkflow](../../../reference/api/operations.md#patchworkflow) |
| DELETE | `/api/v1/workflows/{workflow_id}` | 移除未被引用的工作流 | [deleteWorkflow](../../../reference/api/operations.md#deleteworkflow) |
| GET | `/api/v1/workflows/{workflow_id}/versions` | 列出不可变版本 | [listWorkflowVersions](../../../reference/api/operations.md#listworkflowversions) |
| POST | `/api/v1/workflows/{workflow_id}/versions` | 校验并发布新版本 | [createWorkflowVersion](../../../reference/api/operations.md#createworkflowversion) |
| GET | `/api/v1/workflows/{workflow_id}/versions/{version_id}` | 读取精确不可变版本 | [getWorkflowVersion](../../../reference/api/operations.md#getworkflowversion) |
| POST | `/api/v1/workflow-validations` | 校验工作流及其资源依赖 | [validateWorkflow](../../../reference/api/operations.md#validateworkflow) |
| POST | `/api/v1/workflow-conversions` | 转换 YAML/图文档或从会话生成草案 | [convertWorkflow](../../../reference/api/operations.md#convertworkflow) |
| POST | `/api/v1/workflows/{workflow_id}/runs` | 运行精确工作流版本 | [runWorkflow](../../../reference/api/operations.md#runworkflow) |

### 6.18 记忆与索引（10 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/memories` | 列出用户或指定项目记忆 | [listMemories](../../../reference/api/operations.md#listmemories) |
| POST | `/api/v1/memories` | 创建 Store 记忆 | [createMemory](../../../reference/api/operations.md#creatememory) |
| GET | `/api/v1/memories/{memory_id}` | 读取权威记忆事实 | [getMemory](../../../reference/api/operations.md#getmemory) |
| PATCH | `/api/v1/memories/{memory_id}` | 版本化更新记忆 | [patchMemory](../../../reference/api/operations.md#patchmemory) |
| DELETE | `/api/v1/memories/{memory_id}` | 删除记忆并记录抑制 | [deleteMemory](../../../reference/api/operations.md#deletememory) |
| POST | `/api/v1/memory-search` | 关键词或语义检索 | [searchMemories](../../../reference/api/operations.md#searchmemories) |
| GET | `/api/v1/memory-index-jobs` | 列出索引重建任务 | [listMemoryIndexJobs](../../../reference/api/operations.md#listmemoryindexjobs) |
| POST | `/api/v1/memory-index-jobs` | 创建索引重建 Job | [rebuildMemoryIndex](../../../reference/api/operations.md#rebuildmemoryindex) |
| POST | `/api/v1/memory-index-jobs/{job_id}/cancel` | 取消索引重建任务 | [cancelMemoryIndexJob](../../../reference/api/operations.md#cancelmemoryindexjob) |
| GET | `/api/v1/memory-extraction-jobs` | 列出自动提取任务 | [listMemoryJobs](../../../reference/api/operations.md#listmemoryjobs) |

### 6.19 凭据（3 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| POST | `/api/v1/credentials` | 保存加密凭据或环境变量引用 | [createCredential](../../../reference/api/operations.md#createcredential) |
| GET | `/api/v1/credentials/{credential_id}` | 读取凭据可用性，不返回秘密 | [getCredential](../../../reference/api/operations.md#getcredential) |
| DELETE | `/api/v1/credentials/{credential_id}` | 撤销凭据引用 | [deleteCredential](../../../reference/api/operations.md#deletecredential) |

### 6.20 Plugin 与安装计划（7 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/plugins` | 列出已安装 Plugin | [listPlugins](../../../reference/api/operations.md#listplugins) |
| GET | `/api/v1/plugins/{plugin_id}` | 读取 Plugin 和组件状态 | [getPlugin](../../../reference/api/operations.md#getplugin) |
| PATCH | `/api/v1/plugins/{plugin_id}` | 启用或禁用 Plugin | [patchPlugin](../../../reference/api/operations.md#patchplugin) |
| DELETE | `/api/v1/plugins/{plugin_id}` | 停用并移除未被引用的 Plugin | [deletePlugin](../../../reference/api/operations.md#deleteplugin) |
| POST | `/api/v1/plugins/import-plans` | 生成冻结 Plugin 安装计划 | [planPluginImport](../../../reference/api/operations.md#planpluginimport) |
| GET | `/api/v1/installation-plans/{plan_id}` | 读取安装计划 | [getInstallationPlan](../../../reference/api/operations.md#getinstallationplan) |
| POST | `/api/v1/installation-plans/{plan_id}/execute` | 执行已确认安装计划 | [executeInstallationPlan](../../../reference/api/operations.md#executeinstallationplan) |

### 6.21 工作流调试（5 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}/debug/state` | 检查公开工作流状态 | [getDebugState](../../../reference/api/operations.md#getdebugstate) |
| GET | `/api/v1/runs/{run_id}/debug/breakpoints` | 读取断点 | [getBreakpoints](../../../reference/api/operations.md#getbreakpoints) |
| PUT | `/api/v1/runs/{run_id}/debug/breakpoints` | 替换断点集合 | [setBreakpoints](../../../reference/api/operations.md#setbreakpoints) |
| POST | `/api/v1/runs/{run_id}/debug/step` | 推进一个原生图 super-step | [stepWorkflow](../../../reference/api/operations.md#stepworkflow) |
| POST | `/api/v1/runs/{run_id}/debug/updates` | 更新合法 State 或替代失败节点输出 | [updateDebugState](../../../reference/api/operations.md#updatedebugstate) |

### 6.22 上下文（6 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/sessions/{session_id}/context` | 读取会话最近实际模型输入记录 | [getSessionContext](../../../reference/api/operations.md#getsessioncontext) |
| GET | `/api/v1/invocations/{invocation_id}/context` | 读取调用最近实际模型输入记录 | [getInvocationContext](../../../reference/api/operations.md#getinvocationcontext) |
| POST | `/api/v1/sessions/{session_id}/context/compressions` | 预览或应用上下文压缩 | [compressContext](../../../reference/api/operations.md#compresscontext) |
| POST | `/api/v1/sessions/{session_id}/context/clear` | 清除有效上下文并保留历史 | [clearContext](../../../reference/api/operations.md#clearcontext) |

### 6.23 命令与补全（3 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/commands` | 列出内置命令元数据 | [listCommands](../../../reference/api/operations.md#listcommands) |
| POST | `/api/v1/commands/execute` | 执行内置命令 | [executeCommand](../../../reference/api/operations.md#executecommand) |
| GET | `/api/v1/catalogs/{kind}` | 读取作用域补全候选 | [getCatalog](../../../reference/api/operations.md#getcatalog) |

### 6.24 后台任务（2 个操作）

| 方法 | 完整路径 | 用途 | operationId / 详情 |
|---|---|---|---|
| GET | `/api/v1/jobs/{job_id}` | 读取后台 Job 状态和结果 | [getJob](../../../reference/api/operations.md#getjob) |
| POST | `/api/v1/jobs/{job_id}/resume` | 显式恢复已核对的后台 Job | [resumeJob](../../../reference/api/operations.md#resumejob) |

机器规范：[模块化 OpenAPI YAML](../../../reference/api/openapi/openapi.yaml)、[独立 OpenAPI JSON](../../../reference/api/openapi/openapi.json)。补充参考：[304 个设计模型](../../../reference/api/api-models.md)、[SSE 事件](../../../reference/api/api-events.md)、[API 破坏性变更与迁移记录](../../reference/api/breaking-changes.md)。

<a id="operations"></a>

## 7. 非业务 HTTP 入口、CLI 与运行默认值

### 7.1 运维与分发入口

以下入口不计入上节 151 个业务操作。

| 入口 | 能力 |
|---|---|
| `GET /openapi.json` | 当前进程生成的运行时 OpenAPI；本次核对的方法/路径/operationId 与 rc.56 设计操作集一致 |
| `GET /readyz` | 存储就绪探针；不包含在业务 OpenAPI 中，不代表全部外部依赖就绪 |
| `zeekagent` | 启动单 worker 本机服务，可设置 host、port、data-dir、allowed-origin |
| `zeekagent --version` | 读取包版本 |
| `zeekagent database backup` | 停服后生成一致 SQLite 备份和清单 |
| `zeekagent database validate <backup_directory>` | 校验备份完整性与可恢复结构 |
| `zeekagent database restore <backup_directory>` | 离线暂存迁移和受控替换，生成恢复审阅报告 |
| `zeekagent database status` | 读取恢复日志或待审阅报告 |
| `zeekagent database activate --restore-id … --review-digest …` | 核对报告后显式启用；原有暂停任务仍需逐个恢复 |
| `zeekagent database recover finish` / `rollback` | 继续或回滚中断的数据库替换 |
| `zeekagent-sandbox status` / `prepare` | 检查容器依赖，或显式准备选定镜像 |
| `zeekagent provider-runtime validate chatdeepseek` | 校验随包 SDK 锁及适用环境 |
| `zeekagent provider-runtime install chatdeepseek` | 按需下载并安装独立 SDK 环境，返回可配置的引用 |

FastAPI 内嵌 `/docs` 和 `/redoc` 页面当前关闭。源码、wheel/sdist、uv/setuptools 构建、依赖锁和 ripgrep 资源均位于 CoreService；当前 Python 约束是 `>=3.12,<3.13`。交付方式是 Python 包和 CLI，尚不是完整跨平台独立可执行安装包。

数据库默认位于 `~/.zeek/zeek.db`；可通过数据目录设置改变位置。备份/恢复覆盖数据库，不反向恢复外部文件、模型请求、Git 推送或 Gist 发布；恢复后轮换事件身份并阻止旧队列、授权和配置未经核对重放。详见[离线恢复](features/database-restoration.md)和[检查点保留](features/checkpoint-retention.md)。

### 7.2 主要默认值

| 设置 | 默认值 | 说明 |
|---|---|---|
| 单主任务子 Agent 上限 | 5 | 一层委派；可配置 |
| 全服务模型请求并发 | 10 | 主/子/辅助模型共享容量；可配置 |
| 单工具超时 | 120 秒 | 按契约覆盖，不代表所有后台进程只能运行 120 秒 |
| 单任务累计活动时长 | 3600 秒 | 到限暂停，等待审批不计入；可配置 |
| SSE 细粒度事件保留 | 7 天 | 过期后使用业务快照恢复，不承诺无限回放 |
| 每原生线程检查点目标 | 最近 100 个 | 分叉/等待/恢复依赖受保护，可超过目标数 |
| 升级备份数量 | 最近 5 份 | 配置与实际保留保护共同作用 |
| 自动记忆检索 | 开启 | 与自动提取独立 |
| 自动记忆提取 | 关闭 | 可独立选择提取模型 |
| 记忆 Top-K / 注入预算 | 5 条 / 2048 token 估算 | 用户+当前项目合计；按完整条目选择 |
| 自动上下文压缩 | 开启；输入额度 85% 触发 | 默认近期 20 轮、事实边界 50 轮；受固定/容量约束 |
| 普通文本工具预览 | 2000 字符 | 完整结果保留；个别工具有独立分页契约 |
| 默认搜索服务 | Tavily | Brave 可选，需独立搜索凭据 |
| Gist 默认可见性 | 公开 | 每次先预览，再显式发布 |
| 分享预览有效期 | 30 分钟 | 接受发布后继续使用冻结内容 |
| 导出总量限制 | 64 MiB | 服务自定限制，可配置 |
| Gist 限制 | 单文件 1 MiB、合计 5 MiB、最多 20 文件 | 本服务限制，不宣称为 GitHub 平台额度 |
| HTTP 请求总量 | 16 MiB | 上传也包含 multipart 开销；可配置 |

原始会话/记忆不默认自动删除；长期保留与细粒度 SSE/checkpoint 保留策略不同。所有具体配置的合法范围、热更新/重启边界以对应数据模型和[设置说明](features/settings.md)为准。

<a id="boundaries"></a>

安装与解析使用核心固定 pip 26.2.1，通过 --python 管理独立环境，完整哈希校验保留；见[安装工具链](../providers/installer-toolchain.md)。SDK 依赖支持在实际目标机器显式解析：`provider-runtime resolve` 使用已核验版本约束生成完整哈希计划，再通过既有 install 安装；不自动激活或修改 Provider。Windows 实际解析/安装/调用已验证，其他 OS 实机结果仍待验收，见[依赖解析](../providers/sdk-resolution.md)。

## 8. 当前缺口、验证边界与 V2

### 8.1 仍须完成的 V1 工作

| 项目 | 当前事实 | 追踪 |
|---|---|---|
| 全目录原生 Provider | 83 项代码接入及云身份已完成；真实账号、模型与服务端版本验收见人工清单 | [UA04/UA05](../../verification/core-service/user-acceptance.md) |
| SDK 分发完整性 | 70 个 SDK：69 份 Windows 锁与 1 份 macOS arm64 锁；目标机器解析已实现，其他平台实机须验收 | I07m3b |
| 整体联合验收 | I26g4 的配置/权限/恢复本机组合已完成；固定清单全量和 122 项需求映射已核对；真实服务/平台按人工手册验收 | I25/I26、I07m4 |
| 外部账号验收 | Provider、搜索、GitHub/Gist、MCP/OAuth 等真实服务需逐项记录；模拟或本机协议服务不替代真实账号验证 | I26/I27 |
| 正式分发验收 | Windows 干净安装、最终构建、升级/恢复和运维材料已完成；macOS/Linux、容器等实机验收待用户执行 | I27 |

本次没有以原验收台账的“已有证据”自动判定每个原始描述全部成立。R06-03 已补充原生对话工具链证据；工作流拖拽/面板属于 UI，Python/JS 节点已移出 V1。具体需求继续对照[122 项验收台账](../../verification/core-service/acceptance-ledger.md)和[已确认决策](../../design/decisions/original-decisions.md)。

### 8.2 不属于当前已交付能力

- V2：Python/JS 工作流代码节点、PTY、Sim 极简 Agent、第二层子 Agent 委派、知识图谱、云同步。
- V2：Plugin/工作流市场、发布浏览社区、自动更新及完整自动依赖树管理。
- 后续扩展：Python Extension 的实际第三方运行加载，目前只有声明注册。
- V2：硬 token/费用预算、检查点增量压缩方案、摘要质量反馈与高级历史分析等规划项。
- 未交付：音视频与通用文件格式解析、常驻本地大模型/权重管理、完整跨平台独立可执行安装包。
- 服务范围外：UI 会话布局、图形编辑器、状态/上下文依赖图的视觉呈现、IDE 面板。CoreService 提供相关数据和操作接口。

旧阶段百分比估算已停止作为当前结论。83 项代码接入完成；RLS02 自动化已完成，当前剩余按[人工验收](../../verification/core-service/user-acceptance.md)的具体门槛记录，不能用目录数量代替正式发布验收。

## 9. 盘点依据与后续维护

本页以 [FastAPI 应用](../../../../CoreService/src/modules/service/bootstrap.py)、实际路由、[固定 Agent 定义](../../../../CoreService/src/builtin/agents.py)、[工具构造入口](../../../../CoreService/src/modules/agent/internal/runtime/file_tools.py)、[命令类型](../../../../CoreService/src/domain/commands.py)、[随包 Provider 目录](../../../../CoreService/src/data/provider_integrations.json)、OpenAPI 和各子系统最新实施记录交叉核对。

本页的 151 个方法/路径/operationId 与设计、运行时一致；83 项 Provider 的 ID、名称、包、状态及协议对应随包数据；固定工具/Agent/命令名称和本地链接均已核对。各批次的安装、行为测试、构建和真实环境边界分别记录在文末，不把首次文档盘点代替后续实现验收。

后续增加能力时同步本页、任务清单和实施记录；API 改变同步人类参考与 OpenAPI，破坏性影响另写[兼容性记录](../../reference/api/breaking-changes.md)。更新 Provider 时同步总数、可用/待适配数量、协议组合和安装限制；登记、可调用、本机就绪、真实账号通过分别记录。


Abso 配置必须声明两个候选模型；完整响应投影与模型能力边界见 [Abso 接入](../providers/abso-sdk.md)。


Contextual 使用专用 Generate，官方完整文本与用户声明的自定义扩展边界见[接入说明](../providers/contextual-sdk.md)；没有原生模型列表。


RunPod 使用队列端点协议，endpoint ID、Worker 输入能力及远端取消边界见[接入说明](../providers/runpod-sdk.md)。


Kinetica 使用 SQLAssist 生成协议，显式上下文、Bearer 与数据库操作边界见[接入说明](../providers/kinetica-sdk.md)。


Vertex 的项目/区域/API 版本、原生工具签名、思考与凭据边界见[两个云端接入](../providers/vertex-sdk.md)。


Bedrock 通过原生 Converse 和二进制事件流接入，API Key、区域、ARN 与基础模型提示边界见[接入说明](../providers/bedrock-sdk.md)。


SDK 安装默认使用 wheel；1.1 锁可显式声明源码包与构建工具哈希，旧 1.0 引用保持不变，见[源码构建](features/source-builds.md)。

Watsonx 使用独立原生 SDK、显式项目/空间和版本，可选核心 IAM 换取或已有 Bearer，基础模型目录可显式发现，详见[接入说明](../providers/watsonx-sdk.md)。

OCI 两个条目使用独立官方签名进程，支持 API Key、安全令牌及显式 profile，推理复用原生消息和工具转换，详见[接入说明](../providers/oci-sdk.md)。

Apple 本机条目在受支持 Mac 上使用 system 模型；完整历史与工具选择桥接已实现，35 包 Mac 锁已解析，原生运行待实机验收，详见[Apple 接入](../providers/apple-sdk.md)。

Kalibr 与 SpendGuard 通过已冻结的底层模型引用执行，目标独立授权、用量不重复计数，详见[包装接入](../providers/model-wrappers.md)。当前目录 83 项均有代码路径；云身份和发布回归仍在收尾。

Azure、Google、AWS、Databricks 原生身份获取/刷新已接通，明确配置模式和独立认证环境，详见[云身份](../providers/cloud-identity.md)。

## 10. 能力与 API 变更记录（持续追加）

维护规则：每次新增、修改或移除能力/API，都先更新本页当前状态，再在本节末尾追加一条记录。至少记录日期、改动前后、受影响 API/配置、兼容性和迁移要求、验证范围与提交。已经发布的历史条目保留，不用新的汇总覆盖；破坏性变更同时链接独立兼容性文档。没有 API 变化也须明确写出。

### 2026-09-13 · 首次完整盘点

- 基线：rc.51；151 个操作、113 条路径；83 项 Provider，12 项已接通、71 项待适配。
- 内容：建立功能、API、Agent/工具/命令、Provider、运维与未完成范围清单；发现记忆即时写入工具和 Agent 工具目录一致性缺口，加入任务清单。
- API 影响：无接口、字段或运行行为变化；没有迁移步骤。
- 验证：设计/运行时操作集、随包 Provider 名单及 892 个本地链接/锚点核对；仅文档，不运行应用测试。
- 提交：`e4dd89e`（docs(core): inventory current capabilities APIs and builtin providers）。

### 2026-09-13 · rc.52 常用原生 Provider 接入

- 改动前后：新增 ChatGoogleGenerativeAI（Gemini Developer API）、ChatOllama、ChatGroq、ChatOpenRouter、ChatQwen、ChatQwQ、ChatMoonshot。与已有 OpenAI/Anthropic/DeepSeek 等组合后，目录由 **12 available / 71 pending** 变为 **19 available / 64 pending**，协议选择组合由 14 增至 21；83 项总数不变。
- 安装与执行：八个 SDK 接入均提供 Windows x64 / Python 3.12 完整哈希锁，安装时下载所选依赖。新接入使用真实 LangChain 原生类、独立 worker、核心受控 HTTP 和实时凭据；Ollama 的模型权重及服务由用户准备。Gemini/Ollama 原生模型发现与缓存接入既有 Job。
- API 影响：ProviderProtocol 新增 `google_genai`、`ollama_chat`；对应接入须提供 sdk_runtime_ref。沿用 Provider CRUD、models/discover、tests、Run、Context 等接口，仍为 **151 操作 / 113 路径 / 302 Schema**。
- 兼容性：严格枚举客户端须升级，包括只读内置目录的客户端；旧三个协议与已有有效配置保留。Groq JSON Schema 按原生 SDK 使用非流式响应，完成后转发一个输出块。详见[rc.52 迁移记录](../../reference/api/breaking-changes.md#rc51--rc52常用-sdk-与新增原生协议)。
- 验证：**177 个不同定向场景分批通过**：新增原生 SDK 57、配置/目录/API/环境 45、旧三协议/DeepSeek/发现/连接测试/embedding/思考/接口契约回归 75；失败后只复跑相关失败项。实际安装八个环境，CLI 引用和构建 wheel 中代码/目录/锁字节核对通过；Ruff、487 源文件 Windows/Linux/macOS 静态类型检查及两份 OpenAPI/全部 Schema 通过。未运行全量套件，未使用真实云账号或真实 Ollama 推理服务；macOS/Linux 运行未验收。
- 维护约定：自本批起每次能力/API 改动都更新当前清单，并在本节最后追加记录；已同步总索引及任务清单。
- 剩余范围：其他 64 项原生/特殊 SDK、更多平台锁、I16i/I26g4d/I26g4e 和整体发布验收仍待完成；发布剩余暂估 **16%–28%、8–16 开发人日**（环境齐备）。
- 提交：本条与实现同次提交，标题为 `feat(core): adapt common native providers and record capability changes`。

### 2026-09-14 · I26g4e Agent 工具目录一致性

- 提交：本条与修复同次提交，标题为 `fix(core): align agent tool catalog with implemented tools`。

- 改动前后：已实现的 git_commit/git_push/git_pull/run_workflow 原先从 effective_tools 遗漏并产生 unavailable_agent_tools 告警；现已登记，内置 Build、独立自定义定义及 extends:builtin 的读回均正确。未知工具仍告警，显式 tools: [] 仍清空继承列表。
- API 影响：Agent 列表、单项读回及创建/修改响应中的 effective_tools/diagnostics 值按正确目录返回。无新增、删除或改名字段/路径，OpenAPI 仍为 rc.52、151 操作/113 路径/302 Schema；Provider 仍 19 available / 64 pending。
- 兼容性：没有破坏性结构变更；目录刷新可能正常推进受影响 Agent 的版本，修改前应重新 GET 取得 ETag。不改变工具执行权限、运行冻结版本或原生调用路径，Plan/审批/实时撤销仍生效。详见[兼容性说明](../../reference/api/breaking-changes.md#2026-09-14agent-工具目录修正rc52)。
- 验证：先通过三项 API 场景复现遗漏；Agent API/Git 写工具 28 项和工作流权限/主流程 6 项，共 **34 个不同场景分批通过**。修正工作流测试模型额度，使其覆盖权限分支而不被无关的上下文保护暂停；生产限制不变。Ruff 和受影响源码 mypy 通过；仅运行受影响集合，未运行全量套件，详见[实施记录](implementation.md)。
- 剩余范围：I16i 即时记忆工具、I26g4d 配置/权限/恢复组合、其余 SDK 与平台/真实服务终验继续。该修正范围较小，发布剩余估算维持 **16%–28%、8–16 开发人日**（环境齐备）。

### 2026-09-14 · I16i 即时记忆写入

- 之前只有手工记忆 API 和自动提取；现在 Build/可写自定义主 Agent 可以通过 remember_memory 在工具循环中即时写入 Store。固定工具从 24 增加为 25，I16/I16i 与 R06-03 的对话工具缺口已完成。
- 新能力包含当前项目/用户作用域、真实用户原文引用、冻结及实时权限、写入日志和下一模型调用相关检索。Store 故障恢复不重复创建；已删除事实的旧调用不会复活。Plan、子 Agent、工作流及旧工具版本不开放；真实模型的意图与工具选择效果仍需实际账号验收。
- API：没有新增/删除路径或公共字段，OpenAPI 仍为 rc.52，151 操作 / 113 路径 / 302 Schema。Build 定义及 Agent.effective_tools 增加字符串工具名，Memory.source_ids 可以含 Run/用户消息来源。新 Run 使用内部工具版本 33，降级旧二进制的限制已写入[兼容性记录](../../reference/api/breaking-changes.md)。
- 验证：22 个新增原生场景、46 个记忆/Agent/上下文/协议回归、43 个共用模型配置相关回归，合计 **111 个不同场景分批通过**；没有运行全量套件。模拟模型额度扩大仅用于承载新增工具描述，生产上下文保护未改。
- 静态核对：Ruff、mypy、4551 个本地文档链接/锚点及 API 操作目录通过；改动源码与测试保持英文且每文件不超过 1500 行。
- 提交：`feat(core): add explicit agent memory writing tool`，可按该标题定位本条文档与代码的同次提交。
- 剩余范围：I26g4d、其余 64 项 SDK、真实外部服务与跨平台/容器/分发终验。完整发布剩余暂估维持 **16%–28%、8–16 开发人日**（环境齐备）。

### 2026-09-14 · I26g4d 配置与恢复边界

- 完成活动审批、排队、Session 模式/模型、Profile 强度/窗口/输出额度、context clear 和服务重启的联合核验；旧 Run 保持冻结设置，新 Turn 使用新配置。并发接受不会缓存陈旧 Turn，显式 null 仍跳过会话模型。
- 修复隔离 MCP 可写挂载只检查实时上限的缺口：现在连接接受和真正启动前都检查活动 Run 全部冻结只读上限。后续权限放宽不扩大旧 Run，已获批启动也不能绕过；I26g4d/I26g4 标记完成。
- API 兼容性：部分此前错误返回 201 的新连接请求现在返回 403 permission_denied；这是有兼容性影响的行为收紧，处理方式及回滚风险已写入[独立记录](../../reference/api/breaking-changes.md)。没有公共 Schema、路径、数据库或内部 Run 版本变化；OpenAPI rc.52 的连接说明已同步，仍为 151/113/302，工具和 Provider 数量不变。
- 验证：10 个新增原生配置/恢复场景、3 个新增容器边界场景和 44 个不同既有场景，合计 **57 个定向场景分批通过**；未运行全量套件。包含实际服务重启、本机文件与持久状态；模拟 Provider 和容器测试引擎不替代真实账号/Docker/跨平台验收。
- Ruff、mypy、两份 OpenAPI 标准校验及 4575 个本地文档链接/锚点通过；机器规范仅补充连接权限说明，操作目录和模型结构保持一致。
- 提交：`fix(core): enforce frozen permissions for MCP container startup`，按标题可定位本条记录和代码的同次提交。
- 剩余范围：其余 64 项 Provider SDK、其他平台依赖锁、完整服务及真实外部服务/容器/跨平台分发验收。发布剩余暂估 **15%–27%、8–15 开发人日**（环境齐备）。

### 2026-09-14 · I07m3d 四种新增原生 SDK

- 新增 ChatFireworks、ChatTogether、ChatXAI、ChatPerplexity，由 19 available / 64 pending 更新为 **23 available / 60 pending**；SDK worker 由 8 增为 12，条目/协议组合由 21 增为 26。随包目录修订为 2026-09-14.1。
- Perplexity 的 Chat/Responses 显式选择，函数工具需要 Responses 和对应模型；Fireworks 原生基址使用 inference 根。补齐 Fireworks/Together 公开 reasoning、Perplexity 图片格式及公开 reasoning_steps 投影，原生消息/工具/结构化输出和实时授权继续复用 SDK 与核心执行链。
- API：保持 rc.52 的 151 操作 / 113 路径 / 302 Schema，无新增公共字段或协议枚举；目录状态/默认端点/协议数组和 ETag 更新。新类型需显式安装 SDK 环境，不自动迁移旧自定义配置；兼容性及降级限制已在[独立文档](../../reference/api/breaking-changes.md)记录。
- 验证：四个环境实际安装，28 个新 SDK 场景、54 个 API/目录/环境/专用内容场景、69 个已有 SDK/HTTP 场景，共 **151 个不同定向场景分批通过**；实际 wheel 锁与模块资源核验。没有跑全量套件，也未宣称云账号、Docker 或多操作系统已经通过。
- Ruff、mypy、4591 个文档本地链接/锚点、302 个 Schema 与 API 操作对齐通过；最终 wheel 中目录/12 份 SDK 锁及桥接代码与源码一致，SDK 依赖仍在安装阶段下载。
- 提交：`feat(core): add Fireworks Together xAI and Perplexity SDK adapters`，按标题可定位本条记录与实现的同次提交。
- 剩余范围：60 项特殊 SDK、其他平台锁、旧依赖组合、官方专用目录及真实账号/完整服务/跨平台终验。发布剩余暂估 **14%–26%、8–14 开发人日**（环境齐备）。


### 2026-09-14 · I07m3e 再接入四种原生 SDK

- 新增 ChatCerebras、ChatNebius、ChatSambaNova、ChatUpstage，目录由 23 available / 60 pending 变为 **27 available / 56 pending**；原生 SDK worker 16 个，条目/协议组合 30 种，目录修订 2026-09-14.2。
- 实际安装四份 Windows x64 / Python 3.12 完整哈希锁；核心依赖不变，SDK 及较大依赖继续在安装阶段下载。补齐 Nebius 根客户端/Schema、SambaNova 标准图片、Cerebras/Nebius/Upstage 公开 reasoning，并显式请求流式用量。
- 共享回归发现并修复 Perplexity 既有工具续轮问题，保留标准 tool_call 消息交给原生 SDK；SambaNova 同样保持函数/结果 ID，不重写 Agent 循环。详情见[新增适配](../providers/additional-sdk-adapters.md)。
- API 仍为 rc.52 的 151 操作 / 113 路径 / 302 Schema，没有新字段或协议值；新目录状态/ETag、原配置不自动迁移及降级限制见[兼容性记录](../../reference/api/breaking-changes.md)。模型发现复用现有受控 /models，不宣称已在线验证四家全部官方模型目录。
- 28 个新 SDK 场景、67 个 API/目录/环境/专用内容场景及 21 个已有 SDK 运行回归，共 **116 个不同场景分批通过**；失败后只复跑失败/相关变化范围。Ruff、mypy、文档链接、Schema/API 对齐和最终 wheel 检查见[实施记录](implementation.md)。
- 提交：`feat(core): add Cerebras Nebius SambaNova and Upstage SDK adapters`，按标题可定位本条记录与实现的同次提交。
- 剩余 56 项 SDK、特殊云认证、旧依赖/其他平台锁、完整服务和真实账号/Docker/跨平台终验。发布剩余暂估维持 **14%–26%、8–14 开发人日**（环境齐备）；本批减少四项接入，不用目录数量机械换算整体发布进度。


### 2026-09-14 · I07m3f MistralAI、Baseten 与 ClovaX

- 新增 ChatMistralAI、ChatBaseten、ChatClovaX，目录由 27 available / 56 pending 更新为 **30 available / 53 pending**；SDK worker 19 个，条目/协议组合 33 种，目录修订 2026-09-14.3。
- 三份 Windows x64 / Python 3.12 哈希锁实际安装，核心依赖不变，SDK 及较大依赖仍按需下载。Mistral 使用原生 HTTPX/SSE；Baseten 保留原生工具/用量/思考转换，ClovaX 的进程内模块修改留在独立 worker。
- 先复现 Mistral 原生 HTTP 错误被误归类、ClovaX 缺少标准 reasoning，再补响应状态读取与既有转换钩子。图片/思考强度仍依具体模型与用户设置，工具循环、Schema 和取消复用原生实现。
- API 保持 rc.52 的 151 操作 / 113 路径 / 302 Schema，无新字段或枚举；目录/ETag、旧配置不自动迁移及降级说明见[兼容性记录](../../reference/api/breaking-changes.md)。模型发现复用现有受控 /models，未宣称已读取真实账号完整官方目录。
- 27 个新增 SDK/错误场景、76 个 API/目录/环境/专用内容场景、21 个旧 SDK 错误分类回归，共 **124 个不同定向场景分批通过**；失败后只复跑失败或受修复影响的集合。静态、文档及 wheel/CLI 核验结果见[实施记录](implementation.md)。
- NVIDIA 源码/依赖已核对，构造时同步发现/端点改写、aiohttp 及原生错误状态边界仍待实施，保持 pending；详见[本批说明](../providers/mistral-baseten-clova.md)。其余特殊 SDK、旧依赖/其他平台锁与全服务/真实账号/Docker/跨平台终验继续。
- 提交：`feat(core): add Mistral Baseten and ClovaX SDK adapters`，本条历史与实现同次提交；发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备），不以目录数量代替整体发布进度。


### 2026-09-14 · I07m3g NVIDIA 原生接入

- ChatNVIDIA 从 pending 变为 available，目录修订 2026-09-14.4，当前 **31 available / 52 pending**；20 个 SDK worker、34 种条目/协议组合。NVIDIA 1.4.3 的 Windows 完整锁含 42 个 wheel，实际安装成功，核心依赖不变。
- 复用原生模型、客户端校验及流/工具/思考/Schema 解析；受控 session 适配替代外部 aiohttp 连接，短期构造钩子排除隐式发现、别名和静态改址。实际模型/能力来自用户配置；安装计划和运行时均校验已审核版本。
- 标准图片、原生工具元数据及不完整用量补零问题先复现后修复；明确拒绝 202 轮询/重定向，字节行有界并支持分片 UTF-8/CRLF/末行。不会额外下载图片或模型权重，公开错误脱敏。
- API 仍为 rc.52 的 151 操作 / 113 路径 / 302 Schema，无新公共字段或协议值；目录/ETag、新类型版本要求与降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。旧自定义配置不自动迁移。
- 13 个 NVIDIA 通用运行/错误场景、13 个专用传输/目标/用量场景，以及 80 个 API/目录/安装/其他 SDK 相关场景，共 **106 个不同定向场景分批通过**。构建、CLI、静态及文档核验见[实施记录](implementation.md)；测试使用实际 SDK 与模拟 HTTP，未宣称真实账号/自建 NIM/其他 OS/Docker 通过。
- 旧 VLM 资产/202 接口仍未覆盖；其余 52 项 SDK、特殊认证、旧依赖/其他平台锁、全服务及真实环境/跨平台终验继续。完整范围见[NVIDIA 接入](../providers/nvidia-sdk.md)。发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）。
- 提交：`feat(core): add brokered NVIDIA SDK integration`，按标题可定位本条历史与实现的同次提交。


### 2026-09-14 · I07m3h 四种社区 SDK 与旧框架兼容

- 新增 AIMLAPI、Crusoe、Featherless AI、Doubleword，目录由 31 available / 52 pending 变为 **35 available / 48 pending**；24 个 SDK worker、38 种条目/协议组合，目录修订 2026-09-14.5。
- 四份 Windows x64/Python 3.12 完整锁实际安装。AIMLAPI/Featherless 使用独立 LangChain Core 0.3.86/OpenAI 集成 0.3.35；另两家使用 Core 1.6.3/OpenAI 集成 1.6.2。核心依赖不变，大依赖仍在安装时下载。
- 先复现旧 SDK 内部参数、图片格式和 Schema 根客户端缺口，再复用官方消息转换与完整受控客户端修复；工具 ID/参数/结果及历史保持不变。AIMLAPI 禁止模拟哨兵回复，Crusoe 使用明确基址，Doubleword 仅实时调用且不虚构缺失用量；公开 reasoning 缺口使用已有局部转换。
- API 保持 rc.52 的 151 操作 / 113 路径 / 302 Schema，无新公共字段/协议或数据库迁移。目录/ETag 与降级影响见[兼容性记录](../../reference/api/breaking-changes.md)，旧自定义配置不自动迁移。
- 28 个新 SDK 场景、98 个旧框架/API/目录/安装/专用内容场景及 28 个已有 SDK 回归，共 **154 个不同定向场景分批通过**。实际 SDK 配合模拟 HTTP；静态、文档、wheel/CLI 核验见[实施记录](implementation.md)，不作为真实账号、其他 OS 或 Docker 验收。
- 首批旧框架兼容完成，其余 48 项接入、特殊云认证、自动解析/其他平台锁和全服务/真实环境/跨平台发布终验继续。详见[本批接入](../providers/legacy-sdk-adapters.md)；完整发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）。
- 提交：`feat(core): add community providers and legacy SDK compatibility`，按标题定位本条历史与实现的同次提交。

### 2026-09-14 · I07m3i 十种社区 SDK

- 接入 Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx，十份 Windows x64/Python 3.12 完整锁已实际安装；Duel/NetMind 复用隔离 LangChain 0.3，Telnyx 使用原生 OpenAI 1.109.1 依赖组合，核心依赖不变。目录由 35 available / 48 pending 更新为 **45 available / 38 pending**，34 个 SDK worker、48 种条目/协议组合，修订 2026-09-14.6。
- 普通客户端注入与原生根资源分别接入；公开 reasoning 缺失先复现后复用现有局部兼容层。模型名、端点、凭据、输出上限及明确思考参数遵循服务配置，不使用 SDK 的默认模型或静态目录代替实际选择。
- NetMind 的 Jupyter 和 GreenNode 的额外依赖均在安装时下载到隔离 SDK 环境，不进入核心 wheel、不启动附加服务；依赖闭包和版本记录在[本批说明](../providers/expanded-community-sdk.md)。
- API 保持 rc.52 的 151 操作 / 113 路径 / 302 Schema，无新增公共字段/协议或数据库迁移。目录/ETag、新类型安装要求及降级影响见[兼容性记录](../../reference/api/breaking-changes.md)，旧自定义配置不自动迁移。
- **202 个不同定向场景**分批通过，覆盖新 SDK、旧消息兼容、HTTP Run/Context/发现、配置目录、安装和缺省参数。构建、CLI、静态及文档核验见[实施记录](implementation.md)；实际 SDK 配合模拟 HTTP，不作为真实账号或其他平台验收。
- 其余 38 项接入、特殊云身份/部署/传输、其他平台锁及自动解析、全服务/真实环境/跨平台终验继续；发布剩余仍暂估 **14%–26%、8–14 开发人日**（环境齐备）。本批减少十项适配，余下专用 SDK 和外部验收占比更高，不按目录数量直接折算发布进度。
- 提交：`feat(core): add ten native community SDK providers`，按标题定位本条历史与实现的同次提交。

### 2026-09-14 · I07m3j Apertis、Amazon Nova 与 Sarvam

- Apertis、Amazon Nova、Sarvam 三种专用客户端、三份 Windows 完整锁已实际安装；公开思考、分片并行工具、Sarvam 认证/消息、Apertis 错误状态与版本约束已接入，缺失或矛盾用量不补零、不重复结算。目录由 45 available / 38 pending 更新为 **48 available / 35 pending**；37 个 SDK worker、51 种条目/协议组合，修订 2026-09-14.7。三份锁为 35/38/35 个 wheel，核心依赖不变。
- 原生 SSE、模型与工具绑定继续复用；Apertis 保留思考字段及增量工具 index/ID/参数，Sarvam 官方消息投影保留图片和多段文本。流身份元数据避免重复拼接，矛盾身份明确失败。
- Sarvam 由核心每次重新解析并设置专用认证头，支持轮换/撤销；Schema 参数走 SDK 公开请求扩展，需端点实际支持。Nova 使用 API key，系统工具关闭，不代表 Bedrock 已交付。版本和实际边界见[本批接入](../providers/native-client-sdk.md)。
- 本批只对完整、一致的提供方用量结算一次；部分/矛盾记录保持不可用，最多保留两组原始样本用于诊断。Apertis 错误钩子保留 HTTP 状态，不公开错误正文。
- 无新增公共路径/字段/协议值或数据库迁移；OpenAPI 保持 rc.52 的 151/113/302。目录 ETag、Sarvam 基址/认证及新类型降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。旧自定义配置不自动转换。
- **218 个不同定向场景**分批通过；实际 SDK 配合模拟 HTTP，覆盖基本运行、专项流/凭据/版本、既有模型、HTTP、旧消息、安装及 embedding。静态、构建和文档核验见[实施记录](implementation.md)，不作为真实账号/其他平台验收。
- 其余 35 项原生/特殊 SDK、云身份/部署、自动解析/其他平台锁、全服务及真实环境终验继续。正式发布剩余仍暂估 **14%–26%、8–14 开发人日**（环境齐备），不按目录数量直接换算完成率。
- 提交：`feat(core): add Apertis Nova and Sarvam native clients`，本条历史与实现同次提交。

### 2026-09-14 · I07m2c Azure OpenAI 原生部署

- AzureChatOpenAI 复用核心原生客户端，接通显式资源根/API 版本/部署名与 API Key；图片、思考强度、工具续轮、结构化输出、取消、凭据轮换、工作区重新激活和 HTTP 对话已验证。当前 49 available / 34 pending、12 项核心客户端、37 个 SDK worker、52 种条目/协议组合。目录从 48/35 更新为 **49/34**，修订 2026-09-14.8。
- 新增 azure_openai.api_version，配置与冻结目标严格绑定；每次派发前从登记凭据解析 api-key，不使用环境 AD token。原生 LangChain/OpenAI 复用核心已有依赖，无额外安装或模型下载。
- 设计 API 升至 rc.53：151 操作/113 路径/303 Schema。旧类型省略新字段的序列化和激活身份保持兼容；严格客户端与降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。运行时包版本和数据库迁移不变。
- 119 个不同定向场景分批通过；Ruff、6 个改动源码模块的 mypy、两份 OpenAPI 与全部 303 Schema、运行时操作盘点及实际 wheel/CLI 核验通过。新增测试先暴露 SDK 认证互斥问题，修复后通过；另复现并去除旧 Azure 日期 API 不支持的多余 store 参数。仅运行受影响集合，没有执行全服务测试套件。
- Entra/托管身份和管理端部署发现尚未接入；发现请求明确返回 422，声明模型仍可读回。在线 Azure 账号与其他平台未计入已验收，详见[Azure 接入](../providers/azure-openai.md)。正式发布剩余维持暂估 **14%–26%、8–14 开发人日**（环境齐备）；其余 34 项 Provider、Entra/其他云认证、平台锁与旧依赖组合、全服务回归及真实外部服务/跨平台终验继续。
- 阶段提交标题：`feat(core): add native Azure OpenAI deployment routing`；前阶段提交 `51c42da`。

### 2026-09-14 · I07m3b1 目标机器 SDK 哈希计划

- 新增 CLI resolve：在实际主机 CPython 3.12 中利用 pip 原生解析，生成可审核的既有 SDKRuntimePlan；固定已核验版本、校验 wheel/来源/哈希/平台，失败与取消清理，不自动安装或激活。
- 33 个解析/环境场景通过；修复实际 Windows 架构标记缺失，39 包计划的真实下载解析、独立安装及原生 worker 调用验证通过。其他平台实机/在线 Provider 仍未验收，见[解析说明](../providers/sdk-resolution.md)。
- 无 HTTP 字段/路径/协议或数据库迁移变化，仍为 rc.53、151/113/303；49 available / 34 pending 不变。新增 CLI 与诊断文本兼容性见[记录](../../reference/api/breaking-changes.md)。
- 本轮完整回归正在执行，结果另记；此阶段暂沿用发布剩余 **14%–26%、8–14 开发人日**，尚未达到剩余 10% 以内。
- 阶段提交标题：`feat(core): resolve SDK hash plans on the target host`；前阶段提交 `f91ab01`。

### 2026-09-14 · I07m3k ModelScope 原生 SDK

- 接通 ModelScopeChatEndpoint，目录从 49/34 更新为 **50 available / 33 pending**，38 个 SDK worker、12 项核心客户端、53 种条目/协议组合，修订 2026-09-14.9。
- 发行包名修正为 langchain-modelscope-integration；68 包完整锁实际安装，固定集成/辅助依赖，聊天类导入不加载本地 pipeline 或 torch。resolver 将上游漏报的必需辅助包作为显式求解根，已实际生成完整新计划。
- 18 个不同专项场景分批通过，包含图片、思考强度、公开 reasoning、工具/结构化输出、取消/撤销/错误和 HTTP Run/Context；完整服务回归继续分组收拢，结果另记。详见[ModelScope 接入](../providers/modelscope-sdk.md)。
- HTTP 仍为 rc.53、151/113/303，无新增字段/协议/迁移；目录包名、状态与版本限制见[兼容性记录](../../reference/api/breaking-changes.md)。其他 33 项、在线账号和其他平台仍待验收。
- 正式发布暂估剩余 **12%–22%、7–12 开发人日**（环境齐备）：目标机器求解和本批原生兼容已交付，仍不能判定已达到用户要求的剩余 10% 以内；最终随联合验收结果复估。
- 阶段提交标题：`feat(core): add isolated native ModelScope chat support`；前阶段提交 `a9af902`。

### 2026-09-14 · I07m2d 1Claw Shroud 网关

- 1Claw 由 pending 改为 available，当前 **51 available / 32 pending**、13 项核心客户端、38 个 SDK worker、54 条目/协议组合，目录修订 2026-09-14.10。
- 新增类型化 shroud Agent ID/上游配置；使用核心 ChatOpenAI，专用头逐次认证与轮换，禁止 SDK 头覆盖，目标变更须重新激活且旧绑定仍拒绝。
- API rc.54：151 操作/113 路径/304 Schema。旧 Provider 序列化和摘要不变，新字段的严格客户端升级要求见[兼容性记录](../../reference/api/breaking-changes.md)。
- 65 个不同专项与既有回归场景通过，含持久 HTTP Run/Context；真实 Shroud 账号未验收，Vault/计费须由用户预配置。详见[Shroud 接入](../providers/shroud-provider.md)。
- 正式发布仍暂估剩余 **12%–22%、7–12 开发人日**，本轮继续补齐其他接入与并发/完整验收，尚未认定达到剩余 10% 以内。
- 阶段提交标题：`feat(core): add typed Shroud gateway authentication`；前阶段提交 `2aace2c`。

### 2026-09-14 · I07m3l Interfaze 原生 SDK

- 接通 ChatInterfaze，目录变为 **52 available / 31 pending**、39 个 SDK worker、13 项核心客户端、55 条目/协议组合，修订 2026-09-14.11。
- 42 包 Windows 完整锁实际安装；复用原生输入、工具、Schema、流和边带去重，保留公开 reasoning/precontext，前者投影为标准内容块，不推测缺失思考或冒充先前注入来源。
- 17 个不同专项场景通过，含图片/强度、工具/结构化输出、错误、取消/撤销、边带标签及 HTTP Run/Context；见[Interfaze 接入](../providers/interfaze-sdk.md)。真实账号和其他平台仍待验收。
- API 保持 rc.54、151/113/304，无新字段/协议/迁移；目录与降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。
- 正式发布暂估仍为 **12%–22%、7–12 开发人日**，最终以本轮验收收拢后的剩余清单复估，尚未认定达到剩余 10% 以内。
- 阶段提交标题：`feat(core): add native Interfaze streaming support`；前阶段提交 `1b9ddb8`。

### 2026-09-14 · I25i/I26g5 业务写入排队与验收核对

- 改动前同服务业务写连接直接竞争 BEGIN IMMEDIATE；改动后先异步排队，再开启事务，取消释放等待者，直接/继承活动上下文的嵌套写入明确拒绝。原生 Saver/Store 和其他连接仍受 SQLite 锁约束，没有副作用重试。
- API 仍为 rc.54、151 操作/113 路径/304 Schema，目录仍为 52/31；无公共字段或数据库格式变化。此前三个 Provider 接入提交为 ModelScope `2aace2c`、Shroud `1b9ddb8`、Interfaze `6263384`。
- 99 个不同事务及业务回归场景通过。中断续跑后的基线合并 2,527 通过 / 8 环境跳过，详见[回归与发布缺口](../../verification/core-service/release-regression.md)，不称为单次全量通过。任务勾选按已有证据核对，正式发布仍未完成。
- 阶段提交标题：`fix(core): serialize local writes and reconcile release validation`。

### 2026-09-14 · I11f Windows 高位退出状态

- 修复命令守卫对高位 DWORD 的退出转换：从 OverflowError/可能超时变为保留实际 32 位退出码；不改变进程权限、取消或后代清理策略。
- 3 个新增真实复现和 8 项既有进程场景共 11 项通过，详见[回归补充](../../verification/core-service/release-regression.md#windows-高位退出码补充)。无 API 字段、数据库格式或目录变化；业务排队阶段提交为 `ea95ab9`。
- 阶段提交标题：`fix(core): preserve unsigned Windows command exit statuses`。

### 2026-09-14 · I07m3m Writer 与 Yutori

- 新增两个原生 SDK，目录从 52/31 变为 54 available / 29 pending，41 SDK、13 项核心客户端、57 种条目/协议组合，修订 2026-09-14.12。36/49 包 Windows 完整锁实际安装通过。
- Writer 原生客户端/模型发现、按模型声明保留图片、合法 JSON 工具参数、流角色/公开 reasoning 和严格 usage；Yutori 原生 Chat、图片/强度、公开 reasoning 和流用量。详见[接入与边界](../providers/writer-yutori-sdk.md)。不接入浏览器客户端或额外供应商工具。
- 41 个不同新增场景和 41 个已有回归共 82 项分批验证；API 仍为 rc.54、151/113/304，无数据库迁移或协议扩展。目录 ETag/状态、安装及降级影响写入[兼容性记录](../../reference/api/breaking-changes.md)。Windows 退出码阶段提交为 `7c39107`。
- 阶段提交标题：`feat(core): add native Writer and Yutori adapters`。正式发布仍未完成。

### 2026-09-15 · I07m3n Hugging Face 原生远端推理

- 新增 ChatHuggingFace，目录由 54/29 变为 55 available / 28 pending，42 SDK、58 条目/协议组合，修订 2026-09-15.1。42 包 Windows 完整锁实际安装。
- 受控原生 HTTP factory、标准图片与历史保留、明确模型/强度、嵌套公开思考和严格 usage；原生工具/Schema/错误分类通过。23 个不同新增场景及 20 个目录回归共 43 项分批通过，见[本批说明](../providers/huggingface-sdk.md)。
- API rc.54、151/113/304，无字段或数据库迁移；目录缓存和降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。此前 Writer/Yutori 提交为 `cc81cf0`。
- 阶段提交标题：`feat(core): add native Hugging Face endpoint support`。

### 2026-09-15 · I07m3o LiteLLM 原生接入

- 目录由 55/28 变为 56 available / 27 pending、43 SDK、59 条目/协议组合，修订 2026-09-15.2；75 包完整 Windows 锁实际安装。
- 原生 ChatLiteLLM、明确 Chat 路线、受控客户端、固定协议/模型、原始 Provider 用量；不把 LiteLLM 估算和补值记为实际用量。28 个不同新增场景与 20 个目录回归共 48 项分批验证，见[接入与边界](../providers/litellm-sdk.md)。
- API rc.54、151/113/304 无字段或数据库迁移，目录缓存/降级与保留前缀限制见[兼容性记录](../../reference/api/breaking-changes.md)。前一阶段 Hugging Face 提交为 `3ae44d8`。
- 阶段提交标题：`feat(core): add scoped native LiteLLM support`。

### 2026-09-15 · I07m3p Cohere V2 原生接入

- 目录由 56/27 变为 57 available / 26 pending、44 SDK、13 核心客户端、60 条目/协议组合，修订 2026-09-15.3；46 包 Windows 完整锁实际安装。
- 新增原生 V2 工具/图片/Schema、公开 thinking/tool_plan/引用、交错参数流、真实 token 与模型分页；40 个不同新增场景和 65 个已有协议/API 场景，共 105 项通过。真实账号/其他平台未验收，见[说明](../providers/cohere-sdk.md)。
- API rc.55 的 ProviderProtocol 新增 cohere_chat，151/113/304 不变，无数据库迁移。严格枚举客户端需升级，见[兼容性记录](../../reference/api/breaking-changes.md)。前两阶段提交：Hugging Face `3ae44d8`、LiteLLM `3a7d1a4`。
- 三阶段后发布剩余暂估 **11%–20%、6–11 开发人日**（环境齐备）；仍有 26 项接入、云身份、联合回归及真实服务/平台终验，尚未达到剩余 10% 以内。
- 构建/静态核对：548 项 wheel 源码/数据与工作区一致，包内 CLI、Ruff、三平台目标类型检查、两份规范及 4,937 个本地链接/锚点通过；没有将类型目标检查当作其他平台实机验收。
- 阶段提交标题：`feat(core): add native Cohere V2 protocol support`。

### 2026-09-15 · I07m3q 同步 SDK 传输

- 新增同步线程受控 HTTP 底座，原异步路线继续可用；未新增可执行 Provider，目录仍为 57/26，API rc.55 和 151/113/304 不变。
- 12 项专项及 72 项 SDK 关联场景通过，Ruff/mypy 通过；没有新增公共字段、数据库迁移或安装依赖。验证与限制见[说明](../providers/synchronous-sdk.md)。
- 发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）。上一阶段 Cohere 提交为 `8c81963`；本阶段提交标题：`feat(core): bridge synchronous SDK HTTP through the owner loop`。

### 2026-09-15 · I07m3r AI21 原生接入

- 目录由 57/26 变为 58 available / 25 pending、45 SDK、61 条目/协议组合，修订 2026-09-15.4；49 包完整 Windows 锁实际安装。
- 标准图片保持结构、完整工具/Schema、并行参数流、明确强度和停止词、严格实际用量。26 个不同新增场景与 20 项目录回归，共 46 项通过；真实账号与其他平台未验收，见[说明](../providers/ai21-sdk.md)。
- API rc.55、151/113/304 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 25 项接入、云身份、联合回归与外部服务/平台终验继续。
- 上一阶段提交：`be76df2`；本阶段提交标题：`feat(core): add native AI21 Studio SDK support`。

### 2026-09-15 · I07m3s Pipeshift 原生接入

- 目录由 58/25 变为 59 available / 24 pending、46 SDK、62 条目/协议组合，修订 2026-09-15.5；63 包完整 Windows 锁实际安装。
- 受控同步原生客户端、完整输出上限/停止词/强度、图片与工具输入、实时参数流及原始用量校验。32 个不同新增场景与 22 项目录/API 回归，共 54 项通过；真实账号与其他平台未验收，见[说明](../providers/pipeshift-sdk.md)。
- API rc.55、151/113/304 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 24 项接入、云身份、联合回归与外部服务/平台终验继续。
- 合并收尾：Ruff、7 个模块的三平台目标类型检查、两份 OpenAPI/304 Schema、4,986 个本地链接/锚点及 46 份 SDK 锁通过。实际 wheel 的 554 项源码/数据与工作区一致，包内 CLI 验证 AI21/Pipeshift 锁通过；能力页旧历史与 122 项需求 ID 保留。类型目标检查不代替其他 OS 实机验收。
- 上一阶段提交：`47db6a8`；本阶段提交标题：`feat(core): complete native Pipeshift SDK request handling`。

### 2026-09-15 · I07m2e Cloudflare Workers AI 原生接入

- 目录由 59/24 变为 60 available / 23 pending、47 SDK、63 条目/协议组合，修订 2026-09-15.6；42 包完整 Windows 锁实际安装。
- 类型化账号与冻结校验、受控原生 REST、标准图片/工具/Schema、实时参数流、强度和严格用量。46 个不同新增场景与 54 项关联回归，共 100 项通过；真实账号与其他平台未验收，见[说明](../providers/cloudflare-sdk.md)。
- API rc.56 新增 CloudflareOptions/ProviderDefinition.cloudflare，151 操作/113 路径不变，305 Schema；无数据库迁移，旧配置序列化保持兼容；目录缓存/降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 23 项接入、云身份、联合回归与外部服务/平台终验继续。
- 上一阶段提交：`144cf96`；本阶段提交标题：`feat(core): add account-scoped Cloudflare Workers AI support`。

### 2026-09-15 · I07h2 Cloudflare 官方模型发现

- 官方账号级 Model Search、明确分页、无元数据时读到空页、重复页/计数/总量保护、共享字节预算和每页实时授权已接入；不调用模型、不启动 SDK worker，不猜模型能力。
- 21 个新增场景和 12 项已有发现/HTTP 回归共 33 项通过；测试夹具重复开库问题修正后四项权限定向通过。Ruff/mypy 通过，未运行全服务套件，见[说明](features/cloudflare-discovery.md)。
- API 仍为 rc.56、151/113/305，原 Cloudflare 发现从 422 变为接受 202 Job；现有请求/响应结构不变，无数据库迁移。目录修订 2026-09-15.7，仍为 60/23、47 SDK、63 条目/协议组合。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备），其余 SDK/云身份和终验继续。上一阶段提交为 `d2d6386`；本阶段提交标题：`feat(core): discover official Cloudflare account models`。

### 2026-09-15 · I07m3t DigitalOcean Gradient 原生接入

- 目录由 60/23 变为 61 available / 22 pending、48 SDK、64 条目/协议组合，修订 2026-09-15.8；55 包完整 Windows 锁实际安装。
- 原生 pydo 与 Azure Core 受控传输、完整图片/工具/Schema/强度、严格用量及错误流保护。40 个不同新增场景与 25 项关联回归，共 65 项通过；真实账号与其他平台未验收，见[说明](../providers/gradient-sdk.md)。
- API rc.56、151/113/305 不变，无新字段、协议值或数据库迁移；目录缓存/降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。
- 正式发布剩余仍暂估 **11%–20%、6–11 开发人日**（环境齐备）；其余 22 项接入、云身份、联合回归与外部服务/平台终验继续。
- 补充修复：先复现 5 个错误流被当作空成功的场景，再统一拒绝 error 帧/无有效响应；14 项错误与正常工具流定向复验通过，兼容性记录已说明状态变化。
- 最终核对：14 个源码模块的三平台目标类型检查、Ruff、两份 OpenAPI/305 Schema、5,050 个本地链接/锚点及 48 份 SDK 锁通过；560 项 wheel 源码/数据逐字节一致，包内 CLI 可验证 Cloudflare/Gradient 锁。保留旧能力历史和 122 项需求 ID；类型检查不代表其他 OS 实机验收。
- 上一阶段提交：`f6e9bcd`；本阶段提交标题：`feat(core): add native Gradient inference and reject failed streams`。


### 2026-09-15：AlephantAI 原生接入

2026-09-15 I07m3u：AlephantAI 原生 SDK、42 包 Windows 完整锁已安装；15 项原生/HTTP 场景和 22 项目录/契约回归通过。目录 62 available / 21 pending、49 SDK、65 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

原生构造传入明确密钥占位和受控 HTTP 客户端，真实凭据只在核心逐请求注入。能力正文同步，详见 [AlephantAI 接入](../providers/alephant-sdk.md)。真实账号验收另列，不将其等同于其余 Provider 已实现。


### 2026-09-15：KServe 与 Parallel 原生接入

2026-09-15 I07m3v：KServe 与 Parallel 原生接入。30 项原生/HTTP、32 项参数/来源/版本和 22 项目录契约回归通过。 目录 64 available / 19 pending、51 SDK、67 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

复用固定原生请求构造与受控 OpenAI SSE 解析，完整保留图片、工具、公开 reasoning、原始用量和 Parallel 来源信息。KServe 固定 openai_chat 并使用根下 /v1，不自动探测或回落张量协议；Parallel 端点可能忽略参数，不承诺服务端硬上限。

能力正文同步，详见[接入说明](../providers/kserve-parallel-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-15：PredictionGuard 原生参数与完整流式接入

2026-09-15 I07m3w：PredictionGuard 原生参数与完整流式接入。32 项原生/HTTP/参数/用量/版本场景和 24 项目录与共享适配回归通过。 目录 65 available / 18 pending、52 SDK、68 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatPredictionGuard 原生模型类与参数构造，复用受控 OpenAI 兼容传输补齐上游图片、工具和用量缺口。输出上限映射 max_completion_tokens，禁止构造时探测和 SDK 图片下载，官方 /models 可读；未新增 API 字段。

能力正文同步，详见[接入说明](../providers/predictionguard-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-15：Xinference 远端原生客户端接入

2026-09-15 I07m3x：Xinference 远端原生客户端接入。31 项原生/HTTP/参数/版本场景和 22 项目录契约回归通过。 目录 66 available / 17 pending、53 SDK、69 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 xinference-client 原生 Chat handle 与 SSE 解码，明确 model UID、服务根和受控 HTTP，不构造集群发现客户端。49 包锁只安装客户端，不安装服务器/权重。复现并修复未读错误响应覆盖 HTTP 分类，7 项错误边界单独复验通过。

能力正文同步，详见[接入说明](../providers/xinference-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Diffbot RAG Chat 原生接入

2026-09-16 I07m3y：Diffbot RAG Chat 原生接入。31 项原生/HTTP/参数/用量/版本场景和 22 项目录契约回归通过。 目录 67 available / 16 pending、54 SDK、70 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatDiffbot 与固定原生 RAG payload 构造，受控兼容客户端补齐模型选择、结构化消息和完整流投影。默认根来自已安装 diffbot-python 常量，不开启知识图谱/抓取管理 API。实际模型能力与端点支持仍须在线核实。

能力正文同步，详见[接入说明](../providers/diffbot-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：SeekrFlow 原生请求与模型列表

2026-09-16 I07m3z：SeekrFlow 原生请求与模型列表。31 项原生/HTTP/参数/版本、5 项专用列表和 33 项模型发现/目录契约回归通过。 目录 68 available / 15 pending、55 SDK、71 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 seekrai 的请求构造和 SSE 行解析，修正旧 LangChain 输入与工具/图片丢失路径。核心按原生契约发送原始 Authorization key；聊天 /inference/chat/completions，列表 /flow/pt-models，禁止管理写入。61 包锁已安装，实际账号能力仍需验收。

能力正文同步，详见[接入说明](../providers/seekrflow-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：固定依赖安装工具链

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

API rc.56、151 操作/113 路径/305 Schema，目录 68/15 不变。无业务接口或数据库迁移；已有 SDK 环境不变。源码部署需要同步核心依赖，详见[说明](../providers/installer-toolchain.md)。


### 2026-09-16：Azure AI 当前原生类接入

2026-09-16 I07m3aa：Azure AI 当前原生类接入。35 项原生/HTTP/参数/版本/结构化流场景和 22 项目录契约回归通过。 目录 69 available / 14 pending、56 SDK、72 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

目录历史类名在固定发行包中映射到 AzureAIOpenAIApiChatModel；使用当前官方 OpenAI API 类、明确资源端点和受控客户端，不依赖已退役 Inference SDK。72 包锁已安装，普通和结构化流均保留原始用量；自动 Entra 获取/刷新与项目管理仍未接入。

能力正文同步，详见[接入说明](../providers/azure-ai-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Databricks 明确端点原生接入

2026-09-16 I07m3ab：Databricks 明确端点原生接入。33 项原生/HTTP/参数/版本/工作区隔离场景和 22 项目录契约回归通过。 目录 70 available / 13 pending、57 SDK、73 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用 ChatDatabricks 的原生输入构造和受控 OpenAI 客户端，model 指定实际 serving endpoint，base_url 明确给出工作区 serving-endpoints 根。保留标准消息、公开 custom_outputs 和原始用量；不初始化默认 WorkspaceClient 或自动 OAuth/网关切换。155 包完整锁已安装。

能力正文同步，详见[接入说明](../providers/databricks-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Abso 明确双模型路由

2026-09-16 I07m3ac：Abso 明确双模型路由。24 项原生/HTTP/路由/用量/版本场景及 22 项目录契约回归通过。 目录 71 available / 12 pending、58 SDK、74 条目/协议组合；API rc.57 新增 AbsoOptions；151 操作/113 路径不变，306 Schema。

保留原生消息转换，接通明确 fast_model/slow_model、受控异步完整响应、图片/工具/思考/结构化输入和原始用量。40 包完整锁已安装；新增路由参与项目激活和运行冻结。

能力正文同步，详见[接入说明](../providers/abso-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Contextual 原生 Generate 接入

2026-09-16 I07m3ad：Contextual 原生 Generate 接入。18 项原生/HTTP/版本/自定义端点场景及 22 项目录契约回归通过。 目录 72 available / 11 pending、59 SDK、75 条目/协议组合；API rc.58 新增 contextual_generate；151 操作/113 路径/306 Schema 不变。

接通原生异步 Generate、系统指令/完整历史、完整响应及未知用量；41 包完整锁已安装。官方接口与用户声明的扩展能力分开说明，模型发现明确返回不支持。

能力正文同步，详见[接入说明](../providers/contextual-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：RunPod 原生队列端点接入

2026-09-16 I07m3ae：RunPod 原生队列端点接入。27 项原生/HTTP/版本/任务边界场景及 22 项目录契约回归通过。 目录 73 available / 10 pending、60 SDK、76 条目/协议组合；API rc.59 新增 runpod_jobs；151 操作/113 路径/306 Schema 不变。

接通原生输入构造、一次提交/同任务轮询、完整结果投影与核心取消；41 包完整锁已安装。未知用量不按字符估算，未确认远端取消记录诊断；真实 Worker 能力由用户配置。

能力正文同步，详见[接入说明](../providers/runpod-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Kinetica 原生 SQLAssist 接入

2026-09-16 I07m3af：Kinetica 原生 SQLAssist 接入。11 项原生/HTTP/版本场景、14 项协议/错误回归及 22 项目录契约回归通过。 目录 74 available / 9 pending、61 SDK、77 条目/协议组合；API rc.60 新增 kinetica_sql；151 操作/113 路径/306 Schema 不变。

复用原生消息转换和双层 SQLAssist 响应封装，明确端点/Bearer 凭据；52 包完整锁已安装。不隐式读取数据库 context 或执行 SQL，未知用量不补零，扩展能力按实际服务器声明。

能力正文同步，详见[接入说明](../providers/kinetica-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Vertex Gemini/Anthropic 明确云目标接入

2026-09-16 I07m3ag：Vertex Gemini/Anthropic 明确云目标接入。22 项原生场景、19 项 HTTP/协议/错误/版本回归及 22 项目录契约回归通过。 目录 76 available / 7 pending、63 SDK、79 条目/协议组合；API rc.61 新增 VertexOptions 和两个协议；151 操作/113 路径不变，307 Schema。

接通两个原生入口、项目/区域/API 版本冻结与受控 Bearer、思考签名/公开思考/实际用量；两份 72 包完整锁已安装。Gemini 不删除思考签名，Anthropic 使用原生标准块转换；自动 ADC 和管理目录仍独立待办。

能力正文同步，详见[接入说明](../providers/vertex-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Bedrock 原生 Converse 接入

2026-09-16 I07m3ah：Bedrock 原生 Converse 接入。17 项原生/错误场景、5 项 HTTP/协议/版本回归及 22 项目录契约回归通过。 目录 77 available / 6 pending、64 SDK、80 条目/协议组合；API rc.62 新增 BedrockOptions 和协议；151 操作/113 路径不变，308 Schema。

接通原生 Converse 消息/Schema 与 Boto 二进制事件流，受控 API Key、明确区域、ARN/基础模型提示；46 包完整锁已安装。不隐式创建管理客户端，不按未知模型名降级为非流式，自动 AWS 身份仍独立待办。

能力正文同步，详见[接入说明](../providers/bedrock-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16 I27e：显式源码安装

2026-09-16 I27e：显式 SDK 源码构建已完成。锁 1.1 明确 source_builds/build_requirements，来源和构建工具使用完整哈希；旧 1.0 行为/引用不变。43 项不同定向验证通过，64 个旧 SDK 引用保持有效；三个 IBM COS 2.14.3 源码包已实际构建，Watsonx 的 54 个运行依赖通过 pip check 和原生导入。目录仍为 77 available / 6 pending；HTTP API rc.62、151/113/308 不变。Watsonx 推理与最终发布验收继续实施。

新增 CLI 锁格式 1.1，旧 CLI 需升级才能读取新锁；旧命令和 HTTP API 不变。实现提交见 Git 历史，前一阶段 Bedrock 为 `1822a90`。


### 2026-09-16：Watsonx 原生接入与 IAM 认证

2026-09-16 I07m3ai：Watsonx 原生接入与 IAM 认证。14 项原生/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景及 22 项目录契约回归通过。 目录 78 available / 5 pending、65 SDK、81 条目/协议组合；API rc.63 新增 WatsonxOptions 和协议；151 操作/113 路径不变，309 Schema。

接通基础模型和部署端点，原生消息/工具、图片、思考强度及 SSE；核心服务换取并缓存短期 IAM token，凭据变更重新校验。54 个运行依赖与独立构建工具锁已安装，基础模型目录按明确操作发现，部署 ID 手动配置。

能力正文同步，详见[接入说明](../providers/watsonx-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：OCI 原生推理与独立签名

2026-09-16 I07m3aj：OCI 原生推理与独立签名。18 项原生/签名/错误/Schema 场景、8 项配置/API 场景及 22 项目录契约回归通过。 目录 80 available / 3 pending、67 SDK、83 条目/协议组合；API rc.64 新增 OCIOptions 和两种协议；151 操作/113 路径不变，310 Schema。

两个 OCI 条目复用原生消息、工具和 Schema 转换；独立认证进程使用官方 Signer 签署原始请求字节，支持 JSON API Key、安全令牌及显式配置文件。两份 67 包依赖锁已安装，推理 worker 不接收私钥，不隐式加载 ADS 或管理目录。

能力正文同步，详见[接入说明](../providers/oci-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Apple 本机模型与外部工具执行桥接

2026-09-16 I07m3ak：Apple 本机模型与外部工具执行桥接。9 项适配层场景、5 项配置/平台场景及 22 项目录契约回归通过；Mac 原生运行待用户实机验收。 目录 81 available / 2 pending、68 SDK、84 条目/协议组合；API rc.65 新增本机协议与 URI；151 操作/113 路径/310 Schema 不变。

接通本机 system 模型；完整历史显式编码，工具选择使用受限 JSON，工具执行留在核心。35 包 macOS arm64 哈希锁已解析，当前 Windows 未安装或运行 Apple 原生框架，不能写成实机通过。

能力正文同步，详见[接入说明](../providers/apple-sdk.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：Kalibr 与 SpendGuard 包装型 Provider

2026-09-16 I07m3al：Kalibr 与 SpendGuard 包装型 Provider。5 项 Kalibr 原生场景、4 项已安装 SpendGuard SDK/Sidecar 方法替身场景、5 项冻结解析场景、3 项 HTTP 场景及 22 项目录契约回归通过。 目录 83 available / 0 pending、70 SDK、86 条目/协议组合；API rc.66 新增包装选项和两种协议；151 操作/113 路径不变，312 Schema。

补齐两种包装型接入，底层模型从已配置引用冻结，逐次独立授权，原始图片/工具/强度/用量通过核心原生模型传递；活动 Job/Run 与当前配置均保护叶子 Provider 引用。禁止路由方扩展目标或工具，Sidecar 变更决策不会绕过核心权限。两份 59/46 包锁已安装。

能力正文同步，详见[接入说明](../providers/model-wrappers.md)。真实账号和其他平台仍按[用户验收](../../verification/core-service/user-acceptance.md)执行。


### 2026-09-16：原生云身份

2026-09-16 I07m3am：原生云身份获取与刷新完成；50 项针对性验证通过。API rc.67，151 操作/113 路径/313 Schema；83 项目录接入不变。真实账号与托管环境验收交由用户执行，最终完整回归和发布包检查继续。

新增 CloudIdentityOptions，收紧 OCI 相对配置路径；新旧行为及迁移见[兼容性记录](../../reference/api/breaking-changes.md)。


### 2026-09-16：发布契约核对

修复模块化 OpenAPI 中 AzureOpenAIOptions/ShroudOptions 指向已拆分旧文件的引用；新增持续测试保证 YAML 可展开且与 JSON 一致。补齐 API 模型参考中的新选项与十八种协议，目录修订升至 2026-09-16.15，云认证限制说明与实际代码对齐。API rc.67 的 JSON 语义、路径及字段未改变，无新的请求迁移。


### 2026-09-16：候选版与人工验收交接

2026-09-16 RLS03/RLS04：准备 0.1.0rc1 候选版；Windows 全新环境安装 123 个发行包且依赖检查通过，69 个 SDK 环境依赖检查通过。留存 0.1.0.dev0 wheel 创建真实工作区/会话/Store 记忆后升级，完成 HTTP、重启及 backup/validate/restore/activate 演练。源码包可独立重建 wheel，核对 630 项源码/数据/原生资产和 70 份 SDK 锁。新增 UA01–UA13 手册、83 项真实 Provider 矩阵及第三方来源记录。完整固定清单回归仍在执行；用户实机/账号验收未标通过。

API 仍为 rc.67，151 操作/113 路径/313 Schema；包版本由 0.1.0.dev0 改为 0.1.0rc1，无新增数据库迁移。实际平台/账号状态见[验收手册](../../verification/core-service/user-acceptance.md)，完整材料见[发布入口](../releases/core-service/README.md)。


### 2026-09-16：RLS02 最终本地验证

2026-09-16 RLS02–RLS04 收尾：固定清单 3,442 项全部执行，合并结果 3,434 通过、8 项环境跳过；另新增 OpenAPI YAML/JSON 契约测试 1 项通过，共 3,435 个不同场景通过。无未执行项、无重复计数的基线场景、无未解决失败。组合执行的一项 5 秒等待超时已单独复核通过；首次失败和复核都保留，不写成一次零失败运行。

没有新增 API 行为；设计 rc.67、包 0.1.0rc1、目录 2026-09-16.15。源码/契约/目录和验收记录已完成，真实设备/账号结果仍待维护者填写。[发布候选与材料](../releases/core-service/README.md)。关键提交：原生云身份 9419c4d，候选版/文档修复 6fc8a91；最后的收尾提交见 release-manifest.json。


### 2026-09-16 CE01：模型输入分项

增加 context_token_estimate 的系统/对话分项、工具名和参数存在标志，保持原估算和 Provider 用量边界。15 项受影响测试通过，路径及 Schema 不变。CE02–CE06 继续，旧 rc1 归档不覆盖。


### 2026-09-16 CE02：七角色开发规范

内置角色从简短职责扩展为版本化执行标准；不新增工具权限、不改已有 Run 的冻结提示。26 项相关测试通过，公共 API 结构不变。真实能力提升仍需 CE05 的模型评测。


### 2026-09-16 CE03：项目与环境事实

新 Run 版本 34 注入权限校验、有来源和预算的项目简报，13 个不同场景通过。Context 通过原有 diagnostics 开放对象增加 project_brief/project_brief_omitted；无新路径/Schema。旧运行保持原行为；容器环境不会使用宿主 OS/路径作为执行事实。


### 2026-09-16 CE04：五个内置开发 Skill

五项开发 Skill 随包分发，沿用现有只读、启禁、分层覆盖和冻结/渐进加载语义；内置身份跨安装目录稳定，兼容包安装硬链接。27 项相关测试通过。GET skills 的新安装目录现在包含五项 builtin，API 结构不变，客户端不应假设空目录或按列表首项定位用户资源。

### 2026-09-16 CE05：可重现编码评测

增加 `python -m zeekagent.evaluation` 的 list/run/compare 命令，六个独立任务、权限阻塞/超时清理、原目录保护和未知用量保留。18 项本地测试通过；真实模型效果由用户执行。只消费已有 HTTP API，没有新增或破坏 API；提交以本节同批 Git 记录为准。

### 2026-09-16 CE06：rc2 集成验证与评测边界

补齐评测报告有效性、副本完整性和特殊文件拒绝，新增 5 项回归通过。固定全量清单最终 3,470 通过、8 环境跳过；14 项初始失败定向复验通过。三平台类型检查、lint、真实安装、五项 Skill 资源/硬链接及源码包重建完成，详见[rc2 记录](../releases/core-service/rc2.md)。HTTP API 仍为 rc.67 / 151 操作 / 113 路径 / 313 Schema，没有新增请求迁移；运行版本与目录行为变化仍以兼容性文档为准。用户自行执行 UA14，未宣称真实模型效果已提升。提交标题：`release(core): validate coding context enhancement candidate`，完整提交身份见产物 manifest。


### 2026-09-18 ST：首条消息创建会话与标题生成

POST sessions 要求首条 input；复用 LangChain 原生结构化调用生成标题，原子保存 Session、Message、Turn、Run 和副本准备任务。201 返回 session/run/title_usage，旧空会话正文及自填 title 返回 422。首条图片可引用无会话绑定的上传产物。标题与主任务用量分开，失败不留下会话，成功幂等重放不重复调用。API rc.68，151 操作/113 路径/314 Schema。Provider 目录未变。评测工具已迁移；验证见[实施记录](implementation.md)，客户端迁移见[破坏性变更](../../reference/api/breaking-changes.md#rc67--rc68首条消息创建会话)。

ST 初步验证：19 个新增场景分批通过，34 项关联回归通过（有重叠），静态规范与类型检查通过。完整回归续跑中；实现提交标题 `feat(core)!: create titled sessions from first messages`，最终验证另行追加。


### 2026-09-19 ST04：首条消息接口验收完成

实现提交 `252bf8b`。固定清单 3,502 项全部得到结果，3,494 通过、8 环境跳过、0 失败；19 个新接口场景已包含其中。8 项分别为 4 个真实容器场景和 4 个 Windows 符号链接权限场景，交由用户按环境补验。API rc.68、151 操作/113 路径/314 Schema；本轮能力没有进一步扩展，完成的是整个首条消息契约及关联运行逻辑的验证。静态类型、lint、两份 OpenAPI 与文档检查通过。[完整过程](implementation.md)。本项 CoreService 工作已完成，旧客户端调用须迁移；没有将测试替身结果当作真实标题质量，也没有替换旧 rc2 安装包。


### 2026-09-19 STA：首轮优先、持久异步标题

修复同步标题阻塞首轮的问题：立即原子接受会话/消息/Run/标题 Job，临时标题先展示，等首轮结束或让出人工处理后生成正式标题。超时/无效标题仅失败 Job，首轮回复保留；重启恢复、显式 Job 重试和用户改名保护均已接入。SessionStarted 新增可选 title_job_id，title_usage 初始为 unavailable，最终用量读取 Job.result.usage。复用 job.status/configuration.changed，无新增 SSE 名称。API rc.69，152 操作/114 路径/315 Schema；JobKind/JobResult 新增 session_title，详见[迁移说明](../../reference/api/breaking-changes.md#rc68--rc69首轮优先与异步标题)。原服务已停止，正常首轮丢消息未复现，工作区就绪及 SSE 晚订阅已补测。验证与提交见实施记录后续条目。

另新增 GET sessions/{session_id}/title-job，丢失创建响应后仍可找回标题任务及失败诊断；历史无标题任务会话返回 404。

STA 验证完成：114 项不同场景通过（标题/创建 25、Job/Provider/评测/契约 52、SSE/Run/副本 37），未跑全量；类型检查、lint 和 OpenAPI 校验通过。任务清单 STA01–STA03 完成，提交标题 `fix(core): prioritize first replies and generate session titles asynchronously`。正常首轮丢失未复现，确认并修复的是同步标题阻塞首轮；未宣称恢复了已停止服务的具体故障现场。


### 2026-09-19 · RLC：工作区和会话生命周期（rc.70）

新增工作区归档/恢复与删除、会话物理清理 Job；工作区删除按用户选择级联逻辑删除会话，原目录保留。独立会话清理保留共享历史版本、附件和快照，清理失败可恢复。新增两个 DELETE，现为 154 操作/114 路径/316 Schema；内置 Provider 仍为 83 项，本次未修改 Provider 能力。

Workspace/Session 增加生命周期字段，Job.kind 增加 session_delete；列表支持 deleted 维护过滤，工作区另支持 archived。删除会使旧分页快照失效并使相关旧创建幂等响应返回 410；普通访问隐藏已删除资源。数据库升级 0034，严格客户端与回滚要求见[兼容性记录](../../reference/api/breaking-changes.md)，实现边界见[生命周期说明](features/resource-lifecycle.md)。本记录与实现同批提交，实际验证结果见[实施记录](implementation.md)。

### 2026-09-19：Build 内部规划模式纠正

Build 的内部规划节点保留本轮冻结模式，不再错误要求用户切换 Build；规划阶段工具范围仍只读及 `.plan/` 写入，真正 Plan 模式的权限和结束边界不变。当前 Build 指令明确覆盖历史助手消息中的旧 Plan 描述。计划文件仍写入会话托管副本，可通过公开 Operation 回执中的文件 Artifact 查阅；不自动回写原项目。HTTP/SSE/rc.70 契约未改。22 项定向回归、受影响文件的 lint 与格式检查通过；未运行全量，提交待本批次统一处理。

### 2026-09-19：意图输出预算修正（rc.71）

未显式配置的意图调用输出上限由 512 修正为 4096，避免 Provider 的推理内容先耗尽过低默认额度；仍受用户/项目显式预算及模型自身上限约束。历史 Run 保留接受时的冻结值，恢复不自动提高预算，新一轮才重新读取当前配置。HTTP/SSE 字段和权限边界不变，仍为 154 操作、114 路径、316 Schema；机器规范和客户端生成契约须同步新默认及摘要。根因、兼容性和实际验证结果分别见[意图流程](features/conversation-pipeline.md)、[兼容性记录](../../reference/api/breaking-changes.md)和[实施记录](implementation.md)。

Run、图 Attempt 与意图阶段可返回明确的结构化输出错误分类；识别格式无效、多结果、截断和意图预算耗尽，并保持原始异常及敏感响应不进入错误消息。37项不同定向检查通过；完整框架输出和真实账号结果仍按对应证据读取，不将本地替身验证当作真实模型质量保证。

### 2026-09-19：取消意图阶段默认独立限额（rc.72）

默认继承模型输出配置；显式意图额度可设正整数或 null，不再写死 4096。已确认计划按 needs_plan=false 直接进入执行，复杂度不再覆盖该决定。参见[限制依据](features/limits-and-budgets.md)及[兼容记录](../../reference/api/breaking-changes.md)。

### 2026-09-19：Shell能力与消息封存

模型侧Shell工具声明与冻结/实时权限及委派范围一致，公开Context包含可读阻塞原因。消息消费与收尾封存串行化，避免报告完成后又因迟到增量使Run失败。API维持rc.72，权限未放宽。见[Shell与封存排查](workspace-tool-evolution.md)。


## 2026-10-13：消息固定能力移除

删除消息固定读写接口、持久化选择和压缩／工具投影特殊分支。数据库格式 current-3，OpenAPI rc.81；无升级兼容，开发数据库经用户同意重置。历史、摘要来源、分叉、回放和任务文件归属仍然保留。Studio 执行详情面板同时移除，未知执行结果恢复操作按需在主会话中出现。已验证受影响的上下文、压缩、分叉、回放和导入导出链路。
