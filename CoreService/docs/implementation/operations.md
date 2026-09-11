# 操作身份与副作用核对

[返回索引](../README.md) · [任务清单](task-list.md)

服务提供 Operation 台账、Run/Job 操作分页、单项读取及未知结果核对。文件、Shell、Git、MCP、Gist 等执行入口已经接入；台账登记或 record_start 本身不授予执行权限，HTTP 也不开放创建/启动操作。受控执行器在权限与目标校验通过后使用台账。

每个操作拥有一个 Run 或 Job，运行操作绑定 generation 与可选 invocation。稳定逻辑键与所有者构成幂等身份；规范化 action、真实目标和执行环境参与摘要。同身份不同参数拒绝，已确认的结果可重读；不能把“新 Operation 的指纹相同”解释成重用旧高危批准。

not_started → running 在派发前记录，产生持久尝试标识；结果只接受对应标识。重复一致的结果不增加版本，过期标识、冲突观察或重复启动被拒绝。结果不确定时记为 unknown，不能直接再次执行。

启动恢复在 Run/Job 调度器之前进行：running 操作转 unknown，已经记录的 unknown 也需要检查其所属任务；非终态所属 Run/Job 进入 recovery_required。Job 原本采用 restart 策略，也不能绕过未知副作用直接重试。终态任务不因核对操作而自动复活。

核对需要强 ETag、相同 expected_version、action_digest、非空 note 和至少一个真实 Artifact。证据下载执行摘要/长度校验，事务保存核对记录及保留引用。confirmed_succeeded 记录结果；confirmed_not_executed 只恢复操作的可派发状态；abort 终止该操作。三者都不会自动执行、恢复主任务或授予新权限，后续恢复仍要检查当前边界。客户端重试相同核对请求只重放既有结果。

`0013_operations` 建立操作与证据保留引用；后续任务已接入审批/Grant、原生 interrupt 恢复、路径检查和工具事件。D46/D47 的自动确认级别与强制限制保持独立，workspace_full 范围内文件操作免高危确认。真实容器、跨平台及其余联合验收见[验收台账](acceptance-ledger.md)。

## Gist/Git 核对结果约束（I26g1）

Gist/Git Job 的 confirmed_succeeded 必须提供执行器可消费的成功结果。Gist 使用 ShareJobResult，检查匹配的 HTTPS Gist ID/URL，并与冻结预览的 visibility 一致；Git 使用 GitJobResult，operation_id、branch 及结果 head 必须匹配冻结请求。commit 对应已准备提交，push 对应冻结本地 HEAD，pull 对应冻结远端 HEAD。

核对与续跑使用同一套结果校验。结果缺失、不完整或范围不符时，在写入核对记录、保留引用和成功状态之前返回 422；Operation 的 unknown 和版本保持不变，Job 仍待恢复，原幂等键也不会被失败请求占用。用户修正后可重新核对，然后显式 resume；已成功效果复用记录，不再次派发。

本接口校验格式和既定范围，不连接远端证明用户提供的事实。普通未知操作、confirmed_not_executed 与 abort 沿用原契约；其他执行器的结果约束继续单独验收，不把 JobResult 强加给所有工具回执。历史已写入的异常成功记录不会由此自动改写。
