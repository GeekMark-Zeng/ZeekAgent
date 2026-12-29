---
status: current
reviewed: 2026-12-29
---

# 极简模式的单 Agent 架构

[English](minimal.md) · [使用手册](../README.zh-CN.md) · [模式对照](execution.zh-CN.md)

极简模式（`sim`）把实施、测试、修复和答复交给同一个工作区 Agent。它可以读完代码直接回答，也可以连续修改、运行测试、检查失败原因，再决定何时收尾。**系统约束操作权限，模型决定工作步骤。** 如果交付需要另一位复核者作出独立判断，请在新任务选择[标准 + Goal](standard.zh-CN.md)。

## 一次自主修复如何进行

~~~mermaid
sequenceDiagram
  participant M as 同一个 Agent
  participant H as Rust 宿主
  participant W as 工作区与验证环境
  M->>H: read 读取导入接口
  H->>W: 校验路径并读取
  H-->>M: 内容与当前版本
  M->>H: edit 添加回归测试
  H->>W: 核对版本再修改
  M->>H: run 验证
  H-->>M: 真实失败与输出
  opt 模型选择修复
    M->>H: 修改实现并请求复测
    H-->>M: 返回新结果
  end
  M->>H: 给出答复，由宿主核对并结算
~~~

这是一个可能的顺序。系统不会自动替模型补上漏掉的重启测试，也不会因为回复里出现“全部通过”就生成验收记录。模型可以主动修复多轮，服务不启动正式补修循环。

## 首次请求为什么只看到少量工具

默认开启动态发现。以允许读写、可运行本地验证、模型支持工具的普通工作区为例，[初始目录](../../harnesses/minimal/native/src/lib.rs)经过[别名映射](../../core/tools/src/lib.rs)后，只需四个开发入口和一个发现入口。

| 模型调用 | 典型用途 | 必须核对 |
| --- | --- | --- |
| `read` | `directory` 列目录，`path` 读文件，加载产物读取后可用 `artifact_id` | 每次只选一个已开放的来源 |
| `write` | 创建文件或整体替换 | 新文件省略 `expected_digest`，覆盖时提交当前版本 |
| `edit` | 用 `old_text` 与 `new_text` 精确修改 | 对照路径和文件版本，避免把旧修改套到新内容上 |
| `run` | 默认运行 `validation`，显式列出输入 | 工作区命令需另行加载、授权并指定 `target: workspace`。使用程序与参数数组 |
| `search_tools` | 查找浏览器、内容搜索、上下文、询问用户或工单汇报等能力 | 加载只影响后续请求，不能扩大授权 |

只读时写工具会消失。已加载的工作流和适用的扩展会改变列表。模型不支持工具时只能接收文字等可用输入。完整示例见[模型请求与工具](model-input.zh-CN.md)。

## 单 Agent 具体限制了什么

- **开发者只有一个**。不开放开发子任务、模块分工或递归委派。显式提及其他开发 Agent 会触发 `sim_single_agent`。扩展也不能借用被保留的工具名绕过限制。
- **请求可以有多次**。每次观察工具结果后都可能再请求模型。必要的[范围判断](../../apps/server/src/tasks/scope.rs)会使用同一执行者的独立请求，只看到当前原文与已有约束，不带操作工具。
- **可以调用获准的内联工作流**。工作流和嵌套子图均不得含 Agent 节点。审批、工具和恢复仍绑定原执行者，不能借此创建第二个开发者。[实现](../../adapters/storage/native/src/workflows/inline.rs) · [重启后继续审批的测试](../../tests/compatibility/runtime/inline-approval.test.mjs)
- **可以接收独立工单**。HyperAgent 负责目标间协调。单个工作区仍可按极简模式完成独立任务。跨区交接、共同举证和另派验收职责有额外条件。

## 主动管理上下文

[基础提示词](../../harnesses/minimal/native/src/lib.rs)要求按用户语言回答、自主选择检查、遵守范围并说明未解决问题。它允许通过 `search_tools` 发现 `manage_context`。例如，Agent 可以固定一个仍需对照的读取结果，将较早的搜索结果整理成短摘要，需要时再恢复原组。

模型也可以全程不调用上下文工具。宿主仍按同一套[窗口选择规则](context.zh-CN.md)装配下一轮输入。只在当前视图中有效的文件短引用会按路径和完整摘要还原。旧结果被移出后，可以重新读取文件获得新版本。

### 本地反馈如何帮助模型发现错误

| 反馈 | 可用于 | 适用限制 |
| --- | --- | --- |
| `revision_ref` | 在下一次编辑中引用版本 | 仅对可见、已核实的版本有效 |
| `test_sets` | 将可识别的快速测试和耗时基准分开 | 须使用返回的选择键，方法或文件改变后重新核对 |
| `input_probes` | 尝试只改变一个输入，并比较拒绝前后的状态 | 依赖源码分析器能识别的结构 |
| `execution_feedback`、`check_changed_inputs` | 定位失败线索，提醒旧检查可能已被后续修改影响 | 依赖当前可见的验证结果和输入范围 |

这些提示在本机根据可见结果生成，仅在窗口有余量时加入发送副本。它们不额外请求模型或启动命令，也不能充当测试证据。目前源码探针与测试分组针对受支持的 `.py` 文件和 `unittest` 场景。Node.js 项目仍可读写、运行测试并自主修复，不应期待相同的分组和提示。[生成逻辑](../../core/runtime/src/shortcuts/projection.rs) · [执行反馈](../../core/runtime/src/shortcuts/feedback.rs)

## 什么情况下完成

新建 `sim` v3、普通验收策略、没有工作流运行或父工作流、没有单独验收职责或指定交接文件的任务，走[自主收尾判断](../../adapters/storage/native/src/verification/policy.rs)。历史 v1、v2 的规则随任务保存。

在这条路径上，答复没有待执行调用后，宿主仍会检查新输入、审批、后台进程、变更和未知效果。结算后保存实际答复，正式验收字段为 `not_required`。读者应看清它究竟测了什么。确实没有运行测试时，就应把结果理解为未经实测。

[运行时回归](../../core/runtime/tests/projection.rs) · [检查执行记录](../guides/review.zh-CN.md) · [实测中的速度与遗漏](../verification/stock-astra.zh-CN.md)
