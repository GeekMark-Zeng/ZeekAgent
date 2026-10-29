---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# DeepBuild 参考 Deep Agents 的设计评估

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

> **后续调查（2026-10-20）**：新一轮[Deep Agents 底层源码对比](../research/deepagents-source-comparison-2026-10-20.md)及[create_zeek_agent 待实施方案](../architecture/create-zeek-agent.md)基于新的唯一执行体系，不能与本文旧模式建议混用。当前方向是参考机制、独立构建，不引入 Deep Agents SDK。

状态：用户已于2026-10-11确认[最终设计](../architecture/build-modes.md)：DeepBuild由主Agent修改代码，专家只读，首版不开放可写developer；继续复用现有LangChain／LangGraph基础。下文保留评估历史，待讨论措辞不再代表当前决策状态。[v39实施说明](../../history/core-service/build-mode-evolution.md)仅记录修订前实现。

用户提出 DeepBuild 可以参考 LangChain 的 Deep Agents，不再坚持只能有一个 Agent。本文据此重新评估上一版的严格单 Agent 限制。UltraBuild 的动态协调、按任务判断是否委派，以及整个开发任务固定文件归属等已确认要求继续有效。

建议把 DeepBuild 定位为主 Agent 持续推进实现、通过上下文管理和按需专业协作完成长任务的模式；UltraBuild 侧重可拆分开发任务的动态并行。两者共享可靠性基础，区别主要在协作策略。本文中的新边界仍是建议，不是用户已经确认的实现要求。

## 一 Deep Agents 的哪些设计值得参考

