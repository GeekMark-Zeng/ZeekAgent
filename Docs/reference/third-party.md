---
status: current
reviewed: 2026-12-13
---

# 第三方依赖与分发材料

精确依赖以对应锁文件和实际打包材料为准，不使用旧环境的依赖清单替代当前分发检查。

| 范围 | 当前来源与分发要求 |
|---|---|
| Electron 与前端 | `StudioClient/package-lock.json`；保留 Electron 许可、Chromium notices 和随包依赖许可 |
| Python 服务 | `CoreService/pyproject.toml`、`uv.lock`、分发约束；保留各 wheel 元数据和许可 |
| Provider SDK | `CoreService/src/data/sdk-runtime-locks/` 及安装计划；独立安装，不默认视作核心包已包含 |
| 浏览器 SDK | `CoreService/src/builtin/browser_sdk/package-lock.json`，锁定 `playwright-core`；打包匹配 WebKit、独立校验的 Node 26.15.0 与许可，不分发浏览器专用 Playwright MCP 预设 |
| Chromium 验证宿主 | 复用锁定 Electron 内的 Chromium 与 notices，不额外下载 Chromium；WebView2 专属宿主和编译依赖已移除 |
| 原生工具 | `CoreService/src/vendor/ripgrep/`、`vendor/mxc/` 各平台来源、摘要与许可，构建保留所需执行位和资源 |
| 字体与图标 | npm 字体包、Phosphor 图标及其许可；品牌资源另见[品牌规范](../design/studio-client/brand.md) |

构建脚本必须使用锁定、校验过的来源，不因网络或环境问题关闭 TLS 校验、下载任意替代二进制或删改 SDK 内部实现。安装包包含完整运行时目录，不能只复制主 exe 后宣称依赖完整。

服务无 Deep Agents SDK 依赖，客户端无 Rust/Tauri 构建链；通用 MCP 依赖仍保留。浏览器执行路线与安全边界见[SDK / Chromium](../implementation/core-service/browser-sdk.md)，客户端打包见[开发指南](../guides/studio-development.md)。

原干净安装的依赖快照和旧浏览器 MCP 记录见[历史依赖证据](../archive/reference/third-party.md)。它们只描述当时环境，不能用于当前许可完整性或兼容性结论。
