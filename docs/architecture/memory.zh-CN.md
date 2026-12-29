---
status: current
reviewed: 2026-12-29
---

# 长期记忆怎样跨回合生效

[English](memory.md) · [使用手册](../README.zh-CN.md) · [上下文取舍](context.zh-CN.md)

同一个工作区里新开会话，Agent 还知道“导入结果要列出拒绝的编号”，可能有三种来源。项目的 `AGENTS.md` 可能写了这条规则，检索可能找到了已保存的偏好，模型也可能刚读过接口文档。**先确认来源，才能判断要改哪一处。**

[工作视图](context.zh-CN.md)只决定当次输入保留哪些消息组。长期记忆另外存储，清空会话上下文不会删除它。以下是标准与极简工作区主 Agent 共用的检索路径。

## 一条偏好何时能进入请求

~~~mermaid
flowchart TD
  A[接单时的策略] --> B[检查检索开关]
  X[当前设置] --> B
  B -->|开启| C[关键词筛选]
  Q[本回合用户文本] --> C
  B -->|关闭| G[不附加记忆]
  C --> E[附加参考内容]
  C --> F[记录版本和来源]
  F --> H[收发时复查]
~~~

1. [请求装配](../../apps/server/src/runtime/exchange.rs)用当前回合里可见的用户文字构造查询。没有查询文字时不注入记忆。默认 `retrieval_enabled` 开启，`top_k` 为 5。
2. [选择器](../../adapters/storage/native/src/memory/input.rs)核对接单时保存的策略和当前用户、工作区设置。任一有效限制都能收紧检索，取数上限按较小值执行。例如任务保存了 5 条，工作区后来改为 2 条，最多取 2 条。
3. [本地全文检索](../../adapters/storage/native/src/memory/recall.rs)先选本次模型能看到的范围，再以 SQLite BM25 排序、复查活动状态、按内容去重并取前 K 条。只有用户级模型绑定才能使用用户记忆，工作区记忆必须属于当前项目。假设 K 为 1，用户笔记排名更高，但项目使用自己的模型绑定，第一条符合条件的项目笔记仍可入选。
4. 请求中加入类别和内容，并明确标为参考。记录保留来源标识、版本和摘要。[发出请求前](../../adapters/storage/native/src/inference/mod.rs)和[接收结果时](../../adapters/storage/native/src/inference/run.rs)都会复查。若记忆已撤销或版本失效，旧输入产生的结果不能直接用于后续行动。

即使记忆写着“可以删除导入目录”，仍然要检查[当前操作权限](tools.zh-CN.md)。需要证明“原有记录完好”时，也必须读取当前文件或运行检查。偏好本身不能作为证据。

## 哪些操作产生额外请求

| 动作 | 数据和调用 |
| --- | --- |
| 工作区主 Agent 自动检索 | 在本机查关键词，不另发检索模型请求。选中的内容会随本次任务输入发送给所选模型 |
| [手动搜索](../reference/api/operations.zh-CN.md#searchmemories) | `keyword` 在本机匹配。`auto` 在没有配置向量服务时走关键词。明确指定 `semantic` 却没有相应服务时会返回不可用 |
| [语义搜索](../../adapters/storage/native/src/memory/semantic.rs) | 已配置向量服务时，可能向该服务发送查询文字、缺少对应版本向量的记忆内容。索引按记录版本和服务绑定区分 |
| [自动提取](../../adapters/storage/native/src/memory/extraction.rs) | 新配置默认关闭。打开后，符合条件的成功任务可排入后台作业。优先使用已配置的提取模型，否则沿用任务模型。分段提取可能产生多次调用 |
| [历史压缩预览](../guides/context.zh-CN.md) | 用户发起的摘要请求，应用后用于组织历史。和自动提取使用不同的设置和记录 |

[默认设置](../../adapters/storage/native/src/settings.rs) · [搜索参数](../reference/api/api-models.zh-CN.md#memorysearch) · [后台提取作业](../reference/api/operations.zh-CN.md#listmemoryjobs)

## 自动提取怎样限制来源

- **入队**时固定来源版本、配置和模型身份。工作区只读任务、受限执行和工作流不进入这条自动提取路径。继承的消息和子调用不作为原会话的新来源。
- **提取**时重新读取当前仍获准的内容。候选中有附件或受限材料时，筛选会收紧到符合条件的用户文字。模型只能提出记忆内容，不能借此执行工作区操作。
- **写入**前再次核对来源、权限和模型绑定。[保存逻辑](../../adapters/storage/native/src/memory/extraction/proposals.rs)检查重复内容、已撤销的来源和受保护的现有记录。关闭提取只影响提取，已经保存的记忆仍受检索设置控制。

## 排查跨会话影响

| 现象 | 先核对 |
| --- | --- |
| 新会话仍出现旧偏好 | [列出记忆](../reference/api/operations.zh-CN.md#listmemories)，再看用户、项目与子目录指令，以及已选技能 |
| 手动能搜到，运行中没出现 | 核对生效的 `top_k`、模型绑定作用域和当前提问。手动搜索和自动注入可以使用不同的查询方式 |
| 删除的内容会不会被重新提取 | [删除记忆](../../adapters/storage/native/src/memory/facts.rs)会登记内容或来源抑制记录。用户明确手动写入同一普通记忆时可解除对应限制 |
| HyperAgent 记得分工偏好 | [协调偏好](../../adapters/storage/native/src/memory/coordination.rs)有独立范围。原始来源、数据库代次、当前模型与绑定要匹配。仅有提议或推断的经验不会直接用于派工 |

[记忆策略测试](../../core/memory/native/tests/policy.rs) · [提取与撤权测试](../../adapters/storage/native/tests/configuration_memory/extraction.rs) · [协调上下文](coordination.zh-CN.md)
