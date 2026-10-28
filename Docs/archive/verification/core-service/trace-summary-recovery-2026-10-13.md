---
status: expired
reviewed: 2026-10-13
---

# 会话轨迹、上下文误压缩与摘要恢复验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本记录对应 2026-10-13 用户报告的三项问题及后续“为何过早压缩”的追问，属于该批次证据。当前规则见[会话与轨迹](../../../implementation/studio-client/panels-and-trace.md)和[上下文与存储](../../implementation/core-service/context-and-storage.md)。

后续状态：本批保留的固定 65,536 Token 软目标已在用户确认后取消。当前按实际模型窗口与输出预留计算，见[动态压缩验证](model-window-compression-2026-10-13.md)；下文保留本次事故发生时的数值。

## 真实运行证据

只读查询正在运行的本地 CoreService HTTP API，没有向模型发送新的任务，也没有重置、修改开发数据库。

- Run `run_0ab3dfb33a98436cb6f45cdbb1081259` 从 22:30:54 到 22:40:37 失败，三个写文件工具已有成功回执。
- 主 Agent 的 147 字符正文与三个工具调用在同一条消息。轨迹按块显示正文，而会话投影将其当作工具说明折叠，造成“轨迹有回答，会话没有”的差异。
- 第一条空白组装属于 `IntentDecision`；最后四条属于 `ConversationSummary`。组装数据存在，只因前端摘要仅拼接技能/工具名而显示为空。
- 主模型共享窗口为 1,000,000 Token，输出预留 384,000，实际可用输入额度 616,000；UltraBuild 的软工作目标是 65,536，默认触发比例 85%。
- 某次主模型调用本地估算 52,792 Token，Provider 输入 usage 为 9,733。之前两条消息分别保存 166,312 和 110,022 字符的 reasoning；内置 Responses `store=false` 不重发未加密 reasoning，旧估算/压缩却仍包含这些块。
- 首段摘要成功；后一段连续三次使用相同 2,048 输出预算，Provider 均报告 `status=incomplete / max_output_tokens`，最后一次正文长度为 0。旧错误映射未识别这一 Responses 标记，显示为笼统结构化失败。
- 重试来自框架 SummarizationMiddleware 对摘要适配模型的通用 `with_retry()`，并非子 Agent 反复执行开发任务。主模型前两次长输出本身约耗时 243 秒和 254 秒；本批不能承诺消除模型自身的长时间推理。

## 修复及保护边界

1. 会话只折叠工具细节，所有公开正文可见；分组不改写规范消息，所以不会给工具交换凭空开放分叉。
2. Context 组装行显示用途、来源消息数量、输入估算、已观测工具和技能，详情展示预算与诊断。工具参数未观测不等于 0 个工具；没有模型数据不填假 Token。
3. 内置无状态 Responses 历史在估算/摘要前移除不会重发的未加密 reasoning，保留加密状态，不修改原始消息记录。其他协议和 SDK 托管通道维持原路径。
4. 摘要保留严格 Schema，最多初次调用加一次格式修复；修复只保留摘要格式工具及原始输入，不提高冻结预算，不开放执行工具。框架不再叠加三遍完整重试。
5. 自动压缩仍失败且原输入能容纳时，保留原文继续，并将按模型隔离的重试增长阈值写入检查点。超过真实输入额度时明确阻止；权限或取消等其他错误不会被当作可忽略的格式错误。
6. 本批未更改软工作目标数值、自动任务约束、子任务文件归属及隔离规则；未增加数据库格式、公开 API 字段或旧格式兼容层。

## 验证

- 红灯复现：混合消息正文消失、组装空白、Responses 截断错误分类、框架重复三次重试、非加密历史推理误触发摘要、格式失败中断本可继续的任务。
- 定向覆盖：`compact-conversation`、`conversation-activity`、`conversation-timeline`、`message-actions`、`trace-model`、`trace-panel`；验证正文单次出现、工具仍折叠配对、正确消息身份及不开放错误分叉。
- 服务端覆盖：`test_native_summary`、`test_summary_runner`、`test_automatic_compression`、`test_reasoning_projection`、`test_failure_diagnostics`、`test_model_contract_diagnostics`、`test_report_format_context`、`test_verification_report_repair`。摘要成功/失败、原始历史、检查点退避、硬容量、权限传播及验证回执边界通过。
- 部分既有用例的模型替身仍假定首次调用是开发执行，未响应上轮新增的任务约束意图判断。本批补齐这些测试替身的合法结构化响应后，仅重跑失败文件；未通过禁用生产约束来绕过测试。
- Ruff、TypeScript、中文文案检查、Vite 生产构建通过。Mypy 检查 636 个源码文件，修正一文件的两处类型问题后定向复查通过。保留既有 Vite 大块体积提示。
- 摘要复用及回放另外 19 项回归通过。内置服务重新打包，4 项 Sidecar 检查通过；620 个 Python 源模块与分发包逐文件哈希一致，`sourceHash=13d198fa6a55e594ce756b11497d1bee006f4bff4e4dcf67ec0fc66eddcb8e14`。

未运行整个项目全量测试；未调用真实 Provider 重新执行小游戏，未将替身测试当作模型语义/耗时保证。未重建 NSIS 安装程序，当前正在运行的进程需要重建重启后才使用新的服务代码。

框架接口核对参考 [LangChain ToolStrategy 官方说明](https://reference.langchain.com/python/langchain/agents/structured_output/ToolStrategy)；具体重试和无状态序列化行为以本项目锁定依赖源码为准。
