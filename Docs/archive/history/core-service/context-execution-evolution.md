---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Context Execution Evolution

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

Current implementation and accepted rules are maintained in the current guides. The following sections retain unique source evidence and stage-specific numbers.

<a id="context-compression"></a>

## 自动摘要与工具输出预览

Source: `CoreService/docs/implementation/context-compression.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md) · [清空上下文](../../../implementation/core-service/context-controls.md)

运行配置版本 16 在主 Agent 和子 Agent 的模型调用前接入工具预览、记忆注入、自动摘要与最终输入检查。模型容量锁在摘要之后取得，因此全服务仅允许一个模型请求时，摘要仍可正常完成。

### 当前行为

- 文本工具结果默认向模型展示前 2000 字符，完整结果登记为不可变产物，可通过下载接口或当前工具范围内的 read_artifact 分页读取。原始历史不截断。重复预览复用内容标识，不把上次预览当作完整原文再次归档。
- 默认输入估算达到可用输入额度的 85% 时尝试压缩。新配置以 context_window_tokens 减去本次 max_output_tokens 得到输入额度；旧 max_input_tokens 已是输入额度，不重复扣减。估算包含实际系统提示、记忆与工具；最终 Provider 检查还计入响应格式，并使用各候选模型自己的容量。
- 按用户轮次保留最近 20 轮，50 轮以前标记为结构化事实层；容量不足时可进一步压缩旧组。当前用户输入和最后消息组不被摘要替换。AI 工具调用与其结果作为完整组参与选择。
- 摘要通过原生 SummarizationMiddleware、create_agent、结构化响应策略或 PydanticOutputParser 运行。摘要模型复用权限、并发、取消、原生重试和备用模型规则。可配置独立 summary_model_ref；未设置时使用当前 Agent 的主模型配置。
- 版本 26 起，自动摘要将历史图片转换为消息版本/产物引用，并明确不提供画面；不会把 base64 当作文本发送，也不根据引用编造画面。
- 超长摘要输入作为被引用的数据分段，逐段保留来源，再成对合并；执行摘要时没有工具。每次真实调用记录自己的来源与用量，不生成虚假的主对话消息，也不继承未注入摘要请求的记忆来源。
- 摘要文档、来源版本和摘要保存为不可变产物。原生消息状态通过 ExtendedModelResponse 和消息 reducer 更新，保留新生成的回答。检查点中的摘要引用可重新读取其真实来源。
- 排队轮次和执行中回答按照所属轮次与工具组构造模型输入；工具结果必须与调用的 turn_id、invocation_id 同时匹配。原始历史顺序和内容保持不变。

### 配置

用户或项目配置的 settings.context 支持以下字段，创建 Run 时冻结；已有运行不被配置编辑半途替换。

| 字段 | 默认值 | 说明 |
|---|---|---|
| automatic_compression | true | 自动摘要开关 |
| trigger_fraction | 0.85 | 开始尝试摘要的容量占比，大于 0、小于 1 |
| recent_turns | 20 | 优先保留的最近用户轮次 |
| fact_boundary_turns | 50 | 结构化事实层的轮次边界，必须大于 recent_turns |
| summary_model_ref | null | 可选独立摘要模型 |
| summary_max_output_tokens | 2048 | 摘要输出上限，还受实际剩余容量和摘要模型限制 |
| summary_chunk_tokens | 8192 | 单段摘要输入目标上限 |
| tool_preview_chars | 2000 | 文本工具结果的可见前缀长度 |
| preview_ttl_seconds | 1800 | 手动预览有效期，从成功生成时计时 |

### 验证与剩余边界

已验证实际原生摘要调用、原始历史保留、摘要产物读回、检查点摘要引用、来源恢复、单并发容量、工具预览。三种摘要输出能力分别测试，不将模拟 Provider 等同于真实在线 Provider 验收。

跨 Run 复用已接入持久索引：核对同会话/epoch、完整前缀、来源版本和内容摘要及产物字节；校验失败回退原文，嵌套执行摘要不进入主会话缓存。摘要自身计入投影字节限制；关闭自动摘要时不选择自动缓存。

手动 `POST /sessions/{id}/context/compressions` 已接入 preview/apply。预览压缩近期保留窗口之前的连续完整前缀，遇到未完成消息即停止；没有可选前缀时明确返回 422。图片仅作为不可变引用参与摘要，不描述未观察过的画面。tokens_before/after 是对话投影估算，真实摘要调用用量单列 usage；Provider 未提供时保留 null。

预览冻结原消息、Context 修订及配置，重试已完成请求不再次调用模型。生成期间历史变化返回 412；应用还检查过期时间、范围和产物完整性。应用只选中精确预览字节，不再次调用模型、不删除历史；同一预览重复应用返回原结果。随后接受的 Run 冻结此选择。运行配置版本 25 起，兼容的活动普通对话可在下一模型调用边界采用该精确摘要；只替换当前输入中经过来源版本核对的完整前缀。已派发请求保持不变，暂停不会因压缩自动恢复。根工作流、重放和子 Agent 在下一轮生效。摘要产物无法验证时保留原文并记录诊断。响应 Context.kind=projection；GET context 继续返回最近实际调用事实，新的实际调用前不会把投影冒充观测。

版本 27 起，普通对话的原始历史超过装配字节上限时，先读取来源元数据，再按冻结消息版本逐条分段生成摘要，以有界的二叉合并保留完整来源。优先保留近期窗口，容量不足时可继续压缩当前轮次之前的完整前缀。模型调用之间不持有数据库读取事务；摘要落盘后重新核对来源和产物，再装配一次。原始历史不改动，关闭自动摘要、重放及不兼容执行不采用此路径。

每次模型调用的摘要策略只加载来源身份和产物引用，不重新读取已压缩正文。原始字节或图片展开后仍超限时，运行以 context_projection_limit 暂停，不把字节数冒充 token 用量。

I17 的服务内联合验收已覆盖主/子来源、模型切换、图片和富工具内容；真实在线 Provider 与整体验收继续由 I26/I27 承接。保护内容超限时保持暂停，不丢弃当前输入或编造摘要。

全量回归修订：按实际当前模型候选计算压缩窗口，不用尚未派发的小备用模型限制主模型。web_fetch/web_search、read_artifact、run_shell/get_process 继续使用自身的有界输出或分页契约；其他长 JSON 结果以合法的 JSON 预览信封展示。旧结构预览恢复时检查产物所属会话、类型、原长度和投影摘要。

### 大历史手动预览（版本 30）

历史总量超过 16 MiB 时，手动 preview 以来源元数据冻结消息版本，再按完整轮次分别投影及估算 token。未完成或近期保留轮次及其之后的内容全部保留，不从轮次中间截断工具组。单个完整轮次仍受 16 MiB 原始/展开投影上限约束，超过返回 413；无可选前缀返回 422。

持久预览只保存来源分组，不重复保存大段正文。摘要从精确不可变版本逐条分段读取；每个模型调用前关闭数据库读取连接。归并最多保留每一层的一个摘要，用量逐次累计，任一调用缺失对应计数时累计值保持未知。图片作为引用，其他引用产物不在摘要文本中展开；原文兼容性仍由完整轮次投影验证。

发布和应用重新比对 Context 修订和完整历史元数据摘要。生成期间新增或修改历史会返回 412，不留下可应用的过期预览。API 响应字段不变。已验证超过 16 MiB 的实际历史、持久服务重建、来源竞争和容量/近期窗口边界。

版本 32 的普通/大历史手动预览使用引用结构校验：即使摘要模型只支持文本，也能处理历史图片引用和完整工具组，真实模型权限没有扩大。参考[上下文来源验收](features/context-provenance.md)。

S106 已移除消息固定功能及其特殊压缩分支，保留当前用户输入、完整工具组、摘要来源校验、手动预览 CAS、历史、检查点和分叉／回放语义。



<a id="context-limits"></a>

## 模型输入估算与上下文超限暂停

Source: `CoreService/docs/implementation/context-limits.md`.


[返回索引](../../legacy-documentation-home.md) · [相关记忆与上下文](context-execution-evolution.md) · [模型接入](features/model-integration.md) · [任务清单](implementation.md)

### I17b：已交付范围

每次主 Agent 的原生模型调用，在完成历史投影、系统提示和相关记忆注入后，使用冻结模型的可用输入额度检查本次输入；新配置按 `context_window_tokens - max_output_tokens` 计算。重试、工具往返后的下一次调用和备用模型也执行检查；不能仅凭最初一轮输入符合限制，就跳过后续增长的上下文。

实现复用 `on_chat_model_start` 的原生输入和 `count_tokens_approximately`，通过 docs-langchain/reference-langchain 与安装包核验[计数接口](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately)。远端已明确拒绝的上下文溢出使用原生 [ContextOverflowError](https://reference.langchain.com/python/langchain-core/exceptions/ContextOverflowError) 分类，不自行按错误文字猜测。

自动摘要、pin、压缩预览/应用、clear 和暂停恢复已在后续阶段接入；当前完整验收边界见任务清单。窗口设置复用现有估算/原生摘要，不引入 Deep Agents、新依赖或新的 REST 路由。

### 计数内容与限制含义

- 计入实际原生消息，包括系统提示、当前相关记忆、用户输入、助手输出、工具调用参数、工具结果和消息角色开销。
- 计入本次调用的工具定义；不是只统计已调用工具。存在原生 `response_format` 时也估算结构化输出格式定义的输入开销，类型化模型先转为 JSON Schema。
- 当前计数器按每张图片 85 token 作固定近似，不把 Base64 图片字符数当作文本 token。分辨率、语言和 Provider 的实际 token 化可能使估算偏高或偏低；不能把该值作为远端保证或计费事实。
- 原生批次按每个请求分别检查上限，Context 的估算保留该批次总量。当前 Agent 通常为单个请求。

当前 LangChain 计数器假定 AIMessage 的列表内容已嵌入工具调用。若列表为空但独立 tool_calls 中存在参数，会漏计这部分。本服务仅在**计数视图**中补齐尚未嵌入的调用，避免遗漏或重复计算；实际消息、Provider 请求和历史摘要均不因此改写。

新配置填写共享总窗口 `context_window_tokens` 和输出请求上限 `max_output_tokens`；服务预留整个输出额度，再以差值检查输入。窗口必须严格大于输出上限，输入估算恰好等于差值可派发。两者不是金额或累计用量预算，D40 的 token/费用硬预算仍在 V2。

旧字段 `max_input_tokens` 保留“已经预留输出的输入额度”含义，运行和序列化不改写成总窗口。新旧字段必须恰好填写一种，显式 null、同时填写、全部缺省均拒绝。服务不猜 Provider 的总窗口，也不把发现接口报告的输入/输出两个上限直接相加。

主/子 Agent、备用模型、意图判断、摘要、后台结构化生成、自动记忆提取和历史分块统一使用可用输入额度。意图/摘要等内部调用若减小输出上限，按该次实际上限重新预留；自动压缩不重复扣减。LangChain profile 的 max_input_tokens 表示其原生窗口资料，新配置映射为总窗口；本服务的派发检查和压缩单独使用扣除输出后的额度。

配置在接受 Run 时冻结。运行中修改声明容量不能扩大或缩小该运行的既定输入上限；实际 Provider 若有更低限制，仍可能返回原生 ContextOverflowError。缺少对应冻结模型身份的调用被拒绝，不跳过检查。

### 超限与备用模型

本地估算超过声明上限时，在创建新的模型 Attempt、Context 记录和助手流之前中止派发。图 Attempt 保存 `context_input_limit` 诊断，包含模型引用、估算输入和声明上限；Run 转为 paused，阶段及运行事件保存可读原因，不创建虚假的“已调用模型”记录。

Provider 返回原生 ContextOverflowError 时，已有模型请求与实际输入记录保留，图 Attempt 保存 `provider_context_overflow`，Run 同样暂停。不会重复发送相同超限请求。普通错误仍沿用原有权限、参数、瞬时重试或恢复核对规则。

主模型超限不自动切换模型：保留当前任务，等待后续上下文管理或用户处理。当主模型已因瞬时错误进入既有备用链时，某个备用候选容量不足可跳过，继续检查下一候选；权限/配置故障仍会立即阻止后续 I/O。候选的实际模型标识和冻结上限分别核对，不沿用主模型容量。

暂停不会裁掉消息、吞掉工具组、重写记忆或回滚已完成的文件修改。已经保存的工具结果和副作用收据继续存在。已有确认 checkpoint 时可通过 Run resume 显式继续；在首个检查点前暂停时，可取消后以合适模型/配置重新提交。更改默认模型本身不代表已恢复原执行线。

### Context 读回与验证边界

已进入模型调用的 Context.estimated_input_tokens 现在包含消息、工具定义和响应格式的估算总量；诊断 `context_token_estimate` 提供 message_tokens、tool_tokens、response_format_tokens 和估算器信息。Context.context_window_tokens 返回已声明的总窗口，旧配置或旧记录为 null；max_output_tokens 返回本次实际输出上限，max_input_tokens 是此次派发使用的输入额度。摘要/意图调用的上限可低于模型配置。Provider usage 保持独立，失败或未知用量不填零。`input_digest` 继续对应实际原生消息组，额外格式/工具开销在诊断中单列，不改变既有消息摘要语义。

预检拦截不覆盖最近一次实际输入：尚无捕获记录时 GET context 仍返回 404；已有记录时仍返回之前记录。GET 不额外检索、调用模型或构造假定上下文。

已验证三协议记忆注入后的拒绝、大工具定义/结果、空列表工具调用计数、原始消息不变、候选容量跳过、主模型不自动换模，以及远端标准溢出不重试。测试采用原生 SDK/Agent 与模拟 HTTP，未宣称已验证真实 Provider 的精确 token 边界；该边界仍需真实模型验收。

历史图片按所选模型能力投影并保留诊断，当前输入仍严格校验；消息固定及其专属模型兼容性分支已移除。详见[模型切换](features/model-integration.md)。



<a id="context-memory"></a>

## 相关记忆注入与实际上下文读回

Source: `CoreService/docs/implementation/context-memory.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md) · [记忆存储](features/memories.md)

