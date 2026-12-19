---
status: current
reviewed: 2026-12-19
---

# 执行与上下文

[English](execution.md) · [使用手册](../README.zh-CN.md)

~~~mermaid
flowchart LR
  A[识别意图] --> B[组装上下文]
  B --> C[执行]
  C --> D[核验]
  D -->|缺证| C
  D -->|发现缺陷| E[修正]
  E --> D
  D --> F[答复结果与限制]
~~~

### 两个独立选择

| 选择 | 影响 |
| --- | --- |
| 标准执行 | 提供较完整的工具，在授权范围内可以委派开发子任务 |
| 极简执行 `sim` | 单个开发 Agent，缩短工具定义，使用本地引用，让模型自主整理上下文 |
| 普通验收 | 根据明确要求及适用风险核对结果 |
| Goal 验收 | 跨轮跟踪验收条件，保留必要的独立复核 |

HyperAgent 负责跨工作区协调，执行模式作用于工作区任务。单个开发者仍可配合独立复核者。跟进保持原任务范围。

### 执行边界

[内核](../../CoreService/src/modules/agent/internal/kernel/lifecycle.py)负责代次、等待、停止与收尾。它把单步执行交给[引擎适配器](../../CoreService/src/modules/agent/internal/engines/langgraph/)。[标准与极简策略](../../CoreService/src/modules/agent/internal/harnesses/)从已经授权的工具中选择候选项。两者共用[验收入口](../../CoreService/src/modules/agent/internal/verification/assembly.py)，工具选择不能授予新权限。

当前两种模式仍使用 LangGraph，保留原图节点、消息和检查点格式。工具中间件、上下文和存储仍有框架依赖。切换引擎需要针对这些接口逐项适配。

### 模型看到了什么

请求组合当前角色、任务、获准能力、保留的对话和已观察到的结果。极简模式可提供 `read`、`write`、`edit`、`run` 和 `search_tools`，实际集合取决于工作区及权限。受管工单还可能获得 `report_to_coordinator`。支持时可按需发现 `manage_context` 等工具。

文件版本短引用只在当前请求已核对的文件结果中解析。过期或歧义引用不能授权编辑。较大的工具输出可通过获准的产物重新读取。缩短模型视图时保留持久历史和验收证据。模型窗口容量与实际用量分开统计。

### 中断与继续

追加指令可能改变任务修订。重新核对假设，保留已完成操作的回执。恢复前先核对未完成操作，再从匹配的运行代次和检查点继续。结果未知的操作保留待核状态。

[运行时代码](../../CoreService/src/modules/agent/internal/) · [工具权限](tools.zh-CN.md)
