# 运行与调试指南

S77（2026-10-10）：客户端自动保存 Rust panic 回溯、连接故障和前端错误栈；日志路径与已知崩溃证据见[原生崩溃与运行日志](native-crash-diagnostics.md)。新版客户端／内置服务需要重启后生效；前端热更新不会替换 Rust 进程或加载新的服务代码。

2026-10-12：应用只支持当前数据格式，旧开发数据库不自动升级。当前服务使用 `current-2` 格式，包含[流式消息存储去重](../../CoreService/docs/implementation/stream-storage.md)。按下面的独立 profile 命令可从空环境验证；目录职责见[项目结构](../../docs/project-structure.md)，临时日志和测试数据规则见[开发产物管理](../../docs/development-artifacts.md)。

S96：数据格式不匹配时，连接窗口明确显示原因和数据目录。重试同一旧目录不会修复格式；需要选择当前格式的新 profile，不恢复旧升级链。本机旧数据后来已按用户明确要求清理，过程见[内置服务启动修复](../../docs/verification/2026-10-12-service-startup.md)。这不是应用启动时自动删除数据的行为。

适用于 Windows x64，更新日期：2026-10-12。命令以仓库位于 `C:\Repos\AgentExplorer\ZeekAgent` 为例。

## 客户端会一起启动 CoreService 吗？

**会。现在默认使用内置 Sidecar：启动 Studio 会启动随包提供的 CoreService，等待初始化完成后自动连接；退出 Studio 会关闭本次客户端拥有的 CoreService。**

客户端也保留「外部 CoreService」模式。选择并连接外部服务后，后续启动复用该模式，Studio 不负责启动或停止外部服务。

| 启动方式 | 默认内置模式的行为 |
|---|---|
| `npm run desktop:dev` | 准备 Sidecar，启动 Vite、Tauri 和内置 CoreService，自动连接 |
| 安装后的 Studio／release 程序 | 从安装目录启动内置 CoreService，不需要系统安装 Python 或 uv |
| `npm run dev` | 只启动 Vite；浏览器没有原生 Sidecar／HTTP 桥接能力 |
| `uv run --locked zeekagent` | 只启动独立 CoreService，供外部服务模式使用 |

连接配置必须包含当前格式的 `mode` 和 `endpoint`。缺少配置文件时使用内置模式；格式不完整时提示错误，不自动补齐旧配置。新建独立 profile 可生成当前配置，旧文件保持原样。

## 最快的开发启动方式

构建电脑需要 Node.js/npm、Rust/Cargo 的 MSVC 工具链、MSVC C++ 构建工具、Windows SDK、WebView2 Runtime 和 uv。uv 使用 PATH 中的命令，或仓库现有的 `CoreService/.tools/bootstrap/Scripts/uv.exe`；也可通过 `STUDIO_UV` 指定完整路径。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent
$profilePath = Join-Path (Get-Location) '.dev/studio-client/profiles/manual'
New-Item -ItemType Directory -Force $profilePath | Out-Null
$env:STUDIO_PROFILE_DIR = (Resolve-Path $profilePath).Path
$env:ZEEK_USER_HOME = Join-Path $profilePath 'user-home'
Set-Location StudioClient
npm ci
npm run desktop:dev
```

**不需要再打开一个终端手动启动 CoreService。** 第一次启动会下载固定的 Python 3.12.14，按 `CoreService/uv.lock` 安装带哈希校验的运行依赖，构建 CoreService wheel 和 Rust Sidecar 启动器。之后源码与锁文件没有变化时复用生成的运行时。

桌面窗口打开后，客户端会自动等待服务就绪。右上角「本地服务」中可以查看模式、实际地址、数据目录和日志位置；启动失败时可在那里重试连接。地址由系统分配，不需要填写固定端口。

连接成功后，在「设置 → 工作区」注册目录，在「设置 → 服务商与模型」配置服务商、独立模型及凭据引用，然后创建会话。模型调用仍需要有效的模型配置和凭据；Git、Docker 引擎及项目自己的工具链按实际功能准备。

只想预先生成 Sidecar 或强制重新构建时：

```powershell
npm run prepare:sidecar
npm run prepare:sidecar -- --force
```

修改 CoreService 源码后，停止桌面开发进程并重新运行 `npm run desktop:dev`，准备脚本会检测源码变化。Python 源码修改不会自动重载当前 Sidecar。

## 地址、数据与退出行为

| 内容 | 默认位置或规则 |
|---|---|
| 内置服务地址 | `http://127.0.0.1:<系统分配端口>/`，每次启动可能不同 |
| Vite | `http://localhost:1420`，仅用于前端开发 |
| 开发版服务数据 | Tauri `app_local_data_dir/core-dev` |
| 正式版服务数据 | Tauri `app_local_data_dir/core` |
| Sidecar 日志 | Tauri `app_log_dir/core-dev.log` 或 `core.log` |
| 连接模式与外部地址 | Tauri `app_config_dir/connection.json` |

