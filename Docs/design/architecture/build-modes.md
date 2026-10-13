---
status: current
reviewed: 2026-10-13
---

# Build 与 UltraBuild 当前设计

> 状态：当前已确认设计，与 2026-10-13 源码核对。历史讨论、旧版本默认值和旧软件格式不作为当前执行依据。Build 的内部代号仍为 `deepbuild`；参考 Deep Agents 的设计不表示引入 `deepagents` SDK。

本页规定当前两种开发模式的职责、任务身份、文件归属、协作与安全切换。API 参数以当前 OpenAPI 为准，操作实例见模式 API、异步任务 API、并行命令说明。历史 v39/v40/v41 的实施和当时验证结果另见模式演进记录。

## 1. 模式定位与选择

| 项目 | Build | UltraBuild |
|---|---|---|
| 内部代号 | `deepbuild` | `ultrabuild` |
| 主要写入者 | 主 Agent | 主 Agent 和按明确合约派发的通用 `developer` |
| 子 Agent | 按需只读调查、测试、审查 | 按需并行开发，以及只读调查、架构、测试、审查 |
| 适用任务 | 单文件、强耦合修复、需要持续综合判断的实现 | 有真实独立工作、接口明确、文件互斥、协调成本可回收的实现 |
| 任务规划 | 由主 Agent 在普通模型循环中按需组织步骤 | 由主 Agent 在普通模型循环中按需划分任务 |

独立 Plan 模式、规划专用子图及 planner 角色均不提供。用户可以在任何模式中先要求讨论或设计，主 Agent 仍必须遵守用户指定的范围；强制禁止写入使用会话只读权限。

Build 不是严格只有一个 Agent：它保留 `researcher`、`tester`、`code-reviewer` 辅助，但当前模式下不启动可写 developer。UltraBuild 使用一个通用 developer 角色的多个实例，不靠增加前端/后端等角色名称决定分工。子任务不递归委派，权限始终受到父级和服务端约束。

没有显式配置时默认 Build；设置页可修改新会话默认模式，项目配置优先于用户设置。既有会话继续使用自己的选择。会话只保留一个模式入口：不切换则后续任务继续当前模式；成功切换后后续任务使用目标模式，不再单独选择“下一个任务模式”。修改新会话默认值不改写已接受运行的冻结配置。

源码依据：`CoreService/src/builtin/agents.py`、`builtin/build_mode_prompts.py`、`domain/settings.py`；界面入口为 `StudioClient/src/features/settings/DefaultAgentMode.tsx`、`features/conversation/ComposerModeControl.tsx`。

## 2. 任务、运行和文件归属

会话容纳交流和多个目标；`development_id` 表示一个独立开发任务；Run 表示接受配置后冻结的执行段；`task_id` 表示固定合约的子任务负责人。重试、新消息、恢复、新 Invocation、运行代次及模式切换都不能借此制造新的文件负责人。

任务关系默认自动判断。未完成任务的补充、修复、引导、审批和恢复继续原任务；明确独立目标建立新任务；完成后的请求只有关系判断不可靠且影响范围或归属时才请用户选择。模型建议不授予文件权限，准入由服务端校验。

文件保护分两层：

- **任务内历史归属**：同一开发任务的每个文件只能由原 developer 持续负责，后续修复仍交回同一 `task_id`；不同子 Agent 不可先后接力改同一文件。无法可靠恢复或明确接管时，由主 Agent 永久接管，不能再分给另一名 developer。
- **跨任务活动占用**：不同任务/会话操作同一实际工作区时，还要检查当前写入占用、执行许可及路径身份。任务已完成并收束后可释放活动占用，历史归属保留；独立新任务可重新分工。

范围是精确相对文件列表，不是整个目录、通配符或 `.`。路径大小写、链接和工具替换不能绕过规则。应用不能禁止外部编辑器，因此真正写入前仍核对当前摘要。恢复旧任务须在当前工作区上刷新基线，不能用旧快照覆盖之后任务的成果。

源码依据：`CoreService/src/domain/developments.py`、`domain/agent_tasks.py`、`application/development_routing.py`、`persistence/file_ownership.py`、`persistence/development_files.py`、`runtime/task_file_policy.py`。

## 3. 主 Agent 如何拆分与整合

主 Agent 完成必要定位后，判断是否有至少两项实质独立工作、稳定接口及可分离文件。符合条件时同时派发就绪任务；微小改动、单文件或强耦合流程继续直接实施。没有数值化复杂度阈值，不以子 Agent 数量作为目标，不因为最后要整合就给独立兄弟任务加依赖。

每个合约包含任务目标、验收条件、非目标、输入来源、依赖和精确文件范围。主 Agent 通常负责共享接口、包清单与整合文件。依赖只在上游成果明确验收后释放；某项完成或阻塞时即可处理，其他独立任务继续。完成子任务并不表示全局完成。

