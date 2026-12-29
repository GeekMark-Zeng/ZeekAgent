---
status: current
reviewed: 2026-12-29
---

# 构建与调试 Studio

[English](studio-development.md) · [使用手册](../README.zh-CN.md)

**日常开发**只需要在根目录启动 Studio。内置服务会随它启动。仅在调试单独的服务端时使用[独立服务命令](core-service.zh-CN.md)。

[日常命令](#日常命令) · [空白资料与调试](#隔离开发和调试) · [程序和数据目录](#数据目录与程序更新) · [发布核对](#分发前的核对)

## 首次构建

在 Windows x64 上准备 Node.js 22.12+、npm、Rust 的 `x86_64-pc-windows-msvc` 工具链、MSVC C++ 构建工具和 Windows SDK。用 `rustc -vV` 核对主机架构后，在仓库根目录运行以下命令。

~~~powershell
npm run setup
npm run desktop:dev
~~~

安装命令按客户端锁文件重新安装依赖并准备 Electron，会替换已安装的客户端依赖。首次检出或依赖更新后运行一次。首次构建需要联网下载锁定的 Node 和 Cargo 依赖。内置运行时包含原生服务、服务监管进程、浏览器工作进程、退出监视器、命令行工具、离线迁移工具和浏览器 SDK。

[启动器](../../tooling/development/start-desktop.mjs)会在打开 Electron 前准备 Rust 程序。若要单独测量窗口启动耗时，请先关闭 Studio，运行 `npm run prepare:sidecar`。[构建指纹](../../tooling/packaging/sidecar-fingerprint.mjs)未变且已打包文件的摘要全部相符时，可以复用内置运行时。指纹覆盖编译时嵌入的服务数据，包括离线迁移表结构。重新编译可能超过桌面测试的 45 秒窗口启动时限。

~~~mermaid
flowchart TD
  A[根目录启动器] --> B[准备服务与桌面程序]
  B --> F[Electron 主实例]
  F <-->|开发窗口| E[Vite 端口 1420]
  F --> G[内置服务监管进程]
  G --> H[本机服务]
  H <-->|私有配对| F
~~~

**怎样知道启动成功**　窗口显示会话列表，连接设置能看到实际服务目录。开发日志中的 `service_ready` 给出本次进程标识。Vite 在 1420 端口就绪只代表界面可访问。出现连接提示时先看[启动排查](troubleshooting.zh-CN.md)。

## 日常命令

| 目的 | 命令 |
| --- | --- |
| 开发启动 | `npm start` 或 `npm run dev` |
| 检查两端 TypeScript | `npm run typecheck` |
| 更新内置运行时 | `npm run prepare:sidecar` |
| 离线检查随包服务 | `npm run test:sidecar` |
| 打开生产构建 | 依次执行 `npm run prepare:sidecar`、`npm run build`、`npm run desktop:run`。最后一条命令会使用准备好的程序与界面。 |
| 生成 Windows 解包版 | `npm run desktop:pack` |
| 构建 x64 NSIS 安装包 | `npm run desktop:build` |

开发时 React 和 CSS 支持热更新。修改宿主、预加载脚本或服务后需重启。替换运行时前先关闭正在使用它的 Studio。关闭窗口或停止启动脚本时，桌面端会请求自己启动的内置服务正常退出。外部服务仍独立运行。

开发模式下，持有配置目录锁的 Electron 主实例通知启动器在 localhost:1420 启动 Vite。端口被其他程序占用时停止启动。正常关闭过程中再次启动，清理完成后只重开一次。从启动器终止或关停失败时取消重开。

## 在独立 Windows 环境检查安装包

将 [portable-service.mjs](../../tooling/development/portable-service.mjs) 复制到受信任的发行版旁。在包含 `resources` 的目录打开 PowerShell，运行下列检查。它使用随包 Node，无需仓库、编译器或模型账号。

~~~powershell
& '.\resources\core-runtime\browser_sdk\node.exe' '.\portable-service.mjs'
~~~

脚本按随包清单校验程序摘要，使用临时资料和本机模拟服务，检查对话、拒绝和批准本地读取、HyperAgent 派工、独立复核、Markdown 导出及重启后继续回答问题。结果包含构建指纹和请求次数。开发机上限制服务仅搜索 System32 仍可能使用预装系统库，发布前需单独记录干净 Windows 环境的实测结果。

**嵌套工作区中的 Node.js。** 优先使用已登记的系统 Node。若已校验的随包 Node 因上级项目在授权范围外而无法判断独立 `.js` 入口的模块类型，启动器会将工作区作为 Node 虚拟文件系统的根目录。按模块相对位置读取文件仍然可用。此时 `__filename`、`__dirname` 和 `import.meta.url` 可能显示虚拟路径。需要实际路径时可使用工作目录，也可以在项目内用有效的 `package.json` 指定模块类型。本地配置损坏时仍会报错。启动器不会创建配置文件或申请读取上级目录。

## 隔离开发和调试

默认资料目录位于 `%LOCALAPPDATA%` 下的 `dev.zeekagent.studio`。开发版在其中使用 `core-dev`，安装版使用 `core`。要创建空白测试环境，请在单独的 PowerShell 窗口执行以下命令，测试后关闭该窗口。此设置只影响配置、数据和日志，无法用来指定可执行文件。

`STUDIO_PROFILE_DIR` 应指向包含 `core-dev` 或 `core` 的**上一级目录**。Studio 在创建 Electron 资料前核对所选路径。如果误选数据库目录或其子目录，应用会提示退出。查看旧记录时选原来的外层目录，独立测试时使用别处的空目录。

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
npm run desktop:dev
~~~

在 VS Code 中运行 **ZeekAgent: Full stack**，启动桌面宿主并附加本地 Vite 渲染器。调试 Rust 时，在启动完成后选 **CoreService: Attach native**。打开配置目录中的 `logs\studio-dev.log`，找到本次启动的 `service_ready` 事件，填写 `fields.service_pid`。这是本次启动已核对的 `zeekagent-server.exe` 进程号。保留当前构建及 `target\x86_64-pc-windows-msvc\release` 下对应的符号文件。

## 目录指令

即使模型未启用工具，会话也能加载 UTF-8 编码的 `AGENTS.md`。私有规则放在实际服务数据目录。默认先读目录内的 `home/.agents/AGENTS.md`，再读根部的 `AGENTS.md`。独立启动服务并显式设置 `ZEEK_USER_HOME` 时，第一份改从该主目录下的 `.agents/AGENTS.md` 读取。若主目录在服务目录外，请单独备份这份文件。

工作区规则接在用户规则和服务目录规则之后，从项目根目录到相关子目录依次生效。所有适用文件合计上限为 4 MiB，请使用普通文件，避免硬链接和目录联接。规则不能扩大执行者的读写权限。查看已观测上下文的 `instruction_sources`，可核对实际使用的文件版本。

准备写入时，若出现尚未展示的新规则或内容变化，工具先返回 `instructions_required` 并保持文件不变，下一次模型请求会带上最新规则。按原字节复制时会同时核对源目录与目标目录的规则。递归删除会复用已采集的子树清单。在独立快照上运行的子任务只使用快照内可读的文件和自身的修改。

## 数据目录与程序更新

变更数据库版本或受支持的存储格式时，先在独立副本上验证，再按[离线恢复清单](recovery.zh-CN.md)处理现有开发库，核对其工作区、会话与检查点。Studio 启动时不会自动迁移。

内置服务拒绝打开数据目录时，进入「设置 → 常规 → 管理连接」。检测到旧版 `zeek.db` 时需要离线迁移。若提示配对库无法打开，保留两个目录，先用 `cutover-status` 核对切换状态。若未识别出具体原因，请同时查看客户端诊断日志（开发版为 `studio-dev.log`）和服务日志。窗口中的 `--help` 命令只列出可用操作，重新连接也不会执行迁移。

| 版本 | 固定入口及全新库目录 | 离线转换用的同级目录 |
| --- | --- | --- |
| 开发版 | `core-dev` | `core-dev.native` |
| 安装版 | `core` | `core.native` |

浏览器预览保存在 Studio 配置目录的 `tmp/browser-previews/electron-dev` 或 `tmp/browser-previews/electron` 下。只有内置服务直接使用原入口且完成私有配对后，才会核对并回收该目录中身份匹配的过期预览。外部连接和转换后的配置均不访问旧目录中的预览。

请选择独立的项目目录。工作区不能覆盖当前服务库、配对的原库、恢复后停用的源库、切换备份或 Studio 的私有目录（包括 Electron 数据和浏览器预览），也不能位于这些目录内。通过目录链接或单独的 Git 元数据目录访问这些位置同样会被拒绝。无关的同级目录仍可使用。切换或恢复后，HyperAgent 可以在已获授权的项目父目录下新建工作区。

### 切换观察期与程序保护

两个目录必须位于同一 Studio 配置根下。原入口保留旧数据库和旧服务停用标记。操作员激活后，连接窗口显示实际存放数据库、受保护凭据、设置和附件的同级目录。任一目录身份变化、标记不符或候选库待复核时，请停下并离线检查状态。不要手动重建丢失的目录。

观察期内请保留原位置、原版本的服务程序和旧程序。两个程序都停止且能证实没有新写入或外部操作时，才可安全回退并重新开放旧库。回退受阻时按离线恢复流程处理。结束观察期后可更新程序，此时自动回退永久关闭。

`npm run prepare:sidecar` 在替换程序前检查默认配置根和指定的 `STUDIO_PROFILE_DIR`，验证换入的文件清单后才清理旧构建。更新意外中断时，请关闭 Studio 并重新运行该命令。保留无法自动恢复的 `.swap` 目录以供排查。

**保护待切换的程序。** 配对前使用已核验的完整程序包，父目录须可写并位于项目目录之外。系统安装目录只读时，用原账户在独立维护目录准备完整并核验过的副本。观察期继续使用已登记的原位置和构建。离线工具在每个程序包旁写入不含资料路径的 `.zeekagent-runtime-*.hold` 文件，每份配对只会释放自己的占用。不要手动删除这些文件。准备或向前修复意外中断时，使用同一份证据重做原离线命令。

Windows 安装程序会在改动文件前检查选定位置和原有安装目录。卸载程序也会核对整棵应用目录。遇到退出码 `73` 表示尚未获准替换。结束其他维护操作后，用 `cutover-status` 核对原资料目录，并保留受保护的资料、备份和程序包。存在配对目录或回退归档时，Studio 不会重新创建缺失的原库。

**启动报错。** 资料目录被占用时，先核实占用进程再重连。遇到不兼容或无法识别的资料库时，保留原目录，并核对连接窗口所示路径。随包 `zeekagent-migrate.exe` 可独立检查切换状态、导出已停机的冷备副本。保存的模型引用不会授予软件安装权限。

**分发。** 在 `.dev/studio-client/releases/electron` 查看产物。分发完整解包目录或安装包。发布前需检查包内容、第三方声明和签名状态。本机构建成功不能证明已经签名。

Windows 封包检查使用 MSVC `dumpbin` 核对 6 个 Rust 程序、隔离执行程序和浏览器 SDK 的 Node 程序所需的动态库。开发机预装的 VC 运行库可能掩盖缺失依赖。发布版 Rust 程序采用静态运行库，导入表检查属于干净系统验收的一部分。

## 分发前的核对

- 用 `npm run test:build` 检查缓存失效和程序替换中断的恢复，再对装配完成的构建运行 `npm run test:windows-package`。
- 通过[离线交接检查](recovery.zh-CN.md#离线验证范围)核对数据与写入归属。导入成功后，候选库仍处于核验状态。确认将要使用的实际程序和资料目录绑定无误后，再决定是否激活。
- 测试资料请与工作项目分开保存。交互验收时打开会话，查看历史差异，在原权限下检查一个检查点。不要仅为通过验收就批准尚未处理的操作。
