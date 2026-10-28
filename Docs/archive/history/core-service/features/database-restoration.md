---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 离线数据库备份与恢复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [执行恢复](../context-execution-evolution.md)

I25h 提供离线维护命令。命令与服务使用同一个数据目录实例锁；备份、替换、启用和中断恢复时必须停止该目录对应的服务。只恢复到备份所属的原数据目录；跨项目迁移使用[工作区导入/导出](workspace-transfer.md)。

## 备份范围

备份包含一致的 SQLite 数据库：业务记录、原始历史、官方 Store 数据和原生 checkpoint。使用 SQLite backup API 读取 WAL 中已提交的数据，输出独立 `zeek.db`，并保存 `zeek.backup/1` 清单、应用迁移版本、SHA-256 和原数据目录。升级前自动备份沿用相同格式，旧清单没有目录字段时从 `原数据目录/backups/backup_...` 推断归属。

数据库备份不包含配置文件、Artifact/blob 文件、会话工作副本、Git 仓库、插件环境、系统钥匙环或容器。恢复不会把这些文件或远端效果回滚到备份时刻。必须保留并核对相应文件及凭据；已缺失的产物不能从数据库凭空重建。希望同时保存文件时，应在停服后另外归档原数据目录和涉及的项目目录。

手动备份也位于 `backups/backup_...`，后续服务启动按已配置的备份保留数量清理，默认最近五份；需长期保存时另行复制备份目录。恢复前的原始文件救援副本使用 `rescue_...`，不参与这项自动清理。

## 命令与审核

以下在 CoreService 开发环境执行；安装 wheel 后去掉 `uv run --locked`。`--data-dir` 放在子命令前，也可由 `ZEEK_DATA_DIR` 提供。维护命令只返回 JSON 或错误，不启动 HTTP 服务或任务执行器。

```powershell
uv run --locked zeekagent database --data-dir C:/ZeekData backup
uv run --locked zeekagent database --data-dir C:/ZeekData validate C:/ZeekData/backups/backup_ID
uv run --locked zeekagent database --data-dir C:/ZeekData restore C:/ZeekData/backups/backup_ID
uv run --locked zeekagent database --data-dir C:/ZeekData status
```

也可使用 `python -m zeekagent.database_cli`。`validate` 校验清单、文件摘要、SQLite 完整性、外键和清单中的迁移版本；`restore` 还在隔离的暂存数据库中运行当前包的应用迁移与原生框架 setup。未知或更新的应用 schema 拒绝恢复，不先改动当前数据库。缺失文件、链接、junction、共享硬链接、未合并的备份 WAL/SHM、损坏清单或拷贝期间来源变化均拒绝使用。

成功恢复后返回 `zeek.restore/1` 报告，状态为 `awaiting_review`。服务在打开业务或原生框架写连接之前检查该状态，尚未启用时拒绝启动。报告包括：

| 字段 | 含义 |
|---|---|
| `report.restore_id` / `review_digest` | 本次恢复身份及精确报告摘要；启用时同时提交 |
| `backup_directory` / `backup_sha256` | 来源及恢复时实际验证的数据库摘要 |
| `source_revision` / `restored_revision` | 来源和暂存迁移后的应用版本 |
| `rescue_directory` | 替换前原数据库、WAL、SHM 的救援目录 |
| `event_epoch` | 新事件纪元；原有 SSE 游标失效 |
| `held_run_ids` / `held_job_ids` | 所有恢复后等待核对的非终止任务，包括旧排队任务 |
| `unknown_operation_ids` | 备份中在途或已未知的操作；恢复后均为 unknown |
| `reopened_approval_ids` / `revoked_grants` | 重新待审的未执行操作审批，以及已撤销的记住授权数量 |
| `blocked_configuration_writes` | 已停止自动执行的配置/资源文件写入，含原操作 ID、路径及前后摘要，不含正文或凭据 |
| `database_only` | 固定为 true，提醒此操作的恢复范围 |

核对实际工作副本、产物、配置、插件环境、凭据及备份后的外部效果后，以报告中的真实值启用：

