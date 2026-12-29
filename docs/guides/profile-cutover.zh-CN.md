---
status: current
reviewed: 2026-12-29
---

# 旧库切换、观察与回退

[English](profile-cutover.md) · [使用手册](../README.zh-CN.md) · [恢复路径](recovery.zh-CN.md)

本页接续[旧库导入与只读核对](profile-migration.zh-CN.md)。**仅在准备正式切换时执行。** 两端保持停服。切换改变唯一写入方，结束观察将永久关闭自动回退。恢复原生备份请走[另一条路径](native-recovery.zh-CN.md)。

## 进入切换前

沿用上一页 PowerShell 环境。换终端时依据独立保存的记录核对变量，不要猜测目录或摘要。

| 变量 | 指向 |
| --- | --- |
| `$entry`、`$candidate` | 原入口和已核对的同级原生目录 |
| `$copy`、`$review` | 刚停机时的冷备文件与最新候选复核摘要 |
| `$legacy`、`$server`、`$migrate` | 原程序、实际要启动的原生程序、同一构建的维护程序 |
| `$binding`、`$pair` | 登记后才获得的绑定摘要和后续命令参数 |

~~~mermaid
flowchart TD
  P[登记 prepared] --> V[核验 verified]
  V --> A[激活 active]
  A -->|仍能证明零写入和零外部效果| R[可核对回退条件]
  A -->|确认保留原生写入端| C[结束观察]
  A -->|出现阻碍| H[保留两端并核对]
~~~

## 切换与回退

由原系统用户确认 `blockers=[]` 并核实旧服务仍已停止。`$legacy` 指旧服务实际使用的可执行文件。`$server` 必须是桌面端观察期实际启动的文件。即使摘要相同，单独复制的 `target/release` 程序也不能代替它。绑定后保留两端程序、数据目录、停服原库、冷备和凭据，观察期内避免重新构建或替换程序。

使用 Studio 自带的 `core-runtime` 时，原位保留完整安装目录和 `studio-runtime.json`。维护工具会按清单核对当前包内的每个文件，并记录原安装目录的文件清单。已变更的文件或指向其他位置的程序链接可能阻止切换。观察期内请保持原程序关闭。

若输出包含 `legacy_runtime_sha256` 和 `server_runtime_sha256`，请与其他登记结果一起另存。早期登记和独立开发程序保留原有的可执行文件绑定，相关应用源码和依赖环境应另行保留并核实。

~~~powershell
$operatorName = Read-Host 'Operator'
& $migrate cutover-prepare --source $entry --target $candidate --backup-copy $copy `
  --legacy-program $legacy --service-program $server --operator $operatorName --review-sha256 $review
if ($LASTEXITCODE -ne 0) { throw 'Cannot register cutover' }
~~~

另存完整结果，包括 `binding_sha256`、`manifest_sha256`、`source_epoch_sha256`、`target_epoch_sha256` 和 `server_sha256`。入口的 `restore.pending.json` 此时承载 `zeekagent.retired-writer.v1` 标记，防止旧服务取得写入权。**不要用旧版 `recover` 处理该标记。** 准备中断时先检查登记，仅可用完全相同的材料重做同一项准备。

~~~powershell
$binding = Read-Host 'Saved binding_sha256'
& $migrate cutover-status --target $candidate
~~~

### 核验绑定后再激活

对照独立保存的绑定摘要、程序、备份和目录，确认 `prepared` 后再验证。

新登记中的 `source_position` 是停服旧库最后分配的事件序号，`source_retention_floor` 是旧库的事件保留边界。工具从与原库逐字节一致的冷备核实两者，即使旧事件已全部清理也能保留最后序号。`projection_position` 是候选库完成导入和复核时的事件位置，可能包括导入产生的事件。早期登记只保留了投影位置。用新版工具查看时，缺少原始凭据的两个旧库字段显示为 `null`，原绑定和回退条件保持不变。请使用同一发行版本的迁移工具和服务程序建立新登记。

若已登记的旧候选库提示需要重新导入，停止切换，查看 `cutover-status` 并按下表核对回退条件，再准备新候选库。观察期内仍可在绑定和标记完整、确认没有新写入或外部效果时退役旧候选库。若登记中断在 `prepared` 且尚未安装标记，保持两端停服，核实后原样重跑 `cutover-prepare`，再决定是否回退。不要手动创建或更改标记。

~~~powershell
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-verify @pair
if ($LASTEXITCODE -ne 0) { throw 'Cutover verification failed' }
~~~

`cutover-verify` 和 `cutover-activate` 都会复查原用户凭据、程序、目录身份、来源及备份。核对返回值为 `verified` 后再决定是否激活。独立恢复用的 `activate` 无法代替这一步。

~~~powershell
& $migrate cutover-activate @pair
if ($LASTEXITCODE -ne 0) { throw 'Activation failed' }
~~~

### 启动核对与观察期决定

确认 `active` 后通过原入口启动已绑定的构建。开发版可用预先构建好的 `npm run desktop:run`。使用 `npm run desktop:dev` 时，若检测到需要替换运行时，请停下核对构建。打开原工作区、会话和检查点，确认实际数据目录。再退出 Studio，检查 `cutover-status` 中的 `first_write`、`first_effect` 与 `rollback_barrier`。首次加载设置就可能发生真实写入。

激活后可打开保留了浏览器报告的旧任务，检查截图和原始进程日志。查看这些历史记录不会让新任务通过验收。导出会话时选择包含产物，会一并导出已完成的日志并创建作业。若还需保留回退机会，请暂缓导出。

| 停服后的决定 | 命令与限制 |
| --- | --- |
| 回到旧服务 | `& $migrate cutover-rollback @pair`。须能证明没有新写入和外部效果、绑定完整且观察未结束。若已到 `retired` 但旧标记仍在，保持两端停服，重跑同一命令。工具会再次核对原程序与新程序、凭据、备份、配置和历史数据。确认 `retired` 且标记已正常移除后再启动原服务。 |
| 因凭据暂时不可用等原因进入 `held` | 保持两端停服，核查日志。仅当 `first_write` 和 `first_effect` 均为空，且能恢复原凭据和完整绑定时，才可重试 `& $migrate cutover-rollback @pair`。工具会重新核验。即使字节相同，更换过的备份也不能代替原件。 |
| 因新写入或外部效果进入 `held` | 保留两代数据并逐项核对新增工作。核验后用 `& $migrate cutover-resume @pair` 继续同一原生库。无法确认时保持两端停服。 |
| 正式结束观察 | `& $migrate cutover-complete @pair` 永久关闭自动回退，旧写入者继续停用。此后可以更新程序。Studio 和独立外部服务重启时仍会核对原目录身份和停用标记，必须保留两者。 |

`npm run prepare:sidecar` 会在替换前检查默认目录、当前指定的隔离目录和程序包旁的占用标记。观察期内，请保留两端完整程序包和所有已登记的修复版，避免把这些位置选作工作区。单独绑定的开发程序只保留对应文件。替换中断时保留 `core-runtime.swap`，停服后重跑装配命令。保留用户备份和不明副本，只有全部核验通过且不再依赖回退时才清理明确废弃的临时副本。

### 回退后再次迁移

若原服务已恢复使用，先正常停服，按[准备独立迁移包](profile-migration.zh-CN.md#准备独立迁移包)重新制作当前冷备、附件副本和完整导出包。保留前次冷备、切换登记和已退役候选库。新内容须来自原目录内同一份旧数据库。工具会核对代次、事件位置、工作区身份和本次冷备。恢复标记、未完成的恢复、来源身份变化或资料不全时，停止迁移。

在 Windows 上用 `cutover-status` 确认前次登记为 `retired`，且 `first_write` 和 `first_effect` 都为空。若回退中断，保持停服，先用前次绑定重试 `cutover-rollback`。旧库停用标记和该次程序占用标记都须已释放。把 `$candidate` 指向原来的 `core-dev.native` 或 `core.native`，把 `$copy`、`$package`、`$manifest` 设为**本次**冷备、导出包和另存的清单摘要。

~~~powershell
$previous = Read-Host 'Saved retired binding_sha256'
& $migrate cutover-archive --target $candidate --binding-sha256 $previous `
  --backup-copy $copy --package $package --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Archive verification failed' }
