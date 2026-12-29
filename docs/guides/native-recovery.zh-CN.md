---
status: current
reviewed: 2026-12-29
---

# 备份与恢复原生资料

[English](native-recovery.md) · [使用手册](../README.zh-CN.md) · [恢复路径](recovery.zh-CN.md)

使用本页前，先在[恢复指南](recovery.zh-CN.md#确认实际数据目录)确认实际资料目录。若源文件是 `zeek.db`，改用[旧库导入](profile-migration.zh-CN.md)。这两条流程的写入权移交条件不同。

| 想做什么 | 走到哪一步 |
| --- | --- |
| 只生成受保护的备份 | `backup`，另存摘要，`validate` 后停下 |
| 查看备份中的历史 | 恢复到全新目录，核对状态和只读视图，暂不激活 |
| 使用无遗留任务的恢复库 | 核验无阻碍后，按独立副本路径决定是否激活 |
| 继续未完成的运行 | 恢复时就要选择指定同级目录，逐项[准备接续](#接续已核实的原生运行) |

PowerShell 示例分段执行，遇到错误立即停止。先将 `$migrate` 和 `$server` 指向同一已核验发行包中的维护程序与服务程序。请使用绝对路径，避免在项目目录中保存备份。

~~~powershell
$runtime = Read-Host 'Verified core-runtime directory'
$migrate = (Resolve-Path -LiteralPath (Join-Path $runtime 'zeekagent-migrate.exe') -ErrorAction Stop).Path
$server = (Resolve-Path -LiteralPath (Join-Path $runtime 'zeekagent-server.exe') -ErrorAction Stop).Path
~~~

## 备份和恢复原生库

使用已核实的 `zeekagent-migrate.exe` 作为 `$migrate`。正常停服，选择包含 `native.sqlite3` 的实际目录。默认保护依赖原系统用户的密钥环。若预先单独保管了外部备份密钥，备份、验证和恢复三条命令都指定 `--key-env <变量名>`，变量名以 `ZEEK_BACKUP_` 开头。不要在命令行传入密钥值。

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
~~~

另存 `backup_sha256`，保留原库，恢复到全新目录。若要接续符合条件的未完成运行，恢复时就要把 `$restored` 指定为同级目录 `$active + '.recovered'`。事后移动恢复文件会破坏身份校验。

### 验证备份

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
~~~

只需要备份时，到此为止。下面的命令会新建一份恢复库。

### 恢复到新目录

~~~powershell
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
~~~

需要回收数据库空闲页时，将上面的 `restore` 命令替换为 `& $migrate compact --backup $backup --target $restored --backup-sha256 $sealed`。临时目录所在磁盘应额外预留两倍数据库大小和 64 MiB。工具会核对压缩前后的记录内容，返回压缩前后库文件的大小和回收字节数。源库与备份均保留，新副本仍会更新事件代次、撤销授权并进入复核。

若 `restore` 或 `compact` 在目标出现前中断，保留受保护的备份、密钥和摘要。确认进程已退出，再执行同一命令。按敏感资料管理遗留的临时目录，禁止直接从中启动服务。若目标已出现，先检查状态。

### 检查恢复后的状态

用 `status --target <恢复目录>` 审阅恢复结果，再用新的 `review_sha256` 执行 `verify-profile --views --target <恢复目录> --review-sha256 <摘要>`。恢复不会改写原入口。只有 `blockers` 为空，且核实原服务已停、凭据、配置和权限无误后，才用 `activate --target <恢复目录> --review-sha256 <摘要>` 激活独立副本。

若报告包含 `incomplete_cutover`，说明备份时仍处于切换观察期。即使所有任务都已结束，此副本也只能用于只读复核。先处理原切换登记。若确认正式保留原生写入端，请在 `cutover-complete` 后重新备份。

## 接续已核实的原生运行

整条恢复链上的服务都要保持停服。使用当前原生写入端刚生成的受保护备份。原目录、数据库身份、内容、工作区身份和权限都须与备份时一致。若原库缺失或已产生新记录，保留候选副本供只读核对，原库中的新输入必须保留。

| 来源 | 未完成运行的移交条件 |
| --- | --- |
| 独立原生库 | 备份中有可核验的原库身份。早期缺少此项保护的备份仍可用于核对。 |
| 由旧服务迁入的 Studio 库 | 先用 `cutover-complete` 结束观察，仅接续在已核验代次下创建的原生运行。保留原配对目录 `core-dev` 和 `core-dev.native`，安装版保留相应的 `core` 和 `core.native`。仍属于旧框架的运行须走原历史复核路径。 |
| 已激活的原生恢复库 | 对**当前实际使用的目录**重新备份。前次移交时的各代身份、封存文件和写入端停用标记须保持完整。由已结束的原生历史独立恢复并激活的副本，也可移交符合条件的新任务。 |
| 切换尚未完成、恢复库未激活或无法证明之前的写入归属 | 保持候选库停用。先完成原来的复核或查明缺失材料，再重新备份。 |

再次移交时，`$active` 指向最近一代原库，`$restored` 在其目录名后再加一次 `.recovered`。例如从 `core-dev.native.recovered` 恢复时使用 `core-dev.native.recovered.recovered`。每一代原目录都继续停用。工具按当前实际路径推导固定的同级目录。已经迁入、随后独立另存的副本若无法核实原交接链，不能接管未完成运行。

| 可移交的检查点 | 激活后的操作 |
| --- | --- |
| 已暂停，下一步将调用模型 | 从新检查点明确选择继续。 |
| 仅有一个未回答的 `ask_user` 请求 | 对原问题答复一次。 |
| 仅有一个尚未发出的 `web_fetch` 首跳待批 | 每次移交都会递增待审批版本，须重新作出单次决定。旧版本审批请求和可复用授权均不生效。 |

未结作业、未知外部效果、无回执的模型请求、复杂委派和其他无法核实的状态都留在复核阶段。切勿为了排查而重发工具或模型请求。每次只确认一项符合条件的运行，逐项核对会话、运行和当前复核摘要。每次成功后会返回新摘要，运行仍保持等待。

~~~powershell
$operatorName = Read-Host 'Operator'
$session = Read-Host 'Reviewed session_id'
$run = Read-Host 'Reviewed run_id'
$review = Read-Host 'Current review_sha256'
& $migrate prepare-resume --source $active --target $restored --operator $operatorName `
  --session-id $session --run-id $run --review-sha256 $review
~~~

全部逐一准备完成后，再次核验最新摘要和只读视图。仅当剩余阻碍只有 `source_ownership` 时，才执行以下命令停用原写入端并激活已复核副本。

~~~powershell
$review = Read-Host 'Verified final review_sha256'
& $migrate activate --source $active --target $restored --review-sha256 $review
~~~

保留各代已停用的目录及其中的 `restore.pending.json` 标记。本次标记安装前，运行仍属于原写入端。若激活在写入标记后中断且候选库仍处于复核阶段，保持双方停服，原样重跑同一条激活命令。切勿删除标记重新启用旧写入端。确认 `activated` 后，用恢复目录启动服务。Studio 不会自动切换所选目录。

## 用 Studio 打开已激活的恢复库

保持前序服务停服，使用已核验的原生服务程序和已激活的实际目录。先确认 `$restored` 含有原样保留的 `native.sqlite3`，再单独启动服务。

~~~powershell
if (!(Test-Path -LiteralPath (Join-Path $restored 'native.sqlite3') -PathType Leaf)) {
  throw 'The activated database is missing'
}
& $server --data-dir $restored --host 127.0.0.1 --port 0
~~~

从本次 `STUDIO_CORE_READY` 输出取得 `endpoint`，在第二个终端按[独立服务指南](core-service.zh-CN.md)核对该地址的 `/readyz` 和 `/api/v1/health`。在 Studio 的连接窗口选择外部服务，填入该回环地址，检查工作区、会话和检查点。外部连接不提供内置服务的浏览器配对和本地适配器检查。退出 Studio 后，在服务终端用 Ctrl+C 停服。再次启动时核对新的端点。

接管前会完整核对每一代已停用原生库的文件清单与摘要，并核对旧版 Studio 的写入端停用标记。之后每次启动会核对所有必需标记，快速检查各代已停用原生数据库的身份、大小、最后写入时间和 SQLite 未结日志。早期复核记录若缺少文件标记，每次启动都须核验该代的完整文件清单。前序目录缺失或核验不符时启动将被阻止。快速检查无法发现所有保留元数据的改动，请继续单独保管各代经过认证的备份。

[恢复路径](recovery.zh-CN.md) · [离线验证范围](recovery.zh-CN.md#离线验证范围) · [调试独立服务](core-service.zh-CN.md)
