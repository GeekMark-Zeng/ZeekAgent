---
status: historical
reviewed: 2026-10-13
---

# 持久自动记忆提取

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [语义检索](semantic-memory.md)

自动提取默认关闭。启用后，成功任务完成与提取 Job 入队在同一事务内提交；存在排队任务时留到队列末尾处理。来源采用当前上下文 epoch 中已完成的主对话消息版本，不把子 Agent 的私有对话混入输入。已经由未失败 Job 覆盖的来源不会再次处理；失败来源可以在后来成功任务的新提取中重新处理。

创建 Run 时冻结提取模型和备用模型。显式 extraction_model_ref 优先，否则使用主模型。提取调用通过原生 create_agent、结构化输出策略或 PydanticOutputParser 执行，和主/子/摘要/embedding 共享服务模型并发容量；没有工具权限，也不生成主对话消息。实际输入窗口仍在 Provider 派发前校验。

长输入作为引用数据分段，每段先总结并提取偏好、结构、决策和约束。生成的事实必须引用本段真实消息 ID，项目事实只能写入来源项目；无项目只能使用用户作用域。每段结果写入持久 Job 后才处理下一段；所有段准备完成后按来源、规范化内容指纹和幂等写入记录发布。历史内容仅作为提取数据。

服务停止保留队列及已完成段。重启不会重跑成功主任务，已保存提取结果在后续写入重试时复用。被中断且结果未保存的模型调用可能已产生远端费用，因此重试后的累计用量保持未知，不把缺失部分当零。准备完整的提取结果保留已记录用量。

暂时失败最多三次，Job 的 attempts 与最终 background_retry_exhausted 诊断通过任务查询和所属会话的 job.status 事件读回。权限或明确参数/状态错误不会盲目循环重试。主任务的成功状态独立于后台提取结果；失败 Job 可通过既有显式恢复接口处理。

删除记忆时除正文指纹和整批来源摘要外，还保存来源标识抑制。自动写入检查这些抑制，并保留消息的直接来源关系；同一旧来源改写措辞也不会复活已删除事实。用户手动明确重新记住仍走独立的显式写入规则。

`GET /api/v1/memory-extraction-jobs` 已实现 session_id/status 过滤与冻结分页。`MemoryExtractionJobResult` 返回 memory_ids、source_digest、usage 和 diagnostics。仍被运行或排队提取引用的 Provider 受到依赖删除保护。

验证包括原生结构化、工具输出和纯文本 JSON 三种模型能力，单模型并发，三次失败通知、增量来源、精确去重、分段提取、结果复用、删除后的改写抑制，以及完整关闭/重新启动服务后的队列恢复。传输使用可控 Provider 模拟，不能代替真实在线模型验收。

## 新事实替代旧事实

I16f 在新接受的提取 Job 中加入有限候选检索：以本段用户文本从用户/当前项目的关键词索引召回，读取权威 Store，最多考虑 10 条。完整候选按模型窗口预留预算装入，最高 512 个估算 token；不会因此请求 embedding。候选正文、版本和所属范围在模型请求前持久化，失败重试复用这份输入。升级前的提取任务保留原分段规则，不自动增加替代能力。

模型只能用 `supersedes` 指向本段实际提供的同范围候选，且必须引用比候选更新的消息证据。发布时重读候选，版本、正文、状态和范围均须仍与冻结版本一致。被用户修改、删除或已经存在等价新事实时跳过该替代，Job 返回 `memory_replacement_stale` 诊断，不覆盖用户决定或自动合并来源关系。

成功时新事实为 active 并记录 supersedes；旧事实更新为 superseded，保留正文、原始创建时间、来源及永久保留属性。两个官方 Store 写入共用一条持久修改日志，完成后一次业务事务发布两个版本和事件。中途失败时读回阻止使用未结算版本，恢复复用同一新事实 ID，不增加重复记忆。旧事实退出关键词/语义检索，仍可通过 ID 或列表查看。

此能力使用 [LangGraph Store](https://docs.langchain.com/oss/python/langchain/long-term-memory#memory-storage) 与原生 [BaseStore.aput](https://reference.langchain.com/python/langgraph.store/base/BaseStore/aput)，通过 docs-langchain 和 reference-langchain MCP 核验；业务的版本竞争和双记录恢复沿用现有日志适配。

I16e/I16f 已完成。陈旧投影物理清理已由 I16g 接入，后台索引重建管理由 I16h 完成；I16 功能分支完成，真实 Provider 验收仍在 I26。候选检索是有界关键词召回，无法保证识别所有表述差异较大的潜在冲突；服务不把没有模型证据的事实自动判为过期。
