---
status: expired
reviewed: 2026-10-13
---

# UltraBuild 质量与效率优化：实现、测量和边界

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本记录对应 2026-10-13 的优化批次。目标是在保留任务身份、文件归属、恢复和最终验收的前提下减少等待、上下文与重复验证。当前行为见[模式设计](../../design/architecture/build-modes.md)、[执行与协作](../../implementation/core-service/agent-execution.md)、[上下文](../../implementation/core-service/context-and-storage.md)和[工作区](../../implementation/core-service/workspace-and-tools.md)。

后续更正：本记录中的固定 65,536 Token 软目标已按用户要求移除，改为按实际配置的模型可用输入额度动态计算。原 85,000 → 49,048 实验只保留为当时的压缩投影证据，不能作为质量或耗时最优阈值依据。详见[后续实现与验证](model-window-compression-2026-10-13.md)。

后续状态：本记录中的沙箱失败属于当时批次。原始失败用例已经在后续[验证环境修复](validation-environment-2026-10-13.md)中通过；下文保留原始证据与归因更正，不再表示当前源码仍失败。

本轮没有以此前耗时 49 分钟的小游戏进行同模型、同环境的端到端重跑。下列数字只证明特定夹具中的资源消耗改善，不代表整体任务提速比例、模型账单或质量评分。

## 已实现范围

| 改动 | 效率与质量边界 |
|---|---|
| 共享容量预留后再建立 worker | 未获容量的任务留在持久队列，不创建只等待信号量的 worker；同步与异步仍共享容量。 |
| 依赖结构与等待顺序调度 | 优先较长路径、更多下游；同分用持久创建顺序，连续被超越三次优先。依赖仍须显式验收，防饥饿计数重启后重新累计。 |
| developer 结构化交付 | `DeveloperReport` 逐项对应合同条件，服务核对当前任务/代次/Invocation 的真实进程与回执；可验收不等于自动验收。 |
| 简短任务列表 | 默认状态/摘要，指定 ID 获取完整结果；不删除原始报告和历史。 |
| 必需检查门禁 | 检查默认 `required=true`；模型不能自行跳过，只有明确可选检查允许 `skipped`。缺失、失败、受阻或过期证据阻止开发目标完成。 |
| 跨执行段保留未满足义务 | 同一目标的空继续、无关检查通过或可选跳过不清除旧必需失败；结算不启动额外模型调用。新的同名有效通过可按新冻结合同解除。 |
| 无改动审查也需要证据 | 用户要求审查现有文件时，即使本轮未改文件，也不能在没有直接文件或进程证据时报告通过。 |
| 子任务回执复用 | 仅同一开发目标已验收子任务、当前执行 epoch、匹配基线/完整快照/捕获策略及真实成功结果可成为候选；验证者仍判断覆盖和外部环境。 |
| 验证比较与查询复用 | 相同不可变快照对只比较一次；无进程引用不查询进程表；同执行环境的历史运行范围查询复用。 |
| 65,536 Token 软工作目标 | UltraBuild 主/子输入提前摘要；保留当前约束、最新工具组与未处理协调消息。较大保护内容同时提高目标与触发阈值，保留余量避免每轮重复摘要；不扩大真实窗口。 |
| 协调消息来源与任务记忆 | 已处理协调事件可摘要，不被当作新用户请求；子任务按自身任务召回记忆。 |
| 子任务无进展保护 | 重复观察先提示换方法，再保存阻塞并请协调者指导；计数与工具组身份持久化，压缩不绕过保护，新指导可开始新观察周期。 |
| 有界格式修复 | 完整语义输入（含已有摘要与指导）及不可变事实保留，只限额工具日志；最多两次补救且不执行工具。首报无有效结构化状态锚点时不能补出成功。 |
| 私有读取减少重复 I/O | 完整内容仍核对，但不重写未变化文件；基线内容缓存有界，不信任时间戳代替摘要。 |
| 分离私有视图与工作区锁 | 固定“视图 → 工作区”顺序；授权/刷新后释放工作区锁，私有读取与无关写入可并行。 |
| 子任务事件契约 | 按 `invocation/task/message` 区分载荷，避免任务消息事件被错误要求具备 Invocation 专用字段。 |

