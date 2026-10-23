---
status: current
reviewed: 2026-10-23
---

# 清空有效上下文与消息操作

[返回索引](../../README.md) · [任务清单](../../history/core-service/implementation.md)

## 当前范围

S106 移除消息固定功能：不再提供 ContextPins 读写接口、独立修订、固定集合、上下文固定来源字段或工具／摘要的固定内容展开分支。当前数据库格式为 `current-10`。历史消息、检查点、摘要来源和恢复所需的保留引用继续存在，不能将这些共用的 retention pins 当作消息固定功能删除。

2026-10-23 的[增量压缩改造](context-compression.md)不变更表结构、不清空开发数据。公开设置删除两个旧轮数参数；读取既有配置和运行快照时仅忽略这两个退休字段，保留其余严格校验，不引入旧数据库升级链。

## 清空与活动任务

`POST /api/v1/sessions/{id}/context/clear` 的 If-Match 与 expected_context_version 指向最近一次实际 Context。会话 Context 修订号单调分配，拒绝使用旧观测清空新上下文。

clear 增加 context_epoch，保留原始历史和 Store 记忆。无活动 Run 返回 effective_at=now，有活动 Run 返回 next_turn。已接受的 Run 保留原 epoch；之后接受的新 Turn 使用新 epoch。已有排队任务也不被悄悄修改。

消息按所属 Invocation/Run 的冻结配置选择 epoch，因此 clear 之后活动任务的工具结果、Agent 输出和用户答复仍属于原执行。

响应中的 context.kind=projection 是未来投影，不是模型调用事实；source_context_id 指向被清空的实际记录。GET session/invocation context 仍只返回实际观测，新 epoch 尚未调用模型时 GET session context 返回 404。

## 会话操作

用户消息仅显示气泡内容、下方时间和复制。消息分叉位于已完成的 Agent 正文回复之后，继续使用原消息身份、版本和服务端分叉预览验证。固定功能移除不改变会话历史、压缩、分叉或回放的来源校验。
