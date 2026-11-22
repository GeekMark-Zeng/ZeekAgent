---
status: current
reviewed: 2026-11-22
---

# 本地模型输出速率

Studio 在底部上下文 Token 数右侧显示输出速率，单位为 `tok/s`，保留一位小数。它跟随当前打开的主 Agent／子 Agent 会话，不把并行子 Agent 的吞吐混入主 Agent。

## 统计口径

| 状态 | 数值含义 |
|---|---|
| 运行、等待或暂停中 | 最近 3 秒接收到的模型输出 Token 估算值 ÷ 3 秒，每秒读取一次 |
| 已成功、失败或取消 | 本次 Run 中选定 Agent 的总输出 Token ÷ 模型调用总耗时 |
| 尚无测量、测量不完整或读取失败 | `— tok/s`，不能将缺失数据当作零速率 |

模型调用耗时包含客户端观测到的首个输出等待、流式传输与调用生命周期，不包含调用之间的工具执行、等待用户或任务暂停时间。多个调用以总 Token 除以总时长加权，不能直接平均各次调用的 `tok/s`。这是客户端观测指标，不代表服务商 GPU 的纯推理速度，也不是整个任务的完成效率。

实时值始终标记 `≈`：按收到的正文、公开流式思考和工具参数的 UTF-8 字节数除以 4 估算 Token。不同模型、语言和内容存在偏差；不会把一次回调或一个数据块当作一个 Token，不下载分词器，也不额外调用模型。未输出的数据、隐藏思考和加密状态不能凭空估算。停止收到内容后，3 秒窗口内逐步衰减为零。

结束时优先采用服务商 `usage_metadata.output_tokens`，其口径可能包含未公开的思考 Token；没有服务商用量但有已观察输出时使用本地估算并保留 `≈`。完全没有用量和输出时保持未知。若某次调用因服务中断而缺少测量汇总，最终平均值不以其他调用的局部平均冒充完整结果。非流式调用不能提供实测首个输出延迟。

## Agent、重试与恢复

默认范围是当前 Run 的根 Invocation，跨该 Run 的 generation 汇总，排除子 Invocation。打开子 Agent 时按其 Invocation 单独读取；接口拒绝把另一个 Run 的 Invocation 混入当前任务。

采样按模型 Attempt 隔离，模型重试的实际输出与耗时分别记录。历史图状态、已持久化消息、工具收据或检查点回放不是新输出，不参加实时计数。从同一 Run 的检查点继续时，已有 Attempt 汇总保留，新模型调用追加自己的测量。明确重新执行创建的新 Run 独立统计。

## 采集与存储

- 在 `ModelObserver` 的原生 `on_stream_event`／流式回调中采集，早于消息批处理和前端渲染；同一次调用只采用一种流式事件协议。
- 内存按 Agent 维护 250ms 计数桶，只保留最近约 3 秒。测量对象仅保存字节计数、时间和块长度，不保存第二份输出正文；结束块的完整快照按已接收长度去重。
- 首个有效输出延迟和首个正文延迟分别记录，单调时钟用于时长，UTC 用于采样时间。
- 模型调用结束、失败或取消时，将 `output_performance` 写入原有 Attempt 快照的同一次终结事务。没有新增流式日志表、逐片段测速事件或周期性写库。
- 实时 GET 读取内存计数，只核对 Run 和 Invocation 身份；终态 GET 才读取持久 Attempt 汇总。服务重启后可以读取完整终态平均值，不从历史片段倒推速率。
- 客户端经 TypeScript HTTP 桥每秒读取一次；终态停止轮询。切换会话、Agent 或连接后清除显示关联，过期实时样本不继续展示。

公开接口：`GET /api/v1/runs/{run_id}/output-rate?invocation_id=...`，返回 `Cache-Control: no-store`。`OutputRate` 的总量、总模型时长及调用次数用于终态平均；实时响应不扫描历史调用来填写这些汇总字段。完整字段以[当前机器契约](../../reference/api/openapi/openapi.json)为准；输出速度不等于上下文窗口或累计计费用量。

## 原生 OpenAI Chat 首次结构化请求

