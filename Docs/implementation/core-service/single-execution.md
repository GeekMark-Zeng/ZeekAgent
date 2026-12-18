---
status: current
reviewed: 2026-12-18
---

# 工作区执行内核与策略冻结

本说明对应[工作区执行设计](../../design/architecture/agent-execution.md)。任务共享权限、质量门禁与恢复规则。[执行辅助策略](../../design/architecture/adaptive-harness.md)逐任务冻结。

同一会话中的不同任务按 Development 关联的执行段投影主对话。返回旧任务先本地检索目标及原始用户证据，复用已有关系判断；原始需求和可追溯的设计讨论能够在上下文压缩后恢复。当前实现、安全边界及性能取舍见[任务历史检索与原文恢复](task-history-recall.md)。

运行内 `steer` 由当前主模型在既有意图处理调用中理解并自然回应；客户端不生成固定确认。重大变更保存完整当前目标、被取代决策和验收修订，旧任务及依赖必须修订或撤销后才能进入交付。实现和恢复边界见[理解与目标修订](steering-revision.md)。

## 主 Agent 与配置冻结

每次发现 Agent 定义时先读取[来源层版本](../../../CoreService/src/modules/storage/internal/persistence/agent_sources.py)，再由工作线程读取 YAML 并计算变更。无变更时只读复查目录、待完成的来源写入和版本。有变更时在同一个写事务内复核这些条件，按版本发布定义、历史版本与事件。如果期间有别的写入提交，丢弃本次扫描并重新读取，连续三次冲突后返回可重试的 409。已删除定义也参与版本比较，避免过期扫描恢复已撤回的工具。[回归用例](../../../CoreService/tests/application/test_agent_catalog.py)覆盖扫描和撤权交错，以及独立写入未结束时的只读发现。

在独立测试库中放入 40 个用户 Agent 和一个内置 Agent，预热后连续读取 15 次相同清单。调整前共执行 675 条 SELECT 并进入 15 次写事务，调整后执行 60 条 SELECT，无写事务。单次中位耗时由 103.48 ms 降至 87.13 ms。每次依然读取本地文件，生效权限不跨调用缓存。

| 职责 | 源码入口 | 当前实现 |
|---|---|---|
| 内置主 Agent | `CoreService/src/builtin/agents.py` | `definitions()` 仅返回 `zeekagent`，保留协调、模块交付、验证、文件及工作流工具 |
| 执行提示 | [prompt_composer.py](../../../CoreService/src/modules/agent/internal/runtime/prompt_composer.py) | 按冻结策略精简内置执行指导，保留用户编写的 Agent 指令和项目规则。无策略的旧任务继续使用原提示词 |
| 共享职责指导 | `CoreService/src/builtin/coding_prompts.py` | 主 Agent、通用任务和验证提示词按职责组织 |
| 解析当前主 Agent | `CoreService/src/modules/execution/internal/configuration/runtime.py` | 会话固定解析 `zeekagent`，保留同名声明解析和来源身份冻结 |
| 冻结运行输入 | [RunConfiguration](../../../CoreService/src/domain/runs.py) | 保留模型绑定、权限、工具、任务身份、快照及可选的 `harness`。历史配置缺省时按原语义恢复 |
| 新会话和运行接收 | [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py)、[runs.py](../../../CoreService/src/modules/agent/internal/application/runs.py) | 按新任务或跟进关系解析策略，在事务内接收输入和确认任务身份 |

内部现有的 `task_scope_required` 表示当前执行是否需要任务身份及归属边界，它不是可选择模式。普通会话启用此边界。独立工作流先通过 `conversation=False` 解析节点权限，再由 `WorkflowRunService` 根据节点是否声明任务协调工具接入任务服务。会话调用的工作流继续继承父级约束。

需要模型的接收过程会先检查主模型、意图模型及包装依赖中的显式凭据引用。缺失、撤销或用途／工作区不匹配的记录在创建会话和运行前被拒绝，返回配置指引；不解密秘密、不发送试探请求、不自动替换模型。实际调用继续重新检查凭据，配置预检不能代替运行时权限和撤销检查。可选备用及延后使用的摘要／记忆模型维持各自实际调用时的校验。

明确声明协调工具的工作流主节点可调用原任务服务；`workflow_coordination_allowed()` 只识别运行时设置的工作流主节点身份，拒绝已有委派任务身份。此例外仅覆盖协调工具，不允许 Shell、任意写入或嵌套工作流绕过隔离；工作节点仍不能再次委派，节点与祖先的权限交集仍执行。

### 模型输入采集与取消

[ModelRegistration](../../../CoreService/src/modules/storage/internal/application/model_registration.py) 在取得写锁前读取不可变配置和调用归属。采集输入时取消请求仍可以进入服务。落库前再次核对运行、调用、代次、配置和当前子任务绑定。正常注册的尝试、上下文、消息流在同一事务提交，任何一项失败都会一起回滚。只有收到提交回执的调用才交给流式结果清理器。

采集阶段被取消时，只为匹配的活动调用登记一次取消结果，不开放新调度权、不写出半条消息、不发送模型请求。已经登记的调用由原来的结束流程处理，迟到的取消不改写其他代次和已存在的尝试。[取消请求回归](../../../CoreService/tests/api/test_memory_context.py)在阻塞采集时检查取消能否独立完成，[原子性回归](../../../CoreService/tests/runtime/test_model_observer_responsiveness.py)检查失败回滚、晚到取消和代次隔离。

## 任务的模式归属