developer 使用 `DeveloperReport` 交付：按服务分配的 `criterion-1` 等稳定位置标识逐项报告验收、证据、失败项和风险。`ready` 要求所有分配的条件都声明通过且有证据描述；服务继续核对引用进程属于该任务、Invocation、Run 代次和执行 epoch，并核对真实结果。结构合法或进程退出码为 0 都不自动授予 `accepted`；主 Agent 仍须判断覆盖和整合。报告不改变文件合同，真实改动以 Operation 与归属记录为准。

子 Agent 输入只包含必要任务事实、稳定输入和已验收依赖，不复制整个父会话或兄弟任务的工具历史。共有接口由主 Agent 协调；子 Agent 不直接互相指挥。上下文消息不会隐式扩大文件范围、权限或合约。

源码依据：`CoreService/src/builtin/build_mode_prompts.py`、`runtime/agent_task_coordinator.py`、`runtime/task_dependencies.py`、`runtime/task_read_view.py`。

## 4. 同步、异步与容量

UltraBuild 开发合约使用 `start_agent_task` 返回持久句柄，由服务调度器继续执行。只读专家可通过 `delegate_task` 选择同步或异步：立即需要结果、后续工作强依赖时同步；调查、独立实现或稳定版本验证能与其他实质工作重叠时异步。二者共享可靠执行基础，改变等待策略不能新建同一工作副本任务。

主 Agent 无独立工作时进入内部等待，保存检查点并释放主执行槽；子任务完成、阻塞、失败或相关输入变化后自动唤醒。内部等待保持运行状态，与用户暂停、等待回答和等待审批分别处理，不让用户反复发送“继续”。

| 配置 | 当前默认 | 作用域 |
|---|---:|---|
| `limits.subagents_per_run` | 5 | 同一运行的子 Agent 容量；developer 与只读专家共用，主 Agent 另计 |
| `limits.concurrent_model_requests` | 10 | 整个服务的同时模型请求容量；所有会话的主/子模型共同使用 |

这里只有一个子 Agent 并发设置；全服务模型容量不是第二个子 Agent 上限。实际执行还受就绪依赖、运行时间、权限和后端支持限制；提高某一配置不意味着所有任务必须满额运行。配置在任务接受时冻结，模式切换不凭空增加预算。

调度器先预留共享容量再建立 worker；未获名额的工作留在持久队列，不创建只等待信号量的 worker。就绪任务优先考虑依赖最长路径和可解锁的下游数量，同分按首次持久事件顺序；连续被其他任务超越三次的就绪任务优先，避免长期排队。优先级不越过显式依赖验收。这里用依赖结构估计关键性，没有预测任务分钟数；防饥饿计数在协调器重启后重新累计。

事件和定向消息持久化、幂等并带版本/代次校验，在安全模型边界投递。主 Agent 只接收有界事件摘要，完整结果按需取回；子任务读取必要依赖摘要而不是无限共享上下文。worker 使用心跳、租约和递增许可，过期 worker 不能继续派发或提交状态。

任务工具默认列出简短状态，明确指定 `task_ids` 时才取完整交付。UltraBuild 主、子模型使用 65,536 Token 的软工作上下文目标，按配置比例提前摘要；当前用户约束、最新工具组和未处理协调消息受到保护，必要时可扩展至模型真实窗口。子任务按自己的任务检索记忆；重复无进展时先改变方法，再持久报告协调者。详见[上下文说明](../../implementation/core-service/context-and-storage.md)。

源码依据：`CoreService/src/domain/models.py`、`runtime/delegation.py`、`runtime/driver.py`、`runtime/agent_task_tools.py`、`runtime/agent_task_scheduler.py`、`runtime/task_mailbox.py`、`persistence/agent_task_leases.py`。

## 5. 当前任务安全切换

活动开发任务可以在 UltraBuild 与 Build 之间申请安全切换；当前交接类型仅支持这两个开发模式。交接保留 `development_id` 和已完成工作，创建新的冻结 Run/图线程，不原地更改在途配置或把旧图直接换模式重放。

1. 核对源运行版本、代次、任务和目标，登记幂等交接请求，停止新增派发。
2. 等待已开始文件操作、子任务和进程收束，记录真实回执；长命令等待完成或明确停止。未知效果先核对，不自动重试或提交交接。
3. 保存主子进度、任务/文件归属、当前文件基线、成功回执、有效证据、失败/未完成验收、问题与审批关联。
4. 在同一数据库事务中撤销旧任务执行权、增加任务执行许可、创建目标 Run，并将该会话选择更新为目标模式。
5. 目标模式根据当前稳定状态继续，实际已发生的副作用复用回执；旧许可或迟到结果不得覆盖新状态。

