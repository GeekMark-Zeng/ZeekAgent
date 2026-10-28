---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 发布前兼容代码清理

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

2026-10-12。应用尚未正式发布，按用户确认，仅支持当前配置、执行和数据库格式。首次清理按当时授权保留旧数据文件，使用独立的干净目录验证；后续用户明确授权删除旧数据并修复流式存储放大，结果见下文及[流式消息存储与搜索去重](../../../implementation/core-service/stream-storage.md)。

后续完整复审修正了标题竞态、权限提示和备份校验，并校正旧测试预期；该次结果为后端 3,947 项中 2,861 通过、1,086 环境跳过，前端 582 项、Rust 46 项、契约 5 项及打包 4 项通过。下面保留首次清理记录，清理阶段结论见[复审与目录整理](../../../verification/shared/2026-10-12-cleanup.md)；后续存储修复的验收另记于上述说明。

## 当前契约

| 范围 | 清理结果 |
|---|---|
| 子 Agent 并发 | 仅保留 `limits.subagents_per_run`，默认 5。开发子 Agent 与只读专家共用，主 Agent 不占此额度。删除 `build_subagents_per_run` 及两个上限取最小值的逻辑。 |
| 开发模式 | 内置入口为 `ultrabuild`、`deepbuild` 和 `plan`。界面将 `deepbuild` 显示为 Build。删除旧 `build` 内置实现和兼容菜单项；自定义 Agent 仍可使用自己的名称。 |
| 执行策略 | 删除 `file_tool_version` 及历代工具版本分支。当前任务的检查点、配置摘要、执行代次、幂等身份和安全交接继续保留。非开发协作执行使用明确的 `none` 策略。 |
| 数据库 | 删除应用的 Alembic 升级链和依赖，直接建立当前元数据、索引及全文检索表。流式存储修复后格式为 `current-2`，已有非当前格式数据库在写入前拒绝打开，不增加迁移或兼容分支。保留当前格式备份与显式恢复、恢复审核及故障保护。 |
| 工作区 | 仅支持直接操作注册工作区。删除旧私有副本的恢复和转换分支、将审核副本应用回原目录的服务、HTTP 入口和界面。变更快照和差异查看仍可用。会话分叉共享当前工作区，不再接受 `ForkCreate.file_snapshot_ref`。 |
| 文件编辑 | `edit_file` 统一使用非空 `edits` 数组，单次编辑也使用一个元素。整批比较摘要、原子修改和冲突保护保留；删除顶层 `old_text`／`new_text` 的旧格式。 |
| 模型配置 | 仅使用必填的 `context_window_tokens` 与 `max_output_tokens`，输入预算为两者之差。删除旧模型配置的 `max_input_tokens` 转换；实际上下文报告和第三方发现协议中的同名指标仍有当前用途。 |
| 权限 | 每个会话明确保存权限。删除无会话权限时回退到旧全局／工作区默认值的逻辑及设置项；保留实时会话授权、Agent 工具限制、文件归属和审批边界。工作区权限内自动执行，普通外部文件操作申请授权；只读权限仍禁止写入。 |
| 资源配置 | 删除 Agent YAML 的 `model` 别名、旧 Skill 宽松解析和 `.agent/skills` 发现。MCP 配置使用当前字段和明确的本机执行方式。SDK 安装计划仅保留当前格式。 |
| 界面投影 | 删除旧同步标题用量、缺少阶段时间的计划定位、旧模型容量和旧执行目录展示分支。当前标题后台任务、阶段完成位置和工作区路径为唯一来源。 |

## 必须保留的当前能力

正常使用产生的历史消息、快照、任务文件归属、模式往返和中断恢复，不是软件旧版本兼容层。它们继续用于保证不丢失进度、不重复执行、不同任务不互相覆盖。

当前接入的第三方协议与 SDK 适配也保留。例如 LangChain 当前流事件仍会发出名为 `legacy-block-delta` 的事件，已支持的 MCP SSE 服务和隔离 SDK 也需要各自的协议投影。删除这些适配会破坏现有 Provider／MCP 能力，不能仅根据名称包含 legacy 判断。

## 数据目录和验证

首次清理验证时，旧开发目录保持原样。使用 `CoreService/.tools/dev-current-profile` 建立独立验证配置，服务数据放在其 `core` 子目录，验证当前格式初始化及重启。新服务只打开干净目录或当前格式数据库；旧开发数据库不会自动升级。Studio 可通过绝对路径的 `STUDIO_PROFILE_DIR` 使用独立配置目录，CoreService 可使用 `--data-dir`。

后续本机维护：2026-10-12 默认开发目录因旧格式无法启动，已将整目录保留为同级 `core-dev-preserved-20261012`，在默认路径初始化干净数据库并恢复连接。原数据库字节校验一致，没有迁移或删除历史数据，详见[启动修复记录](../../../verification/shared/2026-10-12-service-startup.md)。服务使用明确的 `DatabaseFormatError` 供启动器分类显示，格式拒绝规则保持不变。

用户随后明确要求清空旧数据，该保留目录及其5份备份已全部删除，清理完成时默认数据库为空。当时的代码仍会保存流式累计全文及搜索副本，独立实验已复现；这是修复前结论。现已改为持久最新状态、必要版本保留及无正文副本的搜索索引，相同200批实验的数据库占用减少88.48%，恢复、分叉和回放的保留边界及最终验收见[存储修复记录](../../../implementation/core-service/stream-storage.md)。

接口定义、客户端生成类型和请求校验器同步清理。已删除仅覆盖退役格式的测试，当前行为测试使用当前数据结构；继续验证摘要冲突、原子写入、权限限制、任务控制、文件归属、模式交接及恢复。

回归还修复了旧入口残留：`/build` 命令和评估器改用 `deepbuild`；内部会话缺省值使用 Build；历史重放重新登记同一任务的新执行序号，继续沿用现有文件归属，不复用旧执行许可。备份校验使用不可变只读连接，避免给备份文件生成 WAL 侧文件。

打包同时修复 Setuptools 增量缓存夹带已删除模块的问题：每次 Wheel 构建先核验并清理项目内生成的 `build` 目录，拒绝重定向目录；客户端包内 Python 模块清单与源码逐项比较，避免删掉的升级模块再次进入交付物。

首次清理验证结果：后端当时3934项用例均有结果，2848通过、1086环境跳过、0失败。跳过包括1078项显式安装的可选SDK环境、4项Docker镜像及4项系统链接权限。全量按文件分批接续，之后只重跑失败或变动用例；不将未配置环境记为通过。该次前端582项通过，另有5项契约检查、14项Rust传输检查和4项打包运行环境检查。Ruff、Mypy（592个源文件）、TypeScript及842条中文文案检查通过。

独立配置完成两次启动／关闭循环，健康状态200，默认模式为 `deepbuild`，子 Agent 并发默认5；现有旧数据目录未改动。包内及release资源中的592个Python模块与当前源码逐字节一致，旧模块无残留。


从仓库根目录使用独立验证配置启动已构建的release客户端：

```powershell
$env:STUDIO_PROFILE_DIR = (Resolve-Path "CoreService/.tools/dev-current-profile").Path
& ".\StudioClient\src-tauri\target\release\zeekagent-studio.exe"
```

该配置目录与原开发目录分开，不会自动转移旧会话或设置。
