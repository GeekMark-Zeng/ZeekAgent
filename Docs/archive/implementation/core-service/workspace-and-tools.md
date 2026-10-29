---
status: expired
reviewed: 2026-10-13
---

# 工作区、文件工具与执行隔离：当前实现

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

状态：当前实现。核对日期：2026-10-13。工作区直接执行、会话实时权限和任务内文件归属为当前契约；旧私有工作副本、审核应用和升级转换不是当前执行路径。

## 注册目录与文件根

会话绑定已注册工作区的实际目录。文件工具直接操作原目录，本机命令以该目录为根，Linux 容器将其挂载为 `/workspace`。`WorkingCopy` 保留资源身份和快照基线，但 `storage_mode` 仅为 `workspace`，不表示复制项目或创建 Git worktree。

目录不可用时保留会话历史，拒绝新文件执行；重新关联检查版本、目录身份和安全条件，不能从客户端自行重写绑定。删除会话清理可回收会话数据，删除工作区为逻辑删除，均不删除用户项目目录。

同一工作区的会话共享文件。服务的执行槽、操作日志、文件执行权和待核对效果共同限制冲突；不能通过建立另一个会话绕过活动文件所有者。原生工作区的外部编辑器仍可能修改文件，因此摘要前置条件不可省略。

## 权限与独立限制

| 会话权限 | 当前含义 |
|---|---|
| `workspace_readonly` | 工作区读取，禁止修改和命令执行 |
| `workspace_full` | 工作区内直接读写和受 OS/容器边界约束的命令；具体范围外访问按操作请求授权 |
| `full` | 本机会话能力扩大，仍服从角色、工具、文件归属、网络/MCP目标、审批和未知效果限制 |

会话明确持久保存权限；后续工具派发读取当前值。降低权限不会回滚已发生效果或自动杀死已开始进程；停止须使用取消/进程控制。Agent/父调用/工作流节点的工具和文件限制独立存在，普通批准不能突破这些硬限制。

工作区权限内文件修改遵循已有直接授权，不因文件数量、源码/二进制或配置扩展名增加一套高危弹窗。越界、网络/MCP、Git 写入和不确定效果分别校验。Git commit/pull/push 须有明确对应意图；不自动创建或切换分支。

当前没有服务/项目 `settings.permissions` 旧默认覆盖或历史 null 会话权限回退。需要改变执行许可时更新当前会话；默认/模式选择不等于权限授予。

独立 Plan 角色及 `.plan/` 写入例外已移除。所有目录统一执行当前会话、父调用、Agent、工具及文件归属限制；目录名称不能豁免只读上限。

## 文件读取、搜索和内容传输

`read_file`、`list_directory`、`search_files` 和 `search_content` 使用服务解析后的可信根和有界输入/输出。相对路径属于工作区；没有工作区时仅可按权限使用明确外部绝对路径。拒绝绕过范围的链接/junction、Git 管理目录、设备或不支持路径；目录列举不等于递归授权。

文本读取以行分页，返回原文件完整摘要、起始行和下一页；Base64 模式按字节分页，可带完整文件摘要避免拼接不同版本。编码只是字节传输，不表示自动理解图片或所有文档格式。

文件/内容搜索按忽略规则和受控扫描上限执行；显式文件读取与目录列举不把 `.gitignore` 当权限边界。搜索是原生工具能力，不是允许模型传任意系统 Shell 参数的接口。

## 摘要前置条件与原子编辑

| 写工具 | 当前前置条件 |
|---|---|
| `write_file` | `expected_digest` 为空仅创建不存在目标；覆盖须提供当前完整摘要 |
| `edit_file` | 必填当前摘要和非空 `edits` 数组，最多 64 项；单项也使用数组 |
| `delete_file` | 必填当前摘要，避免删除已经变化的文件 |
| `delete_directory` | 受范围、目录内容摘要、限额及目录指令检查，不允许删除工作区根 |

`edit_file` 按顺序在内存应用整批精确文本替换，全部成功后受控发布；任何匹配或摘要失败都不先写部分内容。不存在旧顶层 `old_text/new_text` 单项格式。UTF-8/Base64 写入检查解码后大小、编码合法性与目标身份，不能用小页或编码绕过总文件限额。

写前登记稳定 Operation 和必要快照/产物，执行前复核权限、任务代次和摘要，成功后保存写后证据及收据。重放已结算 Operation 返回原收据，不覆盖用户后来编辑；已开始但结果未知的操作形成恢复屏障，不盲目重试或伪装为未执行。一次操作含父目录创建等步骤时，不把多步文件系统效果称为整个调用单一 OS 原子事务。

作用域 AGENTS.md 随真实目标路径加载。写入遇到尚未呈现的规则时先返回 `instructions_required`，下一次模型输入包含规则，再由模型重新提交；目录删除会检查整棵目标子树适用规则。文件正文和工具结果是数据，不能自行授予权限。

## 多 Agent 文件隔离

归属按 `development_id` 限定整个开发任务。通用实现任务只能写合同中的精确私有文件；不把目录字符串当无限子树许可，不同实现任务不能同时或先后取代同一任务内的原负责人。主 Agent 也不能通过通用 Shell、Git 或 MCP 间接修改子任务拥有的文件。

