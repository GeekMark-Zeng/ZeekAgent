---
status: current
reviewed: 2026-12-15
---

# 工作区、工具与隔离执行

## 路径和文件归属

工作区登记与快照复用[受控 Git 探测](../../../CoreService/src/modules/capabilities/files/internal/persistence/workspace_git.py)。每次从实际目录向上检查仓库标记，普通目录可直接采用文件快照。遇到已有仓库、指针文件、父级仓库、裸仓库标记或无法确认的路径，仍交给 Git 核实。命令清除继承的 Git 路由变量并关闭钩子和交互。已登记的 Git 目录仍强制复核，工作区根身份、忽略规则、前后两次检查与原有冲突保护继续执行。

工作区记录绑定实际项目目录。工具解析规范路径，拒绝越界、受保护元数据和不安全的链接；外部绝对路径需要对应授权，不能通过工作区别名隐式取得宿主读取权限。相对路径和固定快照键使用各自参数合同，不能混用目录、通配符与精确文件列表。

选择 Git 仓库内的子目录作为工作区时，文件快照只包含所选目录。采集前后会分别检查一次目录和父仓库的 HEAD；每次检查只启动一次 Git，未提交过的仓库允许 HEAD 为空。自行读取工作区内的 `.gitignore` 时会识别 UTF-8 文件头，注释中的非 UTF-8 字节也不影响其他规则。例如第一条规则排除了 `local-notes.txt`，带文件头保存后它仍不会进入快照。

对子目录工作区，验收快照与恢复预览按所选目录内的文件清单和工作副本建立时的基线标识。其他目录单独产生提交时，同一份文件仍有相同的验收编号。修改所选目录中的文件会产生新的编号。每次采集仍核对父仓库的 HEAD，快照保留采集来源；选择整个 Git 工作树时，当前提交继续参与版本判定。[历史记录 · 复现经过](../../archive/verification/shared/concurrency-2026-12-15.md#每次验证结束后回收-chromium)

主 Agent 直接修改仍受任务约束和文件归属检查。通用实现任务声明精确 `writable_paths`，读取范围包含真实导入、配置、夹具与测试，并覆盖待写的新文件。分析和验证任务只读；`role_brief`、任务文本或产物 ID 字符串不能授予权限。

子任务在服务数据目录的私有候选视图生成修改，主 Agent 通过受控接收发布。发布前核对合同、权限、版本、归属和快照；并发冲突必须澄清、重新生成或接管，不能静默覆盖他人修改。逐文件回执支持中断后继续，已完成发布不重复执行。

## 命令和验证

`run_shell` / `run_validation` 直接执行使用 `program` 与仅含参数的 `argv`；Shell 文本使用 `command`，两者互斥。无目标或参数错误在启动进程前拒绝，给出字段与有效示例，不从 `argv` 猜程序。

固定快照验证使用声明输入、真实命令、环境指纹和退出状态生成回执。验证不能在项目中偷偷安装依赖或改写源码后冒充原快照成功。浏览器路线见[SDK / Chromium](browser-sdk.md)，工具示例与恢复见[工具合同](tool-contracts.md)。

## 隔离执行环境

Windows 的工作区原生隔离由已校验的 MXC / PSEC 执行器提供，结合固定路径策略和所属 Job。浏览器还检查 AppContainer 与渲染器缓解策略。能力预检失败即返回原因，不能关闭沙箱或自动回退到宿主。

工作区命令及只读验证的每次执行，在操作系统用户临时目录下创建独占的 `zeek-workspace-*` 目录，其中包含私有 scratch 与策略文件。路径策略仅授予该次 scratch 的读写，绝不授予共享临时父目录；固定输入继续只读，原始项目及其他拒绝路径继续不可访问。若临时父目录落在当前项目或拒绝源目录中，进程启动前直接拒绝。目录随所属进程和子进程收束后清理，正常完成、取消和单次超时均保留原行为；检查点、回执及恢复字节仍保存在原服务数据目录。

内置 Windows Python 在只读验证时，通过本次进程独占的只读启动目录注册临时文件检查。标准库在输入快照中请求创建临时文件或目录时，检查在 Windows 的文件名冲突重试之前返回 `PermissionError`。调用者可省略 `dir` 或使用 `ZEEK_VALIDATION_SCRATCH`。不重定向显式写入，不修改源码，不继承宿主的 Python 搜索路径。实际文件和网络权限仍由原生容器执行。跳过 Python 启动定制的命令不依赖此检查来隔离文件，仍遵循容器策略及进程超时。该变化纳入内置 Python 验证环境的指纹。

此布局避免当前主机服务 profile 目录中“可以写入却无法同目录原子替换”的原生兼容问题，不修改 ACL、后端版本、网络或 UI 权限，不使用非原子复制降级。标准 `TEMP` 在原生容器中可能被重定位，测试输出应使用明确的 `ZEEK_VALIDATION_SCRATCH` 并确保自己的临时子目录存在，不能写入固定输入。复现及路径对比见[本次复验](../../archive/verification/core-service/adaptive-revalidation-2026-10-30.md)。

Linux 容器后端是独立配置的受控路线，需要可用引擎、固定镜像和显式准备，不是 Windows 所有 Shell/MCP 调用的共同前提。`trusted_local`、`isolated` 表示执行环境，不能据此推导每个命令都允许宿主执行；实际工具、命令风险及审批继续单独判断。宿主执行如需审批，必须通过原准入流程，并受硬权限上限约束。

通用 MCP 连接与目录由服务冻结并按权限检查。浏览器专用 Playwright MCP 预设已移除，通用 MCP 不受影响。子进程、环境和网络仍由所属后端控制，远端或本机工具结果都不能提升父子 Agent 权限。

## 生命周期与恢复

取消先收束真实所属进程和操作；没有最终结果的副作用保留为未知，不能因 UI 不再旋转便重复执行。回答提问或批准后恢复原工具与检查点，保留已完成步骤和文件归属。

候选目录与验证 scratch 属于应用缓存，项目目录不属于缓存。回收只处理确认安全且可恢复的应用内容，见[缓存保留](task-cache-retention.md)。删除会话和工作区记录不递归删除项目文件；数据库维护也不回滚项目，见[存储与恢复](storage-and-recovery.md)。

主要源码：[execution/runtime/tool_contracts.py](../../../CoreService/src/modules/execution/internal/runtime/tool_contracts.py)、[agent/runtime/task_workspace.py](../../../CoreService/src/modules/agent/internal/runtime/task_workspace.py)、[agent/runtime/command_snapshots.py](../../../CoreService/src/modules/agent/internal/runtime/command_snapshots.py)、[agent/runtime/validation_snapshots.py](../../../CoreService/src/modules/agent/internal/runtime/validation_snapshots.py)、[capabilities/processes/integrations/workspace_process.py](../../../CoreService/src/modules/capabilities/processes/internal/integrations/workspace_process.py)、[agent/runtime/task_publication.py](../../../CoreService/src/modules/agent/internal/runtime/task_publication.py)。具体发布模块位置可从多 Agent 接收入口追踪，不能只据模型报告判断发布成功。