Deep Agents 是围绕模型工具循环提供执行、上下文、委派和人工介入能力的运行框架，基于 LangChain 并使用 LangGraph 运行时。它支持子 Agent，因此“Deep”不能直接解释为严格单 Agent。参考它也不要求放弃现有 ReAct 式行动与观察循环。[官方概览](https://docs.langchain.com/oss/python/deepagents/overview)

| 机制 | 官方能力 | 对 DeepBuild 的借鉴建议 |
| --- | --- | --- |
| 任务规划 | 可选的结构化任务清单 | 长任务维护目标、依赖和完成证据；小任务直接执行，不强制独立 Plan 阶段 |
| 内容归档 | 大段工具输入与输出可转为文件引用 | 优先使用已有不可变产物，保留版本和检索入口，避免重复带入过期文件全文 |
| 上下文压缩 | 历史摘要与原始记录保留 | 保留用户约束、失败证据和未完成项，不能只留下“已经做过”的无依据摘要 |
| 按需加载知识 | Skills 渐进加载，Memory 提供持久上下文 | 只装载当前任务需要的规则与技能；项目事实须带来源与版本 |
| 子 Agent | 独立处理子任务并返回精简结果 | 将高信息量调查、独立审查等工作隔离，避免主会话承载所有工具细节 |

当前官方文档将任务清单列为可选能力，并说明从 v0.7 起需显式启用；不能把早期版本的默认行为当作永久设计。内容归档和摘要的阈值也不能不经测量直接照搬。[任务规划](https://docs.langchain.com/oss/python/deepagents/overview#task-planning)、[上下文工程](https://docs.langchain.com/oss/python/deepagents/context-engineering)

## 二 建议如何区分 DeepBuild 与 UltraBuild

| 方面 | DeepBuild 候选方案 | UltraBuild 已确认方向 |
| --- | --- | --- |
| 主要执行方式 | 主 Agent 保持连续实施路线，按需调用辅助任务 | 主 Agent 拆分就绪任务，动态协调多个开发分支 |
| 使用子 Agent 的主要理由 | 隔离大量中间信息、补充专业能力、取得独立证据 | 缩短独立开发任务的串行等待，同时隔离上下文 |
| 开发工作 | 默认由主 Agent 实施，可考虑一次委派一个完整实现子任务 | 多个 developer 可按互斥文件范围同时实施 |
| 并行范围 | 独立工具和只读调查可以并行；候选边界是不同时开展多个源码修改分支 | 在依赖、权限和资源允许时并行开发，并及时处理完成或阻塞事件 |
| 适用情况 | 强耦合问题、逐步定位根因、需要连续掌握实现细节 | 接口可明确、文件可分开、工作量足以抵消协调成本 |
| 验证要求 | 真实测试；必要时可以请独立 tester 或 reviewer | 真实测试与整合验证；必要时独立测试或审查 |

这不是 Deep Agents 官方对两种模式的划分，而是针对 ZeekAgent 的产品建议。上下文治理、可靠工具、测试证据和权限保护应当成为两种模式的公共能力，不能只给 DeepBuild。

如果最终希望两种模式具有完全相同的开发并行、调度与预算策略，那么保留两个名称的价值有限；更适合统一模式，再提供协作策略配置。当前保留两种模式的前提，是它们确实体现可解释的执行取舍。

## 三 DeepBuild 什么时候使用子 Agent

主 Agent先确认某项工作是否值得单独承接。适合的例子包括：调查一组大量文件、核验不熟悉的库、定位独立疑点、运行隔离测试并解释失败、审查固定版本的差异。

以下情况不委派：一两次工具调用即可解决、必须持续依赖主 Agent刚产生的每个中间结论、子任务输入难以描述清楚，或交接成本大于收益。该取舍也符合官方关于避免简单任务和过高交接成本的建议。[子 Agent 使用场景](https://docs.langchain.com/oss/python/deepagents/subagents#why-use-subagents)

建议首版规则：

1. 主 Agent默认负责产品代码和测试代码的修改。
2. researcher、tester、reviewer 等辅助任务默认读取固定版本，验证通过隔离执行器完成；不能因为名为 tester 就获得整个工作区写权限。
3. 辅助任务返回结论、来源、适用版本、未解决问题和可核验回执，主 Agent按需读取细节。报告精简不能变成丢失证据。
4. 是否允许 developer 承担一个完整实现子任务，作为待确认选项。若允许，建议该子任务写入期间暂停主 Agent的产品代码修改，保留一条实施路线。
5. 子任务只有在能够改变下一步决策、补齐检查或消除重要不确定性时才启动，不固定执行“调查、架构、实现、测试、审查”五个 Agent的流水线。

源码的修改与工具日志、临时输出、报告产物需要分别管理。只读辅助任务可以产生服务管理的报告，不因此获得修改仓库文件的权限。

如果有必要并行实施多个模块，建议明确使用 UltraBuild，而不是让 DeepBuild 的实际行为悄悄变成同样的并行开发策略。具体边界尚待用户确认。

## 四 上下文与状态如何保持连续

默认传递独立任务输入：相关用户要求、适用规则、读取版本、目标、验收条件和证据引用。主 Agent的完整历史不自动复制给每个子 Agent；子 Agent的中间工具日志也不自动写回主会话。

Deep Agents 当前同时支持默认的隔离上下文与继承父历史的 fork 模式。我们的默认建议仍是隔离输入；只有任务确实依赖先前交互细节、且可说明必要性时，才评估是否需要更多历史。[子 Agent 配置与 fork](https://docs.langchain.com/oss/python/deepagents/subagents#forked-subagents)

主 Agent维护精简任务记录，包括当前假设、已排除原因、接口、文件版本、验证证据与未完成事项。摘要、长期记忆、任务状态和外部材料分别标识，未经验证的猜测不能自动进入持久项目事实。

同一任务的恢复仍沿用原身份和文件归属。官方同步子 Agent通常是一次委派、完成后返回结果，不能直接用重新启动一个同名实例来满足我们“原子 Agent继续修复”的要求。恢复、历史归属与在途写入核对必须接入自己的运行契约。[同步子 Agent](https://docs.langchain.com/oss/python/deepagents/subagents)、[协作详细设计](developer-collaboration.md)

## 五 UltraBuild 也可以参考官方异步机制

当前官方提供的异步子 Agent可在启动后立即返回任务标识，允许主 Agent继续工作，并支持查询、追加指令和取消。它通过 Agent Protocol 兼容服务运行，可自托管，不意味着必须改用云端服务。[异步子 Agent](https://docs.langchain.com/oss/python/deepagents/async-subagents)

这与已确认的 UltraBuild 动态协调方向相符。可以研究复用其任务控制语义，但还要核对本地服务的生命周期、事件等待、唯一协调权、取消收束和检查点恢复。

官方支持异步执行不等于已经满足 ZeekAgent 的固定文件归属、共享稳定快照、用户外部修改保护及重复事件处理要求。普通同步委派也不等同于异步协调，不能仅把工具函数改为异步函数就宣称完成。

## 六 参考设计与直接接入 SDK 的取舍

仓库当前使用 `langchain.agents.create_agent` 与 LangGraph，已有产物归档、上下文压缩、委派和验证证据机制；项目依赖清单未直接声明 `deepagents`。因此需要先比较具体差距，不能假设所有能力都缺失。

| 路线 | 收益 | 主要代价 | 当前建议 |
| --- | --- | --- | --- |
| 在现有框架中借鉴设计 | 保留已有运行、权限和证据契约，容易逐项评估 | 需要自己维护行为策略与适配 | 先作为设计基线 |
| 复用部分中间件或子图 | 可能减少通用能力的重复实现 | 需要检查工具重名、状态、事件、版本和压缩顺序 | 对确有差距的部分单独评估 |
| 直接将主图换为 `create_deep_agent` | 获得官方组合好的能力 | 文件工具、默认子 Agent、摘要、审批、恢复和 UI 事件均需适配 | 暂不直接确定，先完成兼容性验证 |

尤其不能并行启用两套互不知情的摘要或委派机制。应为每一项行为明确由哪一层管理，并保留真实 Agent身份、上下文归属和用量统计。

官方文件权限规则主要作用于内置文件工具，文档另行说明了沙箱命令边界；这些规则不能直接替代我们对任意 Shell、固定文件归属和实际写入前置条件的要求。接入时还须保留现有摘要匹配、授权交集和未知效果核对。[文件权限说明](https://docs.langchain.com/oss/python/deepagents/overview#filesystem-permissions)

本节本地依据：[依赖清单](../../../../CoreService/pyproject.toml)、[主执行图](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py)、[上下文压缩](../../../../CoreService/src/modules/context/internal/runtime/context_compression_middleware.py)、[原生摘要适配](../../../../CoreService/src/modules/context/internal/runtime/native_summary.py)、[验证证据复用](../../../../CoreService/src/modules/agent/internal/runtime/verification_reuse.py)。

## 七 如何检验是否真的更快

前次49分钟运行的分析显示，模型调用阶段累计约占活动时间89.8%，主 Agent发起90次模型请求，tester发起45次。该证据不支持直接把主要耗时归因于文件读写，也不能证明换一个框架或加入更多 Agent便会提速。[本地运行分析](../../history/core-service/build-efficiency.md)

优先验证三类收益：减少串行决策与无效往返；避免主 Agent重复承载子任务的中间上下文；让已取得且仍有效的验证证据被复用。压缩、委派和摘要自身都会引入开销，应计入结果。

对照使用相同任务、起始代码、模型、推理设置和验收要求，比较现有 Build、DeepBuild 候选策略和 UltraBuild。记录完成耗时、模型请求数、主／子输入输出 Token、委派与协调等待、重复动作、返工及最终缺陷表现，保留失败与超时样本。不能通过减少必要检查或改变模型配置制造表面提速。

## 八 待讨论的决定

1. 是否将 DeepBuild 改为“主 Agent持续实施，加按需专业协作”，取代原先的严格单 Agent定义。
2. 首版是否允许一个 developer 串行承担完整实现子任务，还是先由主 Agent统一修改产品代码。
3. 是否采用公共执行基础加两套协作策略，并先借鉴设计、再评估 SDK 组件复用。

确认这些边界后，再统一重写[两种模式总览](../architecture/build-modes.md)中的验证、切换、配置和 UI 语义。本文不直接修改运行模式、依赖或任何应用代码。
