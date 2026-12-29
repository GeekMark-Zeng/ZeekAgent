---
status: current
reviewed: 2026-12-29
---

# 标准、Goal 与极简模式怎样执行

[English](execution.md) · [使用手册](../README.zh-CN.md)

同一句“修复重复导入，补测试并告诉我结果”，有三种收尾方式。**标准**允许 Agent 分工，按任务情况核验。**Goal** 还要求独立复核。**极简**由一个工作区 Agent 自己决定如何验证、修复和交付。三者都接受宿主的权限、隔离与恢复检查。

## 用一张表选模式

| 决策 | [标准](standard.zh-CN.md) | [标准 + Goal](verification.zh-CN.md) | [极简](minimal.zh-CN.md) |
| --- | --- | --- | --- |
| 适合 | 常规开发、需要分工的改动 | 多项要求逐条交付，需独立复核 | 让同一个 Agent 连续调查和动手 |
| 执行策略 `harness_mode` | `standard` | `standard` | `sim`，新任务 v3 |
| 验收策略 `verification_strategy` | `standard` | `goal` | `standard`，另按单 Agent 条件自主收尾 |
| 开发子任务 | 授权允许时可用 | 同标准 | 不可用 |
| 首次工具 | 文件、搜索、验证、上下文等具体工具 | 同标准 | 通常是 `read`、`write`、`edit`、`run`、`search_tools` 的可用子集 |
| 主动整理上下文 | 通常直接提供 `manage_context` | 同标准，复核有单独输入 | 按需发现并加载 `manage_context` |
| 独立复核 | 看原文要求、风险与证据 | 必须有独立判断才可通过 | 自主路径不启动 |
| 结束时怎样读结果 | 看本次是否要求验收及其判定 | 看未通过的原文要求和证据 | 核对答复、实际改动和执行回执，`not_required` 表示免正式验收 |

**HyperAgent 在这张表的上游。** 它选择对话、追问、跟进或派工。表格描述接单后的工作区。一个目标可以有多个工作区，每个极简工单仍由一个开发 Agent 执行。有关联依赖或多人共同举证的新工单采用标准模式。详见[派工和交接](coordination.zh-CN.md)。

## 同一个运行时，两条交付路径

~~~mermaid
flowchart TD
  M[模型请求] -->|提出操作| T[授权检查与工具执行]
  T -->|结果| M
  T <-->|需要决定| W[等待答复或批准]
  M -->|候选答复| F{需要核验}
  F -->|是| R[核对当前证据]
  R -->|获准补修| M
  R -->|判定| Z[结算前核对]
  F -->|否| Z
  Z -->|可交付| G[保存答复与状态]
  Z -->|效果未知| H[等待核对]
~~~

[运行时游标](../../core/runtime/src/state.rs)只记录下一步，由[服务宿主](../../apps/server/src/runtime/mod.rs)执行外部操作。以下状态属于一次执行内部，和侧栏的任务状态用途不同。

| 游标 | 发生的事 | 转移条件 |
| --- | --- | --- |
| `Model` | 用授权来源组装一次请求 | 有调用转 `Tools`，无调用产生候选答复 |
| `Tools` | 按模型返回的顺序核对调用签名，逐项保存回执 | 一组调用全部结算后回到 `Model` |
| `AwaitAnswer` | `ask_user` 保留待回答的问题 | 新输入与问题匹配后才接续 |
| `Review` | 核对证据，必要时安排独立复核 | 补测、修复或记录判定。进入此步并不保证通过 |
| `Complete` | 尝试交付 | 宿主重查实际变更、未决操作和待处理输入，仍可能回到执行或复核 |

例如，测试进程返回非零退出码时，Agent 通常可以分析失败并修复。若相同工具、参数和失败特征连续出现至少三次，且当前批次已结算，服务暂停并保留现场。[失败识别](../../apps/server/src/runtime/tools.rs)对有输入清单的验证命令忽略每次新生成的进程号、操作号和耗时，仍区分输入摘要、输出、退出码、权限修订和执行代次。原始回执保持完整。后台命令必须等待退出和最终变更记录。断线后先[核对执行位置](../guides/review.zh-CN.md)，避免重复写入。

## 哪个选择会生效

1. **新任务**依次采用本次草稿、工作区、用户设置、标准默认值。选 Goal 时先改用标准工具集，再固定配置。若服务关闭极简能力，显式选择极简会返回 `sim_unavailable`，继承的极简默认值会回落到标准。
2. **跟进已有任务**沿用开发任务保存的策略。更改默认值只影响后续选择。要让现有极简开发走 Goal，请新开标准任务。受支持的标准任务可用带版本的 Goal 控制，在安全边界切换验收策略。
3. **恢复和重放**会核对身份、代次和权限。检查点不能开启原本没有的能力。较早 v1、v2 极简任务保留原收尾规则，阅读历史记录时先查版本。

[接单选择](../../adapters/storage/native/src/conversations/admission.rs) · [跟进任务](../../adapters/storage/native/src/conversations/development.rs) · [策略版本](../../adapters/storage/native/src/verification/policy.rs) · [收尾边界](../../apps/server/src/runtime/journal.rs)

## 继续追踪一个问题

- 想看模型收到的内容，读[提示词与工具发现](model-input.zh-CN.md)和[上下文如何取舍](context.zh-CN.md)。
- 写入受阻时，核对[文件范围和工具权限](tools.zh-CN.md)。执行模式和写权限各自生效。
- 测试通过但任务没有结案时，对照[正式验收](verification.zh-CN.md)与[多仓库存实测](../verification/stock-closure.zh-CN.md)。
