---
status: expired
reviewed: 2026-10-24
---

# Chromium 隔离兼容：诊断结论与浏览器后端方案

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已撤回（2026-10-24）**：用户明确要求不为 Chromium 引入 Linux 容器，先验证 Windows 原生 WebView2。后续[WebView2 可行性验证](../../verification/core-service/webview2-isolation-2026-10-24.md)已通过，当前不执行本文的 Linux 后端建议。以下保留当时的诊断与候选比较，不作为实施授权或当前路线。

## 当前结论

本文是待确认的改造方案，不表示 Chromium 已可用。本轮没有修改产品隔离策略、安装虚拟化组件或切换后端。现有 WebKit、权限准入、文件归属、质量门禁和检查点恢复保持原实现。

当前 Windows 原生路径没有找到可安全合入的局部修复。ZeekAgent 的策略经 MXC 正确转换后，交给 Windows PSEC／AppContainer 执行；Chromium 自身沙箱要求的窗口站／桌面操作与这组保护发生冲突。不能通过移除限制、关闭 Chromium 沙箱、宿主回退或修改系统 ACL 解决。

如果必须在不等待上游兼容修复的情况下提供 Chromium，建议先验证**现有 Linux 容器 MCP 路径承载 Chromium**的可行性，只扩展浏览器执行层。它不是把整个 Agent 或工作区迁入 Linux，也不替换 WebKit。是否准入取决于真实安全验证，不能预先宣布新后端与旧边界等价。

## 本轮新增证据

沿用[上一轮固定版本诊断](../../verification/core-service/chromium-isolation-2026-10-24.md)，本轮进一步检查了 MXC 1.0.0 与 1.0.1 的源码及本机原生 API：

| 证据 | 结果及含义 |
| --- | --- |
| ZeekAgent `workspace_policy()` | Win32k 初始化允许，宿主剪贴板、输入注入、外部 UI 对象、全局原子、桌面控制及系统设置仍受限；不是误设 `ui.disable=true` |
| MXC `resolve_ui_restrictions()` → `to_job_object_uilimit_mask()` → PSEC | `desktopSystemControl=false` 映射到 `JOB_OBJECT_UILIMIT_DESKTOP` 和 `EXITWINDOWS`；这不是只拦截切换桌面的独立权限 |
| 官方 Windows 定义 | `JOB_OBJECT_UILIMIT_DESKTOP` 同时限制 `CreateDesktop` 与 `SwitchDesktop`；公开字段没有“允许本容器私有桌面创建、仍禁止宿主桌面切换”的分项 |
| 当前策略下 `TokenIsAppContainer` | `1`；探针仍在所属 Job 内，`IsProcessInJob=true` |
| `CreateWindowStationW(NULL, 0, 0x80000008, NULL)` | 错误 5，和 Chromium 原请求一致 |
| 同一 API、访问掩码 `0xA` | 错误 5，和 Chromium 降级请求一致 |
| 同一 API、仅 `WINSTA_READATTRIBUTES=0x2` | 返回句柄并正常关闭。这不能证明创建了新窗口站，因为空名称可以打开已有对象；说明不能笼统断言所有窗口站 API 都失败 |
| `CreateDesktopW`、唯一测试名称、最小 `DESKTOP_CREATEWINDOW=0x2` | 错误 5，第二个必要初始化步骤也不可用；没有切换桌面 |
| MXC 版本差异 | UI 解释器、UI 掩码编码器、PSEC API 绑定在 1.0.0／1.0.1 完全相同；策略构建文件的差异主要涉及网络，UI 字段映射未变 |

本机为 Windows 11 Pro，构建 `26300.9711`；`processmodel.dll` 与 `win32u.dll` 的文件版本为 `10.0.26100.9711`。这两个版本号来自不同层，不能据此自行认定系统 DLL 损坏。WSL 未安装；WMI 查询 VirtualMachinePlatform、WSL、Hyper-V 和 Windows Sandbox 功能均为 Disabled。本轮没有启用这些功能。

本轮 API 结果位于 `.dev/studio-client/reports/chromium-runtime-2026-10-24/unchanged-policy-ui-probe.json`，上游文件摘要和版本比较保留于同目录。源码与最小探针仅用于诊断，收尾清理临时程序和下载副本。

## 能否修复现有 Windows 隔离实现

### 已排除的小修补

