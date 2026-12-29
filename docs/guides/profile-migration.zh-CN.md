---
status: current
reviewed: 2026-12-29
---

# 从旧库导出并只读核对候选库

[English](profile-migration.md) · [使用手册](../README.zh-CN.md) · [恢复路径](recovery.zh-CN.md)

**到哪里为止**　本页结束时，新目录应处于 `review` 阶段。此时可以检查历史，不允许直接接管写入。原库继续保留。只需要备份 `native.sqlite3` 时，改用[原生备份与恢复](native-recovery.zh-CN.md)。

| 阶段 | 继续前核对 |
| --- | --- |
| [准备副本](#准备独立迁移包) | 原服务已停、冷备一致、程序和密钥可用 |
| [导出和导入](#导出和导入) | 保存 `manifest_sha256`，使用独立目标，查 `status` |
| [候选核对](#核对候选库) | 候选摘要和阻碍项、权限和身份、会话与检查点 |
| [正式切换](profile-cutover.zh-CN.md) | 上述检查通过后再决定，单独的 `activate` 不适用于旧库导入 |

## 准备独立迁移包

[Rust 离线命令](../../tooling/migration/native/src/export/mod.rs)只读已停机的数据库副本，核对[源表结构](../../tooling/migration/native/src/export/layouts.json)，导出期间无需启动旧服务。迁移包中含有可直接阅读的私有历史，请单独保存在项目目录外，并限制本机访问权限。

| 来源 | 处理方式 |
| --- | --- |
| `native.sqlite3` | 直接前往[备份和恢复原生库](native-recovery.zh-CN.md)。 |
| `current-26` 的 `zeek.db` | 只读导出单独的冷备副本。工具会拒绝原库文件名、硬链接、路径重定向和仍有日志的数据库。 |
| `current-10` 至 `current-25` | 工具先核验临时副本，再把历史记录转换成当前传输格式，对检查点分块去重。原库保持不变。 |
| 未知结构、未完成的恢复或损坏的检查点 | 停止迁移，保留数据库、旁文件和密钥。先在原安装环境核对，再制作新的冷备。 |

先在隔离副本上演练。正式切换时暂停受理新任务，记录工作区、会话、消息和检查点数量。核对长任务、派工、审批、写入租约和进程归属。正常退出所有连接到该库的 Studio 实例，单独停止外部服务，确认监督进程与维护工具都已停止，再制作**最新冷备**。演练副本只供核对，不能直接接管日常库。

以下 PowerShell 示例在已验证的新构建仓库根目录逐段执行，适用于开发版。使用本机固定磁盘上的绝对路径，确保维护目录与服务目录、受控工作区相互独立，留足临时空间。冷备和导入包包含私有历史，按原库权限保护。任一步失败即停止。

1. 保留原安装包、整份原数据冷备和系统密钥环。已登记切换的资料库请先查 `cutover-status`。不要删除 `service.lock`、`restore.pending.json` 或 SQLite 旁文件。
2. 确认 `zeek.db` 没有 `-wal`、`-shm`、`-journal`，再单独复制为 `cold.db`。复制件须与原文件字节一致，禁止硬链接和目录联接。另建纯数据目录，按原相对路径复制已有的 `blobs/`、`config.yaml`、`mcp.json`、`AGENTS.md`、`home/.agents/AGENTS.md`、`agents/`、`skills/`、`mcp/`、`commands/`、`home/.agents/skills/`、`workflows/`、`plugins/`。这里不放数据库、服务锁和维护日志。
3. 在独立安装位置准备完整原生构建，保留旧程序不动。开发版用 `npm run prepare:sidecar` 和 `npm run build` 预先装配并核查 `desktop-resources/core-runtime`。若原运行目录仍被保护，换到已验证的独立源码副本装配。安装版请把示例中的 `core-dev` 改为 `core`，把 `$runtime` 指向该安装的 `resources/core-runtime`。
4. 确认凭据使用受保护的引用。导出器会拒绝结构化设置中直接嵌入的密钥，并排除原事件签名密钥。导出失败时无法激活迁移包，须经原安装环境核对并重新制作冷备。

## 导出和导入

~~~powershell
$profileRoot = if ($env:STUDIO_PROFILE_DIR) {
  $env:STUDIO_PROFILE_DIR
} else {
  Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio'
}
$entry = Join-Path $profileRoot 'core-dev'
$candidate = $entry + '.native'
$runtime = (Resolve-Path -LiteralPath '.\desktop-resources\core-runtime' -ErrorAction Stop).Path
$migrate = Join-Path $runtime 'zeekagent-migrate.exe'
$server = Join-Path $runtime 'zeekagent-server.exe'
$legacy = Read-Host 'Original service executable'
$copy = Read-Host 'Cold copy of zeek.db'
$assets = Read-Host 'Data-only assets directory'
$package = Read-Host 'New transfer directory'
& $migrate export --stopped-copy $copy --assets $assets --output $package
if ($LASTEXITCODE -ne 0) { throw 'Export failed' }
~~~

将 `manifest_sha256` 与导入包分开保存。首次导入要为 `$candidate` 和 `$package` 选择全新路径。若中断后状态为 `loading`，只能用同一构建、同一完整包和原摘要重新执行 `import`。若来源、基线或关联不一致，保留现场，重新准备独立副本。

~~~powershell
$manifest = Read-Host 'Saved manifest_sha256'
& $migrate import --package $package --target $candidate --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Import failed' }
& $migrate status --target $candidate
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect candidate' }
~~~

在隔离目录中也可以用 `& $migrate upgrade --stopped-copy $copy --assets $assets --package $package --target $candidate` 一次完成上面的导出和导入。两处输出都要用新目录，两个摘要分别另存。此命令复用相同的结构校验、导出和导入流程，之后仍须核对并单独切换。如中断时还没有保存清单摘要，保留现场，换新目录从可信冷备重新转换。

### 恢复中断的文件替换

早期恢复过程中可能留下格式为 `zeek.restore-journal/1` 的 `restore.pending.json`。保留原目录，在本机另做**独立副本**，包含日志、完整的 `rescue_<id>` 文件集和准备好的 `.restore_<id>` 目录，不复制服务锁。从单独保存的维护记录核实日志摘要和原数据目录的绝对路径。已停用写入端的保护标记必须保留，本命令不会将它当成恢复日志。

~~~powershell
$snapshot = Read-Host 'Separate copy of the interrupted restoration'
$recorded = Read-Host 'Original recorded data directory'
$extract = Read-Host 'New extraction directory'
$journal = Read-Host 'Trusted lowercase SHA-256 of restore.pending.json'
& $migrate recover finish --snapshot $snapshot --recorded-directory $recorded `
  --journal-sha256 $journal --target $extract
if ($LASTEXITCODE -ne 0) { throw 'Recovery was blocked' }
~~~

用 `finish` 提取已准备的库。若要取回替换前的文件，把 `finish` 改成 `rollback`，即使准备库已损坏也可执行。两者都会先核对全部救援文件摘要，成功才发布新目录。原库和日志保持不变，输出的 `stopped.db` 供独立核对。若结果中 `side_files` 为真，须保留整套文件，另行取得一致且已关闭的库副本后再导出。提取文件不会激活服务，也不会解除恢复保护。

## 核对候选库

在 `stage=review` 时核对 `review_sha256`、报告和 `blockers`。每项处置后重新查 `status` 并另存新摘要。下表中的 `prepare-resume` 和 `apply-answer` 都要求 `--target`、`--package`、`--review-sha256`、`--session-id`、`--run-id`，一次只处理一个运行。

| 情况 | 离线处置 |
| --- | --- |
| `cutover_required` | 旧服务导入库必须完成配对切换。仍在 `review` 阶段时，按下文核实原库并登记。若早期构建已将副本标为 `activated`，却没有有效登记，保持两端停服，保留两代数据，先核对新增工作及外部效果。不要用重新导入覆盖副本。 |
| `credentials` | 在原系统用户下核对凭据引用、环境变量和密钥环。首次 `cutover-prepare` 在停用旧写入者前检查凭据。若先前已有登记，保持两端停服并查 `cutover-status`。 |
| `workspace_intake_reimport_required` | 早期候选库遗漏或改动了工作区的 HyperAgent 接单策略或版本。保持两端停服。尚未登记切换时，保留旧副本，用已核实的迁移包导入全新目录，另存新的复核摘要并重新验证。 |
| `coordinator_selection_reimport_required` | 早期候选库与原来的 HyperAgent 设置不一致。按上一步重新导入，核对保存的模型和服务商。 |
| `provider_catalog_reimport_required` | 早期候选库遗漏了归档 `config.yaml` 中的用户服务商，或与原服务商目录不一致。重新导入全新目录，分别核对用户选择和工作区覆盖。 |
| `provider_source_conflict` | 归档的用户配置启用了原目录中已删除或停用的服务商。先在原服务核对并解决冲突，再重新冷备。保持已撤销凭据和未批准的工作区端点停用。 |
| `history_hyper_config` | 核查原库设置是否损坏、含重复键、开关类型错误或仅有服务商却无模型。先在原服务解决问题，再重新冷备。不要改写迁移包。 |
| 遗留的服务商可用性测试中断 | 仅当 `interrupted_provider_probes` 明确列出、无其他归属和引用且人工查明后，执行 `archive-probe --target <候选库> --review-sha256 <当前摘要> --job-sha256 <单项摘要> --operator <操作人>`。只封存这一项，执行结果和用量仍未知。 |
| 已暂停、待输入或待审批 | 对能核实检查点、来源、权限和全部先前效果的任务执行 `prepare-resume`。任务保持等待。激活后分别由用户明确继续、回答或重新决定这一次审批。 |
| 已收到回答，尚未处理 | 可直接执行 `prepare-resume`。若先用 `apply-answer` 单独处理既有回答，仍须用返回的新摘要执行 `prepare-resume`。不要再次发送回答。 |
| `pending_write_reservation_requires_review` | 对可恢复的运行逐一执行 `prepare-resume`。只有主任务、调用者、代次、路径、成功回执和文件快照都匹配，才能保留这次已完成写入的路径预留。预留用于防止其他任务冲突，不授予写权限。仍有未核实的路径或其他任务的预留时，保持停用，回原服务核查。 |
| 其他未结作业、活动子任务、工作流、未确认的写入或进程 | 保持候选停用。切换登记前，回到原服务逐项核实结果并结清，再停服、重新冷备和导入。无法核实时保留阻碍。 |
| 来源、权限、凭据或外部效果无法证实 | 保留原件和报告，继续调查。不要绕过阻碍或重发请求。 |

### 核对只读视图和工作台

~~~powershell
$review = Read-Host 'Approved review_sha256'
& $migrate verify-profile --views --target $candidate --review-sha256 $review
if ($LASTEXITCODE -ne 0) { throw 'Candidate verification failed' }
~~~

客户端核对时，单独运行 `& $server --data-dir $candidate --review-sha256 $review`，仅连接本次输出的本机端点。确认 `/readyz` 返回 `mode=history-review`。检查工作区、会话、消息、检查点、Diff 和历史权限。附件按历史记录中的引用和离线完整性校验结果核对。只读端不开放附件原文下载、凭据或写操作。核对完用 Ctrl+C 关闭服务，等待退出后再继续。

在会话中查看保存时的权限和执行环境。这两项只描述历史会话，不会给核对服务授予权限。进入 HyperAgent 后可核对保存的模型选择，空会话列表也能查看。未记录的值保持未知。

复核会逐个工作区比对原来的接单策略和版本，包括用户从暂停切回「继承」的记录。只有从未设置过的工作区才从「继承」第 1 版开始。早期报告中的 `blockers=[]` 不能单独证明这些设置已经保留。

**新库以及从 current-10 和 current-11 导入的库默认关闭 HyperAgent。** current-12 至 current-26 已有的库若没有协调设置或缺少 `enabled` 字段，沿用当时的默认启用行为。自动派工仍需明确授权。若用户已关闭 HyperAgent，即使保存了自动派工偏好也不会执行。读取历史记录不会启动作业或重试结果未知的操作。

核对状态显示“只读”，悬停可查看服务返回值 `read_only_review`。界面仅展示保存的协调模型，不读取凭据。系统生成的服务商编号默认收起，悬停模型可查看完整引用。激活后，若原选择缺少可核实的服务商身份或同名服务商已被替换，请在协调模型菜单中明确重选再提交任务。

**结束条件**　保留本次导出的清单、受保护的原件和最新 `review_sha256`。关闭只读核对服务。若需要正式接管，进入[切换与回退](profile-cutover.zh-CN.md)。只是演练时，停在这里。
