# 文件快照内容底座

[返回文档总索引](../README.md) · [任务清单](task-list.md) · [实施记录](progress.md)

## 已实现：I09a

本批交付内部 `SnapshotContentStore`，接收调用方已经取得的文件字节，不遍历工作区或执行 Git。它复用附件的 `BlobStore`，按 SHA-256 去重保存内容；不可变清单记录相对路径、内容摘要、字节数和可执行位，也可保存空目录名称。

文件和目录排序后生成规范 JSON，同样的树不受枚举顺序影响；内容、路径或执行位变化产生不同摘要。发布前逐个核验引用内容，读取时验证清单和文件的长度、摘要及严格 schema。损坏、缺失、重复路径、文件/目录冲突和不支持的清单版本明确失败，既有快照内容不会随新版本发布而被替换。

清单中的路径只是内部相对键，不能直接当作本机路径使用；拒绝绝对路径、父级穿越、反斜杠、冒号、空路径段、NUL 和 `.git` 元数据。尚未实现恢复，因此这些检查不构成实际写文件的路径授权或目标平台兼容性检查。

## 接入约束与尚未完成项

- `SnapshotBlob` 是内容摘要与长度引用，不是公共 Snapshot 资源或恢复锚点。当前不新增 API，也不报告工作副本能力已可用。
- 本层写入文件及清单的内容 blob。后续应用服务须登记 Snapshot 身份、Artifact 元数据与保留引用，再在事务中公布 ready；当前尚未登记这些业务资源，也未创建 `snapshots/<id>/manifest.json` 的索引。
- 发布不是宿主文件系统原子快照。稳定目录采集、Git worktree、忽略/排除策略、特殊文件处理、后台 Job、会话运行前置检查、分叉和审核应用仍由 I09 后续任务实现。
- 大小限制由调用方传入的 BlobStore 决定；本批没有确定或激活工作副本的文件数、总量、超时等产品默认值。
- 当前仅提供普通文件内容这一原语，不决定目录采集遇到符号链接等对象时应保留还是拒绝。Q63–Q68 的产品选择仍待用户答复，不作为已确认决策写入架构基线。

## 框架边界与验证

2026-09-07 通过 `docs-langchain` 和 `reference-langchain` 核对：[LangGraph checkpoint 历史](https://docs.langchain.com/oss/python/langgraph/checkpointers#get-state-history)与 [StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)保存图状态。由此划分职责：图执行线继续使用原生 Saver；宿主文件的内容版本由现有附件存储和本清单层承接，不能把恢复 checkpoint 当作已恢复工作区文件。不引入 Deep Agents。

新增 32 项定向测试通过，覆盖重建 Store 后读取、原始二进制/换行/空文件、执行位、内容去重、版本独立性、路径及树冲突、缺失/损坏内容、规范编码和不可变模型。Ruff、格式与 mypy（156 个源文件）通过。本批是未接入运行链的独立底座，无数据库迁移或共享代码修改，未执行完整套件。