### 已交付范围

I16c 将官方 Store 中的相关记忆接入真实模型调用；I17a 提供会话/Invocation 的实际上下文查询。实现使用 LangChain 原生 `AgentMiddleware.awrap_model_call` 和 `ModelRequest.override(system_message=...)`，不额外调用 LLM 提取查询，不引入 Deep Agents。

已通过 docs-langchain/reference-langchain 与安装包核对[动态 System Prompt](https://docs.langchain.com/oss/python/langchain/middleware/custom#dynamic-prompt)、[ModelRequest.override](https://reference.langchain.com/python/langchain/agents/middleware/types/ModelRequest/override) 和 [count_tokens_approximately](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately)。三种已交付协议均由原生 LangChain/SDK 转换发送，并在 HTTP 测试中核对实际请求内容。

### D59：查询、范围与新鲜度

每次原生模型调用前，用当前 Turn 的用户文本和本轮已应用的引导/回答构造查询。后续排队 Turn、工具结果及子 Agent 消息不作为查询输入；没有可检索文本时不猜测相关记忆。只访问用户 namespace 和当前工作区 namespace，合并后总共最多 top_k 条；不设置项目固定配额。同正文去重，相关性相同按稳定记忆 ID 排序。

当前自动召回使用中英文规范化关键词的 OR 匹配与 FTS5 BM25 排序，最多使用最后 128 个不同词项控制查询复杂度；显式关键词搜索保留原 AND 语义。FTS 只负责召回，正文必须从 Store 重新读取并核对版本、active 状态及删除抑制。搜索命中不等于可以注入。

原生重试和备用模型请求同样重新读取记忆。检索完成后再次检查 Run 状态、代次和待处理输入；若检索等待期间收到引导，先进入已有安全边界处理，不将旧输入先发给模型。

### D60/D61：开关、额度与故障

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

这是独立的记忆注入近似额度，不是 Provider 实际计费数。I17b 已接入包含完整消息、工具定义和响应格式的[输入估算与超限暂停](context-execution-evolution.md)，Context.max_input_tokens 反映本次实际可用的输入额度，新配置以窗口减输出预留计算；总窗口和实际输出上限分别由 context_window_tokens/max_output_tokens 读回。pin、自动摘要和压缩已接入。

自动检索遇到 Store/索引故障时，当前调用带 `memory_retrieval_unavailable` 诊断继续，不使用索引正文替代 Store。显式读取/搜索继续报错；本批修复 Store 读取异常被映射成通用 500 的问题，改为 503 dependency_unavailable。关闭检索和预算跳过分别提供可读诊断。

记忆被标为不可信数据，不能替代用户指令、改变 Agent 模式或授予权限。中间件只修改本次原生模型请求的 SystemMessage，保留原系统块及其结构；不把记忆伪装成用户消息，也不改写对话历史或持久图消息。真实权限仍由硬执行入口保证，提示文字不是沙箱。

### D62：实际来源与用量

`GET /api/v1/sessions/{id}/context` 返回当前 epoch 最近一次捕获的模型输入；`GET /api/v1/invocations/{id}/context` 返回该 Invocation 最近一次输入。尚未调用模型时返回 404，GET 本身不发起模型或 embedding 请求。

捕获发生在原生 `on_chat_model_start` 回调，记录一次模型尝试的消息/记忆 ID、版本、摘要、输入摘要、实际 model_ref、模型声明上限、估算及诊断。它代表已进入原生模型调用边界的输入，不代表远端已经收到或接受请求。提供方成功返回后单独保存其 usage，不以估算填充未知实际用量。

迁移 0016 的 zeek_contexts 为每次模型 attempt 保存独立记录。后续更新或删除记忆不会改写过去的来源摘要；API 不额外存储或返回记忆正文副本。原生输入整体摘要也不包含凭据。助手业务消息的 source_ids 增加实际使用的记忆 ID，具体类型和版本通过 Context 的 message_sources/memory_sources 区分。

上下文捕获及用量更新产生 context.changed 事件。捕获期间取消会结束已登记的模型尝试，尚未创建输出消息时不伪造消息资源。普通 GET 读取最后已提交记录；当前 API 不提供按任意旧 Context ID 逐项查询，历史来源仍在持久记录中用于后续调试/保留功能。

### 继续承接

语义索引与 D44 embedding 选择、自动提取、Skill/AGENTS 上下文、pin/压缩/clear、自动摘要与精确窗口计量、子 Agent 来源图尚未完成。当前图未注入 Skill 或固定消息，Context 对应数组如实为空；本页不表示 I16/I17 整项完成。



<a id="execution-recovery"></a>

## 执行进程中断后的恢复

Source: `CoreService/docs/implementation/execution-recovery.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md) · [检查点续跑](context-execution-evolution.md)

### 启动核对

后台调度启动前，先将失去工作进程的 Run 保留为 recovery_required，再封存遗留的运行中 Attempt。未收到最终结果的模型尝试标记失败，用量保留 unknown；已经确认的消息和用量不重写。尚未封存的助手输出保留为失败消息，旧代次输出标记 superseded，不作为有效回复重新注入。

此过程逐项持久化并可重复进入，不重复生成已完成尝试的用量记录或修改已经封存的消息。原 Invocation 可以在显式 continue 时重新进入 running；新尝试使用新身份，原始尝试及部分输出仍可查询。

原生 Saver 中最后的检查点必须匹配 Run、generation 和 config_digest。匹配且没有未知副作用时，普通任务转为 paused，等待用户显式 continue；已保存问题/审批则核对所属业务记录，恢复 waiting_input/waiting_approval。这样即使进程在“原生中断已经保存、业务等待状态尚未提交”的窗口退出，客户端仍能继续答复。

启动核对不执行模型或工具，也不把 running/unknown Operation 改成成功。副作用仍需使用既有证据核对和恢复入口处理。检查点读失败标记 mismatch；等待任务的检查点已过期时保留 recovery_required，不让单个会话阻止整个服务启动。

### 恢复队列

恢复领取与新轮次一样要求工作副本就绪且没有采集预留。未就绪副本保持等待，其他会话可继续执行。已接受的恢复若在派发前发现未知效果，将该条恢复请求阻塞并报告具体 Operation；之后即使效果已核对，也需重新显式提交 resume，不静默派发旧请求。

失去工作进程的 claimed 恢复项在启动时封存；仍未领取的 queued 项保留。暂停后接受的 steer 可以随显式 continue 进入安全边界，再增加 generation 并重建本代执行上下文，避免“有引导所以不能恢复、有恢复才处理引导”的相互等待。未回答的问题和未决定的审批仍不能被引导或任意 resume_values 绕过。

### 已验证范围

使用真实服务子进程强制退出，验证模型输出中断、问题等待状态提交前退出，以及等待检查点被移除三种情况。前两种可保持同一 Run 恢复，部分输出保留且不进入后续模型输入；过期检查点保持待核对，其他会话仍可执行。另有用量/消息幂等核对、未就绪副本、晚到未知效果和暂停引导的针对性测试。

本项不等同完整 I25：历史 replay、任意消息对应的文件锚点、工作流恢复、所有外部执行器的结果核对、保留策略及跨平台运行验收继续按连续计划推进。

### 原生检查点事务收尾

ManagedSqliteSaver 继续调用官方 aput/aput_writes/adelete_thread，只在调用外管理取消收尾：已经开始的事务完成提交或回滚后，再向上层传播取消。原生调用失败时回滚，避免遗留写锁；不修改 LangGraph 表结构或自行实现检查点序列化。

业务 SQLAlchemy 连接采用 NullPool，操作结束即关闭；原生 Saver/Store 保持各自专用连接。已复现默认业务连接池与图中断/历史投影混合运行时的数据库锁失败，切换后对应运行、恢复、升级和事务用例通过。该选择优先保证本机服务的恢复正确性，后续性能优化需保留这些验证。



<a id="run-continuations"></a>

## 检查点续跑与持久提问

Source: `CoreService/docs/implementation/run-continuations.md`.


[返回索引](../../legacy-documentation-home.md) · [连续实施计划](features/delivery-plan.md) · [任务清单](implementation.md)

### 当前交付

新增 `POST /api/v1/runs/{run_id}/resume` 的 continue 分支，保持同一 Run、generation 和主 Invocation，创建新的执行 Attempt。持久恢复队列沿用原会话执行槽，不允许后面的排队 Turn 越过暂停任务，也不在旧工作线程退出前再次领取同一个 Run。

请求校验 Run 的资源版本、generation、最后确认的 CheckpointRef、原生保存内容和调用所有者；所有 running/unknown 副作用必须先核对。已接受的恢复请求幂等，重复排队拒绝。执行前再次检查最新检查点和实时权限，旧模型配置不因恢复而自动扩大权限或切换模型。用户显式 continue 给予另一个运行时长区间，累计 elapsed_ms 不归零；答复触发的自动续跑保留原计时起点，不借提问重置额度。

continue 验证明确的 checkpoint ID，但实际原生续跑使用线程最新状态和空输入/Command，而不是把 checkpoint_id 当作重放选项。测试确认显式指定 checkpoint_id 可能重启父节点的子图；因此继续执行必须保留原生子图中已完成的模型/工具步骤。已有成功写入不会重复，之后的用户编辑不会被旧收据覆盖。

恢复会重建观察器的消息来源和工具调用所有权，沿用已保存的原始记录；不重新产生历史工具输出。模型失败前已有的工具消息可以继续进入下一模型请求，并通过 Context 的服务消息 ID 读回其来源。

### 原生提问

版本 6 的工具集增加 `ask_user`，可以在有/无工作区的 Build/Plan 中使用；仍要求模型支持工具调用及冻结/实时工具名单允许。问题包含 prompt 和可选建议 options，答案是一个文本块，允许自由输入。命令、文件或隔离执行后端不可用不妨碍纯文本提问。

问题通过稳定工具调用身份持久化为 RunQuestion，然后调用 LangGraph 原生 interrupt。图确认暂停后 Run/Invocation 为 waiting_input。客户端可通过既有 questions、snapshot 和事件接口恢复问题，断开不丢失请求。

向既有 Run inputs 接口提交合法答案后，服务根据持久问题和答案推导原生 interrupt ID→答案映射，自动排队续跑；不接受客户端任意伪造 resume_values。答案不改变 generation，原生工具继续后返回问题 ID 与答案。问题不会因节点重入而重复创建，已接收答案在执行边界转为 answered。

服务启动时检查等待状态中已经收齐答案的任务，补齐“答案已落库、恢复尚未排队”的窗口。每次恢复仍独立检查最新状态，待决问题、未核对效果或版本冲突不会被自动跳过。

### 错误之后再次提问（I26g3）

原生节点可能在审批已通过后发生错误，而同一检查点仍保存旧 interrupt 与 error。recovery_required 的显式续跑识别这类已消费的审批/问题，使用原生保存的答案继续，不把旧批准值再次作为新 resume 值递交给后面的提问。仍在等待的正常中断继续按业务决定生成 Command；已保存但尚未生效的新答案必须保留，不能因同一任务存在旧 error 而被丢弃。

原生 MCP 故障测试覆盖结果丢失后的核对、新提问出现、答案落库后再次中断及最终继续；远端收到原始请求和答复轮次各一次，没有重发已确认请求。该行为复用 StateSnapshot/PregelTask 的原生错误和中断信息，审批和问题的业务权限检查继续保留。

### 后续仍需补齐

文件审批现已复用同一队列和原生 interrupt，决定与可恢复任务排队在同一业务事务完成，详见[审批执行边界](features/approvals.md)。自动审批续跑同样不重置累计运行时长。

崩溃遗留 Attempt、部分消息、原生等待状态和恢复队列已由[执行恢复](context-execution-evolution.md)接入。本阶段尚不代表完整 I08/I14/I25：历史 replay 仍需要文件影响预览与新 Run 关联；审批编辑、任意历史锚点及其余恢复场景继续按连续实施计划推进。

框架依据：[原生中断](https://docs.langchain.com/oss/python/langgraph/interrupts)、[子图状态与恢复](https://docs.langchain.com/oss/python/langgraph/use-subgraphs#view-subgraph-state)、[StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)。已通过 docs-langchain/reference-langchain 和原生 SQLite 图执行验证。



<a id="run-retries"></a>

## 终止任务的显式重试

Source: `CoreService/docs/implementation/run-retries.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md)