```powershell
uv run --locked zeekagent database --data-dir C:/ZeekData activate --restore-id restore_ID --review-digest sha256:DIGEST
uv run --locked zeekagent --data-dir C:/ZeekData
```

错误身份或摘要拒绝启用；重复提交同一已启用报告返回原结果。启用只解除服务启动限制。旧 Run、Job 仍须逐项核对并显式恢复，不能把启用当作已核实所有外部操作。

## 任务与授权恢复规则

- 原有已终止任务、确认成功的操作、公开历史和 checkpoint 保留。所有非终止 Run/Job 改为 `recovery_required`，工作者租约清空，旧原生 continuation 队列阻塞。恢复会提高这些可变记录的版本，过时审批或恢复请求返回版本冲突。
- 备份中的 running Operation 改为 unknown，原 unknown 保留；必须经现有证据核对接口解决。备份中未开始的操作可能在备份后已经执行过，不能仅凭旧数据库状态认定“从未执行”。核对每个待恢复任务及其文件/远端效果；无法确定时保持停用或取消该任务，不盲目继续。
- 未开始操作所属的 pending/approved 审批重新变成 pending，保留稳定审批 ID 与 request_version，提升资源版本，清除旧决定；所有未撤销 Grant 撤销。历史确认成功的操作不会因此重新请求执行。
- 尚未完成的配置和 Agent/Skill/Provider 等资源文件写入转为 conflict，释放原写入占用并保留原记录。服务不会恢复执行这些旧写入。按报告核对当前文件后，通过相应管理接口和新的幂等键重新发起需要的修改。
- 原生检查点仍可核对、补建待答问题并封存遗留尝试，但不会自动把待核对 Run 转成可派发等待状态。由备份恢复产生的待核对 Run 可以补交问题答案，提交答案或审批不会自动派发；使用当前版本与最后确认的 checkpoint 调用 `POST /runs/{id}/resume` 后才恢复执行。普通非备份恢复的 recovery_required Run 不因此开放输入接口。
- 没有已确认 checkpoint 的旧排队任务不能伪造续跑点；取消旧 Run 后显式 retry，或创建新一轮任务。Job 使用现有 `GET /jobs/{id}/operations` 与版本化 `POST /jobs/{id}/resume` 核对及恢复。
- 细粒度事件、分页快照及缓存幂等响应清除；事件 epoch 与签名密钥更新。旧 SSE、分页游标返回 410，客户端重新读取资源、版本及活动 Run 快照，不沿用备份前缓存。

## 替换中断与回滚

替换前先完成暂存迁移和校验，再将当前 `zeek.db`、`zeek.db-wal`、`zeek.db-shm` 原始字节复制到独立救援目录。当前数据库即使损坏也可以保留。文件内容刷新到磁盘；支持的平台同时刷新目录元数据。

`restore.pending.json` 在任何原数据库文件替换之前落盘。只有暂存与救援摘要校验通过才会继续替换；替换完成后移除日志并清理本次独占暂存目录。只要日志存在，服务始终拒绝启动。中断后查看状态并选择一个操作：

```powershell
uv run --locked zeekagent database --data-dir C:/ZeekData status
uv run --locked zeekagent database --data-dir C:/ZeekData recover finish
# Alternatively, restore the exact file set that existed before replacement:
uv run --locked zeekagent database --data-dir C:/ZeekData recover rollback
```

`finish` 使用原暂存内容继续安装，结果仍待审核启用；`rollback` 恢复原始文件集合，包括原 WAL/SHM，不尝试打开可能损坏的原数据库。回滚不会让原本损坏的数据库变得可启动。暂存、救援文件或日志被损坏时保持阻塞，不能删除日志强行启动。完成后的救援目录保留，不自动删除唯一的旧文件副本。

这里验证的是进程中断与文件替换故障恢复，不把故障注入测试等同于真实断电、文件系统损坏或其他操作系统的验收。实际 Windows 测试、定向回归及当前限制见[实施记录](../implementation.md)；Linux/macOS 的实际运行、外部 Provider/Gist 和真实容器引擎继续由 I26/I27 验收。
