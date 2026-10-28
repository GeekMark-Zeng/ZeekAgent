---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 消息分叉与文件边界

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> rc.73 更新：新任务已改为[直接读写工作区](../workspace-tool-evolution.md)。下文工作副本及审核应用流程保留为历史实现与恢复说明。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [执行线续跑](../context-execution-evolution.md)

版本 15 增加会话树、消息分叉预览和独立副本创建。消息分叉创建新 Session，下一次执行使用新 Thread；不复制运行中的 Agent、审批、问题、工具现场或 checkpoint。历史 replay 继续作为原执行线的独立功能实现，不能把消息分叉当作 replay。

## API 流程

1. `POST /sessions/{id}/fork-previews` 提交 message_id 和 expected_message_version，冻结原始消息前缀、具体版本、上下文 epoch、投影摘要及可用文件边界。
2. 查看 file_snapshot_ref 和 available_snapshots。后者包含关联消息/版本/顺序、采集时间、内容摘要、Git 类型/提交以及 manifest 下载链接。
3. `POST /sessions/{id}/forks` 明确提交 preview_id、history_prefix_hash、file_snapshot_ref 和可选 title，返回持久 fork Job 与子会话链接。
4. 等待 Job 完成；有工作区的子会话只有副本 ready 后才能执行。`GET /sessions/{id}/tree` 返回整个祖先根对应的冻结会话树，包含归档会话及独立活动 Run 标识。

无工作区会话要求 file_snapshot_ref 显式为 null。有工作区时必须从预览列出的快照中选择，不会自动改用当前文件或某个更早版本。完全没有有效模型输入的前缀允许 projection_boundary=null；原始历史仍保留。

相同幂等键重试返回原结果；不同键可以从同一有效预览创建多个分支。预览过期、源会话配置版本变化、前缀或文件摘要不匹配时拒绝创建。已经接受的 Job 继续使用冻结数据，不因排队期间预览过期而改换内容。

## 历史与上下文

子会话使用不可变消息版本关联，不复制和重新编号原消息。父会话继续输出或更新旧消息，不会修改继承的版本；预览之后新出现的文件边界也不混入子会话。

原始工具调用、未完成文本、公开 reasoning 和子调用记录作为历史保留。有效模型输入复用 ContextAssembler：省略未闭合工具组、不完整输出和当前上下文 epoch 外的记录，并报告 omitted_open_group_ids、omitted_message_ids 和诊断。不伪造工具结果，也不自动执行继承的调用。

旧消息保留原会话/调用标识；读取子会话历史得到冻结视图，单消息 GET 仍表示原始消息的当前 canonical 版本。客户端应按会话历史视图使用版本信息。新 Run 的 Context 记录实际使用的继承来源，新旧执行线互不替代。

## 文件证据

迁移 0022 增加副本的文件操作代次、消息锚点和预览记录。受控文件操作开始前使现有文件状态关联失效；没有未决效果且采集前后代次一致时，稳定快照才重新成为可关联的状态。

没有新的受控文件副作用时，多条消息版本可以引用同一个已验证快照。这不是逐 token 采集；captured_at 表示实际捕获时间。运行中或未知文件效果不能把旧快照标成当前精确关联，预览改为列出明确可选的稳定边界。

副本 materialize 复用原有 Git worktree/快照实现、身份验证、忽略规则、不可变内容校验与 Job 恢复。新捕获的 Git 快照保留提交基点，原仓库随后新增提交不会改变所选基点。缺少 Git 元数据的旧快照按其已记录的类型恢复，不猜当前 HEAD。

文件状态关联基于服务受控执行记录和已捕获内容；本机模式的执行边界仍见[本机进程](processes.md)。分叉不覆盖父副本或原目录。消息版本、直接附件引用、文件快照和 Job 输入都有保留依赖。

## 授权与配置

新会话重新解析有效主 Agent，后续派发继续检查当前权限和禁用状态。仅在执行环境不变、没有绑定旧副本、授权链仍有效时继承精确的会话级网络 Grant，并保留 source_grant_id；撤销祖先授权仍会使继承项失效。旧文件路径授权、MCP 现场和待决审批不直接复制；用户/项目级授权仍按既有精确匹配规则判断。

用户数据目录 config.yaml 可配置以下服务级限制：

```yaml
settings:
  forks:
    preview_ttl_seconds: 1800
    max_preview_messages: 10000
    max_preview_bytes: 16777216
    max_tree_sessions: 1000
```

这些是服务配额，超过时返回明确错误，不静默截断前缀或会话树。消息关联按批次写入，避免大前缀为每条消息执行独立数据库往返。

框架行为通过 docs-langchain/reference-langchain MCP 核对。官方 [time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel#fork) 说明 update_state 创建 checkpoint 分支，并不会回滚外部文件。本服务按 D19 将消息分叉的上下文重建与原执行线恢复分开，实现中没有跨 Thread 克隆未决现场。
