# 工作流草案解析与转换

[返回索引](../README.md) · [任务清单](task-list.md)

本批仅交付 `POST /api/v1/workflow-conversions` 的 graph/JSON 与 YAML 互转。graph 表示 WorkflowDocument JSON，并不是 UI 图布局协议；display 作为数据保留。输出 requires_confirmation 始终为 true，不创建 WorkflowVersion、Run 或 Job，也不返回虚构的 compiled_graph_digest。

文档使用五类判别节点：agent、branch、approval、mcp_tool、subgraph。按当前 OpenAPI 检查必填字段、未知字段、Binding 二选一、错误策略结构、正数上限与模型引用可空规则。code 节点在 JSON/YAML 两种输入中都专门返回 node_type_not_supported，并说明 V1/V2 边界。

YAML 使用受控 SafeLoader，拒绝构造标签、重复键、别名和日期对象/非有限数等非 JSON 值。先扫描解析事件限制深度和结构项数量，再构造数据；JSON 数据也执行相同结构预算。默认深度 64、结构项 100000，可通过 `ZEEK_MAX_DOCUMENT_DEPTH`、`ZEEK_MAX_DOCUMENT_ITEMS` 调整；请求和转换响应仍受 max_request_bytes 限制。解析、JSON Schema 元语法检查与序列化在受限工作线程中完成，等待转换不阻塞健康请求。

转换保持已有声明，不填入默认执行授权，不自动展开或执行 Binding，不解析/调用依赖。结果列出明确声明的 Agent、模型、工具、MCP 与固定子图引用，诊断始终标明未编译。当前契约允许夹带其他来源字段，因此按 source 选择输入，并在 unused_conversion_fields 中明确报告未使用字段，避免默默忽略。

JSON Schema 的元语法通过 Draft202012Validator 检查；这不等于字段引用、类型兼容性或可执行性证明。完整验证仍需限制引用/关键词、检查节点/边/循环、JSONLogic 类型、资源能力和权限。source=conversation 暂返回明确依赖未就绪，不假造模型推断草案。

Q48–Q53 分别涉及条件 profile、并行汇合、State 初值、循环合并、state_writes 语法和 JSON Schema 子集，尚待用户答复。相关字段及执行规则未擅自加入。官方核验确认 python-jsonlogic 的原生 registry 不含 and/or/!，LangGraph 的独立边与等待全部前驱的边也不等价；后续会按确认规则复用原生组件。

I22 的完整静态验证/不可变版本、I23 编译执行及 I24 调试恢复均未在本批完成。
