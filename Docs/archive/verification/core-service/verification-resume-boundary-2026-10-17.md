---
status: historical
reviewed: 2026-10-17
---

# 异步验证恢复边界修复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 真实故障

运行 `run_ccb281f4781e4aeba5badb3a86055bf1` 从上次检查点继续后，于 2026-10-17 14:05:12（北京时间）再次失败，版本 1209。此次错误是 `Explicitly accept all tasks, including main-owned work, before verification.`，不是再次达到 100 步预算。

主 Agent 在策略调整过程中通过 `reply_agent_task` 手动恢复了由服务验证流程管理的 Tester 与 Code-reviewer。它们仍绑定原来的不可变快照，消息里的“检查当前文件”不能改变固定文件输入，因此 Tester 看不到主 Agent 后来新增的 `tests/dom.mjs`，也只能看到旧版实现和测试。

14:05:10 Tester 交付 blocked 报告，持久任务事件唤醒主运行。Code-reviewer 此时仍在运行。验证入口在恢复内部子图前重新执行统一验收门禁，把活动服务检查当成尚未验收的开发任务，于是抛错；失败清理随后取消了 Code-reviewer。此前只读安全检查确认了原检查点及文件边界，但没有覆盖这段恢复后的异步唤醒流程。

## 修复边界

- 验证、策略调整、命令协调入口区分实施任务和服务管理的只读检查，让原生图先恢复已保存的内部执行位置。没有插入新的 interrupt 或图节点，不改变检查点命名空间。
- 普通开发任务仍须显式验收；未知效果始终拦截，带写入范围的任务不能使用此例外。最终协调门禁仍等待活动任务，不能提前宣称验证通过。
- 模型任务摘要明确 `managed_by`。公开回复工具拒绝手动验收、恢复或接管服务验证任务，并返回可操作反馈；服务内部交付接收仍正常执行。
- 主 Agent 检查报告、补证或按原归属修复后返回，由验证流水线针对新快照安排失败、失效或受影响的检查。旧任务身份、固定输入、历史结果和已完成操作保留。
- 有界策略调整、工具超时、任务约束、文件归属与沙箱隔离保持现有规则。数据库格式仍为 current-6。

## 验证与部署

先用原生嵌套 LangGraph 检查点复现异步唤醒失败，并复现公开工具可手动重启服务检查；修复后核对内部等待可继续、已完成修复不重复、活动检查未被误取消，以及普通任务验收和未知结果拦截。

本批 **83 个不同后端测试通过**，涵盖原生嵌套恢复、公开工具动作约束、失败报告返回上层、新快照复验、模块流水线恢复、开发验收、异步调度及未知效果。新增集成场景确认旧检查未被修改或重启，修复后由新检查读取更新文件，两者分别绑定独立快照。首次扩展测试中的 9 项在受限执行环境下失败，文件操作进入结果待核对等状态；仅将这些失败项放到正常 Windows 权限下重跑后全部通过，没有为测试放宽生产文件／权限规则。5 个修改生产模块的严格类型检查、Ruff 与格式检查通过。

真实任务只读检查确认版本 1209、generation 1、检查点 confirmed，97 条 Operation 全部 succeeded，未完成 Attempt 为 0；业务恢复边界及项目文件比较通过。当前机制见[Agent 执行](../../implementation/core-service/agent-execution.md)和[异步任务接口](../../../reference/api/async-agent-tasks.md)。

TypeScript／Vite、Rust 调试构建与 4 项随包测试通过，包括源码资源一致性、原生运行环境、启动器退出及管道关闭后的服务收束。最终打包运行时确认新的验收入口参数已加载，并再次通过原失败任务的生产恢复边界和文件比较。构建前后 5 个小游戏文件的哈希、资源数量、Run 版本及检查点身份保持一致，数据库仍为 current-6，没有重置，也没有提交真实模型继续请求。

14:32（北京时间）新版客户端启动后窗口正常响应，服务健康接口返回 `status=ok`、`storage=ready`、空诊断；HTTP 再次确认原 Run 版本 1209 和检查点身份未改变。旧失败卡片作为历史状态保留，继续入口会执行新的恢复准入检查。

本次只读检查时具备从原检查点继续的条件。用户点击继续时仍须再次通过实时版本、文件及未知效果检查；必要复验按当前快照进行，不把旧快照的交付当成新实现已通过。

本地证据保存于 `.dev/studio-client/reports/verification-boundary-test-summary.json`、`verification-boundary-build.json`、`verification-boundary-safety-before.json`、`verification-boundary-safety-after.json`、`verification-boundary-activation.json` 和对应 JUnit 文件；构建及随包日志为 `.dev/studio-client/logs/verification-boundary-*.log`。一次性辅助脚本和类型检查副本已清理。文档索引覆盖 192 篇，相对链接有效。本批没有运行全量测试，使用针对异步恢复、验证和任务安全边界的定向回归。
