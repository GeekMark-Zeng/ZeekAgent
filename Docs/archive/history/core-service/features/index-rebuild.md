---
status: historical
reviewed: 2026-10-13
---

# 记忆索引重建与恢复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [记忆事实](memories.md) · [语义检索](semantic-memory.md) · [任务清单](../implementation.md)

I16h 接入设计中已有的 index_rebuild Job。关键词和语义索引都属于权威记忆的可重建投影；重建不会更改正文、记忆版本、永久保留属性或删除抑制。

## 接受与作用域

`POST /api/v1/memory-index-jobs` 要求 Idempotency-Key，接受 `IndexRebuild` 并返回 202 JobAccepted。index_name 为 memory_keyword 或 memory_semantic；scope 默认 user，项目范围须同时提供 scope=workspace 和 workspace_id。一个任务仅处理所选范围，不清空其他范围索引。

语义任务在接受时冻结已选用户级 Provider 及 embedding 配置；没有可用配置时返回 503，不降级成关键词任务。Provider 在未完成任务引用期间受到删除保护。关键词重建不依赖 embedding，也不发送模型请求。

语义任务首次派发时保存记忆 ID/版本集合，每批最多处理 50 个引用。删除、变更或不再活跃的事实跳过；生成向量后再次检查权威事实。后续新事实不加入这次冻结集合，可由正常检索按需处理或新任务重建。索引调用共享模型并发上限，并在单条写入之间释放容量和索引锁。

## 进度、取消与重启

`GET /api/v1/memory-index-jobs` 提供固定分页与 status/index_name 过滤；当前状态通过通用 `GET /jobs/{id}` 读取。任务 diagnostics 中的 index_rebuild_progress 保存 processed、total、items_indexed、items_skipped；发现阶段 total 为 null。更新推进 Job 版本并发送已有 job.status 事件，客户端断线后可重新读取。

`POST /memory-index-jobs/{id}/cancel` 要求 If-Match、Idempotency-Key 和匹配的 expected_version。先持久化 cancelled，再停止活动 worker；排队任务不会派发，已经开始的 embedding 请求尽力中断。已提交缓存保留可用，在途费用可能未知。终态任务保持实际状态，不能把已经成功的重建改成未执行。

失败任务通过既有 Job resume 显式继续；服务重启按 restart 策略恢复队列。每个已完成语义写入带有同一 Job 的标记，进度写入中断后不重复生成已确认向量。配置目标改变时停止并要求新建任务。主动取消的任务不恢复；需要再次重建时新建 Job。

结果使用已有 `IndexRebuildJobResult`，补充 scope/workspace_id、跳过数、usage 和诊断。usage 仅来自实际 embedding 响应；中断重试可能存在未记录用量时总用量保留未知，不按零计费。

## 原生 Store 写入保护

当前锁定 SQLite Store 的批处理在异常清理时仍可能提交已经执行的前置 SQL，因此“元数据存在”不能独自证明向量写入完成。已复现原生 put 只提交元数据后，任务恢复误认完成、最终检索不到记忆的问题。

所有语义写入先在应用私有元数据中登记稳定目标与写入身份，再调用官方 aput；正常返回后清除记录。未结算写入不能作为有效缓存复用，正常检索和重建都会重新写入。后台维护通过官方 adelete 清理未结算缓存，再删除私有记录；校验 namespace 和目标摘要，禁止影响权威记忆范围。没有自行维护 LangGraph 的向量表或实现另一套 Store。

索引格式修订纳入 namespace 摘要。升级前未使用这项保护的旧缓存不会继续被视为可靠；权威事实保留，首次语义检索按需重建，旧缓存由维护清理。这可能产生重新 embedding 的实际用量。

验证覆盖用户/项目隔离、实际 worker、取消、进度、已提交向量复用、Provider 变更/引用保护、删除竞争、原生部分写入、维护恢复及旧格式缓存。测试使用真实 SQLite Store 和可控 Provider 传输；真实在线 Provider 仍在最终验收范围中。
