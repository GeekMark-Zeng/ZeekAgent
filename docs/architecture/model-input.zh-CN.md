---
status: current
reviewed: 2026-12-29
---

# 模型每轮收到的提示词与工具

[English](model-input.md) · [使用手册](../README.zh-CN.md) · [模式对照](execution.zh-CN.md)

在对话里看见的最后一条消息只是输入的一部分。要解释“为什么这次有浏览器而上次没有”，先看执行者和授权，再看本轮工具定义，最后核对服务商能力。可发现、已展示和已获准执行是三个不同的状态。

## 拆开一次主 Agent 请求

下表是服务内的装配顺序。工具定义作为结构化字段随请求发送。各服务商的线上格式由适配器转换。

| 层次 | 典型内容 | 来自哪里 |
| --- | --- | --- |
| 基础角色 | 用户语言、工作方式、证据和权限要求 | [标准提示词](../../resources/prompts/standard-system.txt)或[极简提示词](../../harnesses/minimal/native/src/lib.rs) |
| 任务约束 | 自定义 Agent 提示、选中技能、适用目录规则、工作区只读或读写状态 | [请求装配](../../apps/server/src/runtime/exchange.rs) |
| 按需材料 | 适用的初步验收计划、委派职责、交接文件、记忆、补修说明或原文标签 | 同一宿主根据授权和阶段选择 |
| 工具定义 | 规范名称或别名、说明、当前参数模式、可执行程序和时限 | [访问过滤](../../core/runtime/src/input.rs)与[工具目录](../../core/tools/src/lib.rs) |
| 工作视图 | 本次保留的用户消息、助手答复、成组工具结果和合格摘要 | [上下文选择](context.zh-CN.md) |
| 临时信息 | 适用的覆盖提醒、文件短引用、执行反馈、可回收上下文提示 | [运行时](../../core/runtime/src/shortcuts/mod.rs)只改发送副本 |

基础角色不会替代用户原文。标准提示要求按依赖规划、实施和验证，只在授权时委派。极简提示把调查、测试、修复和整理上下文交给同一 Agent。载入默认内置角色时不会重复追加同一份标准提示。工具输出、历史摘要和召回笔记均不授予权限。

规则和参考材料分开装配。记忆、工单标签、交接清单和复核发现放入标有 `instructions: false` 和 `grants: false` 的运行时参考数据。工单标签与原请求重复时省略。若长验收原文已在当前输入中且开头足以唯一定位，标签表只保留开头和精确条件 ID。内容有歧义时保留全文。验收仍按完整原文和已绑定证据判断。

[开发子任务](../../apps/server/src/tasks/children.rs)另用受限指令和任务单。[复核者](../../apps/server/src/review/prompt.rs)按独立的报告要求工作。[协调请求](../../adapters/storage/native/src/hyper/jobs.rs)侧重意图、工作区和目标。用主 Agent 的提示词无法推导这些调用的完整输入。

## 工具怎样出现在请求中

~~~mermaid
flowchart TD
  A[服务与环境] --> C[筛选获准工具]
  B[角色与权限] --> C
  C --> D[选择当前工具]
  D --> E[本轮工具定义]
  E -->|发现并加载| D
  E -->|提议操作| F[复查后执行]
  F --> G[记录实际结果]
~~~

| 类别 | 标准模式的初始候选 | 极简模式的初始候选 |
| --- | --- | --- |
| 读取与搜索 | `list_directory`、`read_file`、`search_files`、`search_content`、`read_artifact` | `read` 合并文件和目录，产物读取按需加载 |
| 修改 | `write_file`、`edit_file` | `write`、`edit` |
| 验证 | `run_validation` | `run`，默认使用验证环境 |
| 用户与上下文 | `ask_user`、`manage_context`、`search_tools` | `search_tools` |
| 开发委派 | 获准时先提供 `start_agent_task`，已有未结工作时自动补上该父任务可用的管理工具 | 无，发现工具也不会列出 |
| 受管工单 | 有权时可加 `report_to_coordinator`、`run_browser`、`submit_verification` 和交接工具 | 自主工单可发现汇报工具，不会开放正式提交 |

这张表按常规动态配置列举。Git、删除、工作区命令、网络、扩展、技能和可用工作流通常按需加载。管理员关闭动态工具或发现入口不可用时，服务可以一次展示已获准目录，并移去 `search_tools`。一次只允许补测试的受限步骤另用更小的工具集。模型不支持工具调用时，请求不提供工具定义。

## 示例：找到浏览器再使用

假设 Agent 在极简模式中完成了页面修改，准备检查窄屏。它先调用 `search_tools`，下例是工具参数。

~~~json
{"query":"run_browser","include_schema":true,"load":true}
~~~

1. 只搜索本次允许发现的目录。`query` 与规范名称、对外名称和描述匹配。默认最多返回三项，`limit` 范围为 1 至 5。
2. 取得参数模式需要精确名称。请求加载时必须精确匹配或只有一项命中。返回的 `name` 表示具体能力，`call_as` 是模型下一次调用的名称。
3. `loaded_next_turn` 表示整批操作结算后，在下一次模型交换生效。即使 `run` 已存在，同一批后面的调用也不能使用刚申请的工作区命令。只查询模式时会返回定义。同时加载时，模型在下次请求的工具清单里看到定义，历史中省去一份重复参数。

在极简模式下，加载 `run_shell` 后同一个 `run` 入口才可能接受 `target: workspace`。仅希望在冻结输入上测试时，参数可以是下面这样。前提是本机登记了 `node`，且测试只依赖这两个文件。

~~~json
{"program":"node","argv":["--test","test.mjs"],"input_paths":["import.mjs","test.mjs"]}
~~~

按需加载的工具连续三个已结算批次未使用，会从动态选择里移出，仍可再次发现。已经加载的 `get_process` 和 `stop_process` 保持可用，但仍须通过实时授权。固定工具和因当前任务状态自动加入的工具单独决定。两次调用之间如果权限被收紧，已加载的工具也可能消失。参见[命令输入、文件限制与浏览器](tools.zh-CN.md)。

## 为什么上下文相近，缓存命中率仍有变化

每次请求都可能有不同的工具定义、指令版本、选中消息、图片或末尾提示。缓存取决于服务商实际能复用的内容。要比较两次运行，请固定模型、模式、样本和服务地址，再按开发、补修、验收分别看输入与缓存读取。阶段占比变化会影响总体比例。

[当前适配器](../../adapters/models/native/src/payload/channels.rs)有一条特定优化。使用官方 OpenAI Responses 地址、匹配其 GPT-5.6 至 5.9 或 GPT-6 系列名称、没有指定缓存保留参数且末条为临时运行时上下文时，会尝试在完整工具结果组的末尾文本加显式断点。只更改发送副本。其他协议和兼容地址不套用这条规则。它不改变历史、权限、检查点或缓存保留设置，是否命中看实际回执。

[记忆选择](memory.zh-CN.md) · [工具参数定义](../../core/tools/src/definitions.rs) · [角色可用工具](../../adapters/storage/native/src/configuration/resources/selection.rs) · [工具注册指南](../implementation/core-service/tool-contracts.zh-CN.md) · [模型设置](../guides/providers-and-models.zh-CN.md)