~~~

确认返回 `archived`，并核对两项摘要。程序把整份退役候选保存在同级的 `core-dev.retired\<前次绑定摘要>` 或 `core.retired\<前次绑定摘要>`。已有归档不会被覆盖。归档目录不可用作项目。若响应丢失，在开始下次导入前保持停服，用相同参数重试。确认归档后，使用本次导出包重新执行 `import`，依次核对、登记、验证和激活。新候选将获得新的复核摘要和绑定。保留所有旧目录和备份，切勿手动替换或移动任何活动库。

### 观察期内核准修复版

仅在已有 `first_write`、观察尚未结束且当前原生程序需要修复时使用此路径。保持两端停服，保留两代数据、所有未决效果、原冷备和旧版程序。在独立位置准备经过核验、适用于同一数据库版本的修复构建。将另存的切换记录与 `cutover-status` 核对，并从独立核准的发布材料取得修复版服务程序的小写 SHA-256。

~~~powershell
$repairRuntime = Read-Host 'Approved repair runtime directory'
$migrate = Join-Path $repairRuntime 'zeekagent-migrate.exe'
$repairServer = Join-Path $repairRuntime 'zeekagent-server.exe'
$repair = @(
  '--target', $candidate,
  '--binding-sha256', (Read-Host 'Saved current binding_sha256'),
  '--manifest-sha256', (Read-Host 'Saved manifest_sha256'),
  '--source-epoch-sha256', (Read-Host 'Saved source_epoch_sha256'),
  '--target-epoch-sha256', (Read-Host 'Saved target_epoch_sha256'),
  '--current-server-sha256', (Read-Host 'Saved current server_sha256'),
  '--service-program', $repairServer,
  '--service-sha256', (Read-Host 'Independently approved replacement server SHA-256'),
  '--operator', (Read-Host 'Operator')
)
& $migrate cutover-rebind @repair
if ($LASTEXITCODE -ne 0) { throw 'Rebinding failed' }
& $migrate cutover-status --target $candidate
~~~

登记后仍处于 `held`。核对 `repairs`、`first_write` 和 `first_effect`。原停用标记仍对应 `owner_binding_sha256`，另存新的 `binding_sha256` 供后续维护使用。若中断，先查状态，在仍处于停服状态时用原参数重试同一条命令。旧摘要无法恢复另一构建。若来源记录、凭据、备份或目录身份无法核实，保持停服。

~~~powershell
$binding = Read-Host 'Newly verified binding_sha256'
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-resume @pair
~~~

确认 `active` 后只启动已核准的修复版。它继续使用同一原生库。已绑定的 Studio 整包须用另一份完整构建修复。观察结束前原位保留所有已登记的构建。未决效果仍需逐项核实，原服务的回退屏障继续生效。

[程序更新与保护](studio-development.zh-CN.md) · [核对迁移测试](recovery.zh-CN.md#离线验证范围)