成功提交前会话仍展示原模式；失败保留实际进度和可核对回执，不能假称文件修改已经回滚。提交后的启动失败只处理目标 Run，不重新激活旧执行权。待回答问题和具体操作审批保留并重新关联，切换本身不代表用户授权。耗时、用量、修复次数和仍有效证据跨执行段保留；权限不扩大。

UltraBuild → Build 时，原 developer 保存状态与归属，主 Agent 取得临时执行权。Build → UltraBuild 时，基于主 Agent 期间的实际修改刷新基线，撤销旧许可并允许原 `task_id` 恢复；临时执行不变成永久主接管。无法可靠恢复或明确接管时才永久接管，不能把原文件发给另一个子 Agent。

源码依据：`CoreService/src/domain/mode_handoffs.py`、`application/mode_handoffs.py`、`application/mode_handoff_commit.py`、`application/mode_handoff_inputs.py`、`runtime/build_mode_transition.py`、`persistence/file_ownership.py`。

## 6. 命令隔离、验证与完成标准

主 Agent 可在子任务运行期间执行不冲突操作。`run_shell(write_paths=[])` 在固定私有快照执行并丢弃修改；声明精确主 Agent 文件则在成功后核对摘要、归属并受控写回；省略 `write_paths` 表示不受有限声明约束的工作区效果，须先收束其他写入者。权限或命令名称中的“只读”不能绕过归属。

当前快照命令和只读验证依赖已支持的 Windows 原生隔离能力；不受支持的后端明确受阻，不自动回退到不受管控宿主。PowerShell 启动预检可能发现映射盘初始化限制，需要时可用 `program` + `argv` 直接调用工具；不能把有阻塞的启动误称 Shell 已修复。

验证以实际过程回执、检查覆盖和输入快照为依据。局部稳定快照的测试不等于最终整合版本通过；修复后只重做失败、受影响或已过期的必要检查。最终需要成果满足验收、必要子任务验收、活动写入收束、未知效果核对和整合验证。回答结束与开发任务验收完成分别判断。

每项适用检查默认 `required=true`。路径选择器和启用设置由服务决定适用性；模型不能把必需检查自行标为 `skipped`，缺少环境、工具或覆盖应为 `blocked`。只有显式可选检查可跳过。缺失、失败、受阻或过期的必需证据阻止开发目标完成；用户可选择结束并取得限制说明，但目标保持未完成，文件归属不会因此提前释放。安全切换保留必需检查清单，检查合同变化时重新核验。

同一开发任务的后续信息性回复不会清除此前未满足的检查，也不因此强制启动新一轮模型验证。结算按该任务、会话和已准入执行顺序归并持久阶段记录：旧 `tests` 失败不能被新 `review` 通过覆盖，也不能被可选跳过解除。后续真实有效的同名检查可按新的冻结合同解除义务，不要求用户永远沿用旧说明；复用旧报告时仍须匹配检查合同摘要。没有报告的中断必须有后续实际完整验证才解除，独立新任务不继承旧任务义务。

同一开发任务已验收子任务的固定快照命令可作为候选证据。服务核对当前任务执行 epoch、基线、真实进程和 Operation、完整输入树、工作区捕获策略；验证者仍判断测试覆盖与外部环境。不同整合版本、未验收子任务或旧执行代次不能复用。进程报告在任意输入树变化后保守失效；没有实现任意命令的精细依赖推导。

当前自动验证仍在普通开发任务结算后进行；尚未加入自动组件交付验证 DAG。已经稳定的独立验证可以显式委派并与其他工作重叠，最终整合检查仍保留。本轮确定性测量与未覆盖边界见[优化验证记录](../../verification/core-service/ultrabuild-optimization-2026-10-13.md)。

保留恢复、分叉、回放和交接需要的历史/检查点；完成后的冗余记录按当前留存策略裁剪。用户明确要求发布前不维护旧软件格式，已删除旧内置 `build` 入口、`file_tool_version` 路由、v39 迁移和 Alembic 升级链；正常当前任务历史恢复仍须保留。

本机异步调度机制已实现，不包含多机器共享队列。现有机制和定向回归不证明固定提速百分比；性能收益须在相同需求、代码、模型、推理设置及验收条件下测量。microVM 是后续必需但暂缓的独立能力，尚未成为当前执行后端。

源码依据：`CoreService/src/runtime/scoped_commands.py`、`runtime/command_publication.py`、`runtime/verification_graph.py`、`runtime/verification_reuse.py`、`application/development_completion.py`；相关资料见[并行命令](../../implementation/core-service/concurrent-commands.md)、[发布前清理记录](../../history/core-service/features/pre-release-cleanup.md)和[microVM 路线图](../../roadmap/microvm-sandbox.md)。