Windows 下 `app_local_data_dir` 通常是 `%LOCALAPPDATA%\dev.zeekagent.studio`，`app_config_dir` 通常是 `%APPDATA%\dev.zeekagent.studio`。实际路径以连接窗口显示为准。开发版和正式版的数据目录分开，连接模式设置可能共用。

独立验收或多配置调试时可在启动 Studio 前设置 `STUDIO_PROFILE_DIR` 为绝对目录；服务数据、连接配置和日志将放在该目录下，运行时位置不变。该选项只隔离服务相关文件，不隔离 WebView 的外观偏好。

内置服务忽略 `ZEEK_HOST`、`ZEEK_PORT`、`ZEEK_DATA_DIR` 和 `ZEEK_ALLOWED_ORIGINS`，地址和数据目录由 Rust 管理；其他 CoreService 环境配置及凭据引用仍可使用。数据目录不会随着退出自动删除。它与原来的 `~/.zeek` 分开，但注册的工作区指向真实项目文件。

正常退出先取消客户端传输，再通过私有 stdin 管道请求 CoreService 优雅停服。超时会清理客户端拥有的 Sidecar 进程树。父进程意外退出时，管道 EOF 和 Windows Job Object 提供退出清理。

**关闭内置模式的 Studio 会中断仍在运行的服务任务。** 这不等于调用业务「取消」接口；再次启动后应检查服务报告的中断／恢复状态。如果希望关闭 Studio 后任务继续执行，请使用独立 CoreService 和外部连接模式。

切换到外部连接时，已经由本次 Studio 启动的内置服务会保留到 Studio 退出，避免在切换界面时中断它的任务。新启动且配置为外部模式的 Studio 不会启动 Sidecar。

## 前端调试

桌面窗口使用一体化标题栏：右上角的最小化、最大化／还原、关闭按钮位于原有顶部导航中。拖动顶部空白处、标题文字或左侧品牌区域可移动窗口，双击拖动区域切换最大化。窗口按钮支持中英文提示和深浅主题；关闭按钮仍执行正常退出及 Sidecar 清理。

