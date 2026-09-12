# 运行与调试指南

适用于当前 Windows x64 客户端，核对日期：2026-09-12。下面的 PowerShell 命令以仓库位于 `C:\Repos\AgentExplorer\ZeekAgent` 为例；如果位置不同，请替换路径。

## 客户端启动时会一起启动 CoreService 吗？

**不会。当前客户端只自动连接 CoreService，不会启动、安装或停止 CoreService。开发模式与安装后的正式程序都是如此。**

| 启动方式 | 实际启动的内容 | CoreService |
|---|---|---|
| `npm run desktop:dev` | Vite 开发服务器和 Tauri 桌面客户端 | 需要另行启动 |
| `npm run dev` | Vite 开发服务器，提供浏览器中的界面预览 | 需要另行启动，且普通浏览器没有原生连接能力 |
| 已安装的 Studio 或 release exe | Tauri 桌面客户端，使用内置前端资源 | 需要另行启动 |
| `uv run --locked zeekagent` | CoreService | 不会启动 Studio |

桌面客户端启动后读取保存的服务地址，未配置时使用 `http://127.0.0.1:8765`，然后检查健康状态、订阅事件并加载资源。服务未运行时显示连接错误；之后启动服务，再在连接窗口点击「连接」。

关闭 Studio 不会停止独立运行的 CoreService，也不等同于取消服务中的 Run／Job。需要停止任务时先使用对应的取消操作；需要停服时再结束服务进程。

这一结论来自当前实现：

- [Tauri 配置](../src-tauri/tauri.conf.json)：开发前置命令只有 `npm run dev`，没有 CoreService sidecar 配置。
- [Rust 入口](../src-tauri/src/lib.rs)：初始化连接状态、插件和 Channel 命令，没有创建 CoreService 子进程。
- [连接配置](../src-tauri/src/commands/mod.rs)：读取服务地址并创建 HTTP 客户端。
- [前端启动](../src/state/ClientProvider.tsx)：在桌面环境调用连接流程，没有启动服务的命令。

## 首次准备

本机需要 Node.js/npm、Rust/Cargo 的 Windows MSVC 工具链、MSVC C++ 构建工具与 Windows SDK、WebView2 Runtime，以及 CoreService 使用的 Python 3.12+ 和 uv。已验收版本见 [开发与构建](development.md)。

先安装锁定的项目依赖：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\CoreService
uv sync --locked

Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm ci
```

`npm ci` 用于首次安装或 npm 锁文件变化后，日常启动不必重复执行。Rust 依赖在首次编译时由 Cargo 获取，因此第一次桌面启动可能耗时较长。

## 日常开发：分别启动服务和客户端

### 终端一：启动隔离的调试服务

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\CoreService
uv run --locked python -m zeekagent --host 127.0.0.1 --port 8766 --data-dir ..\StudioClient\.validation\core
```

保持该终端运行。这里使用端口 `8766` 和 `StudioClient/.validation/core` 数据目录，与默认 `8765`、`~/.zeek` 分开；该目录已被 Git 忽略。首次启动时这是一个空服务，需要自行配置工作区和模型。隔离数据目录不会隔离你注册的项目文件，调试写文件功能时请注册专用测试目录。

