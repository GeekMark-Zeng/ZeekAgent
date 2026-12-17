---
status: current
reviewed: 2026-12-17
---

# Studio 桌面开发与分发

当前宿主为 Electron / TypeScript，React 和 Python CoreService 保持分离。历史迁移证据见[归档验收记录](../archive/verification/studio-client/electron-migration-2026-10-25.md)为准。旧开发手册中的 Cargo/Tauri 命令不再适用。

设置页采用常驻的纵向分类与本地内容搜索，默认主题跟随系统。侧栏、草稿保存、响应式布局及键盘规则见[设置导航与外观](../implementation/studio-client/settings-navigation.md)。

会话列表上方的搜索按钮统一查询标题和消息内容，字号可在常规设置中拖动滑杆按整数像素调整；入口、分页与取消保护见[会话搜索与整体字号](../implementation/studio-client/conversation-search-and-typography.md)。

## 开发启动

客户端构建采用 Vite 8 和 Rolldown，React、停靠面板、工作流与服务契约单独分包，语法高亮按需加载。升级后应同时检查生产构建与 `npm run test:desktop-live`，包括开发模式下的 Fast Refresh、窗口缩放、隐藏标签、键盘导航和内置服务重启。不要通过放开 CSP 或禁用渲染进程沙箱来解决开发脚本加载问题。

首轮支持 Windows x64。需要 Node.js 22.12 或以上、npm 和 uv 0.13.15 或以上。内置服务使用 CPython 3.12.16。默认浏览器验证复用 Electron 自带 Chromium，显式 WebKit 和 Node 在构建时准备；不再需要 WebView2 SDK／Runtime、专属 C++ 编译链或 Rust/Cargo。最终用户使用完整安装包，不需要自行安装 Python 或 Node。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm.cmd run desktop:dev
```

首次使用或重新安装依赖时，在上述目录先执行 `npm.cmd ci` 和 `npm.cmd run setup:electron`。之后日常启动只需要 `desktop:dev`。若只想打开已有构建，执行 `npm.cmd run desktop:run`。这两个命令都会以可见窗口启动 Electron，并清除父终端可能遗留的 Node 模式标志。

正常启动不设置 profile，不清空数据。`desktop:dev` 准备 Python 运行时、编译宿主、启动固定端口 Vite 与客户端。修改 React/CSS 可热更新；修改宿主、监督器或服务后，关闭客户端再构建重启。若构建提示运行时仍被占用，等待正常退出并核对日志，不强行删除运行时目录。

构建缓存记录构建机的 Node 版本。随 WebKit 分发的 Windows x64 Node 固定为 26.15.0，首次构建从 Node 官方发行目录获取，后续复用缓存前仍核对固定 SHA-256。升级构建机的 Node 或修改浏览器启动脚本后，下次准备会重新装配运行时。在 CoreService 源目录单独生成的开发用 `node.exe` 和许可证副本不会触发重建。

| 命令 | 用途 |
|---|---|
| `npm run build` | 类型检查、生产 React、主进程与 preload |
| `npm run desktop:run` | 运行已构建的开发客户端，使用原 core-dev 数据 |
| `npm run desktop:pack` | 准备运行时并生成 Windows 发行目录 |
| `npm run desktop:build` | 准备运行时、生成 NSIS 安装包并核对解包版 |
| `npm run test:windows-package` | 读取已生成的归档和可执行文件，校验打包入口、SHA-256 绑定及安全开关 |
| `npm run prepare:sidecar` | 按源码指纹装配完整 Python 运行时 |
| `npm run icons` | 从品牌源生成图标，仅在品牌变更时执行 |

发行目录在 `.dev/studio-client/releases/electron/win-unpacked`，安装包同目录。分发整个目录或安装包，不能只复制 exe。当前没有配置代码签名证书；不能把本地构建称为已签名发行。

## VS Code 调试

在 VS Code 打开仓库根目录，安装推荐的 Python 和 Python Debugger 扩展。在“运行和调试”选择 **ZeekAgent: Full stack**，按 F5。VS Code 和命令行共用桌面启动脚本。它检查随包运行时的源码指纹，构建主进程与 preload，启动本机 Vite，再打开 Electron。窗口关闭后，启动脚本会释放 Vite 端口。

如果 VS Code 显示“受限模式”，F5 需要当前仓库获得工作区信任。可以在“管理工作区信任”中查看这个仓库的状态。

| 断点位置 | 调试目标 |
|---|---|
| `StudioClient/src/` | React 页面。界面调试器按 `http://localhost:1420/*` 附加到 Studio 页面 |
| `StudioClient/desktop/main/`、`desktop/ipc/` | Electron 主进程 |
| `CoreService/src/` | 客户端实际调用的内置 Python 服务。源码映射到本次构建的随包 Python 代码 |

F5 使用正常开发数据，保留服务进程监管和浏览器配对。即使之前保存了外部服务地址，本次联合调试也连接内置服务，原连接偏好仍可在普通启动时使用。Python 调试器监听本机回环地址 `127.0.0.1:5678`，只有服务进程连接它；渲染器调试使用 9222。启动前应关闭占用同一开发数据或端口的旧客户端。若从旧版调试配置升级，并且终端仍有 `Studio: Vite` 后台任务，终止该任务一次，释放 1420。

React 和 CSS 支持热更新。修改 Python、主进程或 preload 后，停止调试，再按 F5。检查早期界面初始化或 preload 断点时，在界面调试器附加后刷新页面。Python 停在启动断点时，继续执行即可完成服务连接。

