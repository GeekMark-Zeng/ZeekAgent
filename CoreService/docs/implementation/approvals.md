# 审批记录与可复用授权

[返回索引](../README.md) · [任务清单](task-list.md) · [操作台账](operations.md)

## 已交付：I08b

服务提供审批列表、单项读取、决定提交，以及 Grant 列表、读取、撤销，共六个 HTTP 操作。审批创建仅供可信执行层调用，从已有 Operation 复制所有者、动作摘要、目标和代次；客户端不能创建审批、自报风险或扩大可选授权范围。

同一 Operation/request_version 重放返回原记录，参数变化返回冲突。当前支持 approve/reject，资源明确不提供 edit；参数编辑及重新评估将与工具执行入口一起接入。

决定通过 SQLite 事务完成资源 ETag、独立 request_version、动作摘要、有效期、允许决定/授权范围及所有者状态核对。第一个有效决定生效，同幂等键可重放；正文 request_version 不要求与资源 version 相等。审批、决定记录、可选 Grant、Run.pending_approval_ids 与 approval.resolved 事件在同一事务提交。

审批过期在服务启动和审批/运行快照读取、决定前检查，持久标记 expired。终止 Run 或安全边界切换代次会将未决审批标为 superseded；Job 结束同样使其未决审批失效。仍有未决审批的 Run 不能报告成功。Run 快照从同一读取视图返回审批及固定分页链接，事件清理后仍可恢复审批内容。

普通批准只能选择服务提供的 scope；session/workspace 归属来自数据库中的所有者，不接受客户端自填 scope_id。Grant 指纹绑定规范化动作、目标与执行上下文，读取匹配时检查当前作用域、有效期及来源链撤销状态，不缓存“已获准”结果。撤销保留审计记录并使用独立 ETag。分叉授权的重新验证/派生入口尚未实现。

## 执行边界

审批记录本身不代表权限检查已完成，也不执行 Operation。当前 `resume_queued=false`，不修改 Run 为 running 或 queued，不伪造图恢复任务。高危请求只提供 `grant_scope=none`。D46/D47 已在[独立权限核心](permissions.md)实现规则判定；真实工具接入后由可信评估入口决定是否创建请求，不能由模型传入 high_risk 绕过。

已通过 docs-langchain/reference-langchain 核对 [LangChain HITL](https://docs.langchain.com/oss/python/langchain/human-in-the-loop) 与原生 interrupt/Command 恢复契约。完整接入仍需已保存 interrupt ID、同执行线 checkpoint、持久恢复任务和恢复前实时权限核验；本批不替代这些原生机制，也不引入 Deep Agents。

运行时尚未包含真实工具审批、Grant 派生、编辑参数重新审批和原生恢复调度，因此 I08 整项保持未完成。

## 存储与事件

迁移 `0014_approvals` 增加 zeek_approvals/zeek_grants。审批具有唯一 Operation/request_version，保存决定正文和公开快照；Grant 保存作用域、精确指纹、来源引用和撤销时间。

API 规范 rc.9 修正 Job 所有者的 ApprovalEvent：job_id 非空时 run_id/session_id/generation 为 null；Run 所有者则要求这些字段有效并且 job_id 为 null。审批事件与其他执行事件共用持久 SSE 游标。
