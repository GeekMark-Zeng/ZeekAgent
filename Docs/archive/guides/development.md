---
status: expired
reviewed: 2026-10-18
---

# Studio 开发、运行与故障处理

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> 桌面宿主已于 2026-10-25 迁移至 Electron/TypeScript。本页的 Tauri/Cargo 操作仅为历史资料，当前命令见 [Studio 开发指南](../../guides/studio-development.md)。

> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

状态：当前开发运行手册。按 2026-10-18 源码核对。合并原开发构建、运行调试和运维说明；过去版本的升级步骤、测试数量和产物哈希属于历史记录。

## 运行结构与前置条件

Studio 使用 Tauri 2、Rust、React、TypeScript 和 Vite。业务通信路径为 `React → Tauri command / Channel → Rust HTTP/SSE → CoreService`；前端不直接请求 CoreService，也不读服务数据库。

默认内置模式随客户端启动 CoreService，初始化成功后返回实际回环地址。退出 Studio 会停止它拥有的内置服务。外部模式连接用户已经启动的独立服务，不认领其生命周期；当前服务地址只接受回环 HTTP(S)，不是任意远程主机。

Windows x64 源码构建需要 Node.js/npm、Rust/Cargo 的 MSVC 工具链、MSVC C++ 构建工具、Windows SDK、WebView2 Runtime 和 uv。准备脚本依次使用 `STUDIO_UV` 指定路径、仓库 `CoreService/.tools/bootstrap/Scripts/uv.exe`、PATH 中的 uv。最终用户不需要自行安装 Python、uv 或 Node.js。

CoreService 源码已经直接放在 `CoreService/src/`，Python 安装包名与模块入口仍为 `zeekagent`。使用已安装的源码环境或打包环境，不要添加旧的 `src/zeekagent` 路径或手工改 `sys.path`。

| 目录 | 职责 |
|---|---|
| `StudioClient/src/bridge` | Channel 命令、请求/订阅生命周期、文件传输调用 |
| `StudioClient/src/state` | 缓存、版本、快照、事件投影和任务观察 |
| `StudioClient/src/features` | 会话、轨迹、上下文、Provider、工作流、设置、资源与恢复 |
| `StudioClient/src/contracts` | 按 OpenAPI 生成的类型、操作与静态校验器 |
| `StudioClient/src-tauri/src/transport` | HTTP、SSE、错误、文件完整性和取消 |
| `StudioClient/src-tauri/src/sidecar` | 内置服务就绪、拥有关系、退出与日志 |
| `StudioClient/sidecar` | 原生启动器、Python 控制入口和随包检查 |
| `StudioClient/scripts` | 契约/Provider 元数据生成和运行时准备 |
| 根 `.dev/studio-client/` | 按 logs、reports、screenshots、profiles 等类别保存的临时开发证据，Git 忽略 |

完整模块结构由根文档索引中的项目结构说明维护。

## 启动桌面开发环境

日常开发直接使用默认数据目录启动，不需要独立 profile 或专用启动脚本。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent
Remove-Item Env:STUDIO_PROFILE_DIR -ErrorAction SilentlyContinue
Set-Location StudioClient
npm ci
npm run desktop:dev
```

该命令准备 Sidecar、启动 Vite `localhost:1420`、Tauri 和内置服务。第一次准备固定 Python 3.12.14，按 CoreService 锁文件安装依赖并构建 wheel/启动器；源码和锁文件未变化时复用指纹缓存。无需另开终端启动内置 CoreService。

仅在自动化验收或需要隔离数据的实验中，才设置绝对 `STUDIO_PROFILE_DIR`，并可将 `ZEEK_USER_HOME` 指向该测试目录的 `user-home/`。这两个环境变量不是正常启动的前置条件；结束实验后应移除当前进程中的覆盖值。

| 命令 | 行为 |
|---|---|
| `npm run desktop:dev` | 完整桌面开发链路，管理内置服务 |
| `npm run dev` | 只启动浏览器前端预览，无原生服务连接能力 |
| `npm run prepare:sidecar` | 准备随包运行时，按源码指纹复用 |
| `npm run prepare:sidecar -- --force` | 强制重新装配运行时 |
| `npm run desktop:build` | 生产前端、Rust、Sidecar 和 Windows 安装包 |

修改 React/CSS 时使用 Vite 热更新。修改 Rust 或 CoreService 源码后，停止原桌面开发进程并重新启动；准备脚本检查服务源码变化，当前 Python 服务不会自动重载。前端热更新不等于安装包已更新。

Windows 上可从资源管理器直接打开构建产物。若从 MSIX 应用宿主内启动，须留意宿主的 AppData 重定向：不要将重定向目录中的旧数据库和真实目录中的 WAL 混用，也不要为绕过路径校验削弱备份或文件保护。正常桌面启动不需要为此创建独立 profile。

## 数据、连接与当前格式

| 内容 | 默认位置 |
|---|---|
| 内置地址 | `http://127.0.0.1:<系统分配端口>/`，以连接窗口为准 |
| 开发服务数据 | Tauri `app_local_data_dir/core-dev` |
| 正式服务数据 | Tauri `app_local_data_dir/core` |
| 客户端日志 | `app_log_dir/studio-dev.log` 或 `studio.log` |
| 服务日志 | `app_log_dir/core-dev.log` 或 `core.log` |
| 连接模式和外部地址 | Tauri `app_config_dir/connection.json` |

