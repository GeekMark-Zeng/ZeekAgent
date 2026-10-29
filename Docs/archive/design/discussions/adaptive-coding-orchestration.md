---
status: expired
reviewed: 2026-10-17
approval: approved
---

# 以可验收变更为中心的多 Agent Coding 架构与代码改造方案

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

**状态：已获用户批准并实施。** 当前行为见[通用工作 Agent 实现](../../implementation/core-service/generic-work-agents.md)；以下保留批准时的设计推导和改造清单。首次数据切换采用独立 current-7 profile；用户随后要求恢复正常启动并初始化默认开发库，当前方案及验证见[默认库切换记录](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

本文根据用户要求重新推导编排架构，不将现有角色流水线或候选环境方案作为前提。目标是用较少协调成本获得经过验证的集成结果。此前[候选环境与集中落盘草案](developer-candidate-publication.md)保留为存储、发布和恢复的技术讨论，不再作为独立实施方案；具体采用范围以本文为准。

**本次补充确定的目标形态：删除六个内置子 Agent 定义及其名称驱动分支，采用一个通用工作 Agent 执行内核，由主 Agent 在委派时分配具体职责。** 通用内核不作为新的 `builtin:worker` 角色登记，不把六个旧角色换成六份同名隐藏模板。文中旧角色名称用于解释当前代码或任务职责；只有第 19 节明确保留的目录能力继续存在。旧实现对照仅解释改造背景，当前源码和数据处理以实施说明为准。

## 阅读导航

| 需要了解什么 | 章节 |
|---|---|
| 为什么改、哪些现有能力已经正确 | 1–2 |
| 新架构、角色、任务合同与调度 | 3–6 |
| 自动检查、独立验证、增量复验 | 7 |
| 并行开发环境、集成、归属与恢复 | 8–9 |
| 提示词、工具和客户端如何变化 | 10–11 |
| 对应代码文件与具体改造动作 | 12 |
| 实施顺序、数据切换与回退 | 13–14 |
| 测试、性能与质量验收 | 15 |
| 小游戏任务示例、明确取舍与依据 | 16–18 |
| 六个内置子 Agent、旧工具与代码的具体删除清单 | 19 |
| 新委派参数、冻结绑定、权限及模型选择的具体实现 | 20 |
| 旧配置、用户自定义 Agent、工作流及历史记录如何处理 | 21 |
| 删除完成的可检查条件、增补测试与执行顺序 | 22 |

## 1 目标与非目标

目标架构为：**一个对结果负责的主 Agent，按需组织工作 Agent；工作 Agent 独立完成有边界的任务；服务运行时负责确定性的执行、安全、证据和恢复。**

衡量目标是满足相同验收条件下的端到端耗时、资源成本、集成缺陷和恢复可靠性。Agent 数、代码量、工具次数和模型输出量都不是成功指标。

主要设计要求：

- 按可验收结果分工。实现者负责理解、修改、自测、修复和交付的局部闭环。
- 并行调查、并行实现、独立验证分别按收益使用。多 Agent 不等于多个写入者。
- 先澄清阻塞并行的接口和事实，避免先设计完整架构再开工。
- 主 Agent 承担集成责任，普通局部动作不逐次经过主模型审批。
- 确定性的命令检查由程序执行；需要判断、探索和场景设计时才启动验证 Agent。
- 权限、归属、固定输入、取消、回执、未知结果核对保持为强制正确性规则。
- 有效证据可以复用，已完成效果不重放；不能用新任务、修订或 Run 重置保护预算。

本方案不新增用户模式、不强制最低 Agent 数、不承诺固定加速倍数、不新增累计运行时限、不取消必要验证、不更换 LangGraph／LangChain，不建设另一套调度器、消息总线或存储引擎。microVM 仍是独立后续事项。

## 2 当前实现核对与需要改变的地方

以下基于 2026-10-17 源码，不把已经具备的能力重新描述为待开发。

| 方面 | 当前事实 | 目标变化 |
|---|---|---|
| 协作收益 | 已允许有依据的 direct／modules，不再仅凭复杂度强制 architect | 移除普遍的开工路线登记门禁；在实际委派时记录分工理由与边界，按事实调整 |
| 模块计划 | 主 Agent 填写模块、负责人、文件、准则、关系和检查范围，服务严格校验 | 保留安全校验，改为逐个工作单元准入；服务生成可推导字段，按需补充集成关系 |
| developer | 已有明确文件合同、自测工具、阻塞反馈和持久恢复 | 完整承担局部交付；需要并行写入时在私有工作副本实现，提交固定差异与证据 |
| 私有读取 | `TaskReadView` 已物化临时目录；写入仍指向工作区，再刷新自有文件 | 改造并行实现任务的写目标；不重复增加一套私有读取目录 |
| 验证默认值 | `select_checks()` 在无显式 checks 的自动验证中，对非文档变更增加 Tester，并增加 Reviewer | 将可确定执行的检查交给命令执行器；独立模型检查依据强制要求和具体风险选择 |
| 验证路径 | 模块流水线可复用正式结果；普通任务另有 `VerificationStage`／`verification_graph` | 统一检查身份、证据和最终门禁；逐步消除两个独立修复决策循环 |
| 并发 | 已有服务托管任务、租约、就绪队列、事件唤醒、依赖优先及防饥饿 | 扩展为优先解除交付阻塞，避免所有验证任务仅凭角色获得优先权 |
| 失败恢复 | 已有 Operation、检查点、租约 fencing、未知效果阻塞和格式有界纠正 | 继续复用，增加工作副本与集成结果的必要关联，不重写已有可靠底座 |

重点代码事实：

- [verification_evidence.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_evidence.py) 的 `select_checks()` 负责自动加入验证角色。
- `collaboration_route.py`（已删除的历史源码） 的 `authorize()` 在实施效果前要求路线，模块路线还要求先启动就绪负责人。
- [main_graph.py](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) 同时连接协调边界、实施、正式验证和最终回答。
- [module_pipeline.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline.py) 已负责固定交付、检查派发、接受、修复和最终总结；其职责已较集中，需要分解而非继续叠加。
- [agent_task_priority.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_priority.py) 已有依赖和防饥饿排序，不能把“新增智能调度”当作从零建设。

此前[三小时任务记录](../../verification/core-service/ultrabuild-duration-2026-10-17.md)中模型请求占活动时间约 94.6%，重复末尾审查是突出成本。另一次[开发失败记录](../../verification/core-service/developer-recovery-stop-2026-10-17.md)包含参数损坏、合同矛盾及停止识别问题。编排改造不能代替这些底层正确性修复，也不能仅凭复制目录更快就宣称解决了总耗时。

## 3 总体架构

### 3.1 三层职责

| 层 | 职责 | 不承担的事情 |
|---|---|---|
| 主 Agent | 理解用户目标；维护最小任务账本；消除关键不确定性；选择分工；协调接口；接受交付；解释结果 | 逐文件复制子任务代码、解释每一次普通成功回执、持续轮询任务 |
| 工作 Agent | 在明确范围内调查、实现或独立检查；完成自己的反馈闭环；交付产物、证据或阻塞 | 修改授权范围、悄悄变更共享接口、自动启动无限层级的子团队 |
| 服务运行时 | 任务准入、依赖就绪、并发容量、命令检查、固定版本、证据有效性、受控集成、持久化、取消和恢复 | 根据复杂度硬塞角色、凭字符串判断语义验收正确、用流程数量证明质量 |

任务名称只用于展示和描述职责，不参与模型、权限、报告类型或预算的选择。通用工作内核复用原生 Agent 循环，服务根据任务目的、冻结能力和输出契约组装执行上下文。用户显式选择的自定义 Agent 可作为可追溯的专业配置来源，但仍经过同一个执行内核和授权交集。

首期保留单层主 Agent／子 Agent 结构。子任务遇到超出范围的问题回主 Agent 决策，不递归生成另一套 coordinator。

### 3.2 数据与控制关系

```mermaid
flowchart TD
    U[用户目标、约束与验收] --> M[主 Agent：结果与集成负责人]
    M --> A[按需调查或架构问题]
    M --> W[有边界的实现任务]
    M --> O[主 Agent 自己承担的工作]
    A --> R[有界结论与证据]
    R --> M
    W --> L[局部实现、自测、修复]
    L --> D[固定版本交付]
    O --> D
    D --> C[运行时执行必要的确定性检查]
    D -->|需要独立判断时| V[按要求和风险安排独立验证]
    C --> G[检查证据与接受条件]
    V --> G
    G -->|满足条件| P[受控集成与关联验证]
    G -->|缺陷| L
    G -->|需决策或预算耗尽| M
    P -->|新缺陷或依赖变化| M
    P -->|验收满足| F[交付结果]
```

图中活动不等于额外模型调用。状态更新、检查复用、已授权命令派发和任务唤醒由程序完成。主 Agent 可以在同一回合发起多个独立工具调用，或处理多个已就绪交付。

## 4 工作单元与角色

### 4.1 三种工作目的

| 目的 | 典型工作 | 默认输出 |
|---|---|---|
| 调查 | 定位故障、分析调用链、比较必要方案、确认接口 | 有证据的结论、仍不明确的事项、具体建议 |
| 实现 | 一个功能切片、缺陷修复、独立迁移部分 | 固定变更、验收证据、未解决风险 |
| 独立检查 | 安全或状态机审查、缺失测试场景、浏览器验收 | 可行动 findings 或范围明确的通过／受阻结论 |

这三个目的不新增 UI 模式、Agent 目录资源或三种任务实体。用 `purpose: analysis|implementation|verification` 表达合同用途；复用现有 AgentTask。它们分别决定结果契约和安全能力上限，不强制固定流程，也不按自由文本角色名判断权限。

实现工作按结果切分，不机械按文件、函数或技术层切分。一个任务可以同时修改源代码、相关测试和说明，只要目标内聚、归属明确、可独立验收。主 Agent 可以负责跨模块集成和共享契约，也可以自己完成整个小任务。

### 4.2 最小任务合同

演进 [AgentTaskContract](../../../../CoreService/src/domain/agent_tasks.py)，保留已有目标、上下文、验收、非目标、准确文件和依赖字段，移除必选 `agent` 及默认值 `developer`，增加 `title`、`purpose` 和可选 `template_ref`。语义上至少明确：

1. 目标、验收条件和非目标。
2. 固定输入版本及必要上下文引用。
3. 允许修改的准确文件；只读任务为空。
4. 必要的接口约束和真实前置产物。
5. 交付形式及需要上报主 Agent 的情况。

源任务 ID、epoch、快照、内容摘要、回执引用、缺省检查关联等由服务生成或推导。模型不重复填写可从既有状态得出的元数据，也不把全部代码嵌入结构化结果。

`title` 可以是“检查暂停状态残留”“实现关卡数据加载”等具体职责，不限制为六个旧岗位。`template_ref` 仅在明确使用已存在的用户／工作区自定义配置时传入；普通工作省略。具体参数、执行绑定与有效示例见第 20 节。

调查任务的成功不等于代码验收通过；实现者自测也不自动满足显式独立审查要求。服务必须保留证据的生产者和用途。

### 4.3 按需架构分析

这里的 architect 表示架构分析职责，不再指一个内置资源。只有真实的不确定性影响安全分工时才下发 `purpose=analysis` 的架构问题，例如共享状态职责不清、现有接口是否支持扩展、两项工作是否需要同一份产物。输出应解释具体并行条件、接口和必须等待的产物，足以开工后结束。

不要求所有新项目先产出完整分层架构。新项目可先建立最小可运行骨架；已有项目优先沿用实际结构。角色不能仅通过增加模块或文件数量证明并行收益。

### 4.4 通用内核与可选专业指导

所有动态子任务共享最小通用规则：遵守合同与工具边界、以真实证据判断进展、保留成功结果、明确阻塞、按输出契约收尾。职责由本次任务正文表达，不额外调用模型先生成一套角色系统提示词。

专业指导可以使用按需加载的 Skill、用户自定义配置或短方法提示，例如如何呈现缺陷证据；不能把现有六段长角色提示原样搬到隐藏字典继续自动加载。方法提示不带独立 Agent ID、模型、权限和派发逻辑。首期不新增“角色模板中心”。

同一通用内核可以执行架构调查、实现或独立审查，但每次具体任务都冻结不同的合同、能力和上下文。改任务标题不能把实现者变成独立验证者；独立检查需要新的只读验证任务和独立 Invocation，原实现任务保留用于修复。

### 4.5 动态调整与固定归属的协调

发现高度耦合时允许收回分工，发现新的独立工作时允许增加任务，但不悄悄重分配正在使用的文件。

首期保留原 `development_id` 下的负责人和恢复身份：优先给原负责人追加明确范围或修复；合并工作通过现有安全主接管收束，不直接把 A 的文件交给活动中的 B。独立新 development 可以重新分工。更灵活的负责人转移不是首期必要条件，不能为了“弹性”放弃已验证的归属规则。

## 5 主 Agent 控制循环与路线简化

### 5.1 一个持续负责结果的控制循环

主 Agent 根据事件与当前证据选择下一项有价值的动作：自己实现、委派、澄清、接受交付、定向修复或结束。无独立工作时使用现有内部等待，释放执行槽，由持久事件唤醒。

需保留的任务账本包括：目标与硬约束、正在执行的工作、关键接口、当前可集成版本、必要检查、明确阻塞及剩余风险。它引用真实记录，不将完整兄弟任务历史不断复制进主上下文。

模型最终答复前由运行时核对未完成义务，返回具体缺口。门禁不能只说“还有任务没接受”并反复把主 Agent 送回同一循环；相同状态无新信息时应返回可执行的调整动作或持久阻塞。

### 5.2 去掉普遍的路线登记前置条件

目标版本取消内置 UltraBuild 对 `record_collaboration_route` 的普遍强制调用。已有任务约束、权限、归属、未知效果和用户明确指定角色仍然强制执行。

分工依据在真实 `start_agent_task`、主 Agent 的简短执行说明及必要接口决策中记录。未委派的任务可直接推进；调用 architect 不成为开工凭证。服务记录实际轨迹和理由，而非要求模型先通过一个全面设计表单。

模块工作单元准入与首个实现任务可在同一服务事务中建立。默认路径不要求先 `configure_module_pipeline` 再手工重复填写同一负责人和文件合同。高级显式多模块计划仍可表达，但不能是并行工作的唯一入口。

防止伪并行的方式是检查范围、依赖和实际产物，观察重复工作与集成收益，不因“单文件”或“复杂度高”强制批准／拒绝策略。

### 5.3 增量计划不丢失验收要求

简化填写流程不能把“尚未安排检查”解释为“没有检查要求”。首次准入从现有用户目标、任务约束和项目规则保存已经明确的必需验收；未绑定具体工作或检查的要求保持待安排状态，不阻塞无关开发，但阻止任务被标记为完整通过。

新增模块关系、接口变更或新发现的依赖，以版本化更新并入同一 development／pipeline 状态。服务重新计算受影响的检查，不删除旧失败和已要求的覆盖。主 Agent 可以改变实现路径，但只有合法的用户范围变更才能撤销用户原有要求，程序不得因为改为 direct 而清空义务。

最终核对使用实际交付、必要检查和明确未满足项；没有测试、命令执行了零个目标测试、关系尚未调查，都不能被归一成成功。调查结论可缩小范围，但需要可追溯的证据和相应合同修订。

## 6 调度、反馈与退出

### 6.1 就绪与优先级

复用现有 `AgentTaskScheduler`、`AgentTaskCoordinator`、租约和容量配置。任务就绪至少需要依赖可用、权限和归属有效、旧执行已收束、固定输入可取得、没有冲突的未知效果。

建议就绪排序依次考虑：

- 用户取消、权限收紧及恢复核对属于控制通道，不能等空闲模型槽才处理。
- 能解除已阻塞集成或多个后续任务的工作。
- 能与当前关键工作重叠的独立实现和必要验证。
- 普通调查与非阻塞优化，并用已有防饥饿机制避免长期排队。

不根据 `managed_by=verification` 一律将所有验证排在实现之前。判断使用已有依赖、必需检查和等待关系；首期不训练耗时预测器、不另加一次模型分类调用、不声称精确求解最优调度。

### 6.2 增加并行的条件

额外 Agent 应提供至少一种可解释收益：缩短真实依赖链、覆盖主上下文难以容纳的调查、补齐重要独立判断。工作必须能现在开始且有明确输出，启动和交接不能只是重复主 Agent 的工作。

已有服务并发上限继续生效；它是最大容量，不是需要填满的目标。还需观察 Provider 排队／限流、CPU 和测试资源竞争。模型请求并发数增加不代表 Provider 总 token 吞吐线性增加。

### 6.3 事件和错误反馈

只在交付、阻塞、接口变化、未知效果、控制变化和必要进度节点唤醒主 Agent。状态轮询、心跳和常规成功日志不逐条触发模型回合。

错误按性质处理：参数错误进行原工具的有界纠正；传输错误保留原步骤与预算；合同矛盾交上层澄清；代码缺陷回原负责人；环境错误返回具体前置条件；未知效果必须核对。不能把所有情况包装成“验证失败，请重试”。

无进展保护依据重复观察、相同失败指纹、没有有效新输入的重试和已有执行预算。达到条件后返回保留结果、原因与允许动作，交主 Agent调整策略；不能直接宣称通过或丢弃任务。任务总耗时长本身不触发新的自动停止。

用户点击停止立即进入确定性取消流程，阻止新派发并收束已有执行；自然语言结束沿用已实现的可信用户输入处理。任务结束后后台任务不得因旧事件重新运行。

## 7 验证架构：程序执行检查，模型负责判断

### 7.1 一个检查模型，两种执行方式

将现有 `VerificationCheck` 演进为带执行方式的联合结构；旧必填 `agent` 字段删除：

| 执行方式 | 参数核心 | 执行者与证据 |
|---|---|---|
| command | 已确认程序、argv、工作目录、输入范围、成功判据与环境 | 服务通过既有验证进程能力执行，直接生成标准结果和真实回执 |
| worker | 有边界的问题、任务用途、输入版本、检查要求，以及可选用户模板 | 通用工作内核执行独立验证任务，返回 findings 和引用证据 |

`required`、`enabled`、适用范围、输入版本和保留条件继续统一。command 不需要伪造一个 Tester Invocation 或要求模型生成 JSON 报告；worker 仍保留输出纠正和原生中断恢复。架构调查等 `analysis` 任务不是正式验证检查，不能自动计入验收覆盖。

改造必须覆盖模型字段、JSON Schema、API 契约与配置反馈，不能只把 `agent` 改成可空却让下游继续查找具名子 Agent。

### 7.2 检查从哪里来

按现有权限与配置边界解析用户明确要求、项目规则、可信配置和任务验收条件。主 Agent 可在正常调查中确认测试命令；服务复用已确认、规范化的命令，不执行仓库文本中未经授权的任意指令。

已知的构建、类型检查和定向测试由 command 执行。命令尚不明确时交主 Agent 调查，必要时使用 Tester 设计方案；“没找到测试命令”不等于自动通过。

程序检查的通过判据除进程真实成功外，还要匹配已登记的目的和预期执行内容；可取得时读取测试框架的结构化结果。启动失败、环境缺失、结果格式无法解释与实际断言失败分别记录，不能仅凭退出码为零就声称所有验收均通过。原始结果作为产物保留，模型不能改写真实进程状态。

命令准入仍经过工具权限、任务约束、环境预检、沙箱、网络和副作用范围校验。把调用者从模型改成程序不能绕过这些门禁。测试工具在固定源码上执行，可写产物进入获准临时区；确实需要修改源文件的流程不能当作只读验证运行。

### 7.3 哪些检查必须独立

用户或项目明确要求的独立审查、特定验收和安全检查不可由模型自行降级。除此之外，主 Agent 根据具体风险安排独立检查，理由可以随委派在同一回合记录，不增加专门分类 Agent。

适合独立检查的情况包括共享接口调整、状态机／并发、安全权限、数据迁移、复杂跨模块行为以及开发者自测无法覆盖的交互。普通文案或无行为变化的修改按项目规则使用必要静态检查，不机械启动两个专家。

风险未知时先调查或增加相应检查，不能用缺少风险信息证明不需要验证。风险判断不替代可执行证据；实现者编写的测试也应从用户要求和既有契约验证行为，不能仅复述实现。

### 7.4 单一检查身份与有效证据

检查身份绑定检查定义、固定内容、依赖版本、捕获策略与执行环境；“是否要求独立生产者”也是身份约束。已有开发自测回执满足相同条件时可以复用，独立性不满足时不能冒用。

模块和普通任务最终使用同一检查登记与证据有效性逻辑。direct 工作可作为内部的一个交付单元，由服务建立，不要求用户或模型填写完整模块计划。必需检查已通过时，不再由末尾阶段自动另开同职责 Reviewer／Tester。

### 7.5 修复与复验

缺陷反馈必须指出实际行为、证据、影响范围和修复验证方式。区分必须修复的问题和可选建议，不把风格偏好升级为无休止返工。

原负责人在保留进度上修复。复验使用“上次检查版本 → 修复版本”的差异、旧 findings 和真实受影响依赖。无关有效证据保留；宽范围命令若无法证明输入封闭，继续保守失效，不以“增量验证”为理由跳过必要覆盖。

修复预算绑定 development 与问题／修复批次，不绑定临时 check ID。新提交、模式切换、Run 或 Invocation 不能重置。无新内容、环境或证据变化时不重新执行同一检查。

局部、模块组和整体是覆盖范围，不是三个必经阶段。单模块的一个检查可以满足多个范围要求；多个模块分别通过不能替代缺失的真实集成检查。

## 8 开发工作副本与集成

### 8.1 实现选择

并行实现任务需要私有可写工作副本，具备正常读取、编辑和受控测试能力。首期建议复用现有快照物化与文件工具，形成任务级私有写目标；不要求 Git、不创建或切换分支，也不新增通用虚拟文件系统。

工作目录建议位于实际服务 `data_dir` 下的 `candidate-cache/<task-id>`，跟随开发／正式环境和 profile。它是可重建物化缓存，持久文件内容、快照与 Operation 仍复用既有存储。用户项目目录不保存这些内部缓存。

该选择属于实现成本最低的起点，不是性能优势的前提。后续采用 Git 工作副本或其他后端须单独证明收益并遵循分支授权，首期不并行维护多个文件后端。

### 8.2 最小状态，避免重复候选系统

在现有任务上增加工作副本绑定、当前已确认修订和最后交付关联；交付沿用 `ModuleDelivery` 的固定快照与版本，必要时扩展差异／集成引用。不再创建与 AgentTask 一一对应的另一套任务表、事件流和状态机。

文件工具返回成功前，结果内容和回执必须已持久保存。缓存丢失时可重建。已有快照和 Operation 表达修订事实，不要求同时维护工作目录、完整副本历史和另一套完整候选文档数据库。

改造后移除该执行路径中“子任务写工作区，再从实时工作区刷新私有读取目录”的循环。不能把候选环境叠加在原路径外层，保留两套同时写入的实现。

### 8.3 交付、接受与应用

worker 交付固定快照、变更摘要和证据；实际差异由服务计算，最终报告不承载代码全文。报告格式失败不丢弃已经保存的修改和交付。

主 Agent 在正常协调回合接受精确版本，可批量处理独立结果。接受之后由服务调度应用，不增加每个文件一次模型调用，也不将主 Agent 的权限视为原 developer 可以越权的依据。

服务核对原负责人、当前用户授权、前后内容、工作区身份、依赖和必需的应用前检查。应用时复用文件互斥、逐项 Operation、写前预检和写后核对。固定内容检查、模型和长命令不持有工作区应用锁。

跨文件应用不承诺原子事务；部分完成保留逐项回执，未知结果先核对，不自动回滚覆盖用户修改。用户外部编辑器不遵守服务锁，不能保证对所有外部写者的绝对原子性。

### 8.4 避免发布和验证的循环等待

局部交付满足必要条件后可以接受并应用；需真实上游产物的开发在该指定交付可用后开始。最终整体检查在组合版本就绪后进行，不能要求它先通过才允许产生依赖产物。

首期真实开发依赖采用“已接受且已应用”释放，沿用保守边界。稳定接口可支持双方独立开发，不应登记为必须等待完整实现的依赖。组级检查按固定交付组合提前执行；最终结论仍与实际稳定集成版本一致。

用户会在交付应用后看到正式项目变化，未交付编辑不实时出现在原项目中；首期不新增候选预览应用或自动合入每次保存来补偿这一差异。

## 9 归属、控制和恢复不变量

以下规则是重构验收的硬条件，不因编排灵活化而取消：

1. 操作身份区分“修改私有副本”和“应用正式工作区”；目标、版本或内容变化不能复用同一身份。
2. 原 task、development、交付与 Operation 关联跨 Run 保留；恢复不能仅靠新的 tool_call_id 查重。
3. 已成功的操作返回原回执，不因报告丢失或主图重放重新执行。
4. running／unknown 在原执行者收束和证据核对前不重试；内容摘要相同不独自证明外部命令曾否执行。
5. 发布批次逐项保存，成功项不回放；全部文件已完成但元数据未推进时，只补元数据。
6. 新权限和排除项在当前动作准入时生效；恢复不恢复过期授权。收紧后保留进度，允许恢复后重新核对再继续。
7. 接管前收束旧 worker、进程与未知效果；旧 epoch 的迟到写入、交付和事件不得推进新状态。
8. 验证绑定准确输入与生产者；更旧报告不能使新版本通过。
9. 取消不等于回滚，已确认修改保留；未派发交付不再自动应用，旧事件不得重新唤醒执行。
10. 缓存可以清理，检查点、未完成交付和未知操作引用的持久证据不可清理。清理目标不得包括用户工作区文件。

恢复示例：三个文件 A/B/C 中 A 已成功，B 写入后回执未知，C 未开始。恢复时跳过 A，核对 B，再检查当前权限和 C 的前置状态；不重新启动 developer 或重新执行全部文件。如果用户后来改过 A，历史成功记录不授权再次覆盖 A。

保证范围为已持久确认的操作、交付和证据。尚未完成的模型流或未成功确认的临时内容不能承诺永不丢失；也不宣称任意外部系统的无条件 exactly-once。具体存储和核对边界可参考[前期发布讨论](developer-candidate-publication.md)，其中与本文不同的流程要求不再采用。

## 10 提示词和模型工具

### 10.1 提示词分工

| 对象 | 保留重点 | 移除或缩短 |
|---|---|---|
| 主 Agent | 用户目标、硬约束、集成责任、何时委派／上报、有效证据与收尾 | 强制先登记完整路线、重复解释底层租约和每个内部阶段、默认岗位全链路 |
| 实现任务 | 具体目标、准确范围、接口、开发自测、交付条件、何时阻塞 | 要求主 Agent 逐步确认局部编辑、输出整份代码到报告、猜测性兼容多套接口 |
| 架构分析任务 | 当前未解决的架构问题、实际并行条件、必要取舍 | 无边界的全面重设计、为占用并发名额制造模块 |
| 代码审查任务 | 固定差异、验收条件、风险范围、旧 findings、可行动证据 | 无限扩大审查、重复定位相同行号、将可选建议当必须修复 |
| 测试分析任务 | 缺失覆盖、复杂故障、真实用户路径和环境差异 | 仅为运行一个已知命令而启动、重新执行已满足条件的回执 |

程序已验证的路径、身份和状态无需模型用长篇文字重复证明。语义合同真实性仍需判断，不能用服务字段校验冒充完整语义验证。

### 10.2 工具表面

- 保留 `start_agent_task`、查询、等待、回复、消息与取消作为主要协作入口。
- 统一使用 `start_agent_task` 创建调查、实现和验证任务，删除 `delegate_task` 及其同步／异步双入口；立即需要结果时创建后调用现有等待工具。所有任务具有同一持久身份，不为同步咨询另建无任务句柄的执行链。
- 启动有边界实现任务时服务建立所需交付单元；可推导字段不要求模型重复填写。
- 发布和接受工具绑定原任务与精确版本；无需新增一套与现有工具平行的“候选任务 API”。
- `configure_module_pipeline` 退为复杂关系的显式配置入口或内部服务能力，默认提示不要求所有任务先调用它。
- `record_collaboration_route` 从新内置运行的必需工具和写入前置检查中移除；其历史数据保留为证据。具体接口删除随数据与冻结配置切换统一处理。
- 工具示例覆盖最小委派、真实依赖、直接执行检查、合同阻塞、版本冲突与恢复；错误返回允许动作和已保留进度。

不因使用程序执行器或通用工作内核而放宽任何工作流、MCP、Shell 的权限。命令参数仍由现有规范化模型验证。`start_agent_task` 在 Build 仅允许只读任务，UltraBuild 才能在准入后创建范围内实现任务。

## 11 客户端与契约

保持 Build／UltraBuild 的现有入口，不新增“候选模式”“审核模式”或独立执行详情面板。

已有消息、轨迹、Agent 标签和文件变化入口应区分：开发中、检查中、等待依赖、交付待处理、应用中、冲突／需核对和终态。这些是持久状态的投影，不再维护第二套前端任务状态。

消息中明确“私有工作副本已修改”与“用户工作区已更新”。主 Agent 应展示最终结果和剩余限制；工具进程成功、局部交付通过和整体验收完成不能使用同一个含糊状态。

检查执行方式、必要关联与集成状态若进入 API，先更新服务模型与 OpenAPI，再生成客户端类型和校验；不手改生成文件掩盖契约差异。UI 只展示有意义的信息，不暴露所有内部对象字段。

## 12 现有代码改造地图

以下是职责映射，实施时可以按内聚性调整文件拆分。新文件名称是建议，不是已经存在的能力。每个源码文件保持在项目 1,500 行限制内，不能把所有新分支继续塞进 `file_tools.py` 或 `module_pipeline.py`。

### 12.1 任务、角色与路线

| 现有位置 | 改造动作 | 完成判据 |
|---|---|---|
| [builtin/agents.py](../../../../CoreService/src/builtin/agents.py)、build_mode_prompts.py（旧引用 `../../../CoreService/src/builtin/build_mode_prompts.py`，本次已移除）、[coding_prompts.py](../../../../CoreService/src/builtin/coding_prompts.py) | 删除六个内置子 Agent、对应提示和名称清单；保留两个主模式与通用规则；任务职责动态下发 | 内置目录无 sub 资源；没有旧角色别名；独立检查与实现能力由合同表达 |
| [domain/agent_tasks.py](../../../../CoreService/src/domain/agent_tasks.py)、[developments.py](../../../../CoreService/src/domain/developments.py) | 删除合同 agent 与默认 developer，增加 title／purpose／可选 template_ref；补充执行绑定引用和交付关联 | 不创建重复 WorkItem 任务表；跨 Run 保留身份与进度；任意标题不改变权限 |
| [runtime/agent_task_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_tools.py)、[task_contract_guidance.py](../../../../CoreService/src/modules/execution/internal/runtime/task_contract_guidance.py) | 单次任务准入生成可推导交付信息，保留合同澄清、准确路径和有界失败反馈 | 不要求模型登记两遍相同范围；错误不会变成空报告或重复生成代码 |
| `runtime/collaboration_route.py`（已删除的历史源码）、`collaboration_assessment.py`（已删除的历史源码） | 移除普遍硬门禁，保留必要可复用的依赖分析与记录逻辑；删除无调用的旧角色准入分支 | 主 Agent 可直接安全开工；已有活动归属不能被路线变化绕过 |
| [runtime/collaboration_policy.py](../../../../CoreService/src/modules/execution/internal/runtime/collaboration_policy.py) | 保留能力与父子边界，适配私有写目标及程序检查 | 新路径不能借角色名、工作流或主 Agent 权限扩大副作用 |

### 12.2 主图、调度与最小计划

| 现有位置 | 改造动作 | 完成判据 |
|---|---|---|
| [runtime/main_graph.py](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 将最终验证衔接收敛为统一证据核对；保留事件等待、用户结束和最终答复；减少相同缺口反复回 agent | 已完成检查不在末尾重复派发；阻塞可解释；取消优先 |
| [runtime/agent_task_scheduler.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_scheduler.py)、[agent_task_coordinator.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_coordinator.py)、[agent_task_priority.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_priority.py) | 复用队列／租约，增加真实交付阻塞优先级，移除不加区分的验证优先；批量处理事件 | 无模型轮询；独立工作重叠；保持防饥饿和容量上限 |
| [domain/module_pipeline.py](../../../../CoreService/src/domain/module_pipeline.py)、[module_pipeline_state.py](../../../../CoreService/src/domain/module_pipeline_state.py) | 将“必须完整计划”调整为可增量准入的交付与覆盖集合；保留关系、版本和已要求的验收 | 不因缺少未来模块细节阻止独立工作；未知集成义务不能自动变为空 |
| [runtime/module_pipeline.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline.py)、[module_pipeline_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline_tools.py) | 拆分准入、交付与检查调度职责；默认从任务合同生成单元，显式配置用于复杂关系 | 一份权威状态，不与原 plan 并存两套数据；既有交付、失败和预算保留 |
| [runtime/module_pipeline_guard.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline_guard.py)、[persistence/module_pipeline.py](../../../../CoreService/src/modules/storage/internal/persistence/module_pipeline.py) | 保留归属、版本、依赖一致性和修复门禁；增量补充关系时使相关证据失效 | 不重置已有验收；不改变原负责人；不存在循环依赖静默放行 |

### 12.3 检查与证据

| 现有位置 | 改造动作 | 完成判据 |
|---|---|---|
| [domain/verification.py](../../../../CoreService/src/domain/verification.py) | 明确 command／worker 联合结构，移除 agent 角色选择；保留必需性、范围和报告语义 | 参数组合可验证，有有效示例；不要求 command 伪造 Agent |
| [runtime/verification_evidence.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_evidence.py) | 替换自动固定 Tester＋Reviewer 选择；统一检查选择、真实回执和独立性判断 | 已知命令直接运行；显式强制检查不减少；无证据不得通过 |
| [runtime/validation_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/validation_tools.py)、[verification_execution.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_execution.py) | 提取可由模型工具和程序共同调用的受控执行服务；复用原 Operation 和进程能力 | 两个入口执行同样的权限／环境／取消校验；未知命令不重放 |
| 建议新增 `runtime/check_runner.py` | 仅封装两种检查执行器的派发与结果归一，不持有第二套任务调度 | command 不调用模型；worker 仍使用已有任务服务 |
| [runtime/module_checks.py](../../../../CoreService/src/modules/agent/internal/runtime/module_checks.py)、[module_check_recovery.py](../../../../CoreService/src/modules/agent/internal/runtime/module_check_recovery.py)、[module_check_contract.py](../../../../CoreService/src/modules/agent/internal/runtime/module_check_contract.py) | 支持进程型检查和模型型检查共用记录；保留恢复预算、生产者与环境约束 | 成功回执可跨恢复复用，不能冒用兄弟进程或旧版本证据 |
| [runtime/verification_delta.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_delta.py)、[verification_reuse.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_reuse.py)、[review_progress.py](../../../../CoreService/src/modules/agent/internal/runtime/review_progress.py) | 保留差异、影响范围、旧 findings 与无进展保护 | 修改相关部分才触发必要复验，未知依赖仍保守 |
| [runtime/verification_stage.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py)、[verification_graph.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_graph.py) | 先适配同一检查执行服务与记录，再删除新架构下重复的检查／修复调度分支 | 每个检查只有一个调度责任方；图步骤预算和 Agent 执行预算仍分开 |

### 12.4 工作副本、集成与恢复

| 现有位置 | 改造动作 | 完成判据 |
|---|---|---|
| [runtime/task_read_view.py](../../../../CoreService/src/modules/execution/internal/runtime/task_read_view.py)、[task_file_policy.py](../../../../CoreService/src/modules/agent/internal/runtime/task_file_policy.py) | 将并行实现任务的自有覆盖层改为私有持久修订；去掉该路径的工作区刷新；保留固定依赖 | 子任务看不到其他未交付修改；编辑后读取一致；缓存可重建 |
| [runtime/file_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/file_tools.py)、[application/file_mutations.py](../../../../CoreService/src/modules/execution/internal/application/file_mutations.py) | 引入明确的写目标绑定，原守卫识别私有目标和正式目标；复用内容与回执 | 私有写入不会落到宿主项目；成功返回前进度已保存 |
| [runtime/module_snapshots.py](../../../../CoreService/src/modules/agent/internal/runtime/module_snapshots.py)、[application/change_diffs.py](../../../../CoreService/src/modules/storage/internal/application/change_diffs.py)、[domain/changes.py](../../../../CoreService/src/domain/changes.py) | 从固定交付生成真实差异与引用，不将完整代码放进报告 | 内容、版本与归属可核对；相同提交幂等 |
| [runtime/command_publication.py](../../../../CoreService/src/modules/agent/internal/runtime/command_publication.py)、[persistence/change_apply_files.py](../../../../CoreService/src/modules/capabilities/files/internal/persistence/change_apply_files.py) | 提取安全单项应用，新增交付应用关联；命令写回保留自己的来源校验 | 不把候选伪装成命令输出；整个批次预检；逐项可恢复 |
| 建议新增 `runtime/delivery_publication.py` | 组织已接受交付的正式应用，调用现有 Job／Operation／文件应用能力 | 不新建发布调度器；模型和测试不持应用锁 |
| [application/operations.py](../../../../CoreService/src/modules/execution/internal/application/operations.py)、[runtime/agent_task_recovery.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_recovery.py)、[application/run_continuations.py](../../../../CoreService/src/modules/agent/internal/application/run_continuations.py) | 补齐原交付到操作关联与跨 Run 核对；保留原检查点语义 | 已完成不重放、未知先核对、旧检查点不能覆盖新进度 |
| [runtime/user_decisions.py](../../../../CoreService/src/modules/execution/internal/runtime/user_decisions.py)、[application/development_completion.py](../../../../CoreService/src/modules/agent/internal/application/development_completion.py) | 让新增检查／发布纳入原停止与收尾规则 | 用户结束后不再重派发；部分完成和未验证状态如实保留 |

### 12.5 API、客户端与文档

涉及 `domain/agent_tasks.py`、`verification.py`、`developments.py` 的公开序列化变化时，联动更新[异步任务 API](../../../reference/api/async-agent-tasks.md)、[OpenAPI 目录](../../../reference/api/openapi/README.md)和 [generate-contracts.mjs](../../../../StudioClient/scripts/generate-contracts.mjs) 生成结果。不要把前端生成类型作为设计源。

客户端核对入口包括 [task-status.ts](../../../../StudioClient/src/features/conversation/task-status.ts)、[agent-execution-status.ts](../../../../StudioClient/src/features/conversation/agent-execution-status.ts)、[conversation-activity.ts](../../../../StudioClient/src/features/conversation/conversation-activity.ts)、[trace-model.ts](../../../../StudioClient/src/features/conversation/trace-model.ts) 与 [tool-presentation.ts](../../../../StudioClient/src/features/conversation/tool-presentation.ts)。删除阻塞视图也要识别仍在执行／结果未知的集成操作，但不重新引入独立清理面板。

实施后更新模式设计、执行指南、模块验证、工具契约、恢复说明和验收记录。历史讨论保留日期与替代关系，不把本草案直接改标为已实现。

## 13 分阶段实施与删除清单

### P0：基线和不变量

整理已有真实任务的模型时间、检查时间、重复检查、协调回合与恢复事件，选择固定任务集。盘点六个内置角色在目录、用户配置、工作流、模型绑定、继承及冻结运行中的引用。明确现有必需检查、持久化格式和活动任务，不通过先放宽门禁制造速度提升。

产出：改造前基线、检查身份规则和恢复边界；尚不改变执行策略。

### P1：通用执行内核与确定性检查执行器

先从现有调用路径提取通用工作内核，完成任务执行绑定和同一权限入口，再实现 command／worker 检查模型、共用受控执行服务、回执复用与有效示例。模块和普通验证入口都调用它。新策略仅对已明确的命令检查减少模型参与，未知检查先按已有能力处理，不假装已经自动化。

产出：已知测试不需要启动 Tester；显式独立验证保持；停止、提问后恢复和未知结果路径均通过定向测试。

### P2：轻量任务准入与提示精简

实施新任务合同、单一 start／wait 入口、交付单元自动生成、增量关系与覆盖登记，随后撤掉新运行的普遍路线门禁。将内置角色调用方全部接入通用内核后删除旧定义、名称分支、同步委派链和旧参数。任务约束、归属和必需检查先验证完整，再移除旧流程前置要求；完整清理表见第 19–22 节。

产出：单个独立任务可一次准入；简单任务直接执行；复杂任务仍能表达依赖和集成要求；不再为缺少完整模块表而阻塞所有开发。

### P3：并行实现副本和受控集成

连接私有写目标、持久修订、交付差异、接受与发布、逐项回执和冲突核对。开发期间按完整链路测试，尚无安全发布能力的半成品路径不能成为默认模式。

产出：活动子任务不会修改用户工作区；取消、权限收紧、服务重启和部分应用均能保留进度；移除该路径旧的工作区写入与实时刷新循环。

### P4：统一调度和最终验收

将 direct 和协作任务接入一份检查记录与完成门禁，合并事件反馈，调整就绪优先级。删除新架构中重复的末尾验证／修复调度，保留必要的报告整理。

产出：局部开发与独立验证可以重叠；主 Agent 在需要决策时唤醒；同一证据不被两套流程重复消费或派发。

### P5：质量与性能对照、切换和清理

完成故障注入、真实任务对照、契约生成、客户端显示、文档更新和构建启动验证。满足明确指标后才启用新的完整运行策略。

最终应移除或替代：六个内置子 Agent 及角色名称分支、旧子 Agent 预绑定清单、delegate_task 双路径、普遍路线登记硬门禁、默认固定专家双派发、重复填写的计划元数据、私有读目录与实时工作区同步循环、新架构下双重验证／修复调度，以及不再使用的配置和提示字段。没有全部切换消费者之前不盲删底层模块；完成后不留旧角色到通用内核的永久兼容别名。

必须保留：权限与任务约束、归属和租约、固定快照、单次工具超时、有限恢复、操作核对、停止控制、必要验收与真实证据。不能把删除这些保护算作简化成果。

每阶段记录增加的状态和删除的路径。若只增加一层而没有替代原职责，应停止扩大范围并重新审查设计；不以已投入开发量作为继续叠加的理由。

## 14 数据、现有任务和切换边界

当前数据库为 current-6。新联合结构、工作副本／发布关联和图路径可能影响持久化；本草案不指定下一格式编号，不授权重置数据、重跑用户任务或自动迁移。

代码实施前必须盘点：活动 worker／进程、原生检查点、未完成问题、交付、未知 Operation、配置快照和历史文件归属。冻结运行不能仅更换提示词就改变写目标或跳过原验收要求。

遵循项目不长期兼容旧格式的要求，发布切换采用受控维护窗口。已有任务需安全收束，或有明确验证过的转换方案；不可一边删除旧恢复路径，一边承诺旧检查点可以直接继续。无法安全转换时保留原数据与运行证据，明确恢复边界后再决定切换，不默默清空。

若需要开发数据备份、格式变更或替换，先给出具体数据处置方案并取得相应授权。此前其他批次的重置许可不自动适用于本次。此次文档工作不执行这些动作。

代码回退不等于文件回滚。已应用到项目的变更按实际事实保留；不得用旧二进制覆盖读取不兼容的新数据库。回退需要相匹配的数据副本和已核对的工作区状态。

## 15 验证计划与通过条件

### 15.1 按行为选择定向测试

| 行为 | 优先扩展的现有测试 | 必须观察的结果 |
|---|---|---|
| 轻量准入和安全开工 | `test_collaboration_route.py`、`test_collaboration_assessment.py`、`test_task_constraints.py`、`test_coordination_boundary.py` | 不要求多余路线调用，越权／未知效果仍拒绝 |
| 程序与模型两种检查 | `test_verification_gate_policy.py`、`test_verification_pipeline.py`、`test_module_pipeline_runtime.py` | command 不发模型请求，required 不被跳过，两种执行器有一致证据 |
| 回执复用与增量复验 | `test_verification_child_receipts.py`、`test_verification_reuse.py`、`test_module_review_delta.py`、`test_module_check_receipts.py` | 成功命令不重复，独立性和版本不匹配不复用，无关检查保留 |
| 私有开发与文件归属 | `test_private_read_parallelism.py`、`test_file_tools.py`、`test_module_pipeline_guard.py`、安全范围测试 | 用户工作区在应用前不变，子任务不能读写未获准内容 |
| 集成和未知恢复 | `test_command_publication.py`、`test_module_command_publication.py`、`test_replays.py`、`test_run_continuation.py` | 每个中断边界核对正确，已确认项执行一次，外部编辑不覆盖 |
| 调度和停止 | `test_async_scheduler_edges.py`、`test_agent_task_leases.py`、`test_run_controls.py`、`test_user_completion.py` | 控制优先、容量正确、防饥饿、旧事件不复活任务 |
| 原生提问后继续 | `test_dynamic_delegation.py`、既有 MCP／工作流恢复测试 | 回答后继续原工具和原任务，不重复成功效果 |
| 格式错误与上层反馈 | `test_invalid_tool_recovery.py`、`test_specialist_failure_recovery.py`、`test_review_progress.py` | 预算有界、错误具体、产物保留、无新修订重置额度 |
| 持久化与公开契约 | `test_module_pipeline.py`、任务生命周期 API 测试、OpenAPI 等价性测试 | 序列化严格、身份一致、生成契约与服务一致 |

表中测试文件位于现有 CoreService 测试目录，实施时按职责选择最小集合；必要的新行为可新增内聚测试文件。不要在 unit、integration、e2e 三层重复同一分支。

缺陷修复先确认复现测试失败，再实现。纯重构复用现有测试。源码静态检查、类型检查及构建与改动范围匹配；完整测试套件按项目规则安排，不在每个阶段重复全量运行。本轮只做文档检查，上表并非已执行的验收结果。

### 15.2 性能对照

基线至少包括强单 Agent、当前 UltraBuild 和新方案，保持需求、模型配置、验收条件、Provider 配额和环境尽量一致。任务集覆盖小缺陷、新建小游戏、多模块独立修改、真实串行依赖、跨模块修复和恢复故障。

记录冷／热缓存和模型波动；每类使用多个样本，报告中位和尾部耗时及失败率，不能以某一次快样本证明架构优势。真实模型实验在实施授权范围内执行，不能在文档阶段自动启动用户任务。

指标包括：首个可运行结果、首个集成交付、总完成时间、模型请求与 token、Provider 排队、工作副本物化和持久化、检查与应用排队、重复执行、修复次数、集成缺陷、内存与磁盘占用。

首期硬通过条件：

- 已明确的 command 检查自身不增加模型调用。
- 不增加逐文件主模型审批或重复代码转写。
- 独立开发与验证确实重叠；真实串行依赖不被错误并行。
- 已确认操作不重复执行，未知结果不盲目重试。
- 必需验收和已知缺陷检出能力不降低；程序退出码成功不能代替不匹配的验收。
- 所有新状态都具有明确责任方和恢复依据，没有第二套相同任务或检查状态。

速度与成本目标在 P0 基线之后设定。若小任务变慢、多 Agent 只增加模型回合，或者复杂任务的合并返工抵消收益，应保留更简单的执行选择并修正策略，不能以“启动了更多 Agent”宣称成功。

## 16 网页小游戏任务示例

以下只说明分工方式，不规定所有小游戏必须这样拆。

1. 主 Agent 明确第一关的范围、完成标准和不实现的内容，检查现有文件与运行环境。
2. 若项目为空，建立能启动的最小循环，确定关卡数据、输入和状态接口；必要时下发一个具体接口分析任务。
3. 主 Agent 负责核心状态和集成；一个 worker 在明确契约下完成关卡数据或独立功能；另一个 worker 仅在确有收益时调查边界问题或准备独立交互验收。
4. 实现者完成相关测试和自测，已有命令由程序执行。固定交付就绪后安排必要独立检查，其他工作继续。
5. 服务应用通过接受条件的交付，主 Agent 完成关联集成；对实际组合执行必要用户路径检查。
6. 缺陷交回原负责人，只复验变化和真实影响；满足要求后交付，剩余限制如实说明。

如果碰撞与玩家状态必须同步变化，就把它们交给一个实现者，不为增加并发拆成互相等待的任务。如果游戏核心已经完成，独立验证反而可能比继续增加 developer 更有价值。

示例的并行收益来自真正独立的工作，而不是文件数量、角色数量或强行新增架构层。

## 17 首期明确取舍与确认范围

建议批准实施时确认以下范围：

| 决定 | 首期建议 |
|---|---|
| 是否保持固定岗位流水线 | 取消默认必经顺序，角色按任务和风险使用 |
| 是否保留六个内置子 Agent | 全部删除；保留一个不登记为目录角色的通用执行内核，职责在任务下发时确定 |
| 用户自定义 Agent 如何处理 | 保留其专业配置和来源控制，通过同一内核执行；不删除用户文件，不为退役内置角色保留别名 |
| 是否保留主 Agent 开发能力 | 保留，由其判断自己实现还是协调最有利 |
| 已知检查是否启动 Tester | 不需要，使用同一权限体系下的程序执行器 |
| 并行实现是否只返回代码文本 | 不采用；使用可编辑、自测的私有工作副本 |
| 是否每次编辑都集中审批 | 不采用；按可验收交付接受和应用 |
| 是否新增另一套候选系统 | 不采用；扩展已有任务、快照、回执和交付关联 |
| 是否自动合并冲突 | 首期不做通用语义或文本自动合并；冲突回原负责人处理 |
| 是否放宽文件归属和未知恢复 | 不放宽；弹性调度不等于权限弹性 |
| 是否同时改 Build 产品定位 | 不改；共用检查底座保持其单实现者边界 |
| 是否立即切换数据库或旧运行 | 不；按 P0／P5 的具体切换方案另行处理 |

用户确认后才进入代码实施。实施过程中如发现必须增加新状态机、第二个调度器或永久格式兼容层，应先说明新增复杂度的必要性，不把它们作为隐含实现细节。

## 18 依据与适用边界

- [项目三小时任务分析](../../verification/core-service/ultrabuild-duration-2026-10-17.md)：模型请求、重复审查和未采用真实并行的证据，属于历史样本，不是新方案提速证明。
- [项目开发失败与停止修复](../../verification/core-service/developer-recovery-stop-2026-10-17.md)：参数、合同、报告和控制问题，说明编排依赖可靠工具和明确反馈。
- [Anthropic：多 Agent 研究系统](https://www.anthropic.com/engineering/multi-agent-research-system)：指出共享大量上下文和依赖密集工作存在协调成本，Coding 可并行性不能直接照搬研究任务。本文不采用其研究评测成绩作为 Coding 收益保证。
- [Anthropic：并行编译器实验](https://www.anthropic.com/engineering/building-c-compiler)：独立可验证问题和有效测试反馈有助于并行；多个 Agent 集中在同一阻塞点可能重复工作。其规模、成本和能力边界不代表本项目的预期结果。
- [Anthropic：有效 Agent 系统](https://www.anthropic.com/engineering/building-effective-agents)：采用简单可组合机制，按实际问题动态分解，并通过环境反馈判断进展。

本文的具体架构、改造顺序和首期取舍是结合项目代码作出的设计建议，不是上述资料已替本项目验证的结论。

## 19 内置子 Agent 与旧代码清理清单

### 19.1 最终目录中保留什么

| 对象 | 最终处理 | 替代方式 |
|---|---|---|
| `builtin:architect` | 删除定义、专属系统提示、内置引用及名称判断 | 通用任务 `purpose=analysis`，下发具体架构问题 |
| `builtin:developer` | 删除定义、默认选择和名称驱动写权限／报告选择 | 通用任务 `purpose=implementation`，准入准确文件与交付契约 |
| `builtin:code-reviewer` | 删除定义、默认自动派发和名称驱动审查保护 | 通用任务 `purpose=verification`，绑定审查问题与固定输入 |
| `builtin:tester` | 删除定义、默认测试角色和特殊模型策略判断 | 已知检查用 command；需要判断的测试任务用 verification；新增测试文件属于 implementation |
| `builtin:researcher` | 删除定义及默认候选列表 | 通用 analysis 任务，按授权授予检索能力 |
| `builtin:devops` | 删除定义；即使当前不在 UltraBuild 默认名单中也清理 | 明确的调查或实现任务；部署等外部效果仍单独执行现有授权规则 |
| `builtin:deepbuild`、`builtin:ultrabuild` | 保留两个主模式及其安全定位 | Build 允许只读委派；UltraBuild 允许准入后的并行实现 |
| 新的 `builtin:worker` | 不创建 | 通用内核是执行代码，不是需要目录查找的角色资源 |
| 用户／工作区自定义 Agent | 保留文件和配置能力 | 作为显式专业配置来源，经同一内核及权限交集执行 |
| 原生 Agent 循环、工具、任务调度和检查点 | 保留并重构接线 | 不以删除角色为由删掉通用执行能力 |

“删除内置子 Agent”指从产品活动目录、派发协议、默认配置和执行分支移除；不删除用户历史消息、原始报告或有保留引用的冻结版本，也不删除用户自己创建的同名 Agent 文件。

### 19.2 文件与符号处理

| 文件／符号 | 具体操作 | 删除前必须完成 |
|---|---|---|
| [builtin/agents.py](../../../../CoreService/src/builtin/agents.py) `definitions()` | 删去六个 sub 定义和主模式的固定 `sub_agents` 名单；只注册两个内置 main | 主模式具备新的委派策略与通用任务工具 |
| [builtin/coding_prompts.py](../../../../CoreService/src/builtin/coding_prompts.py) `ROLES`、`role_prompt()` | 移除五个具名子角色段；保留主编码指导与共用规则，改为主指导／通用任务指导的清晰函数 | 保留有价值的方法约束，调用方不再传旧角色名 |
| builtin/build_mode_prompts.py（旧引用 `../../../CoreService/src/builtin/build_mode_prompts.py`，本次已移除） `DEVELOPER`、developer 分支和旧角色说明 | 将范围、合同和交付要求接入任务提示组装；删除具名 developer 分支及旧名单 | 私有路径、报告规则、阻塞和只读验证约束已由通用内核接管 |
| [domain/developer_reports.py](../../../../CoreService/src/domain/task_reports.py) `DeveloperReport` | 迁移并改名为 `domain/task_reports.py` 中的 `DeliveryReport`，删除旧文件与旧类 | 保留准则、证据、大小限制和 ready／failed／blocked 语义；更新报告修复及序列化测试 |
| [runtime/developer_delivery.py](../../../../CoreService/src/modules/agent/internal/runtime/task_delivery.py) | 改名为 `runtime/task_delivery.py`，保留真实交付校验，删除旧导入路径 | 所有调用方按交付契约调用，不再按角色名调用 |
| [runtime/delegation.py](../../../../CoreService/src/modules/agent/internal/runtime/task_executor.py) | 提取复用的原生调用／流式／恢复逻辑到 `runtime/task_executor.py`；删除 `DelegateInput`、`AsyncDelegateInput`、`select()` 和具名同步委派链；最终删除旧文件 | 异步事件、模型 fallback、Skills、限额、取消、输出纠正和恢复均接入新内核，禁止复制两份同样的执行循环 |
| [runtime/agent_task_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/agent_task_tools.py) `TaskDelegation` 与角色分支 | 改为绑定 TaskExecutionBinding 的任务执行适配；删除三处 developer 名称准入／扩展分支及名称驱动报告选择 | 文件写权限按 purpose＋准入能力＋归属判定；报告按结果契约判定 |
| [runtime/specialist_tasks.py](../../../../CoreService/src/modules/agent/internal/runtime/check_task_recovery.py) | `execute_specialist_task` 接入单一任务创建；将固定验证恢复查询迁到统一检查恢复模块；删除旧文件 | 原稳定任务键和回执复用规则没有丢失 |
| [runtime/forced_delegation.py](../../../../CoreService/src/modules/agent/internal/runtime/requested_tasks.py) | 将可信用户指定任务的解析／强制要求接入 `runtime/requested_tasks.py`；删除按角色目录执行的旧图分支和旧文件 | 用户明确要求独立检查或自定义模板仍被履行；引用文本、工具输出不能创建强制任务 |
| `runtime/collaboration_route.py`（已删除的历史源码） | 删除控制器、工具注册、`guard_collaboration_route` 及所有生产调用 | 现有权限、任务约束、归属、依赖和验收守卫已独立执行 |
| `runtime/collaboration_assessment.py`（已删除的历史源码） | 移除路线表单与旧例外 schema；必要的通用依赖检查迁回任务准入；无生产引用后删除文件 | 不误删实际 DAG／范围校验，不迁移一份同名隐藏路线门禁 |
| [runtime/verification_context.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_context.py) `_reserved_agents` | 删除按 Agent 名称保留复验职责的集合，改为检查 ID／问题指纹／输入版本的重复派发守卫 | 换标题或模板不能重复同一正式复验；不同具体问题可以正常并行 |
| [runtime/model_fallback.py](../../../../CoreService/src/modules/execution/internal/runtime/model_fallback.py)、[runtime/delegation.py](../../../../CoreService/src/modules/agent/internal/runtime/task_executor.py) 的角色判断 | 删除 tester／code-reviewer 特例；按真实输出 schema、输入和工具能力选择模型与执行保护 | 所有 verification 任务都能获得相应保护；任意标题不改变模型行为 |
| [builtin/tool_examples.py](../../../../CoreService/src/builtin/tool_examples.py)、[module_pipeline_example.py](../../../../CoreService/src/builtin/module_pipeline_example.py) | 删除旧 agent 字段和固定 tester／developer 示例，替换为通用任务和 command／worker 示例 | 示例在最终公开参数模型下实际校验，错误反馈有下一步 |
| [runtime/verification_stage.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py)、[verification_graph.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_graph.py)、[repair.py](../../../../CoreService/src/modules/agent/internal/runtime/repair.py) | 移除迁移后无调用的第二套检查和修复调度；保留收尾、证据和需要的修复能力到统一模块 | 逐函数核对调用图，保留检查点／中断语义；不能直接整文件删除有共享用途的逻辑 |

新文件名称用于落实职责迁移，不要求为每个阶段新建模块。执行内核、权限编译、检查适配应各自内聚；禁止把旧长文件完整复制到新名字并保留两个实现。

### 19.3 明确保留，不能按关键词删除

保留 AgentTask／Development、独立检查报告、文件归属、Operation、快照、资源目录和用户自定义 Agent 管理。`AgentDefinition.type=main|sub` 仍可描述用户配置，移除内置 sub 定义不等于删除所有 sub 配置格式。

`extensions.py` 中的 developer 注册 API 表示软件开发者扩展接口，不是内置 developer 角色；Provider 文档 URL 中的 `developers`、用户源码、历史记录和 Skill 正文也不能按字符串命中误删。

原 `DeveloperReport` 的名称可以删除，交付证据校验不能删除；`ReviewProgressMiddleware` 的旧挂载条件要删除，防无进展能力必须移到所有相关验证任务。

## 20 通用任务协议与执行绑定的具体实现

### 20.1 需要替换的字段

以下为目标契约，尚非可调用的现有 API；实施时公开模型、工具 schema、配置及客户端同步变更，不提供静默旧参数别名。

| 当前字段／结构 | 目标形态 | 规则 |
|---|---|---|
| `AgentTaskContract.agent = developer` | 删除；增加 `title`、`purpose`、可选 `template_ref` | purpose 为 analysis／implementation／verification；title 是展示文本；普通任务不查 Agent 目录 |
| 模型可选择的 `result_format` | 改为服务根据目的及检查来源生成的结果契约 | analysis 使用有界总结；implementation 使用 DeliveryReport；verification 使用 VerificationReport；不能自行选择较弱格式绕过准则 |
| 具名角色的 tools／permission | 可选 `requested_capabilities` 加服务编译后的冻结能力 | 请求不是授权；用户、父级、模式、来源、范围和环境取交集 |
| `AgentDefinition.sub_agents` | 删除；主配置使用 `delegation.enabled` 与 `delegation.template_refs` | 默认关闭；内置主模式显式开启；空模板列表仍可使用通用任务，但不允许任意目录模板 |
| `RunConfiguration.subagent_bindings`、`SubagentBinding` | 删除预建角色清单；保留冻结委派策略，创建任务时生成 TaskExecutionBinding | 没有任何自定义模板时也能启动通用工作任务 |
| 子任务复用 `agent_binding` 冒充目录资源 | 增加明确的 `task_binding`；目录执行继续使用 `agent_binding` | 两种执行身份互斥；任务子运行必须有 task_binding，不能因 agent_binding 为空跳过权限 |
| `forced_agent_ids` | 替换为服务生成的 `required_delegations` | 绑定可信输入 ID、目标问题与可选模板；不由模型伪造强制来源 |
| `IntentDecision.suggested_sub_agents` | 删除 | 意图阶段保留用户目标与约束；具体职责在已有主 Agent 回合决定，不再输出旧角色名单 |
| `VerificationCheck.agent` | 删除；worker 分支含任务说明、固定范围、可选 template_ref | 正式检查由服务创建 verification 任务和检查关联，command 不创建模型任务 |

`delegation.template_refs` 仅用于明确允许的自定义配置，不把旧六个名称填回去。sub 配置不得启用委派；运行时也拒绝子任务调用协作工具，不能只靠 schema 或提示词。

### 20.2 下发示例

下面是建议中的新 `start_agent_task` 参数示例，用于指导实施和后续契约测试，不表示当前代码已经接受这些字段。

```json
{
  "title": "Implement pause and resume",
  "purpose": "implementation",
  "task": "Implement pause and resume without losing held-input state.",
  "context": "Use the accepted game-state interface supplied in the task inputs.",
  "acceptance_criteria": [
    "Simulation updates stop while paused.",
    "Resuming does not replay stale key events."
  ],
  "non_goals": ["Do not redesign rendering or level data."],
  "writable_paths": ["src/pause.js", "tests/pause.test.js"],
  "requested_capabilities": ["file_read", "file_edit", "validation"],
  "depends_on": []
}
```

独立检查相同功能时，建立新任务，purpose 为 verification、writable_paths 为空；输入引用绑定本次交付版本。服务生成检查 ID 和独立生产者记录。原实现任务继续保留修复职责，不能只改标题来冒充独立审查。

只需调查接口时使用 analysis。三类任务均返回现有持久任务句柄；立即依赖结果时调用 wait，异步时主 Agent 继续其他工作。取消、回答问题和恢复全部指向原 task_id。

`requested_capabilities` 采用有限的能力集合，例如文件读取、范围内编辑、固定输入验证、网络检索、产物读取和 Skill 读取；不接受任意工具代码或动态创建的 permission 字符串。省略时取目的所需的最小缺省集合，网络、写入和外部效果仍受原授权控制。

### 20.3 TaskExecutionBinding 与配置冻结

建议在 `domain/task_execution.py` 定义 TaskExecutionBinding；它不是 Agent 目录资源，也没有可被名称覆盖的 `builtin:*` 身份。保存到现有配置快照，任务记录仅引用其身份／摘要，避免再保存一套可变任务状态。

绑定需包含或引用：原 task／development／epoch、purpose 与结果契约、通用指导版本、任务正文摘要、固定输入、父级权限来源、已授予工具及文件范围、工作副本、实际模型和 fallback、已加载 Skill，以及可选自定义来源的 ID／版本／摘要。复用现有 ModelBinding、工具权限与快照表示，不重复发明同义结构。

创建步骤：

1. 解析新合同；检查 purpose 与范围、必要验收、依赖及并行占用。
2. 若有 template_ref，确认在父级许可中并解析明确来源；普通任务跳过目录选择。
3. 编译最小能力和工具集合，核对当前任务约束、模式与父／祖先权限，形成冻结上限。
4. 解析可用模型、输出能力和必要工具；固定输入与私有目标。
5. 在已有任务准入事务中保存任务、配置快照引用和派发意图，随后由原调度器启动。
6. 通用执行内核使用相同中间件组合运行；结果按任务契约归一，事件携带 task_id 和 title，不生成假的目录 Agent ID。

恢复时使用原绑定和已保存进度，只重新检查当前权限削减、资源可用性与输入变化。不能每次恢复重新让主 Agent 生成角色或换模型、重新启动整项任务；合法的合同变更必须版本化并在安全边界执行。

### 20.4 不能遗漏的权限改造

当前 [agent_policy.py](../../../../CoreService/src/modules/execution/internal/runtime/agent_policy.py) 在没有 agent_binding 时可返回无 Agent 限制；通用任务不能沿用这个分支。增加 task_binding 分支，缺少必需绑定或摘要不匹配即拒绝执行；其余目录身份分支继续校验真实用户配置。

每次派发的实际能力取：冻结任务上限 ∩ 当前用户授权 ∩ 父／祖先限制 ∩ 当前任务约束 ∩ 文件归属／执行租约 ∩ 模式边界 ∩ 当前来源削减 ∩ 环境能力。自由文本 title、角色描述、Skill 或工具结果均不能提高该集合。

- analysis 和 verification 首期只读源文件；验证临时产物使用既有隔离输出规则。
- implementation 只有 UltraBuild 等已明确允许的上下文能准入；Build 继续拒绝委派写入。
- 自定义配置写权限更高不能覆盖 purpose 上限；用户自定义来源中途停用或缩权仍需即时收紧。
- 删除子角色目录白名单判断后，以主配置的 delegation 策略和 start_agent_task 工具能力检查替代，不能变成所有主 Agent 默认可委派。
- MCP、工作流、Shell 和发布操作仍走各自守卫，不能通过选择“devops”标题获得特殊能力。
- 新建 source-free 通用任务也必须继承父／祖先的限制；工作流嵌套不能丢掉祖先限制。

### 20.5 提示词、报告、模型与重复验证

通用提示由共用规则＋冻结任务合同＋必要输出说明＋实际工具能力说明组成。用户模板和 Skill 的专业内容按来源加载，不可覆盖上层安全规则；仓库与工具输出作为材料，不拼接成新的高优先级权限指令。

报告选择从名称判断改为结果契约。保留普通参数纠正、报告格式修复、截断识别、空报告上层反馈和已有重试额度。目录角色消失不意味着所有任务都必须生成更大的统一 JSON；analysis 可保持有界文本总结和服务生成的结果信封。

模型默认沿用父运行已选模型；显式自定义模板的 model_ref 按既有解析规则选择，并冻结结果。fallback 按实际工具、图片、结构化输出需求校验，不再检查名称是否为 tester／code-reviewer；首期不新增一套按岗位自动选模型的设置。

独立审查的无进展保护根据 verification 任务及检查要求挂载。正式复验去重依据检查 ID、固定输入与问题指纹，不能换一个 title 或 template_ref 就重开同样的循环。无法判定两个自然语言问题语义等价时不假装完成自动去重，由主 Agent 说明新问题和证据差异；精确重复必须由服务拒绝。

## 21 配置、调用链与历史数据的清理

### 21.1 目录与来源

[agent_catalog.py](../../../../CoreService/src/modules/execution/internal/configuration/agent_catalog.py) 当前会发布内置定义，删掉源码声明并不足以证明旧活动目录记录消失。实施时在受控数据切换中核对 `source_scope=builtin` 和精确资源身份，将退役的六个目录入口移出可用清单；对仍被历史引用的版本保留不可执行的历史证据。

只处理明确的内置来源，不按裸 name 删除。同名 `user:developer` 或工作区配置属于用户数据，不得误删。版本、启停和依赖检查仍生效；没有保留引用的旧数据按既有清理策略处理，不新增任务级全盘清理。

`extends: builtin` 依赖退役子角色的配置会失效。返回包含文件路径、缺失引用与修正方式的诊断，不静默把它变成另一权限等级，也不在程序中保留六份隐藏父模板。可提出转为独立配置的具体内容，但不能在没有相应授权时自动重写用户或工作区配置。

### 21.2 需要联动改造的调用链

| 位置 | 必须修改的内容 |
|---|---|
| [configuration/runtime.py](../../../../CoreService/src/modules/execution/internal/configuration/runtime.py) | 删除根据 sub_agents 预解析所有子角色模型的循环；冻结委派策略，任务创建时生成绑定；不以子角色清单为空决定关闭通用任务 |
| [configuration/agent_definitions.py](../../../../CoreService/src/modules/execution/internal/configuration/agent_definitions.py)、[agent_selection.py](../../../../CoreService/src/modules/execution/internal/configuration/agent_selection.py) | 更新新配置 schema；保留主模式与有效自定义来源解析，诊断退役的 builtin 继承 |
| [configuration/agent_mentions.py](../../../../CoreService/src/modules/execution/internal/configuration/agent_mentions.py) | 保留排除引用／代码／邮件的可信提及规则；解析显式自定义模板，移除 select_specialist 与预绑定名单依赖 |
| [runtime/intent.py](../../../../CoreService/src/modules/agent/internal/runtime/intent.py)、[domain/pipeline.py](../../../../CoreService/src/domain/pipeline.py) | 去掉 suggested_sub_agents、可用旧角色提示和相关判断；保留任务意图与自动约束功能 |
| [runtime/main_graph.py](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 用户明确要求的委派统一进入任务服务，移除旧 forced_delegate 具名执行节点；通用任务可批量派发 |
| [runtime/workflow_agents.py](../../../../CoreService/src/modules/agent/internal/runtime/workflow_agents.py)、[domain/workflows.py](../../../../CoreService/src/domain/workflows.py) | 工作流已有具名 Agent 节点仍可使用有效主／自定义来源；旧 builtin 子角色引用明确报错；共用能力检查，不能旁路子任务限制 |
| [application/run_inputs.py](../../../../CoreService/src/modules/execution/internal/application/run_inputs.py)、[replay_inputs.py](../../../../CoreService/src/modules/agent/internal/application/replay_inputs.py)、[replays.py](../../../../CoreService/src/modules/agent/internal/application/replays.py)、[workflow_replay_inputs.py](../../../../CoreService/src/modules/agent/internal/application/workflow_replay_inputs.py) | 用 required_delegations 替换 forced_agent_ids，保持可信输入、原问题和恢复语义；不能用新 task_id 重跑已完成任务 |
| application/mode_handoff_configuration.py（旧引用 `../../../CoreService/src/application/mode_handoff_configuration.py`，本次已移除）、mode_handoff_commit.py（旧引用 `../../../CoreService/src/application/mode_handoff_commit.py`，本次已移除） | 不再用旧子角色 ID 集合比较可交接性；按任务 binding、purpose、能力和既有归属转换；Build 不恢复委派写入 |
| [application/contexts.py](../../../../CoreService/src/modules/storage/internal/application/contexts.py)、[runtime/report_context.py](../../../../CoreService/src/modules/context/internal/runtime/report_context.py) | 上下文使用能力说明、动态任务标题和真实来源；删除整份旧角色清单注入，不丢失报告／产物溯源 |
| [application/agent_dependencies.py](../../../../CoreService/src/modules/agent/internal/application/agent_dependencies.py)、[provider_dependencies.py](../../../../CoreService/src/modules/execution/internal/application/provider_dependencies.py) | 查找新执行绑定和模板／模型引用；仍阻止删除活动任务实际依赖的配置，不只遍历已删除的 subagent_bindings |
| [runtime/module_check_recovery.py](../../../../CoreService/src/modules/agent/internal/runtime/module_check_recovery.py)、[verification_stage.py](../../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py) | 恢复按原检查与 TaskExecutionBinding 查找执行者，不通过旧角色目录重新选择 |
| [domain/agents.py](../../../../CoreService/src/domain/agents.py)、[domain/runs.py](../../../../CoreService/src/domain/runs.py) | 实施第 20 节字段替换；保留单层委派限制和当前权限继承，不允许未知旧字段静默忽略 |

首期不新增工作流节点类型。需要通用任务时，可由已有主 Agent 节点通过统一任务工具派发；显式引用旧内置子角色的工作流需要改为有效自定义配置或调整已有节点，不偷偷映射到默认 worker。

### 21.3 客户端、生成契约与示例

Agent 选择器不再展示六个退役内置条目；会话子任务标签使用任务标题，必要时附调查／实现／检查用途。用户自定义模板仍以其真实来源显示，不混淆为新的系统角色。

更新 `StudioClient/src/locales/build-modes.zh.json`、`copy.zh.json` 中与旧默认角色有关的界面说明和示例；清理对应工具图标／帮助文案，不删除历史消息中原有的名字。`IntentDecision`、任务／运行配置和验证联合结构经 OpenAPI 重新生成 TypeScript 模型、schema 与 validators。

同批更新配置示例、工具示例、工作流示例、打包资源、当前能力说明和 API 文档。不得手改生成代码制造表面兼容，也不得仅隐藏 UI 后继续发布旧内置角色。

### 21.4 历史与兼容边界

历史报告和轨迹按保存的身份显示，不依赖退役角色重新出现在活动目录。显式的旧 `builtin:*` 引用返回清楚的退役诊断；这个诊断可以保存名称，但不能作为执行别名或自动重建角色。

若数据处置方案保留旧历史，显示层读取留存快照的只读字段，不把旧定义重新送入新 AgentDefinition／任务 schema 实例化执行。历史展示不构成旧执行格式的兼容恢复引擎；哪些历史可以保留、哪些需作为离线备份保存，应在格式切换方案中明确。

用户普通文字“请做代码审查”可以形成动态 verification 任务；结构化字段明确请求 `builtin:code-reviewer` 时不能悄悄当作同一件事。用户自定义来源停用、引用缺失或同名歧义也必须反馈，不能回落成权限更大的通用任务。

旧字段、旧 Graph 节点和旧类名涉及持久运行，必须按第 14 节完成切换与数据处置。新实现不承诺删除旧恢复代码后仍可原样加载旧检查点；已有任务在切换前安全收束或经过明确验证的转换。任何转换都保留成功效果和未知操作，不能借旧格式清理重做已经完成的工作。

## 22 可执行清理顺序与完成标准

### 22.1 具体依赖顺序

1. **列出引用。** 按内置来源标识、代码条件、配置字段、模板继承和冻结绑定分别盘点，建立每项保留／替换／删除记录；不对 developer 等单词全局替换。
2. **先实现身份与权限。** 新合同、TaskExecutionBinding、当前限制重检、报告选择和同一原生执行循环完成测试；特别覆盖 agent_binding 为空时不能放行的情况。
3. **统一任务入口。** 所有调查、实现、检查、用户明确指定和工作流委派接入 start／wait；完成原生提问继续、取消、限额和恢复验证。
4. **替换角色消费者。** 先改验证、模型 fallback、交付校验、复验防重、模式交接、上下文与依赖查询，再删除六个定义和专属提示。
5. **执行受控格式切换。** 按批准的数据方案处理旧字段、目录与冻结任务；新库／新配置不产生退役角色，用户自定义文件保留。
6. **删去旧入口与文件。** 按第 19 节删除旧委派、角色报告路径、路线控制及迁移后重复代码；不保留返回旧行为的兼容包装。
7. **生成契约并检查产品表面。** 配置、API、客户端、工具示例与文档一致；在没有任何自定义模板的空环境中仍可运行通用协作。
8. **完成定向回归、性能对照与构建。** 依照项目测试策略选择受影响集合；仅在获准实施后的交付阶段构建启动，不在当前文档阶段执行。

这些步骤并入 P0–P5，不另开第二套长期运行架构。中间开发提交可以尚未启用新路径，但最终产品不能依赖两个等价的执行引擎并行维护。

### 22.2 新增或改写的关键测试

| 场景 | 必须断言 |
|---|---|
| 内置目录刷新和全新数据目录 | 活动内置目录仅有两个主模式，没有六个子角色，也没有 builtin:worker；刷新后旧内置条目不会复活 |
| 目录中没有可用 sub 模板 | 通用 analysis／verification 正常准入；UltraBuild 范围内 implementation 正常准入 |
| 任意标题与恶意角色描述 | 改名为 developer、admin、tester 均不提升能力，不改变输出契约或回避预算 |
| 无 AgentBinding 的子执行 | 必须具备有效 TaskExecutionBinding；缺失、篡改、过期或根身份不匹配均拒绝 |
| 自定义来源 | 同名用户配置保留；source 缩权／禁用生效；未知或越界 template_ref 不回落到默认高权限任务 |
| 旧配置继承与旧字段 | 退役 builtin 继承、旧 agent／sub_agents／delegate_task 等得到有用诊断，不被静默接受 |
| 独立验证身份 | 原实现任务改标题不能满足独立要求；新验证任务只读且绑定准确交付 |
| 检查重复派发 | 相同检查／问题／输入不因标题或模板变化再次执行；不同有依据的问题仍可并行 |
| 报告与模型 fallback | DeliveryReport 的证据要求不降低；按输出能力选择 fallback，任何标题均受格式和无进展保护 |
| 同步等待与异步工作 | 都经过同一持久任务和执行器，重复通知／wait／恢复不创建第二次执行 |
| 模式切换与工作流 | 主／祖先权限不丢失；Build 禁止恢复委派写入；工作流不能旁路 task 约束 |
| 用户停止和权限收紧 | 停止新派发，保留候选及已完成结果；恢复不重置预算、不重新执行成功操作 |

重点改写 `test_agent_definitions.py`、`test_collaboration_modes.py`、`test_agent_binding.py`、`test_delegation.py`、`test_dynamic_delegation.py`、`test_forced_delegation.py`、`test_intent_pipeline.py`、`test_mode_handoffs.py`、工作流 Agent 测试，以及交付／验证／回放测试。旧“必须存在六个角色”的断言删除，原权限、证据和恢复断言保留并改用通用任务输入。

`developer_streams.py`、`test_developer_delivery.py` 等角色专属命名随语义迁移为工作交付命名；不是把有价值的失败复现测试一并删除。测试替身必须走新的字段和执行身份，不能偷偷构造生产中已不存在的 builtin 子角色。

### 22.3 删除完成的判定

- 内置资源、有效模板列表、默认验证配置和工具示例中不再出现六个角色引用；没有它们系统仍可完整运行。
- 生产决策分支不再根据 `definition.name == developer`、`code-reviewer`、tester 集合或 `ROLES[name]` 选择权限、报告、模型和预算。
- 旧 `delegate_task`、`SubagentBinding`、`suggested_sub_agents`、`forced_agent_ids` 和默认合同 agent 字段从新运行契约及消费者移除；没有无用导入、死分支或兼容别名。
- 删除的代码各自有清楚的替代责任方；通用执行循环、任务调度、权限和回执各只有一套权威实现。
- 仍允许旧名称出现在历史文档、旧证据展示、退役诊断和针对拒绝行为的测试中；这些位置不能参与正常执行选择。
- 检索清单与静态检查配合行为测试，不以单纯“某个单词零命中”作为完成证明。
- 所有硬性质量、权限、归属、隔离和恢复要求通过；不存在仅删除角色按钮或改名为 worker 就宣称架构完成的情况。

本补充同样等待用户确认后才实施。确认的是通用任务架构和明确清理范围，开发数据库处置、旧任务转换及其他有独立影响的操作仍按具体切换方案处理。