开发任务完成仍须满足必要验收、活动效果收束和子任务验收。用户选择带限制结束，只结束回答；未验证目标保持暂停与原文件归属。安全切换保留必需清单、检查合同摘要和修复预算，不重复已完成效果。

## 确定性测量

| 同一夹具 | 优化前 | 优化后 | 保留的约束 |
|---|---:|---:|---|
| 900,000 输入窗口下，85,000 Token 估算输入的工作投影 | 85,000 Token | 49,048 Token，含最大摘要预算 | 41 个完整组中 19 组摘要、22 组保留；用户任务和最新组保留。 |
| 10 个大文件读取结果的格式修复证据投影 | 365,156 B | 9,043 B | 原始消息不变；任务、报告和不可变事实保留，工具禁用。 |
| 自有文件连续 20 次内容无变化刷新 | 20 次写入 / 280 B | 0 次写入 | 每次仍核对源内容；相同大小和恢复时间戳的修改仍能识别。 |
| 10 组状态与差异查询的已验证基线读取 | 20 次读取 / 280 B | 0 次读取 | 有界内存缓存；不改变基线和任务范围。 |
| 同一稳定快照上 8 个并行检查的快照比较调用 | 9 次 | 2 次 | 8 份报告全部保留；不同快照仍重新比较。 |

格式修复投影减少约 97.52%。字节、Token 估算、存储读取/写入次数和模型耗时不是同一指标。摘要本身需要模型调用，首次摘要仍可能增加延迟；不能把某一投影降幅直接当成任务耗时降幅。

该格式夹具没有已有运行摘要或协调指导；最终实现完整保留这些语义输入，因此不能承诺所有任务的总格式修复载荷都小于 9,043 B。额外边界验证覆盖约 70K 受保护任务、已有摘要与最新观察：不再仅因超过软目标就每轮重复摘要，历史继续增长并消耗余量后仍会压缩。

比较调用实验使用同一 `test_verification_graph.Backend` 夹具、8 个并行只读检查，对比本批修改前的 Git HEAD 图和修改后的图；两者均完成全部 8 项。没有留下临时基准脚本。

## 已执行回归与证据保存

以下是各子任务实际跑过的文件范围；不同批次有重叠，不能把通过数字直接相加。文件路径除特别注明外相对 `CoreService/`。这是定向验证记录，不能解读为完整项目测试或真实模型项目验收。

### 上下文、事件与交付

- `tests/runtime/test_context_partition.py`
- `tests/runtime/test_specialist_progress.py`
- `tests/runtime/test_report_format_context.py`
- `tests/runtime/test_build_progress.py`
- `tests/runtime/test_task_mailbox.py`
- `tests/runtime/test_verification_report_repair.py`
- `tests/api/test_context_history.py`
- `tests/runtime/test_context_model_switch.py`
- `tests/runtime/test_automatic_compression.py`
- `tests/runtime/test_summary_reuse.py`
- `tests/runtime/test_memory_protocols.py`
- `tests/api/test_subagent_event_contract.py`
- `tests/api/test_agent_task_controls.py`
- `tests/runtime/test_developer_delivery.py`

分阶段共 114 个不同案例通过：上下文/格式 60、事件 18、交付 36。交付测试先发现 Invocation 配对、缺失回执和返回结果不一致等 5 个真实失败，修复后仅复跑失败项与新增项。最后补测 JUnit 为 `.dev/shared/reports/ultrabuild-developer-delivery.xml`（15 passed、21 deselected）；其余结果只有本轮工具控制台输出。汇总说明为 `.dev/shared/reports/ultrabuild-context-validation.md`，它不是完整原始日志。

交叉审查后又修复了格式输入丢失已有摘要/指导、无结构化首报却被补成成功、压缩后重复保护计数失效等问题。五个受影响文件（specialist_progress、report_format_context、build_progress、verification_report_repair、task_mailbox）最终 39 项通过，JUnit 为 `.dev/shared/reports/ultrabuild-context-corrections-suite.xml`；包含与上述批次重叠的案例。状态升级的真实红回归保存在 `ultrabuild-report-status-red.xml`，新增回归转绿在 `ultrabuild-context-corrections-green.xml`，均位于同一目录。