`POST /turns/{turn_id}/runs` 接受 retry_of_run_id，以及可选 mode/model_ref。来源必须属于该 Turn 且已终止；会话必须空闲，没有排队任务或待核对的外部效果。重复幂等请求返回第一次接受的 Run。

重试保留原 Turn 和全部历史，追加明确的重试请求记录，创建新 Run、新 thread_id 和新配置快照，并更新 effective_run_id。默认沿用来源模式和模型选择，也可显式覆盖；model_ref=null 使用已约定的模型选择回退。已有 checkpoint 不复制到新运行，工作副本保持当前内容。

普通对话按该 Turn 的历史上下文重新执行，先前结果仍作为已发生工作的证据。重试较早的 Turn 不删除之后的历史，也不是文件回滚。已有未知/在途副作用阻止重试，必须先核对；新执行仍经过当前配置、权限和审批入口。

工作流重试绑定同一不可变版本及原输入，重新检查启用状态和依赖，从新图状态开始；原审批答案不自动复用。调试标志按来源运行保留。

验证：25 项重试/普通运行/工作流/历史恢复/续跑定向回归通过，来源资格预检调整后补跑对应测试。覆盖同 Turn 新 Run、唯一执行、旧历史保留、忙碌拒绝、未知效果、模式/模型覆盖和工作流重新提问。未运行完整套件。



