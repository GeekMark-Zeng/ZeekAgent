---
status: current
reviewed: 2026-12-22
---

# 数据保护与恢复

[English](recovery.md) · [使用手册](../README.zh-CN.md) · [Studio 启动与更新](studio-development.zh-CN.md)

| 要恢复什么 | 用哪条路径 |
| --- | --- |
| 继续一次任务 | 打开会话检查点，先查明待确认的写入、外部请求与审批。重复发送可能造成二次执行或计费。 |
| 找回项目文件 | 检查 Git、任务变更与项目备份。恢复服务数据库不会撤销外部操作。 |
| 从旧服务转入 Rust 服务 | 按下方步骤在独立目录导入、核验并切换。Studio 启动时不会自动迁移。 |
| 已在使用原生服务 | 直接阅读[备份和恢复原生库](#备份和恢复原生库)。 |

## 确认实际数据目录

| Studio 环境 | 固定入口与全新原生库 | 从旧版切换后的原生库 |
| --- | --- | --- |
| 开发版 | `core-dev` | `core-dev.native` |
| 安装版 | `core` | `core.native` |

默认父目录为 `%LOCALAPPDATA%\dev.zeekagent.studio`。设过 `STUDIO_PROFILE_DIR` 时按实际选择的父目录核对。切换后，入口保留 `zeek.db` 和旧写入者的停用标记，旁边的目录保存 `native.sqlite3`、配置、凭据引用和附件。Studio 的连接窗口会显示实际数据目录。**保留两个目录的原名和实体**。缺目录、绑定变化或仍待核验时先停下来检查，避免新建空库。

~~~mermaid
flowchart LR
  A[停服冷备] --> B[独立导入]
  B --> C[只读核对]
  C --> D[锁定原库与程序]
  D --> E[核验后激活]
  E --> F[观察]
  F -->|无新写入和外部效果| G[可申请回退]
  F -->|验证通过| H[结束观察]
~~~

## 准备旧库和导入包

先在隔离副本演练。正式操作前，记录工作区、会话、消息和检查点数量，查明运行中的任务和结果未知的操作。正常退出 Studio，确认服务、监督进程与维护工具都已停止，再重新制作最新冷备。以下 PowerShell 命令在仓库根目录逐段执行，示例选开发版。使用本机固定磁盘上的绝对路径，确保维护目录与服务目录、受控工作区相互独立，留足临时空间。任一步失败即停止。

1. 保留完整旧运行环境、整份旧数据冷备和系统密钥环。用旧服务原有的维护命令核对 `database --data-dir <入口> status`。旧版若有未完成的恢复日志，按该版帮助和日志核实 `recover finish` 或 `recover rollback`。已存在切换登记时改查 `cutover-status`。不要删除 `service.lock`、`restore.pending.json` 或 SQLite 旁文件。
2. 确认 `zeek.db` 没有 `-wal`、`-shm`、`-journal`，再单独复制为 `cold.db`。复制件须与原文件字节一致，禁止硬链接和目录联接。另建纯数据目录，按原相对路径复制已有的 `blobs/`、`config.yaml`、`mcp.json`、`agents/`、`skills/`、`mcp/`、`commands/`、`home/.agents/skills/`、`workflows/`、`plugins/`。这里不放数据库、服务锁和维护日志。
3. 新旧服务程序都要有独立、稳定的位置。切换前若装配脚本保护了旧运行目录，请另行准备完整的原生构建，保留旧程序不动。旧项目锁定的 Python 环境只用于离线导出。导出器只读 `current-26`，对 `current-11` 至 `current-25` 在临时副本上备份、验证并升级。`current-10` 先整理，未知版本停止。

~~~powershell
$entry = Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio\core-dev'
$candidate = $entry + '.native'
$runtime = Read-Host 'Verified native runtime directory'
$migrate = Join-Path $runtime 'zeekagent-migrate.exe'
$server = Join-Path $runtime 'zeekagent-server.exe'
$legacy = Read-Host 'Original service executable'
$python = Read-Host 'Locked legacy development Python executable'
$copy = Read-Host 'Cold copy of zeek.db'
$assets = Read-Host 'Data-only assets directory'
$package = Read-Host 'New transfer directory'
& $python -I -B tooling/migration/profile_export.py --stopped-copy $copy --assets $assets --output $package
~~~

将 `manifest_sha256` 与导入包分开保存。`$candidate` 和 `$package` 均须使用全新路径。清单摘要只确认导入来源。

~~~powershell
$manifest = Read-Host 'Saved manifest_sha256'
& $migrate import --package $package --target $candidate --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Import failed' }
& $migrate status --target $candidate
~~~

## 核对候选库

在 `stage=review` 时核对 `review_sha256`、报告和 `blockers`，保留每次决定及其新摘要。每项处置都必须有对应记录，不能把未知结果当成成功。

| 情况 | 离线处置 |
| --- | --- |
| 遗留的服务商可用性测试中断 | 仅当 `interrupted_provider_probes` 明确列出、无其他归属和引用且人工查明后，执行 `archive-probe --target <候选库> --review-sha256 <当前摘要> --job-sha256 <单项摘要> --operator <操作人>`。只封存这一项，执行结果和用量仍未知。 |
| 暂停中的任务或已接收的回答 | 分别使用 `prepare-resume` 或 `apply-answer`，均指定 `--target`、`--package`、`--review-sha256`、`--session-id` 与 `--run-id`。再次核对状态。准备游标不会启动任务。 |
| 来源、权限、凭据或外部效果无法证实 | 保留原件和报告，继续调查。不要绕过阻碍或重发请求。 |

~~~powershell
$review = Read-Host 'Approved review_sha256'
& $migrate verify-profile --views --target $candidate --review-sha256 $review
~~~

需要在客户端核实时，单独运行 `& $server --data-dir $candidate --review-sha256 $review`，仅连接这次输出的本机端点。确认 `/readyz` 的 `mode` 为 `history-review`。检查原工作区、会话、消息、检查点、附件及权限。核对完整性和统计，关闭只读服务后再进行下一步。

## 切换与回退

由原系统用户确认没有未解决的阻碍，再建立绑定。旧程序指旧服务实际使用的可执行文件，新程序必须是观察期真正启动的那个文件。绑定后保持两个程序、两个数据目录、冷备和凭据不变。

~~~powershell
$operatorName = Read-Host 'Operator'
& $migrate cutover-prepare --source $entry --target $candidate --backup-copy $copy `
  --legacy-program $legacy --service-program $server --operator $operatorName --review-sha256 $review
~~~

另存 `binding_sha256`。入口的 `restore.pending.json` 此时承载 `zeekagent.retired-writer.v1` 标记，防止旧服务取得写入权。准备中断时先检查登记，仅可用完全相同的材料重做同一项准备。

~~~powershell
$binding = Read-Host 'Saved binding_sha256'
& $migrate cutover-status --target $candidate
~~~

对照独立保存的绑定摘要、程序、备份和目录，确认 `prepared` 后再验证。

~~~powershell
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-verify @pair
~~~

核对返回值为 `verified` 后，单独决定是否激活。独立恢复用的 `activate` 无法代替这一步。

~~~powershell
& $migrate cutover-activate @pair
~~~

确认 `active` 后按原入口启动已绑定的构建，例如开发版的 `npm run desktop:dev`。核对实际数据目录，打开原工作区、会话和检查点。再退出 Studio，检查 `cutover-status` 中的首次写入、外部效果与 `rollback_barrier`。即使只打开客户端，初始化也可能产生真实写入。

| 停服后的决定 | 命令与限制 |
| --- | --- |
| 回到旧服务 | `& $migrate cutover-rollback @pair`。只有能证明没有新写入或外部效果、绑定完整且观察未结束时才可回退。确认 `retired` 后才能启用原旧服务。 |
| 回退被阻止 | 若因新写入或效果进入 `held`，核验后用 `& $migrate cutover-resume @pair` 继续同一原生库。其他证据缺口先调查，保持两端停服。 |
| 正式结束观察 | `& $migrate cutover-complete @pair` 永久关闭自动回退，旧写入者继续停用。此后可以更新程序，仍须保留原入口和标记。 |

`npm run prepare:sidecar` 会在替换前检查默认目录和当前指定的隔离目录。替换中断时保留 `core-runtime.swap`，停服后重跑装配命令。保留用户备份和不明副本，只有全部核验通过且不再依赖回退时才清理明确废弃的临时副本。

## 备份和恢复原生库

使用已核实的 `zeekagent-migrate.exe` 作为 `$migrate`。正常停服，选择包含 `native.sqlite3` 的实际目录。默认保护依赖原系统用户的密钥环。若预先单独保管了外部备份密钥，备份、验证和恢复三条命令都指定 `--key-env <变量名>`，变量名以 `ZEEK_BACKUP_` 开头。不要在命令行传入密钥值。

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
~~~

另存 `backup_sha256`，保留原库，恢复到全新目录。

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
~~~

用 `status --target <恢复目录>` 审阅恢复结果，再用新的 `review_sha256` 执行 `verify-profile --views --target <恢复目录> --review-sha256 <摘要>`。确认凭据、配置、权限和外部效果后，独立恢复的副本可用 `activate --target <恢复目录> --review-sha256 <摘要>` 激活。恢复不会改写原入口或自动恢复被暂停的任务。