- 缓存／工作目录迁移、控制台脱离、MXC 1.0.1 补丁不能解除已复现的必要 API 拒绝；不重复这些试验。
- 把 `desktopSystemControl` 改为 `true` 会取消现有保护，不是语义等价修复。
- 把 `isolation` 从 `container` 改成 `desktop` 会减少 UI 对象隔离，不能采用。
- 在宿主预建一个桌面后传给普通 Chromium，并不能直接替代它内部的 `CreateAlternateDesktop` 流程；当前 Chromium 启动路径没有接受该私有对象作为替代沙箱的标准接入点。不得用注入、拦截 API 返回值或跳过断言来伪装成功。
- 只依靠 Chromium 的渲染器沙箱、让 MCP／浏览器主进程脱离外层隔离，会扩大文件和宿主访问范围，不能采用。

### 仍可保留的上游修复路线

若 Windows／MXC 后续提供容器私有 UI 命名空间或受控对象代理，必须能让 Chromium 完成自己的沙箱初始化，同时继续禁止宿主对象、剪贴板、注入、桌面切换和系统设置访问。仅更改 Rust 的位掩码不能证明这一点。

当前没有查到满足上述要求的公开粒度接口，因此不承诺仅修改 ZeekAgent 或 MXC 源码即可修复。可以保留最小复现供后续上游报告，但本轮没有对外提交 issue、日志或用户数据。

## 后端选项与取舍

| 选项 | 可以复用 | 缺口与影响 | 建议 |
| --- | --- | --- | --- |
| Windows PSEC + WebKit | 全部现有路径 | 不能提供 Chromium 证据 | 继续保留 |
| 已有本地 Linux 容器引擎 + Chromium | `ContainerMcpChannel` 双向流、所属容器标签、租约、取消、崩溃清理、既有操作／回执 | 需要固定 Linux 浏览器镜像、隔离预检、输出导入；本机需安装／启用运行环境；必须实测自身沙箱与现有限制兼容 | 首选可行性验证 |
| MXC WSLC + Chromium | MXC 策略、快照、回执 | SDK 没有进程 stdin，现有 MCP 双向会话不能直接换通道；需要 guest 内批处理客户端；不接受 UI 策略，不能简单删除字段冒充安全；新增生命周期适配 | 暂不优先 |
| Windows Sandbox／专用 Windows VM + Chromium | Windows 引擎行为、快照和回执 | 新 guest 通信与归属管理、启动和内存开销；现有 MXC Windows Sandbox 为独立实验合同；默认网络／剪贴板等必须显式禁用 | 确实需要 Windows Chrome 特定兼容时单独评估 |
| MXC IsolationSession | 单独 Windows 会话 | 当前后端不能强制拒绝网络，UI 策略也不受支持 | 不满足本任务，排除 |

Linux Chromium 能验证 Chromium 引擎，但不能自动声称验证了 Windows Chrome 的字体、系统控件、文件协议或平台集成行为。报告必须标明引擎、版本、操作系统和隔离后端。

## 建议架构

```mermaid
flowchart TD
    A[run_browser：已准入场景] --> B[现有权限、文件归属与固定快照]
    B --> C[选择并冻结引擎和后端]
    C --> W[原 Windows PSEC + WebKit]
    C --> L[候选 Linux 容器 + Chromium]
    W --> M[官方 Playwright MCP]
    L --> M
    M --> E[断言、页面树、截图与失败证据]
    E --> R[原操作回执、质量门禁与检查点]
```

保持 `run_browser` 的场景批量调用方式，不增加一次点击一次模型请求，也不直接重新集成 Playwright SDK。默认仍为当前 WebKit；显式选择 Chromium 后若预检失败，返回具体原因，不换引擎完成同一个操作。

### 安全条件

这些是新后端必须实现并实测的条件，不是已经具备的能力：

1. 只连接本地、明确配置的 Linux 容器引擎；不继承 Docker context、远端地址或代理环境，不把引擎 socket 暴露给容器。镜像采用预先安装的不可变摘要，任务中不拉镜像、不安装包。
2. 沿用已声明的只读快照，只挂载该快照，绝不挂载真实工作区、用户目录、盘符根、Provider 凭据。未声明文件不通过父目录挂载补读；拒绝符号链接、重解析点和路径穿越。
3. 容器只读根文件系统、独立临时目录和私有共享内存；网络为 `none`，不开放端口、不启用代理、不使用 host 网络／IPC／PID 命名空间。虚拟预览源仍在浏览器内解析，不依赖宿主 HTTP 服务。
4. 不接入 WSLg／X11／Wayland／RDP、宿主剪贴板、输入设备、摄像头、音频或 GPU 设备。Linux 后端须用“这些宿主接口根本没有暴露”的证据证明 UI 边界，不能因为 SDK 不接受 `ui` 字段就忽略保护。
5. MCP 和浏览器工作进程采用非 root 用户，Chromium 明确启用自身沙箱。保留 `no-new-privileges` 和现有权限上限；不得使用 `--no-sandbox`、`--disable-setuid-sandbox`、`privileged`、`SYS_ADMIN`、`seccomp=unconfined` 或 host IPC。保护性生命周期管理进程与工作进程按现有 `container_guard.py` 隔离，不能把管理权限传给 MCP。
6. Chromium 在 Linux 上还依赖用户命名空间和 seccomp；不能假设官方镜像直接可用。先用现有限制验证，若必须改变宿主或容器安全配置，报告缺失能力并停止该路线的准入，不自动放宽通用策略。
7. 只导入所属容器输出目录的允许类型文件；检查路径、普通文件类型、长度、摘要和完整性，不执行容器生成的“修复脚本”。截图不通过可写工作区挂载输出。

