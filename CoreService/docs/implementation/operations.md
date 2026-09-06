# 操作身份与副作用核对

[返回索引](../README.md) · [任务清单](task-list.md)

本批提供 Operation 台账和三个既有 API：运行操作分页、单操作读取、未知结果核对。实际文件/Shell/Git/MCP 执行器尚未接入；台账登记或 record_start 本身不授予任何执行权限，HTTP 也不开放创建/启动操作。后续受控执行器必须在权限与目标校验通过后调用记录接口。

每个操作拥有一个 Run 或 Job，运行操作绑定 generation 与可选 invocation。稳定逻辑键与所有者构成幂等身份；规范化 action、真实目标和执行环境参与摘要。同身份不同参数拒绝，已确认的结果可重读；不能把“新 Operation 的指纹相同”解释成重用旧高危批准。

not_started → running 在派发前记录，产生持久尝试标识；结果只接受对应标识。重复一致的结果不增加版本，过期标识、冲突观察或重复启动被拒绝。结果不确定时记为 unknown，不能直接再次执行。

启动恢复在 Run/Job 调度器之前进行：running 操作转 unknown，已经记录的 unknown 也需要检查其所属任务；非终态所属 Run/Job 进入 recovery_required。Job 原本采用 restart 策略，也不能绕过未知副作用直接重试。终态任务不因核对操作而自动复活。

核对需要强 ETag、相同 expected_version、action_digest、非空 note 和至少一个真实 Artifact。证据下载执行摘要/长度校验，事务保存核对记录及保留引用。confirmed_succeeded 记录结果；confirmed_not_executed 只恢复操作的可派发状态；abort 终止该操作。三者都不会自动执行、恢复主任务或授予新权限，后续恢复仍要检查当前边界。客户端重试相同核对请求只重放既有结果。

本批新增 `0013_operations` 与证据 retention pins。审批/Grant、原生 interrupt 恢复、真实路径/容器验证、风险分类和工具事件由 I08–I11 后续部分完成。D46/D47 已确认：免确认级别与强制限制分开，workspace_full 内文件操作免高危确认；实际权限判定器继续实现。
