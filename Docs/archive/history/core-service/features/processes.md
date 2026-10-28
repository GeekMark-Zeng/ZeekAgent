---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 本机 Shell 与受控进程

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

恢复补充：启动时从持久 Operation 修复进程结果，已保存完整收据者还原退出码与输出引用；显式核对成功且省略/null 回执时保存明确的 null/unknown 结果，不推断为零。提供的回执若不合法则拒绝核对。核对未执行或派发前中断者，可在执行线明确继续后复用同一 Process ID；仍未知的命令禁止再次派发。并发领取同一操作只启动一次命令。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [审批](approvals.md)

## 当前实现

版本 7 的 Build 工具集增加 `run_shell`、`get_process`、`stop_process`。本机 Shell 只在 trusted_local 的就绪工作副本中注册；Plan 和 isolated 不会获得宿主命令执行能力。旧 Run 的工具版本保持冻结。

`run_shell` 接受 `command`、相对副本的 `cwd`、`shell`、可选 `timeout_seconds` 和 `background`。默认 shell 在 Windows 优先使用 pwsh，其次 powershell；其他平台使用 sh。可显式选 powershell/cmd/bash/sh；依赖缺失时报告不可用。命令非交互运行，stdin 关闭，不支持 PTY。

任意宿主程序不能由文件路径检查限制访问范围，因此本机 Shell 要求所有冻结/实时硬上限均为 full，并逐次审批具体命令、解释器参数、目录和执行上下文。该要求不改变 D47：工作区内的专用文件工具在 workspace_full 下仍免高危确认。本机模式是受信任执行，进程树管理不等于文件系统或网络沙箱。

审批前保存 Operation 和受控文件快照，批准后重读权限并核对采集范围内的文件内容；内容变化会阻止原提案直接执行。启动后产生稳定 Process ID，关联原 Run/generation/Invocation/Operation；外部客户端不能凭 OS PID 控制进程，也没有直接绕过审批的 Shell 创建 REST 接口。

## 输出与生命周期

stdout/stderr 分流读取，`process.output` 保存原始字节块的不可变产物、字节偏移和 UTF-8 文本投影。多字节字符跨块解码，非法/不完整字节显示替代字符，原始下载内容保留。完成后分别生成完整 stdout/stderr 产物，并进入 Run 产物列表及导出/分享的冻结附件范围；零散流式块不重复加入导出。前台工具结果附带每流最多 8192 字节的文本预览及截断标记。

后台工具先返回 Process ID，服务继续拥有实际任务。模型可用 get_process 查询并最多等待 30 秒，该等待超时不会停止进程；stop_process 只控制同一 Run 的进程。客户端通过三个 REST 操作查询/停止，停止接口保留版本、代次和幂等约束。

后台进程从 starting 起预留副本写入范围，后续文件写入或其他命令会收到等待提示；已知在运行的进程不会被误报为未知副作用。主 Run 等待它的后台进程收束后才成功并释放会话。取消、暂停、引导和服务正常关闭均停止所属进程，保存可确认的输出/文件快照；等待图结束的任务被取消时也先清理进程。

命令默认超时取冻结的 limits.tool_timeout_seconds，可显式覆盖；主 Run 累计运行时长限制仍有效。退出码非零不会自动重试命令，Operation 的 succeeded 表示执行结果已确认，不表示命令退出码为零。结果不确定时保留恢复核对状态。

## 系统实现与配置

启动使用独立 Python guard，先建立进程树归属，再通过私有管道放行用户命令。Windows 使用 pywin32 Job Object，启用 KILL_ON_JOB_CLOSE；未能加入 Job 时不会启动用户命令。POSIX 使用独立进程组及拥有者管道监视，父服务退出会触发收束；回收前保留进程组首进程身份，避免重新使用已回收的 PID。正常退出也清理遗留子进程。

