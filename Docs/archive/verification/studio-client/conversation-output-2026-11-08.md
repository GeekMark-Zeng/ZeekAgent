---
status: historical
reviewed: 2026-11-08
---

# 提前截断、中间回答与执行过程展示核查

本次复查针对 `run_ff6a50752c4d4f0cbf2e6c91d1239c28`，模型为用户选择的 GPT-6.1 Terra，仍使用官方 Responses API、128,000 最大输出和关闭的 structured_output。此前同题任务与独立对照见[原始实验记录](../core-service/goal-standard-harbor-2026-11-08.md)。本次没有向该任务追加提示、修改项目、重置验收结果或放弃其恢复状态。

## 截断事实与官方说明

这次 86 次模型调用中，原始 HTTP/SSE 边界观察到一次 `incomplete / max_output_tokens`：实际发送及服务回显的最大输出均为 128,000，报告输入 17,638、输出 3,917，其中推理 48。请求 `req_e7a770dcc9b34c80aa18600878eed9eb`，响应 `resp_09dab4423cbcb5d0016af05e3531ac87d2b468e5706bc6ca2e`。不完整工具参数未执行，既有一次恢复成功，后续产出和验收记录仍保留。

[Terra 官方模型页](https://developers.openai.com/api/docs/models/gpt-6.1-terra) 列出 1,050,000 上下文和 128,000 最大输出。[推理指南](https://developers.openai.com/api/docs/guides/reasoning) 说明输出额度或上下文耗尽会返回这一终止原因；[Token 计数说明](https://developers.openai.com/api/docs/guides/token-counting) 明确报告的输出总数包含推理和其他不可见生成。因此，不能用“只看到了几千字、实际上隐藏推理用了十几万”解释当前原始 usage，也没有证据表明客户端误传了约 4,000 的上限。上游返回这一原因已确认；其内部触发条件尚未确认。

## 新发现：省略 strict 不等于关闭 strict

[官方 Responses 迁移指南](https://developers.openai.com/api/docs/guides/migrate-to-responses) 和[函数调用指南](https://developers.openai.com/api/docs/guides/function-calling) 说明：Responses 函数工具省略 `strict` 时，服务端会尝试转换为严格模式；要明确关闭，必须发送 `strict: false`。不兼容的 schema 可能回落为非严格模式，不能仅凭客户端没有 `strict: true` 推断服务端实际采用哪一种。

原先关闭 structured_output 后，报告输出已走本地文本校验，但普通函数定义仍省略 strict。使用真实 SDK 子进程及 HTTP 捕获的回归测试复现了这一遗漏。因此，之前“未发现显式 strict=true”只能证明客户端没有主动声明 true，不能证明整个工具请求没有使用服务端 Structured Outputs。这修正了早期诊断的证据边界。

修复位于 `SDKChatModel.bind_tools`：在 Responses 路由且 profile 关闭 structured_output 时，为没有显式 strict 声明的函数工具补充 `strict: false`。保留调用方显式声明、启用结构化输出的模型行为及其他协议；不修改 schema、不削弱本地参数校验，不变更 Token 额度、凭据作用域、工具执行权限、隔离和截断恢复。

该修改解决的是可复现的设置遗漏，不能仅凭它就宣称所有提前截断均已消失。服务端因 schema 兼容性、生成约束或内部限额而提前结束，仍需实际对照及服务方按请求编号调查。

### 独立真实请求对照

使用本次任务冻结的 Terra 绑定、同一个已安装 SDK 环境和应用既有的系统代理通道，提交仅用于诊断的两次请求。两次均强制调用同一个 write_file 函数，生成 1,000 行可精确核对的文本；宿主只检查返回参数，不执行工具，不写入用户项目。保持 128,000 输出额度，实际 HTTP 请求去除 strict 字段后的 SHA-256 均为 `7b7ed25a84139094bb3efdfdb7839e29ac36265f1d258ab98252e9e0a303fd40`。

| 请求 | 原始终态 | 输出 Token | 内容检查 | 耗时 |
|---|---|---:|---|---:|
| 原行为：省略 strict | completed | 5,044 | 单一工具调用，1,000 行逐字匹配 | 58.594 秒 |
| 修复后：strict=false | completed | 5,023 | 单一工具调用，1,000 行逐字匹配 | 59.390 秒 |

两次实际发送及服务回显均为 128,000；没有无效工具参数或推理用量。此结果验证显式设置已生效且长工具参数能够完成，不能据此认定原行为必然截断、修复后永不截断或得出性能优劣。该小型协议对照不是原复杂任务的第二轮普通／Goal 品质对比。原始元数据见[有效对照](conversation-output-2026-11-08-assets/strict-pair.json)。

诊断前置尝试单独记录、不计入有效对照：最初脚本没有复用系统代理，四次连接失败，未取得服务端 usage；随后自动工具选择的长文本请求返回 completed，但没有调用工具，另一项长请求由诊断端中断，未取得终态及用量，不把它记成服务端截断或零费用。有效对照改为强制同一工具并使用更短的合成正文，模型配置与生产额度没有改变。原失败／中断记录保留，临时诊断脚本已移除。

## 相近公开案例及适用边界

后续完整请求／响应采集见本文末尾；没有用旧请求的重建结果替代新采集。

| 来源 | 报告现象 | 与本次的关系 |
|---|---|---|
| [openai/codex #54285](https://github.com/openai/codex/issues/54285) | 作者报告模型与字符串长度约束组合有关；评论者报告 Responses 严格函数工具也出现数秒后 incomplete / max_output_tokens、零 usage，显式 strict=false 等方式可完成 | 是值得核查的 schema 线索，但属于用户报告，模型、schema 规模和 usage 与本次不同，不能当作官方根因确认 |
| [openai/codex #58728](https://github.com/openai/codex/issues/58728) | 使用 ChatGPT 登录的结构化输出任务在几秒内结束，同样原因、零 usage，未显式设置输出上限 | 说明错误标签本身不足以证明普通额度耗尽；不是当前 API Key 路由的直接复现 |
| [官方社区支持回复](https://community.openai.com/t/reasoning-hit-max-reasoning-limit-no-response-returned-via-api-codex/1389166) | 支持人员建议同时核对输出总量、上下文余量，并提供模型、时间、用量供追查 | 我们已记录这些字段；未擅自把用户资料或请求记录发往外部支持渠道 |

没有把第三方代理的 4,096 默认额度、Azure 的非 OpenAI 模型兼容问题或 SDK 对截断 JSON 的二次解析错误当成本次根因。此前省略最大输出参数也出现过截断，故本次没有以删除额度字段作为已验证修复。

## 为什么主会话只有最终回答

仅看公开会话消息会得出不完整结论。该主 Agent 有 52 条 assistant 消息，其中 47 条包含工具调用；可见普通文本只有一条内部验收摘要和最后的正式答复。但进一步读取原始 `workflow_handoff` 审计，确认模型还生成了三段普通阶段说明：

| 模型阶段 | 字符数 | 普通文本内容概要 |
|---|---:|---|
| implementation | 159 | 实现就绪、已验证项目和缺少的端到端证据，结尾明确交给独立核验 |
| repair | 164 | 存储故障修复、回归结果和后续验收限制 |
| repair | 224 | 保存的交付与检查结果，并明确验收尚未全部完成 |

它们没有伴随工具调用，触发 `ObservedModelCall.holds_terminal_output`：实现／修复阶段的无工具收尾文字先保存在检查点和上下文审计中，仅公开已有推理活动；待工作流授予正式交付权限后才发布最终答复。这是应用的交付边界，不能解释成 GPT 不支持中间回答。真正伴随工具调用的阶段性文字仍可发布，已有回归覆盖；本次这些调用没有普通进度文字。

测试提示词的“结束时一次性说明结果和真实限制”也可能影响模型表达，但这只能作为提示词因素，不能替代已经确认的服务端暂存原因。[官方 phase 文档](https://developers.openai.com/api/docs/guides/reasoning#phase-parameter) 也区分 commentary 与 final_answer；不能通过把所有阶段收尾都当成最终交付来绕过验收。后续若改善这一体验，应单独呈现明确的阶段进度，同时保持交付授权独立。本轮没有改变交付门禁，也没有为历史任务伪造中间回复。

## UI 修改与验收

移除最终消息前重复显示的“验收尚未通过”标题，保留最终回答本身的限制说明；`verification_status=incomplete` 及运行／目标恢复状态不变，执行过程仍不会显示与未通过验收冲突的“已完成”标签。

展开空白来自外层 8px margin、12px padding 和内层工具组 10px margin 叠加。调整为外层各 4px，并清除首项顶边距；使用 flow-root 固定边距边界。真实 Electron 页面的标题与首个活动按钮间距为 8px；相同实际 DOM 与旧版样式的隔离沙箱对照为 30px。工具展开、收起和最终答复均可用，无 pageerror。

首次桌面访问遇到 Windows 截图全黑和激活失败，先完成生产 Electron 自动化测量；用户解锁后，又通过 Computer Use 打开原会话并展开执行过程，实窗确认深色主题间距、最终正文和产物卡片正常。自动化截图原件：[展开](conversation-output-2026-11-08-assets/expanded.png)、[收起](conversation-output-2026-11-08-assets/collapsed.png)；[测量及断言](conversation-output-2026-11-08-assets/ui-result.json)。截图复制前后摘要一致，没有编辑图片。

## 验证范围

- UI 回归先复现重复标题失败，修改后会话交付、时间线、活动和 Agent 会话 61 项通过。
- SDK 回归先确认关闭结构化输出时 strict 为省略而非 false；修复后协议、原生输出、传输诊断和截断恢复共 35 项通过。测试同时断言工具 schema、调用方对象及 128,000 额度保持不变。
- 客户端生产构建、类型检查、模型模块严格 Mypy（82 个源码文件）、Ruff 与模块边界检查通过。未运行全量套件：改动集中在消息展示样式和 Responses 的单一绑定分支，已覆盖受影响链路。
- 服务运行时已重建，源码指纹为 `ec7584bd5b319779c8e83be43a0859301b2dd4d5c9bbbbd3d9f1ff110a467095`，通过正常命令重新启动客户端。构建期间发现 SDK 诊断的解释器基于现有内置运行时，等待诊断结束后再替换，未强制覆盖活动运行时。
- 自动化验收脚本早期有两个环境问题：未打开历史会话就等待过程按钮，以及生产 CSP 阻止临时覆盖旧样式。分别改为正常打开会话、在独立沙箱中对照旧样式，未删除或放宽间距断言。最终脚本通过后移除临时脚本。

## 2026-11-08 21:01 单次完整 HTTP／SSE 采集

用户要求实际发起一次请求并查看完整参数及截断原因。通过 ModelResolver 读取当时 ZeekTest 的有效配置，实际模型仍为 GPT-6.1 Terra、128,000 输出、structured_output=false，使用应用既有的 SDK 环境、凭据作用域校验和系统代理通道。只发起一次 POST `/v1/responses`，没有重试、降额、备用路由或工具执行。

本次输入是单次诊断任务：要求以一个 write_file 调用返回港口看板的完整单文件 HTML。这是新请求，只有两个输入消息和一个函数定义，不冒充此前含 30 个工具和不同上下文的复杂 Agent 请求重放。

在 SDK 解析前保存真实请求字节、脱敏 HTTP 头及完整响应字节；原始 SSE 为 2,293,122 字节，SHA-256 为 `995eb4598acdba1e3ddcd7a669581e3d6550c7dcf5b1370e40e9881cf6fe7bc1`。请求正文不包含认证信息，Authorization／Cookie 等敏感头统一遮盖。原始流、脱敏头和可下载采集包保留在 `.dev/studio-client/reports/full-api-capture-20261108/`；没有长期启用全量生产请求日志。

- [完整实际请求体](conversation-output-2026-11-08-assets/capture-request.json)：不是骨架，包含完整 input、tools Schema、tool_choice 和所有实际发送字段。
- [完整终态 Response 对象](conversation-output-2026-11-08-assets/capture-response.json)：从原始 response.completed 事件提取，保留全部响应参数及完整工具参数。
- [采集回执](conversation-output-2026-11-08-assets/capture-summary.json)：请求编号、响应编号、事件计数、用量、耗时和原始流摘要。

实际请求只有 model、stream、input、max_output_tokens、store、tool_choice、tools 七个顶层字段。额度发送／回显均为 128,000，工具 strict 发送／回显均为 false。请求未显式发送 reasoning、temperature 或 top_p；终态响应回显 reasoning.effort=medium、temperature=1.0、top_p=0.98，service_tier=default。将服务回显与客户端显式设置区分，不能倒推这些字段也出现在请求里。

本次 HTTP 200，耗时 104.687 秒；输入 521、输出 9,038（其中推理 417），合计 9,559 Token。终态为 completed，incomplete_details=null、error=null；整个流没有 response.incomplete、response.failed 或 error 事件。返回一个完整 write_file 参数，本地 schema 校验通过，正文 29,611 字符，没有执行它或写入用户项目。

**本次没有截断，因此没有新的截断详细原因可供读取。** 不能据此断言原复杂任务问题已解决，也不能用本次 null 去替代旧响应的 max_output_tokens。OpenAI [Response 参考](https://developers.openai.com/api/reference/python/resources/responses/methods/create) 和[流事件参考](https://developers.openai.com/api/reference/resources/responses/streaming-events) 将 incomplete_details、error 及终态事件作为观察入口；本次保存的是这些字段的实际值，没有自行补充服务端内部原因。

核验包括请求原始字节与格式化 JSON 等价、原始响应 SHA-256、SSE 终态与完整 Response 对象一致、arguments.done 与终态函数参数完全一致、函数参数本地校验，以及认证头遮盖和单请求计数。未修改生产代码或用户设置，未运行全量测试；临时采集脚本已移除。
