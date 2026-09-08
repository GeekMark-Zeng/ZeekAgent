# 原生子 Agent 委派

[返回索引](../README.md) · [Agent 定义](agents.md) · [任务清单](task-list.md)

版本 11 的 Run 可通过 delegate_task 执行主 Agent 声明的专业 Agent。内置五角色与自定义子 Agent 使用同一执行链；不引入 Deep Agents、langgraph-supervisor 或自定义 ReAct 循环。强制 @提及、意图阶段和自动验证/修复仍在后续实施。

## 选择与独立输入

Run 接受时解析主 Agent 的 sub_agents，冻结当前可用子定义、来源版本、显式模型及备用模型。禁用、缺失或角色不匹配的子定义不进入该 Run 的委派目录；已启用子定义的模型配置无效时，接受阶段返回具体配置错误。没有显式子模型时继承主模型选择，之后修改源文件不会悄悄更换在途模型。

工具参数如下：

| 参数 | 规则 |
|---|---|
| agent | 已冻结子定义的名称、完整来源名或资源 ID |
| task | 本次具体任务，最多 32768 字符 |
| context | 必要补充信息，最多 32768 字符，默认空 |
| writable_paths | 可写文件的精确相对路径，默认空；单项 `.` 表示整个工作副本 |

子图只接收 task/context，不复制主会话历史。原生 create_agent 管理工具循环；子定义不注册 delegate_task，V1 深度为一层。子模型不支持工具调用时仅执行模型调用，不把父模型的工具能力套用给它。

## 权限与并发

主 Run 共享子 Agent 并发许可，默认同时最多五个，可按已冻结 limits 配置；这不是整轮最多只能委派五次。原生工具节点可以并行委派，模型请求还受全服务模型并发控制。

每个模型和工具派发点重新检查子来源、父来源、父级 sub_agents 和工具列表。冻结与当前权限均取交集，父级移除委派工具或对应子 Agent 后，后续派发停止；普通审批不能扩大 Agent 硬上限。

文件工具共用工作副本写锁并沿用 Operation、前后快照和摘要前置条件；当前为保守的整个文件工具操作串行，模型计算仍可并行。子写入还必须落在 writable_paths 中。Plan 主 Agent 的 `.plan/` 写例外只属于主 Agent，不能转授给子 Agent。任意命令无法严格限定到少数文件，因此子 Shell 要求显式整个副本范围；本机 Shell 仍要求父/子 Full 与逐次高危确认，隔离 Shell 仍要求已配置的本机 Linux 容器。

后台进程归属于对应 Invocation，子 Agent 完成前等待自己的进程；子 Agent 的进程工具不能读取或停止同 Run 中其他调用的进程。取消主 Run 会等待模型、子图和进程清理，并记录终态。

## 记录与恢复

每次委派拥有稳定 Invocation、parent_id/depth、模型及工具 Attempt、消息、真实公开用量和 Context。主对话只收到摘要、实际文件/进程产物引用及子历史入口；完整公开记录可按 invocation_id 查询。返回摘要最多 16000 字符、产物 ID 最多 256 项，超限明确标记；完整内容保留在 Invocation 和子历史中。Context.agent_sources 使用实际子定义来源，subagent.event 报告开始、暂停与完成。

子图省略 checkpointer，使用 LangGraph 推荐的调用级继承模式：每次委派独立命名空间，保留同一调用中的中断与恢复。工具开始前先持久化产生它的模型消息，防止进程退出后丢失工具调用归属。对子 Agent 的提问、审批沿用业务资源和父 Run 的 Command 恢复；重放工具包装器时复用原 Invocation，已完成的子调用直接返回保存结果。

进程意外退出导致的 worker_interrupted 图尝试与真正完成的失败结果分开处理；经现有同执行线恢复入口确认后，前者重开原 Invocation 并使用保存的子图状态。公共 Saver 的 alist 用于重建子调用工具归属，不解析或假设私有 namespace 格式。

工具包装的子图不能通过根图 get_state(subgraphs=True) 静态发现，故这里不宣称支持子 Agent 内部断点或任意节点跳转。相应限制由官方[子 Agent 检查点说明](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents#checkpointing-and-state-inspection)明确说明；持久化模式参考[调用级子图](https://docs.langchain.com/oss/python/langgraph/use-subgraphs#per-invocation-default)，编译使用 [create_agent 公开 API](https://reference.langchain.com/python/langchain/agents/factory/create_agent)。本次通过 docs-langchain 与 reference-langchain MCP 核对，并以实际安装的 LangGraph/LangChain 运行测试。
