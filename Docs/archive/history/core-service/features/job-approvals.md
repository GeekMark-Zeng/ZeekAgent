---
status: historical
reviewed: 2026-10-13
---

# 后台 Job 审批等待与续队列

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

非 Agent 后台处理器可以在已登记、尚未执行的 Operation 前请求审批。等待状态持久化为 `waiting_approval`，释放 worker lease，并通过已有 Job/Approval API 读回。处理器此时退出，不占着工作线程等待用户。

审批决定与重新入队在同一个事务中完成；恢复使用原 Job ID 与 Operation 身份。批准早于等待状态提交时，原处理器读取批准后继续，不额外入队。已有多个待审项时，全部批准后排入队列；拒绝会唤醒处理器，使其报告拒绝并终止后续效果。

调度器不会领取尚有旧工作线程收尾的同 ID Job，避免“审批已经重新排队、原线程还未退出”时并发派发。停机恢复保留等待状态。实际执行器仍须检查实时权限和 Operation 状态，审批本身不会执行操作，也不绕过未知结果核对。

后台审批、原有 Run 审批、Job 显式核对恢复及调度共 30 项定向测试通过；ruff 与三平台 mypy 通过。MCP 连接与安装处理器将复用此边界，尚未由这项基础工作自动获得完整实现。