Windows 默认本地数据通常在 `%LOCALAPPDATA%\dev.zeekagent.studio`，连接配置通常在 `%APPDATA%\dev.zeekagent.studio`。实际路径应查看连接窗口。设置绝对 `STUDIO_PROFILE_DIR` 后，服务数据、连接配置和日志进入该 profile；此选项不隔离 WebView 的主题、字体等外观偏好。

当前数据库格式为 **current-8**。2026-10-18 按用户明确授权、不备份初始化默认开发空库并完成正常启动，旧会话及 Provider 配置不保留；这属于一次授权维护操作。默认开发数据库位于 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，正常启动直接使用该目录。程序新建当前格式，已有文件格式不匹配时明确拒绝，不自动升级、迁移、重置或删除旧开发数据库。开发阶段允许在明确授权后停服并初始化默认空库，无需为每次格式变更长期维护独立 profile；临时隔离验收仍可使用 profile。重试同一个旧目录不能修复格式问题。当前连接配置要求 `mode` 和 `endpoint`；缺少配置文件时采用内置默认，文件内容不完整时报告错误。

重置开发数据库后，保留的 `config.yaml` 可能仍引用已删除凭据。此时需要在 Provider 编辑器重新保存认证，或使用完整空 profile；配置中保留凭据 ID 不会恢复密钥。

WebView 本地存储只负责外观、布局、工作流草稿和必要的 Job 观察信息，Provider 密钥不存入其中。消息、运行、文件来源、检查点和凭据由 CoreService 管理。正式会话历史不能通过删除临时日志替代服务数据维护。

