---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 工作区与会话的归档、删除和清理

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [API 参考](../../../reference/api/api-reference.md) · [兼容性记录](../../../reference/api/breaking-changes.md)

2026-09-19，API `1.0.0-rc.70`。本次按用户确认的两种删除语义实现：工作区删除级联逻辑删除所属会话；单独删除会话物理清理可回收数据。原始项目目录不属于删除目标。

rc.73 后新任务直接写原工作区；删除会话仅删除文件跟踪记录和可回收服务数据，保留原目录。历史副本才有对应的管理目录可清理，见[直接工作区](../workspace-tool-evolution.md)。

## 接口

| 操作 | 请求 | 结果 |
|---|---|---|
| 归档工作区 | `PATCH /api/v1/workspaces/{id}`，`{"archived":true}` | `200 Workspace`，新 ETag |
| 恢复工作区 | 同上，`{"archived":false}` | `200 Workspace` |
| 删除工作区 | `DELETE /api/v1/workspaces/{id}` | `204`，无正文；级联逻辑删除会话 |
| 归档、恢复会话 | 既有 `PATCH /api/v1/sessions/{id}`，设置 `archived` | 保留可恢复的完整记录 |
| 删除会话 | `DELETE /api/v1/sessions/{id}` | `202 JobAccepted`，`kind=session_delete` |
| 查询清理结果 | `GET /api/v1/jobs/{job_id}` | 结果包含清理数量及共享消息保留数量 |
| 恢复失败清理 | 既有 `POST /api/v1/jobs/{job_id}/resume` | 沿用同一清理记录继续执行 |

PATCH 必须携带最新 `If-Match`。两个 DELETE 同时要求 `If-Match` 和 `Idempotency-Key`，没有请求正文；网络重试复用原请求头。相同 DELETE 重试返回原接受结果。已存在清理任务时，新删除请求返回 `409` 和 `job_id`，应查询或恢复这个任务。

`GET /workspaces` 增加可选 `archived` 和 `deleted`，`GET /sessions` 增加 `deleted`；均位于 `/api/v1` 下。默认 `deleted=false`；`deleted=true` 是维护用的删除记录列表，可以获得最新 version、deleted_at、purged_at、deletion_job_id。工作区逻辑删除后的会话可从该列表取得版本，再逐个提交物理清理。删除记录不能通过 PATCH 恢复。

## 生命周期与并发

归档工作区阻止新会话、分叉和新一轮执行。已经接受的运行继续按其冻结配置执行；归档不等于取消。会话原有归档规则继续有效。

删除前检查所有依赖：运行必须终止；后台任务必须完成、失败或取消；不允许仍运行或结果未知的 Operation；仍存活的进程与 MCP 连接需先停止或断开。冲突返回 `409 dependency_conflict`，`details.blocking_resources` 列出阻塞项。不会在 DELETE 中暗中取消正在执行的任务。

会话删除接受后立即隐藏，清理在后台执行。存储维护门禁等待已有请求、运行和后台执行离开文件读写区，等待期间仍可查询状态和提交取消；进入清理区后短暂延后新访问，避免附件刚写入但尚未登记时被回收。SSE 不持有长期门禁，每次读取按删除状态过滤。清理处理器等待和执行合计最多 900 秒；超时或文件占用会留下可恢复的失败 Job，不把未完成清理标成成功。

S82 修正：进入独占清理区后，`GET /api/v1/health`、`GET /readyz` 和单个 Job 的 GET/HEAD 查询仍可读取已提交的状态，不等待文件回收完成。其他资源和文件访问继续受维护门禁保护，不用扩大所有读取权限来绕开回收竞态。

## 物理清理边界

