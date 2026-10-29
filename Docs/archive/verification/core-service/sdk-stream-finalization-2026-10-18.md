---
status: historical
reviewed: 2026-10-18
---

# SDK 推理／工具流索引冲突与执行收尾修复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 实际故障

运行 `run_5ba9d08384304fffb59f520b40e211a0` 于 2026-10-18 07:36:55 UTC 创建，07:37:05 UTC 失败。意图请求已经成功，执行阶段的第二个模型请求产生了公开推理片段，之后本地消息投影发生错误。记录中没有项目工具操作，也没有启动子任务。

真实 DeepSeek SDK 加模拟 HTTP 的完整 LangGraph v3 测试复现了准确原因：推理块使用原生索引 0，随后工具块也使用原生索引 0。投影层直接把这个索引作为持久内容块的身份，触发 `A content block changed its type.`。这是本地接入问题，不是本次请求被服务商拒绝。

随后输出清理再次尝试写入同一批冲突片段，在进入模型尝试收尾之前就退出。模型记录仍为 running，最后的 Invocation 安全检查返回 `The invocation still has active attempts.`，覆盖了更早的原因。这是用户最终看到的错误。

上一轮 SDK 验证覆盖了思考、工具续轮和结构化输出，却没有覆盖真实 SDK 的混合输出经过 v3 事件投影和持久化的完整链路。本轮补齐这个缺口，不能把先前探针成功等同于该链路已经通过。

## 修复

- 每个模型请求独立按「内容种类、原生索引」映射持久块索引，按首次出现顺序分配；工具调用 ID、参数、事件身份和原生消息不改写。持久层原有内容类型与调用身份检查保留。
- 部分原生 v1 工具回复只在 `additional_kwargs.reasoning_content` 保存推理，公开输出从真实字段补全；已有推理块不重复添加，缺失推理不编造。
- 即使流式输出刷新失败，也执行模型尝试清理。先逐项收敛全部模型尝试，再逐项封口消息；一个消息失败不会阻断其他请求的收尾。调用范围退出／取消后才做这个清理，不提前终止仍在执行的工具。
- 收尾错误保留最初的安全诊断，持久标记 `recovery_required`，附带执行与清理的错误代码。Invocation 的活动尝试检查仍保留；若它也失败，不再用这个次生冲突覆盖原始原因。
- 补充三个中文错误提示。SDK、数据库格式、框架版本、工具权限、文件归属、候选隔离和完成回执语义不变，没有增加自动重试或模型请求。

索引映射在本地按片段做常数时间查找，不增加网络往返或额外持久化副本；没有以本次短探针推算长期任务的性能提升。

## 回归验证

先新增测试，确认原代码失败，再修复：

| 范围 | 结果 |
| --- | --- |
| 真实隔离 DeepSeek SDK、模拟 HTTP、完整 v3 图和持久输出 | 4 项通过：推理到正文、工具、多工具、正文与工具混合；每个工具只执行一次，续轮保留原推理与调用 ID |
| 清理故障注入与运行错误反馈 | 4 项通过：刷新失败仍关闭模型尝试、单消息失败不影响其他尝试、原始派发错误不被掩盖、纯清理失败保留原因 |
| 既有流式、文件操作回执、取消、工作任务、工作流与检查点恢复 | 144 项通过 |
| 严格 Mypy／Ruff | 4 个受影响服务模块类型检查通过；4 个源码和 2 个测试文件静态检查通过 |
| 客户端 | 852 条静态中文覆盖、受影响的 1 项 Sidecar 源码一致性、TypeScript／Vite／Tauri debug 构建通过 |

共 152 个不同服务端场景通过；失败只按受影响部分复验，没有重复运行全量。上一轮刚完成全量，本轮验证聚焦四个执行模块及其跨路径边界。此计数不包含真实服务探针和 Sidecar 测试。

真实服务另用当前 DeepSeek `high` 配置验证完整图：2 次模型请求、1 次返回常量的工具调用、续轮回答及消息持久化均成功，两次模型尝试和 Invocation 正常结束，用量 755 Token。它不含项目工具，业务记录和检查点写到隔离测试目录；真实开发库强制只读，没有发送原会话内容或续跑原任务。

探针采集脚本最初误用不存在的 history 入口；最终从其已经落盘的原检查点和执行日志只读核对工具结果、最终答复和状态，未重发模型请求或重做工具。不能外推为其他服务商／模型的真实端到端验收。

## 正常客户端与原任务

重新构建后从普通入口启动，继续使用默认 current-8。窗口响应、服务 `ok`、存储 `ready`，诊断为空。实际打包的 685 个 Python 模块与 77 个 JSON 资源逐项匹配源码，无独立 profile 或临时启动脚本。

启动恢复按原机制收敛遗留模型尝试和 Invocation；活动尝试变为零。原 Run 仍为 failed、代次 1，没有自动继续。收敛尝试及其用量记录使 Run 版本从 12 正常增加到 13；这不是图重新执行。

12 条原生检查点记录和 40 条原生写入记录的数量及完整字节摘要均未变化，项目工具操作和子任务仍为零，SQLite 完整性与外键检查正常。会话检查点接口返回 5 个可恢复主图节点，其余记录包含初始及内部图状态，不能把界面项数量当作原生记录总量。

`recoverable` 表示保存的图与冻结配置可读且匹配。点击「从检查点继续」时仍要核对最新检查点、版本／代次、文件边界、目标授权与未知效果；本轮没有跳过这些检查或自动重放任何操作。

临时证据位于 `.dev/studio-client/{logs,reports}/sdk-stream-finalization-20261018/`，包含复现失败、最终 JUnit、逐项结果、真实探针、构建、打包摘要及启动前后数据核对。

## 实现入口

- [事件投影](../../../../CoreService/src/modules/execution/internal/runtime/event_projection.py)
- [模型尝试与公开输出](../../../../CoreService/src/modules/execution/internal/runtime/model_observer.py)
- [安全错误与恢复诊断](../../../../CoreService/src/modules/execution/internal/runtime/failure_diagnostics.py)
- [主运行收尾](../../../../CoreService/src/modules/agent/internal/runtime/driver.py)
- [真实 SDK 流回归](../../../../CoreService/tests/runtime/test_sdk_stream_projection.py)
- [清理故障回归](../../../../CoreService/tests/runtime/test_stream_finalization.py)
- [Provider 能力与 SDK 策略](../../../implementation/core-service/provider-capability-compatibility.md)