新任务接受 `harness_mode`，取值为 `standard` 或 `sim`。显式工作区草稿高于工作区覆盖，工作区高于用户默认，最终回落到标准。设置写入独立字段，`reset_fields: ["harness_mode"]` 只清理工作区覆盖。Studio 的 HyperAgent 新请求不指定模式，目标下各工作区首次接单时分别解析。服务保留对既有 API 显式请求、待确定的旧提交和冻结目标的兼容。权限上限、执行环境和验收策略有各自的来源。

Development 首次接收时冻结 `HarnessPolicy`。新标准任务采用版本 1，新极简任务采用版本 2。同一事务写入 Run 配置快照和实际模式来源。任务关系判定为继续时，以原 Development 覆盖预解析结果。新任务回执的 `harness_selection_applied` 表明已经消费明确选择。旧任务缺少策略时保留原序列化形式和执行逻辑，版本 1 的极简任务按原策略恢复。未知版本拒绝加载。

极简版本 2 在确定任务关系之后、接收追加指令之前分别检查显式模板请求。[工单工具](../../../CoreService/src/modules/agent/internal/runtime/agent_task_tools.py)跳过协作工具注册，并在启动时拒绝模型发出的委派。服务端按原条件创建只读独立检查，检查身份、读取范围、快照和实时权限继续生效。开发、修复阶段不再逐次取开发子任务事件，结算和恢复仍检查未结束、结果未知和文件归属。

本机服务启动环境变量 `ZEEK_HARNESS_DISABLED` 可用逗号分隔关闭 `sim_harness`、`compact_prompts`、`dynamic_tools`、`working_context`、`resource_feedback`、`automatic_evidence_binding`、`simplified_execution`。开关冻结到新任务，旧任务只按自己的快照继续。关闭 Sim 时，设置接口返回可用模式，继承默认改用标准，显式选择 Sim 的新任务被拒绝。

## 缩短明确请求的路径

新极简任务允许直接处理“新建一个文档并写入指定短文本”的完整单句。只接受指定的相对路径、文档扩展名及成对引号内的简单字面内容。服务在首次输入上保留原句作为必需的文档验收项。项目指令、敏感文件、追加限制及组合任务仍走完整判断，文件工具仍检查创建、覆盖和写入范围。见[直接路径测试](../../../CoreService/tests/runtime/test_direct_intent.py)。

这类文档走正式验收时，主任务与独立复核都会[核对当前文件](../../../CoreService/src/modules/agent/internal/runtime/verification_inspections.py)。服务从冻结的用户要求提取路径和正文，比较固定快照中的文件摘要。允许 UTF-8 的字节顺序标记和末尾一个 LF 或 CRLF，其他文字、空格和换行都必须匹配。每个通过结论还要有对应文件的当次读取证据。看过其他文件、只执行过写入都不能证明正文正确。独立复核可以使用服务完整展示的当前文件差异，避免重复读取。自由撰写的文档仍按用户要求和实际观察判断。

自动意图策略下，内置主 Agent 对“解释上一条回复”等限定问句可直接对话。标准和极简模式都能识别首次明确的单文件读取。极简模式还识别限定的自我介绍问题、两份指定文本文件的简单比较和单处静态文案替换。问答收窄当轮能力，文件解读只保留已获准的读取与上下文操作。文案替换按原句冻结验收要求，网页变更保留渲染核对。多段要求、附图、范围变化、委托、显式复核、工作流和 Goal 沿用各自流程。意图短路径无权改变项目检查、审批和真实变更复核。通过检查的有效主答复仍由原交付授权与发布去重路径处理。

进入修复时，[修复执行器](../../../CoreService/src/modules/agent/internal/runtime/repair.py)将当前缺口和受控证据交给本次修复的[消息装配](../../../CoreService/src/modules/agent/internal/runtime/conversation_guidance.py)。每次模型请求保留同一份复核依据，报告仍标为不可信数据。工具交换后重新整理历史不会清掉依据，也不会把它复制成用户消息。新一轮修复重新取得适用的报告。

极简模式下，为支持回读的主任务生成[修复输入](../../../CoreService/src/modules/agent/internal/runtime/verification_handoff.py)时，保留未通过项原文、失败原因和影响范围，已通过项只列出要求、依赖和现有回执标识。带有过期或复核执行故障标记的记录完整保留。原报告至少 2,048 个字符、精简后能腾出超过 512 个字符且具备读取能力时，使用受控的 `task_history` 产物保存完整输入。仅同一运行、同一代次的主执行可读取。归档不会产生新证据。见[实际读回与修复回归](../../../CoreService/tests/runtime/test_repair_history_boundary.py)。

工具执行较长时，每八轮或高占用时每三轮，可在已完成工具回合末端附一条临时资源读数。读数按当前容量决定能否容纳，显示时间、输入和输出、可用的缓存数据及可整理量。子任务只能看到自己的累计用量。它不进入检查点、消息历史或后续请求前缀，不要求模型汇报，不调整输出上限、推理或验收要求。

`GET /api/v1/runs/{run_id}/metrics` 在当前可见任务的同一数据库快照内按尝试去重，分别统计主子任务与用途，连同失败尝试保留。最后一次主执行请求单独统计，有实现请求时不以收尾短请求替换它。读取既有记录，不存储请求正文。已清空上下文的会话不引用原任务的明细。缺失计数保持未知。

## 命令参数错误的恢复

`run_shell` 和 `run_validation` 共用 `domain/processes.py` 的命令校验。直接执行使用 `program` 和仅含参数的 `argv`；Shell 文本使用 `command`，两者互斥。只提供 `argv` 时明确反馈 `Missing execution target` 并给出有效示例，同时提供两种执行方式则报告互斥冲突。错误不会启动进程，服务不从参数猜测程序，不自动改写命令。模型纠正后继续原工具流程，已完成效果及检查点身份保持原样，诊断仍省略原始参数值。

