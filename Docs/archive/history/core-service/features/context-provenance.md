---
status: historical
reviewed: 2026-10-13
---

# 上下文来源联合验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [模型输入](model-integration.md)

## 客户端可用的数据

Context 表示一次实际原生模型输入，关联 invocation_id、attempt_id、模型及输入摘要。GET session context 返回当前 epoch 最近捕获的输入；按指定主/子调用切换时使用 GET invocation context，不把会话最新记录固定解释为主 Agent。

message_sources、memory_sources、agent_sources、skill_sources 和 instruction_sources 记录 ID、版本及摘要；checkpoint_sources 给出实际使用的原生检查点。摘要的来源消息仍在 message_sources 中，压缩/复用诊断关联不可变摘要产物。它们是实际注入来源，不能用来声称模型的内部因果推理或注意力分配。

调用树由 Invocation 的 parent_id/depth 构建。父调用接收子调用回传的摘要，通过委托工具结果关联子 Invocation；子调用的公开消息、工具详情和 Context 独立查询。未进入父模型输入的子工具正文不计入父消息来源。

usage 保存 Provider 公开用量，未知值保留 null。本地 estimated_input_tokens 与 context_token_estimate 诊断的 message_tokens、tool_tokens、response_format_tokens 合计一致；客户端据此绘制这三类估算占比，并结合 max_input_tokens 展示可用输入额度的占用估算。context_window_tokens 是总窗口，max_output_tokens 是本次输出预留；预留不是已发生用量，旧配置/记录没有已知窗口时保持 null。三类估算不能冒充供应商账单分项，图片采用固定估算，实际 Provider 用量可能不同。

## 已验证的组合

- 同一次主/子执行中的真实记忆注入、Skill 渐进加载、作用域规则和消息来源；分别核对模型请求、调用树、消息版本及规则产物。子工具私有执行细节不进入父输入，父输入保留公开摘要。
- 切换 Vision、MIME 或工具调用能力时，历史按协议投影，原始历史保持不变；纯图片消息保留明确省略说明，切回兼容模型重新读取原图。富 MCP 工具结果中的图片保持调用配对及原产物。
- 消息原始字节或图片展开超限仍拒绝派发，不删除消息。clear、队列分区、原生状态更新与 Provider 投影有独立回归。
- 普通与大历史手动摘要能用文本模型处理图片引用及完整工具组；捕获/应用仍冻结来源、检查版本，不重放历史工具。

本轮 12 项专项分批通过，29 项上下文/协议回归和 26 项手动/大历史/摘要复用回归通过。使用真实 LangChain/LangGraph、SQLite 和模拟 Provider HTTP；真实账户、容器和其他操作系统的最终验收仍待完成。
