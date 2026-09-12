# 模型输入估算与上下文超限暂停

[返回索引](../README.md) · [相关记忆与上下文](context-memory.md) · [模型接入](model-integration.md) · [任务清单](task-list.md)

## I17b：已交付范围

每次主 Agent 的原生模型调用，在完成历史投影、系统提示和相关记忆注入后，使用冻结模型的可用输入额度检查本次输入；新配置按 `context_window_tokens - max_output_tokens` 计算。重试、工具往返后的下一次调用和备用模型也执行检查；不能仅凭最初一轮输入符合限制，就跳过后续增长的上下文。

实现复用 `on_chat_model_start` 的原生输入和 `count_tokens_approximately`，通过 docs-langchain/reference-langchain 与安装包核验[计数接口](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately)。远端已明确拒绝的上下文溢出使用原生 [ContextOverflowError](https://reference.langchain.com/python/langchain-core/exceptions/ContextOverflowError) 分类，不自行按错误文字猜测。

自动摘要、pin、压缩预览/应用、clear 和暂停恢复已在后续阶段接入；当前完整验收边界见任务清单。窗口设置复用现有估算/原生摘要，不引入 Deep Agents、新依赖或新的 REST 路由。

## 计数内容与限制含义

- 计入实际原生消息，包括系统提示、当前相关记忆、用户输入、助手输出、工具调用参数、工具结果和消息角色开销。
- 计入本次调用的工具定义；不是只统计已调用工具。存在原生 `response_format` 时也估算结构化输出格式定义的输入开销，类型化模型先转为 JSON Schema。
- 当前计数器按每张图片 85 token 作固定近似，不把 Base64 图片字符数当作文本 token。分辨率、语言和 Provider 的实际 token 化可能使估算偏高或偏低；不能把该值作为远端保证或计费事实。
- 原生批次按每个请求分别检查上限，Context 的估算保留该批次总量。当前 Agent 通常为单个请求。

当前 LangChain 计数器假定 AIMessage 的列表内容已嵌入工具调用。若列表为空但独立 tool_calls 中存在参数，会漏计这部分。本服务仅在**计数视图**中补齐尚未嵌入的调用，避免遗漏或重复计算；实际消息、Provider 请求和历史摘要均不因此改写。

新配置填写共享总窗口 `context_window_tokens` 和输出请求上限 `max_output_tokens`；服务预留整个输出额度，再以差值检查输入。窗口必须严格大于输出上限，输入估算恰好等于差值可派发。两者不是金额或累计用量预算，D40 的 token/费用硬预算仍在 V2。

旧字段 `max_input_tokens` 保留“已经预留输出的输入额度”含义，运行和序列化不改写成总窗口。新旧字段必须恰好填写一种，显式 null、同时填写、全部缺省均拒绝。服务不猜 Provider 的总窗口，也不把发现接口报告的输入/输出两个上限直接相加。

主/子 Agent、备用模型、意图判断、摘要、后台结构化生成、自动记忆提取和历史分块统一使用可用输入额度。意图/摘要等内部调用若减小输出上限，按该次实际上限重新预留；自动压缩不重复扣减。LangChain profile 的 max_input_tokens 表示其原生窗口资料，新配置映射为总窗口；本服务的派发检查和压缩单独使用扣除输出后的额度。

配置在接受 Run 时冻结。运行中修改声明容量不能扩大或缩小该运行的既定输入上限；实际 Provider 若有更低限制，仍可能返回原生 ContextOverflowError。缺少对应冻结模型身份的调用被拒绝，不跳过检查。

## 超限与备用模型

本地估算超过声明上限时，在创建新的模型 Attempt、Context 记录和助手流之前中止派发。图 Attempt 保存 `context_input_limit` 诊断，包含模型引用、估算输入和声明上限；Run 转为 paused，阶段及运行事件保存可读原因，不创建虚假的“已调用模型”记录。

Provider 返回原生 ContextOverflowError 时，已有模型请求与实际输入记录保留，图 Attempt 保存 `provider_context_overflow`，Run 同样暂停。不会重复发送相同超限请求。普通错误仍沿用原有权限、参数、瞬时重试或恢复核对规则。

主模型超限不自动切换模型：保留当前任务，等待后续上下文管理或用户处理。当主模型已因瞬时错误进入既有备用链时，某个备用候选容量不足可跳过，继续检查下一候选；权限/配置故障仍会立即阻止后续 I/O。候选的实际模型标识和冻结上限分别核对，不沿用主模型容量。

暂停不会裁掉消息、吞掉工具组、重写记忆或回滚已完成的文件修改。已经保存的工具结果和副作用收据继续存在。已有确认 checkpoint 时可通过 Run resume 显式继续；在首个检查点前暂停时，可取消后以合适模型/配置重新提交。更改默认模型本身不代表已恢复原执行线。

## Context 读回与验证边界

已进入模型调用的 Context.estimated_input_tokens 现在包含消息、工具定义和响应格式的估算总量；诊断 `context_token_estimate` 提供 message_tokens、tool_tokens、response_format_tokens 和估算器信息。Context.context_window_tokens 返回已声明的总窗口，旧配置或旧记录为 null；max_output_tokens 返回本次实际输出上限，max_input_tokens 是此次派发使用的输入额度。摘要/意图调用的上限可低于模型配置。Provider usage 保持独立，失败或未知用量不填零。`input_digest` 继续对应实际原生消息组，额外格式/工具开销在诊断中单列，不改变既有消息摘要语义。

预检拦截不覆盖最近一次实际输入：尚无捕获记录时 GET context 仍返回 404；已有记录时仍返回之前记录。GET 不额外检索、调用模型或构造假定上下文。

已验证三协议记忆注入后的拒绝、大工具定义/结果、空列表工具调用计数、原始消息不变、候选容量跳过、主模型不自动换模，以及远端标准溢出不重试。测试采用原生 SDK/Agent 与模拟 HTTP，未宣称已验证真实 Provider 的精确 token 边界；该边界仍需真实模型验收。

版本 32 同时保护模型兼容性：固定来源中的图片或工具组无法被所选模型表示时，使用 protected_context_incompatible 暂停，保留原历史和最近实际输入。未固定的历史图片可带可见诊断省略，详情见[模型切换](model-integration.md)。模型计费 usage 与本地估算不混用。
