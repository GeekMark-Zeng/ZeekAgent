---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 子任务运行期间通用命令受限：本次排查

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


日期：2026-10-13。此轮只调查错误，不修改调度、文件归属或 Shell 沙箱策略。

后续用户已授权修复，现行实现和验证边界见[并行命令与 PowerShell 启动边界](../../implementation/core-service/concurrent-commands.md)。下文保留原始故障证据。

## 实际调用

在开发数据库中找到失败消息 `msg_cdf441fda1d646ba990eb33fd91d5377`，所属 Run 为 `run_9563cd065c204f2692037ab86ba74a0b`。时间以下按北京时间记录。

1. 02:36:10，主 Agent 同批发出 start_agent_task 与 run_shell。developer 仅负责 `js/sprites.js`；Shell 查询 Node 版本和 Git 状态。
2. 02:36:51，首个 Shell 返回 Node v26.5.1，同时记录 PowerShell 在沙箱中读取根盘受限的错误，exit_code=1。
3. 02:36:52，子任务返回 queued；主 Agent 随后改用 cmd 探测环境：`node -e "console.log('node ok', process.version)" && echo SHELL-CMD-OK`。
4. 02:36:55，该探测被拒绝，返回 `Settle active developer tasks before executing unrestricted effects.`，operation_id 为 null。

完整相关 Shell 记录在重置开发数据库前存入忽略目录 `.dev/studio-client/reports/message-cleanup/tool-error-evidence.json`，不随 Git 提交。

## 原因与边界

`runtime/task_file_policy.py` 的 authorize_task_tool 检查主 Agent 调用 run_shell、git_commit/git_push/git_pull 或 MCP 时，当前 development 下是否存在 active 文件执行权。存在即拒绝，不分析 command 内容。该规则用于避免通用命令绕开 developer 的文件归属；permission_level=full 也不会绕过任务隔离。

本例的第二条命令是环境探测，并没有修改文件的意图，但通用 Shell 无法提供受约束的文件写入范围证明，因此仍被拦截。这不是模型输出格式错误，也不是工具进程执行失败，而是执行之前的权限边界拒绝。

目前提示词允许主 Agent 处理独立工作并禁止间接修改子任务文件，实际守卫比这段描述更保守。工具可见性也没有随文件执行权状态收窄，所以模型仍能提出随后会被拒绝的调用。首批工具同时提交与后续执行权建立之间的时间差，解释了前一条命令可启动、后一条被拒绝的现象；它不代表后一条获得了越权授权。

可讨论的改进方向是将环境探测前置、同步工具可用性和提示词，并对验证使用受隔离的 run_validation。不能仅按命令文本看起来“只读”就放行任意 Shell；动态代码、脚本和重定向都可能产生写入。本轮没有实施这些改动，也没有修改另一个 PowerShell 沙箱问题。
