---
status: current
reviewed: 2026-11-02
---

# Studio 桌面开发与分发

当前宿主为 Electron / TypeScript，React 和 Python CoreService 保持分离。历史迁移证据见[归档验收记录](../archive/verification/studio-client/electron-migration-2026-10-25.md)为准。旧开发手册中的 Cargo/Tauri 命令不再适用。

设置页采用常驻的纵向分类与本地内容搜索，默认主题跟随系统。侧栏、草稿保存、响应式布局及键盘规则见[设置导航与外观](../implementation/studio-client/settings-navigation.md)。

会话列表上方的搜索按钮统一查询标题和消息内容，字号可在常规设置中拖动滑杆按整数像素调整；入口、分页与取消保护见[会话搜索与整体字号](../implementation/studio-client/conversation-search-and-typography.md)。

## 开发启动

首轮支持 Windows x64。需要 Node.js 22.12 或以上、npm、uv。默认浏览器验证复用 Electron 自带 Chromium，显式 WebKit 和 Node 在构建时准备；不再需要 WebView2 SDK／Runtime、专属 C++ 编译链或 Rust/Cargo。最终用户使用完整安装包，不需要自行安装 Python 或 Node。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm ci
npm run setup:electron
npm run desktop:dev
```

Electron 45 将运行时安装作为显式步骤。下载失败时检查网络/代理；不要关闭 TLS 校验或使用未校验的二进制。打包复用 `node_modules/electron/dist`，避免重复下载。

正常启动不设置 profile，不清空数据。`desktop:dev` 准备 Python 运行时、编译宿主、启动固定端口 Vite 与客户端。修改 React/CSS 可热更新；修改宿主、监督器或服务后，关闭客户端再构建重启。若构建提示运行时仍被占用，等待正常退出并核对日志，不强行删除运行时目录。

| 命令 | 用途 |
|---|---|
| `npm run build` | 类型检查、生产 React、主进程与 preload |
| `npm run desktop:run` | 运行已构建的开发客户端，使用原 core-dev 数据 |
| `npm run desktop:pack` | 准备运行时并生成 Windows 发行目录 |
| `npm run desktop:build` | 准备运行时并生成 NSIS 安装包 |
| `npm run prepare:sidecar` | 按源码指纹装配完整 Python 运行时 |
| `npm run icons` | 从品牌源生成图标，仅在品牌变更时执行 |

发行目录在 `.dev/studio-client/releases/electron/win-unpacked`，安装包同目录。分发整个目录或安装包，不能只复制 exe。当前没有配置代码签名证书；不能把本地构建称为已签名发行。

## VS Code 调试

用 VS Code 打开仓库根目录 `ZeekAgent`，使用根 `.vscode/launch.json` 和 `.vscode/tasks.json`。不需要单独打开 `StudioClient`。Electron 调试使用 VS Code 自带的 JavaScript Debugger，无需安装旧的 Chrome Debugger、Electron 专用扩展或 Rust 调试扩展。

先在 `StudioClient` 完成上面的 `npm ci` 和 `npm run setup:electron`，并关闭正在运行的普通客户端与 `desktop:dev`。默认调试继续使用正常的开发数据；现有单实例锁会阻止同一数据目录同时运行两个客户端，Vite 1420 和 renderer 调试端口 9222 也不能被其他进程占用。

在“运行和调试”选择以下入口，然后按 F5：

| 调试入口 | 用法 |
|---|---|
| `Studio: Electron (main + renderer)` | 默认推荐。先准备随包服务、构建 main/preload，再等待 Vite 就绪，启动 Electron 并自动附加界面调试器 |
| `Studio: Electron (main only)` | 只调试 `desktop/` 的主进程、IPC、网络和生命周期；仍打开真实界面 |
| `Studio: Attach renderer` | 附加上述 Electron 暴露的 9222 端口，调试 `src/` 和 preload；也用于界面重载后重新附加 |
| `CoreService: Python (external)` | 可选，使用 `CoreService/.venv/Scripts/python.exe` 启动独立的 Python 服务，需下述微软扩展 |

主进程断点可放在 `desktop/main/index.ts`、`desktop/ipc/host.ts`、`desktop/transport/`；React 断点放在 `src/bridge/`、`src/state/` 或对应组件。renderer 调试器按 `http://localhost:1420/*` 选择应用页面，避免附加到其他目标。`desktop/preload/index.ts` 属于界面进程；需要检查启动早期 preload 时，在界面调试器已连接后重载页面。

React/CSS 修改由 Vite 热更新；main/preload 修改后结束主进程调试并重新 F5，前置任务会重建带 sourcemap 的输出。主进程停在创建窗口之前时，界面尚不存在；先继续主进程，若界面附加超时，再手动运行 `Studio: Attach renderer`。

开发页面沿用宿主 CSP，禁止任意内联脚本。React 的 HTML 注入钩子安排在 Vite 内置处理之前，使 Fast Refresh 初始化脚本被 Vite 代理为同源外部模块，避免出现 `@vitejs/plugin-react can't detect preamble` 和白屏；不增加脚本 `unsafe-inline`，不关闭沙箱。修改 Vite 配置后重新启动调试；若仍保留旧后台任务，先终止 `Studio: Vite` 再 F5。

