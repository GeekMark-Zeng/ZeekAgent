---
status: historical
reviewed: 2026-10-13
---

# 操作身份与副作用核对

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

服务提供 Operation 台账、Run/Job 操作分页、单项读取及未知结果核对。文件、Shell、Git、MCP、Gist 等执行入口已经接入；台账登记或 record_start 本身不授予执行权限，HTTP 也不开放创建/启动操作。受控执行器在权限与目标校验通过后使用台账。

每个操作拥有一个 Run 或 Job，运行操作绑定 generation 与可选 invocation。稳定逻辑键与所有者构成幂等身份；规范化 action、真实目标和执行环境参与摘要。同身份不同参数拒绝，已确认的结果可重读；不能把“新 Operation 的指纹相同”解释成重用旧高危批准。

not_started → running 在派发前记录，产生持久尝试标识；结果只接受对应标识。重复一致的结果不增加版本，过期标识、冲突观察或重复启动被拒绝。结果不确定时记为 unknown，不能直接再次执行。

启动恢复在 Run/Job 调度器之前进行：running 操作转 unknown，已经记录的 unknown 也需要检查其所属任务；非终态所属 Run/Job 进入 recovery_required。Job 原本采用 restart 策略，也不能绕过未知副作用直接重试。终态任务不因核对操作而自动复活。

核对需要强 ETag、相同 expected_version、action_digest、非空 note 和至少一个真实 Artifact。证据下载执行摘要/长度校验，事务保存核对记录及保留引用。confirmed_succeeded 记录结果；confirmed_not_executed 只恢复操作的可派发状态；abort 终止该操作。三者都不会自动执行、恢复主任务或授予新权限，后续恢复仍要检查当前边界。客户端重试相同核对请求只重放既有结果。

`0013_operations` 建立操作与证据保留引用；后续任务已接入审批/Grant、原生 interrupt 恢复、路径检查和工具事件。D46/D47 的自动确认级别与强制限制保持独立，workspace_full 范围内文件操作免高危确认。真实容器、跨平台及其余联合验收见[验收台账](../../../verification/core-service/acceptance-ledger.md)。

## Gist/Git 核对结果约束（I26g1）

Gist/Git Job 的 confirmed_succeeded 必须提供执行器可消费的成功结果。Gist 使用 ShareJobResult，检查匹配的 HTTPS Gist ID/URL，并与冻结预览的 visibility 一致；Git 使用 GitJobResult，operation_id、branch 及结果 head 必须匹配冻结请求。commit 对应已准备提交，push 对应冻结本地 HEAD，pull 对应冻结远端 HEAD。

核对与续跑使用同一套结果校验。结果缺失、不完整或范围不符时，在写入核对记录、保留引用和成功状态之前返回 422；Operation 的 unknown 和版本保持不变，Job 仍待恢复，原幂等键也不会被失败请求占用。用户修正后可重新核对，然后显式 resume；已成功效果复用记录，不再次派发。

本接口校验格式和既定范围，不连接远端证明用户提供的事实。普通未知操作、confirmed_not_executed 与 abort 沿用原契约；其他执行器的结果约束继续单独验收，不把 JobResult 强加给所有工具回执。历史已写入的异常成功记录不会由此自动改写。

## MCP 回执与恢复（I26g3）

MCP 的成功核对与执行恢复共用原生结果解码器。result 的形状由 normalized_action.kind 决定：

| 操作种类 | result 示例 | Artifact 正文 |
|---|---|---|
| mcp_tool | `{"artifact_id":"artifact_result"}` | LangChain ToolMessage JSON；name 必须为该操作 tool_id，恢复时使用当前 tool_call_id |
| mcp_round，最终返回 | `{"artifact_id":"artifact_result","input_required":false}` | MCP CallToolResult JSON，包含 content |
| mcp_round，提问 | `{"artifact_id":"artifact_question","input_required":true}` | MCP InputRequiredResult JSON，至少包含一个 elicitation 请求；可附带 request_state |

SDK 保存的 result_type/input_requests/request_state 与协议的 resultType/inputRequests/requestState 均可读取。校验复用所选 SDK 类型，并按 LangChain 适配器的实际能力限制提问类型：仅 request_state 的续传、sampling、roots 不接受为可恢复的成功回执，不自行实现第二套协议执行器。普通工具错误可以作为已确认的协议结果保存，confirmed_succeeded 表示结果已确认，不保证远端业务操作成功。

读取 Artifact 时校验可用状态、长度与内容摘要，拒绝非法 JSON、冲突类型和另一 Operation/Run 的已知工具产物；用户可以上传人工核对后的 JSON。字节检查在写事务外完成，事务内再次核对产物元数据并原子保存核对记录、状态和保留引用。result 与 evidence_artifact_ids 指向不同产物时，两者都保留。

格式/类型/归属错误为 422，缺失产物 404，缺失或损坏字节 503，核对期间元数据改变 409。失败不会消耗核对机会，原幂等键可配合修正结果再次提交；成功请求的重试只重放已保存响应。核对不联系 MCP 服务，也不证明人工上传的内容确实来自远端。