官方 Playwright 容器文档指出默认 root 运行会禁用 Chromium 沙箱。因此“镜像里浏览器能启动”不能作为通过证据；必须检查真实启动参数和沙箱状态，并执行边界负向测试。

### 恢复、取消与未知结果

- 在启动前冻结 operation ID、generation、快照摘要、场景摘要、引擎版本、镜像摘要和策略版本。优先复用现有 `Operation.normalized_action`／`target` 与 `ExecutionContext.environment_id`，不另建任务系统。
- 容器使用现有 `zeek.owner`、`zeek.operation`、`zeek.environment` 标签。创建、启动、租约、输出导入和删除均验证归属；宿主 PID 不能代替容器 ID。
- 已成功持久化的回执直接返回，不重新打开浏览器；WebKit 回执继续有效，但不能被当成 Chromium 的验证证据。后台升级也不能改写历史回执的引擎身份。
- 未完成操作在恢复时先核对所属容器并停止／回收，保留完整的已返回观察；结果不确定时进入现有 `unknown`／`recovery_required`，不自动启动第二个相同场景。
- 不承诺跨崩溃恢复浏览器内存、点击现场或尚未提交的 localStorage。必要的重新验证应产生明确的新操作；原实现的文件写入不得跟着重放。
- 取消、单次工具超时和服务崩溃终止整个所属容器树；沿用租约看门狗，不能只杀宿主客户端进程后留下 guest。只缓存已校验的镜像，不跨任务复用有状态浏览器或临时目录。

## 具体改动范围

以下是确认方案后的实施清单，本轮未修改这些产品文件。

| 位置 | 改造内容 |
| --- | --- |
| `CoreService/src/domain/browser_tools.py` | 增加明确的引擎选择，缺省 WebKit；运行时能力不足返回校验／预检原因，模型不能下发任意 executable、启动参数或权限 |
| `integrations/browser_mcp_runtime.py`、`browser_mcp_capability.py` | 将引擎与后端配置冻结为描述；指纹包含镜像／浏览器／策略身份，预检和缓存不跨后端借用 |
| `integrations/browser_mcp_process.py` | 提取最小的“取得已归属 MCP 通道／收集已归属输出”接口；动作合同、顺序执行、首错停止、结果投影只保留一份，不复制整个执行器 |
| `integrations/container_mcp.py`、`container_engine.py` | 复用双向流、只读挂载与标签校验；浏览器配置为独立构造函数，不改变通用命令／MCP 的默认权限；支持从容器私有输出安全导入产物 |
| `integrations/container_guard.py`、`container_process.py` | 验证非 root 工作进程、租约与进程树终止适用于浏览器；没有失败证据时不进行无关重写 |
| `runtime/browser_tools.py`、`browser_evidence.py` | 从冻结配置写入实际引擎／后端身份；复用现有 ValidationTools、截图发布和回执投影；跨引擎证据不能冒充 |
| `application/container_runtime.py`、`process_recovery.py` | 扩展所属浏览器容器的启动后核对；保留已有 unknown 处理与回执复用，不能误删其他容器 |
| `builtin/browser_mcp/launch.cjs`、`preview.cjs` | 保留 Windows WebKit 启动器；候选镜像中的启动器固定 Chromium、自身沙箱和无网络预览，复用官方 MCP；不暴露模型可编辑的启动参数 |
| `StudioClient/scripts/prepare-browser-mcp.mjs`、`prepare-sidecar.mjs` | 原 WebKit 分发不变；候选 Chromium 镜像作为单独、可校验的可选依赖，不在每次客户端启动时安装；许可清单覆盖新增镜像组件 |
| 现有相关测试和文档 | 增加引擎身份、边界、恢复和真实镜像验收；客户端显示真实不可用原因及引擎名称，不新增模式选择入口 |

目标不新增数据库表、不清空开发数据。镜像运行身份优先放在已有操作／执行环境字段中；若实现时发现现有持久化结构不足以表达归属，必须先补结构设计和迁移验证，不用旁路临时文件代替恢复账本。

