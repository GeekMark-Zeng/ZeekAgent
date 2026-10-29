---
status: expired
reviewed: 2026-10-13
---

> Planned requirement. Approved future scope; not currently implemented. Selection and delivery details remain subject to the recorded decisions.

# microVM 沙箱后续支持规划

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

确认日期：2026-10-12。需求状态：**后续必须支持，当前暂缓实施**。技术选型和交付版本尚未确定。

ZeekAgent 后续必须支持本地 microVM 级别的沙箱执行环境。当前阶段只保留调研结论和需求追踪，不开展原型、接入、依赖安装或相关代码预埋；用户安排进入该阶段后，再重新核对候选项目并推进验证。暂缓不代表取消需求，也不代表已有功能完成。

[返回文档索引](../legacy-documentation-home.md) · [MV01 任务追踪](../history/core-service/implementation.md)

## 已确认范围和待定事项

| 事项 | 状态 |
|---|---|
| 支持 microVM 级别的沙箱能力 | 用户确认的后续必需需求 |
| 当前阶段是否实施 | 暂缓，不启动技术验证或编码 |
| 本地运行与应用分发 | 按本地、不依赖云端沙箱服务、可随应用分发的方向研究和设计 |
| 具体项目、版本及平台覆盖 | 待实施前重新评估；未确定供应项目 |
| 是否替换现有原生沙箱或成为默认模式 | 未决定；当前建议先作为可选执行后端 |
| 交付时间和发布版本 | 未排期，不据此推定首发必须包含或永久推迟到某一版本 |

以下候选排序、接入方式和工期为调研建议，不等于已批准的最终实现方案。

## 价值和能力边界

| 场景 | 预期价值 | 需要保留的约束 |
|---|---|---|
| 陌生仓库、依赖安装脚本、原生扩展 | 增加独立客体内核和硬件虚拟化隔离边界 | 共享目录、凭据和网络授权仍决定实际暴露范围 |
| 统一 Node、Python、Git 开发环境 | 降低宿主环境差异，减少宿主工具链污染 | Linux 客体不能替代 Windows 原生构建与验证 |
| UltraBuild 并行开发 | 隔离子任务的依赖、临时文件和后台进程 | 文件归属和整合冲突检查仍由应用强制执行 |
| 环境重建与清理 | 从固定镜像恢复可复现的开发环境 | 虚拟机快照不能回滚已经发生的外部副作用 |
| Agent 整体耗时 | 可能减少环境准备和清理成本，但效果待测 | 不将 microVM 当作解决模型耗时、重复读写和重复验证的主要方案 |

microVM 不是完整的权限系统。宿主侧文件工具、外部操作和授权边界不会因为命令进入虚拟机而自动获得隔离。不得无条件挂载整个用户目录、传递宿主凭据，或在虚拟化不可用时静默降级为宿主执行。

## 候选项目和调研结论

以下平台能力以 2026-10-12 核对的上游文档为依据，启动实施前必须重新确认稳定发行版及其实际能力，不直接将主分支文档视为已发布保证。