### 调度、视图与并发边界

- `tests/runtime/test_agent_task_coordinator.py`
- `tests/runtime/test_task_read_view.py`
- `tests/runtime/test_agent_task_leases.py`
- `tests/runtime/test_async_task_recovery.py`
- `tests/runtime/test_async_task_budget.py`
- `tests/runtime/test_task_file_policy.py`
- `tests/runtime/test_private_read_parallelism.py`
- `tests/runtime/test_file_tools.py`
- `tests/runtime/test_scoped_commands.py`
- `tests/runtime/test_parallel_dispatch.py`
- `tests/runtime/test_task_handoff_resume.py`
- `tests/runtime/test_dynamic_delegation.py`

初始调度/视图组合 68 项通过；后续私有锁新增 4 项分批通过，既有读取/命令/策略/视图组合 49 项通过。租约通知与等大小/时间戳场景分别定向通过。最终动态委派、并行派发、恢复和交接组合 15 项通过；这些批次相互有重叠。上述均为控制台结果，没有生成对应 JUnit 文件。

软目标自适应余量的后续修复涉及 `test_context_partition.py` 与 `test_automatic_compression.py`，先 17 项通过，再补充真实窗口恰好装满的边界；合计 18 个不同案例通过。日志为 `.dev/core-service/reports/ultrabuild-summary-headroom.xml` 和 `ultrabuild-summary-boundaries.xml`，与上下文组原有文件有交集。

### 验证门禁、回执与交接

- `tests/runtime/test_verification_gate_policy.py`
- `tests/runtime/test_verification_child_receipts.py`
- `tests/runtime/test_verification_graph.py`
- `tests/runtime/test_verification_pipeline.py`
- `tests/runtime/test_verification_reuse.py`
- `tests/runtime/test_verification_handoff.py`
- `tests/runtime/test_development_run_completion.py`
- `tests/runtime/test_development_evidence.py`
- `tests/runtime/test_validation_reuse.py`
- `tests/runtime/test_validation_tools.py`
- `tests/runtime/test_validation_parallelism.py`

门禁先复现必需检查可跳过、缺失证据仍完成，以及未改文件的审查可空报通过；修复后相关用例通过。子任务回执组合 13 项通过，覆盖实际持久子任务生成身份、验收、旧 epoch、错误 Operation、配置/快照变更、跨任务拒绝与同目标续接。图与交接组合 15 项通过；私有锁交叉组合（并发验证 4 项和实际子任务 1 项）5 项通过。其余通过项在初始 46 项或后续定向批次中验证；不将重复运行累计成新增覆盖。

上述初始批次没有指定 `--junitxml` 或日志重定向，证据来自本轮工具控制台。汇总说明保存于 `.dev/shared/reports/ultrabuild-verification-validation.md`，明确记录命令范围和失败现场。

最终交叉审查复现了“前段必需验证未完成，后段只回答就错误完成目标并释放占用”的漏洞。新增 `development_verification.py` 在结算事务中按同任务/会话/准入执行顺序归并阶段；当前没有真实通过不解除历史义务，也不为信息性回复发模型请求。直接回归组合 26 项通过，再补充无报告、空报告、已有通过报告但阶段尚未完成三种中断边界，3 项通过（其中 1 项与前批重叠）。对应 JUnit 为 `.dev/core-service/reports/ultrabuild-optimization/development-obligations-green.xml` 和 `development-stage-boundaries.xml`；红阶段为 `development-obligations-red.xml`，其中旧合同变化用例的预期经设计确认调整，新冻结合同的真实同名通过可以解除义务。

### 主任务联合回归与静态检查

另执行 54 项跨模块回归，JUnit 为 `.dev/core-service/reports/ultrabuild-optimization/crossmodule.xml`，包括：