- 删除私有消息、消息版本、关键词索引、有效上下文副本、运行及工具记录、相关冻结预览和可回收配置快照。
- 分叉引用哪个消息版本，就保留哪个版本；删除原会话后仍可读取分叉历史。最后一个引用会话被清理时，再回收共享内容。
- LangGraph 检查点使用原生 `adelete_thread` 清理，包括 checkpoint 和 writes；依据[官方检查点接口](https://docs.langchain.com/oss/python/langgraph/checkpointers#delete_thread-/-adelete_thread)，不直接猜测框架内部表结构。
- 附件与文件快照按剩余引用计算保留集合；同一 digest 仍被其他产物或快照引用时不删除底层文件。
- 仅删除用户数据目录中按工作区 ID、copy ID、attempt ID 创建的托管副本。拒绝路径逃逸和目录链接；Git 副本核对原仓库身份与 worktree 登记后注销。不删除原始项目内容。
- 保留必要的 Session/Turn 身份占位，维持分叉和外键关系；清理后的会话标题为 `Deleted session`，占位不包含原始消息正文。
- 独立长期记忆、升级备份、已经下载的导出和已发布的 Gist 不随会话删除。此功能不是对历史备份或 SQLite 空闲页的安全擦除。

清理计划先和业务数据清理一并提交，再处理原生 checkpoint 与文件；计划保存待清理线程、托管路径、blob digest 和结果计数。进程中断后沿用计划执行；重试删除 blob 前再次检查当前引用，防止误删重启后重新使用的内容。

## 客户端兼容性

删除后的普通资源、历史、搜索、执行恢复和直接访问入口返回 `404` 或不再列出；仍被可访问分叉引用的消息、附件继续可读。会话树遇到被删除的祖先时，以可访问子树为根。

删除会使服务内已有分页快照失效；旧游标返回 `410 snapshot_expired`，客户端重新读取第一页。已删除资源的旧创建、导出等幂等响应被替换为无正文的失效标记，重放返回 `410`，不会返回原始消息或用旧键重新创建资源。删除本身的幂等回执保留。

删除工作区后可以重新登记同一路径，获得新的工作区 ID。配置文件保留在项目目录，旧工作区授权和历史身份不会因此变成新工作区的身份。

## 升级与验证

数据库升级为 `0034_resource_lifecycle`；升级前自动备份。原工作区、会话默认未删除，工作区默认未归档。SQLite 重建工作区表后，在提交前核对整个数据库的外键完整性；仅未删除记录参与根路径唯一性约束。旧版本回退需恢复兼容备份。

验收覆盖和本次实际检查结果统一记录于[实施记录](../implementation.md)；真实用户数据库未执行删除操作，测试只使用临时数据目录。

## S82：清理任务阻塞工作区加载（2026-10-11）

14:13:46 接受的 `session_delete` 持有全局维护门禁，工作区状态、会话历史和任务查询均在60秒客户端期限后超时；作业最终在14:28:49因900秒上限失败。只读检查发现全文索引含68523个消息版本，按未索引的 `message_id` 查询一条消息需约2.58秒。旧代码对每条消息查一次、对每个删除版本再查一次，造成重复全表扫描。运行线程采样显示主要等待SQLite工作线程，不能把这种现象当成客户端原生崩溃。

修正为一次扫描取得候选消息的全文索引rowid，再根据实际保留版本分批按rowid删除，仍在原事务内提交。分叉冻结版本、固定版本和其他会话的索引继续保留。没有修改全文索引结构、扩大删除范围或延长客户端超时；已有库直接适用。索引行为依据 [SQLite FTS5](https://www.sqlite.org/fts5.html)，查询性能以本机实际执行计划与测量为准。

先复现状态查询超时及1180个历史版本下超出50万SQLite虚拟机指令预算的清理失败，再验证修复。16项定向回归通过，包含共享版本、附件、原工作区文件、外键和失败恢复；追加确认健康、就绪与任务状态可查询而普通资源读取仍被门禁阻挡。生产库仅做只读诊断，失败删除任务保留原记录，不用直接SQL删除或清空历史来恢复界面。