支持结构化输出的原生 OpenAI Chat 路由会用到 SDK 按需加载的流式接口。三个 Windows 进程并发运行同一工单时，临时采样发现首次调用在服务事件循环中同步导入了 SDK 模块。任务受理后，现在可以在等待工作副本或执行名额时预加载对应模块。适配器也会在后台线程解析当前客户端的流式接口，随后通过正常的授权传输发送请求。独立 SDK 仍在各自的工作进程加载。

普通会话的第一条消息和 HyperAgent 派工创建的第一轮执行，也会在提交成功后预加载冻结路由对应的本地模块。把 worker 挡在领取前，可以观察到两条路径均已准备适配器，项目模型请求仍为零。一次六进程备份还原回归中，旧路径打开主模型用了 2,218–2,735 ms，三个样本都超过原 10 秒等待期限。补齐首轮预加载、让测试按提交事件读取状态后，三个样本的主模型打开耗时为 1,000–1,110 ms，从创建 Run 到成功结束为 6.886–6.928 秒。文件写入、验收回执和还原后的隔离核验均保留。[首轮受理回归](../../../CoreService/tests/api/test_first_turn_preparation.py) · [还原核对](../../../CoreService/tests/api/test_hyperagent_restore_tasks.py)

在同一用例、三个独立进程和本地模拟传输下，从首个工作区模型调用开始回调至首个输出回调，修复前为 1.420–1.459 秒，修复后为 0.076–0.091 秒。该区间衡量本地冷请求的等待。任务总耗时还包括提前进行的准备工作和正式验收。[事件循环与协议回归](../../../CoreService/tests/integrations/test_models.py)

## 思考条目与历史兼容

轨迹的思考条目现显示实际后续动作，不采集或显示逐块思考时长。此前首末思考输出片段的观测区间不能精确代表模型内部计算，且单片段／非流式无法形成有效测量，因此已删除专用采集、合并、前端解析、计时翻译及测试；这里的 `tok/s`、Attempt 模型调用测量和阶段耗时不受这次调整影响。

既有历史消息及检查点不重写。`delivery_publication.reply_payload` 只为历史交付比对保留对已退役 `reasoning_timing` 字段的忽略规则，不再产生新观测；正文、其余元数据、调用／任务身份和来源继续严格核对。这样原来已完成的操作仍可安全复用，不会因移除计时而重复执行或阻断恢复。[消息流回归](../../../CoreService/tests/api/test_execution.py)核对新事件不再输出该字段，[交付复用回归](../../../CoreService/tests/runtime/test_saved_reply_publication.py)同时覆盖旧元数据恢复、重复发布和其他内容冲突。

客户端常驻投影剔除思考正文及其 data，包括旧计时数据。摘要只读取已加载的块类型和工具名，全文继续按需读取。无需数据库变更或清理开发数据。

## 实现入口与验证

| 入口 | 职责 |
|---|---|
| [output_measurement.py](../../../CoreService/src/modules/execution/internal/runtime/output_measurement.py) | 有界内存窗口、块计数及调用计时 |
| [model_observer.py](../../../CoreService/src/modules/execution/internal/runtime/model_observer.py) | 原生回调与成功／失败／取消边界 |
| [output_rates.py](../../../CoreService/src/modules/execution/internal/application/output_rates.py) | Agent 范围校验及实时／平均投影 |
| [OutputRateStatus.tsx](../../../StudioClient/src/features/conversation/OutputRateStatus.tsx) | 状态栏显示和轮询生命周期 |
| [test_output_rates.py](../../../CoreService/tests/runtime/test_output_rates.py) | 协议、平均口径、取消、未知值和跨 Run 隔离 |

验证使用替身 Provider 验证 Chat、Responses、Anthropic 三种真实协议转换路径，覆盖实时衰减、首个输出计时、正文／思考／工具参数去重、Provider 用量修正、主子隔离、加权平均、取消和缺失测量。客户端验证按秒刷新、结束停止刷新、晚到响应隔离，以及指标紧邻上下文并随 Agent 切换。它不构成真实 Provider 速度或任务质量的基准测评。
