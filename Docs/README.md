---
status: current
reviewed: 2026-12-16
---

# ZeekAgent 文档中心

ZeekAgent 由 Electron / TypeScript 客户端和独立 Python CoreService 组成。工作区主 Agent 与 HyperAgent 工单共用[标准与极简执行内核](design/architecture/adaptive-harness.md)。[路线决策](roadmap/decisions.md)分别列出本轮实施、延后和丢弃的事项。

- 从[阅读入口](START_HERE.md)按使用、开发、接口或安全边界查找说明。
- [CoreService 架构](design/architecture/core-service-modules.md)集中说明模块职责、源码位置、实际依赖、接口调用、后台调度和恢复通信。
- [当前目录](INDEX.md)只收录现行文档与明确标注的计划。
- [任务验证策略的当前实现](implementation/core-service/goal-verification.md)说明 Goal 命令、普通任务两次独立复核上限、主自验与 Goal 的持续和停止边界。原方案作为[历史设计](archive/design/architecture/goal-verification-policy.md)归档；真实任务的成本、质量反例与恢复证据见[实测记录](archive/verification/core-service/goal-policy-2026-11-03.md)，不把定向测试通过等同于所有生成产物均已达标。
- [Electron Chromium 浏览器实现](implementation/core-service/browser-sdk.md)说明当前宿主、同页面预览、隔离和恢复；实施前计划已归档，实际验证及待验项见[实施记录](archive/verification/core-service/electron-chromium-2026-11-02.md)。
- 被替代的设计、旧指南、阶段验收和历史资源统一保留在[归档目录](archive/INDEX.md)，不能作为当前功能或测试通过的依据。
- 文档状态、目录归属及自动检查规则见[维护规则](STRUCTURE.md)。

运行行为以源码为准，HTTP/SSE 字段以[机器契约](reference/api/openapi/openapi.json)及其生成参考为准。文档中的历史测试记录不代表当前环境已经重新通过同样的验收。