如果要连接已有的日常服务，可以跳过这一条启动命令。若要启动使用默认配置的服务，在 `CoreService` 目录运行 `uv run --locked zeekagent`；环境变量也可能改变默认配置，详见 [CoreService 启动说明](../../CoreService/README.md#启动服务)。不要让两个实例同时使用同一数据目录。

### 终端二：启动桌面客户端

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run desktop:dev
```

该命令自动启动 `http://localhost:1420` 的 Vite，再编译并打开桌面窗口，无须另外运行 `npm run dev`。

1. 在桌面窗口右上角打开「本地服务」连接窗口。
2. 服务地址填入 `http://127.0.0.1:8766`，点击「连接」。连接已有服务时填写其实际地址。
3. 确认连接成功后，在「设置 → 工作区」注册测试目录，在「设置 → 服务商与模型」配置服务商、凭据引用和独立模型，再创建会话。

地址会保存到 Tauri 的 `app_config_dir/connection.json`，Windows 通常是 `%APPDATA%\dev.zeekagent.studio\connection.json`。下次启动会复用该地址；开发版和正式版使用相同应用标识，因此可能共用这份配置。

可在任一空闲终端独立检查调试服务：

```powershell
curl.exe --fail --show-error http://127.0.0.1:8766/api/v1/health
```

健康检查成功只说明服务能响应；模型调用还需要有效的 Provider、ModelProfile 和凭据。健康检查成功但界面仍未连接时，还要检查 SSE 事件订阅错误。

## 前端调试：React、TypeScript 和样式

用 `npm run desktop:dev` 打开桌面客户端后，在窗口中按 **Ctrl + Shift + I**，或右键选择 **Inspect**，打开 WebView 开发者工具。该操作适用于开发构建；当前 release 构建没有启用生产 DevTools。参见 [Tauri 调试说明](https://v2.tauri.app/develop/debug/)。

- **Elements**：检查布局、主题变量、字体、图标与 Tooltip 位置。
- **Console**：查看前端异常和调试输出。
- **Sources**：定位 TypeScript 源文件，设置断点，观察状态与 Channel 消息。
- 保存 React／CSS 修改后，Vite 会更新界面；必要时刷新窗口重新检查初始状态。

业务请求经过 `React → Tauri command / Channel → Rust → CoreService`。因此 DevTools 的 Network 面板不是 CoreService HTTP／SSE 流量的完整记录，不能用“没有看到 API 请求”判断客户端没有发请求。

排查数据问题时可依次在 [Channel bridge](../src/bridge/channel-client.ts)、[资源状态](../src/state/api.ts)、对应的 `src/features` 页面设置断点；HTTP 状态、响应解析和 SSE 帧则在 Rust 层检查。

仅做界面开发时可以单独运行 `npm run dev` 并打开 `http://localhost:1420`。浏览器没有 Tauri 原生桥接，会提示使用桌面程序；真实连接、流式回复、文件选择和上传下载应在桌面程序中调试。

## Rust 调试：传输、Channel 与原生功能

### 终端输出和重新编译

`npm run desktop:dev` 会观察 Rust 文件并在修改后重新编译、重启客户端。重启会重置客户端进程内状态，但不会重启 CoreService。

需要定位启动失败或 panic 时，在启动客户端的 PowerShell 中运行：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
$env:RUST_BACKTRACE = "1"
npm run desktop:dev -- --verbose
```

`--verbose` 增加 Tauri CLI 的诊断信息；`RUST_BACKTRACE` 用于 panic 调用栈，不会自动打印每个 HTTP 请求体。当前客户端没有配置完整的请求日志文件或 `RUST_LOG` 日志订阅器。

### 可选：在 VS Code 中设置 Rust 断点

下面使用 CodeLLDB 调试桌面进程，配置方式参考 [Tauri 的 VS Code 调试文档](https://v2.tauri.app/develop/debug/vscode/)。仓库当前没有预置一键 F5 配置，以下是可自行保存的示例，不代表该 IDE 流程已经实机验收。

1. 安装 CodeLLDB 扩展，用 VS Code 打开整个 `ZeekAgent` 仓库。
2. 保持前面的 CoreService 终端运行，停止正在运行的 `desktop:dev`，避免重复占用 Vite 端口或打开两个客户端。
3. 在另一个终端先生成 debug 可执行文件，再保持 Vite 运行：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
cargo build --manifest-path src-tauri/Cargo.toml --bin zeekagent-studio
npm run dev
```

4. 在仓库根目录的 `.vscode/launch.json` 添加以下配置；如果文件已存在，将条目合入其 `configurations`，保留原有配置。

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "Debug StudioClient Rust",
      "type": "lldb",
      "request": "launch",
      "program": "${workspaceFolder}/StudioClient/src-tauri/target/debug/zeekagent-studio.exe",
      "cwd": "${workspaceFolder}/StudioClient",
      "env": { "RUST_BACKTRACE": "1" }
    }
  ]
}
```

5. 在 [Channel 命令](../src-tauri/src/commands/mod.rs)、[HTTP 客户端](../src-tauri/src/transport/client.rs)、[SSE 订阅](../src-tauri/src/transport/subscription.rs) 或 [文件传输](../src-tauri/src/transport/files.rs) 中设置断点，选择配置并按 F5。

这条调试路径由 IDE 启动已有的 debug exe，不会自动启动 Vite 或 CoreService，也不会自动编译 Rust。修改 Rust 后，先停止调试，再在空闲终端重新执行上述 `cargo build`，然后 F5；Vite 可以继续运行。若调试启动最早期的代码，可在 [Rust 入口](../src-tauri/src/lib.rs) 设置断点。

本项目的 `desktop` 是默认 Cargo feature。不要在桌面构建命令中添加 `--no-default-features`：该参数用于不依赖桌面环境的传输测试，会禁用桌面入口。

## CoreService 调试

CoreService 是独立的 Python 进程。查看终端一的启动／异常输出，并结合客户端错误中的 `code`、`request_id` 和 `details` 定位请求。当前 CLI 关闭了 Uvicorn access log，不会逐条打印成功的 HTTP 访问；客户端连通性应使用健康检查和实际操作判断。

需要 Python 断点时，在支持 Python 的 IDE 中使用以下运行参数，并先停止终端一的同一服务实例：

| 设置 | 值 |
|---|---|
| Python 解释器 | `CoreService/.venv/Scripts/python.exe` |
| 启动方式 | Python module |
| 模块 | `zeekagent` |
| 工作目录 | 仓库中的 `CoreService` |
| 参数 | `--host 127.0.0.1 --port 8766 --data-dir ../StudioClient/.validation/core` |

从 [CLI](../../CoreService/src/zeekagent/cli.py) 或 [应用工厂](../../CoreService/src/zeekagent/api/app.py) 开始定位。IDE 需要相应 Python 调试器；本仓库没有预置此调试配置。

当前 CLI 没有开启 Python 自动重载。修改服务代码后应停止并重新启动服务，再在客户端确认连接恢复。不要为热重载直接改用多 worker 启动方式；服务使用单 worker 和数据目录锁。

## 构建与运行正式程序

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run desktop:build
```

