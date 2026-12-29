---
status: current
reviewed: 2026-12-29
---

# 安全地注册工具

[English](tool-contracts.md) · [使用手册](../../README.zh-CN.md)

先写清楚工具的可见名称、执行时需要的权限、影响哪些资源以及失败后如何核对。可以从一个已有操作反推新增操作要经过的路径。

## 跟随一次文件读取

| 阶段 | 标准模式 | 极简模式 |
| --- | --- | --- |
| 模型调用 | `read_file` 与 `path` | `read` 与 `path` |
| 名称解析 | 校验已展示的原始名称 | 只允许一个选择器。`directory` 会解析为 `list_directory`，`artifact_id` 需要额外加载 `read_artifact` |
| 实际执行 | 核对工作区或外部读取授权、路径、当前执行者 | 核对相同的实际能力和归属 |
| 结果 | 按调用保存内容、失败状态和版本 | 保留同一份事实，发送给模型的版本还可以包含短引用 |

若模型同时指定 `directory` 和 `path`，选择不唯一，应在派发前拒绝。若授予读取后又撤回，就算模型手里还有定义也不能执行。

## 增加或调整一项工具

1. 在[工具目录](../../../core/tools/src/definitions.rs)定义参数。多阶段任务对照[模块契约](../../../core/tools/src/pipeline.rs)核对名称、依赖、文件归属和验收要求。
2. 在 [Surface](../../../core/tools/src/lib.rs) 统一管理按需发现、直接调用和极简模式别名。[服务](../../../apps/server/src/runtime/tools.rs)在派发前重新解析请求，参数校验本身不授权。
3. 对按需发现的工具和别名保留相同的权限检查。文件版本在当前请求内解析。遵守上级委托的路径和权限。
4. 实际执行结果与模型建议分别记录。结果未知时，先核对原操作再决定是否重复执行。

检查[工作区角色的有效工具](../../../adapters/storage/native/src/configuration/resources/agents.rs)、[本轮访问过滤](../../../core/runtime/src/input.rs)和两种模式的初始清单。扩展名称不能遮蔽内置操作。注册之后应能解释它何时可发现、何时可调用，以及失去权限后如何停止。

## 选择验证用例

| 条件 | 期望结果 |
| --- | --- |
| 精确名称发现成功 | 模式与参数匹配。仅当请求加载时才在后续交换中出现 |
| 传入过期版本、错误目录或多选参数 | 拒绝派发，保持原文件和授权不变 |
| 工具失败或进程中断 | 记录真实结果，未确认的效果留待核对 |
| 从检查点继续 | 原权限、参数和当前版本仍要匹配，已结算的写入不能重复执行 |

执行 `cargo test --locked -p zeekagent-tools` 核对[工具契约](../../../core/tools/tests/)，用 `cargo test --locked -p zeekagent-storage --test delegations` 检查[模块归属](../../../adapters/storage/native/tests/delegations/modules.rs)。开放执行前请核对[隔离边界](../../architecture/tools.zh-CN.md)。

运行 `cargo test --locked -p zeekagent-delegation --test pipeline` 验证[双模块示例](../../../resources/workflows/module-pipeline.json)。示例包含两项局部检查和一项联调检查，不会写入用户资料。
