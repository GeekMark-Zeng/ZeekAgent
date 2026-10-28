---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 配置生效、权限收紧与执行恢复验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [配置管理](settings.md) · [任务清单](../implementation.md) · [兼容性记录](../../../reference/api/breaking-changes.md)

2026-09-14，I26g4d：配置在 **Turn 接受时** 冻结，包含排队任务；权限收紧和目标撤销在后续派发时复核。本批通过实际 FastAPI、LangGraph、SQLite 与本机工作副本组合验证，补齐此前只有分项证据的运行边界，并修复隔离 MCP 启动漏查冻结只读上限的问题。

## 当前契约

| 操作或变化 | 已接受/排队 Run | 此后新接受的 Turn |
|---|---|---|
| PATCH 会话 mode/model_ref | 保留接受时选定的 Agent、模型和配置摘要；审批、回答、重启续跑不换模型或模式 | 按新的会话默认值选择；本轮显式参数仍优先 |
| 修改模型 reasoning_effort、窗口和输出额度 | 保留原 Profile；实际请求和 Context 仍报告原设置 | 使用新的 Profile；总窗口减输出预留得到输入额度 |
| 模型参数省略/null | 已冻结的模型与选择来源不变 | model_ref 省略沿用会话；显式 null 跳过会话，按 Agent → 工作区 → 服务选择 |
| 清空上下文 | 原 Run 和已排队 Run 保持原 context_epoch；其后产生的回复/工具消息仍归原 epoch | 使用新的空有效上下文，不重新纳入旧任务后来产生的消息；完整历史保留 |
| 收紧用户/项目/Agent 权限 | 原审批不能越过新硬限制；没有派发的写入被阻止，不能伪造成功回执 | 冻结收紧后的限制 |
| 放宽权限 | 不能扩大已冻结的 Run；旧只读任务仍不能写入 | 新 Run 可以采用已放宽的权限，但继续受其他层约束 |
| Provider 禁用或改变端点 | 下一请求前拒绝；重启和回答不能绕过撤销，也不通过备用模型偷偷继续 | 使用当前有效定义重新接受任务 |
| 接受过程中会话版本改变 | 返回 409 dependency_conflict，不保存陈旧 Turn/Run，也不缓存成功接受结果 | 用同一幂等键重试可按最新默认值重新接受 |

这里的“下一轮生效”指**下一次接受请求**，不意味着尚未执行的队列会重新解析默认值。客户端不能仅看当前 Session.mode 推断旧 Run 的执行模式；应结合 Run、调用记录及实际 Context 读取。清空活动会话后返回 `effective_at=next_turn`，旧任务续跑仍使用自己的有效上下文。

## 隔离 MCP 挂载修正

旧实现检查当前用户/项目权限、当前 Agent 以及活动 Run 的 Plan 模式，却遗漏该 Run 冻结的权限上限。因此，一个原先以用户或 Agent 只读权限接受的活动 Run，在相关配置被放宽后，连接 API 可能错误地接受 `workspace_access=workspace_full` 的容器挂载。

现在 `live_scope` 同时检查活动 Run 的 ToolPermissionSnapshot 全部层和实时层。任何一层是 `workspace_readonly` 都禁止可写挂载；父级和祖先层沿统一快照规则参与。这个共同检查既用于连接接受，也用于批准后真正启动容器之前。未来 Session 切到 Plan 不会误改当前 Build Run，原有 Plan/只读规则继续有效。

受影响 API 为 `POST /api/v1/mcp-servers/{server_id}/connections`：上述错误放行情形从 201 收紧为 403 permission_denied，属于**有兼容性影响的行为修正**。已有启动 Job 在批准后也可能被拒绝，且不创建容器。用户应结束或取消原只读 Run，再使用当前权限创建新运行/连接；也可以选择只读挂载。不能靠再次放宽设置或重复批准来修改旧 Run。迁移及回滚限制见[破坏性变更记录](../../../reference/api/breaking-changes.md)。

已经接受的同键幂等重试仍按原契约返回缓存资源；201 只证明原请求曾被接受，不证明当前有权启动。实际启动前的权限复核同样适用于这些已有资源。

没有改变 HTTP 路径、请求必填字段、响应模型、审批格式或数据库结构；rc.52 的机器规范仍为 151 操作 / 113 路径 / 302 Schema，连接说明在模块化 YAML、单文件 JSON 和运行时 OpenAPI 同步补充。此次修正适用于已有冻结 Run，不提升内部工具版本，也不回写旧配置。

## 可复现证据

| 场景 | 验证入口 | 核对结果 |
|---|---|---|
| 活动审批 + 旧排队 + 默认模型/Plan/Profile 更改 + clear | [配置恢复测试](../../../../../CoreService/tests/runtime/test_configuration_continuation.py) | 同进程和实际服务重启分别执行；旧线程/代次/摘要、模型强度/输出额度、旧/新上下文及文件内容均核对 |
| 接受请求与 Session PATCH 并发 | 同上 | 无陈旧轮次、无远端请求；原幂等键重试采用最新设置 |
| 显式 null 与省略 model_ref | 同上 | 工作区和服务两个回退来源通过实际请求核对，省略时仍使用会话选择 |
| 提问后撤销 Provider，再重启并答复 | 同上 | 禁用、换端点两类均阻止新请求；预先配置的备用模型也没有被联系 |
| 审批后收紧权限并重启 | 同上 | 用户和项目硬上限都能阻止文件写入，Operation 保持 not_started |
| 排队只读任务后放宽权限 | 同上 | 旧队列写入失败；新接受的任务可写入；原审批对应效果保留 |
| 活动 Run 冻结只读后放宽 | [容器权限测试](../../../../../CoreService/tests/api/test_mcp_container_permissions.py) | 用户层/Agent 层先复现 201 错误放行，修复后 403；结束旧 Run 后新连接可接受 |
| 已获批的容器启动遇到冻结只读限制 | 同上 | 真正启动前再次拒绝，测试引擎没有创建容器 |

本批新增 10 个原生配置/恢复场景和 3 个容器权限场景；相关既有审批、配置、MCP 连接、检查点恢复及 API 契约回归另见[实施记录](../implementation.md)。容器测试使用协议交互测试引擎，模型使用模拟 HTTP 返回；实际服务重启、本机文件内容和持久记录是真实执行，但不据此宣称 Docker、云模型账号或其他操作系统已验收。

框架依据通过 docs-langchain 核对[重执行和幂等](https://docs.langchain.com/oss/python/langgraph/graph-api#re-execution-and-idempotency)、[中断之前的副作用](https://docs.langchain.com/oss/python/langgraph/interrupts#side-effects-called-before-interrupt-must-be-idempotent)，通过 reference-langchain 核对 [Command.resume](https://reference.langchain.com/python/langgraph/types/Command/resume)。继续复用原生 checkpoint 和中断恢复，没有增加另一套恢复循环。
