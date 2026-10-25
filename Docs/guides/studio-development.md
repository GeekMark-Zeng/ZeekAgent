---
status: current
reviewed: 2026-10-25
---

# Studio 桌面开发与分发

当前宿主为 Electron / TypeScript，React 和 Python CoreService 保持分离。迁移完成度以[验收记录](../verification/studio-client/electron-migration-2026-10-25.md)为准。旧开发手册中的 Cargo/Tauri 命令不再适用。

设置页采用常驻的纵向分类与本地内容搜索，默认主题跟随系统。侧栏、草稿保存、响应式布局及键盘规则见[设置导航与外观](../implementation/studio-client/settings-navigation.md)。

会话列表上方的搜索按钮统一查询标题和消息内容，字号可在常规设置中拖动滑杆按整数像素调整；入口、分页与取消保护见[会话搜索与整体字号](../implementation/studio-client/conversation-search-and-typography.md)。

## 开发启动

首轮支持 Windows x64。需要 Node.js 22.12 或以上、npm、uv；随包 WebView2 浏览器工具的构建仍需要 Windows 的 .NET/C++ 配套，客户端本身不再需要 Rust/Cargo。最终用户使用完整安装包，不需要自行安装 Python 或 Node。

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

## 数据、日志与恢复

默认开发数据为 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，正式包为 `core`；连接配置在 `%APPDATA%\dev.zeekagent.studio\connection.json`。数据库格式由服务决定，客户端不升级、重置或删除不兼容的数据库。

客户端诊断在本地数据目录的 `logs/studio-dev.log` 或 `studio.log`，独立进程退出记录追加 `.process.log`；服务日志为 `core-dev.log` 或 `core.log`。日志保留类别和身份，不记录请求正文、API Key 或代理密码。

只在自动化验收中使用绝对 `STUDIO_PROFILE_DIR`，并按需要指定隔离的 `ZEEK_USER_HOME`。profile 同时隔离服务数据、日志、连接与 Chromium 状态。测试结束后移除环境覆盖，正常启动不依赖临时脚本。

外部模式连接已运行的本机回环服务，客户端不停止外部进程。关闭内置客户端会停止其服务；重启后按服务给出的代次、检查点和未知副作用状态恢复，不能重复发送原任务来替代恢复。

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

`test:desktop-live` 使用临时 profile 和本机协议模型，检查真实服务/工作流/恢复；不等于外部 Provider 质量验收。实际 Provider、SDK 联网安装、原生对话框、像素与安装升级需要单独记录。`test:windows-icon` 需要先生成发行目录。

Windows 安装器通过 `build-resources/installer.nsh` 声明长路径支持，避免随包浏览器资源超过 260 字符时覆盖升级失败；不修改 Windows 系统策略。自定义很长的安装目录仍需所在系统已允许 Win32 长路径，否则选用较短目录。该行为与 NSIS 的 [ManifestLongPathAware](https://nsis.sourceforge.io/Docs/Chapter4.html) 和 Windows 的[长路径条件](https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation)一致。设置 `ELECTRON_BUILDER_NSIS_DIR` 为官方 NSIS bundle 根目录后，可运行 `npm run test:installer` 验证含中文的长路径重命名；未配置编译器时该用例显式跳过。

开发时运行受影响测试；共享模块整批交付可运行一次完整前端套件，修复后仅重跑失败项。CoreService 未修改时不因宿主迁移重复执行整个服务测试套件。

开发模式可使用 Ctrl+Shift+I 打开 DevTools，正式构建禁止。React Network 面板不代表宿主全部 HTTP/SSE 流量；桥接断点放在 `src/bridge`，传输断点放在 `desktop/transport`。
