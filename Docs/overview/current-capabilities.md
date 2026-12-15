---
status: current
reviewed: 2026-12-15
---

# 当前服务与执行能力

CoreService 是 Python 3.12 的本机单用户服务，以 HTTP/SSE 提供工作区、会话、运行、工作流、配置及恢复能力。Electron 客户端通过受信宿主调用服务，前端不承担 Agent 执行。

| 领域 | 当前实现及边界 |
|---|---|
| Agent 执行 | `create_zeek_agent` 封装 LangGraph 图，会话和 workflow 共用执行、验证、交付及恢复机制。工作区任务可选[标准或极简](../design/architecture/adaptive-harness.md)，验收策略另选普通或 Goal |
| 动态协作 | 主 Agent 根据并行收益选择直接执行或通用工作 Agent，运行时声明角色、任务、读写范围和能力；不强制子 Agent 数量 |
| 全局协调 | [HyperAgent](../design/architecture/hyperagent.md)支持普通聊天、一条会话连续承载多个目标、工作区派工和受控交接。按实际工单结果汇报。有明确验收义务的目标继续核对证据 |
| 权限与归属 | 有效权限受父级及当前授权限制，任务合同不能自授权限；候选修改按文件归属和版本受控接收 |
| 工具 | 文件、搜索、命令、固定快照验证、浏览器、记忆、通用 MCP 等按工具合同校验和准入 |
| 浏览器 | 固定 Playwright SDK；默认配对的 Electron Chromium，显式 WebKit 保留；固定快照、独立 Session、renderer sandbox、同页面预览与后台执行，不共享用户浏览器状态 |
| 用户浏览 | Electron 内嵌 HTTP(S) 地址栏、前进后退、刷新和多个可停靠标签；与智能体验证页面／存储／权限分离，见[实现](../implementation/studio-client/browser-tabs.md) |
| 质量门禁 | 根据真实变更和验收义务选择检查，校验输入、环境及回执，复用未失效证据；缺少必要证据不能标为通过 |
| 上下文与任务历史 | 按当次模型容量组装请求。已结算的历史可按来源整理或恢复。增量压缩仍保留任务关系、原始要求与可追溯证据 |
| 恢复 | 原生检查点、操作回执、执行代次及未知结果核对；恢复已完成操作时复用回执，不盲目重放 |
| 服务配置 | 内置服务商目录、独立 SDK 运行时、凭据引用、模型用途及能力组合校验 |
| 生命周期 | 会话和工作区记录管理、任务缓存保留、显式数据库维护；删除记录不删除工作区项目文件 |

只有明确完成的阶段才能签发最终交付授权。无法完成必要验证时，最终结果简述限制及原因，不伪造成功，也不因单纯耗时过长自动暂停。单次工具超时、有界恢复和防止无限循环的保护仍保留。

旧数据目录支持显式离线维护，升级和恢复适用的条件见[存储与恢复](../implementation/core-service/storage-and-recovery.md)。API 字段见[机器契约](../reference/api/openapi/openapi.json)，平台与服务商验收见[验证要求](../verification/README.md)。

进一步阅读：[执行设计](../design/architecture/agent-execution.md)、[执行实现](../implementation/core-service/single-execution.md)、[权限边界](../implementation/core-service/multi-agent-boundaries.md)。