## 主图与后台任务

[RunDriver](../../../CoreService/src/modules/agent/internal/runtime/driver.py) 持有运行代次，处理引导、重试、等待和最终状态。只有本次执行自己应用了输入，才能接管下一代。旧执行迟到时不能调用模型、确认或结束新一代。[ZeekAgent](../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) 提供会话与工作流共用的完整图，[agent_execution.py](../../../CoreService/src/modules/agent/internal/runtime/agent_execution.py) 绑定每次调用的上下文、意图、执行、验证、修复和答复。

普通任务和独立工作流使用同一个 [GraphIteration](../../../CoreService/src/modules/agent/internal/runtime/graph_iteration.py)。它在资源准备前启动监控，在启动图和接入事件流时再次检查停止信号。监控失联时主动停止模型和进程，将任务交给恢复流程。正常完成只读取一次当前线程的根检查点，检查运行标识、配置摘要和代次后再确认。重放输入指定的历史检查点不会被当成本次输出。清理某项资源失败时，后续的检查点确认和执行记录收尾仍要继续，并保留首个可公开的诊断。

[ExecutionJournal](../../../CoreService/src/modules/storage/internal/application/execution.py) 把主调用与图尝试的创建放入同一个事务。收尾时，图尝试、主调用状态和本次恢复记录的消费同样一起提交。只有等待子任务时，才保留主调用跨图尝试继续执行。普通任务和工作流保留各自的准备与输出处理。独立工作流和嵌套工作流在执行时都复查版本归属、当前启用状态和工作区范围，输出按实际运行、调用和尝试归属写入会话。