Run 恢复仍检查实时权限和已保留检查点。最终工具结果、普通协议轮次及提问轮次都可从同一执行线继续；已确认轮次不重发，提问恢复为 RunQuestion，答复后才派发下一轮。错误续跑不能把检查点里残留的旧审批答案再次递交给后面的提问，详见[检查点续跑](../context-execution-evolution.md)。

## 接受变更与进程回执（I26g4a）

`apply_reviewed_change` 使用逐文件回执，不能以整个 ApplyJobResult 替代。result 必须恰好为 `{"file_id":"对应文件ID","status":"applied","after_state":冻结的目标状态}`；删除的 after_state 为 null，其他状态包含类型、摘要、长度与执行位。校验与执行/放弃后的基线收尾共用函数，按规范 JSON 比较，避免 Python 将 false 和 0 判为同值。错误为 422，修正后仍能恢复同一 Job。已成功文件效果不重做，核对后用户的编辑或重新创建的文件保持原样。

有受控 Process 的操作按该 Process、Run、generation、Invocation、命令摘要及执行环境检查身份。对象回执的五个必需字段为 process_id、exit_code、termination_reason、stdout_artifact_id、stderr_artifact_id；退出码允许整数或 null，两条流分别允许产物 ID 或 null，不接受字符串/布尔退出码。可选命令前后快照 ID 必须与冻结动作一致；缺失快照不会在本接口自动生成。

沿用无完整回执的恢复承诺：省略 result 或传 null 表示用户已核对命令结束，但无法提供退出码和日志。服务保存正确 process_id 及明确的 null/unknown 字段，使后续续跑仍能读回一个可用的进程结果；不会把未知数据当零或空日志。提供了对象但格式错误时，拒绝提交，不静默退化成这类未知观察。

日志字节在写事务外验证；已知进程日志须为对应流的完整输出，不接受另一进程、另一条流或零散块。人工上传的日志可作为核对材料，事务内发布引用相同字节的新进程输出产物，并以 origin.reconciled_from 留下来源；返回的 result 使用新 ID，原材料与新产物都建立保留引用。客户端无需读取进程资源后再导出，新产物即可被 Run 产物集合和导出识别。

提交前复核日志元数据和 Process 当前版本，进程尚在 starting/running/stopping 或核对期间变化返回 409。成功后仍须显式恢复原 Run/Job；查询和恢复不会再启动命令。工作副本文件工具和缺失快照已由 I26g4b 补充，见下节。

## 工作副本文件工具（I26g4b）

成功回执须匹配冻结操作、目标摘要及前后快照引用；目录删除还校验条目数量和完整子树。已有快照验证全部文件内容、工作区/操作归属及冻结状态，核对事务再次检查元数据和保护引用。错误保持 unknown，修正后可以继续原执行线，不覆盖之后的用户编辑。

允许调用方显式声明 snapshot_status=unavailable，并把缺失侧全部三个引用置 null；这表示文件效果已经用户核对，而该历史文件边界没有可用的快照凭据。现有侧仍严格验证，服务不伪造或补写丢失快照。具体字段、错误返回和新消息分叉语义见[文件快照核对](file-snapshots.md#文件工具回执与缺失快照i26g4b)。

## 工作区外文件与命令快照（I26g4c）

external_file 的成功回执固定包含 operation_id、path、root_path、status="succeeded"、digest、before_file_artifact_id、after_file_artifact_id，另允许可选 artifact_status。身份、完整路径和根目录匹配冻结目标，不自动改写路径；原文件摘要匹配 expected_digest。创建前引用为 null，删除后摘要与引用为 null。创建/覆盖按原编码解码冻结内容，编辑在原文可用时重新执行既定替换并检查结果摘要。核对不读取当前外部文件，用户的后续编辑不会被当成历史证据。

默认 artifact_status=complete，原本存在的每侧须提供产物。明确声明 unavailable 时，至少一侧原本存在的文件引用为 null；不存在的创建前/删除后侧不算证据缺失。其余侧仍验证内容和归属。编辑原文缺失时，无法完整核验替换计算，只能保存用户确认的结果摘要和明确缺口；不编造原文或把缺失证据当成完整证据。

已有工具产物检查 operation_id、run_id 和 file_stage=before/after。人工上传文件经验证后，在同一事务内生成新的规范工具产物，origin.reconciled_from 指向原 ID；原材料、新产物和其他证据同时保留。响应中的 result 可能使用新的 ID，重复相同请求仅重放响应。Run 产物列表能找到前后证据及规范产物，即使操作仍 unknown 或 SSE 已过期。

命令回执的 before_snapshot_id/after_snapshot_id 不仅匹配冻结 ID，还须有实际快照记录、操作保留归属、匹配工作副本的项目，以及可验证清单产物和全部文件字节。无法提供的快照字段可逐项省略；已经提供的坏引用不能静默丢弃。事务内复核元数据/所属关系，并保护快照和清单产物，复用 SnapshotContentStore，不新增快照系统。

格式/内容/归属错误为 422，缺少记录或产物 404，字节损坏或遗失 503，提交前元数据/归属改变 409。错误保持 unknown、原版本及幂等键可修正；成功后仍须显式恢复，不重复派发文件或命令效果。继续使用 [LangGraph 节点重入](https://docs.langchain.com/oss/python/langgraph/graph-api#re-execution-and-idempotency)与 [StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)，未改变中断调用顺序。
