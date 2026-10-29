---
status: expired
reviewed: 2026-10-18
---

# 通用工作 Agent、私有变更与统一验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本页记录[已批准改造方案](../../design/discussions/adaptive-coding-orchestration.md)的落地行为。它替代六种内置子 Agent 及同步角色委派。Build、UltraBuild 仍是两个主模式；没有新增用户模式，也没有登记 `builtin:worker`。

## 主 Agent 与工作任务

内置目录只有 `deepbuild` 和 `ultrabuild`。architect、developer、tester、code-reviewer、researcher、devops 的内置定义、角色提示词表和按名称选择报告的分支均已移除。任务标题只解释职责，不能决定权限、模型或输出格式。

主 Agent 根据实际并行收益直接实施、委派或组合使用；没有普遍的路线登记门禁、最低子 Agent 数或强制架构阶段。有关键接口不确定性时，可先发一个分析任务。架构分析与其他任务共用同一执行内核。

子任务输出保存失败不能登记为成功。后台协调连续三次异常，或遇到结果未知的操作时，会保存原任务、候选与检查点，停止当前实际 I/O 并返回明确的恢复原因；不会在不可见的后台无限重试。此处限制的是连续错误重试，没有恢复累计时长或 Token 预算。运行被外部停止时也收束主执行 I/O，不覆盖已有恢复原因。验证证据见[执行链复核](../../verification/core-service/runtime-audit-2026-10-18.md)。

`start_agent_task` 提交完整合同后立即返回持久句柄。查看、等待、回复、取消和补充消息继续使用原来的任务工具；`delegate_task` 已删除，不保留别名或另一套同步调度器。

