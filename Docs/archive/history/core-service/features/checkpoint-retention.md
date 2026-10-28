---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 检查点保留与依赖保护

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [恢复协议](../context-execution-evolution.md)

每执行线默认目标保留最新 100 个检查点，使用已确认的 limits.checkpoints_per_thread 配置；用户级服务配置在重启时应用。维护独立于客户端连接，默认每 60 秒检查一次，周期使用 events.retention_check_seconds。

只清理所有关联 Run 均已结束的执行线。任一活动、等待、暂停或待核对 Run 都使整条执行线保留；同一执行线的新重放 Run 也参与检查。未结算 Operation 阻止清理。真正删除前在业务写事务中重新检查所有 Run 身份和版本，保护关系读取、删除及结果记录同次提交。

保留集合包括全线最新目标数量、每个命名空间的最新点、每个 Run 的确认点、原生分支点、显式检查点引用，以及这些点通过原生 metadata.parents 引用的父检查点闭包。因此保护依赖可使数量超过目标。GET checkpoints 的 protected_by 可返回保留资源 ID 或 retention:namespace_head / retention:subgraph_parent / retention:branch_point 原因标记。

未被任何 Run 配置使用且已过期的重放预览释放检查点保护；已接受的重放持续保留原依赖。创建预览在最终写事务中再次确认检查点仍存在，避免捕获与清理之间的竞争生成失效预览。已过期的检查点返回 410，不自动替换成相近位置。

先以索引读取候选执行线；未达目标者不读取检查点正文。对已稳定的执行线缓存检查结果签名，Run 版本、原生数量/最新 ID、目标或保护引用变化后重新核对。读取检查点内容使用官方 alist，每次只保留必要身份与依赖信息，不累计反序列化后的完整状态。

## 与原生 Saver 的边界

已通过 docs-langchain 和 reference-langchain 核对：[官方删除接口](https://docs.langchain.com/oss/python/langgraph/checkpointers#delete_thread-/-adelete_thread) 删除整条线程及其 writes，[AsyncSqliteSaver 接口](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/aio/AsyncSqliteSaver) 未提供按单个检查点和业务引用保留的入口。

因此仅增加一个数据清理适配器：严格限定当前锁定的 langgraph-checkpoint-sqlite 3.1.1，核对 checkpoints/writes 列集合，在既有业务事务内成对删除选中的两类记录。框架表不加入应用迁移，不修改结构、序列化或图执行实现。版本或结构不匹配时拒绝清理；未知检查点格式、DeltaChannel 增量状态、无法确认的所有者或缺失父依赖保留整条执行线。升级必须重新验证该适配器。

## 验证范围

12 项针对性验证覆盖真实后台维护、最新确认点、过期未使用预览、已接受重放、预览捕获竞争、待答任务、子图父依赖、格式/版本/增量状态保护，以及删除后通过原生 API 再建同一检查点不会复活旧 pending writes。另有 21 项原有检查点、普通/工作流/重复重放和执行恢复回归通过。真实外部执行器及跨平台联合验收仍由 I25–I27 承接。