首轮普通会话的可信意图分析可以在资源准备期间预备，图内 intent 节点仍负责重新核对并正式接纳任务约束；后续轮次、引导、工作流、子任务及恢复保持原语义。后备模型改为有需要时才初始化，普通队列同样排除仍归现有 worker 持有的运行。条件、回执恢复和启动耗时拆分以[完整交付效率](agent-efficiency.md#启动等待与安全并行准备)为准；阶段节点和质量门禁没有移除。

主图使用 LangGraph 的状态、检查点、中断和继续机制；后台任务由 `agent_task_scheduler.py`、`agent_task_coordinator.py`、`agent_task_tools.py` 运行。用户提问、权限确认或子任务等待仍保存到各自原生恢复边界，不新建一个“切换目标运行”。

子任务可以跨轮恢复。任务表的创建运行标识保留给原始请求去重，任务快照中的运行标识跟随当前执行。通知、取消、模型上下文、执行名额、效果核对和验收证据使用实际执行归属。验收同时核对开发任务、代次、调用状态与任务身份，恢复不授予其他开发任务的证据。工作流节点的事件读取先按父调用筛选，再截取页面。读取前确定游标上界，读取期间到达的消息留给下一页。处理通知期间收到新信号时，当前协调完成就继续处理，不等空闲计时器。[归属回归](../../../CoreService/tests/runtime/test_task_routing.py) · [节点范围回归](../../../CoreService/tests/runtime/test_task_status_page.py)

修复指令标记为内部 `verification_repair` 上下文，不能冒充新的用户输入。最终答复的 `FinalResponseContext` 去除这类已经消费的修复指令、旧失败报告和所交接检查源码，保留真实用户要求、记忆及最新交付与质量结论。它只改变最终模型的输入视图，不删除执行日志或检查点；修复指令在首次消费前仍按现有上下文保护规则完整保留。

最终摘要启动指令另标记为 `final_response`。在最终模型输入视图中，服务指令与最近交付、验收结论放入明确标注来源的系统上下文，结论正文只作为数据；真实用户消息继续保留在用户角色中，避免英文服务指令被误认成用户改用英语的新请求。最终调用仍不提供执行工具，不增加模型请求，也不更改原始消息或恢复状态。

主执行和修复通过 [agent/runtime/conversation_guidance.py](../../../CoreService/src/modules/agent/internal/runtime/conversation_guidance.py) 共用沟通规则：进度、修复说明和最终答复沿用实际用户的对话语言，只有用户明确要求才切换；英文服务指令、工具输出及代码／注释／产品界面语言要求都不改变答复语言。进度使用简短自然的对话，连接当前已做的事、证据与接下来要核对的行为，不写内部交接报告、归属台账或提前重复最终交付清单。修复开始时接着上一条进度说明实际发现的问题与调整方向，修复后说明接下来的复验，不宣称整项任务完成，不询问是否继续已经安排的验收；真实阻塞与必要限制仍须明确。

主执行、修复和最终答复使用轻量回复上下文中间件，在动态项目上下文之后、现有容量检查之前追加本次回复约束。明确区分用户对英文源码的要求和对话语言要求，实现及修复调用明确属于中途进展；正式最终答复不带此中途约束。规则参与真实容量计算，不积累到原历史，不影响工具和任务合同；不对内部正式验收报告强加用户口吻。

用户要求“完成后说明”某些交付事项，不表示实现调用即可当作整项任务结束。实现和修复的无工具返回是交给流程的事实结果；提交完整主验证证据时可以起草交付说明，但必须取得交付授权后才发布。独立检查仍有后续最终答复调用。必要阻塞或审批仍通过原工具和中断机制立即处理，每个阶段使用同一个用户视角，不展示归属台账或固定进度句子。

这里的交接要求实际返回正文或其他有效结果，不能仅凭模型请求成功、流结束或思考块结束推断实现完成。只有思考／空白的响应先经过[模型结果完整性检查](provider-runtime.md#执行模型和发现候选)及一次有界纠正，仍无有效输出则保留进度并明确失败，不提前启动验收或最终回答。

不再追加英文 `progress_reply` 模拟用户请求。旧检查点中的此类服务标记只在模型输入投影中移除；真实用户消息原样保留。内部 `verification_repair` 指令和引用证据放入明确标注用途的系统上下文，避免占据最后一个用户角色位置。共享对话语言指导和实际阶段状态仍参与原有容量计算，不追加翻译或润色模型。

中途只描述当前最有力的局部证据和下一项检查，即使局部工作真实完成也不以完成宣告开场；最终答复才说明整体交付。目的是连贯说明正在推进的事情，而不是给每个内部阶段写一次结案报告。

DeepSeek 的原生适配将系统文本块完整合并为该接口要求的字符串，保持段落顺序；非文本系统块拒绝发送，用户图片与助手工具历史保留原生处理。实际 HTTP 回归覆盖所有系统段，而不仅检查核心模型输入中出现过规则。

服务验收汇总保留原正文、状态和引用，作为最终模型的证据并在轨迹中可查，不作为额外用户回答。自然进度沿用用户语言，不通过关键词替换制造阶段状态；任务结束后的客户端折叠见[交付展示](../studio-client/execution-delivery.md)。

## 阶段状态与交付门禁

### 先接收跟进，再申请复核

一次工作区跟进有两个持久化时刻。HyperAgent 先把指令排给原工单，运行到安全边界时才会把这条指令写成工作区输入。过去主图只看第二种记录。两者之间如果模型恰好交回结果，应用就会为旧要求创建复核任务。子任务读到已排队的指令后中止，普通模式的两个独立复核名额已经用掉一个。

现在主图、工具和已保存答复的发布都使用 [read_input_boundary](../../../CoreService/src/modules/storage/internal/persistence/run_repository.py)。它按会话和工作区可见性检查运行版本、代次和状态，并区分原生输入、可送达的工单指令及主任务可接受的接管。已暂停、授权过期和其他收件人的指令继续由原有投递规则处理。子任务不能接管主运行。真正消费输入时仍要在原工作区范围锁下核对授权、接收模型和输入格式。

在准备验收材料期间仍可能收到跟进。服务在申请复核的写事务内再次读取输入状态，在分配名额前让主运行先处理新指令。已启动的复核继续计数，普通模式上限仍为两次。复核者没有读到所需资料时，验收保持受阻。可复查[工单跟进与计数](../../../CoreService/tests/api/test_hyperagent_directed_inputs.py)、[原生输入与代次](../../../CoreService/tests/persistence/test_runs.py)和[接管归属](../../../CoreService/tests/api/test_hyperagent_live_adoptions.py)。

### 交付阶段与授权

[agent/runtime/delivery_stage.py](../../../CoreService/src/modules/agent/internal/runtime/delivery_stage.py) 定义工作阶段和交付授权。共享完整图的执行、验证、`prepare_response`、答复／原答复提交、`conclude` 节点负责真实状态转移；修复调用明确使用 `repair` 阶段。主执行和最终答复仍由同一主 Agent 承担职责，不增加内置角色、模式或协调模型。

验证执行者按实际风险与证据选择，不是每轮必启子 Agent；已有配置检查、敏感变更和明确独立审查要求保持约束。工具、身份绑定及复用条件见[自适应验证](adaptive-verification.md)。当前流程为：

```text
implementation → 子任务结算 → verification
verification ↔ 原归属范围内的有界 repair
verification 明确结束 → prepare_response 签发本次交付授权
  主 Agent 验证证据通过或无适用检查 → 提交保存的原答复 → conclude
  独立验证或配置检查结束 → 原有 final_response 调用 → conclude
```

每次实际主模型调用得到服务生成的阶段数据：`stage`、`delivery_allowed`、`verification_status`、`strategy_owner=main_agent` 和下一服务边界。这些字段描述流程状态，不是强制开发步骤，也不是模型可以申请的新权限。交付授权另外绑定当前 `run_id`、`generation` 和 `config_digest`；未完成执行、子任务未结算、验证无明确结果或授权身份不符时，最终模型和结束节点返回 `delivery_not_authorized`，保留进度，不退回实现节点重做文件操作。

`ModelObserver` 在原生调用开始时冻结本次输出的阶段身份。`GraphEventProjection` 对实现／修复调用先确定完整原生结果属于工具活动还是终止交接：工具参数继续实时流式发布，伴随工具的文字在该次调用完成后一次性发布；无工具结果进入检查点及 `workflow_handoff` 上下文审计，不先作为已交付文本发布。没有逐 Token 的第二份长文本缓存，也没有按“已完成”等字样分类、替换正文或在客户端隐藏已发布回答。最终答复取得授权后保持原生流式输出。

[agent/runtime/delivery_publication.py](../../../CoreService/src/modules/agent/internal/runtime/delivery_publication.py) 处理没有适用检查的情况。它使用已保存的原生答复，在事务内再次核对运行及待接收输入，通过真实来源消息身份去重并提交；发布后、检查点保存前中断，再次进入同一节点不会产生第二份答复，也不调用模型或重复工具。用户明确结束的收尾继续执行原副作用核对、子任务关闭和限制说明。

原生模型已完成而外层图仍在运行时，来源消息可能仍为 streaming，仅包含已展示的思考块。同一调用、同一轮次及来源的思考内容与保存结果完全一致时，可在授权后补入答案并完成原消息，保留已展示块的身份；外层图收尾不覆盖它。已完成的思考活动继续通过来源关联发布缺失答案。不同思考、正文或来源仍视为冲突，不能用这条路径替换已发布结果。

验证成功与带限制收尾是不同结果。`VerificationStage.execute()` 明确返回 `completed` 或 `incomplete`；必要补验和审批后仍无法验证时，后者直接进入最终答复并简述未完成检查及原因，不再弹出结束询问。没有适用检查记录为 `not_applicable`，不伪造通过证据。

恢复与显式重放仍区分处理：

- 原检查点继续沿用 Run、generation、配置及工具回执，执行节点不因补交答复重跑。
- 恢复若直接进入原生模型节点，`UserDecisionMiddleware` 按本次运行时的投影身份补读已接收用户输入；不能因为旧检查点已有决定 ID 列表，就漏掉暂停期间的新引导。正常调用已执行前置钩子，不重复读取或追加同一用户消息。
- 从交付／结束阶段显式重放会建立新原生检查点分支，回到验证边界；保留已完成实现，先解析新运行尚待确认的任务约束，再核对当前证据并签发新授权。旧运行和旧检查点不被改写，旧授权不能跨运行复用。
- `steered_baseline()` 支持同一代际中的任务引导。始终核对 Run、线程、配置、图版本及已确认检查点，从其取回原始验证基线；不会把引导后的工作树误当成新基线，也不接收未来代际或其他任务的证据。

无适用检查的普通回复使用保存的原答复，不增加最终模型调用。显式重放若需要新任务约束解析或证据核对，执行原门禁所需调用。权限、精确文件归属、隔离、单工具超时、有界重试及未知结果核对始终生效。

## 自主策略和重设计后的验收

`WorkflowStageMiddleware` 在现有调用中明确策略归主 Agent 决定。共享 `STRATEGY_GUIDANCE` 允许基于证据调整实现、模块结构和协作方式；主执行与 `RepairRunner` 不再要求固定的局部补丁路径或进度模板。重设计仍使用相同受控工具，不能越过任务范围、原文件归属、接管条件或有界恢复次数。没有新增重规划 Agent、模型分类器、模式、工具或数据库表。

`VerificationStage.checks_for()` 从本次冻结的 `VerificationSettings` 选择适用检查。`verification_selection.expanded_checks()` 在原生验证图的 `select_pending` 和 `assess` 节点使用原始变更与最新真实变更补齐检查集合；保留已有义务，只允许加强必需检查和执行证据要求。新检查或加强后的合同重新验证，未受影响的旧报告按原证据身份复用。汇总期间若发现新义务，沿用有界快照稳定循环，不能直接结束或无限追加轮次。

报告继续绑定生成时的 `check_digest`。不能在汇总时把旧报告标成新检查定义，否则旧只读结论可能冒充已执行源码检查。新增检查及选择结果沿用原生状态和检查点保存；恢复只继续未完成节点，不重新执行之前的实现或已完成检查。

`PhaseSummary.details` 保留 `original_paths`，另记录当前 `changed_paths` 及 `verification_selection`。选择记录绑定 `snapshot_digest`，其 `checks` 映射的原因包括 `no_report`、`previous_failed`、`required_skipped`、`definition_changed`、`environment_changed`、`inputs_changed`、`receipt_unavailable` 与 `unchanged_evidence`。它解释本轮调度，不额外请求模型。重设计导致必要验收增加时会产生实际检查调用；已有检查未受影响时不制造重复调用。

验证无法继续时，先尝试已有精确命令协调与主 Agent 的有界环境补验。需要提权时使用原有审批，拒绝或硬权限上限不能绕过，未知副作用仍须核对。缺失证据不直接消耗源码修补次数；无变化的证据缺口不再重复尝试。最终仍不满足的检查直接形成 `incomplete` 结果，复用现有最终模型调用简短说明原因，不再生成「是否结束」问题。

专用收尾问题、回答注入及题面复用分支已删除；普通模型提问及授权问题继续严格校验题面。未完成验收不会标记为通过，开发目标仍保留未完成状态，原生检查点、真实操作与最终答复去重保障不变。详细诊断保存在验证阶段报告中，默认不向用户输出长说明或内部 ID。数据库与维护边界见[存储与恢复](storage-and-recovery.md)。

共享语言契约继续以真实用户对话为准；英文工具输出、内部指令、报告或项目 UI 要求不改变答复语言。流式交接和交付发布规则沿用上节实现，本轮没有新增正文改写、关键词检测或客户端隐藏逻辑。[验证记录](../../archive/verification/core-service/autonomous-strategy-2026-10-20.md)区分框架回归与真实模型任务，并按六个产品评价角度记录证据。

[agent/application/development_routing.py](../../../CoreService/src/modules/agent/internal/application/development_routing.py) 继续识别新目标与延续目标，[storage/persistence/development_repository.py](../../../CoreService/src/modules/storage/internal/persistence/development_repository.py) 保留开发目标、执行 epoch、预留与结算。普通不确定性内部处理，仅语义置信度低于 0.20 时请用户确认；模型超时、无效响应和服务故障不再转换为任务方向问题。分类使用当前 epoch 最近主对话，排除子任务细节和隐藏推理，成功判断供重试复用，失败缓存可重新请求。完整规则见[自动任务归属](task-relationship-routing.md)。执行 epoch 不再绑定某种模式，而是继续防止过期运行或租约写入。

## 通用工作合同和文件安全

自然语言任务范围在已有意图调用中解析。输入同时包含当前工作区的显示名称和真实根目录，明确所有规则相对该根目录；例如“在 Demo 新建 atlas-board”对应 `atlas-board`，不应拼成 `Demo/atlas-board`。工作区信息仅用于消除名称歧义，不能自动删改用户明确路径，也不替代原文路径依据、排除项、权限、归属及最终效果校验；模型仍提出不存在于原文的路径时继续澄清。没有增加模型调用或扫描目录。实际复现及修复见[综合性能验收](../../archive/verification/core-service/integrated-performance-2026-10-22.md)。

意图提示明确区分“保留任务开始前已有文件”与“禁止修改任何文件，包括本任务刚创建的文件”。在新目录实现项目通常需要该子树内的 `create` 和 `write` 才能迭代修正；不能把前一种要求机械解释成只有 `create`。明确的仅创建限制仍按原操作集合执行，不能根据文件由 Agent 创建就自行放宽。已经接受的限制不被提示更新追溯改写，必须由新的可信用户指导经过原有释放／约束通道处理；新目录已包含受保护文件且边界不清时仍需澄清，不静默授予更大范围。实际受控工具与文件 CAS、归属和隔离规则继续逐次执行。

`domain/agent_tasks.py` 的 `AgentTaskContract` 使用 `analysis`、`implementation`、`verification` 区分职责，并通过所需能力、验收要求、排除目标、依赖和精确写文件清单约束任务。它不代表固定内置角色。

[agent/runtime/task_bindings.py](../../../CoreService/src/modules/agent/internal/runtime/task_bindings.py) 编译任务提示词及允许工具；[execution/runtime/collaboration_policy.py](../../../CoreService/src/modules/execution/internal/runtime/collaboration_policy.py) 在调度时阻止越权工具。`task_file_policy.py`、[storage/persistence/file_ownership.py](../../../CoreService/src/modules/storage/internal/persistence/file_ownership.py)、工作副本和操作账本继续检查路径、归属、epoch、活跃租约、原子写入及副作用状态。

`AgentTaskTools.start()` 对服务托管验证额外检查合同用途，只接受 `verification` 合同；它不能以验证身份承接带写权限的实现合同。普通协调者仍可按原有文件归属和能力规则启动实现任务。

任务约束的只读控制集合使用实际工具名 `use_skill`，不会把技能加载误当作不可约束的外部副作用。加载仍检查冻结技能目录、实时可用性和 Agent 工具权限，技能内容不授予写入或执行权限。正式验收子任务因真正的任务约束保存中断时，上层传递具体阻塞原因及任务、调用身份，不以「模型没有有效报告」替代原始原因；未完成检查仍保持未通过。

运行中追加要求的范围证据先在 [agent/runtime/task_constraint_format.py](../../../CoreService/src/modules/agent/internal/runtime/task_constraint_format.py) 校验，再提交约束：只能从一条待处理的可信用户输入中摘取连续原文，不允许拼接多条消息、翻译、引用已处理要求或助手内容。证据无效时复用既有结构化纠错，最多两次，不新增独立模型阶段；正常有效提案不增加模型调用。重试耗尽仍拒绝执行，持久层继续复核输入序号、版本、原文、路径和释放约束 ID，不能因展示已确认收到而提前放行权限。

`resume_scope_tasks()` 不因新运行的约束更新而恢复上一运行由验证流水线托管的检查。当前流水线负责选择固定输入、复用有效证据和调度必要验收，避免同时启动旧检查。原运行内的约束恢复和原开发子任务恢复保持不变；旧任务、检查点及已有回执不删除。内置 `zeek-verification` 技能从指定检查、变更范围及已有证据开始，仅为具体依赖或缺失验收问题扩展读取，不要求扫描无关的相邻测试目录。

### 局部修改中的文件简称

对于“只修改刚才游戏的 README”这样的简称，仅在 `restrict`、已有任务限制和既有普通文件写入的组合下，允许用文件名或文件名去扩展名后的简称，解析到原允许范围内唯一的文件。范围仍取所有旧限制的交集；新建、删除、释放限制和目录猜测不能使用这条捷径。

[agent/runtime/task_constraint_references.py](../../../CoreService/src/modules/agent/internal/runtime/task_constraint_references.py) 复用可信根、链接拒绝及有界目录发现，只在新限制缺少完整路径证据时检查文件名，不在普通工具调用时遍历目录，也不新增模型调用。发现超时、数量超限、文件歧义、路径别名或硬链接时，不据此确认目标。无法确定目标的本地澄清按当前可信用户输入提供中英文反馈；已保存的问题保留原记录。

这只是路径引用解析，不授予文件权限。效果提交仍复查当前限制、真实路径、文件摘要、归属及隔离；输入版本和原生检查点身份保持不变。中英文局部补修、同名文件、硬链接及既有禁写和恢复验证见[复杂小游戏验收](../../archive/verification/studio-client/mario-1-1-2026-10-23.md)。

共享 Coding 指导要求先获取缺失的前置说明或接口事实，再展开详细设计；服务已报告的环境事实不应再次作可用性探测，版本读取须针对具体兼容性问题。清单中已有可能匹配的实现时，先观察其真实入口及相关源码，再决定复用或改写；新输出目录不意味着必须重写。用入口标题、清单声明名称核对用途，不能把通用文件名当成功能匹配。已知不存在的目标可使用原创建专用写入，不要求先列出不存在的路径；邻近测试只为实际依赖或缺失断言读取。实现阶段遇到控制器或集成接线变化，须在交付前通过实际入口测试必要行为；核心单元、语法和元素名称检查不能代替控制器行为。验收使用独立、精简的只读指导，不再携带实现文件编辑指导；证据已解决指定问题时直接提交正式报告，不为制造读取回执而重读源码。这些调整不增加强制架构阶段或模型调用。

`project_entrypoints.py` 为现有项目概览的根条目补充可用的 `index_title`：只读取根 `index.html` 和已列直接子目录的同名入口，保持原读取体积、目录数量和时限，不递归搜索，不执行 HTML 或脚本。每次读取前后均经现有读取授权，拒绝、撤销、链接、超大或非 UTF-8 内容均不输出标题。标题仅作为不可信导航数据，不能证明源码相同、功能匹配或质量通过；子任务仍使用原固定私有视图，不加载宿主项目概览。

实际执行过的忠实检查可以证明其覆盖的当前行为，不因检查源码未保存为项目文件就自动追加另一层测试。用户或项目明确要求的回归测试仍然必须满足；缺失行为、失实夹具及实际失败不会因此通过。判定文档或合同不符时先找出具体约束，不把正面例子扩张成没有声明的排他规则。

自动验收合同和验证任务的追加指令遵循同一证据标准，不再要求把所有“未保存的断言”一律列为缺陷。已有忠实执行的探针可以证明覆盖范围；实际缺陷、尚未证实的必要行为，以及用户或项目明确要求的回归测试仍须处理。环境限制留在结论中，不能变成可通过修改源码解决的伪缺陷。

首次测试应声明真实源码、测试、夹具与配置的依赖闭包，不为方便直接纳入包含无关文档的目录。已纳入输入的任何文件变更仍会正确作废旧回执；测试确实读取文档时不能将它排除。Node 示例使用明确支持的测试文件参数，不把目录参数等同于自动发现。

需要逐字复用现有文件时，使用已有 `write_file` 的 `source_path` 与 `source_digest`，省略 `content`。源码来自当前已准入视图，按原始字节复制，不经模型重新输出或 UTF-8 换行转换。来源必须具备独立的 `read_file` 权限、当前摘要匹配；目标仍检查写权限、精确归属和 `expected_digest`，省略目标摘要只能创建新文件。复制只支持工作副本相对路径；外部绝对路径写入仍使用仅正文的原有接口。不能从实时宿主读取子任务快照中不存在的内容。

复制复用原文件操作账本、前后快照、原子写入、候选交付和集中发布，不增加复制工具、临时目录或发布旁路。原逻辑调用已成功时直接返回旧回执，即使来源后来消失也不再复制；未知结果仍先核对，不能盲目重放。历史写入投影只有实际完整正文或校验后的文件快照才能替代旧源码，复制引用本身不能充当完整正文。复制不证明新入口正确，必要测试及正式验收继续执行。

省略 `read_file.max_lines` 时，剩余文本不超过原有 2,000 行及输出字节边界则一次返回，否则维持 200 行分页。显式页长保持原值。省略 `read_artifact.max_chars` 时，剩余文本不超过原有 16,384 字符则一次返回，否则维持 2,000 字符分页；显式字符分页不变，超出总长度的 offset 返回可操作的参数错误。这只减少小文件和短日志尾页，不扩大文件或产物归属范围。工具说明、有效示例及子任务私有视图指导与行为同步。详见[源码复用与默认分页验证](../../archive/verification/core-service/source-reuse-pagination-2026-10-19.md)。

实现交付、候选环境与集成继续使用 [agent/runtime/task_delivery.py](../../../CoreService/src/modules/agent/internal/runtime/task_delivery.py)、[agent/runtime/task_publication.py](../../../CoreService/src/modules/agent/internal/runtime/task_publication.py) 等现有机制；没有引入另一套临时目录或补丁协议。主 Agent 与子任务仍不能并发覆盖同一归属文件。

## 模块验证、回执和恢复

任务策略、Goal 命令及统一审查次数见[任务验证策略](goal-verification.md)。普通任务的模块和最终检查共享两次独立智能体启动，不各自重置；Goal 沿同一图保存片段游标并持续有进展的验证，模块当前有效的 Goal 结论可复用，策略变化在最终交付前重新核对。旧冻结目标继续按原合同恢复，不为切换策略扩大权限或重复已完成操作。

[agent/runtime/module_pipeline.py](../../../CoreService/src/modules/agent/internal/runtime/module_pipeline.py) 与相关 guard 保留依赖调度、交付版本、局部检查、集成检查和原任务范围内的修复。`verification_stage.py` 保留并行只读检查、适用门禁和有界策略恢复。正常检查点中的状态仍由原图保存和恢复。

`verification_delta.py`、`review_sources.py`、`verification_reuse.py`、`scoped_receipt_reuse.py` 等现有机制继续按输入身份复用检查与已观察源码。完整可见的分页证据按同一文件摘要合并；预览、压缩历史和输入变化不能冒充当前完整源码。

`run_validation.input_paths` 的文件和目录声明都形成真实封闭输入。目录从已经验证的不可变清单展开，保留子目录和空目录，不读取实时宿主，也不带入前缀相似的兄弟目录。目录内新增、删除或修改输入会使旧证据失效；范围外变化不要求重跑。无法精确对应快照拼写的声明在进程启动前拒绝，不回退到完整树。`validation_snapshots.py` 复用现有内容存储和快照记录保存这个投影。

主执行与只读子任务都在原操作中记录工作区捕获策略，另外保留各自输入视图摘要。主执行排除其他目标预留文件的视图标识不同，不再单独阻止封闭输入完全匹配的成功证据复用。复用仍核对策略、完整输入清单、实际进程、执行环境、权限、工作副本、代际和调用归属；只是提供候选，独立验证仍判断覆盖范围，不能由 exit 0 自动放行。没有更改持久化格式版本或已完成操作身份。

大差异不再采用正文全部移出上下文的策略：保持现有合同大小边界，优先直接提供放得下的完整文件差异，其余正文保存于同一不可变产物。`inline_patch_paths` 和 `full_source_paths` 明确已提供的完整差异及完整新增文件；清单、遗漏原因、前后版本与行数继续保留。只有匹配当前快照且确实附带完整差异的条目计入源码输入证据；未附带正文、二进制及未完整读取的产物不能冒充覆盖。旧纯预览合同仍按原规则处理，不重建已接收合同或重放工具。源码输入可用不等于检查通过，必要行为、命令回执、归属、隔离与环境校验仍独立执行。详见[模型耗时优化与对照](../../archive/verification/core-service/verification-model-latency-2026-10-19.md)。

`review_sources.py` 在完整观察、摘要及前后版本均匹配时保留旧源码 `line_count`；若新依赖问题确实需要重读，可一次请求完整的工具允许范围，避免因未知文件长度再增加一次模型往返。缺页、压缩预览及版本改变仍不被视为完整观察。

`verification_handoff.repair_check_sources()` 通过原有 `reusable_processes()` 校验，向修复阶段提供已报告、执行成功的只读子任务检查源码。小源码直接作为数据交接，大源码完整存入不可变上下文产物并给出引用；不截断后冒称完整。后续报告引用的旧验收进程可提供其原始检查代码，但不会转移子任务工具权限。修复者仍须检查夹具前提、实际覆盖并遵守原文件归属；源码数据不是执行许可，也不表示改动后的代码已通过，实际命令仍走原回执、隔离、代际和恢复规则。

读取既有 stdout／stderr 时，`artifact_tools.registered_process_output()` 核对产物的完整标识、实际进程记录、该记录登记的对应输出 ID，以及运行所属会话。只凭产物 `origin` 声称某个进程或只有进程保留引用均不能获得读取权。登记的完整命令输出虽按原始字节保存为 `application/octet-stream`，仍可在严格 UTF-8 解码后分段读取；其他二进制产物、非法 UTF-8、导入产物和其他会话仍按原规则拒绝。这也支持已有输出，不修改其不可变元数据、不重跑命令，不将日志可读性当成当前回执有效性。

[agent/runtime/implementation_progress.py](../../../CoreService/src/modules/agent/internal/runtime/implementation_progress.py) 保护重复观察循环，[execution/runtime/workflow_capabilities.py](../../../CoreService/src/modules/execution/internal/runtime/workflow_capabilities.py) 校验受控工作流边界；保护条件保留明确失败原因与进度。

[agent/runtime/review_progress.py](../../../CoreService/src/modules/agent/internal/runtime/review_progress.py) 不按累计模型调用次数或 Token 数终止正常取证。只有工具观察持续重复、参数与结果没有新信息时才进入已有的有界报告收敛；相同文件仅增大 `max_lines`、返回内容不变，也属于重复观察。实际起始行、路径或结果变化仍保留在判断依据中，不改写原工具消息或检查点。格式纠正、无响应超时、取消及未知操作保护继续独立执行。旧记录中的 `evidence_call_budget` 诊断保留为历史，不再作为恢复后停掉有效取证的理由；这不豁免实际循环保护，也不把未完成验收改为通过。

操作的逻辑身份及结果由 [execution/application/operations.py](../../../CoreService/src/modules/execution/internal/application/operations.py) 管理。审批、中断后原工具继续、已完成结果复用和未知结果拦截共用该账本。

运行失败时，同代次、尚未处理的 `steer` 输入继续保留为 pending，等待用户显式从检查点恢复。不因运行失败将其拒绝后又只应用文件约束、遗漏实际任务意图。恢复仍验证检查点、文件及执行身份，保留已完成操作，不自动续跑。取消仍拒绝未处理输入；过期代次输入、问题回答和审批不因此复活，原有问题取消与审批失效规则保持不变。

运行中引导沿用原有一次意图调用，明确区分已准入用户要求和本次待处理消息。 `IntentStage` 从当前代次的已持久化阶段提供精简 `execution_progress`：执行、修复、验证和答复的名称、状态及轮次，不携带阶段内部推理或完整日志。主 Agent 据此解释新增意图，不能将原需求重新当成新变更，也不应在实现已结束时宣告接下来才开始实现。仅调整答复形式时仍由模型选择 `response_only`；真实需求或架构变化仍允许调整或推翻已有方案。没有按关键词强制分类、固定确认回复、新增模型调用或降低验收条件。

## 客户端与契约

交付门禁通过后，`response/completed` 阶段保存 `details.delivery`，绑定实际最终答复和已经成功落盘的历史文件回执，供客户端在结束后折叠过程、展示产物。它不增加模型调用，不改变验证结论、检查点或执行权，不需要数据库升级；具体规则见[任务交付展示](../studio-client/execution-delivery.md)。

最终答复还接收当前验收已经校验的精简进程事实：状态、退出码及 `execution_origin`（本次验收执行或既有回执复用）。这些来自既有回执检查，不是模型自行声明，防止主 Agent 在交接时说「未运行」而验收随后执行命令后，最终仍引用过时说法。不重放命令、不增加模型调用，也不把旧回执当作本次新执行；未知来源不能据此猜测。纯文字静态验收优先检查文字和直接源码依据，明确命令要求及行为变化仍按原质量规则执行。

客户端可为下一项新任务提交 `harness_mode`，工作流默认主 Agent 引用为 `builtin:zeekagent`。会话与检查器见[会话呈现](../studio-client/panels-and-trace.md)。

公开字段与操作由[机器契约](../../reference/api/openapi/openapi.json)和生成参考维护，不把旧阶段数量当作当前接口全集。

## 数据和验证边界

数据格式、离线升级、备份和项目边界见[存储与恢复](storage-and-recovery.md)。验证要求见[当前方法](../../verification/README.md)，阶段测试和性能记录见[历史目录](../../archive/INDEX.md)。
