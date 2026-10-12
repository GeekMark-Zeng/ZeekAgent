# V1 需求验收台账

[返回索引](../README.md) · [原始需求与决策](../requirements/requirements-coverage.md) · [任务清单](task-list.md) · [实施记录](progress.md)

更新日期：2026-09-16。本表保留原清单全部 122 个稳定 ID，建立当前实现、既有测试入口和剩余证据之间的对应关系，不修改蓝图范围。

当前发布收尾已核对：122 个稳定 ID 顺序与需求清单一致，77 个代表测试文件全部纳入固定全量清单，83 项 Provider 接入/70 个 SDK 及云身份代码已完成，设计 API rc.67 的 313 个 Schema 均有字段章节。完整固定清单已执行并完成失败定向复核，结果见[本轮发布回归](release-regression.md)；真实账号、平台、钥匙环、容器等按[UA01–UA13](user-acceptance.md)移交验收，不能把本地替身测试写成真实服务通过。

“已有证据”表示仓库中已有实现及对应阶段记录，**不表示本批重新运行该行所有测试，更不等于功能整体终验通过**。I26g1–g4c 分别补充 Gist/Git 核对、权限 API/动态工具、MCP 产物核对/提问恢复、接受变更/进程结果以及副本/外部文件工具证据与命令快照验证；实际测试范围和结果写入实施记录。各行测试是代表入口，其余场景沿实施文档追踪。

V2 保留规划；UI 边界不在 CoreService 实现；V1 的 Extension 只要求注册边界。code、PTY、硬预算等混合需求的已确认 V2 部分仍保留，不通过本表扩大 V1。

I26g4d 补充 R03-01、R04-06、R05-05、R09-06、R11-01、A19-03 的配置与权限恢复联合证据，见[配置恢复验收](configuration-continuation.md)和[原生组合测试](../../tests/runtime/test_configuration_continuation.py)。隔离 MCP 冻结上限由[容器权限测试](../../tests/api/test_mcp_container_permissions.py)补证。该批已完成所列本机组合，不代替各行仍列明的真实服务和跨平台验收。

I25i/I26g5 补充[本地合并基线与写入队列](release-regression.md)：2,527 通过、8 环境跳过，另有 99 项事务/业务定向验证。此记录覆盖现有测试基线，不把 122 行的剩余核验统一改成通过；全目录 SDK、真实服务和跨平台证据继续保留。

I07m3m 补充 Writer/Yutori 原生进程及 Writer 模型列表证据，见[本批接入](writer-yutori-sdk.md)。其余 27 项仍保留待适配；未改动稳定需求 ID。

I07m3n 补充 [Hugging Face 远端推理](huggingface-sdk.md)的原生进程与 HTTP 证据；真实账号/平台仍保留待验收。

I07m3o 补充 [LiteLLM 原生接入](litellm-sdk.md)的固定端点/模型、原始用量与原生 Agent 证据。

## 发布前仍需取得的证据

- **本机实现与组合**：动态工具 Schema、工作流类型/拓扑、权限/撤销、保留/恢复/导出等已纳入本次全量；该范围没有已知未闭合代码项。大规模真实数据、模型效果与跨平台的实际表现仍由对应 UA 验收。
- **真实外部服务**：三种 Provider、可选集成包、embedding、OAuth/MCP、Git 托管远端、GitHub Gist、Tavily/Brave；本地响应模拟不能替代在线账号联调。83 项接入的原生 SDK、特殊工厂和云身份代码均已完成；逐条真实结果记录在 Provider 验收矩阵。
- **真实运行环境**：Docker Linux 容器及出网；Windows x64、macOS x64/arm64、Linux x64 的安装、钥匙环、路径/进程和 ripgrep。已有 Windows 开发/安装记录仍有效，其余不标通过。
- **最终交付**：0.1.0rc1 已完成本机干净安装、旧 wheel 升级与恢复，运维/人工步骤及来源材料已交付；最终发布等待适用的用户验收和许可确认。

## 逐项对应

