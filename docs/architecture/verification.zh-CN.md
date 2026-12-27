---
status: current
reviewed: 2026-12-27
---

# 什么结果可以算作通过

[English](verification.md) · [使用手册](../README.zh-CN.md)

先看任务启动时固定的执行策略。新建[极简任务](execution.zh-CN.md)在 Agent 作答、宿主核对完待处理操作后即可结束。`not_required` 表示未进入正式验收。标准模式按策略进入验收，Goal 使用标准模式并保留独立复核。

| 记录 | 含义 |
| --- | --- |
| 执行结束 | 运行已结束，还需要查看交付内容和限制。 |
| 通过 | 这项要求的证据与当前输入、授权相符。 |
| 失败 | 实际观察到的结果与要求矛盾。 |
| 受阻 | 缺少观察结果或获准使用的前置条件。 |
| 失效 | 证据对应的输入或复核边界已经改变。 |

## 从原文追踪到负责人

[要求解析](../../core/verification/native/src/requirements.rs)保留用户原文并分配具体验收项。报告可引用唯一的要求编号或原文片段。联合任务允许一名负责人和多个参与者。服务同时核对来源、文件摘要、权限边界、执行代次、执行主体和复核版本。

~~~mermaid
flowchart TD
  A[用户原文] --> S[获准使用的快照]
  S --> R{用户要求是什么}
  R -->|阅读或解释| Q[读取原文并引用准确片段]
  R -->|执行| T[观察具名测试或浏览器断言]
  Q --> G[核对证据来源和身份]
  T --> G
  G -->|证据成立| P[单项通过]
  G -->|产品缺陷| F[保留失败并按权限返修]
  G -->|缺少证据| M[补齐缺失检查]
  G -->|输入变化| N[重新绑定快照]
~~~

有明确要求的只读任务仍按原策略验收。复核员必须使用自己实际读取的文件。[引文定位](../../core/verification/native/src/inspection.rs)会匹配连续原文，提供起始行时还会核对行号。相互矛盾的引用、已改动的内容和手写行号不能代替读取证据。

## 命令与浏览器检查

| 证据 | 核对内容 |
| --- | --- |
| [测试回执](../../core/verification/native/src/command.rs) | 已声明的输入集合、程序、参数、成功结果、输出完整性和对应源码里的具名断言。 |
| [Node 测试](../../core/verification/native/src/javascript.rs) | 测试注册、断言可达性、辅助函数的作用域。被遮蔽的名称和不可达的启动语句不能提供重启证据。 |
| [命令行启动](../../core/verification/native/src/requirements/observed.rs) | 预期入口、实际程序、参数与授权工作目录。辅助文件或基准脚本不能替代产品入口。 |
| [浏览器](../../core/verification/native/src/browser.rs) | 已配对宿主、固定文件、目标视口和实际步骤。触摸要求需要触摸动作，恢复要求需要看到恢复后的指定状态。 |
| [测试变更](../../core/verification/native/src/regression.rs) | 替代测试必须保留原测试覆盖的行为。删除时需要核对当前替代证据或记录原因并复核。 |

例如，分别命名的日期边界测试和无效日期测试能提供两条不同的观察。重复执行同一个具名测试仍只算一条。持久化要求需要相关测试重新启动实际入口。[带键重试](../../core/verification/native/src/requirements/retries.rs)分别检查成功和业务拒绝后的行为。要求命令行入口时，两种场景各自都要启动真实 CLI 至少两次。

### 第一次复核之前

在允许写入且启用自动验证的标准和 Goal 任务中，用户明确要求开发或测试数据行为时，开发者可在第一次编辑前看到简短的[测试计划](../../adapters/storage/native/src/verification/readiness.rs)。计划和复核使用[同一套覆盖规则](../../core/verification/native/src/requirements.rs)，区分需要单独证明的行为和仅在特定数据模型下适用的检查。计划不会生成验收结果、授予文件访问权或触发额外的模型调用。浏览器和持久化要求最终以实际快照为准。普通聊天和极简模式不加入这份计划。

[准备度检查](../../adapters/storage/native/src/verification/readiness.rs)仅适用于满足条件的自动验收和当前可写的测试。服务为可信命令回执建立一次有上限的索引，合并提示失败后的状态变化、重复启动和独立测试数量等缺口。估计最低执行数量时排除允许通过检查源码来判断适用性的维度，正式复核仍会判定源码检查是否成立。提醒只发一次，不计为通过，也不消耗复核轮次。

复核员收到准确的要求、覆盖维度和可用的[短引用](../../core/verification/native/src/references.rs)。哪些要求必须有两条不同断言，由同一套[判定逻辑](../../core/verification/native/src/assessment.rs)确定。服务先还原完整引用，再校验[报告结构](../../contracts/schemas/verification-report.schema.json)和有效证据。已删除文件按[原始归属](../../core/verification/native/src/removals.rs)核对，观察结果不能悄悄改绑到另一项要求。

### 缺口怎样处理

上一轮复核受阻，且系统按原有规则安排了第二次独立复核时，新复核者可以看到[证据缺口](../../adapters/storage/native/src/verification/feedback.rs)。服务端先核对本次准入、父任务、运行代次、输入、权限、变更、环境和冻结文件。传递的内容限于已知问题类型、当前覆盖项和缺少绑定的原文标签。复核者仍须独立查看当前资料并给出完整判断。上一轮的回答、私有笔记和断言引用不会传入，复核次数保持不变。

| 缺口 | 后续处理 |
| --- | --- |
| 证据有效但缺引用 | 在同一快照补全引用。 |
| 还没执行所需检查 | 权限允许时只补缺失检查。 |
| 有可复现的产品缺陷 | 保留失败记录，按策略要求返修。 |
| 结果未知、输入变化或授权撤回 | 停止使用相关证据，先核对。 |
| 复核轮次已用完 | 按[收尾决策](../../core/verification/native/src/decision.rs)列出未解决项，缺少证明的项目继续保留。 |

[复核宿主](../../apps/server/src/review.rs)将每项动作绑定到输入快照和决策。恢复检查点不会重置可用轮次。已确认的失败优先于缺少引用。

## 耗时基准

将固定种子的基准与日常测试分开运行，输出种子、操作次数和数值结果。[测量选择器](../../core/verification/native/src/measurement.rs)核对调用归属、输入清单、命令、环境和有效执行边界。全部匹配且策略允许时，普通取证可复用已有测量。原耗时必须同时满足新旧时限。Goal 复核和明确要求重测的情况另行判定。

测量结果不能单独替代行为断言。`reused_measurement=true` 与 `new_process_started=false` 同时出现时，所引用的原进程只计一次。文件变化、种子变化、输出不完整或明确要求重新测量都可能需要新进程。

## 自主测试和进展

极简模式在源码结构和实际结果支持时，可以提供[输入示例](../../core/verification/native/src/advice/)及[已运行命令的反馈](../../core/runtime/src/shortcuts/feedback.rs)。Agent 自己决定是否使用。生成这些提示不会执行代码或启动独立复核。

[工作区阶段进展](../../adapters/storage/native/src/hyper/notices.rs)和[结果汇报](../../adapters/storage/native/src/hyper/reports.rs)来自执行记录。实际进展可以先于正式验收出现。对比各模式时，应分别记录产物检查、原始判定和后续处理的成本。

[真实任务结果](../verification/results.zh-CN.md) · [工具权限](tools.zh-CN.md) · [查看结果](../guides/review.zh-CN.md)
