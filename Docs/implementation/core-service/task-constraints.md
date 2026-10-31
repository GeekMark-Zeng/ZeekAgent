---
status: current
reviewed: 2026-10-31
---

# 用户任务约束与恢复

任务约束将真实用户对允许修改位置、禁止操作及目标修订的要求持久化。模型从原始输入提出约束解释，服务校验来源及结构；自然语言摘要、子 Agent 角色和工具输出不是新增授权依据。

`domain/task_constraints.py` 定义 `TaskConstraintState`、限制来源和写入范围。精确 `file` 与 `subtree` 选择器使用工作区相对路径，拒绝通配符、上级路径和别名；允许的效果区分 create、write、delete。多个限制取交集，禁止项优先，递归删除不能跨过子范围中的禁止项。

新增限制或释放限制必须有原用户证据，`release` 显式指定已有限制身份；`keep` 不授予写范围。含糊范围通过 `clarify` 提问，在待处理输入或问题未结算时不能写入。范围放宽仍不能超过会话权限、父级权限、文件归属或隔离边界。

普通首轮任务可在本地能力与基线准备期间预先运行同一可信输入分析，但预备结果不改变约束状态。`IntentStage.analyze()` 仍在原生图的 intent 边界校验输入与配置摘要，经原 `apply_scope()` 接纳；澄清也只发生在图内。新的用户输入或约束修订使旧预备结果失效。原检查点只可复用完全匹配、尚未接纳的分析回执，不能从项目内容、工具结果或子 Agent 消息取得新增授权；条件及耗时口径见[启动等待与安全并行准备](agent-efficiency.md#启动等待与安全并行准备)。

## 提问后的原工具恢复

任务约束提问使用原生中断并保存问题与输入序列。用户回答后，先处理尚未采用的约束，再继续原工具调用及原检查点；不能把回答当作替代工具目标，也不能覆盖原工作流节点结果。

MCP 与 workflow 恢复同样复用原操作身份、输入、冻结目录和已提交回执。已完成操作不因补充回答再次执行，未知效果先核对。参数修复只修复未执行的无效调用，报告修复不重新运行命令或写文件。

## 运行内引导和子任务

`steer` 由主模型理解并自然回应；重大变更记录新目标、被取代决策和验收修订。对子任务的影响按合同、代次和依赖处理，旧输入不能继续冒充新目标的证据。发布每个未完成文件前重新检查实时授权，已成功发布仍保留回执。

子 Agent 的 `read_paths`、`writable_paths` 和显式产物输入只能缩小准入范围，不能解除父级限制。主 Agent 可明确修订任务合同并恢复原负责人；越过既有文件归属需要受控接管，不能仅改提示词。

关联说明：[目标修订](steering-revision.md)、[多 Agent 边界](multi-agent-boundaries.md)、[工具合同](tool-contracts.md)、[完整图恢复](create-zeek-agent.md)。源码入口为 [agent/runtime/task_constraint_intent.py](../../../CoreService/src/modules/agent/internal/runtime/task_constraint_intent.py)、`task_constraint_paths.py`、`task_constraint_references.py` 与 [storage/persistence/task_constraints.py](../../../CoreService/src/modules/storage/internal/persistence/task_constraints.py)。