## 分阶段推进与退出条件

**阶段一：可行性验证。** 先由用户确认可选运行环境的安装和资源影响。只在新诊断目录构造一个固定镜像和一个静态页面；验证 Chromium 的自身沙箱以及全部边界。这个阶段失败就保持 Chromium 不可用，不继续接入产品、不删除 WebKit，也不修改通用隔离策略。

**阶段二：最小产品接入。** 可行性通过后，按上表接入现有 MCP 与操作账本。先写具体失败回归，再实现。不得同时新增任意远端浏览器、长期浏览器池、通用 VM 调度、网络代理或新的工作区模式。

**阶段三：真实任务。** 在 ZeekTest 的新目录执行与前轮同等要求的游戏任务，检查完整体验、截图、跨刷新状态、移动视口、错误诊断、取消和检查点恢复。比较模型调用、Token、浏览器冷／热启动、每场景耗时与总交付时间；记录引擎差异，不把换引擎误称为 Agent 提速。

必须通过的验收：

- Chromium 真实页面动作与断言通过；实际自身沙箱状态可核实。
- 文件读取、写入、路径穿越、链接、原工作区与凭据访问均被拒绝。
- 外网、宿主回环、其他容器、宿主 UI／剪贴板／输入设备不可达。
- 参数错误在动作前拒绝；中途失败保留观察，不继续执行后续动作。
- 截图导入不越界、不重复；旧回执匹配时零次新浏览器执行。
- 取消／超时无残留工作进程；服务重启后不重放已完成操作，未知结果不被当成成功。
- WebKit 原有回归继续通过，旧会话和检查点保持可恢复。

## 性能、部署与质量影响

| 方面 | 预期影响与验证方式 |
| --- | --- |
| 安装 | 本机缺少运行环境，首次安装可能需要管理员操作及重启；必须明确同意后进行，不随任务悄悄安装 |
| 磁盘与内存 | 增加 Linux 镜像、浏览器依赖与虚拟机内存；实际镜像体积和峰值 RSS 在阶段一测量，不编造数值 |
| 延迟 | 比原生 WebKit 多容器／VM 启动开销；继续批量场景和匹配回执复用，不能承诺自动提速；不靠增加 Token 限额或减少验证质量抵消 |
| 模型成本 | 后端切换本身不需要新增模型规划轮次；后端描述只保留必要能力和失败原因，完整诊断按需读取 |
| 渲染质量 | Chromium 增加另一引擎证据，但 Linux 字体／平台行为不同；需要固定字体依赖，不能把 Linux 截图当作 Windows 浏览器验收 |
| 维护 | 增加镜像补丁、签名／摘要、许可证和回归维护；优先复用既有容器实现以减少新增生命周期代码 |
| 故障范围 | 后端不可用只影响明确选择它的浏览器验证；WebKit、文件实现、原质量门禁和原检查点继续保留 |

## 来源与本轮验证

上游源码按固定标签审查，网页文档仅作补充；不能以搜索结果里更旧的 API 说明替代当前源码。

- [MXC UI 策略解析](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/core/mxc_common/ui_policy.rs)、[Windows UI 掩码](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/backends/process_container/common/job_object.rs)、[PSEC 构造](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/backends/process_container/common/base_container_helpers.rs)、[PSEC API 绑定](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/backends/process_container/common/secenv.rs)。
- [Windows UI 限制定义](https://learn.microsoft.com/windows/win32/api/winnt/ns-winnt-jobobject_basic_ui_restrictions)、[CreateDesktopW](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-createdesktopw)、[AppContainer 令牌查询](https://learn.microsoft.com/windows/win32/secauthz/appcontainer-for-legacy-applications-)、[可选功能状态](https://learn.microsoft.com/windows/win32/cimwin32prov/win32-optionalfeature)。
- [MXC WSLC 的 stdin 限制](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/lib.rs)、[WSLC 策略边界](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/backends/wslc/common/policy.rs)、[IsolationSession 策略边界](https://github.com/microsoft/mxc/blob/v1.0.1/src/mxc-sdk/src/backends/isolation_session/common/policy.rs)。
- [Playwright 容器中的 Chromium 沙箱](https://playwright.dev/docs/docker)、[Chromium Linux 沙箱设计](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/sandbox/linux/README.md)、[Windows Sandbox 默认设置及配置](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file)。

本轮仅作诊断和方案，无产品代码变更。已有真实 WebKit 点击／网络与文件隔离、取消清理以及回执恢复定向回归 **4 项通过**。没有运行全量或重建客户端：当前二进制仍是上一轮已验证版本，后端尚未实施。
