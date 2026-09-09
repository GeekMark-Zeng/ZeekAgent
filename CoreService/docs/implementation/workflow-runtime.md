# 原生工作流运行底座

[返回索引](../README.md) · [任务清单](task-list.md)

当前提供内部 `compile_workflow`，尚未接通工作流资源/版本与运行 API。它先执行完整本地静态校验，要求每个 Agent/MCP/子图节点都具有调用对象和资源摘要，再调用原生 StateGraph.compile。业务资源解析负责保证这些调用对象来自当前允许的真实资源；测试调用对象不能用来生成服务中的可执行版本。

## 图与状态

每个逻辑节点由执行和结果处理两个原生步骤组成；结果处理完成后才更新最新输出。边信号用 Send 派发，all 使用原生多起点边等待全部前驱，any 使用独立入边，保留其跨 super-step 多次激活的语义。最终投影使用 deferred 节点，在其他已选择任务完成后执行。

State 顶层字段必须在 properties 中声明，初始值和写入不能创建未声明通道。replace 使用原生单值通道，merge_disjoint/unique_by_id 使用固定 reducer。每次开始节点前和最终输出时校验累计 State，运行记录以原生任务身份保存逻辑节点、结果和循环计数。输入、初始 State 与编译文档均独立复制。

## 等待、失败与恢复

审批通过 interrupt 等待满足 output_schema 的结构化输入，不隐含工具授权。拒绝走节点 on_reject：terminate 终止，pause 允许重新发起该审批或终止，不能用输出替代绕过拒绝。

已知节点失败按 on_error 处理：静态 skip 替代、终止，或暂停后显式 retry/替代/终止。执行收据和结果处理分步骤持久化，结果替代不会重发外部调用；retry 会获得新的原生 invocation 身份。未知效果及权限/凭据错误向上交给业务恢复层，不能静默当成可跳过的普通失败。

每次进入循环体增加宿主计数，到达上限后下一次回边暂停。额外迭代要求 `continue_once`，每次只放行一次，不修改声明上限。节点 timeout_seconds 接入原生超时，取消到达异步调用；外部效果是否已发生继续由既有 Operation 台账核对。

## 调试与验证边界

内部编译入口支持逻辑节点前/后断点，后断点停在结果已保存的位置。子图通过真实 Runnable/CompiledStateGraph 组合显式嵌入，可供原生 get_subgraphs 和检查点检查器发现。SQLite 重开与同身份重新编译恢复已经验证。

本批共 68 项定向测试通过，三平台类型检查通过。外部节点测试使用测试 runnable，不能据此声称真实 Agent/MCP 工作流已接通；HTTP 调试、代次和权限交集、持久资源解析继续实施。

