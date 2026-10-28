---
status: expired
reviewed: 2026-10-19
---

# 验证材料导航

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

验证材料区分当前验收要求与有日期的实验、事故和交付证据。历史报告中的测试数量、版本、哈希、平台和“当前”字样只属于当时批次；不能当作新源码已重新验收的证明。

| 要核对的内容 | 入口 |
|---|---|
| 布局补修 7 分 52 秒的逐轮原因、测试返工、源码分页与完整交付对照 | [2026-10-19 完整质量闭环优化](core-service/ultrabuild-quality-loop-2026-10-19.md) |
| 首次实现 12 → 17 次调用的逐轮原因、重复测试与工具契约指导 | [2026-10-19 首次实现优化](core-service/ultrabuild-first-implementation-2026-10-19.md) |
| 同等复杂度小游戏实测、复验读取与 Token 对照、二次截断修复 | [2026-10-18 优化后真实对照](core-service/ultrabuild-comparison-2026-10-18.md) |
| 复验旧观察索引、必要分页更正、输出首尾预览与 87% 模型耗时拆解 | [2026-10-18 复验输入与模型耗时](core-service/ultrabuild-review-latency-2026-10-18.md) |
| 验证收敛、环境预检、阶段计时与 10 分钟自主小游戏实测 | [2026-10-18 收敛与真实任务验收](core-service/ultrabuild-convergence-2026-10-18.md) |
| 小游戏实测评价、最终验收重读、遗留 Token 收束与验证状态展示 | [2026-10-18 评价与后续修复](core-service/ultrabuild-assessment-2026-10-18.md) |
| 通用工作 Agent、私有变更发布、增量验证和独立 current-7 启动 | [2026-10-18 改造验收](core-service/generic-work-agents-2026-10-18.md) |
| 开发子任务无效参数、合同冲突、私有路径与用户结束指令 | [2026-10-17 开发恢复与停止验收](core-service/developer-recovery-stop-2026-10-17.md) |
| 验证调度／Agent 步数隔离、暂停原因与原检查点恢复 | [2026-10-17 预算修复与恢复验收](core-service/graph-step-budgets-2026-10-17.md) |
| 协作路线按实际并行收益决策、避免复杂度强制协作 | [2026-10-17 路线收益评估验收](core-service/collaboration-benefit-2026-10-17.md) |
| 三小时 UltraBuild 任务耗时、协作路线与差量审查优化 | [2026-10-17 分析与优化验收](core-service/ultrabuild-duration-2026-10-17.md) |
| 异步验证唤醒、原内部检查点与新快照复验 | [2026-10-17 验证恢复边界修复](core-service/verification-resume-boundary-2026-10-17.md) |
| MCP／工作流回答后继续原工具，保留原检查点与回执 | [2026-10-17 恢复修复与构建验证](core-service/tool-resume-2026-10-17.md) |
| 全部操作工具的模型可见示例、参数反馈及恢复路径遗留问题 | [2026-10-17 全工具复查](core-service/tool-contracts-2026-10-17.md)、[维护指南](../../implementation/core-service/tool-contracts.md) |
| 协作模块配置的参数说明、有效示例、校验反馈与安全边界 | [2026-10-17 修复验收](core-service/module-configuration-2026-10-17.md) |
| 模块开发与验证交错、三级门禁及 Build 续检 | [2026-10-16 实施与验收](core-service/module-verification-2026-10-16.md)、[当前实现](../implementation/core-service/module-verification.md) |
| 移除固定上下文软目标，按配置模型窗口动态压缩 | [2026-10-13 实现与验证](core-service/model-window-compression-2026-10-13.md) |
| 会话回答隐藏、空白轨迹、过早压缩与摘要结构化失败 | [2026-10-13 故障与修复](core-service/trace-summary-recovery-2026-10-13.md) |
| 自动任务约束、部分范围授权与原任务恢复 | [2026-10-13 首期验证](core-service/task-constraints-2026-10-13.md) |
| Windows 沙箱、PowerShell 预检与验证受阻后的协调执行 | [2026-10-13 修复记录](core-service/validation-environment-2026-10-13.md) |
| UltraBuild 质量门禁、调度、上下文与 I/O 优化 | [2026-10-13 实现与测量](core-service/ultrabuild-optimization-2026-10-13.md) |
| 文档归类、合并、更新与验证 | [文档整理报告](documentation-consolidation.md) |
| 122 项原始需求与代表证据 | [历史验收台账](core-service/acceptance-ledger.md)、[需求追踪](../design/requirements/requirements-coverage.md) |
| 真实模型、平台、MCP、凭据和用户环境 | [用户验收清单](core-service/user-acceptance.md)、[Provider 验收矩阵](provider-acceptance.md) |
| CoreService 发布批次与未验证范围 | [发布回归](core-service/release-regression.md)、[依赖核验](core-service/dependency-validation.md)、[候选包历史](../history/releases/core-service/rc2.md) |
| 桌面主构建、通信、真实任务和视觉证据 | [构建核验](studio-client/main-build-verification.md)、[通信审查](studio-client/ui-communication-audit.md)、[小游戏实测](studio-client/tank-battle-smoke.md)、[视觉合并记录](../history/studio-client/visual-acceptance.md) |
| 本地启动及目录整理 | [启动问题](shared/2026-10-12-service-startup.md)、[清理核验](shared/2026-10-12-cleanup.md) |

复现当前构建使用[开发手册](../guides/development.md)及[CoreService 指南](../../guides/core-service.md)。只运行与变更相关的检查；原始日志、测试数据库及本机报告放在 Git 忽略的 `.dev/`，正式文档保留结论、范围、失败及限制。

协议替身测试、实际 SDK 导入、带账号的远端调用、跨平台验收和最终交付包验证是不同证据。目录条目可用、锁文件存在或本地类型检查通过，不表示所有供应商和平台均已验收。
