---
status: current
reviewed: 2026-12-15
---

# 双模式执行与工作上下文

标准和极简共同使用现有执行图、工具代理、工作副本、验证器和检查点。用户决定给模型多少执行辅助。模型路线决定原生协议、能力、上下文容量与输出上限。普通或 Goal 决定验收策略。权限与隔离始终由服务端校验。这四项可以分别设置。

## 模式何时生效

[执行策略](../../../CoreService/src/domain/harness.py)随新开发任务冻结。优先采用草稿的明确选择，然后依次读取目标工作区、用户和产品默认值。产品默认为标准。界面展示选择的来源。清除工作区覆盖会恢复继承，撤销草稿选择只影响本次草稿。

工作区输入框提供模式按钮。HyperAgent 在输入框旁的任务设置中提供工作区执行模式。单独输入 `/sim` 或 `/standard` 只更新当前草稿。与任务同发时，客户端只去掉开头的命令与一个分隔符。引用、缩进代码、路径和正文中的同名片段保持原文。

普通交流、澄清、跟进与恢复不消耗下一项新任务的临时选择。对同一目标明确指定的模式随各张新工单下发，没有指定的工单首次派发时各自解析默认值。已派发的工单沿用自己的冻结模式。详见[协调与交接](../../implementation/core-service/hyperagent.md)。

## 一次模型请求

- [提示装配](../../../CoreService/src/modules/agent/internal/runtime/prompt_composer.py)保留用户要求、工作区规则、权限及交付边界。只有审核过的内置指令可以映射到精简模板。自定义内容与其他版本的冻结指令原样保留。
- [简单路径](../../../CoreService/src/modules/agent/internal/runtime/direct_intent.py)只处理确定的单一请求。两种模式均可直接解释上一条答复、只读分析一个明确文本文件。极简还能处理特定自我介绍问题和受限的字面替换。文件问题只提供读取与上下文工具。页面文案变更仍生成渲染要求。附加条件、敏感操作、Goal、委托任务和强制意图分析继续走对应检查。
- [工具选择](../../../CoreService/src/modules/agent/internal/runtime/tool_selection.py)从已经通过策略和权限过滤的候选中选择。标准按任务预载常用能力，极简压缩启动集合，省去默认长期记忆、技能目录及自主委派。已明确要求的技能、必要委派与独立验收仍可执行。专用执行器按各自契约工作。
- 模型通过 `search_tools` 查找能力。明确加载后在下一次请求提供仍可用的声明。同一批中猜测出的工具调用没有执行资格。检查点保留原调用所属的工具视图。重新取得工具时再检查当前授权、工作区、输入版本和执行代次。
- [资源反馈](../../../CoreService/src/modules/context/internal/runtime/resource_feedback.py)在合适的调用位置提供简短观测。工具失败按具体原因返回处理线索。两者都沿用任务创建时选定的模式和模型能力。

## 长任务的工作视图

[工作上下文](../../../CoreService/src/modules/context/internal/runtime/working_context.py)把一次原生工具调用与其完整回执配对，结合会话、任务、代次、调用主体、上下文版本与来源摘要识别记录。模型通过 `manage_context` 检查、归档、摘要、固定、解除固定或恢复同一作用域内的已结算记录。只有服务端签发的版本和完整来源能够生效。请求变更时整组验证，无法确认的历史修改不会覆盖原文。

[投影视图](../../../CoreService/src/modules/context/internal/runtime/working_projection.py)只影响本次请求。完成可核实的验证后，可以自动把较早的目录与检索结果替换为引用。更早的成功回合助手答复和已结束阶段的公开说明支持主动整理。用户要求、最近答复和原生续接信息不开放编辑。原工具调用、配对顺序、产物引用、重要失败以及未完成操作仍受保护。原生检查点保留原记录。模型写出的摘要只作为历史参考。容量不足时仍沿用[增量压缩与输入保护](../../implementation/core-service/context-compression.md)。

模型可从资源提示直接选取可整理的组，目录只带估算、分类和本次作用域的引用。上下文页可展开按来源统计的预计可整理量，查看已归档和保留的记录。记录只关联本次实际输入中已登记的版本，按原因各保留最多 12 个最近示例。展开才读取消息，版本、会话或摘要已经变化时不展示替代正文。历史版本没有该诊断时不会推测归档状态。

## 验收与计量

[证据索引](../../../CoreService/src/modules/agent/internal/runtime/evidence_index.py)仅缩短有唯一对应关系的引用。验证器仍核对当前输入、进程结果、测试名称、执行主体、浏览器步骤和业务断言。缺失、过期、跨域和矛盾证据不能自动补成通过。提交独立复核前的[证据检查](../../../CoreService/src/modules/agent/internal/runtime/evidence_readiness.py)对明显缺口给出一次有范围的反馈。它不能证明任意业务语义或替代独立测试。详见[验收策略](../../implementation/core-service/goal-verification.md)。

点击 Token 区域查看任务累计用量、主子任务和调用目的分项、最近一次执行输入和工作上下文。执行主体与用途是同一批请求的两种分组。按真实尝试去重，失败和中止保留，缺失的服务商分项显示未知。缓存和推理属于输入输出的子项。费用只使用可靠的服务商记录。当前窗口、单次请求估算和累计消耗三者分开。可用[只读统计工具](../../../CoreService/tools/export_run_metrics.py)按运行 ID 复核。

## 兼容与回退

数据库沿用 `current-26`。旧配置没有模式时保持原来的序列化与运行语义。不能识别的策略版本拒绝恢复。通过 `ZEEK_HARNESS_DISABLED` 按逗号分隔停用 `sim_harness`、`compact_prompts`、`dynamic_tools`、`working_context`、`resource_feedback`、`automatic_evidence_binding` 和 `simplified_execution`。新任务按服务能力决定入口，明确选择暂不可用的极简时告知用户。既有任务从已保存的策略继续，恢复不得重做已完成的操作。

[原始设计方案](../../archive/design/architecture/adaptive-harness-2026-12-14.md)记录取舍和量化目标。[阶段验证记录](../../archive/verification/shared/harness-2026-12-15.md)记录实测条件、结果和未达到的指标。近期整理、模型请求、证据归属和并发复查见[架构验证记录](../../archive/verification/shared/architecture-2026-12-15.md)。
