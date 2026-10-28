---
status: historical
reviewed: 2026-10-13
---

# 工作流草案解析与转换

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

本批仅交付 `POST /api/v1/workflow-conversions` 的 graph/JSON 与 YAML 互转。graph 表示 WorkflowDocument JSON，并不是 UI 图布局协议；display 作为数据保留。输出 requires_confirmation 始终为 true，不创建 WorkflowVersion、Run 或 Job，也不返回虚构的 compiled_graph_digest。

文档使用五类判别节点：agent、branch、approval、mcp_tool、subgraph。按当前 OpenAPI 检查必填字段、未知字段、Binding 二选一、错误策略结构、正数上限与模型引用可空规则。code 节点在 JSON/YAML 两种输入中都专门返回 node_type_not_supported，并说明 V1/V2 边界。

YAML 使用受控 SafeLoader，拒绝构造标签、重复键、别名和日期对象/非有限数等非 JSON 值。先扫描解析事件限制深度和结构项数量，再构造数据；JSON 数据也执行相同结构预算。默认深度 64、结构项 100000，可通过 `ZEEK_MAX_DOCUMENT_DEPTH`、`ZEEK_MAX_DOCUMENT_ITEMS` 调整；请求和转换响应仍受 max_request_bytes 限制。解析、JSON Schema 元语法检查与序列化在受限工作线程中完成，等待转换不阻塞健康请求。

转换保持已有声明，不填入默认执行授权，不自动展开或执行 Binding，不解析/调用依赖。结果列出明确声明的 Agent、模型、工具、MCP 与固定子图引用，诊断始终标明未编译。当前契约允许夹带其他来源字段，因此按 source 选择输入，并在 unused_conversion_fields 中明确报告未使用字段，避免默默忽略。

已落实 D48–D53 的静态规则：JSON Schema 采用受限非递归本地 profile，initial_state 必须匹配且不填默认值；多前向前驱必须显式 join，登记回边之外不允许环；State 写入叶子严格区分 from/value，skip 替代输出匹配输出 schema。条件复用原生 JSONLogic 注册表和类型检查/求值，拒绝隐式布尔转换、动态/编码变量和不支持的操作符。实际子图、Agent、MCP 资源、跨节点绑定类型及完整编译仍未交付。source=conversation 继续明确返回依赖未就绪。

D51 的 merge_disjoint/unique_by_id 已提供可供原生通道使用的确定性 reducer；replace 沿用 LangGraph 原生单值通道。原生图测试证明并行合并保留初始数据，以及 replace 在同一步多写时拒绝。文档编译器的路由、join、循环和失败恢复调度仍待接入。参考：[python-jsonlogic 官方用法](https://jsonlogic.readthedocs.io/latest/usage/index.html)、[LangGraph add_edge](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_edge)。

I22 的完整静态验证/不可变版本、I23 编译执行及 I24 调试恢复均未在本批完成。

## 本地静态校验（I22c）

`validate_local` 在结构检查后解析受限 Schema，并验证节点输入、State 写入及最终输出。引用必须指向声明字段，数组下标必须是规范非负整数；`/output` 只用于当前节点的 State 写入。字面量直接验证，引用采用保守的 Schema 包含证明，保留数字/布尔区分、必填字段、附加字段、集合元素及长度/数值约束。可选字段存在性在运行时再检查，不通过静态 Schema 猜测实际值。

审批输出要求必填布尔 decision_field；merge_disjoint 要求对象，unique_by_id 要求具有必填字符串或数字 ID 的对象数组。声明的 branch 输出不能收窄原生 `{matched,route}` 的实际形状。

移除回边后按前向路径检查已完成输出。`join=all` 要求每种结构路由都能到达全部前驱，`join=any` 只能读取所有可能入口均已完成的结果；最终输出不能读取被跳过的分支。潜在并行 replace 写入要求改用确定性合并。循环体只能互不相交或严格嵌套，不能绕过其 entry 进入。此证明枚举结构路由，不求解条件之间的逻辑关系，规模超出既有结构预算时明确拒绝。

原生汇合语义已通过 docs-langchain 和 reference-langchain 核验：多起点 `add_edge([...], target)` 等待全部完成；独立入边每个收到更新的 super-step 都可能执行 target。因此 any 不保证全 Run 只运行一次。[官方说明](https://docs.langchain.com/oss/python/langgraph/use-graph-api#defer-node-execution)、[方法签名](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_edge)。

116 项工作流定向测试通过，Ruff/mypy 通过。草案转换继续允许尚未解析资源的设计稿；这个本地入口尚不替代资源解析或真实编译，不创建可执行版本。

## 会话推断（I24d）

`source=conversation` 已接入持久 workflow_conversion Job，返回 202。接受请求时冻结会话消息版本、through_message_id 边界、来源摘要及模型配置；后来新增或修改消息不改变该任务输入。不存在的边界在入队前拒绝，来源大小和实际模型输入受既有上限保护，不静默截断。

模型通过原生结构化后台调用返回 YAML，随后执行安全解析和完整本地类型/控制流校验。推断输入使用会话文本与公开工具结果；原始消息版本作为来源证据保留。V1 code 节点、非法引用和无效结构不能成为成功草案。尚未解析的外部依赖仍须在发布时校验。

成功 Job.result 包含 draft 与 usage，draft 始终 requires_confirmation=true。此操作不创建 Workflow 资源、不生成可执行版本、不派发工作流，不追加虚构助手消息。job.status 进入来源会话事件流。完整生成结果先保存进任务准备记录，工作线程重新领取时复用该结果；已发生但未确认的历史用量保持未知。

修复了工作流文档嵌套保存到 Job 后 from/$defs 别名丢失的问题，保持默认序列化可读回。来源冻结、重复请求、code 拒绝、边界拒绝和任务重领均已验证；35 项转换/资源/存储定向回归通过，27 项草案/记忆提取/原生工作流验证中测试调用名错误修正后通过其余 26 项及单独重领用例。完整套件未运行。
