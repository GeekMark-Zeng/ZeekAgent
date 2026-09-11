# 检查点续跑与持久提问

[返回索引](../README.md) · [连续实施计划](delivery-plan.md) · [任务清单](task-list.md)

## 当前交付

新增 `POST /api/v1/runs/{run_id}/resume` 的 continue 分支，保持同一 Run、generation 和主 Invocation，创建新的执行 Attempt。持久恢复队列沿用原会话执行槽，不允许后面的排队 Turn 越过暂停任务，也不在旧工作线程退出前再次领取同一个 Run。

请求校验 Run 的资源版本、generation、最后确认的 CheckpointRef、原生保存内容和调用所有者；所有 running/unknown 副作用必须先核对。已接受的恢复请求幂等，重复排队拒绝。执行前再次检查最新检查点和实时权限，旧模型配置不因恢复而自动扩大权限或切换模型。用户显式 continue 给予另一个运行时长区间，累计 elapsed_ms 不归零；答复触发的自动续跑保留原计时起点，不借提问重置额度。

continue 验证明确的 checkpoint ID，但实际原生续跑使用线程最新状态和空输入/Command，而不是把 checkpoint_id 当作重放选项。测试确认显式指定 checkpoint_id 可能重启父节点的子图；因此继续执行必须保留原生子图中已完成的模型/工具步骤。已有成功写入不会重复，之后的用户编辑不会被旧收据覆盖。

恢复会重建观察器的消息来源和工具调用所有权，沿用已保存的原始记录；不重新产生历史工具输出。模型失败前已有的工具消息可以继续进入下一模型请求，并通过 Context 的服务消息 ID 读回其来源。

## 原生提问

版本 6 的工具集增加 `ask_user`，可以在有/无工作区的 Build/Plan 中使用；仍要求模型支持工具调用及冻结/实时工具名单允许。问题包含 prompt 和可选建议 options，答案是一个文本块，允许自由输入。命令、文件或隔离执行后端不可用不妨碍纯文本提问。

问题通过稳定工具调用身份持久化为 RunQuestion，然后调用 LangGraph 原生 interrupt。图确认暂停后 Run/Invocation 为 waiting_input。客户端可通过既有 questions、snapshot 和事件接口恢复问题，断开不丢失请求。

向既有 Run inputs 接口提交合法答案后，服务根据持久问题和答案推导原生 interrupt ID→答案映射，自动排队续跑；不接受客户端任意伪造 resume_values。答案不改变 generation，原生工具继续后返回问题 ID 与答案。问题不会因节点重入而重复创建，已接收答案在执行边界转为 answered。

服务启动时检查等待状态中已经收齐答案的任务，补齐“答案已落库、恢复尚未排队”的窗口。每次恢复仍独立检查最新状态，待决问题、未核对效果或版本冲突不会被自动跳过。

## 错误之后再次提问（I26g3）

原生节点可能在审批已通过后发生错误，而同一检查点仍保存旧 interrupt 与 error。recovery_required 的显式续跑识别这类已消费的审批/问题，使用原生保存的答案继续，不把旧批准值再次作为新 resume 值递交给后面的提问。仍在等待的正常中断继续按业务决定生成 Command；已保存但尚未生效的新答案必须保留，不能因同一任务存在旧 error 而被丢弃。

原生 MCP 故障测试覆盖结果丢失后的核对、新提问出现、答案落库后再次中断及最终继续；远端收到原始请求和答复轮次各一次，没有重发已确认请求。该行为复用 StateSnapshot/PregelTask 的原生错误和中断信息，审批和问题的业务权限检查继续保留。

## 后续仍需补齐

文件审批现已复用同一队列和原生 interrupt，决定与可恢复任务排队在同一业务事务完成，详见[审批执行边界](approvals.md)。自动审批续跑同样不重置累计运行时长。

崩溃遗留 Attempt、部分消息、原生等待状态和恢复队列已由[执行恢复](execution-recovery.md)接入。本阶段尚不代表完整 I08/I14/I25：历史 replay 仍需要文件影响预览与新 Run 关联；审批编辑、任意历史锚点及其余恢复场景继续按连续实施计划推进。

框架依据：[原生中断](https://docs.langchain.com/oss/python/langgraph/interrupts)、[子图状态与恢复](https://docs.langchain.com/oss/python/langgraph/use-subgraphs#view-subgraph-state)、[StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)。已通过 docs-langchain/reference-langchain 和原生 SQLite 图执行验证。