从 MSIX 打包的维护工具（包括桌面 Codex 的子进程）直接检查 AppData 时，先核对数据库与 `-wal` 文件最终解析到的物理目录。Windows 会将工具的私有缓存与真实 AppData 合并展示；旧私有 `zeek.db` 可能遮挡真实数据库，而 `zeek.db-wal` 仍来自真实目录，形成错误文件组。文件组不一致时停止 SQL 修复，先保留并隔离工具自己的旧副本，再结合实际服务接口和完整性检查验证；不能仅凭混配路径的损坏报告就重置运行库。备份也应记录最终物理路径和文件哈希，参见 [Microsoft 的 AppData 重定向说明](https://learn.microsoft.com/windows/msix/desktop/desktop-to-uwp-behind-the-scenes#file-system)。

## 生命周期与任务恢复

内置服务启动绑定动态回环端口，完成 lifespan 后通过私有就绪消息返回地址和启动身份。前端请求等待 Rust 管理的同一次启动结果，不探测固定端口或回退访问其他服务。

正常退出先取消客户端传输，再请求服务优雅退出；超时清理拥有的进程树。Windows 启动器使用 Job Object 管理后代，父进程控制管道 EOF 也触发退出。切换外部连接时，本次已启动内置服务保留到 Studio 退出，避免切换界面直接中断其中任务。

关闭 Studio 可能中断内置任务，但不等于业务“取消”。再次启动检查服务返回的暂停、待审批、待输入或恢复状态。恢复先核对未知副作用和确认检查点；取消客户端订阅也不等于取消运行。

运行中的 UltraBuild/Build 切换由服务的交接 API 完成，等待命令和活动 worker 安全停稳，未确认副作用先核对。待回答问题及尚未执行、摘要一致的审批动作在事务中转交目标运行；模式切换可以完成，目标仍等待用户处理。不要用 PATCH 活动模式或再次发送原任务代替安全交接。当前 Agent 会话、上下文、底栏 Token 和轨迹共享归属；不存在独立 RunDetails 面板和固定消息数据能力。

Context 的 observed 记录来自模型调用入口，不是远端已收包或推理成功的证明。本地凭据解析或连接随后失败时，仍可能有已捕获的输入；应同时核对 Attempt、运行诊断和 Provider 用量。

## 前端与 Rust 调试

桌面开发窗口按 Ctrl+Shift+I，或打开 Inspect，可查看 WebView DevTools。生产构建未启用 DevTools。Elements 检查布局，Sources 在 TypeScript 设置断点，Console 查看前端诊断；Network 不包含完整 Rust HTTP/SSE 流量。

前端请求断点可放在 `src/bridge/channel-client.ts`，资源与事件投影在 `src/state/`。界面发生 React 错误时保留外壳，使用重新打开页面和错误详情核对；UI 停止更新不证明服务任务已结束。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
$env:RUST_BACKTRACE = '1'
npm run desktop:dev -- --verbose
```

Rust panic 日志使用强制回溯，不依赖环境变量才能保存；`--verbose` 增加 CLI 诊断，不自动打印请求正文。Rust 重编译会重启桌面和内置服务，调试长任务时可使用下面的外部模式。

使用 CodeLLDB 调试 Rust 时，先准备 Sidecar，执行 `cargo build --manifest-path src-tauri/Cargo.toml --bin zeekagent-studio`，单独启动 `npm run dev`，再调试 `StudioClient/src-tauri/target/debug/zeekagent-studio.exe`。IDE 必须保留桌面默认 feature；`--no-default-features` 用于传输测试，不能用来运行桌面入口。

## 外部服务与 Python 调试

需要 Python 源码断点，或希望关闭客户端后服务继续运行时，在独立终端启动 CoreService：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\CoreService
uv sync --locked
$env:ZEEK_USER_HOME = [IO.Path]::GetFullPath('..\.dev\core-service\profiles\manual\user-home')
uv run --locked python -m zeekagent --host 127.0.0.1 --port 8766 --data-dir ..\.dev\core-service\profiles\manual\core
```

随后在 Studio 连接窗口选外部模式并填写 `http://127.0.0.1:8766`。下次启动保留该模式；Studio 不会启动、关闭该外部服务。无 PATH 中 uv 时，使用 `.\.tools\bootstrap\Scripts\uv.exe`。

```powershell
curl.exe --fail --show-error http://127.0.0.1:8766/api/v1/health
```

Python IDE 选择 `CoreService/.venv/Scripts/python.exe`、模块 `zeekagent`、工作目录 `CoreService` 和上面的参数。同一数据目录不能启动两个实例；当前 CLI 不自动重载 Python，也不默认记录逐请求 access log。

内置服务忽略 `ZEEK_HOST`、`ZEEK_PORT`、`ZEEK_DATA_DIR` 和 `ZEEK_ALLOWED_ORIGINS`，地址及数据目录由 Rust 管理。其他环境凭据和用户来源配置应按服务文档设置；环境变量认证值在 CoreService 进程中解析，修改后需重新启动继承环境的进程。

## 构建、契约与分发

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run contracts
npm run check:contracts
npm run check:locales
npm run typecheck
npm run desktop:build
```

生成器读取本仓库规范 OpenAPI 和 Provider 目录/锁文件，生成前端类型、静态校验器、Rust 操作白名单和文档清单。不得手工修改生成产物掩盖漂移。React 的请求校验使用生成 ESM，不加入运行时 Ajv 编译、`unsafe-eval` 或 CoreService `fetch`。

准备的 Python 运行时位于 `src-tauri/resources/core-runtime`，Tauri 构建复制到相应 debug/release 的 `core-runtime`。复制前清理受控目标，避免旧模块和 dist-info 残留；不清理用户数据或源码资源。

Windows 构建产物：

| 产物 | 路径 |
|---|---|
| Debug 桌面 | `src-tauri/target/debug/zeekagent-studio.exe` |
| Release 桌面 | `src-tauri/target/release/zeekagent-studio.exe` |
| Release Sidecar | `src-tauri/target/release/zeekagent-core.exe` |
| Release Python/CoreService | `src-tauri/target/release/core-runtime/` |
| NSIS 安装包 | `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` |

直接分发构建目录中的 exe 时保留相邻 Sidecar 和 `core-runtime`，不能只复制 Studio 单个 exe。构建前关闭使用目标目录文件的实例。开发日志、临时 profile、构建缓存、运行时和安装包不提交 Git；当前未配置代码签名凭据，准备脚本仅支持 Windows x64。

服务源码一致性需检查最终构建副本，不能只检查源资源。可用 `STUDIO_TEST_RUNTIME_DIR` 指向 release `core-runtime` 再运行打包检查。旧 release 历史哈希不是当前源码的新交付证明。

## 按变更范围验证

只执行受影响模块。代码新行为和缺陷修复需要有意义的回归；纯文案、格式和样式不增加镜像实现的测试。多模块整批交付可执行一次完整套件，修复失败后只重跑失败测试。

```powershell
npm run typecheck
npm run check:locales
npm run check:contracts
npm run test:contracts
npm test -- tests/connection-dialog.test.tsx tests/channel-client.test.ts
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test sidecar_config
npm run test:sidecar
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_sidecar -- --ignored --test-threads=1
```

最后两项需要先准备 Sidecar，使用隔离 profile 检查真实内置服务和退出清理。其他 `live_core`、`live_followup`、`live_resources`、`live_lifecycle` 和 `live_workflow` 按改动选择执行；默认忽略的联网 SDK 安装测试应单独决定，不能把锁检查当成全部实际安装。

功能工作区测试夹具应放系统临时目录等独立位置，避免嵌套在 Git 仓库下改变工作区类型判定；日志和报告仍归根 `.dev/`。真实模型、账号权限、外部 MCP、Docker 和其他 OS 单独记录验收，协议替身不等于模型质量得分。

## 日志与故障定位

连接窗口显示服务和客户端诊断日志的完整路径。默认 Windows 日志位于 `%LOCALAPPDATA%\dev.zeekagent.studio\logs`；独立 profile 使用其中的 `logs/`。

| 日志 | 用途 |
|---|---|
| `studio-dev.log` / `studio.log` | 客户端启动退出、服务生命周期、HTTP 操作失败、订阅和前端诊断；4 MiB 轮转并保留两份历史 |
| `studio-dev.panic.log` / `studio.panic.log` | 常规日志锁不可用时保存 panic 的备用记录 |
| `studio-dev.process.log` / `studio.process.log` | Windows 独立监测器记录原生退出码；1 MiB 轮转 |
| `core-dev.log` / `core.log` | 内置服务标准错误和 Python faulthandler |

日志不主动保存请求/响应正文或密钥，前端异常只报告类型和栈帧位置，并有速率限制。原生强制结束、堆异常或断电可能不执行 panic hook；需要结合 Windows 事件和可用转储，不能将连接断开直接认定为 Python 服务崩溃。未确定根因的历史崩溃保持未确定。

| 现象 | 检查与处理 |
|---|---|
| Sidecar 缺失 | 开发环境重新 prepare；安装环境确认完整安装包和相邻资源。 |
| Sidecar 就绪前退出 | 查看结构化启动原因、日志和实际 data_dir；检查格式、目录锁和运行时完整性。 |
| 数据格式不匹配 | 当前仅 current-8；按授权停服初始化默认开发空库，或临时使用隔离 profile；程序不会自动升级或重置旧文件。 |
| 启动超时 | 检查初始化日志和持有同一数据目录的实例；等待就绪不能用端口探测假成功。 |
| 外部连接拒绝 | 确认服务已启动、回环地址正确，并检查 health。 |
| Vite 1420 被占用 | 结束自己此前的开发实例，避免两套 Vite/desktop:dev 共用端口。 |
| 本地凭据缺失 | 配置可能保留已删除凭据 ID；Provider 编辑认证后测试，不自动清空 Provider。 |
| Provider 请求失败 | 按本地凭据、鉴权、权限、路由、限流、超时、连接、参数或远端错误分类处理。 |
| 412/428 版本冲突 | 刷新资源重新审核，不自动覆盖新版本或换幂等键重放写操作。 |
| SSE 410 | 重取冻结快照及分页，再续订；不跳到最新而丢失历史。 |
| 文件下载失败 | 核对产物长度/摘要和请求 ID，已有文件不被失败下载覆盖。 |
| 运行或切换要求恢复 | 先核对未知副作用，再显式使用版本/代次/检查点恢复，不重复执行任务。 |
| 页面开发正常、桌面失败 | 检查 WebView2、架构、MSVC 和完整运行时；浏览器无原生桥接是预期。 |

数据库备份/恢复遵循停服、清单校验、恢复报告和显式启用流程；恢复数据库不恢复当前配置、密钥或项目文件。Docker 模式需要可选依赖、引擎和预先准备的镜像；Studio 不自动下载模型权重、拉取镜像或虚构在线恢复接口。

历史版本变更、原生崩溃调查、真实小游戏实测和旧构建哈希从根文档索引进入对应历史报告；当前命令和能力以本手册及当前源码为准。