- `tests/compatibility/test_interrupt_recovery.py`
- `tests/compatibility/test_replay_contracts.py`
- `tests/compatibility/test_context_state_update.py`
- `tests/runtime/test_agent_task_leases.py`
- `tests/runtime/test_task_handoff_receipts.py`
- `tests/runtime/test_mode_handoff_decisions.py`
- `tests/runtime/test_async_scheduler_edges.py`
- `tests/runtime/test_async_coordination.py`
- `tests/runtime/test_development_routing.py`
- `tests/runtime/test_forks.py`
- `tests/runtime/test_replays.py`
- `tests/persistence/test_development_lifecycle.py`
- `tests/persistence/test_development_retention.py`

Core 契约文件 `tests/compatibility/test_openapi_bundle.py`、`tests/compatibility/test_api_inventory.py` 共 3 项通过，JUnit 为同目录 `contracts.xml`。公开契约更新到 rc82、327 个模型；生成与契约漂移检查通过。

Studio 执行 `tests/run-projection.test.ts`、`tests/state-api.test.ts` 共 25 项，以及 `tests/contracts.test.mjs`、`tests/contract-generation.test.mjs` 共 6 项，均通过。TypeScript、生产构建和契约漂移检查通过；构建保留原有大于 500 kB 分块提示。Core Ruff 检查通过，非 editable 环境的 mypy 检查 624 个源文件通过。

这些检查按直接改动与恢复/隔离依赖选择，没有重复执行整个项目全量套件；也没有真实 Provider 完整任务基准。上文 `.dev` 路径均为本机被 Git 忽略的验证产物，正式仓库保留本报告及测试代码，不提交临时数据库和运行日志。

### 未通过的真实原生环境检查及归因更正

`test_verification_pipeline.py::test_verifier_validation_uses_the_real_process_receipt` 未通过，业务验证命令尚未启动。2026-10-13 后续诊断直接读取 `zeek-verification-native/test_verifier_validation_uses_0/zeek.db` 的原始工具消息（UTC `06:07:19.010078`），发现上一轮把该失败统一归因为 `CreateProcessSecurityEnvironment / 0x80070002` 的描述不准确；该记录中的实际错误如下：

- 系统 `C:/Program Files/PowerShell/7/pwsh.exe` 版本为 7.6.6，启动时 `FileSystem` provider 的 `InitializeDefaultDrives` 失败。错误输出指出旧版本 PowerShell 启动需要读取盘根，而当前策略没有放行 `C:/`。
- 备用 PowerShell 位于 Codex 工具缓存，`hostfxr.dll` 存在，但加载返回 `0x80070005`（访问被拒绝）。核对当前策略生成结果：备用 `pwsh.exe` 文件获准读取，其依赖所在父目录未获准，说明运行时依赖目录授权不完整。
- 该数据库业务进程数量为 0。测试替身回调又假设工具成功并读取 `process_id`，进一步把底层错误表现为模型请求失败；这个外层错误不表示真实 Provider 故障。

后续最小对照使用现有 `WorkspaceExecutor` 和同一只读策略，在独立临时目录运行：MXC `--probe` 通过（base-container、拒绝路径和 UI 隔离能力均可用）；直接 Python 打印 `DIRECT_PYTHON_OK`，退出码 0、stderr 为空；系统 PowerShell 仍复现驱动器初始化失败。没有扩大磁盘访问，没有回退到不受管控宿主，也没有修改生产代码或将原失败测试改为跳过。这只证明直接 Python 的基本启动可用，不等于原始完整验证用例已修复。

保留现场：`C:/Users/84579/AppData/Local/Temp/zeek-verification-native/test_verifier_validation_uses_0/zeek.db`。此前普通执行记录位于 `zeek-verification-green` 下同名目录，但后续只读检查遭遇目录访问拒绝，未更改其权限，无法核实该份记录的具体错误；不能将它与上述已读取记录混为同一原因。测试数据不属于仓库内容。

修复方向是完善受限策略下的 Shell 与运行时依赖适配；可直接表达的 Python/Node 验证使用 `program` + `argv`，不能把任意 PowerShell 脚本自动改成其他语言，也不能为启动旧 Shell 而默认开放整盘读取。此次仅诊断和更正文档，修复尚未实施。

### 改动前后对照：确认不是本轮引入

2026-10-13 后续在同一台机器、相同 Python 解释器/依赖与权限环境下，分别执行同一个 `test_verifier_validation_uses_the_real_process_receipt`。旧版源码通过 `git archive` 导出到隔离临时目录；没有切换分支、改动当前工作树或替换虚拟环境。测试进程显式加载对应版本的源包和测试目录。