| ID | 能力（原范围） | 范围 / 当前证据 | 实现与阶段说明 | 代表测试入口 | 剩余核验 |
|---|---|---|---|---|---|
| R01-01 | Python + LangGraph/LangChain 引擎作为 FastAPI 本地后台服务；不包含用户界面；可替换 TUI、桌面、Web、IDE 客户端 | V1 已有证据 | [dependency-validation](dependency-validation.md) · [代码](../../src/zeekagent/api/app.py) | [test_service](../../tests/api/test_service.py) | 平台安装与真实运行 |
| R01-02 | 对话隐式图、工作流显式图共享引擎；Agent、工具、Skill、模型、权限由配置驱动 | V1 已有证据 | [conversation-pipeline](conversation-pipeline.md) · [代码](../../src/zeekagent/runtime/main_graph.py) | [test_driver](../../tests/runtime/test_driver.py) | 全需求组合终验 |
| R01-03 | REST 支持消息、审批、Agent 切换、会话 CRUD/分叉/恢复/导出、配置 CRUD、工作流编辑和调试 | V1 已有证据 | [api-contract-audit](api-contract-audit.md) · [代码](../../src/zeekagent/api/app.py) | [test_api_inventory](../../tests/compatibility/test_api_inventory.py) | 复杂联合字段与动态输入 |
| R01-04 | SSE 推送正文、reasoning、工具参数增量、工具执行输入/输出/错误、子 Agent、阶段、审批、token、MCP 状态 | V1 已有证据 | [sse-recovery](sse-recovery.md) · [代码](../../src/zeekagent/runtime/event_projection.py) | [test_snapshot_continuation](../../tests/runtime/test_snapshot_continuation.py) | 更广泛中断时序 |
| R01-05 | SSE 自动重连及 Last-Event-ID；客户端反向操作通过 HTTP | V1 已有证据 | [sse-recovery](sse-recovery.md) · [代码](../../src/zeekagent/runtime/event_projection.py) | [test_snapshot_continuation](../../tests/runtime/test_snapshot_continuation.py) | 更广泛中断时序 |
| R02-01 | 非 LLM 上下文准备：读取 .zeek 配置、项目目录摘要、记忆 Top-K、活跃 Skill 索引、OS/Shell/Git 分支/最近变更、子 Agent 列表 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/context.py) | [test_context_provenance](../../tests/runtime/test_context_provenance.py) | 大项目与跨协议组合 |
| R02-02 | 轻量 LLM 输出 intent、complexity、estimated_files、needs_plan、needs_verification、suggested_sub_agents | V1 已有证据 | [conversation-pipeline](conversation-pipeline.md) · [代码](../../src/zeekagent/runtime/main_graph.py) | [test_intent_pipeline](../../tests/runtime/test_intent_pipeline.py) | 在线模型效果 |
| R02-03 | question/research 快答，simple 修改/debug 直接执行，moderate/complex 修改及 plan 先规划；研究可调用 researcher，规划可调用 architect/researcher | V1 已有证据 | [conversation-pipeline](conversation-pipeline.md) · [代码](../../src/zeekagent/runtime/main_graph.py) | [test_intent_pipeline](../../tests/runtime/test_intent_pipeline.py) | 在线模型效果 |
| R02-04 | 主 Agent 完整读取、搜索、修改、Shell、委托及 Skill 使用循环；并行派发子 Agent 后整合结果 | V1 已有证据 | [subagents](subagents.md) · [代码](../../src/zeekagent/runtime/delegation.py) | [test_delegation](../../tests/runtime/test_delegation.py) | 复杂并行及长期任务 |
| R02-05 | needs_verification 为真或发生文件变更时验证；tester 写/跑测试、reviewer 代码与安全审查、Shell lint 并行；结果汇总 | V1 已有证据 | [verification](verification.md) · [代码](../../src/zeekagent/runtime/verification_stage.py) | [test_verification_pipeline](../../tests/runtime/test_verification_pipeline.py) | 真实项目检查工具 |
| R02-06 | 最多自动修复 3 次；每次重新执行再验证；修复限于此前修改文件；第 4 次验证失败暂停等用户决策 | V1 已有证据 | [verification](verification.md) · [代码](../../src/zeekagent/runtime/verification_stage.py) | [test_verification_pipeline](../../tests/runtime/test_verification_pipeline.py) | 真实项目检查工具 |
| R02-07 | 任务摘要、关键决策、文件清单、增删行数、逐文件 diff、子 Agent 摘要、各阶段 token、建议后续操作 | V1 已有证据 | [changesets](changesets.md) · [代码](../../src/zeekagent/application/changesets.py) | [test_changesets](../../tests/api/test_changesets.py) | 平台与外部编辑竞争 |
| R02-08 | 阶段进度：已完成、当前、跳过、失败 | V1 已有证据 | [conversation-pipeline](conversation-pipeline.md) · [代码](../../src/zeekagent/runtime/main_graph.py) | [test_intent_pipeline](../../tests/runtime/test_intent_pipeline.py) | 在线模型效果 |
| R02-09 | 消息预处理解析多个 @agent；指定者必须调用，可额外自主委托；不存在时报错并列可用 Agent；模糊补全名称和描述 | V1 已有证据 | [subagents](subagents.md) · [代码](../../src/zeekagent/runtime/forced_delegation.py) | [test_forced_delegation](../../tests/runtime/test_forced_delegation.py) | 用户目标组合 |
| R02-10 | 流式输出、查看文件改动、一键接受/拒绝变更 | V1 已有证据 | [changesets](changesets.md) · [代码](../../src/zeekagent/application/changesets.py) | [test_changesets](../../tests/api/test_changesets.py) · [接受变更核对](../../tests/api/test_apply_receipts.py) | 平台与外部编辑竞争 |
| R02-11 | 执行阶段用户实时干预，新指令可打断当前执行 | V1 已有证据 | [run-continuations](run-continuations.md) · [代码](../../src/zeekagent/application/runs.py) | [test_run_execution](../../tests/api/test_run_execution.py) | 异常恢复组合 |
| R02-12 | 工作流拖拽图与声明式 YAML 双向转换；用户可自由编排节点和边 | V1 已有证据 | [workflow-runtime](workflow-runtime.md) · [代码](../../src/zeekagent/application/workflows.py) | [test_workflow_structure](../../tests/api/test_workflow_structure.py) | 复杂类型/拓扑与真实依赖 |
| R02-13 | 工作流六类节点：LLM Agent、Python/JS 代码、State 条件、人工审批、单个 MCP 工具、嵌套子图 | V1 已有证据 | [workflow-runtime](workflow-runtime.md) · [代码](../../src/zeekagent/application/workflows.py) | [test_workflow_structure](../../tests/api/test_workflow_structure.py) | 复杂类型/拓扑与真实依赖 |
| R02-14 | 单步执行、断点、State 检查器 | V1 已有证据 | [workflow-runtime](workflow-runtime.md) · [代码](../../src/zeekagent/application/workflow_debug.py) | [test_workflow_debug](../../tests/api/test_workflow_debug.py) | 嵌套故障时序 |
| R02-15 | 对话通过 run_workflow 执行预定义工作流并接收结果 | V1 已有证据 | [workflow-tools](workflow-tools.md) · [代码](../../src/zeekagent/runtime/workflow_driver.py) | [test_workflow_tool_lifecycle](../../tests/api/test_workflow_tool_lifecycle.py) | 真实 Agent/MCP 联动 |
| R02-16 | 对话提升为工作流：AI 识别历史步骤、生成图，用户确认调整后保存 | V1 已有证据 | [workflow-conversion](workflow-conversion.md) · [代码](../../src/zeekagent/application/workflow_conversion.py) | [test_workflow_drafting](../../tests/api/test_workflow_drafting.py) | 在线模型草案质量 |
| R03-01 | V1 Build 完整工具/MCP/全部子 Agent；Plan 工作区只读、计划目录写例外、无 MCP、仅只读子 Agent | V1 已有证据 | [agents](agents.md) · [代码](../../src/zeekagent/application/agents.py) | [test_agents](../../tests/api/test_agents.py) | 覆盖与实时撤销联合场景 |
| R03-02 | 消息级主 Agent 切换；同会话 Plan→Build，计划文件及上下文自然延续；用户自定义主 Agent | V1 已有证据 | [agents](agents.md) · [代码](../../src/zeekagent/application/agents.py) | [test_agents](../../tests/api/test_agents.py) | 覆盖与实时撤销联合场景 |
| R03-03 | 内置 code-reviewer、architect、tester、researcher、devops，职责和工具依角色区分 | V1 已有证据 | [agents](agents.md) · [代码](../../src/zeekagent/application/agents.py) | [test_agents](../../tests/api/test_agents.py) | 覆盖与实时撤销联合场景 |
| R03-04 | delegate_task；子 Agent 独立上下文，只接收任务及必要上下文，返回摘要；并发默认 5 可配置；V1 一层委托 | V1 已有证据 | [subagents](subagents.md) · [代码](../../src/zeekagent/runtime/delegation.py) | [test_delegation](../../tests/runtime/test_delegation.py) | 复杂并行及长期任务 |
| R03-05 | 子 Agent 默认跟随主模型，允许单独配置 | V1 已有证据 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/integrations/models.py) | [test_models](../../tests/integrations/test_models.py) | 在线三协议和可选 Provider 包 |
| R03-06 | 内置 Python 注册；用户 YAML 定义主/子 Agent；可全新定义或 extends:builtin 补丁；tools 完全替换；项目>用户>内置 | V1 已有证据 | [agents](agents.md) · [代码](../../src/zeekagent/application/agents.py) | [test_agents](../../tests/api/test_agents.py) | 覆盖与实时撤销联合场景 |
| R03-07 | 读取用户 ~/.zeek/AGENTS.md 和项目根 AGENTS.md；项目追加在用户之后；兼容 ~/.agents/AGENTS.md、.agent/AGENTS.md | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/instruction_context.py) | [test_instructions](../../tests/runtime/test_instructions.py) | 实际目录作用域组合 |
| R03-08 | AGENTS、System Prompt、Skill、记忆共同构成上下文并支持规则覆盖 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/instruction_context.py) | [test_instructions](../../tests/runtime/test_instructions.py) | 实际目录作用域组合 |
| R04-01 | 使用 LangChain BaseChatModel；支持生态 Provider 与自定义 OpenAI Chat、OpenAI Responses、Anthropic Messages 三协议 | 83 项目录/13 项核心客户端及 70 个 SDK worker 已实现；真实环境见 UA04/05/11/12 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/integrations/models.py) | [test_models](../../tests/integrations/test_models.py) · [窗口配置](../../tests/api/test_model_context_window.py) · [内置目录](../../tests/api/test_provider_integrations.py)  · [Azure 部署](azure-openai.md) · [ModelScope](modelscope-sdk.md) · [Shroud](shroud-provider.md) · [Interfaze](interfaze-sdk.md) · [Cohere](cohere-sdk.md) | 代码与原生依赖已完成；其他平台/在线账号按 UA04/05/11/12 验收 |
| R04-02 | Provider 名称、协议、Base URL、密钥/环境引用、模型列表、上下文/Vision/Tool Calling/Structured Output 能力 | V1 已有证据 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/application/providers.py) | [test_providers](../../tests/api/test_providers.py) · [思考强度](../../tests/api/test_model_reasoning_settings.py) · [声明覆盖](../../tests/integrations/test_reasoning_effort.py) | 真实 Provider 探测及凭据 |
| R04-03 | 自动探测 /v1/models，失败可手动输入；按协议最小请求测试连接并报告明确错误 | V1 已有证据 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/application/model_discovery.py) | [test_model_discovery](../../tests/api/test_model_discovery.py) | 真实 /models 分页及异常 |
| R04-04 | 可选 OpenAI compatible embedding endpoint，为长期记忆提供语义检索；不配置时功能仍可用 | V1 已有证据 | [semantic-memory](semantic-memory.md) · [代码](../../src/zeekagent/application/semantic_memory.py) | [test_semantic_memories](../../tests/api/test_semantic_memories.py) | 在线 embedding 与索引规模 |
| R04-05 | 用户级共享 Provider、项目覆盖、不同项目密钥、本地加密、环境变量引用 | V1 已有证据 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/application/credentials.py) | [test_credentials](../../tests/persistence/test_credentials.py) | 各操作系统真实钥匙环 |
| R04-06 | 会话中随时切换模型；上下文转换目标格式；不兼容内容丢弃并提示 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/context.py) | [test_context_model_switch](../../tests/runtime/test_context_model_switch.py) | 真实多 Provider 组合 |
| R05-01 | 工作区隐式项目；多个会话共享项目配置；选择目录后使用；会话列表布局属 UI | V1 已有证据 | [workspace-transfer](workspace-transfer.md) · [代码](../../src/zeekagent/application/resources.py) | [test_working_copies](../../tests/api/test_working_copies.py) | 跨平台目录与路径差异 |
| R05-02 | 无工作目录模式：纯聊天，无文件操作 | V1 已有证据 | [context-controls](context-controls.md) · [代码](../../src/zeekagent/application/history.py) | [test_conversations](../../tests/api/test_conversations.py) | 大规模历史与原始版本 |
| R05-03 | 会话树；从任意消息分叉，继承分叉点前全部历史、文件变更记录并自动 apply | V1 已有证据 | [forks](forks.md) · [代码](../../src/zeekagent/application/forks.py) | [test_forks](../../tests/runtime/test_forks.py) | 跨平台副本及来源保留 |
| R05-04 | 分叉继承原会话会话级批准 | V1 已有证据 | [forks](forks.md) · [代码](../../src/zeekagent/application/fork_grants.py) | [test_fork_boundaries](../../tests/api/test_fork_boundaries.py) | 继承链撤销联合场景 |
| R05-05 | 全量历史持久化；恢复时重建压缩上下文；支持任意 checkpoint 恢复 | V1 已有证据 | [replays](replays.md) · [代码](../../src/zeekagent/application/replays.py) | [test_replays](../../tests/runtime/test_replays.py) | 保留/分叉/未知效果组合 |
| R05-06 | HTML、Markdown、JSON 会话导出；GitHub Gist 分享 | V1 已有证据；本批补核对 | [exports](exports.md) · [代码](../../src/zeekagent/application/exports.py) | [test_exports](../../tests/api/test_exports.py) | 真实 GitHub 发布；核对见本批 |
| R06-01 | A 层原始全量消息供查询/树/分叉/全文搜索；B 层偏好/结构/决策/约束；C 图谱 V2；A 与 checkpoint 有意分工 | V1 已有证据 | [context-controls](context-controls.md) · [代码](../../src/zeekagent/application/history.py) | [test_conversations](../../tests/api/test_conversations.py) | 大规模历史与原始版本 |
| R06-02 | B 层采用 LangGraph Store；用户/项目 namespace；JSON 记忆、category、confidence、来源会话、时间；旧知识过期保留 | V1 已有证据 | [memories](memories.md) · [代码](../../src/zeekagent/application/memories.py) | [test_memories](../../tests/api/test_memories.py) | Store/索引与其他模块组合 |
| R06-03 | 用户明确“记住”时通过工具在会话内即时写入 Store | V1 已有原生对话执行证据 | [即时记忆](memory-tools.md) · [代码](../../src/zeekagent/runtime/memory_tools.py) | [test_memory_tools](../../tests/runtime/test_memory_tools.py) | 真实模型意图/工具选择效果及全服务联合验收 |
| R06-04 | 配置 embedding 时按向量相似度检索；无 embedding 时关键词/元数据过滤；Top-K 注入并展示检索模式 | V1 已有证据 | [context-memory](context-memory.md) · [代码](../../src/zeekagent/runtime/memory_context.py) | [test_memory_retrieval](../../tests/api/test_memory_retrieval.py) | 真实语义与关键词效果 |
| R06-05 | 自动记忆提取默认关闭；启用时可指定模型，默认主模型；推荐便宜模型并提供成本对比 | V1 已有证据 | [memory-extraction](memory-extraction.md) · [代码](../../src/zeekagent/application/memory_extraction.py) | [test_memory_extraction](../../tests/api/test_memory_extraction.py) | 在线提取质量与失败通知 |
| R06-06 | 会话结束异步基于摘要提取；关闭应用时排队下次启动；静默写入；失败重试，第 3 次连续失败通知 | V1 已有证据 | [memory-extraction](memory-extraction.md) · [代码](../../src/zeekagent/application/memory_extraction.py) | [test_memory_extraction](../../tests/api/test_memory_extraction.py) | 在线提取质量与失败通知 |
| R06-07 | 提取偏好/结构/决策/约束，附时间和置信度；用户查看、编辑、删除、标记永不遗忘 | V1 已有证据 | [memories](memories.md) · [代码](../../src/zeekagent/application/memories.py) | [test_memories](../../tests/api/test_memories.py) | Store/索引与其他模块组合 |
| R07-01 | 以 SummarizationMiddleware 为基础；85% 窗口触发；近 20 轮原文、20–50 轮摘要、50+ 轮结构化事实 | V1 已有证据 | [context-compression](context-compression.md) · [代码](../../src/zeekagent/runtime/context_compression_middleware.py) | [test_automatic_compression](../../tests/runtime/test_automatic_compression.py) | 在线摘要质量与大历史 |
| R07-02 | 用户手动触发压缩并预览结果 | V1 已有证据 | [context-compression](context-compression.md) · [代码](../../src/zeekagent/application/manual_compression.py) | [test_manual_compression](../../tests/api/test_manual_compression.py) | 手动/运行中压缩与大历史 |
| R07-03 | 工具结果保留前 2000 字符与智能截断标记；重要消息可 pin | V1 已有证据 | [context-controls](context-controls.md) · [代码](../../src/zeekagent/application/context_pins.py) | [test_context_pins](../../tests/runtime/test_context_pins.py) | 固定/预览/超限组合 |
| R07-04 | 使用框架消息删除能力；压缩后工具调用/结果配对及 provider 消息合法性 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/context.py) | [test_context_model_switch](../../tests/runtime/test_context_model_switch.py) | 真实多 Provider 组合 |
| R07-05 | token 消耗、上下文窗口使用率、各分区占比；上下文依赖图；注入记忆及检索模式 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/application/contexts.py) | [test_context_provenance](../../tests/runtime/test_context_provenance.py) · [窗口预留与读回](../../tests/runtime/test_context_window.py) | 公开来源终验与真实 token 边界 |
| R07-06 | 主/子 Agent 上下文切换；子 Agent 名称、耗时、用量、reasoning、工具调用完整详情；主上下文只纳入摘要 | V1 已有证据 | [subagents](subagents.md) · [代码](../../src/zeekagent/runtime/delegation.py) | [test_delegation](../../tests/runtime/test_delegation.py) | 复杂并行及长期任务 |
| R08-01 | 遵循 Agent Skills；Skill 目录与 SKILL.md；scripts/references/assets；YAML frontmatter 与 Markdown body | V1 已有证据 | [skills](skills.md) · [代码](../../src/zeekagent/application/skills.py) | [test_skills](../../tests/api/test_skills.py) | 真实生态 Skill 兼容性 |
| R08-02 | name 1–64、kebab-case、匹配目录、禁首尾/连续连字符；description 1–1024；license、compatibility 1–500、metadata、allowed-tools；可选 when_to_use | V1 已有证据 | [skills](skills.md) · [代码](../../src/zeekagent/application/skills.py) | [test_skills](../../tests/api/test_skills.py) | 真实生态 Skill 兼容性 |
| R08-03 | 元数据启动发现/注入；依据 description 按需加载正文；资源进一步按需读；原文要求无需 use_skill 工具自动触发 | V1 已有证据 | [skills](skills.md) · [代码](../../src/zeekagent/runtime/skill_context.py) | [test_skills](../../tests/runtime/test_skills.py) | 复杂作用域与权限交集 |
| R08-04 | 内置、~/.agents/skills、~/.zeek/skills、.zeek/skills、.agent/skills、Plugin 发现；高优先级覆盖；可查询覆盖关系 | V1 已有证据 | [skills](skills.md) · [代码](../../src/zeekagent/application/skills.py) | [test_skills](../../tests/api/test_skills.py) | 真实生态 Skill 兼容性 |
| R08-05 | 浏览、启用/禁用；禁用后不注入元数据；创建标准目录；本地目录/Git 导入；自动验证 | V1 已有证据 | [plugins](plugins.md) · [代码](../../src/zeekagent/application/installations.py) | [test_installations](../../tests/api/test_installations.py) | 真实依赖环境和来源安装 |
| R09-01 | stdio、Streamable HTTP、兼容旧 HTTP+SSE；mcpServers 配置；command/args/env/cwd 或 url/headers/auth/description | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/application/mcp_connections.py) | [test_mcp_connections](../../tests/api/test_mcp_connections.py) | 真实外部 MCP 三传输 |
| R09-02 | 用户/项目 MCP 配置；环境 $VAR/${VAR} 引用；静态 Bearer/API key、OAuth、无认证 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/application/mcp_servers.py) | [test_mcp_servers](../../tests/api/test_mcp_servers.py) | 实际认证配置 |
| R09-03 | OAuth 2.1 授权码/PKCE、metadata 发现、授权 URL/token URL/scopes/client ID、浏览器授权及回调、access/refresh token 加密、自动刷新及重授权 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/application/authorizations.py) | [test_oauth_http](../../tests/integrations/test_oauth_http.py) | 真实 OAuth 提供方及钥匙环 |
| R09-04 | stdio 首次使用按需启动；远程会话复用；空闲关闭；每对话独立进程/Session；Mcp-Session-Id 管理 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/application/mcp_connections.py) | [test_mcp_connections](../../tests/api/test_mcp_connections.py) | 真实外部 MCP 三传输 |
| R09-05 | 进程存活/ping 健康检查；状态变化；tools/list 动态发现；逐工具开关；不可用时报告；断连移除工具 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/application/mcp_connections.py) | [test_mcp_catalog_notifications](../../tests/api/test_mcp_catalog_notifications.py) | 外部通知/工具漂移 |
| R09-06 | 首次连接显示工具声明并由用户确认；远程 HTTPS、localhost 例外；token 不云同步；V1 仅主 Agent 可用 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/runtime/mcp_tools.py) | [test_mcp_tools](../../tests/runtime/test_mcp_tools.py) · [动态权限](../../tests/runtime/test_mcp_permission_boundaries.py) | 真实容器与远端声明 |
| R09-07 | 使用 langchain-mcp-adapters 和 MultiServerMCPClient；轻量配置映射；工具与 create_agent/ToolNode 集成 | V1 已有证据 | [mcp-connections](mcp-connections.md) · [代码](../../src/zeekagent/runtime/mcp_tools.py) | [test_mcp_tools](../../tests/runtime/test_mcp_tools.py) | 真实容器与远端声明 |
| R10-01 | Plugin = MCP 配置 + Skill 集合 + 工作流模板；不修改应用机制/UI；V1 Git 与本地文件包导入 | V1 已有证据 | [plugins](plugins.md) · [代码](../../src/zeekagent/application/plugins.py) | [test_installations](../../tests/api/test_installations.py) | 多 Plugin 实际依赖 |
| R10-02 | requirements 声明 Python 版本/依赖包；首次加载检测，用户确认后安装 | V1 已有证据 | [plugins](plugins.md) · [代码](../../src/zeekagent/application/installations.py) | [test_installations](../../tests/api/test_installations.py) | 真实依赖环境和来源安装 |
| R10-03 | plugin-name/skill-name 命名空间；未显式 namespace 默认当前激活 Plugin | V1 已有证据 | [plugins](plugins.md) · [代码](../../src/zeekagent/application/plugins.py) | [test_installations](../../tests/api/test_installations.py) | 多 Plugin 实际依赖 |
| R10-04 | V2 官方/社区 Plugin 市场、版本管理和自动更新 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R11-01 | 三层权限：workspace_readonly、workspace_full、full；前两层工作区外需确认；Plan 计划目录工具级写例外 | V1 已有证据 | [permissions](permissions.md) · [代码](../../src/zeekagent/security/permissions.py) | [test_permissions](../../tests/security/test_permissions.py) | 真实链接/容器及硬限制联合 |
| R11-02 | 高危：大范围删除、系统配置、系统安装、非白名单网络、强推 main/master、敏感目录读取、修改 .zeek 配置，任意权限均需确认 | V1 已有证据 | [approvals](approvals.md) · [代码](../../src/zeekagent/application/approvals.py) | [test_approvals](../../tests/api/test_approvals.py) | 高危/编辑/代次组合 |
| R11-03 | 会话/项目/用户批准 scope；命令+目标+参数指纹；相同自动放行，不同参数或目标重审 | V1 已有证据 | [approvals](approvals.md) · [代码](../../src/zeekagent/application/approvals.py) | [test_approvals](../../tests/api/test_approvals.py) | 高危/编辑/代次组合 |
| R11-04 | 用户查看及撤销批准 | V1 已有证据 | [approvals](approvals.md) · [代码](../../src/zeekagent/application/grants.py) | [test_approvals](../../tests/api/test_approvals.py) | 继承和撤销联合场景 |
| R11-05 | 工作流整体权限与节点单独权限，沿用对话分层 | V1 已有证据 | [workflow-runtime](workflow-runtime.md) · [代码](../../src/zeekagent/runtime/workflow_agents.py) | [test_workflow_agents](../../tests/runtime/test_workflow_agents.py) | 嵌套实际副作用 |
| R12-01 | read_file、write_file、edit_file 精确替换、list_directory | V1 已有证据 | [file-tools](file-tools.md) · [代码](../../src/zeekagent/runtime/file_tools.py) | [test_encoded_file_tools](../../tests/runtime/test_encoded_file_tools.py) · [外部文件核对](../../tests/api/test_external_file_receipts.py) | 实际文件系统和权限 |
| R12-02 | search_files glob、search_content ripgrep；遵循 gitignore；文件搜索可用 pathspec/fnmatch | V1 已有证据 | [content-search](content-search.md) · [代码](../../src/zeekagent/integrations/content_search.py) | [test_content_search](../../tests/integrations/test_content_search.py) | 实际多平台搜索 |
| R12-03 | 官方固定版本二进制，构建时下载；Windows x64、macOS x64/arm64、Linux x64、可选 Linux arm64；Linux musl；带许可/版本/来源记录 | V1 已有证据 | [vendor-ripgrep](vendor-ripgrep.md) · [代码](../../src/zeekagent/integrations/ripgrep.py) | [test_wheel_assets](../../tests/integrations/test_wheel_assets.py) | Linux/macOS 安装执行 |
| R12-04 | 单 wheel 全平台 vendoring；执行权限；vendor→系统 rg→Python 三层回退；未来独立库考虑平台 wheel | V1 已有证据 | [vendor-ripgrep](vendor-ripgrep.md) · [代码](../../src/zeekagent/integrations/ripgrep.py) | [test_wheel_assets](../../tests/integrations/test_wheel_assets.py) | Linux/macOS 安装执行 |
| R12-05 | run_shell 执行命令 | V1 已有证据 | [processes](processes.md) · [代码](../../src/zeekagent/application/processes.py) | [test_native_process](../../tests/integrations/test_native_process.py) · [进程核对](../../tests/api/test_process_receipts.py) · [原生续跑](../../tests/runtime/test_shell_receipt_recovery.py) | 实际多平台进程树与 Docker |
| R12-06 | git_status、git_diff、git_log、git_commit、git_push、git_pull | V1 已有证据；本批补核对 | [git-writes](git-writes.md) · [代码](../../src/zeekagent/application/git_operations.py) | [test_git_operations](../../tests/api/test_git_operations.py) | 真实托管远端/认证；本地仓库已验证 |
| R12-07 | web_search、web_fetch | V1 已有证据 | [web-tools](web-tools.md) · [代码](../../src/zeekagent/runtime/web_tools.py) | [test_web_tools](../../tests/runtime/test_web_tools.py) | 真实 Tavily/Brave 及网络目标 |
| R12-08 | 主 Agent delegate_task/run_workflow；主/子 use_skill；用户 MCP 动态工具 V1 仅主 Agent | V1 已有证据 | [workflow-tools](workflow-tools.md) · [代码](../../src/zeekagent/runtime/workflow_driver.py) | [test_workflow_tool_lifecycle](../../tests/api/test_workflow_tool_lifecycle.py) | 真实 Agent/MCP 联动 |
| R12-09 | 各主/子 Agent 精确工具矩阵；Plan 委托仅 researcher/code-reviewer/architect；tester 无 edit_file；MCP 子 Agent 禁用 | V1 已有证据 | [agents](agents.md) · [代码](../../src/zeekagent/application/agents.py) | [test_agents](../../tests/api/test_agents.py) | 覆盖与实时撤销联合场景 |
| R13-01 | /plan、/build、/model、/tree、/fork、/export、/clear、/help | V1 已有证据 | [commands](commands.md) · [代码](../../src/zeekagent/application/commands.py) | [test_commands](../../tests/api/test_commands.py) | 客户端对接与查询作用域 |
| R13-02 | /agents、/skills、/mcp、/permissions | V1 已有证据 | [commands](commands.md) · [代码](../../src/zeekagent/application/commands.py) | [test_commands](../../tests/api/test_commands.py) | 客户端对接与查询作用域 |
| R13-03 | / 自动补全，命令名称和描述；扩展自定义命令 | V1 已有证据 | [commands](commands.md) · [代码](../../src/zeekagent/application/commands.py) | [test_commands](../../tests/api/test_commands.py) | 客户端对接与查询作用域 |
| R14-01 | Extension 为 Python 开发者扩展，考虑 entry_points/pluggy；可注入工具、Agent 模式、命令、工作流节点；V1 预留接口 | V1 注册边界已有证据 | [extensions](extensions.md) · [代码](../../src/zeekagent/extensions.py) | [test_extensions](../../tests/application/test_extensions.py) | V1 只预留注册接口 |
| R14-02 | 前端通过插槽注入面板/视图；Plugin 是用户组合包，不等于 Python Extension | UI 边界 | [Extension 边界](extensions.md) | 不在 CoreService 实现 UI | 后续客户端定义插槽协议 |
| R15-01 | 项目 .zeek 下 config、mcp、zeek.db、Agent、Skill、计划、工作流；用户 ~/.zeek 下通用配置、Agent、Skill、MCP、credential、extension、history、cache | V1 已有证据 | [workspace-transfer](workspace-transfer.md) · [代码](../../src/zeekagent/application/resources.py) | [test_working_copies](../../tests/api/test_working_copies.py) | 跨平台目录与路径差异 |
| R15-02 | 内置 Agent 只读、计划文件、Skill 标准和兼容目录 | V1 已有证据 | [context-provenance](context-provenance.md) · [代码](../../src/zeekagent/runtime/instruction_context.py) | [test_instructions](../../tests/runtime/test_instructions.py) | 实际目录作用域组合 |
| R15-03 | projects、sessions 树及 mode、messages 全量 JSON/角色/Agent/token/time、approvals scope/指纹/有效期 | V1 已有证据 | [context-controls](context-controls.md) · [代码](../../src/zeekagent/application/history.py) | [test_conversations](../../tests/api/test_conversations.py) | 大规模历史与原始版本 |
| R15-04 | 消息全文搜索 FTS5 | V1 已有证据 | [context-controls](context-controls.md) · [代码](../../src/zeekagent/application/history.py) | [test_conversations](../../tests/api/test_conversations.py) | 大规模历史与原始版本 |
| R15-05 | LangGraph Saver 和 Store 管理各自表；应用不手写 B 记忆表；checkpoint 持久化 | V1 已有证据 | [dependency-validation](dependency-validation.md) · [代码](../../src/zeekagent/persistence/connections.py) | [test_upgrades](../../tests/persistence/test_database_lifecycle.py) | 平台迁移与备份规模 |
| R16-01 | 工具失败返回 Agent，由 Agent 决定重试/换方案/报告 | V1 已有证据 | [file-tools](file-tools.md) · [代码](../../src/zeekagent/runtime/file_tools.py) | [test_file_tools](../../tests/runtime/test_file_tools.py) | 实际外部失败与未知效果 |
| R16-02 | 模型指数退避重试 3 次（1/2/4 秒），再尝试用户配置 fallback，仍失败则暂停通知 | V1 已有证据 | [model-integration](model-integration.md) · [代码](../../src/zeekagent/runtime/model_fallback.py) | [test_model_fallback](../../tests/runtime/test_model_fallback.py) | 真实 Provider 重试/fallback |
| R16-03 | 工作流节点失败默认暂停；可配置跳过继续或终止 | V1 已有证据 | [workflow-runtime](workflow-runtime.md) · [代码](../../src/zeekagent/runtime/workflow_kernel.py) | [test_workflow_kernel](../../tests/runtime/test_workflow_kernel.py) | 跨模块故障与持久恢复 |
| R16-04 | 节点执行后自动 checkpoint；重启从最近 checkpoint 恢复；可配置保留最近 N 个 | V1 已有证据 | [execution-recovery](execution-recovery.md) · [代码](../../src/zeekagent/application/execution_recovery.py) | [test_worker_crash](../../tests/runtime/test_worker_crash.py) | 更广泛进程崩溃场景 |
| R17-01 | Build/Plan、@提及、工作流、5 子 Agent、自定义 Agent、多 Provider、会话树、记忆、压缩、上下文数据、结构化输出、事件、Skill、MCP、安全、命令、恢复和存储全部属于 V1 | V1 整体交付待验收 | [dependency-validation](dependency-validation.md) · [代码](../../src/zeekagent/api/app.py) | [test_service](../../tests/api/test_service.py) | 平台安装与真实运行 |
| R17-02 | 最终提供可运行的核心服务及后续客户端可调用的契约 | V1 整体交付待验收 | [dependency-validation](dependency-validation.md) · [代码](../../src/zeekagent/api/app.py) | [test_service](../../tests/api/test_service.py) | 平台安装与真实运行 |
| R18-01 | 极简主 Agent；约 300 token 提示；无子 Agent/MCP/Skill/记忆；仅项目结构；read/write/edit/shell/search_content；跳过意图与验证，直接执行/响应 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-02 | 官方精选、社区、私有空间；浏览/搜索；星数、评论、下载量、更新时间；工作流预览、节点说明、依赖权限、作者/版本/变更/案例 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-03 | 一键安装解析依赖；缺失 MCP/Skill 配置引导；逐项权限确认；保存 .zeek/workflows | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-04 | 本地调试后发布；名称/描述/标签/截图、依赖/权限声明；社区自动发布、官方需审核 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-05 | 官方/社区 Plugin 市场；SemVer；Git tag/release 周期和启动检测；立即更新/提醒/跳过版本 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-06 | patch/minor 自动更新；major 查看变更并确认；保留上一版备份、回滚、卸载 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-07 | Plugin 相互依赖范围、自动依赖树、缺依赖安装提示、版本冲突选择、plugin-lock.yaml 精确锁定 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-08 | Module/Class/Function/APIRoute/DatabaseTable/Config/Dependency 实体；IMPORTS/INHERITS/CALLS/REFERENCES/DEPENDS_ON 关系 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-09 | 首次打开项目非 LLM AST 初建；文件修改增量；LLM 补充隐式关系；SQLite entities/relationships | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-10 | 修改文件时自动注入相关实体/关系子图，以紧凑结构化文本表达 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-11 | 主0→子1→子2，禁止再委托；调用链循环检测；子调用继承父权限；第二层只收第一层任务；调用链可逐层展开 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-12 | 减少长会话 checkpoint 存储；原文建议 JSON Patch diff、周期全量锚点、增量链重建、保留 N 个全量及中间增量 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-13 | 压缩消息范围、前后 token、压缩率、摘要日志；时间轴和前后对比 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-14 | 用户质量赞/踩；调整摘要详细程度、触发阈值等策略参数 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-15 | 同步 sessions/messages、B 记忆及元数据、Agent/Skill、批准、config/mcp；不含 checkpoint、向量索引、工作区文件、API Key；OAuth token 同样不上传 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-16 | 会话结束后增量同步；最后写入胜出且保留冲突副本；离线优先、恢复网络再同步 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| R18-17 | 默认关闭，用户启用并选仅会话/会话+记忆/全部；客户端加密上传，服务器不可读 | V2 规划保留 | [原需求](../requirements/requirements-coverage.md) | 不安排 V1 功能测试 | 保留已确认后续范围 |
| A19-01 | 区分 session、turn、run、sub-run、graph thread、checkpoint；持久运行状态及客户端断开后的生命周期 | V1 已有证据 | [run-continuations](run-continuations.md) · [代码](../../src/zeekagent/application/runs.py) | [test_run_execution](../../tests/api/test_run_execution.py) | 异常恢复组合 |
| A19-02 | 副作用记录和幂等边界；文件变更基线、外部动作结果、取消/恢复后的不确定状态 | V1 已有证据；副本/外部文件及 Gist/Git/MCP/接受变更/进程核对已补 | [operations](operations.md) · [代码](../../src/zeekagent/application/operations.py) | [Job 核对](../../tests/api/test_operation_receipts.py) · [MCP 产物](../../tests/api/test_mcp_operation_receipts.py) · [接受变更](../../tests/api/test_apply_receipts.py) · [进程](../../tests/api/test_process_receipts.py) · [副本文件](../../tests/application/test_file_receipts.py) · [缺失快照续跑](../../tests/runtime/test_file_receipt_recovery.py) · [外部文件](../../tests/api/test_external_file_receipts.py) · [命令快照](../../tests/runtime/test_shell_receipt_recovery.py) | 会话配置/权限/恢复及其他跨模块语义 |
| A19-03 | 版本化 API/事件契约、请求幂等、SSE 事件补发、配置快照、可解释权限决策 | V1 已有证据 | [api-contract-audit](api-contract-audit.md) · [代码](../../src/zeekagent/api/app.py) | [test_api_inventory](../../tests/compatibility/test_api_inventory.py) | 复杂联合字段与动态输入 |
| A19-04 | 数据库迁移、备份/恢复、脱敏日志、健康/就绪端点和故障诊断 | V1 已有证据 | [database-restoration](database-restoration.md) · [代码](../../src/zeekagent/database_cli.py) | [test_database_restore](../../tests/persistence/test_database_restore.py) | 跨平台实际恢复 |
| A19-05 | 运行/模型/工具超时、token/费用展示、循环及并发上限；硬预算V2 | V1 已有证据 | [run-continuations](run-continuations.md) · [代码](../../src/zeekagent/application/runs.py) | [test_run_execution](../../tests/api/test_run_execution.py) | 异常恢复组合 |

