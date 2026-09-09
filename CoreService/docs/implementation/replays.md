# 历史检查点预检与重放

[返回索引](../README.md) · [任务清单](task-list.md)

本批接入 `GET /api/v1/sessions/{id}/checkpoints`、`POST /api/v1/runs/{id}/resume-previews` 及已有 resume 的 `action=replay`。普通 continue 继续原 Run；replay 创建新 Turn/Run、填写 origin_run_id，并保留原 Thread。原 Run 的终态、消息和原检查点不被重写。

## 选择与预检

检查点通过官方 Saver 的 `alist` / `aget_tuple` 读取，不查询或修改框架表。只列出可关联业务 Run 的根命名空间、已初始化的检查点；返回来源 Run、代次、superstep、兼容性及保留引用，不暴露 channel_values。列表分页冻结元数据，后续新检查点不会进入旧分页。列表冻结不等于永久保留，执行仍重新校验实际存储。

预览要求原 Run 已结束、会话空闲且没有未知副作用；暂停任务应先继续或显式取消，不能同时占用同一会话执行槽。检查点的 Thread、Run、图版本、配置摘要和代次来自实际存储，不能只凭客户端提交的引用判断归属。

预览冻结模型历史输入、原目标及该代次已生效引导、文件摘要和既往 Operation 列表。原 Thread 的历史节点在重放时可能重新执行，网络和命令效果也可能重复；预览列出该影响，不将已完成的任意 Shell 收据当作可跨环境重用的缓存。预览有效期使用 `forks.preview_ttl_seconds`；接受后的 Run 持有独立保留引用，有效期到期不会改变已接受输入。

## 文件与授权

`filesystem_action=keep_current_copy` 固定表示保留当前工作副本。比较基点优先使用该执行保存的验证基线，否则使用副本审核基线；`comparison_kind` 明确标注来源。这些差异不声称是检查点瞬间的完整文件状态，也不执行文件回滚。需要恢复历史文件应使用消息分叉及明确选择的快照。

接受和实际派发前均重新采集并校验受控文件内容、Git HEAD 与采集配置；不一致时拒绝使用旧预览。配置与凭据沿用已有实时派发检查，旧审批和问题答复不会映射成新 Run 的授权。未决 Operation 必须先核对，不因重放而自动重试。

## 原生执行与上下文

使用 LangGraph 原生 `Command(update=...)` 从所选根检查点创建分支，更新业务 Run/调用/代次身份；根节点中的子图会重新进入，新的提问和审批走现有持久恢复入口。仍在原 Run 内的 continue 使用原检查点续跑，不经过历史分支入口。

重放输入采用已冻结的 native messages，尚未进入 context 节点的检查点则按其时间、原轮次上限及不可变消息版本重建。原会话后来新增的消息、后续轮次和之后才生效的引导不会泄漏进旧边界。新 Run 后续输入仍可在安全边界生效。上下文读回增加 `checkpoint_sources`，标注实际使用的历史检查点，避免把没有业务消息映射的 native ID 伪装成消息版本。

实际验证覆盖根节点顺序/并行重放、嵌套提问、原 Run 不变、文件不回滚及两次摘要校验、HTTP 预览/摘要/幂等、代次引导边界。真实 Provider、容器和其他宿主平台继续在整体交付验收中记录。

框架依据：[官方时间旅行](https://docs.langchain.com/oss/python/langgraph/use-time-travel)、[SQLite Saver.alist](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/aio/AsyncSqliteSaver/alist)。相关接口已通过 LangChain MCP 核对，并由已安装框架的行为测试验证。

## 工作流检查点与重复重放（I14c）

通用检查点目录识别当前工作流编译版本，返回可恢复的根检查点；预览和重放沿用相同接口、会话执行槽、精确版本与文件影响摘要。纯逻辑/审批工作流不要求配置聊天模型。新 Run 保留源工作流版本、原生 thread 及 origin_run_id，原 Run 和原检查点不改写。

重放保留所选检查点之前的状态和结果，后续审批/提问重新生成；不会复制旧答案或把继承的完成记录发布为本次节点执行事件。根目录的粒度为父图 super-step，显式子图的内部调试继续通过工作流调试接口进行。

已核对 LangGraph 的[重放与子图语义](https://docs.langchain.com/oss/python/langgraph/use-time-travel#subgraphs)、[Command](https://reference.langchain.com/python/langgraph/types/Command) 以及锁定依赖的 Saver 实现。当前依赖对已有 fork 再用 Command(update) 时可能复用旧待处理写入，已用重复重放复现。服务使用框架 checkpoint 复制/创建函数与 Saver.aput 保存独立分支，仅更新 Run 所有权和对应通道版本，保持原调度前沿，不复制 pending writes/答案，再由原生图继续执行。该适配不新增节点调度引擎。

预览冻结检查点时间之前已持久化的引导消息版本；后来的引导不进入此次重放。再次重放已经重放过的 Run 时，继续保留其继承的历史引导。模型实际使用的工作流输入与历史引导关联源检查点，便于 Context 读回核对。文件仍保持预览时的当前副本，派发前再次校验，并不声称检查点自带精确文件镜像。

33 项专项及兼容性回归通过，覆盖完成前缀、重新提问、普通对话重复重放、工作流多次重放、引导时间边界、实际上下文来源和既有检查点/调试接口。Ruff 与三平台类型检查通过；全服务最终验收继续由 I25–I27 承接。
