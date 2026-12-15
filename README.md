# ZeekAgent

本仓库包含 Python Agent 核心服务与 Electron / TypeScript 桌面客户端。

正式项目文档统一位于 [Docs 当前入口](Docs/START_HERE.md)。查看[当前索引](Docs/INDEX.md)、[目录结构与维护规则](Docs/STRUCTURE.md)，或从[执行体系设计](Docs/design/architecture/agent-execution.md)、[执行与上下文](Docs/design/architecture/adaptive-harness.md)和[跨工作区协调](Docs/design/architecture/hyperagent.md)开始。尚未决定的功能与验证项目见[待决清单](Docs/roadmap/decisions.md)。

服务源码位于 `CoreService/`，客户端源码位于 `StudioClient/`。临时开发产物位于 Git 忽略的 `.dev/`。

客户端的[实现与边界](Docs/implementation/studio-client/electron-host.md)、[开发指南](Docs/guides/studio-development.md)及[历史迁移验收](Docs/archive/verification/studio-client/electron-migration-2026-10-25.md)。