## 本批发现与处理

Gist/Git 的 Operation resolutions 原先先把用户提交的任意 result 记为 succeeded，Job 续跑才校验，错误结果无法再从该接口纠正。本批将既有结果模型与冻结范围检查提前到同一核对事务：不合法结果返回 422，unknown、资源版本及 Job 保持原状；修正后仍可核对并续跑，成功效果不再次派发。详见 [操作核对](operations.md)。

本表用于继续验收，不能把未列出的真实场景自动视为通过。新增缺陷或环境限制应回填实施记录和任务清单，发布剩余估算继续采用[交付计划](delivery-plan.md)。

I07m3d 补充：Fireworks、Together、xAI、Perplexity 原生 SDK 和内容转换已验证，R04-01/R04-02 的新增执行证据见[本批接入](partner-sdk-adapters.md)。全目录其余 60 项及真实账号/平台验收仍保留。

I07m3e 补充：Cerebras、Nebius、SambaNova、Upstage 实际 SDK 及 Windows 锁已验证；共 16 SDK worker / 56 pending。116 个不同定向场景及共享 Perplexity 工具续轮修复见[本批接入](additional-sdk-adapters.md)，模拟列表不等于官方账号目录在线验收。

I07m3f 补充：MistralAI、Baseten、ClovaX 原生 SDK 与 Windows 完整哈希锁实际安装，19 SDK worker / 53 pending。124 个不同定向场景验证及 NVIDIA 传输待办见[本批说明](mistral-baseten-clova.md)，真实账号/其他平台验收仍保留。

