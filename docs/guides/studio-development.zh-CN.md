---
status: current
reviewed: 2026-12-22
---

# 构建与调试 Studio

[English](studio-development.md) · [使用手册](../README.zh-CN.md)

在 Windows x64 上准备 Node.js 22.12+、npm、Rust 的 `x86_64-pc-windows-msvc` 工具链、MSVC C++ 构建工具和 Windows SDK。用 `rustc -vV` 核对主机架构后，在仓库根目录运行以下命令。

~~~powershell
npm run setup
npm run desktop:dev
~~~

安装命令按客户端锁文件重新安装依赖并准备 Electron，会替换已安装的客户端依赖。首次检出或依赖更新后运行一次。首次构建需要联网下载锁定的 Node 和 Cargo 依赖。内置运行时包含原生服务、服务监管进程、浏览器工作进程、退出监视器、命令行工具、离线迁移工具和浏览器 SDK。

~~~mermaid
flowchart LR
  A[根目录命令] --> B[tooling/development]
  B --> C[校验原生运行时]
  C --> D[构建宿主和预加载脚本]
  D --> E[Vite 端口 1420]
  E --> F[Electron]
  F --> G[服务监管进程]
  G --> H[本地服务]
  H <-->|专用通道配对| F
~~~

### 日常命令

| 目的 | 命令 |
| --- | --- |
| 开发启动 | `npm start` 或 `npm run dev` |
| 检查两端 TypeScript | `npm run typecheck` |
| 更新内置运行时 | `npm run prepare:sidecar` |
| 构建并打开生产界面 | `npm run build` 后运行 `npm run desktop:run` |
| 生成 Windows 解包版 | `npm run desktop:pack` |
| 构建 x64 NSIS 安装包 | `npm run desktop:build` |

开发时 React 和 CSS 支持热更新。修改宿主、预加载脚本或服务后需重启。替换运行时前先关闭正在使用它的 Studio。关闭窗口或停止启动脚本时，桌面端会请求自己启动的内置服务正常退出。外部服务仍独立运行。

### 隔离开发和调试

开发版默认使用 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，安装版使用同级的 `core`。需要空白测试环境时，新开 PowerShell 窗口运行以下命令。测试后关闭该窗口。此设置仅影响配置、数据和日志，无法用来指定可执行文件。

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
npm run desktop:dev
~~~

在 VS Code 中运行 **ZeekAgent: Full stack**，启动桌面宿主并附加本地 Vite 渲染器。调试 Rust 时，在启动完成后选 **CoreService: Attach native**。打开配置目录中的 `logs\studio-dev.log`，找到本次启动的 `service_ready` 事件，填写 `fields.service_pid`。这是本次启动已核对的 `zeekagent-server.exe` 进程号。保留当前构建及 `target\release` 下对应的符号文件。

**数据库变更。** 修改格式或框架兼容性时，同步处理现有开发库，按[离线迁移清单](recovery.zh-CN.md)执行。应用启动时不执行迁移。

**启动报错。** 数据目录被占用时，先核对使用它的进程再重新连接。遇到不兼容或无法识别的数据库时，连接窗口会显示数据目录、日志路径和离线工具的帮助命令。请保留原目录。旧模型配置中的 SDK 引用不会触发解释器加载或依赖安装。

**分发。** 在 `.dev/studio-client/releases/electron` 查看产物。分发完整解包目录或安装包。发布前需检查包内容、第三方声明和签名状态。本机构建成功不能证明已经签名。