Windows guard 使用 `sys.base_prefix/python.exe`，以 `-I -S -u` 启动只依赖标准库的监督器。不能使用虚拟环境的 python.exe 重定向启动器：它可能在加入 Job 前创建实际解释器，既有子进程不会因之后关联父启动器而自动进入 Job。缺少基础解释器时直接失败，不回退到可能绕过进程归属的启动器。用户实际命令仍使用原来选择的工具和环境。该竞态已用延迟 Job 关联、取消后禁止继续写文件的真实 Windows 测试复现并验证修复；依据为 [Python 3.12 venv](https://docs.python.org/3.12/library/venv.html) 与 [Job 进程关联规则](https://learn.microsoft.com/windows/win32/procthread/nested-jobs#creating-a-nested-job-hierarchy)。

子命令默认仅继承操作系统、目录、语言及工具查找所需环境变量，不整份复制服务的 Provider 凭据环境。Windows 辅助进程不创建可见控制台窗口。重启时遗留 starting/running/stopping 记录变为 recovery_required，Operation 按未知效果核对，不根据旧 PID 发出终止命令或盲目重跑。

用户 config.yaml 可设置以下服务级参数，重启后生效：

```yaml
settings:
  processes:
    max_processes: 10
    max_output_bytes: 4194304
```

输出额度按一个进程两条流合计，达到额度保留已接受前缀并停止进程，termination_reason 为 error。并发额度在数据库事务中接受，多个请求不会同时越过限制。

pywin32 是 Windows 条件依赖，安装 wheel 时由包管理器按平台下载，不嵌入核心 wheel。命令、输出和快照均受既有操作与产物保留记录约束。

## 成功核对与原生续跑（I26g4a）

核对接口验证进程身份、退出信息和日志来源。提供的日志必须可读且通过摘要/长度验证；已有进程产物须属于本进程的对应完整流。允许上传人工核对日志，服务为其创建不可变的完整进程输出记录，保留原材料 ID，因而可以正常查询、下载和导出。进程尚未停止或元数据在核对期间变化时拒绝提交；明细见[操作核对](operations.md#接受变更与进程回执i26g4a)。

前台等待发生错误且 Operation 已为 unknown 时，Shell 工具必须把不确定状态传回图执行器，保留可续跑的执行点，不能写成普通工具错误并把节点当作完成。若进程已释放内存句柄，持久 unknown 状态也执行相同检查。核对后继续原 Run 时复用原 Process，返回与正常调用一致的进程状态、退出码、每流文本预览和截断标记；不再次启动命令，也不覆盖之后的用户编辑。

原生中断位置保持不变，继续复用 LangGraph 的最新线程状态、已保存答案和 Operation 台账。[节点重入与幂等性](https://docs.langchain.com/oss/python/langgraph/graph-api#re-execution-and-idempotency)及 [StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot) 已经通过 docs-langchain/reference-langchain 核对。本批没有重写进程或图执行器，缺失文件快照也不会被伪造为已捕获。

兼容旧数据：已经成功但 result 为 null 的历史 Shell 操作，根据 Operation 的稳定关联读取原 Process，不要求再次核对一个终态操作，也不重写原核对记录。进程中仍未知的信息继续显示为 null/unknown。

## 验证与剩余范围

本阶段包含真实 Windows 进程测试、服务崩溃/取消后的子进程清理，以及模拟模型协议驱动的审批→Shell→模型执行。Windows/Linux/macOS 三种 mypy 目标检查均通过；Linux/macOS 分支尚待对应宿主运行验收。Linux 容器执行器、容器依赖诊断、完整崩溃后执行线恢复及 Git 写操作入口继续实施，I11/I25/I27 不因此整体完成。

依据：[Windows Job Object](https://learn.microsoft.com/windows/win32/procthread/job-objects)、[子进程管道重定向](https://learn.microsoft.com/windows/win32/procthread/creating-a-child-process-with-redirected-input-and-output)、[LangGraph 原生中断](https://docs.langchain.com/oss/python/langgraph/interrupts)。Windows API 已通过 Microsoft Learn MCP 核对，LangGraph 的节点重入和中断语义已通过 docs-langchain/reference-langchain 核对；操作身份复用独立业务台账。

I26g4c 补充：命令回执所带快照须验证实际记录、所属工作区和操作、清单产物及全部文件内容；提交前复核并保留依赖。无法提供的前后快照字段可分别省略，不自动丢弃坏引用或生成历史快照，详见[命令快照核对](operations.md#工作区外文件与命令快照i26g4c)。