<a id="replays"></a>

## 历史检查点预检与重放

Source: `CoreService/docs/implementation/replays.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md)

本批接入 `GET /api/v1/sessions/{id}/checkpoints`、`POST /api/v1/runs/{id}/resume-previews` 及已有 resume 的 `action=replay`。普通 continue 继续原 Run；replay 创建新 Turn/Run、填写 origin_run_id，并保留原 Thread。原 Run 的终态、消息和原检查点不被重写。

### 选择与预检

检查点通过官方 Saver 的 `alist` / `aget_tuple` 读取，不查询或修改框架表。只列出可关联业务 Run 的根命名空间、已初始化的检查点；返回来源 Run、代次、superstep、兼容性及保留引用，不暴露 channel_values。列表分页冻结元数据，后续新检查点不会进入旧分页。列表冻结不等于永久保留，执行仍重新校验实际存储。

预览要求原 Run 已结束、会话空闲且没有未知副作用；暂停任务应先继续或显式取消，不能同时占用同一会话执行槽。检查点的 Thread、Run、图版本、配置摘要和代次来自实际存储，不能只凭客户端提交的引用判断归属。

预览冻结模型历史输入、原目标及该代次已生效引导、文件摘要和既往 Operation 列表。原 Thread 的历史节点在重放时可能重新执行，网络和命令效果也可能重复；预览列出该影响，不将已完成的任意 Shell 收据当作可跨环境重用的缓存。预览有效期使用 `forks.preview_ttl_seconds`；接受后的 Run 持有独立保留引用，有效期到期不会改变已接受输入。

### 文件与授权

`filesystem_action=keep_current_copy` 固定表示保留当前工作副本。比较基点优先使用该执行保存的验证基线，否则使用副本审核基线；`comparison_kind` 明确标注来源。这些差异不声称是检查点瞬间的完整文件状态，也不执行文件回滚。需要恢复历史文件应使用消息分叉及明确选择的快照。

接受和实际派发前均重新采集并校验受控文件内容、Git HEAD 与采集配置；不一致时拒绝使用旧预览。配置与凭据沿用已有实时派发检查，旧审批和问题答复不会映射成新 Run 的授权。未决 Operation 必须先核对，不因重放而自动重试。

### 原生执行与上下文

使用 LangGraph 原生 `Command(update=...)` 从所选根检查点创建分支，更新业务 Run/调用/代次身份；根节点中的子图会重新进入，新的提问和审批走现有持久恢复入口。仍在原 Run 内的 continue 使用原检查点续跑，不经过历史分支入口。

重放输入采用已冻结的 native messages，尚未进入 context 节点的检查点则按其时间、原轮次上限及不可变消息版本重建。原会话后来新增的消息、后续轮次和之后才生效的引导不会泄漏进旧边界。新 Run 后续输入仍可在安全边界生效。上下文读回增加 `checkpoint_sources`，标注实际使用的历史检查点，避免把没有业务消息映射的 native ID 伪装成消息版本。

实际验证覆盖根节点顺序/并行重放、嵌套提问、原 Run 不变、文件不回滚及两次摘要校验、HTTP 预览/摘要/幂等、代次引导边界。真实 Provider、容器和其他宿主平台继续在整体交付验收中记录。

框架依据：[官方时间旅行](https://docs.langchain.com/oss/python/langgraph/use-time-travel)、[SQLite Saver.alist](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/aio/AsyncSqliteSaver/alist)。相关接口已通过 LangChain MCP 核对，并由已安装框架的行为测试验证。

### 工作流检查点与重复重放（I14c）

通用检查点目录识别当前工作流编译版本，返回可恢复的根检查点；预览和重放沿用相同接口、会话执行槽、精确版本与文件影响摘要。纯逻辑/审批工作流不要求配置聊天模型。新 Run 保留源工作流版本、原生 thread 及 origin_run_id，原 Run 和原检查点不改写。

重放保留所选检查点之前的状态和结果，后续审批/提问重新生成；不会复制旧答案或把继承的完成记录发布为本次节点执行事件。根目录的粒度为父图 super-step，显式子图的内部调试继续通过工作流调试接口进行。

已核对 LangGraph 的[重放与子图语义](https://docs.langchain.com/oss/python/langgraph/use-time-travel#subgraphs)、[Command](https://reference.langchain.com/python/langgraph/types/Command) 以及锁定依赖的 Saver 实现。当前依赖对已有 fork 再用 Command(update) 时可能复用旧待处理写入，已用重复重放复现。服务使用框架 checkpoint 复制/创建函数与 Saver.aput 保存独立分支，仅更新 Run 所有权和对应通道版本，保持原调度前沿，不复制 pending writes/答案，再由原生图继续执行。该适配不新增节点调度引擎。

预览冻结检查点时间之前已持久化的引导消息版本；后来的引导不进入此次重放。再次重放已经重放过的 Run 时，继续保留其继承的历史引导。模型实际使用的工作流输入与历史引导关联源检查点，便于 Context 读回核对。文件仍保持预览时的当前副本，派发前再次校验，并不声称检查点自带精确文件镜像。

33 项专项及兼容性回归通过，覆盖完成前缀、重新提问、普通对话重复重放、工作流多次重放、引导时间边界、实际上下文来源和既有检查点/调试接口。Ruff 与三平台类型检查通过；全服务最终验收继续由 I25–I27 承接。
