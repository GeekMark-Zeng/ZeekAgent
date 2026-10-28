---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Workspace Tool Evolution

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

Current implementation and accepted rules are maintained in the current guides. The following sections retain unique source evidence and stage-specific numbers.

<a id="direct-workspace"></a>

## 直接使用工作区文件（rc.73）

Source: `CoreService/docs/implementation/direct-workspace.md`.


[返回索引](../../legacy-documentation-home.md) · [权限说明](workspace-tool-evolution.md) · [生命周期](features/resource-lifecycle.md)

2026-09-20，按用户要求取消新任务的工作副本执行方式。本文覆盖旧设计中“每个会话创建独立目录、审核后应用到原项目”的约定。前后端继续只通过公开 HTTP/SSE 契约交互。

### 当前行为

- 创建会话时绑定已注册工作区的原目录，后台记录稳定的初始文件快照；不会复制项目或创建 Git worktree。文件工具直接访问原目录，本机 Shell 的 cwd 也是原目录；隔离后端将该目录挂载为 `/workspace`。
- Build 有相应权限即可写工作区；Plan 仍只允许计划目录等既有范围。权限、委派路径、摘要前置条件和高风险审批规则不因目录变更而放宽。
- Git 状态/差异/日志支持工作区当前分支及 packed refs，读取不改动原索引。Git 写操作使用工作区当前分支；不自动切换或创建分支。显式提交、拉取、推送仍受原有审批和版本条件约束。
- 同一工作区的不同会话共享文件，Run 排队执行；其他会话的活动进程、未知副作用及文件/Git Job 会阻止冲突执行。历史快照继续用于回执、查看差异与追踪，不作为另一个执行目录。
- “变更”显示已记录的工作区差异，新会话没有“应用变更”步骤。服务端拒绝对直接工作区重复应用冻结提案，避免旧快照覆盖新编辑。
- 分叉复制对话历史，共享工作区当前文件。`file_snapshot_ref` 必须为 null，非空历史文件恢复请求明确拒绝；预览中仍可查看历史文件边界。
- 删除会话清理会话记录、可回收的附件和快照；保留工作区代码。删除工作区仍为逻辑删除，不删除原始目录。历史目录的清理仍限定在服务管理的目录内。

### 旧会话衔接

已接受的旧 Run 不偷偷改换执行目录。发起下一轮前，服务检查旧会话没有待处理 Run、进程、未知副作用或捕获/应用 Job，并对照原基线、历史目录和工作区当前内容。

历史改动已经恢复到工作区时，原会话切换为直接访问工作区，保留旧目录和历史快照。尚未恢复或存在不同内容时返回 409，列出 `legacy_root`、`workspace_root` 和相对路径；不覆盖任何文件。可以从“历史任务文件”审核并恢复，或在外部完成有冲突检查的文件复制，再提交新轮次。

旧的持久目录位于服务数据目录的 `workspaces/<workspace_id>/copies/<copy_id>/attempt_*`，不是随应用退出自动删除的系统临时目录。它源于旧版隔离设计，与 dev/release 无关。

### 接口兼容与职责

`WorkingCopy.storage_mode` 新增 `workspace | managed`，缺省 `managed` 兼容历史持久记录。新会话固定为 `workspace`；`root_path` 是原工作区路径。旧的资源名、`working_copy_id`、准备 Job 和 HTTP 路径暂作兼容标识，不再代表新任务有独立文件副本。无需数据库表迁移。

`settings.working_copies` 保留为文件快照配置键，客户端显示“文件快照”。`kind=worktree` 表示可使用 Git 的文件根，不能再据此推断 detached HEAD 或另一个 Git 工作树。

服务端负责目录绑定、权限、写入、并发与清理；客户端仅根据公开 `storage_mode` 显示工作区差异或历史恢复入口，不读取服务数据库，也不自行搬动服务器文件。

### 权限模式

| 权限 | 含义 |
|---|---|
| `workspace_readonly` | 工作区只读 |
| `workspace_full` | 工作区内读写；不授予任意本机 Shell 权限 |
| `full` | 允许完整本机能力；仍受工具禁用、Agent/父Agent权限、审批和委派范围约束 |

设置入口：设置 → 权限；项目覆盖在设置 → 工作区 → 编辑工作区配置；Agent 上限在 Agents 中编辑或创建内置 Agent 的可编辑覆盖。`automatic_level` 是自动放行等级，`max_level` 是上限。Plan/Build 是任务模式，trusted_local/isolated 是执行环境，两者与上述权限档位分开。更改配置后新轮次生效，旧 Run 的冻结上限保留。

测试与构建结果见[实施记录](implementation.md)。



<a id="file-tools"></a>

## 文件工具与原生 Agent 执行

Source: `CoreService/docs/implementation/file-tools.md`.


[返回索引](../../legacy-documentation-home.md) · [任务清单](implementation.md) · [权限判定](workspace-tool-evolution.md)

### 当前读取工具

I10b 已接入普通文件写入、编辑、删除及前后快照，详见[写入与核对](workspace-tool-evolution.md)。I10c 已增加[内容搜索](workspace-tool-evolution.md)，提供有界 ripgrep 和固定文本回退。I10d 增加显式编码的[二进制读写](workspace-tool-evolution.md)；下表的 read_file 描述默认文本模式，字节模式的参数和结果见该文档。

