---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 审批记录与可复用授权

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [操作台账](operations.md)

## 已交付：I08b

服务提供审批列表、单项读取、决定提交，以及 Grant 列表、读取、撤销，共六个 HTTP 操作。审批创建仅供可信执行层调用，从已有 Operation 复制所有者、动作摘要、目标和代次；客户端不能创建审批、自报风险或扩大可选授权范围。

同一 Operation/request_version 重放返回原记录，参数变化返回冲突。文件写入、Shell 和 Agent MCP 调用在工具版本 19 起可提供 edit，并返回固定工具名、完整 editable_args 和 argument_schema；Job 及其他动作以各自 allowed_decisions 为准。

决定通过 SQLite 事务完成资源 ETag、独立 request_version、动作摘要、有效期、允许决定/授权范围及所有者状态核对。第一个有效决定生效，同幂等键可重放；正文 request_version 不要求与资源 version 相等。审批、决定记录、可选 Grant、Run.pending_approval_ids 与 approval.resolved 事件在同一事务提交。

审批过期在服务启动和审批/运行快照读取、决定前检查，持久标记 expired。终止 Run 或安全边界切换代次会将未决审批标为 superseded；Job 结束同样使其未决审批失效。仍有未决审批的 Run 不能报告成功。Run 快照从同一读取视图返回审批及固定分页链接，事件清理后仍可恢复审批内容。

普通批准只能选择服务提供的 scope；session/workspace 归属来自数据库中的所有者，不接受客户端自填 scope_id。Grant 指纹绑定规范化动作、目标与执行上下文，读取匹配时检查当前作用域、有效期及来源链撤销状态，不缓存“已获准”结果。撤销保留审计记录并使用独立 ETag。分叉已经接入环境不变的精确会话级网络 Grant 派生，保留 source_grant_id；旧副本文件路径和待决审批不直接复制，祖先撤销继续生效，见[消息分叉](forks.md)。

## 执行边界

审批记录本身不执行 Operation。文件写工具已接入原生 interrupt：先保存具体参数、文件变更及写前快照，再暂停为 waiting_approval；批准/拒绝后，根据持久决定构造 Command 恢复值。可恢复的等待任务在决定事务内排队，`resume_queued=true`；尚未形成原生检查点或仍有其他未决请求时返回 false，由图暂停后的补排处理。相同幂等键保持原响应，不因任务已恢复而改变结果。

批准只覆盖该 Operation 的已保存动作，恢复时仍检查冻结与实时权限交集，以及目标文件和父目录的前置状态。用户修改文件或收紧硬限制后不会覆盖/越权写入；拒绝作为工具错误返回模型，文件不变。D47 的 workspace_full 工作区文件操作继续免确认。文件工具当前提供单次批准，不把快照绑定的指纹当作未来任意文件操作的授权。

已通过 docs-langchain/reference-langchain 核对 [LangChain HITL](https://docs.langchain.com/oss/python/langchain/human-in-the-loop) 与[原生 interrupt](https://docs.langchain.com/oss/python/langgraph/interrupts) 恢复契约。恢复映射使用原生检查点中保存的 interrupt ID，绑定相同执行线和业务审批；不引入 Deep Agents。

文件、Shell 和 MCP 的审批及参数编辑、网络 Grant 派生均已接入；其余整体权限验收继续按任务清单跟踪。

## 存储与事件

迁移 `0014_approvals` 增加 zeek_approvals/zeek_grants。审批具有唯一 Operation/request_version，保存决定正文和公开快照；Grant 保存作用域、精确指纹、来源引用和撤销时间。

API 规范 rc.9 修正 Job 所有者的 ApprovalEvent：job_id 非空时 run_id/session_id/generation 为 null；Run 所有者则要求这些字段有效并且 job_id 为 null。审批事件与其他执行事件共用持久 SSE 游标。


## 原生参数编辑

I26g2 使用规范 JSON 比较编辑前后参数，不再用 Python 的跨类型相等判断。MCP Schema 允许时，false→0 或 true→1 是实际编辑，会创建新提案并重新审批；字段顺序变化仍是相同参数。编辑仍先满足冻结 Schema，不通过类型转换绕过验证。

edit 先校验冻结参数 Schema，再把原审批标记 superseded 并事务化排队续跑，不创建 Grant。续跑按原生 interrupt 的顺序消费已保存的编辑决定，跳过旧参数的准备和执行，为新参数创建独立 Operation 和递增 request_version。新审批/操作用 edited_from_approval_id 指回前一份审批。

新参数仍经过当前 Agent、Plan、工具与路径权限及内容前置条件。仍需确认时发布下一份审批，旧批准不能授权新参数；自动权限已经允许的普通操作可继续。HTTP edit 响应不等待下一份审批生成，客户端结合 resume_queued 与后续 approval.request 更新。

连续编辑、并行工具及重启都沿用原生 checkpoint 的恢复值。旧操作保持未执行状态，新操作单独记录结果。模型收到实际编辑参数的说明，MCP 完整结果产物也保留该说明，避免后续模型重试原提案。旧 Run 的工具版本不增加编辑能力。

依据 [LangGraph interrupt](https://reference.langchain.com/python/langgraph/types/interrupt) 与[官方人工审查说明](https://docs.langchain.com/oss/python/langchain/human-in-the-loop#-edit)核验恢复语义；业务 CAS、参数 Schema 和副作用身份由服务衔接，不自行实现图暂停或 checkpoint。