实现任务只补交付时，可保留同一 Invocation 的旧自测回执，但必须由服务重新证明原基线、当前候选、环境和实际输入未变；原执行代次与回执不会被重写。正式验证者的已完成命令也可作为后续验证候选。精确文件命令采用封闭输入，无关文件变化不强制全量重跑；依赖、捕获配置、执行环境变化或结果未知仍会阻止复用。具体边界见[增量验证规则](module-verification.md#补交付与增量命令证据)。

| 目的 | 效果范围 | 输出 |
|---|---|---|
| `analysis` | 只读调查；按获准能力读取文件、资料或技能 | 有依据的摘要，或明确阻塞 |
| `implementation` | 仅 UltraBuild；精确文件列表内的私有候选修改与自测 | `DeliveryReport`，逐条覆盖验收条件 |
| `verification` | 固定输入上的只读判断或确定性命令检查 | `VerificationReport` 与实际证据 |

标题、任务、验收条件必填。`requested_capabilities` 可限制为 file_read、file_edit、validation、web_read、artifact_read、skill_read；它只是请求上界。分析和验证不能请求编辑能力。实现必须声明精确相对文件，不接受目录、通配符、绝对路径或路径别名。

```json
{
  "title": "实现输入与移动逻辑",
  "purpose": "implementation",
  "task": "按约定状态接口实现移动逻辑，完成局部自测。",
  "acceptance_criteria": ["给定相同输入和状态，得到相同的下一状态。"],
  "non_goals": ["不修改绘制模块。"],
  "writable_paths": ["src/movement.js"]
}
```

Build 可启动只读通用任务，包括没有工作区的分析；UltraBuild 可额外启动有明确文件归属的实现任务。没有工作区时不能编辑。工作任务不继续向下建立子团队。主 Agent 没有独立工作时按原有持久事件休眠和唤醒，不持续调用模型轮询。

## 冻结身份与权限

Windows 中直接请求 `program="python"`／`"python3"` 使用服务已获准的基础解释器；隔离 Shell 的 PATH 同样优先该运行时。显式指定不在既有工具链或工作区授权内的外部 Python，会在启动前返回可行动原因，避免只准读取 exe 却无法加载邻接 DLL／标准库而弹窗。没有因此授权任意 Python 安装目录或宿主用户数据。原生运行策略修订进入环境指纹，升级后只重新验证受影响证据，不重放已完成操作。

通用任务不需要伪造一个目录 Agent。服务在准入时生成 `TaskExecutionBinding`，绑定原任务合同摘要、父调用、父及祖先配置来源、权限快照、允许工具、模型与后备模型。实际执行使用原生 LangChain Agent 循环、LangGraph 检查点和既有任务租约。

普通工作任务没有目录模板时，`Context.agent_sources` 可以为空；父来源和权限依据保存在冻结绑定中，实际加载的 AGENTS.md、技能和工具来源仍单独记录，不能伪造一个目录来源。私有路径说明追加到系统输入时保留这些来源元数据。

每次真正使用工具仍重新检查当前配置的禁用和收紧、会话权限、用户任务约束、工作区身份、开发执行序号、任务执行 epoch、Invocation 与租约令牌。冻结快照不会阻止撤销权限，新的消息也不会授予权限。

可选 `template_ref` 只引用主 Agent 明确允许的用户／工作区自定义模板。`AgentDefinition.delegation` 包含 `enabled` 和 `template_refs`，替代旧 `sub_agents`。模板模型在实际派发时才解析，未使用模板的模型配置不会阻塞普通工作。用户自定义 main/sub 目录能力与工作流 Agent 节点保留；继承已删除内置子 Agent 的旧声明必须改为完整独立定义，不能静默回退。

## 候选环境与集中落盘

每个有工作区的工作任务复用固定输入物化机制。实现任务的文件修改目标改为服务数据目录中的 `task-workspaces/<task_id>`。它是缓存，不是第二个项目，也不是新的 Git 分支或另一套工作区管理系统。只读任务同样使用固定输入；普通无工作区分析无需创建文件目录。

候选目录只包含准入基线及该任务已确认的私有修改，不再刷新实时项目中的“自有文件”，因此不会把兄弟任务或外部修改悄悄带入输入。新增明确文件也被纳入捕获，不能因忽略规则而把已存在文件误认成不存在。

每次成功私有文件操作都先保存前后快照及原 Operation 回执。目录丢失后，运行时依据固定输入和最后确认的快照重建；目录本身不是进度真相。运行中或未知的原文件操作会阻止重建和重复执行。

工作区作为 Git 子目录回退为文件快照时，以实际选择的目录作为捕获边界，采用其本地忽略规则与已有敏感文件过滤；不会因为上层仓库忽略了该目录就生成空快照。主图和有租约的工作者检查点写入都共用数据库写者门禁，避免业务事务与原生 saver 锁互相等待。停止期间的工具封口仍要完成，未知 Operation 不会被转成成功。

任务完成只得到 `succeeded`，项目文件仍未改变。主 Agent 明确接受后，运行时将固定变更通过共同的 CAS 发布引擎写入正式项目。模块交付也可在必要局部检查通过后单独接受，从而与其他开发交错进行。主模型不需要重新生成或逐文件转抄代码。

发布再次核对当前授权、精确归属、原执行身份、依赖和正式文件内容。预期基线不匹配则报告冲突，不覆盖用户或其他任务的新修改。已发布路径同步更新原文件归属的内容摘要；接受不会转移文件主人。

发布批次及每个文件分别保存稳定身份和回执。恢复时已确认的文件直接复用；未开始的文件继续；结果未知的文件先依据原快照、根目录身份与当前内容核对。不能把部分写入当成“整个批次未执行”，也不能整批重放。候选删除操作同样受此规则约束。

恢复时仅将真正被私有操作修改的文件叠加到新准入基线；没有修改的自有文件保留主 Agent 的新版本。若同一文件的主输入和旧草稿都发生变化，发布报告 candidate_base_changed，不自动覆盖。原负责人可在私有 Git 差异中比较当前基线与保留草稿，修订后继续；每个新私有操作记录实际输入基线。

明确取消、接管、权限收紧及模式切换继续沿用原任务、归属和检查点。接管前必须收束原 worker 并核对未知效果，确认保留的候选变更后才转移执行职责。用户消息、重试、标题修改均不能绕开这些边界。跨 Run 或代次只允许把同一会话、同一开发目标的原主任务关联到当前主 Invocation；嵌套工作流父级和其他目标不能借此转移。原权限来源与合同摘要不变，未取得本次文件租约的调用不能清理新 worker 的租约。

候选目录不再只等到永久删除会话才清理。后台默认每 60 秒回收已接受且已完成发布的安全目录；其余可重建目录按闲置 24 小时和 2 GiB 软目标淘汰。目录使用锁、未知结果、进程、原任务绑定、恢复字节及项目路径保护均参与门禁。清理后仍用原快照和回执恢复，不重复执行。独立内容回收仅删除无引用的过期字节，保留现存快照及其文件。会话永久清理继续共用安全边界，不删除工作区项目文件。具体策略见[缓存与存储回收](../../../implementation/core-service/task-cache-retention.md)。

## 验证与增量复验

验证使用相同的任务记录、队列、容量、状态与恢复通道。

| 执行器 | 使用场景 | 模型调用 |
|---|---|---|
| `command` | 已知参数的测试、类型检查、构建等确定性检查 | 不启动验证模型 |
| `worker` | 独立审查、行为判断、探索与补足相关证据 | 通用只读工作 Agent |

`VerificationCheck` 使用 executor、可选 template_ref、instructions；命令执行器另填 command。默认自动检查不再强行启动 Tester 加 Reviewer 两个角色；无显式配置的适用变更使用一个有界验收检查。代码检查仍要求真实进程证据，纯文档不强行运行代码测试。显式项目必需检查仍须全部通过，缺失证据或环境受阻不能算通过。

模块计划可按需要逐步补充。准入仍校验文件互斥、依赖 DAG、接口与引用；未覆盖的模块、需求和关系记录为 pending_coverage，最终完成前必须补齐。不为了启动一个普通独立任务强制填写三级模块设计表。

检查身份绑定定义、固定输入、依赖版本和环境。修复期间按具体检查问题防止重复派发，标题不能绕过；不同的明确验证问题可以执行，其结果不能代替原正式检查。相同输入不会仅因调度轮次改变而再次派发；变更后优先复用未受影响的结论和成功回执，只复验失败或依赖受影响的范围。已完成模块流水线的正式报告由最终主图复用，不再追加同样的全面审查。

模块修复和普通最终验证共用开发任务级自动修复账本；相同修复步骤恢复时不重复计数，新 Run、模式切换或重新配置模块不能重置预算。单次调用超时、模型／参数格式有界修复、策略调整上限、无进展检测和 Agent／调度器独立步数保护均保留。没有累计 3600 秒运行时限。

## 自定义 Agent 与工作流

工作流继续使用现有 Agent 节点，不引入新的节点类型。允许委派的主节点可启动通用任务，实际节点作为父来源，祖先权限继续叠加；工作流父协调不会占住唯一工作名额再等待子任务。工作任务与主会话共享原队列，容量为 1 时仍可执行。

工作流在提交节点结果前等待其原任务并处理验收或阻塞；重复不处理同一结果会保存进度并请求明确指导。无关节点的任务不会被混入该节点的完成门禁。模型输入只包含节点输入和必要任务合同，不复制整个父对话。

## 性能影响与边界

同一运行重新进入主执行时，后台协调器保留正在执行的工作、租约、并发容量和文件锁，但未来派发使用当前代次、当前主执行引用及当前委派开关。禁用委派不会消除历史工作的验收门禁，也不会恢复旧排队 worker；结果与文件归属保留，供获授权的后续处理。恢复和并行验证的完整回归见[默认库与全量验收](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

减少的成本主要是固定角色启动、重复模型验证、普遍路线登记、过早完整规划以及每次工具前从实时项目刷新文件。确定性命令检查不消耗一个 Agent 的模型往返；按依赖关键路径调度、及时处理先完成的交付，而非按“验证角色”无条件插队。

保留的成本包括固定输入初次物化、文件快照和回执持久化、正式落盘前 CAS。大仓库初次复制和频繁大文件写入仍有 I/O 成本；候选目录复用现有读取环境，不额外增加第二份暂存系统。模型推理、Provider 限速和任务切分仍可能是主要瓶颈，机制测试不能证明固定加速比例。

## 数据、客户端与源码

当前格式为 `current-8`，不兼容读取 current-7 及更早的冻结配置结构，也没有旧格式迁移层。默认开发数据库使用 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`，直接启动客户端或运行 `npm run desktop:dev` 即可，不依赖专用 profile 脚本。首次验收使用过独立 profile，随后按用户要求不备份旧库、初始化默认开发空库。current-7 切换时曾保留 `config.yaml`；之后 current-8 按用户“不保留原数据”的授权整目录初始化，Provider 及凭据需重新配置。本轮候选缓存回收功能继续使用现有 current-8 数据，没有再次重置。`STUDIO_PROFILE_DIR` 仅保留为可选的隔离测试能力，与工作任务的候选目录和文件隔离无关。

消息标签、上下文归属及轨迹使用 Invocation.title；没有标题的普通目录节点保留其名称。任务 ID、原始模型名和内部报告协议不作为用户任务名称显示。HTTP 操作保持原入口，机器契约新增任务字段并移除旧目录字段。

主要入口：

- [任务合同](../../../../CoreService/src/domain/agent_tasks.py)、[冻结执行绑定](../../../../CoreService/src/domain/task_execution.py)。
- [通用执行器](../../../../CoreService/src/modules/agent/internal/runtime/task_executor.py)、[准入与控制](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_tools.py)。
- [候选环境](../../../../CoreService/src/modules/agent/internal/runtime/task_workspace.py)、[集中发布](../../../../CoreService/src/modules/agent/internal/runtime/task_publication.py)、[共同 CAS 引擎](../../../../CoreService/src/modules/agent/internal/runtime/change_publication.py)、[逐文件回执](../../../../CoreService/src/modules/agent/internal/runtime/publication_files.py)。
- [无模型命令检查](../../../../CoreService/src/modules/agent/internal/runtime/command_checks.py)、[模块流水线](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline.py)、[共享修复预算](../../../../CoreService/src/modules/storage/internal/persistence/repair_budget.py)。
- [工作流任务完成边界](../../../../CoreService/src/modules/agent/internal/runtime/agent_execution.py)、[任务缓存清理](../../../../CoreService/src/modules/service/internal/application/task_cache_cleanup.py)。
