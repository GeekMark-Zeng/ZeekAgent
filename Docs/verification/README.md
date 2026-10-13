---
status: current
reviewed: 2026-10-13
---

# 验证材料导航

验证材料区分当前验收要求与有日期的实验、事故和交付证据。历史报告中的测试数量、版本、哈希、平台和“当前”字样只属于当时批次；不能当作新源码已重新验收的证明。

| 要核对的内容 | 入口 |
|---|---|
| Windows 沙箱、PowerShell 预检与验证受阻后的协调执行 | [2026-10-13 修复记录](core-service/validation-environment-2026-10-13.md) |
| UltraBuild 质量门禁、调度、上下文与 I/O 优化 | [2026-10-13 实现与测量](core-service/ultrabuild-optimization-2026-10-13.md) |
| 文档归类、合并、更新与验证 | [文档整理报告](documentation-consolidation.md) |
| 122 项原始需求与代表证据 | [历史验收台账](core-service/acceptance-ledger.md)、[需求追踪](../design/requirements/requirements-coverage.md) |
| 真实模型、平台、MCP、凭据和用户环境 | [用户验收清单](core-service/user-acceptance.md)、[Provider 验收矩阵](provider-acceptance.md) |
| CoreService 发布批次与未验证范围 | [发布回归](core-service/release-regression.md)、[依赖核验](core-service/dependency-validation.md)、[候选包历史](../history/releases/core-service/rc2.md) |
| 桌面主构建、通信、真实任务和视觉证据 | [构建核验](studio-client/main-build-verification.md)、[通信审查](studio-client/ui-communication-audit.md)、[小游戏实测](studio-client/tank-battle-smoke.md)、[视觉合并记录](../history/studio-client/visual-acceptance.md) |
| 本地启动及目录整理 | [启动问题](shared/2026-10-12-service-startup.md)、[清理核验](shared/2026-10-12-cleanup.md) |

复现当前构建使用[开发手册](../guides/development.md)及[CoreService 指南](../guides/core-service.md)。只运行与变更相关的检查；原始日志、测试数据库及本机报告放在 Git 忽略的 `.dev/`，正式文档保留结论、范围、失败及限制。

协议替身测试、实际 SDK 导入、带账号的远端调用、跨平台验收和最终交付包验证是不同证据。目录条目可用、锁文件存在或本地类型检查通过，不表示所有供应商和平台均已验收。
