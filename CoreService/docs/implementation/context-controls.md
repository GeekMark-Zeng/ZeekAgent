# 固定消息与清空有效上下文

[返回索引](../README.md) · [任务清单](task-list.md)

迁移 0024 和三个既有 API 接入固定消息的独立版本、工具组完整性及 clear。自动摘要和压缩预览继续在 I17 后续部分实现；目前不会因为固定/取消固定而删除或改写历史。

## 固定消息

`GET/PUT /api/v1/sessions/{id}/context/pins` 使用独立 ETag，PUT 要求 Idempotency-Key。请求 message_ids 整项替换，拒绝重复 ID、其他会话、其他上下文 epoch、未完成消息、子调用详情和未闭合工具组；单次最多 10000 个请求 ID。

固定一条工具结果或含调用的助手消息，会将完整调用/结果组共同固定。响应 requested_message_ids 保留原选择，message_ids 返回按历史顺序展开后的实际集合，message_sources 给出版本与摘要。estimated_tokens 使用 LangChain 本地估算，不触发模型或 embedding，也不是账单用量。

分叉可能截断父会话已固定的工具组。子会话的固定列表将这部分放入 excluded_message_ids，不把半个工具组注入模型，也不会令整个固定列表无法读取。用户可以通过 PUT 重新选择。固定和取消固定更新各自的保留依赖，原历史不变。

Context 只在实际模型调用时记录该输入中使用的 pinned_message_ids。之后改变固定列表不会回写已经捕获的 Context。配置事件使用 configuration.changed，resource_kind=context_pins，客户端据此重新读取固定列表。

## 清空与活动任务

`POST /api/v1/sessions/{id}/context/clear` 的 If-Match 与 expected_context_version 指向最近一次实际 Context，不能使用 Session 或固定列表的版本。每个会话的 Context 修订号单调分配，避免连续两个模型输入都使用版本 2，使旧客户端错误清空新的上下文。

clear 增加 context_epoch；原消息、Store 记忆和历史 epoch 的固定集合均保留。无活动 Run 返回 effective_at=now，有活动 Run 返回 next_turn。已经接受的 Run 保留接受时的 epoch；clear 之后接受的新 Turn 使用新 epoch。已有排队任务也不会被悄悄更改冻结配置。

消息入库根据所属 Invocation/Run 的冻结配置选择 epoch，不能简单使用 Session 当前 epoch。因此，活动任务在 clear 之后生成的工具结果、后续助手输出及用户答复仍属于旧执行，不会污染新上下文。

响应中的 context.kind=projection，表示空的未来投影，不是一次模型调用；source_context_id 标明被清空的原实际记录。投影不写入实际 Context 表。GET session/invocation context 仍只返回实际观察；新 epoch 尚未调用模型时，GET session context 返回 404。模型调用记录使用 kind=observed。记忆仍会按配置在之后的调用中独立检索。

配置事件使用 configuration.changed，resource_kind=context_epoch。clear 同时推进固定集合版本，防止清空前发出的旧 PUT 覆盖新 epoch 的选择。

## 验证范围

已验证独立 CAS/幂等、取消固定后保留消息、工具组展开、分叉截断组、实际固定来源、清空后历史不变、旧 Context 版本拒绝及活动工具轮次不泄漏到新 epoch。自动压缩、固定内容超限处理和摘要持久化继续由后续 I17 子项承接，不能把这三个接口视为整个上下文模块已经完成。
