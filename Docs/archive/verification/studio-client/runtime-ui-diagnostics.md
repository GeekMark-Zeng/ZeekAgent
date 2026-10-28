---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 运行界面与失败诊断（2026-09-19）

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

## 指定 Run 的失败原因

对象：`run_8ca6a49cf4ca40edabc73ad886743333`。只读检查已关闭 Sidecar 的持久数据库、事件、执行记录及检查点错误，没有启动真实用户 profile、重试任务或更改配置。

- 运行从北京时间 21:06:16 持续至 21:11:53。Context、Intent、Execute 已完成；主任务在 Verify 阶段失败，验证子 Agent 为 `builtin:tester`。
- 根检查点、Verify 子图及 test_one 子图的 `__error__` 保存了相同的 `StructuredOutputValidationError`：模型原生结构化输出不能解析为合法 JSON，解析器报 `Expecting value: line 1 column 1 (char 0)`。
- 服务端普通异常路径仅持久化并返回 `Graph execution failed.`，Attempt 的公开诊断也较泛化。因此客户端正常 API 读回的失败卡片无法恢复完整内部异常；本报告的具体原因来自本次只读检查点诊断。
- 冻结配置中的 `deepseek-v4.1-flash` 声明了 `structured_output=true` 和 `tool_calling=true`。服务端在两者都为 true 时优先采用原生结构化输出策略。这一次响应不满足要求，不足以断言该模型的所有请求都不支持结构化输出；需要核对当前接入的严格 JSON Schema 支持，或选择兼容的验证模型。

另有多次 `run_shell` 失败，原始工具错误是 `Native shell exceeds the current tool or filesystem ceiling.`。该 Run 使用 `trusted_local`，Agent 权限上限为 `workspace_full`；服务端原生非隔离 Shell 要求 `full`，因此即使允许工具列表包含 run_shell，也会被拒绝。这是权限边界，不是 Python／PowerShell 不存在；换 Shell 不会改变该上限。

本次没有放宽权限、改写模型能力声明或修改 CoreService。公开 API 若需要更具体的图异常，仍需由服务端提供相应诊断字段。

## 客户端改动

- 模型能力标签与测试按钮分开，实际间距 14px；卡片圆角和内边距统一，Token 行支持换行。
- 对话隐藏 reasoning 正文；运行投影只保留思考标记，首次思考触发界面更新，后续同一块的片段不反复发布。快照及最终消息读回同样移除显示投影中的思考正文，服务端历史保持不变。
- 文本和工具参数流式增量按 50ms 合并界面通知；终态、审批、问题、阶段等事件立即发布，原有顺序和去重规则保留。卸载／断开时清理延迟通知。
- 稳定 Markdown 子组件、缓存代码高亮并复用未变的历史消息；新的文字不会反复卸载已显示的代码块。工具详情默认收起，展开时才构建高亮内容。
- 输入区上方显示运行状态；思考时显示 Thinking 动画，排队、等待审批、等待答复、暂停、停止分别显示实际状态。减弱动画偏好会停用动画。
- 工具卡片区分调用和结果，显示语义图标、状态及摘要。失败文字直接可见；展开后保留完整文本、参数与元数据。工具结果不再使用用户头像。
- 页面渲染异常由局部错误界面接住，保留侧栏和导航，支持重新打开并查看具体错误。它不改变任务的运行状态或发起自动重试。

## 验证与边界

六项回归先失败后修复。完整前端检查一次：343 项中 330 项通过，13 项因旧测试夹具缺少桌面探测 mock 或 working copy 的 ready 状态而失败；更新夹具后只重跑这 13 项，全部通过。后加的两项页面恢复与一项快照裁剪回归也通过，本批共 346 个不同用例通过。

隔离浏览器夹具复用正式 App、Dockview、消息组件和 RunProjection，加载长代码历史并产生 119,500 条模拟增量，累计 449 次通知。运行中反复在 980×620 与 1280×720 布局间切换，进入设置及模型页均可操作，浏览器错误日志为空。深浅主题、中文新增文案、工具展开及模型间距检查完成。夹具使用独立 Vite cacheDir，避免影响用户桌面开发服务；临时页面、服务和文件已清理。

类型检查、725 项静态中文文案检查、TypeScript／Vite、Rust release 与 NSIS 构建通过。没有重复全量 Rust 或 CoreService 测试，服务协议和实现未改动。

用户当时的设置错误页没有具体报错文本，本次未复现该错误页，也未新增原生 Windows 最大化／还原的自动化验收。已修复有证据的高频渲染和代码块重建问题；浏览器压力结果不能等同于已经确认所有原生窗口问题消失。

## 2026-09-19：Build 被内部规划提示误导

用户截图对应 session_4149a252dc8c42c7b7c094518e9ae636。只读检查停止后的数据库确认，两次 Run 的 mode 与 agent_binding.policy_mode 均为 build，IntentDecision.intent=code_change。planner 固定注入 system_prompt("plan")，错误要求等待用户切换 Build；现已在 CoreService 修正，不修改权限上限或任务路由。

run_d91992d032184617bc4e7cce108f4615 最终 cancelled；run_29a1235fa55b4b4e869c05eccab770e0 在规划 completed 后 execute started，服务关闭时变为 recovery_required（version 72）。助手规划回复不是 Run 终态，不能由客户端猜测“已经停止”。

.plan/snake-game.md 两轮均有成功写入回执，最新 after_file_artifact_id=artifact_31696a1992f24c0bbad20fbf02154352，实际文件为7950字节。位于 core-dev/workspaces/<workspace>/copies/<copy>/<attempt>/.plan/snake-game.md，原项目尚未应用变更。S47 在界面提供公开 Artifact 预览/下载入口；没有自动合入原目录、修改用户计划、放开 shell 权限或恢复历史 Run。

## 2026-09-19：run_e895818b5e5a4f1580fa52ce2cfaa379 的意图分析失败

公共API显示status=failed/version=11，Context完成，Intent失败，尚未进入本轮规划与执行。检查点错误为StructuredOutputValidationError：response_format未取得可解析JSON。意图调用使用模型deepseek-v4.1-flash，冻结pipeline.intent_max_output_tokens=512，模型自身max_output_tokens=384000；独立阶段上限仍取512。Provider回报input=1138/output=512/total=1650，公开输出仅一个2525字符的reasoning块，没有text JSON。没有用异常字符串或模型内部内容作为客户端的新依赖。

用户配置未显式指定pipeline。rc.71改用4096默认并保持其他上限，错误通过公开Run/阶段/Attempt解释类别与阶段预算；旧失败记录不会追溯重写。升级后新一轮重新冻结预算；不能用恢复旧Run假定已经增大额度。本次只读现场，没有取消/重发任务、修改配置或直接编辑数据库。
