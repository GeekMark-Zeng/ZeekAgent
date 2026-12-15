---
status: expired
reviewed: 2026-10-16
---

# UltraBuild 模块验证流水线实施与验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

用户确认[架构协作与模块流水线设计](../../design/discussions/ultrabuild-module-verification.md)后，实施固定模块交付、三级验证、原负责人修复及 Build 续检。当前规则维护在[实现指南](../../implementation/core-service/module-verification.md)，本页记录本批实际证据及其适用范围。

## 图执行与安全边界

| 已验证行为 | 证据入口 |
|---|---|
| 主 Agent 注册计划、发布模块，服务派发持久检查并以真实报告完成最终门禁 | [主图测试](../../../../CoreService/tests/runtime/test_module_pipeline_graph.py) |
| A 固定版本的审查已开始时，同一原 developer 继续写 B；随后通过模块、关联组和整体检查 | [交错执行测试](../../../../CoreService/tests/runtime/test_module_pipeline_graph.py) |
| UltraBuild 安全切换为 Build 后继续发布、只读检查、接受和完成；不开放公开 developer 派发，沿用同一开发目标 | Build 续检测试（旧引用 `../../../CoreService/tests/runtime/test_module_pipeline_handoff.py`，本次已移除） |
| Build 调度只接纳服务管理且无可写路径的验证任务；撤销派发权、关闭和交接阻止后续启动 | [协调器测试](../../../../CoreService/tests/runtime/test_agent_task_coordinator.py)、[调度边界测试](../../../../CoreService/tests/runtime/test_async_scheduler_edges.py) |
| 就绪检查可以提前运行，连续被超越三次的开发任务仍获得名额 | [就绪队列测试](../../../../CoreService/tests/runtime/test_agent_task_coordinator.py) |
| 工具目录、禁止子 Agent 协调、双向模式交接的只读权限上限与协调输出预算 | [角色定义](../../../../CoreService/tests/configuration/test_agent_definitions.py)、协作权限（旧引用 `../../../CoreService/tests/configuration/test_collaboration_modes.py`，本次已移除）、模式交接（旧引用 `../../../CoreService/tests/runtime/test_mode_handoffs.py`，本次已移除）、[输出预算](../../../../CoreService/tests/runtime/test_tool_output_capacity.py) |

图执行使用确定性模型替身，但运行真实 LangGraph、持久子任务调度、原生工具入口、快照及报告校验。交错场景通过执行事件确认审查与后续开发重叠，不以提示词中的承诺作为通过证据。没有用这些测试续跑、停止或删除用户现有的真实任务。

Build 续检修复先通过定向测试复现派发被模式门禁拒绝、验证名额未关闭及检查无法提前调度，再修复服务的只读验证准入。原有幂等测试显式等待已派发工作完成后关闭协调器，保持“只执行一次”的断言；关闭之后不再启动新工作。

## 契约与文档

API 版本保持 rc.85，HTTP 操作／路径仍为 163／123。增加八个 Module 模型后共 340 个模型；同步 `Development.module_pipeline`、`AgentTaskContract.owner_key`、`AgentTask`／`AgentTaskSummary.module_inputs` 及恢复回执字段。数据库状态使用既有 current-5 开发快照，不创建兼容迁移链。

已完成 API 路由与字段核对、模块化 YAML 和 JSON 一致性、OpenAPI 3.1 标准校验、客户端生成一致性、六项契约测试及 TypeScript 类型检查。文档的元数据和相对链接通过验证；完整索引在本批文档收束后统一生成。客户端生成文件与本批记录独立提交，不混入此前后端工作区改动。

## 结果解释与未测范围

本批主回归选择了模块流水线、快照、权限、恢复、异步调度、原验证流程及双模式切换等 **295 项**用例。首轮 292 项通过；发现一处快照保留引用重复登记，以及两项调度测试替身缺少新增组件。修复后仅复跑失败用例，均已通过。交错图测试的模型替身随后按真实持久状态完成负责人验收，避免异步请求重试跳过固定调用序号；原有重叠执行、唯一负责人和完整验收断言保持。

交叉审查追加并先复现了组级失败后修复不可调度、局部进程检查误抵项目检查、隔离命令回写绕过模块依赖校验的问题。**7 项补充回归**通过，其中 2 项覆盖修复调度与项目覆盖，5 项覆盖命令回写、版本变化和幂等回放；另有 18 项既有命令发布相关用例通过定向验证。所有原生硬链接测试仅在隔离临时目录执行；受限测试沙箱拒绝硬链接的用例，经窄范围授权后在原生环境通过。

本轮变更模块通过 Ruff、格式、mypy 和差异检查；新增源码最大文件约 920 行，未超过项目的 1,500 行限制。没有重跑整仓全量测试，也没有调用真实付费模型进行性能压测。前端契约和工具显示名分别记录在 `5b19ac4`、`666148e`，后端与其余文档保留在当前工作区。

本批证明了受控条件下的交错执行和安全门禁，没有测出真实模型的固定提速百分比。尚未以相同需求、代码起点、模型、思考强度、运行环境及验收标准，对网页小游戏任务进行多次端到端对照；Token 成本、模型服务波动、最终质量及无效检查比例需分别记录。

固定快照证据只证明该输入和环境下的检查。任意程序完整依赖推断、微秒级调度保证、远程多机队列、Provider RPM/TPM 调度、完整写时复制快照和 microVM 不在本轮验收范围内。

外部操作不承诺普遍“恰好执行一次”。相同持久请求复用回执，结果未知时先核对；恢复后的验证回执还需重新匹配原执行身份、稳定输入和环境。必要检查受阻不能通过结束答复、模式切换或达到修复上限改成成功。

本批使用按文件与模块选择的测试和静态检查，没有重复运行无关全量测试。原始日志、临时快照与测试数据库保留在 Git 忽略的开发产物目录或隔离测试临时目录中。