| 版本 | 同一用例结果 | 业务进程数量 | 原始工具错误 |
|---|---|---:|---|
| 优化前 `27ab2ae` | 失败 | 0 | PowerShell 7.6.6 驱动器初始化失败；备用运行时 `hostfxr.dll` 加载被拒绝 |
| 优化后 `86262b2`（代码来自 `8536abf`） | 失败 | 0 | 与旧版错误文本逐字一致 |

`workspace_process.py`、`shell_runtime.py`、`native_process.py` 和打包的 MXC 二进制在本轮优化中没有变更。更早提交 `035b26b` 的并行命令文档已经记录了本机 PowerShell 驱动器初始化限制，并说明前一轮实现的是提前探测和 `program + argv` 直接调用路径，不是 PowerShell 本身完全恢复。因此，至少这一失败在本轮代码变更前就存在，不能归为本轮 UltraBuild 优化引入。

原失败测试通过 `command` 字符串让 PowerShell 启动 Python，仍会触发启动限制；直接 Python 成功只能证明另一条执行路径。更早文档还记录了映射盘及不同 PowerShell 版本的实测限制，不能仅凭 MXC 的版本提示保证升级 PowerShell 即可解决。

两个版本各运行这一项测试一次；日志、JUnit 和原始错误摘要保留在 `.dev/core-service/reports/sandbox-regression-attribution/`。临时旧源码和测试数据库已清理，没有修改用户工作区、权限或生产代码，未运行全量套件。

## 最终打包与静态检查

Ruff 全部源码/测试检查通过，54 个修改 Python 文件的格式检查通过，mypy 对 624 个源码文件检查通过。客户端契约生成/漂移检查和 TypeScript/Vite 构建通过；保留既有大于 500 kB 的产物分块提示。

内置服务已重新装配，4 项 Sidecar 检查通过；34 个修改服务模块与包内对应源码逐字节一致。sourceHash 为 `46f8bf69093740766667459535228b8397b555a0444133c056a2539cd594b24b`。仅刷新构建资源，未重打主程序安装包，没有启动或重置用户真实数据目录。开发虚拟环境已恢复可编辑安装，后续测试继续读取当前源码。

本批采用受影响模块及跨模块定向回归，没有运行整个项目全量套件；1 项真实沙箱环境失败仍明确保留。分批测试和模拟模型结果不能替代此前 49 分钟小游戏的同条件真实模型对照。

## 仍未实现与原因

| 能力 | 当前边界与原因 |
|---|---|
| 自动组件交付验证 DAG | 自动验证仍在普通开发任务验收后；需要独立定义“待验证交付”与“可供下游依赖”状态、持久调度及恢复，避免提前批准不合格组件。可显式委派稳定输入的独立验证。 |
| 任意命令的精细依赖闭包 | 当前不能可靠证明运行时导入、环境、忽略文件和外部服务的完整依赖；进程报告仍对整棵快照变化保守失效，不信任模型自报路径来免测。 |
| 全快照写时复制 | 当前仍完整物化快照，只优化重复刷新和有界基线读取；跨平台安全 COW、链接语义、不可变对象生命周期和清理尚未实现。 |
| Provider RPM/TPM 感知并发 | 继续使用现有子 Agent 与全服务请求容量；没有跨 Provider 的速率/Token 预算预测或自动扩缩，不能凭接口存在宣称实际限流已优化。 |
| 自动按任务选择不同模型 | 本轮保留既有绑定和回退规则；性能/成本/质量数据不足，不引入未经基准验证的角色降级策略。 |
| 真实项目提速结论 | 尚未完成相同任务、模型、推理设置、工作区和验收标准的端到端对照；需同时记录需求满足、缺陷、遗漏验证、耗时和资源，而不是只比较 Token。 |

没有因此恢复强制 Plan 阶段、增加冗余审查轮数，或取消最终整合验证。后续真实基准应拆分模型往返、排队、验收等待、上下文、快照准备和重复命令耗时，再决定下一步调度与环境优化。