任务输入是固定快照、契约及已验收直接依赖；未完成兄弟任务的实时文件不混入读取。请求新文件或恢复受阻任务须经过任务控制边界；补充消息不增加授权。切换模式临时由主 Agent 接管时，原归属记录仍保留，切回 UltraBuild 可以恢复原负责人。

私有视图完整物化固定基线，实现任务在该目录编辑和自测；不再从实时项目刷新自有文件。每次确认的私有修改保留快照和回执，缓存丢失后重建，未知操作先核对。正式发布仍检查摘要，不能以大小或时间戳相同代替内容校验。详见[通用任务与集中发布](generic-work-agents.md)。

私有读取使用每个视图自己的锁。授权及固定输入准备短暂持有工作区锁，后续私有目录读取/搜索在释放工作区锁后继续，因此不让慢搜索长期阻塞无关任务写入。需要同时持锁时顺序固定为“私有视图 → 工作区”；主 Agent 的实时文件操作仍保持原有工作区保护。首次固定基线物化也不长时间占用共享工作区锁。

任务结束后新的独立目标重新建立归属；当前历史与归属保留不是旧版本兼容。失效 worker、迟到结果、过期代次和未知操作均不得继续发布文件。

## 主 Agent 并行命令

| `run_shell` 范围 | 执行和结果 |
|---|---|
| `write_paths=[]` | 独立快照输入中执行，副本修改丢弃；可与不冲突子任务并行 |
| 明确 `write_paths` | 独立快照执行，成功后检查全部目标归属和摘要，再受控写回主 Agent 文件 |
| 省略 `write_paths` | 原有整工作区/通用命令语义，活动实现任务文件效果未收束时保留独占限制 |

快照命令输入包含任务基线、主 Agent 已知文件和已验收子任务输出，明确标记排除未完成子任务。命令和写回各有稳定身份；重复调用读取既有回执，冲突拒绝写回；部分写回/未结论效果继续阻止安全交接。快照测试只证明该输入版本，最终检查仍针对整合内容。

只读验证工具 `run_validation` 当前也要求 Windows 和 `trusted_local` 原生隔离；Linux 或 `isolated` 容器后端明确受阻。Docker 的通用受控命令能力不等于已支持这一固定输入验证通道，不能自动回退到宿主执行。需要补证时，主 Agent 须先收束写入，再按实际后端与权限使用可用命令；未运行的必要检查仍为受阻。

子任务的验证 Operation 由服务记录 `delegation_task_id` 和 `delegation_epoch`，同时保留私有基线捕获摘要及工作区捕获策略摘要。最终验证只在任务已验收、身份/代次仍匹配、整棵输入树和捕获策略一致、真实进程成功时把该回执作为候选。任务重新执行、输入变化或捕获规则变化都会拒绝旧候选；仍须由验证者判断检查覆盖和快照外依赖。细节见[Agent 验证规则](agent-execution.md)。

当前有限范围命令要求 Windows 原生隔离、前台、无网络、不提权；原始工作区和绑定根列入 OS 拒绝路径。输出全量捕获不执行 Git 或读取副本生成的忽略规则，不能靠 `.gitignore` 隐藏越界修改。其他平台/容器明确不支持此通道，不自动转宿主。

直接 `program`+`argv` 与 Shell `command` 互斥，可避免不需要的 PowerShell解析。PowerShell 在相同隔离策略下先做无业务脚本启动探测；本机映射盘 `InitializeDefaultDrives` 故障仍可能导致 Shell不可用，服务提前阻止用户命令，而非放开整盘或假称故障已消失。

## 沙箱、分叉与恢复范围

Linux Docker 后端采用明确镜像、挂载、资源及网络出口规则，镜像下载/准备由显式操作触发。Windows 原生边界使用操作系统隔离；安装 SDK 的 Python虚拟环境只隔离依赖，不是恶意代码 OS 沙箱。microVM 尚未实现。

消息分叉只冻结历史前缀和创建独立会话上下文，文件继续使用当前工作区。`ForkCreate` 不接受 `file_snapshot_ref`；预览保留文件边界信息供审计，不等于恢复历史文件。检查点 continue/replay 也不执行文件回滚；未知副作用先核对。

## 源码与详细证据

| 源码入口 | 职责 |
|---|---|
| [working_copies.py](../../../../CoreService/src/domain/working_copies.py) | 当前直接工作区模型 |
| [session_permissions.py](../../../../CoreService/src/modules/execution/internal/configuration/session_permissions.py) | 实时会话权限 |
| [file_tools.py](../../../../CoreService/src/domain/file_tools.py) | 摘要和批量写入输入契约 |
| [file_mutations.py](../../../../CoreService/src/modules/execution/internal/application/file_mutations.py) | 文件 Operation 与真实效果 |
| [task_file_policy.py](../../../../CoreService/src/modules/agent/internal/runtime/task_file_policy.py) | 文件归属与工具隔离 |
| [scoped_commands.py](../../../../CoreService/src/modules/agent/internal/runtime/scoped_commands.py) | 有限范围命令执行 |

详细限制见[当前并行命令](concurrent-commands.md)、[工作区可用性](../../../implementation/core-service/workspace-availability.md)、[容器实现](../../history/core-service/features/containers.md)、[文件工具历史](../../history/core-service/workspace-tool-evolution.md)。Windows原生检查不代替真实 Docker、macOS/Linux、全部外部工具链和不合作宿主进程的实机验收；快照捕获通常排除依赖目录与密钥，不能据此保证外部环境完全可复现。
