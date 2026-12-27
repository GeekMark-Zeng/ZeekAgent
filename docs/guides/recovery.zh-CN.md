---
status: current
reviewed: 2026-12-27
---

# 数据保护与恢复

[English](recovery.md) · [使用手册](../README.zh-CN.md) · [Studio 启动与更新](studio-development.zh-CN.md)

| 要恢复什么 | 用哪条路径 |
| --- | --- |
| 继续一次任务 | 打开会话检查点，先查明待确认的写入、外部请求与审批。重复发送可能造成二次执行或计费。 |
| 找回项目文件 | 检查 Git、任务变更与项目备份。恢复服务数据库不会撤销外部操作。 |
| 从旧服务转入 Rust 服务 | 按下方步骤在独立目录导入、核验并切换。Studio 启动时不会自动迁移。 |
| 已在使用原生服务 | 直接阅读[备份和恢复原生库](#备份和恢复原生库)。 |

## 继续任务或从历史步骤重放

| 情况 | 操作 | 结果 |
| --- | --- | --- |
| 任务在已确认的检查点暂停 | 在对话中选择「从检查点继续」。 | 服务重新核对原运行，保留已完成的操作。如有外部操作结果未明，请先核对。 |
| 希望从较早的步骤开始一次独立执行 | 在「检查点」中展开对应任务，选择「预览恢复」。核对路径、操作和提示，再点「查看并确认重放」和「开始重放」。 | 在同一会话新增一轮。历史上下文只取到所选步骤，文件使用工作区当前版本。之前的授权、待答问题和验收结论不会沿用。 |

预览不会把文件还原到历史版本。重放可能重复工作或产生费用。预览过期或任务有变时，需要重新核对。即使新运行很快结束，对话也会按受理回执切换到新一轮，原答复仍保留在消息中。[恢复测试](../verification/README.zh-CN.md#验证检查点恢复)覆盖继续执行、隔离和过期决策。

## 在 Windows 上恢复出厂设置

连接内置服务后，打开 **设置 → 常规 → 本地服务 → 恢复出厂设置**。请先结束运行中的任务，将需要保留的内容导出到 Studio 资料目录之外。重置会永久清除当前资料的历史和本地恢复能力。丢失凭据主密钥后，单独保留数据库备份也可能无法恢复凭据。

1. 选择「查看重置选项」，输入大写 `RESET`，点击「退出并核对」。Studio 依次关闭浏览器、服务和数据库，此时还没有删除数据。
2. 在独立的 Windows 窗口核对路径和数量。默认选中「否」。确认是要清除的资料后才选「是」。维护期间请勿启动其他实例。
3. 等待「重置完成」，再用原来的资料目录打开 Studio。需要重新登记项目和配置模型连接。

| 范围 | 处理方式 |
| --- | --- |
| 当前资料 | 清除本地数据库、会话、附件、检查点、工作区登记、加密凭据、受管日志、浏览器状态和偏好设置。 |
| 已迁移的数据库 | 核对独立迁移回执，调用内置迁移工具结束观察，再一并清除新旧数据库。自动回退能力随之关闭。 |
| 备份与密钥 | 清除能识别的自动升级备份和迁移备份。仅对未共用的默认资料处理归属匹配的 Windows 凭据条目。隔离资料保留可能共用的系统密钥。开发版和安装版共存时保留共用连接配置。 |
| 当前资料之外 | 保留项目文件、程序、外部服务、其他资料、手动导出文件和无法确认归属的备份。清除本机连接不会撤销服务商端的密钥。 |

如出现服务占用、SQLite 日志尚未写回、项目目录重叠、链接或无法核对迁移等提示，请先处理对应问题。若清理中断，请保留程序占用标记、原始回执和剩余的 `.studio-reset-*` 目录。提示「只完成了部分重置」时，可能还有文件或密钥条目未清除。请以完成提示为准。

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

## 准备独立迁移包

[Rust 离线命令](../../tooling/migration/native/src/export/mod.rs)只读已停机的数据库副本，核对[源表结构](../../tooling/migration/native/src/export/layouts.json)，导出期间无需启动旧服务。迁移包中含有可直接阅读的私有历史，请单独保存在项目目录外，并限制本机访问权限。

| 来源 | 处理方式 |
| --- | --- |
| `native.sqlite3` | 直接前往[备份和恢复原生库](#备份和恢复原生库)。 |
| `current-26` 的 `zeek.db` | 只读导出单独的冷备副本。工具会拒绝原库文件名、硬链接、路径重定向和仍有日志的数据库。 |
| `current-10` 至 `current-25` | 工具先核验临时副本，再把历史记录转换成当前传输格式，对检查点分块去重。原库保持不变。 |
| 未知结构、未完成的恢复或损坏的检查点 | 停止迁移，保留数据库、旁文件和密钥。先在原安装环境核对，再制作新的冷备。 |

先在隔离副本上演练。正式切换时暂停受理新任务，记录工作区、会话、消息和检查点数量。核对长任务、派工、审批、写入租约和进程归属。正常退出所有连接到该库的 Studio 实例，单独停止外部服务，确认监督进程与维护工具都已停止，再制作**最新冷备**。演练副本只供核对，不能直接接管日常库。

以下 PowerShell 示例在已验证的新构建仓库根目录逐段执行，适用于开发版。使用本机固定磁盘上的绝对路径，确保维护目录与服务目录、受控工作区相互独立，留足临时空间。冷备和导入包包含私有历史，按原库权限保护。任一步失败即停止。

1. 保留原安装包、整份原数据冷备和系统密钥环。已登记切换的资料库请先查 `cutover-status`。不要删除 `service.lock`、`restore.pending.json` 或 SQLite 旁文件。
2. 确认 `zeek.db` 没有 `-wal`、`-shm`、`-journal`，再单独复制为 `cold.db`。复制件须与原文件字节一致，禁止硬链接和目录联接。另建纯数据目录，按原相对路径复制已有的 `blobs/`、`config.yaml`、`mcp.json`、`AGENTS.md`、`home/.agents/AGENTS.md`、`agents/`、`skills/`、`mcp/`、`commands/`、`home/.agents/skills/`、`workflows/`、`plugins/`。这里不放数据库、服务锁和维护日志。
3. 在独立安装位置准备完整原生构建，保留旧程序不动。开发版用 `npm run prepare:sidecar` 和 `npm run build` 预先装配并核查 `desktop-resources/core-runtime`。若原运行目录仍被保护，换到已验证的独立源码副本装配。安装版请把示例中的 `core-dev` 改为 `core`，把 `$runtime` 指向该安装的 `resources/core-runtime`。
4. 确认凭据使用受保护的引用。导出器会拒绝结构化设置中直接嵌入的密钥，并排除原事件签名密钥。导出失败时无法激活迁移包，须经原安装环境核对并重新制作冷备。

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

若原服务已恢复使用，先正常停服，按[准备旧库和导入包](#准备旧库和导入包)重新制作当前冷备、附件副本和完整导出包。保留前次冷备、切换登记和已退役候选库。新内容须来自原目录内同一份旧数据库。工具会核对代次、事件位置、工作区身份和本次冷备。恢复标记、未完成的恢复、来源身份变化或资料不全时，停止迁移。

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

## 备份和恢复原生库

使用已核实的 `zeekagent-migrate.exe` 作为 `$migrate`。正常停服，选择包含 `native.sqlite3` 的实际目录。默认保护依赖原系统用户的密钥环。若预先单独保管了外部备份密钥，备份、验证和恢复三条命令都指定 `--key-env <变量名>`，变量名以 `ZEEK_BACKUP_` 开头。不要在命令行传入密钥值。

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
~~~

另存 `backup_sha256`，保留原库，恢复到全新目录。若要接续符合条件的未完成运行，恢复时就要把 `$restored` 指定为同级目录 `$active + '.recovered'`。事后移动恢复文件会破坏身份校验。

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
~~~

需要回收数据库空闲页时，将上面的 `restore` 命令替换为 `& $migrate compact --backup $backup --target $restored --backup-sha256 $sealed`。临时目录所在磁盘应额外预留两倍数据库大小和 64 MiB。工具会核对压缩前后的记录内容，返回压缩前后库文件的大小和回收字节数。源库与备份均保留，新副本仍会更新事件代次、撤销授权并进入复核。

若 `restore` 或 `compact` 在目标出现前中断，保留受保护的备份、密钥和摘要。确认进程已退出，再执行同一命令。按敏感资料管理遗留的临时目录，禁止直接从中启动服务。若目标已出现，先检查状态。

用 `status --target <恢复目录>` 审阅恢复结果，再用新的 `review_sha256` 执行 `verify-profile --views --target <恢复目录> --review-sha256 <摘要>`。恢复不会改写原入口。只有 `blockers` 为空，且核实原服务已停、凭据、配置和权限无误后，才用 `activate --target <恢复目录> --review-sha256 <摘要>` 激活独立副本。

若报告包含 `incomplete_cutover`，说明备份时仍处于切换观察期。即使所有任务都已结束，此副本也只能用于只读复核。先处理原切换登记。若确认正式保留原生写入端，请在 `cutover-complete` 后重新备份。

### 接续已核实的原生运行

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

### 用 Studio 打开已激活的恢复库

保持前序服务停服，使用已核验的原生服务程序和已激活的实际目录。先确认 `$restored` 含有原样保留的 `native.sqlite3`，再单独启动服务。

~~~powershell
if (!(Test-Path -LiteralPath (Join-Path $restored 'native.sqlite3') -PathType Leaf)) {
  throw 'The activated database is missing'
}
& $server --data-dir $restored --host 127.0.0.1 --port 0
~~~

从本次 `STUDIO_CORE_READY` 输出取得 `endpoint`，在第二个终端按[独立服务指南](core-service.zh-CN.md)核对该地址的 `/readyz` 和 `/api/v1/health`。在 Studio 的连接窗口选择外部服务，填入该回环地址，检查工作区、会话和检查点。外部连接不提供内置服务的浏览器配对和本地适配器检查。退出 Studio 后，在服务终端用 Ctrl+C 停服。再次启动时核对新的端点。

接管前会完整核对每一代已停用原生库的文件清单与摘要，并核对旧版 Studio 的写入端停用标记。之后每次启动会核对所有必需标记，快速检查各代已停用原生数据库的身份、大小、最后写入时间和 SQLite 未结日志。早期复核记录若缺少文件标记，每次启动都须核验该代的完整文件清单。前序目录缺失或核验不符时启动将被阻止。快速检查无法发现所有保留元数据的改动，请继续单独保管各代经过认证的备份。

## 离线验证范围

在仓库根目录运行 `cargo test --locked -p zeekagent-history -p zeekagent-migrate`。测试需要 Node.js 启动[合成数据生成器](../../tests/compatibility/rust_history/fixture.mjs)，在独立目录重建测试库，调用实际导出命令并检查核验与接管状态。无需模型账号。

2026 年 12 月 27 日，使用 75 份合成副本与原导出器逐份对照，检查点逻辑流、业务实体流的摘要及文件清单、工作区身份全部一致。[交接测试](../../tooling/migration/native/tests/handoff.rs)覆盖 17 个受支持的源版本。另在版本 10、24 和 26 中独立修改工作区现有文件后，再次打开原始差异和验收记录，二者仍与当时的交付相符。实际资料库的凭据和工作区路径需在激活前单独核对。

[离线维护测试](../../tooling/migration/native/tests/maintenance.rs)在首个数据块解密后中断了真实恢复进程。残缺的临时副本无法启动，使用同一份受保护备份重新恢复后，新副本停在待复核状态。测试还核对了空间回收、离线转换、受损日志、两种恢复选择及 Windows 路径别名。