该命令先构建前端，再构建 Rust 和 NSIS 安装包。产物为：

- 直接运行：`src-tauri/target/release/zeekagent-studio.exe`。
- 安装包：`src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe`。

正式程序不依赖 Vite 开发服务器，仍需单独启动 CoreService。构建和安装 Studio 不会附带安装 Python 服务。更多产物信息见 [Windows 交付说明](release-artifacts.md)。

## 常见问题与结束调试

| 现象 | 检查方法 |
|---|---|
| 客户端打开了，但连接被拒绝 | 先启动 CoreService；用 `curl.exe` 检查同一个地址，确认连接窗口使用的是 8765 还是 8766 |
| 已启动服务，但界面数据与预期不同 | 核对客户端保存的地址以及服务的 `--data-dir`；隔离调试数据不会自动带入日常设置 |
| Vite 提示 1420 被占用 | 本项目启用 `--strictPort`；停止自己之前运行的 Vite 或 `desktop:dev`，不要同时启动两套 |
| CoreService 提示端口或目录无法使用 | 检查已有实例；更换端口时也要使用独立数据目录，并更新客户端连接地址 |
| 浏览器可以看界面，但不能连接服务 | 改用 `npm run desktop:dev` 打开的原生窗口 |
| Rust 断点不命中 | 核对 IDE 启动的是当前 debug exe，重新编译；不要附加到 Vite、Python 或 WebView2 子进程 |
| CLI 直接编译时报 `link.exe` 或 SDK 缺失 | 检查 MSVC C++ 构建工具、Windows SDK 和 Rust MSVC 工具链，重新打开终端后再编译 |
| 界面能连接，但模型调用失败 | 检查 Provider、独立模型配置和服务端凭据引用；查看实际测试结果与错误详情 |

结束开发时，在运行 `desktop:dev` 的终端按 Ctrl+C；如果通过 IDE 和单独的 Vite 调试，分别停止 IDE 调试和 Vite。需要结束 CoreService 时，在它自己的终端按 Ctrl+C。数据目录会保留供下次使用，停止服务不会自动清空数据。

## 修改后的最小验证

以下命令都在 `StudioClient` 目录运行，按修改范围选择，不必每次全部执行：

```powershell
npm run typecheck
npm test -- tests/channel-client.test.ts
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test transport
```

上面分别是前端类型检查、Channel 定向用例、Rust 传输用例。其他模块选择对应测试文件；需要多模块交付验收时再按 [测试说明](testing.md) 执行相关完整套件和真实服务联调。仅修改本文档时不需要重新运行程序测试或重新构建安装包。