| 项目 | 本地运行和主要许可 | 适用判断 |
|---|---|---|
| [Microsandbox](https://github.com/superradcompany/microsandbox) | Linux、macOS、Windows；Apache-2.0 | 优先技术验证。完整 Linux 客体、Python 异步 SDK 与运行时打包符合当前后端形态；Windows WHP 支持仍为预览 |
| [QEMU](https://www.qemu.org/docs/master/system/introduction.html) | Windows WHPX 等本地加速；主要 GPLv2 | 成熟对照和备选。优先验证精简 Linux 虚拟机；不能假定其 microvm 机器类型与 WHPX 的组合可直接交付 |
| [Firecracker](https://github.com/firecracker-microvm/firecracker) | Linux 宿主、KVM；Apache-2.0 及部分其他许可 | 适合未来 Linux 版本，不依赖 AWS；当前 Windows 端不能直接原生使用 |
| [Cloud Hypervisor](https://github.com/cloud-hypervisor/cloud-hypervisor) | Linux 宿主、KVM/MSHV；主要 Apache-2.0 | 可作为 Linux 完整开发环境候选；支持 Windows 客体不代表支持 Windows 宿主 |
| [Hyperlight 与 Unikraft](https://github.com/hyperlight-dev/hyperlight-unikraft) | 包括 Windows WHP 的本地后端；Apache-2.0，客体依赖许可另计 | 可运行 Node/Python 等，但并发、进程及文件系统语义限制使其暂不适合作为通用 Build 环境首选 |
| [MXC Nanvix](https://github.com/microsoft/mxc/blob/main/docs/nanvix-microvm/nanvix.md) | 实验性本地 microVM 路线；MXC 为 MIT，依赖另计 | 需要额外运行时和客体资源，命令入口及网络能力受限；不是当前原生沙箱修改配置即可启用的替代品 |

Microsandbox 的 [Python SDK](https://github.com/superradcompany/microsandbox/blob/main/sdk/python/README.md) 提供生命周期、命令流及文件访问能力，wheel 可携带匹配运行时。[镜像管理](https://docs.microsandbox.dev/images/overview)支持本地归档导入和禁止远程拉取，具备构建离线环境包的基础。Windows 就绪条件包括 WHP 和硬件虚拟化，首次启用可能需要管理员权限及重启，详见[Windows 支持说明](https://docs.microsandbox.dev/troubleshooting/windows)。

Hyperlight 与 Unikraft 当前存在单 vCPU、协作式调度和传统 fork 不可用等[并发限制](https://github.com/hyperlight-dev/hyperlight-unikraft/blob/main/docs/concurrency.md)，[文件系统语义](https://github.com/hyperlight-dev/hyperlight-unikraft/blob/main/docs/fs.md)也存在简化。不能仅凭可以运行 Node/Python 就推断其可运行全部安装、构建和测试工具。

QEMU 的具体机器与加速器组合须验证，参考 [microvm 文档](https://www.qemu.org/docs/master/system/i386/microvm.html)。各项目均须核对运行时及镜像内软件的分发条件，尤其是 [QEMU 许可要求](https://www.qemu.org/docs/master/about/license.html)。开源许可不免除客体镜像、内核和第三方工具的独立分发义务。

## 接入设计建议

现有 [ProcessExecutor](../../../CoreService/src/modules/capabilities/processes/internal/integrations/process_protocol.py)、[ProcessService](../../../CoreService/src/modules/execution/internal/application/processes.py) 和执行回执可作为接入基础。[命令工具](../../../CoreService/src/modules/agent/internal/runtime/shell_tools.py)仍包含 Docker 与原生执行器的直接绑定，[验证工具](../../../CoreService/src/modules/agent/internal/runtime/validation_tools.py)也有原生环境假设，因此完整接入不止新增一个执行器。

建议实施时重点设计以下边界：

1. **环境生命周期。** 明确权限与执行后端的区别；集中管理虚拟机创建、连接、停止、清理和资源上限。同一开发子任务内复用环境，避免每次工具调用都冷启动。
2. **文件一致性。** 比较受控挂载与独立可写视图、增量同步的成本。任何回写均须保留文件归属、原内容摘要及冲突校验，禁止整目录无条件覆盖工作区。
3. **任务内文件归属。** microVM 不改变已确认的任务边界：不同开发子 Agent 不得修改同一文件；同一任务后续修复仍归原负责人，无法继续时由主 Agent 接管；新独立任务可以重新分配。
4. **安全切换与恢复。** 模式切换保留任务进度及归属，切回 UltraBuild 后原负责人可以恢复。沿用稳定操作身份、执行代次和回执核对；未知结果先核对，不盲目重放命令或以虚拟机快照代替副作用记录。
5. **网络与凭据。** 保持具体目标授权和默认受限网络；模型凭据优先留在宿主服务。开发服务器端口须显式发布，并限制监听范围。
6. **平台与分发。** 客体内核、根文件系统、工具链、执行组件及许可证随环境包管理。优先验证 Windows x64；Linux 客体验证与 Windows 原生验证分别记录。
7. **用户可观察性。** 明确显示环境未就绪、镜像版本、资源占用及错误原因；不可用时提供明确选择，禁止无提示扩大执行权限。

建议将完整开发环境作为可选组件包，支持随安装包离线分发和独立更新。沙箱本身无需云端并不代表模型调用、npm/pip 依赖下载自动离线；这些网络需求应分别管理。

## 工作量估算

假设先支持 Windows x64、本地 Linux 客体和常用 Node/Python/Git 开发流程，由一名熟悉现有项目的工程师实施。以下为工程估算，尚未以原型验证；上游 Windows 后端缺陷及新增平台可能扩大范围。

| 工作项 | 预计人日 |
|---|---:|
| 候选验证和代表性开发流程 | 5～10 |
| 命令执行、输出流、取消、后台进程与生命周期 | 5～8 |
| 文件同步、路径语义、文件归属与安全回写 | 8～15 |
| 网络、权限申请与凭据隔离 | 4～7 |
| 崩溃恢复、任务切换、资源管理与清理 | 5～10 |
| 离线打包、环境检测与必要回归验证 | 8～15 |
| **合计，包含技术验证** | **35～65** |

总量约为 7～13 个工作周，不是已承诺的排期。较小的验证原型不能作为完整交付；文件一致性、安全恢复和分发是主要成本。

## 后续启动和验收条件

用户安排进入该阶段后，先更新候选版本、许可和 Windows 支持状态，再执行约 5～10 人日的技术验证。建议优先验证 Microsandbox，必要时用 QEMU 加 WHPX 作对照；最终项目、文件共享方式、资源预算和平台覆盖依据结果确定。

完成支持至少需要以下证据，不能只以虚拟机启动或运行简单脚本成功判断完成：

- 真实 Node/Python 项目的依赖安装、构建、测试和 Git 操作可用，包含必要的子进程、原生扩展与复杂路径场景。
- 文件越界、不同子任务相互写入、未经批准的网络访问均受控，宿主凭据不因默认配置进入客体。
- 取消、超时、后台进程、应用退出和强制中断可核对，无遗留失控进程；恢复不丢进度、不重复执行已完成副作用。
- UltraBuild 与 Build 切换维持任务文件归属和原负责人恢复规则。
- 安装包和环境包在断网条件下可以准备并运行预装工具；支持的 Windows 配置完成实机验证，不依赖开发者电脑已有缓存。
- 分别记录冷启动、复用命令耗时、文件同步耗时、安装体积，以及单任务和多任务并发资源占用，与现有原生执行基线比较。
- 使用一致的质量标准和真实测试，不为适配沙箱跳过必要验证；Windows 专属能力继续在 Windows 环境验证。

当前没有性能实测或生产就绪结论；未来选型须通过上述证据收敛，需求本身继续保留为必需待办。
