---
status: expired
reviewed: 2026-10-17
---

# 协作路线按并行收益选择：2026-10-17

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

## 问题与用户决定

`run_ddffd124b3f44f04a200b6cb5ce050b9` 的意图分类为 moderate，主 Agent 为新小游戏申请 direct／simple_unit，因原实现只允许 simple 使用此例外而被拒绝；之后它已经自行调用 architect，运行当时没有因此终止。原规则的问题是把复杂度分类变成协作的硬条件，且未把实际分类和可纠正操作明确告知模型。

用户确认：不能仅凭复杂度强制启动子 Agent。主 Agent 应按实际并行收益选路线，依据不足时再调用 architect，允许有充分依据的直接开发，禁止用自己选择的单文件布局作为绕过协作的理由；保留文件归属、隔离及验证规则。

## 实现边界

- `ParallelAssessment` 记录候选工作、精确相对路径、真实产物依赖、事实依据、关键路径收益、交接成本和未解问题。新增和已有工程均可选择 direct；已明确的模块方案也无需先调用 architect。
- 结构校验拒绝循环、缺失依赖、矛盾收益、未知结论和仅有文件布局的依据。自然语言判断仍属于主 Agent／architect 的工程判断；没有增加一个额外“路线审核模型”，也不宣称字段齐全即可证明策略最优。
- 实际模型请求附带当前服务路线政策和意图分类。拒绝反馈保留具体原因、允许路线和操作；不再要求把 moderate／complex 强行转换为模块协作。
- accepted architect 可以支持空项目直接开发；simple 快路径保留。直接路线重评保存历史及已完成操作，不修改检查点图节点；已有非主 Agent 文件负责人不能被 direct 覆盖。
- 路线元数据不会绕过任务约束、会话权限、命令隔离、模块交付或正式验证。增量复验和审查收尾规则沿用上一批实现。

具体字段及模型调用规则见[模块设计与准入](../../implementation/core-service/module-verification.md#设计与准入)，工具反馈见[工具合同](../../../implementation/core-service/tool-contracts.md)。

## 验证与交付

先增加回归测试并确认旧实现失败，再完成修改。去重后 **160 个定向测试场景全部通过**，包括：

- simple／moderate／complex 均可依据收益选择 direct；新项目的已接受 architect 结论可支持 direct；有清晰候选并行工作的主 Agent 可直接选择 modules。
- 未知收益、循环／缺失依赖、单文件布局理由及矛盾结论返回可纠正反馈；相对文件越界被拒绝。
- 路线重评保留原记录与进度，不能夺取已有 developer 文件；原有模块验收计划不被 direct 删除。
- 实际模型请求包含当前分类与服务政策，确定性原生图完成 moderate → direct → 文件写入，没有额外架构调用。
- 原有模块并行图、任务约束和命令隔离、模块工具权限、异步验证与工具示例回归通过。

相关 4 个生产模块的严格类型检查及 Ruff／格式检查通过。文档索引覆盖 194 个源文档且链接有效。受限终端中的一个原生文件效果测试进入 recovery_required，使用正常 Windows 进程并在独立测试目录重跑后通过，没有放宽生产权限。未运行不相关的完整套件。

原始证据集中保存在 `.dev/studio-client/reports/collaboration-benefit-tests.json`、`collaboration-benefit-*.xml` 和对应构建日志，不将临时脚本留在源码目录。最终 debug 客户端重新构建成功，**4 个运行时打包测试通过**，包括最终构建副本与当前全部 CoreService Python 源码的一致性。构建前后开发数据库（含 WAL）及小游戏项目文件 SHA-256 一致，数据库仍为 current-6；没有重置或恢复旧任务。

2026-10-17 17:56:12（UTC+8）启动验收：客户端响应正常，服务健康为 `ok`、存储为 `ready`、诊断为空；运行服务的默认 UltraBuild 已包含按实际并行收益决策的新提示词和 `record_collaboration_route` 工具。更新过程没有发起模型任务。构建及启动证据见 `.dev/studio-client/reports/collaboration-benefit-build.json` 和 `collaboration-benefit-activation.json`。

本轮不通过重跑完整小游戏衡量提速，不重置开发数据库或改变工作区项目文件。