I07m3g 补充：NVIDIA 1.4.3 原生模型/工具/Schema/公开 reasoning 及构造/传输边界已接入，目录现为 20 SDK worker / 52 pending；106 个不同定向场景及版本、旧 VLM/202 与真实环境限制见[NVIDIA 接入](nvidia-sdk.md)。

I07m3h 补充：AIMLAPI、Crusoe、Featherless AI、Doubleword 原生接入，四份 Windows x64/Python 3.12 完整哈希锁已安装；首批两个 LangChain 0.3 组合已验证，核心依赖不变。154 个不同定向场景分批通过；当前 35 available / 48 pending、24 个 SDK worker、38 种条目/协议组合，详见[接入说明](legacy-sdk-adapters.md)。实际 SDK/模拟 HTTP 证据不替代真实账号与跨平台验收，其他旧依赖组合保留待办。

I07m3i 补充：接入 Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx，十份 Windows x64/Python 3.12 完整锁已实际安装；Duel/NetMind 复用隔离 LangChain 0.3，Telnyx 使用原生 OpenAI 1.109.1 依赖组合，核心依赖不变。当前 45 available / 38 pending、34 个 SDK worker、48 种条目/协议组合。详见[十种社区接入](expanded-community-sdk.md)。真实账号、特殊 SDK 和跨平台证据继续保留待办。

