---
status: current
reviewed: 2026-11-02
---

# 当前技术栈与版本来源

表中的文件路径均相对仓库根目录；同一层不再混用迁移前的短路径。完整模块位置与通信关系见[服务端架构](core-service-modules.md)。

| 层 | 实现 | 权威版本来源 |
|---|---|---|
| 桌面宿主与打包 | Electron、TypeScript、electron-builder | `StudioClient/package.json`、`StudioClient/package-lock.json` |
| UI | React、Vite、Dockview、Markdown 与语法高亮 | 同上；主会话固定，检查器继续使用 Dockview |
| 核心服务 | Python 3.12、FastAPI、Pydantic、Uvicorn | `CoreService/pyproject.toml`、`CoreService/uv.lock` |
| Agent | LangChain、LangGraph、原生 checkpoint / store | 同上；自研 `create_zeek_agent`，不依赖 Deep Agents SDK |
| 持久化 | SQLite WAL、SQLAlchemy / aiosqlite、LangGraph SQLite Saver | `CoreService/uv.lock`、`CoreService/src/modules/storage/` |
| 服务商 | 核心适配器与独立安装的原生 SDK worker | `CoreService/src/data/provider_integrations.json`、`CoreService/src/data/sdk-runtime-locks/` |
| 浏览器验证 | 固定 Playwright SDK、配对 Electron Chromium、显式原生隔离 WebKit | `CoreService/src/builtin/browser_sdk/package-lock.json`、`StudioClient/desktop/browser/`、客户端准备脚本 |
| Windows 工具隔离 | 固定 MXC / PSEC、AppContainer 与所属 Job | `CoreService/src/vendor/mxc/`、[capabilities/processes/integrations/workspace_process.py](../../../CoreService/src/modules/capabilities/processes/internal/integrations/workspace_process.py) |
| 通用 MCP | LangChain MCP / 原生协议适配和授权运行时 | `CoreService/uv.lock`、`CoreService/src/modules/capabilities/mcp/`、`CoreService/src/modules/execution/` |

客户端没有 Rust/Tauri 实现、Cargo 工程或配套构建链。Electron 自带 Chromium 同时提供桌面 UI 与独立 Session 的验证页面；服务保留授权、封闭快照、质量门禁及恢复，定向 CDP 留在可信桌面宿主。WebKit 保留原 NativeStdio／PSEC 后端，WebView2 专属实现已移除。两种引擎的安全配置不能混称，详见[浏览器实现](../../implementation/core-service/browser-sdk.md)。

本文不复制易漂移的全部依赖版本表。依赖更新必须同步锁文件、SDK 兼容校验、包许可及受影响测试；支持声明和真实服务商验收分开记录。第三方分发边界见[许可说明](../../reference/third-party.md)。