运行 `npm run desktop:dev` 后，在桌面窗口按 **Ctrl + Shift + I**，或右键选择 **Inspect**，打开 WebView 开发者工具。生产构建未启用 DevTools，参见 [Tauri 调试文档](https://v2.tauri.app/develop/debug/)。

- **Elements**：检查布局、主题、字体和 Tooltip。
- **Console**：查看前端异常和调试输出。
- **Sources**：在 TypeScript 中设置断点，观察状态与 Channel 消息。

React／CSS 保存后由 Vite 更新界面。仅做静态界面调整也可运行 `npm run dev`，但真实连接、流式消息及文件功能需要桌面窗口。

业务路径仍是 `React → Tauri command / Channel → Rust → CoreService`。DevTools 的 Network 面板不会显示完整的 Rust HTTP／SSE 流量。前端可在 [Channel bridge](../src/bridge/channel-client.ts) 和 [资源状态](../src/state/api.ts) 设置断点；服务请求尚未就绪时会明确拒绝，不会退回默认端口访问其他服务。

## Rust 调试

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
$env:RUST_BACKTRACE = "1"
npm run desktop:dev -- --verbose
```

`--verbose` 增加 Tauri CLI 诊断输出，`RUST_BACKTRACE` 显示 panic 调用栈，不会自动打印全部 HTTP 请求体。Sidecar 的服务日志在连接窗口标明的文件中，启动前超过 2 MiB 时轮换保留一个 previous 日志。

Rust 热重载会重启桌面进程及其内置服务，数据保留。调试长时间运行的服务任务时，可以使用下面的外部模式，避免客户端重新编译影响服务执行。

### 可选：VS Code 断点

安装 CodeLLDB，并用 VS Code 打开整个 `ZeekAgent` 仓库。先停止已有的 `desktop:dev`，然后在终端运行：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run prepare:sidecar
cargo build --manifest-path src-tauri/Cargo.toml --bin zeekagent-studio
npm run dev
```

在仓库根目录的 `.vscode/launch.json` 中合入以下配置，保留已有配置：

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

在 [Sidecar 管理器](../src-tauri/src/sidecar/mod.rs)、[启动与退出](../src-tauri/src/sidecar/process.rs)、[请求桥接](../src-tauri/src/bridge.rs) 或 [传输层](../src-tauri/src/transport/client.rs) 设置断点，再按 F5。桌面启动本身会管理 Sidecar；上述 IDE 配置不会自动启动 Vite，也不会自动重新编译 Rust。

修改 Rust 后停止调试、重新执行 `cargo build`，再按 F5。不要对桌面构建使用 `--no-default-features`，它会禁用桌面入口。IDE 示例参考 [Tauri 的 VS Code 调试说明](https://v2.tauri.app/develop/debug/vscode/)，未将 IDE 自动断点流程列为已实机验收。

## 外部模式与 Python 调试

需要直接调试 CoreService 源码，或希望它独立持续运行时，在单独终端启动：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\CoreService
uv sync --locked
$env:ZEEK_USER_HOME = [IO.Path]::GetFullPath('..\.dev\core-service\profiles\manual\user-home')
uv run --locked python -m zeekagent --host 127.0.0.1 --port 8766 --data-dir ..\.dev\core-service\profiles\manual\core
```

然后在 Studio 的「本地服务」中选择「外部 CoreService」，填入 `http://127.0.0.1:8766` 并连接。下次启动会保留外部模式。如果使用仓库内 uv，请把命令中的 `uv` 替换为 `.\.tools\bootstrap\Scripts\uv.exe`。

健康检查可在空闲终端执行：

```powershell
curl.exe --fail --show-error http://127.0.0.1:8766/api/v1/health
```

Python IDE 使用解释器 `CoreService/.venv/Scripts/python.exe`、模块 `zeekagent`、工作目录 `CoreService`，参数与上面一致。先停止同一目录的原实例，再用调试器启动；不要同时占用数据目录锁。当前 CoreService CLI 没有 Python 自动重载，也没有开启逐条 HTTP access log。

内置 Python 位于程序资源目录的 `core-runtime/python.exe`，但日常 Python 源码断点调试建议使用上述源码环境。打包运行时包含真正的解释器、venv／pip、包元数据、可选 Docker 依赖和 vendor ripgrep；相关执行逻辑仍由 CoreService 实现。

## 构建与分发

切换分支后的完整构建记录见 [main 构建验证](main-build-verification.md)。构建脚本会在 Tauri 复制资源前清理当前 Cargo profile 的旧 core-runtime 副本，避免已删除模块或旧 dist-info 残留；源码运行时与用户数据不会删除。请先关闭使用该构建目录的 Studio 进程。

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run desktop:build
```

产物为 `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe`。安装包会携带桌面程序、Sidecar 启动器和 Python／CoreService 运行时，最终用户无须安装 Python、uv 或 Node.js。

直接运行构建目录中的 `src-tauri/target/release/zeekagent-studio.exe` 时，必须同时保留旁边的 `zeekagent-core.exe` 和 `core-runtime/`，不能只复制 Studio 单个 exe。构建产物和生成运行时不提交 Git。当前准备脚本只支持 Windows x64，不会把该二进制误用于其他平台。

## 常见问题

| 现象 | 处理 |
|---|---|
| 内置服务缺失 | 开发环境运行 `npm run prepare:sidecar`；安装环境重新安装完整安装包 |
| 内置服务启动失败或超时 | 查看连接窗口中的服务日志；检查另一 Studio 是否持有相同数据目录锁 |
| 内置服务能启动但看不到旧数据 | 内置模式使用独立目录；要使用原数据，请切换回相应外部服务，不要直接覆盖数据库 |
| 外部服务连接被拒绝 | 确认独立服务已启动、地址正确，并执行健康检查 |
| Vite 提示 1420 被占用 | 停止自己之前启动的 Vite／desktop:dev，不要同时启动两套 |
| Rust 构建缺少 linker／SDK | 检查 MSVC C++ 构建工具、Windows SDK 和 Rust MSVC 工具链 |
| 模型调用失败 | 核对 Provider、ModelProfile、凭据及实际测试结果；Sidecar 启动成功不代表模型配置完成 |
| 关闭程序后任务中断 | 内置服务随客户端退出；需要后台持续运行时使用外部服务模式 |

正常结束 `desktop:dev` 时，在其终端按 Ctrl+C。IDE 调试时分别停止调试和 Vite。外部服务需要在它自己的终端按 Ctrl+C。

## 验证命令

内置 Provider 的 SDK 可在快速连接时自动安装，也可在连接页检查／安装。SDK 不要求用户另装 Python，默认按服务携带的精确锁下载依赖；代理只填写已有环境变量名，例如 `ALL_PROXY`。外部模式需在外部 CoreService 的实际数据目录运行 `zeekagent provider-runtime install <integration_id> --data-dir <目录>`，再把返回引用填入客户端，详见 [SDK 说明](builtin-providers.md)。

按修改范围选择执行，不必每次运行全部用例：

```powershell
Set-Location C:\Repos\AgentExplorer\ZeekAgent\StudioClient
npm run typecheck
npm test -- tests/connection-dialog.test.tsx tests/channel-client.test.ts
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test sidecar_config
npm run test:sidecar
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_sidecar -- --ignored --test-threads=1
```

最后两条需要先准备 Sidecar；它们使用临时数据目录，验证真实内置运行时、进程清理和启动生命周期。其他模块与完整验收见 [测试说明](testing.md)。

## rc.67 服务升级

当前客户端已同步 rc.67 契约及 0.1.0rc2 CoreService。源码开发更新后运行 `npm run contracts`、`npm run prepare:sidecar`，重新启动 Studio；安装版使用更新后的安装包。只更新 React 不能让旧的 Sidecar 支持云身份或 SDK 1.1 锁。`npm run check:contracts` 同时检查接口、CSP 校验器、前后端 Provider 平台／锁元数据是否漂移。

云身份的 CLI 登录、配置文件和环境变量都属于 **CoreService 进程所在主机**。OCI 的相对配置路径需改成绝对路径或 `~/`；不要依赖启动 Studio 时的工作目录。外部 CoreService 的 SDK 解析／安装在该主机执行，随后在客户端填写返回的不可变引用。详见 [兼容性报告](service-compatibility-audit.md)。

## rc2 编码增强升级

当前安装包随附 CoreService 0.1.0rc2；公共 API 仍为 rc.67，但仅更新 React 无法获得新内置 Skill 和项目简报。源码调试先执行 `npm run prepare:sidecar` 再重新启动程序，生产版使用本次安装包。`npm run test:sidecar -- BundleTests.test_bundled_coding_resources_match_the_current_service_source` 可核对随包版本、Skill 正文与七角色规范。

新运行冻结内部执行版本 34，旧核心无法识别；如需回滚，请停止服务并使用升级前的数据备份，不能让 rc1 直接打开已创建新运行的数据库。升级不强制改变旧 Run 的提示与 Skill，也不新增数据库迁移。

真实模型编码评测使用服务端 [list/run/compare 操作手册](../../CoreService/docs/implementation/coding-evaluation.md)。该工具消费现有 API 并执行验收程序，应由用户明确选择专门环境和模型；客户端的本地协议替身验证只证明请求、流和诊断接通，不代表模型能力提升。

## rc.70 工作区删除与会话清理升级

当前客户端配套服务端提交 `e805cef`／API rc.70，仍显示包版本 0.1.0rc2；不能仅通过包版本判断是否包含新接口。

1. 结束当前需要保留的操作，正常退出旧客户端，再运行新构建或安装包。内置模式随客户端启动更新后的 CoreService；开发模式使用 `npm run desktop:dev`。仅刷新浏览器不会替换已运行的服务进程。
2. 外部服务模式需自行升级外部 CoreService。新版本包含工作区归档、两个 DELETE 和 session_delete Job，旧服务不支持这些入口。
3. 服务将数据库升级至 `0034_resource_lifecycle`，升级前由服务自动备份。不要直接用旧服务打开已升级数据库；如需降级，停服并恢复兼容备份，遵循服务端的恢复流程。
4. 侧栏 Workspace 标题右侧齿轮／设置的「管理工作区」提供生命周期入口；会话行提供单条删除，任务进度也可在 Activity 查看。具体删除范围见 [使用指南](user-guide.md#工作区选择菜单)。

维护查询使用 deleted=true，只显示版本、删除时间与清理 Job 等元数据。删除后普通访问 404 是预期行为；旧列表游标 410 会重新列举；旧创建回执 410 不应通过改键重试来复活资源。遇到 dependency_conflict，先查看弹窗的阻塞资源并处理，再刷新确认。

可用以下命令在**临时 profile 和临时项目**验证客户端 Rust 传输；不会删除真实项目：

```powershell
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_lifecycle -- --ignored
```

## rc.69 首轮优先与异步标题升级（历史说明）

rc.69 适配的 Studio 在 POST sessions 时携带完整首条 input，立即返回会话、首轮和持久标题 Job。先显示临时标题，主任务开始；后台标题在首轮结束或等待人工处理后生成。标题失败不影响主任务，Context 可查看标题 Job 并显式恢复；重新打开会话通过 getSessionTitleJob 找回它，历史 404 正常。当前 rc.70 保留这些行为。

服务包名仍为 0.1.0rc2，旧 rc2／rc.68 包不包含本次新接口。内置模式通过 `npm run desktop:dev`／`npm run desktop:build` 按源码指纹更新运行时；安装版使用更新包。外部模式必须同步升级服务，不能仅更新 React。当前产物见 [构建清单](release-artifacts.md)。

客户端保留创建请求 90 秒传输上限，但不主动等标题；标题 Job 的 60 秒上限由服务执行。未知创建响应使用原幂等键重试，重放可能仍返回旧临时标题，客户端会重新 GET 最新 Session。手动改名优先，未知用量不补零。没有数据库迁移，现有会话的后续消息／分叉／导入继续使用各自入口。

## 首轮有回复，后续消息没有回复

后续消息仍调用 `POST /api/v1/sessions/{session_id}/turns`。202 仅表示已接受；应继续检查该响应的 Run、流式终态与失败阶段，不能把“已发送”当作“已成功回复”。新版 Studio 会在对话区显示失败卡片和诊断入口，失败后可继续编辑消息。

如果原因是 `This stage requires structured output or tool calling support.`，请到「设置 → 服务商与模型」核对该模型的工具调用／结构化输出声明，并检查「模型用途」中意图分析使用的模型。对应阶段至少需要其中一种能力；只启用接入方真实支持的能力，否则选择兼容模型。保存后发送新一轮，已有失败 Run 的配置快照不会随设置变化。

2026-09-19 的实际排查中，问候首轮跳过了独立意图分析；下一轮开发请求需要该阶段，但冻结模型的两项能力都为 false，因此被服务明确终止。这属于运行配置不满足阶段要求，客户端此前未显示失败原因进一步造成了“没有响应”的误解。客户端修复不会自动修改模型声明。

可以在 StudioClient 目录使用以下命令验证后续轮次与 Rust SSE；测试启动临时 profile 和本机协议模型，不使用真实 Provider：

```powershell
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_followup -- --ignored
```

## 运行中界面卡顿或页面异常

客户端对高频文本增量合并刷新，对话隐藏思考正文并保留运行动画；这些显示策略不会更改服务任务或自动重试。页面渲染异常时，侧栏仍可使用，可点击「重新打开页面」并展开「错误详情」记录具体错误。原生窗口冻结、渲染错误与后台 Run 失败需分别诊断，不能仅凭 UI 是否更新推断服务状态。

一次实际排查的模型 JSON 解析失败、Shell 权限边界及窗口压力验证见 [运行界面诊断](runtime-ui-diagnostics.md)。浏览器验证页必须使用独立的 Vite cacheDir，避免与正在运行的桌面开发服务共享依赖预构建缓存。

## rc.72 意图预算与已有计划继续

新版服务省略或null的intent_max_output_tokens继承模型输出配置，显式正整数仍生效但不再受额外4096限制。旧Run的512/4096等冻结值不会自动替换；使用新默认需重启更新后的服务并发起新一轮，外部服务模式也要升级。needs_plan=false不再被复杂度强制覆盖，避免继续既有计划又进入受限规划。

运行胶囊和工具卡片现在用真实工具事件更新；全局减少动态效果不再让执行反馈完全静止。Context提供分组来源摘要与版本校验，原始身份在详情中。额度及竞品依据由[CoreService限制说明](../../CoreService/docs/implementation/limits-and-budgets.md)维护。

## Shell拒绝与消息已经封存

Shell的whole-copy错误表示委派writable_paths不是["."]；本机权限上限错误需同时检查用户/工作区max_level与Agent/父Agent.permission，不能仅改automatic_level。新版Context直接显示阻塞层，模型不再收到已知不可用的Shell能力。

The model message is already sealed是流式投影与收尾封存冲突，CoreService源码a921e5d已修复，API版本仍为rc.72。升级内置运行时或外部服务后再发起新一轮；旧失败记录不会被改写。工作副本与删除规则、权限操作步骤见[专项说明](../../CoreService/docs/implementation/shell-permissions.md)。

## v36 工作区命令与 Build 提速

S81 的新运行默认使用 `file_tool_version=36`：普通 Build 直接实施，工作区权限包含受操作系统边界限制的命令，必要的宿主访问通过具体命令的一次审批申请；仍保留测试、独立审查和文件冲突保护。完整节点图、Windows 原生隔离的支持条件及验证范围见 [Build 专项说明](../../CoreService/docs/implementation/build-efficiency.md)。

更新客户端后需要重启以加载新服务；已有暂停运行保留冻结版本，恢复它不会自动应用新路由及工具契约。要使用新行为，应发起新运行。此次没有数据库迁移，但旧服务无法解析 v36 的冻结配置；产生 v36 运行后，不应直接用旧服务打开同一数据目录。需要回退时使用升级前的完整数据备份，保留新数据用于后续恢复。

## v37 验证报告与上下文归属

S83 新运行使用 `file_tool_version=37`，保留 v36 行为并为验证报告增加最多两次格式修复。修复只转换报告，不重跑业务工具，仍需通过既有证据校验；失败则将检查标为未验证并等待用户选择。原失败运行不会自动重试，v36及更早运行仍遵循原冻结行为。产生v37快照后，回退同样需要升级前数据备份，旧服务不能解析新版本。原因、边界和实测记录见[验证报告恢复](../../CoreService/docs/implementation/verification-report-recovery.md)。

上下文面板顶部可选择主 Agent 或具体子 Agent；选择不会跟随其他 Agent 自动切换。底部 Token 计数固定属于主 Agent。上下文查看可用于已有历史，不需要重新运行任务；旧失败卡片作为历史证据保留。

## v38 工具绕行与效率改进

S84新运行使用 `file_tool_version=38` 和 `zeek.coding/3`：tester可直接编辑／删除委派范围内文件；明确命令临时目录生命周期；较大的有效快照减少过期编辑历史；追加输出合约与结束标记诊断。保持真实验证、权限、CAS和已有报告恢复，不自动降低推理强度。具体49分钟运行分解与离线测量见[效率专项](../../CoreService/docs/implementation/build-efficiency-v38.md)。

更新后需重启服务并发起新运行；旧冻结运行不追溯应用新工具和指导。API不变，无数据库迁移；产生v38运行后，旧服务不能读取其冻结配置，回退应使用升级前备份。