I07m3j 补充：Apertis、Amazon Nova、Sarvam 三种专用客户端、三份 Windows 完整锁已实际安装；公开思考、分片并行工具、Sarvam 认证/消息、Apertis 错误状态与版本约束已接入，缺失或矛盾用量不补零、不重复结算。当前 48 available / 35 pending、37 个 SDK worker、51 种条目/协议组合。真实 SDK/模拟 HTTP 证据及未验收范围见[本批接入](native-client-sdk.md)。

I07m3p 补充：Cohere 原生 V2、工具参数流、完整 Schema、真实 token 与模型分页的 105 项不同场景通过；当前 57/26、44 SDK。使用真实安装 SDK 和模拟 HTTP，实际账号及平台边界见[接入说明](cohere-sdk.md)。

I07m3r 补充：AI21 26 个不同新增场景与 20 项目录回归，共 46 项通过；当前目录 58/25、45 SDK，见[接入说明](ai21-sdk.md)。

I07m3s 补充：Pipeshift 32 个不同新增场景与 22 项目录/API 回归，共 54 项通过；当前目录 59/24、46 SDK，见[接入说明](pipeshift-sdk.md)。

I07m2e 补充：Cloudflare Workers AI 46 个不同新增场景与 54 项关联回归，共 100 项通过；当前目录 60/23、47 SDK，见[接入说明](cloudflare-sdk.md)。

