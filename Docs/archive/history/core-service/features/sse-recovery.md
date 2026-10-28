---
status: historical
reviewed: 2026-10-13
---

# SSE 参数流与快照恢复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [事件契约](../../../../reference/api/api-events.md)

## 实现边界

I26f 补齐原先只登记名称、没有生产路径的 `tool_call.delta`。协议解析仍由官方 LangChain 集成负责，服务把原生 v3 工具内容块转换为可持久化的参数变更；不新增 Agent 执行器、不从部分 JSON 派发工具，也不引入 Deep Agents。

已通过 docs-langchain 和 reference-langchain MCP 核对 [LangGraph v3 消息事件](https://docs.langchain.com/oss/python/langgraph/event-streaming#messages)及 [ToolCallChunk](https://reference.langchain.com/python/langchain-core/messages/content/ToolCallChunk)。当前锁定依赖的 v3 `block-delta.fields` 对工具参数表达累计快照，不能逐次当作追加片段。服务比较已保存前缀，仅追加新增部分；原生内容被替换时显式发出 arguments_reset。旧式块片段仍按追加语义处理。

消息版本、参数事件、片段幂等标记和每块游标在同一业务事务提交。重复事件不重复追加；同一事件身份复用不同正文、同一块改变工具调用 ID 均回滚并报错。流式消息以 text 保存原始参数，data 为 null；完成消息按工具调用 ID 对齐稳定 block_id，再写入解析完成的 data。

完成回调可能先于事件消费者到达，也可能只有完整公开输出。封存会补齐尚未投影的工具参数并标记 source=final；已经完整保存的参数不会因空白或对象键顺序变化再次发布。失败/取消保留部分文本。参数展示不创建 Operation，执行仍使用既有权限、审批及实际操作记录。

## 模型输出完成边界

2026-09-22实机测试发现，原生`message-finish`先于`on_llm_end`到达时，末条主模型回复会一直保留streaming状态，直到后续验证阶段结束才封存。现在投影器记录原生结束信号，模型完成回调释放自身锁后通知投影器；两个信号都到达时，在投影锁内排空缓冲并封存。先到的模型完成回调不会提前截断仍在队列中的原生增量；晚到重复片段仍被既有保护忽略。

此修复使`message.completed`按模型消息的实际完成边界发出，不再等待无关的验证子调用。公共HTTP/SSE格式不变；流式投影、原生协议、工具消息及验证图共26项定向测试通过，包含先失败后修复的反向到达顺序复现。

## 断线与恢复验收

- 三种协议均经过实际 SDK 和原生 StateGraph/create_agent：提供第一段参数后暂停响应，捕获 RunSnapshot，再完成响应；快照前缀加游标之后的事件可重建完整参数，完成消息沿用同一内容块。
- 原生任务同时包含两个 ask_user 和一个待审批文件写入。关闭重开、删除旧事件后，旧游标返回 410；客户端按返回地址恢复同一问题和审批。先批准及回答一个问题不会提前执行，第二个客户端补答后沿原检查点继续，文件操作只成功一次。
- 小页快照的后续问题页在任务完成后仍返回捕获时的待答版本。输入可读回 pending/applied，问题可读回 answered，不依赖保留事件正文。
- 同时处理其他会话后，Run 事件和资源仍保持所属执行线；并行子 Agent 的文本、主 Agent 的委派参数分别关联正确的 Invocation、Attempt 和消息。会话历史按会话范围读取，不把共享历史误判为其他 Run 泄漏。

## 关闭收尾修复

联合测试发现任务已经释放图控制对象、仍在保存或检查业务状态时，RunDispatcher.stop 会直接取消 worker。固定时序测试确认这会丢弃收尾数据，联合重启测试也曾出现 SQLite 后续写锁失败。

关闭时现在先阻止新派发，通过已登记控制对象停止图和外部执行，再等待没有控制对象的业务准备/收尾阶段完成。主 Agent 与工作流在登记控制对象后再次检查关闭标志，关闭期间晚到的准备不能启动模型或节点。活跃图、进程和网络仍沿用已有取消与超时机制。

## 验收限制

本批使用真实本机 SQLite、LangGraph、三种协议 SDK 和本地响应模拟；没有把在线 Provider、外部 OAuth/MCP/Gist/搜索、真实 Docker 或其他操作系统标为通过。事件目录及复杂业务组合仍随最终需求验收核对，当前记录不声称穷尽所有崩溃时序。具体测试和剩余发布估算见[实施记录](../implementation.md)及[发布计划](delivery-plan.md)。