框架核验来源：[多前驱汇合](https://docs.langchain.com/oss/python/langgraph/use-graph-api#defer-node-execution)、[compile](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/compile)、[显式子图](https://docs.langchain.com/oss/python/langgraph/use-subgraphs#full-example-different-state-schemas-two-levels-of-subgraphs)。已通过 docs-langchain 与 reference-langchain 查询，并用已锁定安装包运行验证。

## 资源解析底座（I22d）

内部 WorkflowDependencyResolver 从当前 Agent/Provider/MCP 目录解析快照。显式模型固定配置，null 保留主运行模型继承；MCP 必须启用且目录已批准，有输出 Schema 时做接口包含检查，无输出 Schema 时仍由节点运行校验实际返回值。受限 Schema 以外的 MCP 约束不会被静默忽略。

子图通过显式 reference/digest 查找不可变版本，核对输入/输出接口并记录 compiled_graph_digest。完整递归依赖闭包和数据库发布由后续管理服务接入。解析结果独立复制，版本模型序列化保留节点选项的省略语义，避免重新读回时把缺省值误当显式 null。

资源模型、草案转换、目录解析和原生执行共 54 项定向回归通过。此阶段未增加 HTTP 操作，工作流管理与真实业务执行仍在实施。

## 来源管理（I22e）

现已接入工作流列表、创建、读取、修改、删除五个 HTTP 操作。用户目录为 `~/.zeek/workflows/`，项目目录为 `.zeek/workflows/`；同 document.id 的项目定义覆盖用户定义，同层重复 ID 明确冲突。文件名不控制资源 ID，API 写入使用受控的不透明名称。

源文件保持裸 WorkflowDocument YAML，与草案转换兼容。`display.name` 和 `display.description` 保存可共享名称/说明，缺省时使用 document.id 和空说明；其他 display 信息原样保留。仅修改显示信息不改变执行语义摘要，源字节摘要和资源版本仍更新。未编译的来源不会自动启用，当前创建接口接受默认 enabled=false；启用需先发布可执行版本。

源写入复用 ConfigurationMutations：先持久准备记录，再替换文件，最后发布目录版本和幂等响应；中断后可恢复同一请求。修改、删除使用 ETag。文件在服务外被修改时先递增版本，使旧 ETag 失效；已知损坏来源保留禁用资源和诊断，元数据更新不覆盖损坏文本。删除会移除当前可写来源，历史目录版本保留，其他来源有子图引用时阻止删除。

本批 54 项文件、目录、API 与服务定向测试通过。当前运行时有 116 个操作、86 条路径；可执行版本发布、真实工作流运行和 HTTP 调试继续实施。

## 不可变版本存储（I22f）

0028 升级新增 zeek_workflow_versions 和 zeek_workflow_dependencies。编译结果与来源目录分别保存，文档/编译摘要和完整依赖快照保持不可变；同工作流的版本序号和编译身份各自唯一。直接资源引用用于后续删除与保留保护。

读回核对身份并重算文档/依赖摘要，递归闭包加载精确版本并检查深度、数量和循环。测试使用实际 native compile 身份写入 SQLite，存储/目录/升级共 16 项通过。版本发布/查询 API 尚未接入，不能由存储表存在推断工作流已能通过 HTTP 执行。

## Agent 运行适配（I23c）

WorkflowAgentRunner 复用已有 Agent 执行链，保留独立 Invocation、实际模型输入与结构化结果、用量和工具处理。模型侧用固定对象包装输出，因此工作流声明的输出可作为该对象中的 output 字段返回；经过 Schema 校验后交给工作流节点层。已知结构化输出错误进入节点错误策略，权限错误、未知外部效果和原生 interrupt 原样保留。

工作流父级权限仍实时生效，节点工具集合与父级、Agent 声明和用户/项目配置相交，Plan 上限不能由 Build 节点放宽。内部 workflow_parent 仅由服务配置生成；普通委派不继承此标记。工作流 Agent 内部的 delegate_task 注册与子资源冻结仍待接入。

原生图对包含命名空间分隔符的文档节点名使用稳定映射，逻辑名称、绑定和公开元数据不变。运行、权限及原生图共 49 项定向测试通过。工作流运行 API 尚未开放，独立 MCP 节点及版本发布继续实施。

## MCP 节点与统一编译（I23d）

独立 MCP 节点使用现有 McpTools，复用按会话连接、审批、逐协议请求日志和结果产物。一次调用记录 workflow Invocation 和 tool Attempt，原生中断保持待答/待审批状态；已确认成功的结果可直接复用。当前仍要求该会话已有连接，懒连接继续由 I19 接入。

输出优先使用原生 structured_content。对于普通文本，声明 Schema 接受字符串时保留文本；否则严格解析 JSON。多块或多模态结果保留为 content 集合，不丢弃附加内容；原生完整结果始终保存在产物中。所有投影都经过有限 JSON 和声明类型校验，远端错误及格式错误进入节点错误策略。

统一工厂绑定真实 Agent/MCP 调用入口和固定子图，按父级传递权限上限，核对重编译身份。外部执行依赖服务持有的 WorkflowExecutionContext，编译/校验不打开模型或调用工具；显式子图仍可被原生检查点和 get_subgraphs 发现。35 项定向验证通过，版本发布与运行/调试 HTTP 调度继续实施。

## 版本 API（I22g）

已接入版本发布、读取、列表与校验。校验返回实际 compiled_graph_digest，不写入版本；继承主模型的 Agent 节点返回运行时选择模型的诊断。创建 Workflow 可用 enabled=true 原子编译启用，默认仍为禁用草案。

版本发布要求当前 Workflow 的 ETag 和幂等键，同时协调源文件、目录指针、不可变编译与依赖记录。旧版本保留，相同编译复用身份；幂等重试即使父资源已推进也返回原结果。子图引用需选择已启用工作流的精确不可变版本，摘要匹配不唯一时拒绝。

显式模型同时冻结已配置备用模型并核对能力；继承主模型的节点保留主运行的备用模型。保留版本引用会阻止删除 Agent、Provider、MCP 和子工作流来源，编辑当前草案不会解除旧版本的引用。

工作流 Agent 的 delegate_task 子资源绑定仍在实施，当前工厂对其返回明确不可用错误，不生成省略该工具的版本。运行队列、状态/输入/SSE、HTTP 调试及 run_workflow 工具尚未开放。92 项定向测试通过，运行时已提供 120 个操作、89 条路径。

## 持久运行（I24a）

`POST /workflows/{workflow_id}/runs` 已接入统一 Run 队列，冻结版本、输入和编译身份，检查当前工作区、启用状态和依赖闭包。纯条件/审批流程无需虚构模型，继承模型的 Agent 节点仍要求配置真实主模型。工作流不自动执行对话意图识别和验证流水线。

原生审批、节点失败和循环上限中断映射到持久 RunQuestion；回答为满足扩展 Schema 的 JSON 文本，由既有 inputs 接口提交。答案通过后沿原执行线恢复，原生检查点缺失或身份不一致时阻止派发。输出保存为唯一 workflow 消息。客户端断开不停止任务；重启保留待答问题；取消释放会话执行槽。

验证：4 项 HTTP 生命周期测试、23 项普通运行/恢复及模型配置定向回归通过，ruff/mypy 通过。本批未运行完整套件。运行中引导的代次衔接、节点级事件、调试 API、run_workflow 与工作流内部委派仍继续实施。

## 原生调试（I24b）

已接入 State 查询、断点读取/替换、super-step 和 State 更新五个 API。调试运行默认在入口前停止；断点集合使用独立 ETag，启用前后断点不会改变不可变编译身份。显式子工作流通过 graph_path 指定内部断点，并从原生嵌套 StateSnapshot 读取保留状态。工具包装的 Agent 内部不冒充显式可调试子图。

单步请求仅在已确认的暂停检查点接受，复用持久续跑队列，并通过原生 interrupt_after 推进一个 super-step。执行和完成分为不同原生步骤，因此单步可能停在一个逻辑节点内部的已保存结果边界；并行节点随当前步骤一起推进。节点断点的 after 则停在逻辑节点完成后。

State 投影只包含 input、state 和节点公开输出，不返回内部配置/连接；常见密码、令牌、凭据字段按键名递归脱敏。editable_fields 给出可编辑的顶层 State 字段：已声明且使用 replace 语义；输入、节点输出、累计 reducer 及内部身份不能作为普通 State 字段改写。

更新通过 LangGraph aupdate_state 创建分支检查点，不回滚文件。默认采用原生最后写入节点；并行来源不唯一时，可显式提供已完成的 node_id 作为分支来源，该来源之后的步骤会沿新分支执行。skip 仅接受当前失败节点的合法替代输出，不绕过审批拒绝；并行待答问题应先通过 inputs 回答，避免编辑使其他答案失去对应中断。

跨业务连接与检查点连接的编辑使用持久准备记录和原生编辑标识。准备期间阻止继续运行；若检查点已写入而业务确认前进程停止，重启识别同一编辑并完成确认，不重复创建检查点。旧检查点保持可查询。取消可保留取消状态，编辑恢复不会把已取消任务重新启动。

验证：34 项工作流调试/运行/工厂/版本/升级/续跑定向回归通过，另有 6 项能力/字段/编辑恢复验证及 1 项并行问题保护通过；ruff、Windows/Linux/macOS mypy（370 源码文件）通过。运行时为 126 个操作、94 条路径，未运行完整套件。

## 节点事件（I24c）

`workflow.node` 来源为原生 v3 tasks，使用公开 StreamTransformer 钩子在框架内部投影前观察，不改写框架事件。事件提供不可变版本、显式图路径、逻辑节点、原生任务身份、execute/complete 阶段及实际状态；不携带输入、输出或错误中的秘密。Agent 工具包装子图内部任务保持原有模型/工具事件。

同一原生任务恢复不会重复发布相同状态。事件写入故障暂停为 recovery_required；根检查点中的完成记录参与补齐，继续不会重复发布已确认的完成事件。静态子图断点没有普通任务完成结果时，记录 waiting，不能误标失败。

调试 paused 状态在本次 Invocation/Attempt 封存及旧 continuation 消费之后公开，避免客户端看到 paused 却无法立即继续。原生节点事件已通过根审批、显式子图、SSE 签名游标回放和存储故障续跑验证。

根 workflow 的最终消息属于主对话，可用于后续模型输入、固定、默认导出及来源提取。只有具有父级的执行或 subagent 类型才作为嵌套执行隔离；不能仅因为 kind 不是 main_agent 就过滤根工作流结果。该边界已完成 HTTP 和相关模块回归验证。

## 安全边界引导（I24f）

版本 20 起，工作流引导保持 Run generation 和原生任务身份，按持久输入 ID 应用。Agent 模型前注入新指令；模型响应期间收到新指令，则通过原生 after_model 跳回模型并撤回尚未执行的旧建议。工具派发前以实际模型输入来源再次核对，避免执行未考虑新指令的提案。模型公开历史仍完整保留。

已完成的节点不重跑，待答问题不因自由文本引导作废；回答仍需 question_id 和合法的结构化内容。逻辑节点不推测自由文本对 State 的修改，需通过类型化调试接口显式操作。引导作用于后续实际模型调用，不倒退已完成模型节点。

采用官方 [hook_config](https://reference.langchain.com/python/langchain/agents/middleware/types/hook_config) 的模型条件跳转，旧 Run 保持原图拓扑。39 项相关定向验证、Ruff 和三平台静态类型检查通过；完整套件及最终交付验收尚未完成。
