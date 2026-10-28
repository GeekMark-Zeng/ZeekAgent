---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 记忆事实、关键词索引与恢复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

当前补充（2026-09-14）：I16a–I16i 已完成。显式对话工具见[即时记忆写入](memory-tools.md)，相关注入见[记忆上下文](../context-execution-evolution.md)，语义能力见[语义检索](semantic-memory.md)，自动提取见[提取流程](memory-extraction.md)。下文保留早期批次记录；其中“后续接入”应结合这些更新阅读。

本批交付手动创建、读取、版本化修改、删除和关键词搜索。自动提取开关不影响手工记忆。scope 显式指定时优先；省略时根据 workspace_id 或 session_id 的实际工作区推导，无工作区则写用户级；不接受会话与工作区不一致。首次启动生成稳定本地 user_id，保存到同一数据库，随备份恢复。

事实只通过官方 [BaseStore](https://reference.langchain.com/python/langgraph.store.base/BaseStore) 公共异步方法读写。用户和项目分别使用 `("users", user_id, "memories")`、`("projects", workspace_id, "memories")`。内容、创建时间、版本、来源、置信度和 retain_forever 放在 item.value；API 映射为 never_forget。原生 Store 的 Item.created_at 会在替换写入时改变，因此不能直接作为 API 的创建时间。

`0012_memories` 增加定位目录、mutation journal、删除抑制和 FTS5 投影。目录不保存记忆正文，关键词索引只用于召回；结果必须重新读取 Store，检查身份、状态、未完成写入和抑制记录。Store 丢失时返回依赖错误，不能拿索引中的内容补成成功。中英文关键词复用已验证的规范化分词，FTS 投影可从现存 Store 事实重建；恢复/维护 HTTP 入口由后续运维模块承接。

写入顺序为业务意图提交 → 独立 Store put/delete → 新业务事务完成目录/索引/事件/幂等响应。不会持有 SQLite 业务写锁调用 Store。每个记忆仅一个待完成意图；同 key、完整 value 重放覆盖 Store 部分成功。启动和后续写入会核对未完成意图，成功后清理意图正文。响应缓存保留既有幂等语义，不作为查询事实源。

删除先提交来源摘要/规范内容指纹抑制，再调用 Store。即便 Store 暂时不能删除，读取/搜索仍立即排除旧事实及同内容副本。没有来源摘要只表示未知，不会被 SQL 的 NULL 比较扩大成整个作用域。明确重新记住可以解除相关抑制，已删除的旧资源 ID 仍不可读。自动提取路径后续也必须检查这些记录，不能换 key 复活知识。

never_forget 禁止自动过期，不表示始终注入上下文。手工设置 superseded/expired 仍生效；关键词搜索只返回 active。列表内部支持明确作用域与冻结分页，显式删除会从旧分页中继续排除。D45 已确认并接入 listMemories：默认只列用户级，指定 workspace_id 只列该项目。

未选定语义索引时 auto 使用 keyword，显式 semantic 返回 dependency_unavailable。D44 已确认由服务级 memory.embedding_provider_ref 显式选择用户级 Provider，语义索引实现继续接入。后续 Store 索引必须用公共 `aput(index=["content"])` 限定嵌入字段：已安装 SQLite Store 版本对通用 fields 配置存在兼容差异，不能意外把来源等元数据发到远端。本批使用 index=False，未发送 embedding 请求。

相关记忆注入已在 I16c 接入真实模型调用，见[相关记忆与上下文](../context-execution-evolution.md)。语义索引及重建 Job、自动提取/去重/失败通知、记忆工具/命令、全量目录灾难重建继续实施，I16 整项保留未完成。


I16d 更新：上述未配置时的关键词行为保留；已配置的语义检索、正文索引与模型切换已接入，见[官方 Store 语义记忆检索](semantic-memory.md)。前文未实现说明为早期批次边界，自动提取与后台维护仍未完成。
