# 相关记忆注入与实际上下文读回

[返回索引](../README.md) · [任务清单](task-list.md) · [记忆存储](memories.md)

## 已交付范围

I16c 将官方 Store 中的相关记忆接入真实模型调用；I17a 提供会话/Invocation 的实际上下文查询。实现使用 LangChain 原生 `AgentMiddleware.awrap_model_call` 和 `ModelRequest.override(system_message=...)`，不额外调用 LLM 提取查询，不引入 Deep Agents。

已通过 docs-langchain/reference-langchain 与安装包核对[动态 System Prompt](https://docs.langchain.com/oss/python/langchain/middleware/custom#dynamic-prompt)、[ModelRequest.override](https://reference.langchain.com/python/langchain/agents/middleware/types/ModelRequest/override) 和 [count_tokens_approximately](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately)。三种已交付协议均由原生 LangChain/SDK 转换发送，并在 HTTP 测试中核对实际请求内容。

## D59：查询、范围与新鲜度

每次原生模型调用前，用当前 Turn 的用户文本和本轮已应用的引导/回答构造查询。后续排队 Turn、工具结果及子 Agent 消息不作为查询输入；没有可检索文本时不猜测相关记忆。只访问用户 namespace 和当前工作区 namespace，合并后总共最多 top_k 条；不设置项目固定配额。同正文去重，相关性相同按稳定记忆 ID 排序。

当前自动召回使用中英文规范化关键词的 OR 匹配与 FTS5 BM25 排序，最多使用最后 128 个不同词项控制查询复杂度；显式关键词搜索保留原 AND 语义。FTS 只负责召回，正文必须从 Store 重新读取并核对版本、active 状态及删除抑制。搜索命中不等于可以注入。

原生重试和备用模型请求同样重新读取记忆。检索完成后再次检查 Run 状态、代次和待处理输入；若检索等待期间收到引导，先进入已有安全边界处理，不将旧输入先发给模型。

## D60/D61：开关、额度与故障

用户/项目配置的 memory 段支持：

```yaml
settings:
  memory:
    retrieval_enabled: true
    top_k: 5
    max_injected_tokens: 2048
    automatic_extraction: false
```

配置按现有用户/项目覆盖规则，在接受 Run 时冻结；运行中的事实内容仍在每次模型调用前更新。retrieval_enabled 与 automatic_extraction 独立；后者尚未实现自动提取执行链，不能据此宣称自动提取已交付。

注入块包括说明文字、ID/版本/范围和完整事实正文。使用原生 token 估算计算整个块，从 Top-K 候选按排名装入完整条目；超出记忆额度或现有投影字节上限时跳过该条并给出诊断。never_forget 不突破这些限制，不截断或静默摘要事实。

这是独立的记忆注入近似额度，不是 Provider 实际计费数。I17b 已接入包含完整消息、工具定义和响应格式的[输入估算与超限暂停](context-limits.md)，Context.max_input_tokens 反映本次实际可用的输入额度，新配置以窗口减输出预留计算；总窗口和实际输出上限分别由 context_window_tokens/max_output_tokens 读回。pin、自动摘要和压缩已接入。

自动检索遇到 Store/索引故障时，当前调用带 `memory_retrieval_unavailable` 诊断继续，不使用索引正文替代 Store。显式读取/搜索继续报错；本批修复 Store 读取异常被映射成通用 500 的问题，改为 503 dependency_unavailable。关闭检索和预算跳过分别提供可读诊断。

记忆被标为不可信数据，不能替代用户指令、改变 Agent 模式或授予权限。中间件只修改本次原生模型请求的 SystemMessage，保留原系统块及其结构；不把记忆伪装成用户消息，也不改写对话历史或持久图消息。真实权限仍由硬执行入口保证，提示文字不是沙箱。

## D62：实际来源与用量

`GET /api/v1/sessions/{id}/context` 返回当前 epoch 最近一次捕获的模型输入；`GET /api/v1/invocations/{id}/context` 返回该 Invocation 最近一次输入。尚未调用模型时返回 404，GET 本身不发起模型或 embedding 请求。

捕获发生在原生 `on_chat_model_start` 回调，记录一次模型尝试的消息/记忆 ID、版本、摘要、输入摘要、实际 model_ref、模型声明上限、估算及诊断。它代表已进入原生模型调用边界的输入，不代表远端已经收到或接受请求。提供方成功返回后单独保存其 usage，不以估算填充未知实际用量。

迁移 0016 的 zeek_contexts 为每次模型 attempt 保存独立记录。后续更新或删除记忆不会改写过去的来源摘要；API 不额外存储或返回记忆正文副本。原生输入整体摘要也不包含凭据。助手业务消息的 source_ids 增加实际使用的记忆 ID，具体类型和版本通过 Context 的 message_sources/memory_sources 区分。

上下文捕获及用量更新产生 context.changed 事件。捕获期间取消会结束已登记的模型尝试，尚未创建输出消息时不伪造消息资源。普通 GET 读取最后已提交记录；当前 API 不提供按任意旧 Context ID 逐项查询，历史来源仍在持久记录中用于后续调试/保留功能。

## 继续承接

语义索引与 D44 embedding 选择、自动提取、Skill/AGENTS 上下文、pin/压缩/clear、自动摘要与精确窗口计量、子 Agent 来源图尚未完成。当前图未注入 Skill 或固定消息，Context 对应数组如实为空；本页不表示 I16/I17 整项完成。
