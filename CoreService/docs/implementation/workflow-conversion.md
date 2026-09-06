# 工作流草案解析与转换

[返回索引](../README.md) · [任务清单](task-list.md)

本批仅交付 `POST /api/v1/workflow-conversions` 的 graph/JSON 与 YAML 互转。graph 表示 WorkflowDocument JSON，并不是 UI 图布局协议；display 作为数据保留。输出 requires_confirmation 始终为 true，不创建 WorkflowVersion、Run 或 Job，也不返回虚构的 compiled_graph_digest。

文档使用五类判别节点：agent、branch、approval、mcp_tool、subgraph。按当前 OpenAPI 检查必填字段、未知字段、Binding 二选一、错误策略结构、正数上限与模型引用可空规则。code 节点在 JSON/YAML 两种输入中都专门返回 node_type_not_supported，并说明 V1/V2 边界。

YAML 使用受控 SafeLoader，拒绝构造标签、重复键、别名和日期对象/非有限数等非 JSON 值。先扫描解析事件限制深度和结构项数量，再构造数据；JSON 数据也执行相同结构预算。默认深度 64、结构项 100000，可通过 `ZEEK_MAX_DOCUMENT_DEPTH`、`ZEEK_MAX_DOCUMENT_ITEMS` 调整；请求和转换响应仍受 max_request_bytes 限制。解析、JSON Schema 元语法检查与序列化在受限工作线程中完成，等待转换不阻塞健康请求。

转换保持已有声明，不填入默认执行授权，不自动展开或执行 Binding，不解析/调用依赖。结果列出明确声明的 Agent、模型、工具、MCP 与固定子图引用，诊断始终标明未编译。当前契约允许夹带其他来源字段，因此按 source 选择输入，并在 unused_conversion_fields 中明确报告未使用字段，避免默默忽略。

已落实 D48–D53 的静态规则：JSON Schema 采用受限非递归本地 profile，initial_state 必须匹配且不填默认值；多前向前驱必须显式 join，登记回边之外不允许环；State 写入叶子严格区分 from/value，skip 替代输出匹配输出 schema。条件复用原生 JSONLogic 注册表和类型检查/求值，拒绝隐式布尔转换、动态/编码变量和不支持的操作符。实际子图、Agent、MCP 资源、跨节点绑定类型及完整编译仍未交付。source=conversation 继续明确返回依赖未就绪。

D51 的 merge_disjoint/unique_by_id 已提供可供原生通道使用的确定性 reducer；replace 沿用 LangGraph 原生单值通道。原生图测试证明并行合并保留初始数据，以及 replace 在同一步多写时拒绝。文档编译器的路由、join、循环和失败恢复调度仍待接入。参考：[python-jsonlogic 官方用法](https://jsonlogic.readthedocs.io/latest/usage/index.html)、[LangGraph add_edge](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_edge)。

I22 的完整静态验证/不可变版本、I23 编译执行及 I24 调试恢复均未在本批完成。