当前读取工具包括 read_file、list_directory、search_files 和 search_content，主模型需支持工具调用。运行配置版本 28 支持显式外部读取和无工作区会话，按实际权限上限与原生审批执行，见[外部文件访问](features/external-files.md)。工作副本内保持原有受控读取；早期版本按各自冻结协议执行。

调用由 LangChain 原生 ToolNode 调度；接入 I10b 后，同一主调用内的文件工具串行运行以协调前后快照，不同会话仍可并行。`StructuredTool` 负责输入结构校验，`awrap_tool_call` 负责执行前复核、错误消息和持久记录；没有新增自定义 ReAct 循环。复用依据为 [LangChain 工具文档](https://docs.langchain.com/oss/python/langchain/tools) 与 [AgentMiddleware.awrap_tool_call](https://reference.langchain.com/python/langchain/agents/middleware/types/AgentMiddleware/awrap_tool_call)，已通过 docs-langchain/reference-langchain MCP 及安装包签名核对。

### 输入和结果

当前读取路径可为工作副本相对路径或显式本机绝对路径，目录根用 `.`；无工作区时只接受绝对路径。外部范围按独立授权处理；修改工具在工作副本中使用相对路径，版本 31 可按 full 上限和审批修改显式外部普通文件，见[外部访问](features/external-files.md)。拒绝链接、junction、Git 管理目录、网络共享和设备路径，目录列举可以显示链接类型但不遍历。文件内容属于输入数据，不能授权执行或覆盖用户指令。

| 工具 | 参数 | 结果与限制 |
|---|---|---|
| `read_file` | `path`；`start_line=1`；`max_lines=200`，最大 2000 | UTF-8/UTF-8 BOM 文本、整个原始文件的 `digest`、起始行、总行数和 `next_line`；保留换行，按完整行装入最多 64 KiB 文本，不截断单行；二进制、超大单行明确失败 |
| `list_directory` | `path="."`；`limit=200`，最大 1000 | 直接子项相对路径、file/directory/link/unsupported 类型及 `truncated`，不列出 Git 管理目录；需要完整列表时可提高 limit 或缩小范围 |
| `search_files` | 单个正向 gitwildmatch `pattern`；`path="."`；`limit=200`，最大 1000 | 匹配文件路径与 `truncated`；使用 pathspec，遵循根及子目录 `.gitignore`、子级覆盖及被忽略父目录不下降规则 |

读取文件上限取工作副本 `max_file_bytes` 与 4 MiB 的较小值。目录扫描受工作副本 `max_files` 约束；搜索最大深度 64，累计 ignore 文件内容受同一读取上限约束；最终 JSON 最多 128 KiB，超限返回错误。这些是当前适配器的有界输入/输出限制，不表示完整文件或搜索结果已上传为 Artifact。搜索按稳定目录遍历顺序返回，不承诺全局相关性排序。`list_directory`/显式读取不以 gitignore 作为权限过滤；只有搜索使用忽略规则。

### 权限与取消

I08d 支持用户配置 `~/.zeek/config.yaml` 和原项目 `.zeek/config.yaml` 的 `settings.permissions`：

```yaml
settings:
  permissions:
    automatic_level: workspace_full
    max_level: full
    allowed_tools: [read_file, list_directory, search_files, search_content, write_file, edit_file, delete_file]
```

两个级别均支持 `workspace_readonly`、`workspace_full`、`full`。`allowed_tools` 省略或 null 表示此层不缩小工具集合，空列表禁止全部工具。用户和项目配置分别形成硬限制，项目列表不能覆盖用户限制。接受 Run 时冻结两层配置；派发前重读两层并与冻结限制、当前 Agent 的工具/工作副本边界取交集。取消、代次变化、待处理引导、工作副本绑定变化或配置失效会阻止派发。运行中放宽配置不能扩张本轮已冻结权限。

Build 的上限为工作副本读写，Plan 为只读加 `.plan/` 的 write_file 例外；外部读取仍需有效 full 上限，自动级别不足时还需原生审批；不扩大默认 Build 上限。D47 已在普通文件写工具落实，具体边界见[写入与核对](workspace-tool-evolution.md)。会话级自动权限覆盖、自定义 Agent/父节点硬限制、批准后 native interrupt 恢复及权限配置激活管理仍在 I08/I12/I19/I23 中实施。

复用 `limits.tool_timeout_seconds`。文件工作线程持有取消信号和截止时间；Run 取消先通知并等待线程退出，再收束运行；写入效果不确定时保留恢复核对状态和会话执行槽。检查路径及文件打开前后的身份、大小、时间变化，读取期间变化返回错误。此处是受信任本机读取保障，不能对不合作的本机进程提供 OS 级原子隔离；容器模式仍由 I11 实现。

### 历史与事件

每个调用创建 tool Attempt，记录成功、失败或取消；成功与可恢复输入/权限错误都保存 `tool_result` 消息，并返回真实 `ToolMessage`。完整工具调用组在后续轮次可重建，未完成调用组按已有上下文规则排除。没有副作用的读取不创建虚假的 Operation，`tool.execution.operation_id` 为 null；具有副作用的工具仍需真实 Operation，规范升级为 rc.14。

每次后续模型调用前封存此前已完成的助手输出，协调流投影避免追加到已封存消息；Context 返回这次真正使用的用户消息、助手工具调用和工具结果的稳定 ID、版本与摘要。客户端通过 `message.completed`、`tool.execution` 和既有消息/Attempt/Context API 读取结果。取消对应 Attempt 为 cancelled，工具状态事件为 failed；缺失的结果不会伪装为成功。

### Git 读取 I10e

版本 5 的 Git worktree 会话已接入 git_status/git_diff/git_log；Build/Plan 均可读取，临时 Git 配置和索引防止查询触发共享索引写入或仓库外部程序。详见[Git 读取](features/git-reads.md)。

### 后续任务

版本 7 已接入[本机 Shell 与进程管理](features/processes.md)，专用文件工具继续使用本节的副本范围，宿主任意命令遵循单独的执行上限与逐次审批。文件写入的原生审批已在 I08e 接入。

版本 29 已接入工作副本子目录删除；Git 写入、网络抓取/搜索 Provider、权限配置及审批编辑、容器执行器已在后续模块接入。版本 31 已补齐外部普通文件修改；跨模块及真实环境验收继续由 I25–I27 承接，最终状态见连续实施计划。模拟模型协议测试不代表真实外部 Provider 联调。



<a id="file-mutations"></a>

## 文件写入、快照与副作用核对

Source: `CoreService/docs/implementation/file-mutations.md`.


[返回索引](../../legacy-documentation-home.md) · [文件工具](workspace-tool-evolution.md) · [审核与合入](features/changesets.md) · [任务清单](implementation.md)

### 已交付 I10b / I09e

新接受的受信任本机 Run 可通过原生 LangChain 工具调用修改独立会话工作副本。Build 提供 `write_file`、`edit_file`、`delete_file`，版本 29 增加 `delete_directory`；Plan 仅增加 `.plan/` 中的 `write_file`。工作区原目录只在既有 ChangeSet 审核/应用流程中写入，不因这些 Agent 工具自动改变。没有自动提交或推送 Git。

I10b 引入冻结的 `file_tool_version=2`，I10c 的版本 3 包含内容搜索，I10d 的版本 4 增加[二进制读写](workspace-tool-evolution.md)，I10e 的新运行使用版本 5 并增加 Git 读取。旧记录缺少此字段时按版本 1 仅注册原有读取工具，升级不扩张已接受 Run 的能力。服务/项目权限、模型能力与执行模式约束仍适用；隔离模式没有本机写入回退。调用在原生 ToolNode 内派发，本批对同一主调用的文件工具串行执行，使读写和前后快照不互相穿插；不同会话保持并行。子 Agent 文件级并发和后台写进程协调继续由 I11/I12 承接。

### 参数及冲突检查

| 工具 | 参数 | 行为 |
|---|---|---|
| `write_file` | `path`、`content`、可空 `expected_digest`；版本 4 Build 可选 `encoding` | 默认将 content 编码为 UTF-8；版本 4 Build 可显式选择 base64 写入原始字节。expected_digest 省略或 null 表示目标必须不存在；覆盖现有文件必须传当前摘要。自动创建缺失父目录 |
| `edit_file` | `path`、`old_text`、`new_text`、`expected_digest`、`replace_all=false` | 对原始 UTF-8 内容作精确字符串替换；默认必须恰好匹配一次，零次或多次返回冲突；显式 replace_all 才替换所有匹配。保留未替换内容，包括 BOM 和换行 |
| `delete_file` | `path`、`expected_digest` | 删除一个普通文件，摘要必须匹配；可以删除具有已知摘要的二进制文件 |
| `delete_directory` | `path`、可选 `expected_digest` | 删除工作副本子目录；完整盘点内容，保存删除前快照，再由深到浅逐项删除。摘要如提供必须匹配完整盘点 |

`read_file` 返回整个原始文件的 `sha256:` 摘要，即使本次只读取部分行。变更准备及实际写入前重新检查内容、文件类型、父路径及工作副本身份，拒绝过期摘要、链接、junction、Git 管理目录及 Windows 路径别名。新内容和现有目标文件大小取工作副本 max_file_bytes 与 4 MiB 的较小值。

版本 36 为新接受的 Run 增加 `edit_file.edits`：同一路径可提交最多 64 个 `{old_text, new_text, replace_all?}`，共享一个 `expected_digest`。所有替换按数组顺序在内存中检查并应用，后项看到前项的结果；全部通过后才登记一次 Operation、保存一对前后快照并写入一次文件。任意匹配冲突或中间内容超出 UTF-8 字节上限均拒绝整个批次，不写入前面的成功替换。组合编辑文本限制为 8 MiB 字符，最终内容仍受既有单文件字节上限约束。

原来的单项 `old_text/new_text` 形式继续支持，但不可与 `edits` 混用；版本 35 及更早的冻结 Run 仍暴露原单项 schema。写入成功收据中的 `digest` 就是后续修改应使用的当前摘要，无需只为取得摘要再读一次文件。无摘要的 `write_file` 始终仅新建；目标已存在和过期摘要分别返回明确原因，均保留防止覆盖其他修改的检查。工作区内和外部文件的批量编辑使用同一匹配规则，外部结果核对也重新验证完整批次。

I10d 已补充严格 Base64 编码写入；I10j 的版本 29 支持递归子目录删除。禁止删除工作副本根、Git 管理数据以及包含链接、junction 或特殊文件的目录。隐藏和忽略文件也必须完整盘点并进入删除前快照；单文件大小、条目数、整个快照容量与工具超时沿用既有上限，超限失败，不静默遗漏。

删除前读取子树全部适用 AGENTS.md；新规则必须进入模型输入后才能重新提出并执行删除，历史规则以来源产物保留。

目录工具返回 before_tree_digest、deleted_entries 及既有前后快照/清单 Artifact ID。目录不是单文件，before_file_artifact_id 和 after_file_artifact_id 为 null。盘点摘要由排序后的路径、类型及文件内容摘要组成；审批、快照后与派发前重新校验。部分删除失败进入 unknown/recovery_required，不自动回滚；确认成功后的重放只读原收据，不删除后来重新创建的目录。

D47 不变：workspace_full 范围内的文件修改和递归子目录删除直接执行，不增加按数量、后缀或配置文件类别的高危确认；服务硬上限、Plan 范围和原目录审核仍分别生效。自动权限不足时，目录删除使用原生逐次审批，不提供记住授权；批准后恢复仍核对完整目录。

### 持久顺序

1. 解析工具的可信运行/调用身份，验证冻结权限和当前权限；准备不可变目标内容及父目录变更，校验摘要。
2. 采集受控写前快照，登记稳定 Operation 与快照/Artifact 保留引用。Operation 领取前再次检查权限、运行代次/引导、当前目标状态。
3. 领取 Operation 后复用审核应用的受控文件执行器：独占创建新文件、临时文件/fsync/替换现有文件、显式父目录创建或文件 unlink。一次工具调用可能有多个父目录步骤，不宣称整个调用是单个 OS 原子操作。
4. 采集写后快照并核对目标状态；保存快照和 Artifact 后记录成功收据，再返回持久工具结果。

快照复用现有内容寻址存储、完整性校验和稳定采集重试/限额。它是工作副本的**受控目录快照**，不承诺包含用户排除的所有文件。已执行或结果未知的文件工具目标路径会明确纳入后续快照和提案采集，即使路径匹配 `.env`、缓存或项目排除规则，避免 Agent 自己生成的内容在审核中消失；Git 管理目录仍不纳入。刷新原目录审核基线时也显式检查这些目标。其他被排除路径保持既有采集规则。

工具返回 `operation_id`、目标新摘要（删除为 null）、写前/写后 snapshot ID、两份 manifest Artifact ID，以及存在时的前后目标文件 Artifact ID。可使用既有 Artifact 元数据/下载接口读回；成功后的目标文件（删除时为之前的文件）关联工具结果，出现在该 Run 的产物列表。完整目录快照仍由 Operation 保留引用保护，文件工具不会推进原目录审核基线。

### 失败、取消和重复派发

没有开始副作用的输入错误、权限拒绝和预检冲突不会修改文件；已经登记的 Operation 可以保持 not_started。领取之后发生异常、取消或写后快照失败时保守记录 unknown，并将当前 Run 保持为 recovery_required；后续模型与文件修改停止。领取已持久化但返回值丢失的取消窗口也纳入该处理。等待工作线程退出后才完成收束，不在后台遗留写线程。

已经成功并持久化的工具重放复用原收据，不能把文件恢复成收据里的旧内容；参数或执行身份改变则拒绝复用。其他在途/未知文件效果阻止同一副本继续写入。通过既有 Operation 证据核对接口确认事实；原生 Run checkpoint 恢复已在 I25 接入；不自动重试未知写入，也不做自动回滚。用户取消恢复中的 Run 后，新运行仍不能跳过该副本未核对的文件效果。

SSE 继续使用 `tool.execution`、`message.completed` 和 Attempt 事件。写操作进入执行后有真实 operation_id，未知状态为 unknown；读取或登记 Operation 前就被拒绝的调用可为 null。工具调用状态与副作用状态分别读取，取消时可能已有已知成功的文件效果，不能从 cancelled 推导出文件未改变。

### 尚未完成

版本 31 已接入[外部普通文件修改](features/external-files.md)，不混入工作副本快照。消息恢复锚点/分叉、Git/网络工具和执行恢复已在后续模块实现，具体见连续实施计划。删除工作副本根不属于允许的 Agent 操作，工作副本生命周期由资源服务管理。当前测试使用临时项目和模拟模型协议；本机文件系统检查不代替 OS 沙箱或不合作外部编辑器下的原子隔离，也不表示 macOS/Linux/容器已实机验收。



<a id="encoded-files"></a>

## 文件工具的文本与二进制传输

Source: `CoreService/docs/implementation/encoded-files.md`.


[返回索引](../../legacy-documentation-home.md) · [文件工具](workspace-tool-evolution.md) · [写入、快照与核对](workspace-tool-evolution.md) · [任务清单](implementation.md)

### I10d：已交付范围

I10d 从 `file_tool_version=4` 开始提供编码读写；I10e 的新运行使用版本 5 并增加 Git 读取。Build 的 `write_file` 增加显式编码；Build/Plan 的 `read_file` 增加按字节分页。版本 1–3 保留各自原有工具和输入结构，升级不会让旧运行自动接受编码参数。Plan 的 `write_file` 继续使用原来的文本结构和 `.plan/` 路径例外；`edit_file` 仍只做 UTF-8 精确字符串替换。

继续使用 LangChain 原生 `StructuredTool.args_schema`、Pydantic 校验和 ToolNode 派发。通过 docs-langchain/reference-langchain 核对了[工具输入模型](https://docs.langchain.com/oss/python/langchain/tools#advanced-schema-definition)及 [StructuredTool 参数结构](https://reference.langchain.com/python/langchain-core/tools/structured/StructuredTool/args_schema)。没有引入新的框架或自行实现 Agent 循环。

### 读取

`read_file.encoding` 默认 `utf-8`，保留原来的文本结果结构和 BOM/换行处理。`start_line`、`max_lines` 省略或 null 时分别使用 1、200；仍最多 2000 行和 64 KiB 文本。

选择 `encoding=base64` 时读取原始字节：

```json
{"path":"image.bin","encoding":"base64","offset":0,"max_bytes":32768}
```

| 参数/结果 | 语义 |
|---|---|
| `offset` | 从 0 开始的字节偏移，省略或 null 使用 0 |
| `max_bytes` | 本页原始字节上限，省略或 null 使用 32768；允许 1–32768 |
| `expected_digest` | 可选的整个文件摘要；后续分页传入上页摘要，文件改变时返回冲突，避免拼接不同版本 |
| `content` | 本页字节的标准 Base64，保留 NUL、任意非 UTF-8 字节、BOM 和换行 |
| `digest` / `byte_length` | 整个原始文件的摘要和长度，不是当前页的摘要和长度 |
| `next_offset` | 下一页字节偏移；到达文件尾为 null |

字节模式不能传非 null 的 `start_line`/`max_lines`；文本模式不能传非 null 的 `offset`/`max_bytes`/`expected_digest`。明确拒绝混合分页，不静默忽略参数。偏移恰好等于文件长度时返回空页；超过文件长度则报错。空文件正常返回空内容和 null 下一页。

每一页都通过原有安全读取器检查整个文件及其身份，文件总大小仍不得超过工作副本 `max_file_bytes` 与 4 MiB 的较小值；不能用小分页绕过整个文件的读取上限。默认一页编码后约 44 KiB，受既有输出限制约束。Base64 读取是字节传输，不表示执行了图片理解或文档格式解析。

### 写入、覆盖与删除

`write_file.encoding` 默认 `utf-8`，`content` 为文本；选择 `base64` 时，`content` 必须为带正确填充的标准 Base64，不接受 URL-safe 字母表、空白、data URL、错误填充或非零填充位。空字符串表示空文件。

```json
{"path":"image.bin","encoding":"base64","content":"AP8B","expected_digest":null}
```

此例创建三个原始字节 `00 FF 01`。`expected_digest` 省略或 null 要求目标不存在；覆盖必须使用当前整个文件摘要。可先通过字节读取获得摘要，再覆盖或使用既有 `delete_file` 删除。错误编码、过期摘要及超限内容在文件副作用开始前拒绝。

新内容的**解码后字节数**不得超过工作副本文件上限与 4 MiB 的较小值；同时限制 Base64 输入字符数，避免先分配任意大的解码结果。现有目标也遵守相同文件上限。编码参数不允许绕过权限、文件类型、链接/junction、Git 管理目录或副本路径检查。

二进制写入复用 I10b 的父目录创建、摘要预检、Operation、受控写前/写后快照、产物下载及未知结果核对。生成内容以原始字节进入 Artifact 和 ChangeSet，不把 Base64 字符串当作文件内容，也不为二进制制造文本 diff。D47 的 workspace_full 文件免高危确认规则保持适用；原目录仍须经过显式审核应用，不能因编码参数直接写入。

### 交付限制

本次没有新增 REST 路由或改变 OpenAPI 资源结构。客户端仍通过现有消息、工具事件、Artifact 和 ChangeSet 接口读取记录。未提供分块写入/追加、超大文件编辑、递归目录删除或完整 Run checkpoint 恢复；I10 整项继续保留未完成。验证使用本机临时项目、原生 Agent 和模拟模型协议，不表示其他宿主平台、容器或真实 Provider 已验收。



<a id="content-search"></a>

## 内容搜索工具

Source: `CoreService/docs/implementation/content-search.md`.


[返回索引](../../legacy-documentation-home.md) · [文件工具](workspace-tool-evolution.md) · [任务清单](implementation.md)

### I10c：已交付范围

`search_content` 已接入主 Agent 的原生工具链，支持 Build 和 Plan。它沿用工作副本、权限冻结/实时禁用、安全边界、Attempt、工具消息和上下文来源记录；读取不创建副作用 Operation。`file_tool_version` 从 3 开始提供内容搜索（I10e 的新运行使用 5），旧版本 1/2 的运行不会自动获得内容搜索能力，版本 2 的写工具保持可用。

```json
{"pattern":"function_name","path":".","regex":false,"case_sensitive":true,"limit":200}
```

pattern 为非空单行字符串，最多 4096 字符；禁止换行和 NUL。path 为副本相对文件或目录路径，默认根目录 `.`。默认按区分大小写的固定文本搜索；regex=true 使用 ripgrep 的默认正则引擎，不开放 PCRE2、跨行模式或任意命令参数。limit 默认 200、最大 1000，按匹配行计数。

返回 matches、truncated、backend、binary_source、diagnostics 及限额/排除统计。每个匹配包含相对 path、从 1 开始的 line_number、最多 512 字符的行首 text，以及 line_truncated。预览可能未覆盖长行后部的匹配，可按行号调用 read_file。结果按路径和行号排列；达到匹配数或 64 KiB 结果预算后明确标记 truncated，不声称返回全部结果。

### 文件选择与执行

复用现有 pathspec 目录扫描，遵循副本根及嵌套 `.gitignore`，随后按 path 限定范围。Git 管理目录、链接/junction 和非普通文件不进入执行列表；不继承原目录或用户全局 Git 忽略规则，也不使用 `.ignore`、`.rgignore`。单个候选大小沿用读取工具上限（工作副本 max_file_bytes 与 4 MiB 的较小值），超大文件计入 skipped_large_files；所选候选总大小超过 128 MiB 时要求缩小范围，扫描条目数沿用工作副本 max_files。

ripgrep 只接收服务筛选过的文件名，分批控制 Windows 命令行长度。禁用配置文件、忽略文件自动加载、链接跟随和递归遍历，不经过 Shell；表达式和文件名分别作为参数传递。解析原生 JSON Lines，返回前重新核对匹配文件的身份、UTF-8 内容及对应行，文件变化或后端返回不符时明确失败。UTF-8 BOM 与 CRLF 正常处理；非 UTF-8/NUL 内容不作为文本返回。skipped_non_text_matches 只统计后端读回过程中识别到的非文本文件，不是目录中全部二进制文件的数量。

进程输出写入受管理的临时文件，增量读取；未完成 JSON 记录超过 1 MiB、原始输出超过 16 MiB 或错误输出超过 64 KiB 时中止。达到结果上限时提前停止，超时/取消时终止并等待进程退出，再清理临时文件。所有阶段共用本次工具的截止时间。正常取消已接入现有工作线程收束；硬崩溃后的统一进程治理仍由 I11/I25 承接。

框架复用 [LangChain awrap_tool_call](https://reference.langchain.com/python/langchain/agents/middleware/types/AgentMiddleware/awrap_tool_call)，ripgrep 参数及 JSON 格式依据[官方指南](https://github.com/BurntSushi/ripgrep/blob/master/GUIDE.md)和当前安装版本的 `--help` 验证。该工具不提供写文件或命令预处理功能。

### I27a：依赖解析与后续打包

查找顺序为包内 vendor → PATH → 固定文本回退。PATH 只检查显式的绝对目录；Windows 只选择 rg.exe，不通过 PATHEXT 查找脚本，也不隐式搜索当前工作目录。包内位置为 `zeekagent/vendor/ripgrep/<platform>/`，平台目录使用 win32-x86_64、darwin-x86_64、darwin-arm64、linux-x86_64 等键；可执行文件为 rg.exe 或 rg，旁边的 manifest.json 必须提供 version 和 sha256。目前约定打包版本 15.2.0，并核对真实文件 SHA-256；已存在但损坏的包内资产报错，不静默改用其他程序。wheel 的资源包含规则已配置。

本批**没有附带 ripgrep 二进制文件**。当前 Windows 测试实际使用 PATH 中的 ripgrep 15.2.0；各平台二进制、真实摘要清单、许可证/来源材料及跨平台安装验收仍在 I27 未完成项中。

无 ripgrep 时，默认固定文本搜索可用，并返回 literal_fallback 和可见诊断。回退不支持正则或忽略大小写；请求这些能力时明确报依赖缺失，不用另一套正则引擎假装行为相同。存在 ripgrep 但执行失败时保留错误，不切换回退来隐藏失败。

搜索不是整个目录的原子快照。本机非合作进程可能在扫描期间编辑文件；服务验证实际返回的匹配内容，但不承诺未匹配文件在整个搜索期间保持不变。隔离模式继续不回退为本机工具执行。



<a id="permissions"></a>

## 权限判定核心

Source: `CoreService/docs/implementation/permissions.md`.


> rc.74 当前行为以[会话权限与运行体验](workspace-tool-evolution.md)为准。旧权限冻结/工作区联动说明仅供历史兼容参考。

[返回索引](../../legacy-documentation-home.md) · [审批与 Grant](features/approvals.md) · [任务清单](implementation.md)

### 已交付：I08c

`PermissionPolicy` 接受可信工具适配器提供的动作类别、具体目标、风险和授权事实，返回 allow/deny/ask、原因、规范化路径以及是否允许复用批准。不提供接收这些事实的公共 HTTP 接口，模型工具参数不能自行声明 read_only、high_risk 或 target_authorized。

默认自动授权级别为 workspace_full，可显式传入 workspace_readonly/full。强制限制独立传入，服务、Agent、父调用、工作流节点的工具白名单与文件范围逐层取交集；任何一层拒绝即 deny，不因 full 自动级别或后续普通批准改变。

已落实 D47：workspace_full/full 下，实际工作区范围内所有文件操作免高危确认，包括源码、二进制、敏感文件、权限配置内容、批量/递归删除及工作区根目录目标。没有文件数量阈值或扩展名例外。配置激活、外部目标、Git 写操作分别检查，不能从“修改配置文件免确认”推导出自动提权或自动 commit/push。

Plan 限制允许只读动作及 write_file 写入 `.plan/` 内文件；不允许删除计划文件、用 edit_file 扩展例外或调用 MCP。工具级计划目录例外仅豁免显式允许该例外的一层只读限制，不覆盖服务或其他父级硬限制。模型切换不会由此自动变成 Build。

路径以实际工作区解析，相对路径、父目录穿越、多个源/目标共同检查。读取/写入跟随符号链接；删除最终链接时检查链接目录项，祖先链接仍解析。不存在工作区却使用相对路径、空文件目标或解析失败均拒绝。工作区外高危文件/系统动作继续逐次审批；普通越界动作可请求精确 Grant。

网络/MCP 的目标与用途仍需已确认的独立授权，full 文件权限不自动激活目标；预先授权目标不覆盖高危动作和硬工具禁用。Git 写操作需要用户明确指令。

### 当前执行入口与验收边界

用户/项目配置、冻结与实时限制交集已经接入文件读写工具，详见[文件工具](workspace-tool-evolution.md)。自定义 Agent、父调用/工作流节点限制和审批恢复也已分别接入，见[子 Agent](features/subagents.md)、[工作流](workflow-evolution.md)及[审批](features/approvals.md)。判定器不接收模型声明作为可信事实，不代替风险分类器和沙箱。返回的路径只是本次解析结果，不能消除其他本机进程修改路径造成的检查/执行竞态。

执行入口从工作副本/工具注册表产生事实，将 ask 接入持久审批，并在派发前读取当前 Grant 或具体 Operation 批准、复核硬限制。目录隔离、容器及后台进程已有实现和本地验证；真实 Docker、多平台路径和复杂撤销组合仍须验收。I08 整项继续保留未完成，不能把分阶段实现记录等同于全部安全边界终验。

### 验证

定向覆盖三档自动级别、强制限制交集、Plan 特例、范围内高危文件操作免确认、父目录穿越/多目标、授权目标与风险独立、配置激活及 Git 显式意图。真实符号链接两项用例在当前 Windows 环境因缺少创建权限跳过，保留给具备权限的宿主及后续跨平台验收，不宣称已实测通过。



<a id="session-permissions"></a>

## 会话权限与运行体验（rc.74）

Source: `CoreService/docs/implementation/session-permissions.md`.


[返回索引](../../legacy-documentation-home.md) · [直接工作区](workspace-tool-evolution.md)

2026-09-20 根据用户要求，将交互会话权限改为会话自身的状态。本文覆盖旧文档中“工作区权限控制会话”和“提高权限必须新建 Run”的说明；Agent 角色、Plan 模式、工具声明、委派文件范围和操作结果核对规则继续适用。

### 使用方式

在客户端当前会话输入框的“会话权限”菜单选择权限。`POST /api/v1/sessions` 接受 `permission_level`，省略时为 `workspace_full`。`GET /api/v1/sessions/{id}` 返回当前选择；`PATCH` 同一路径通过 `If-Match` 更新，允许运行中修改，不增加 generation，也不创建新 Run。

| 值 | 行为 |
|---|---|
| `workspace_readonly` | 读取工作区文件，禁止文件修改、命令执行、写入型工具；不会自动写入计划文件 |
| `workspace_full` | 在注册工作区中直接修改文件、执行受边界限制的命令；v36 原生执行使用操作系统隔离，必要的工作区外访问按具体命令申请一次授权。隔离容器仍使用自身边界和网络审批 |
| `full` | 允许本会话的本机文件访问和原生命令；内置 Build、Tester、DevOps 不再另外要求创建权限覆盖 Agent |

权限修改成功后，对主 Agent、子 Agent 和工作流的后续工具派发立即生效。下一次模型请求会刷新工具列表和权限说明。已经完成的效果不会回滚，已经运行的进程不会因为降低权限而自动停止；需要停止时使用取消运行或停止进程。已创建的独立审批仍需要被明确处理。

选择完整权限不改变 Plan 的只读/`.plan` 规则，也不为研究型只读 Agent 增加 Shell。委派 Shell 仍需要 `writable_paths=["."]`。Git 写入、网络目标、未知效果恢复等专用规则不由这个菜单替代。

v36 命令隔离、提权审批和平台支持见 [Build 效率与执行边界](build-efficiency.md)。旧运行保留冻结版本：v35 及更早的原生命令仍要求 `full`。新版不把工作目录限制当作文件系统隔离；隔离能力不可用时返回明确原因，必要时由 Agent 准备具体命令请求用户授权，不自动改为无限制执行。操作级审批不提升会话等级，也不能绕过 Agent、父调用或其他独立配置的硬上限。

### 数据与兼容

数据库迁移 `0035_session_permissions` 根据每个历史会话最后一次运行的用户/工作区权限等级，保存其较严格的自动/最大等级为独立选择。历史配置快照保持不变。之后修改工作区配置不会跟随改变这些会话。

`Session.permission_level=null` 仅为旧内部种子数据保留兼容；HTTP 创建总会确定一个权限值，PATCH 不接受 null。导入的会话使用独立只读权限，不从归档文件继承可执行授权。新分叉继承父会话当时的选择，之后独立更改。

`ToolPermissionSnapshot.session` 标识新的权限来源。运行开始时记录的会话选择供追溯；派发权限使用数据库里的当前会话值，而不是把旧选择作为不可提升的上限。`/permissions` 命令返回当前 `session_permission_level` 与 `authority`。旧 service/workspace 权限配置只用于兼容内部种子运行。

### 首条消息与验证决定

截图对应会话 `session_3fa2f086afc84a9a9ff2d3c77e54f9d4` 的持久化记录显示，从生成会话到提交约 0.30 秒；这不能单独解释用户观察到的全部等待时间。检查发现模型/SDK/HTTP 客户端的同步初始化会阻塞事件循环，现移至受管理线程，回归验证冷启动期间其他异步工作能继续。标题仍是独立后台任务。客户端在请求尚未确认时展示本地消息、提交状态、动画和经过时间，不冒充服务端已经接受。

验证被阻塞时，服务端问题 schema 通过 `x-zeek-decision=verification_incomplete` 标记用途，提供“结束运行并记录未完成的验证”选项。该选择保留结果并诚实总结未完成的检查，不把未运行的测试标为成功。重新验证时，先结束本次运行，补齐环境或调整权限，再发送验证请求。

子 Agent 通过公开 Invocation 的 `parent_id`/`kind` 与 Message 的 `invocation_id` 分流；客户端只消费公开 HTTP/SSE，服务端不依赖任何客户端组件或布局。



<a id="shell-permissions"></a>

## Shell 权限、工作副本与消息封存排查

Source: `CoreService/docs/implementation/shell-permissions.md`.


> rc.73 更新：新任务已改为[直接读写工作区](workspace-tool-evolution.md)。下文工作副本及审核应用流程保留为历史实现与恢复说明。

核对日期：2026-09-19。API仍为rc.72，无新增接口和数据库迁移。

### 当前现场

Run `run_48ded1a6d4a44598a19b69ead12db2b8` 使用 Build / trusted_local；用户和工作区 max_level 均为 full，automatic_level 为 workspace_full。builtin:build、builtin:tester 自身 permission 是 workspace_full。

两种Shell拒绝有不同原因：

- 首次委派 tester 的 writable_paths=[]，没有授予整份工作副本写入范围。任意命令可能产生缓存、测试产物或修改多个文件，不能把空范围或单文件范围当成整份副本授权。
- 后续委派使用 ["."]，但本机Shell仍被Agent自身（以及父Agent）的workspace_full上限挡住。修改自动授权等级不能覆盖硬上限。

这两种拒绝发生在创建进程之前，不代表Python、PowerShell或测试命令执行失败。报告中的测试没有实际运行，不能补记为通过。

### 在客户端修改的位置

1. 全局：**设置 → 权限**，查看automatic_level与max_level。单个项目：**设置 → 工作区 → 编辑工作区配置 → permissions**。
2. Agent：选中目标工作区，进入**Agents → builtin:build → 创建可编辑的覆盖配置**，保留名称build与extends=builtin，设置permission=full；tester等需要本机Shell的子Agent也须建立相应覆盖。自定义Agent可直接编辑。创建后的模式应选中对应的项目覆盖，不要继续显式指定builtin:build。
3. 修改后发起**新一轮Run**。旧Run保留接受时的权限上限，放宽当前配置不会自动放宽旧Run。

本例全局和工作区max_level已经足够，不需要先将所有automatic_level改为full。输入框中的Workspace只是工作区绑定提示，不是权限切换器。

权限含义：workspace_readonly允许只读；workspace_full允许工作副本内的文件操作；full可以允许本机范围的执行。trusted_local中的任意Shell不能仅凭cwd限制在工作区内，因此要求所有用户、项目、Agent与父Agent上限满足full，且命令仍走逐次审批。如果需要命令在隔离的工作区环境执行，应使用配置好的isolated后端；该后端允许workspace_full，但仍有容器、网络和委派范围要求。

本次没有自动修改真实用户或Agent权限，也没有将workspace_full悄悄解释为完整主机权限。

### 工作文件删除语义

当前目录是服务数据目录里的**持久托管工作副本**，不是每次退出就清除的系统Temp目录。计划、代码和测试产物先在此保存，通过“变更”审核并应用后才更新原始项目。

| 操作 | 托管数据行为 | 原始项目 |
|---|---|---|
| 正常退出/重启 | 已准备好的工作副本保留 | 不变 |
| 归档会话/工作区 | 保留数据 | 不变 |
| 删除单个会话 | 后台session_delete Job清理该会话托管副本、可回收历史和产物；失败可恢复清理 | 不删除 |
| 删除工作区 | 级联逻辑删除并隐藏会话，当前不会逐个启动物理清理Job | 不删除 |

仍被分叉等资源引用的消息/附件、独立记忆、升级备份和已下载导出不属于“全部删除”。细节见[生命周期说明](features/resource-lifecycle.md)。有活跃Run、进程或未知结果Operation时，删除可能被阻止，不能仅以资源在界面消失认定清理已完成。

### 本次修复

#### Shell可用性与实际权限一致

模型请求不再把已知被权限或委派范围禁止的run_shell作为可用工具提供；系统上下文和公开Context诊断中说明阻塞层、权限及修改方式。旧调用与实际执行仍在授权入口重新校验，未放宽任何安全边界。容器运行环境、解释器是否安装等事实仍需另行确认，不能从权限可用推断命令一定能运行。

#### The model message is already sealed

现场最后一个tester模型Attempt已成功，消息也已completed，随后其子图与根Run失败。复现测试确认两条缺陷路径：完整模型消息先封存时尚有缓冲增量未写入；并发的投影收尾与完整消息追加未使用同一锁。两者都可在封存后继续追加而触发409。

修复将事件消费、flush、收尾封存串行化；完整消息先排空缓冲，再按最终结果封存，并避免重复追加已流出的全文。持久层“封存后不得改写”的保护继续保留，不吞掉冲突或重开完成消息。

验证与提交记录见[实施记录](implementation.md)。