结束联合调试会同时结束附加的 renderer 会话。Vite 是独立后台任务，可在再次调试时复用；全部结束后，通过“终端 → 终止任务”选择 `Studio: Vite` 释放 1420 端口。需要让服务执行正常停服流程时，先关闭客户端窗口。

### Python 服务断点与可选扩展

仓库 `.vscode/extensions.json` 推荐微软官方 [Python](https://marketplace.visualstudio.com/items?itemName=ms-python.python) 和 [Python Debugger](https://marketplace.visualstudio.com/items?itemName=ms-python.debugpy)。只调试 Electron 时无需安装；需要进入服务端调用栈时，在扩展面板安装这两个扩展。

1. 在 `CoreService` 执行 `uv sync --locked`，准备 `.venv`。
2. 运行 `CoreService: Python (external)`，服务监听 `http://127.0.0.1:8766`，使用 `.dev/core-service/profiles/vscode/` 下独立的数据与用户配置，不自动复制当前开发库或凭据。
3. 再启动 Electron 调试，在连接窗口选择 external 并填写该地址；在 `CoreService/src/` 设置断点。客户端不会自动附加到内置 Python 子进程。
4. 结束后停止 Python 调试；下一次正常使用前按需要切回 managed。客户端会保存连接模式，调试器停止不等于连接设置自动恢复。

调试配置依据 [Electron 的 VS Code 调试说明](https://www.electronjs.org/docs/latest/tutorial/debugging-vscode)和 [VS Code JavaScript Debugger 选项](https://github.com/microsoft/vscode-js-debug/blob/main/OPTIONS.md)。正常生产构建不开放这些调试端口。

## 数据、日志与恢复

默认开发数据为 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，正式包为 `core`；连接配置在 `%APPDATA%\dev.zeekagent.studio\connection.json`。数据库格式由服务决定，客户端不升级、重置或删除不兼容的数据库。

客户端诊断在本地数据目录的 `logs/studio-dev.log` 或 `studio.log`，独立进程退出记录追加 `.process.log`；服务日志为 `core-dev.log` 或 `core.log`。日志保留类别和身份，不记录请求正文、API Key 或代理密码。

只在自动化验收中使用绝对 `STUDIO_PROFILE_DIR`，并按需要指定隔离的 `ZEEK_USER_HOME`。profile 同时隔离服务数据、日志、连接与 Chromium 状态。测试结束后移除环境覆盖，正常启动不依赖临时脚本。

外部模式连接已运行的本机回环服务，客户端不停止外部进程。关闭内置客户端会停止其服务；重启后按服务给出的代次、检查点和未知副作用状态恢复，不能重复发送原任务来替代恢复。

## 代码行宽与格式整理

代码行宽尽量控制在 120 列以内，优先拆分长声明、条件、参数列表与链式调用。整理只影响排版，不改变分支、执行顺序、权限规则、接口或字符串值。用户级规则维护在 `C:\Users\84579\.codex\AGENTS.md`。

本项目沿用现有 Prettier 和 Python 格式器，只对确有超宽代码的文件进行整理，不批量重写其他文件。长 URL、正则、嵌入命令、展示示例与生成模板若无法安全换行，保留原值；`src/contracts/` 中的生成代码通过生成器维护，不为行宽手工修改压缩校验器或破坏生成一致性。

纯格式修改不新增行为测试；用语法树与字面量比较、现有受影响测试和构建确认等价。涉及宿主入口时，再检查实际启动；不为了排版变更重置开发数据或重跑无关任务。

## 按范围验证

```powershell
npm run typecheck
npm run check:contracts
npm run check:locales
npm run test:contracts
npm test -- tests/channel-client.test.ts
npm run test:build
npm run test:sidecar
npm run test:desktop-live
npm run test:windows-icon
npm run docs:index
npm run check:docs
```

`test:desktop-live` 使用临时 profile 和本机协议模型，检查真实服务/工作流/恢复；同时验证实际开发入口在 CSP 下能够渲染，确保渲染进程仍处于 OS 沙箱且页面不能访问 Node。仅运行该项可用 `npm run test:desktop-live -- tests/desktop-development-live.test.ts`。已有的本项目 Vite 服务会复用，测试只关闭自己启动的服务，不等于外部 Provider 质量验收。实际 Provider、SDK 联网安装、原生对话框、像素与安装升级需要单独记录。`test:windows-icon` 需要先生成发行目录。

Windows 安装器通过 `build-resources/installer.nsh` 声明长路径支持，避免随包浏览器资源超过 260 字符时覆盖升级失败；不修改 Windows 系统策略。自定义很长的安装目录仍需所在系统已允许 Win32 长路径，否则选用较短目录。该行为与 NSIS 的 [ManifestLongPathAware](https://nsis.sourceforge.io/Docs/Chapter4.html) 和 Windows 的[长路径条件](https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation)一致。设置 `ELECTRON_BUILDER_NSIS_DIR` 为官方 NSIS bundle 根目录后，可运行 `npm run test:installer` 验证含中文的长路径重命名；未配置编译器时该用例显式跳过。

开发时运行受影响测试；共享模块整批交付可运行一次完整前端套件，修复后仅重跑失败项。CoreService 未修改时不重复执行整个服务测试套件。

开发模式可使用 Ctrl+Shift+I 打开 DevTools，正式构建禁止。React Network 面板不代表宿主全部 HTTP/SSE 流量；桥接断点放在 `src/bridge`，传输断点放在 `desktop/transport`。
