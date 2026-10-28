---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 变更提案、审核与可恢复合入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> rc.73 更新：新任务已改为[直接读写工作区](../workspace-tool-evolution.md)。下文工作副本及审核应用流程保留为历史实现与恢复说明。

[返回文档总索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [文件快照](file-snapshots.md)

本模块落实 D69–D74，只提供核心服务 API。文件工具、子 Agent 和客户端界面由各自任务接入。

## 提案与审核

工作副本 ready 后，读取 WorkingCopy ETag，再 POST `/api/v1/working-copies/{id}/changesets`，正文默认 `{}`。接口返回 202 JobAccepted；完成后 JobResult 的 changeset_id 指向不可变提案。相同幂等键和语义请求返回同一 Job。

创建时要求会话没有活动 Run。持久 capture_job_id 预留从接受起阻止新 Run 领取，失败/完成时释放；重试重新检查空闲条件。后台进程尚由 I11 接入，其写入租约也须遵守此预留。外部编辑器不受进程内预留约束，稳定采集沿用 D68 的有界重试。

GET ChangeSet 和 `/files` 使用持久快照分页。每项包含 before_state/after_state、增删改或 rename、二进制标记、目录类型、执行位及结构依赖。旧内容和新内容分别通过 before_artifact_id/after_artifact_id 下载；普通 UTF-8 文件提供 diff_artifact_id，超出 max_diff_bytes（默认 1 MiB）或 max_diff_lines（默认 10000 行）、二进制或纯元数据变化时说明省略原因，完整字节仍保留。

`POST /changesets/{id}/decisions` 绑定当前 ETag、expected_version、changeset_digest 和选择集合。reject 不写文件，也不会让后续提案继承拒绝。未应用项可重新决定，已应用项不能反悔；不同客户端的版本竞争返回 412。

仅内容完全相同且候选唯一时配对 rename。目录增删作为独立条目；文件/目录替换显式列出必要的子项删除或父目录创建依赖，不能通过只接受父项隐式删除未审核内容。

## 明确选择后的应用

`POST /changesets/{id}/apply` 返回后台 Job。只接受已接受且尚未应用的条目，正文中的 expected_target_states 必须完整匹配冻结提案的前置状态。键是相对路径；rename 必须同时传旧路径的状态与新路径的 null（不存在），不允许通过换一个预期 hash 绕过已发生的原目录变化。

```json
{
  "expected_version": 2,
  "changeset_digest": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "selection": {"file_ids": ["change_example"]},
  "expected_target_states": {"new.txt": null}
}
```

服务按工作区串行持有合入权，先验证全部目标和内容引用；任何预存冲突都不写所选文件。实际执行遵循结构依赖，再次检查相关路径、根目录身份和内容状态。目录只做显式 mkdir/rmdir，不递归删除；存在未审核子项时冲突。

每个条目都有稳定 Operation，rename 的两端属于同一条目。文件通过同目录暂存与受控发布写入，修改既有文件时尽量保留其普通权限位；元数据只保证已声明的类型/执行位，不保真复制 ACL、所有者和时间戳。rename 和文件/目录替换可能包含多次系统调用；多文件批次也不承诺原子性。不能对不协作的外部编辑器提供跨“校验与写入”两步的绝对原子保证。

中途冲突停止余项。ApplyJobResult.files 区分 applied、conflict、unknown、not_applied；已成功路径推进累计基线，初始快照及旧提案保持不变。默认新提案不重复列出已应用内容；原目录的其他编辑不会被自动同步进副本。

## 冲突和中断后的继续

普通冲突不自动执行文本合并。可修正目标回到已审核的前置状态，再发起新的 apply；也可在手动合并副本后，以 `refresh_target_base: true` 创建新提案，显式以原目录当前稳定状态作为新基线。刷新不修改任何项目文件；未同步进副本的原目录编辑会在新提案中完整显示，仍须审核。

结果不确定时保留工作区合入权，禁止新任务绕过。先 GET `/jobs/{id}/operations` 并核对实际路径，通过现有 Operation resolutions 提交证据。确认成功的结果格式如下，其中 after_state 原样取该 Operation 的冻结文件描述：

```json
{"file_id":"change_example","status":"applied","after_state":null}
```

确认成功者只复用结果；确认未执行者才允许再次派发。然后 POST Job resume，仍使用同一 Job、提案、选择和操作身份。已记录成功后发生的新用户编辑不会因恢复而被重写。

决定停止整个中断合入时，先核对所有 unknown/running 项，再 POST `/changesets/{id}/abandon`，绑定当前版本和 digest。服务取消旧 Job，创建只结算元数据的新 Job：保留已成功项和相应基线，释放工作区，不派发其他文件。存在未核对项、实际仍在运行或版本变化时拒绝放弃。

## 存储与边界

迁移 0018 增加 ChangeSet、ChangeFile、工作区合入权和副本采集预留。业务写入、版本、Job 和 SSE 事件保持短事务；原始内容、提案、累计基线通过 BlobStore/Snapshot/Artifact 及保留引用关联。服务重启恢复仍依赖已有 Job 和 Operation 规则，不复制或替换 LangGraph Saver。

已接入七个审核相关 API。文件工具前后快照、分叉锚点、后台进程写入协调、临时目录和保留记录清理、其他宿主平台验收仍由 I10/I11/I14/I25/I27 承接。没有自动 commit/push，也未在用户工作区运行本批测试的文件合入；测试只操作临时项目。


## 验证记录

一次完整回归 601 项通过、3 项符号链接权限跳过；随后显式刷新/取消窗口完成定向验证，最终受影响的审核、恢复、目录采集与副本模块 52 项通过、1 项权限跳过。Ruff/格式/mypy（176 源文件）、OpenAPI rc.13 标准与等价性检查通过。仅在 Windows 本机实际验证；POSIX 执行位的逻辑差异有测试，macOS/Linux 和容器尚未实机验收。