2026-09-15 I07h2：Cloudflare 官方账号级模型发现已完成，33 项不同场景通过；API rc.56、60/23 目录数量不变，发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。见[说明](cloudflare-discovery.md)。

I07m3t 补充：DigitalOcean Gradient 40 个不同新增场景与 25 项关联回归，共 65 项通过；当前目录 61/22、48 SDK，见[接入说明](gradient-sdk.md)。


## RLS02 本机全量与交接结论

2026-09-16 RLS02–RLS04 收尾：固定清单 3,442 项全部执行，合并结果 3,434 通过、8 项环境跳过；另新增 OpenAPI YAML/JSON 契约测试 1 项通过，共 3,435 个不同场景通过。无未执行项、无重复计数的基线场景、无未解决失败。组合执行的一项 5 秒等待超时已单独复核通过；首次失败和复核都保留，不写成一次零失败运行。

全部 122 个需求 ID 与原始顺序保留，其中 103 项涉及 V1 证据/交付、18 项为既定 V2、1 项为 UI 边界。代表测试的 77 个文件全部纳入基线，没有通过删除需求或把未实现代码转成实机验收来闭合任务。表中“剩余核验”的真实效果、规模及跨平台项目对应 UA01–UA13；本地复杂组合已有本次全量证据，不表示穷举所有输入组合。