[VS Code 联合调试](https://code.visualstudio.com/docs/debugtest/debugging-configuration#_compound-launch-configurations) · [Python 调试](https://code.visualstudio.com/docs/python/debugging)

## 数据、日志与恢复

默认开发数据为 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，正式包为 `core`；连接配置在 `%APPDATA%\dev.zeekagent.studio\connection.json`。数据库格式由服务决定，客户端不升级、重置或删除不兼容的数据库。

### 开发库随版本升级

修改数据库版本或框架兼容性时，开发者在同一任务中负责让本机已有的 `core-dev` 适配新版本。目标版本以本次源码和随包 CoreService 的兼容性清单为准。保留外部服务、正式库、隔离测试配置和用户手动备份。

1. 在隔离目录用旧版本测试库验证升级、失败保护和重开。确认日常开发库的真实路径、当前版本和恢复状态，记录工作区、会话、消息、检查点等清单。库已是目标版本时只做核验。库不存在时不要新建空库来代替升级。
2. 确保没有需要保护的活动任务或未决操作，正常退出占用该目录的开发客户端，确认服务已停止。在 `StudioClient` 运行 `npm run prepare:sidecar`，核对随包运行时与源码一致。用随包 Python 对确认过的开发目录执行[离线维护](../implementation/core-service/storage-and-recovery.md)。使用服务支持的升级路径，保留目录锁、原库和恢复日志。遇到版本未知、恢复未完成或无法安全停服时先解决阻塞，不强制结束任务、不改版本号绕过检查。
3. 验证版本、完整性、外键及迁移前后的记录。通过 `npm run desktop:dev` 确认服务可连接，打开既有工作区、会话和检查点，核对内容。验证失败时保留恢复材料并说明原因。
4. 验证通过后核对旧副本的清单、来源、版本、内容差异和恢复依赖。只清理本次确认已无用途的开发库迁移或压实副本。不得按目录前缀或保留天数批量删除，也不得删除尚有未迁移数据、回退需求或用途不明的副本。交付时说明实际升级、验证与清理结果。

### 诊断与退出

客户端诊断在本地数据目录的 `logs/studio-dev.log` 或 `studio.log`，独立进程退出记录追加 `.process.log`；服务日志为 `core-dev.log` 或 `core.log`。日志保留类别和身份，不记录请求正文、API Key 或代理密码。

只在自动化验收中使用绝对 `STUDIO_PROFILE_DIR`，并按需要指定隔离的 `ZEEK_USER_HOME`。profile 同时隔离服务数据、日志、连接与 Chromium 状态。测试结束后移除环境覆盖，正常启动不依赖临时脚本。

外部模式连接已运行的本机回环服务，客户端不停止外部进程。关闭内置客户端会停止其服务；重启后按服务给出的代次、检查点和未知副作用状态恢复，不能重复发送原任务来替代恢复。

点击窗口关闭按钮后，窗口立即隐藏，桌面宿主继续完成浏览器清理、内置服务停服、存储刷新与渲染器关闭，完成后进程自动退出。退出标志拦截重复关闭及第二实例触发的窗口激活，确保一次退出只执行一轮清理。

诊断日志中的 `desktop_window_hidden.elapsed_ms` 记录进入退出流程到隐藏窗口的时间。`desktop_shutdown_browser_tabs`、`desktop_shutdown_browser_tasks`、`desktop_shutdown_service`、`desktop_shutdown_monitor`、`desktop_shutdown_storage` 和 `desktop_shutdown_renderer` 分别记录清理阶段的单调时钟耗时，`desktop_shutdown_completed` 记录总收尾耗时。阶段异常仍沿原错误路径上报，阶段耗时记录本身不代表该阶段成功。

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

Windows 构建固定 `electron-builder 27.0.0-alpha.17`。这是开发期预发布工具，不改变 Electron 运行时。`npm ci` 按仓库锁安装，不要单独替换 `glob` 或把回调式旧调用指向 Promise 接口。打包器按[上游 v27 配置](https://www.electron.build/docs/migration/v27-config-changes/)管理文件、原生模块和安全开关。首次构建需要下载配套工具集。离线时可将官方 `7zip@1.1.0/7zip-win-x64.tar.gz` 和 `nsis@2.0.4/nsis-bundle-3.13.tar.gz` 按相对路径保存在 `ELECTRON_BUILDER_CACHE` 指向的缓存中，由工具按内置校验值核对。不要向 v27 配置旧的 `ELECTRON_BUILDER_NSIS_DIR`。两种生产构建命令都会检查归档内容和 EXE。工具升级后按[本地验证记录](../archive/verification/shared/windows-packaging-2026-12-16.md)重新核对，签名与分发另行决定。

Windows 安装器通过 `build-resources/installer.nsh` 声明长路径支持，避免随包浏览器资源超过 260 字符时覆盖升级失败；不修改 Windows 系统策略。自定义很长的安装目录仍需所在系统已允许 Win32 长路径，否则选用较短目录。该行为与 NSIS 的 [ManifestLongPathAware](https://nsis.sourceforge.io/Docs/Chapter4.html) 和 Windows 的[长路径条件](https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation)一致。仅为独立测试设置 `STUDIO_TEST_NSIS_DIR` 为已校验的官方 NSIS bundle 根目录后，可运行 `npm run test:installer` 验证含中文的长路径重命名；未配置编译器时该用例显式跳过。

开发时运行受影响测试；共享模块整批交付可运行一次完整前端套件，修复后仅重跑失败项。CoreService 未修改时不重复执行整个服务测试套件。

开发模式可使用 Ctrl+Shift+I 打开 DevTools，正式构建禁止。React Network 面板不代表宿主全部 HTTP/SSE 流量；桥接断点放在 `src/bridge`，传输断点放在 `desktop/transport`。
