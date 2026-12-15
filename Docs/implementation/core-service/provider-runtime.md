---
status: current
reviewed: 2026-12-15
---

# Provider、模型与 SDK：当前实现

本页区分目录登记、依赖安装、配置授权、凭据可用和真实模型验证。接入与平台版本从随包目录及锁读取，不把旧环境安装结果当作当前可用性。

## 用量与输入估算

`Usage` 在服务商明确返回且计数合法时提供 `cache_read_tokens`、`cache_creation_tokens` 和 `reasoning_tokens`。缓存是输入的子集，推理是输出的子集。缺失、矛盾或越界的分项不推算，汇总时未知项保持未知。历史记录无须重写。总 Token 以服务商回执为准，不能直接推断价格。

当部分调用缺少用量时，`getRunMetrics` 仍将不完整的整项总量保留为未知。对有部分回执的字段，`partial_usage` 另列 `known_sum` 和 `reported_requests`，按实际模型尝试去重。客户端用 ≥ 标注已知下限，并在总用量缺失时显示有计数的请求数。各字段分别判断，合法的零与缺少记录不同。完全缺失或旧服务没有分项时保留横线。没有完整计费依据时不推算费用。

在 CoreService 目录使用 `python tools/export_run_metrics.py --database <db> --run-id <id>` 只读汇总一个任务。输出的 `requests.actor` 和 `requests.activity` 分别按调用者和用途分组，格式纠正单列。每次请求的本地估算见上下文诊断，汇总在 `requests.input_estimates`，其中工具结果已经包含在对话中。估算与服务商回执分开，旧请求缺乏用途时保留为 unknown。新增统计不保存消息、工具参数或密钥，也不额外调用模型。

读出 `first_formal_pass` 时以最早一次有必查项的完整判定为准。各子报告都通过而服务端门禁拒绝时仍计为未通过。`current_formal` 只取当前运行代次最近的复核阶段，保留快照摘要和执行者。没有完成的当前判定时显示未知。已成功结束的运行仍可能缺少验收证据。

对照测试可另外传入 `--independent-checks <file.json>`。先从同一运行取回 `current_formal`，确认实际测试文件与该快照相符，再用对应的运行 ID、代次和清单摘要准备观测文件。文件不超过 64 KiB，最多包含 256 个唯一检查。工具核对这些标识并汇总外部观测，不执行文件内的命令，不写入运行或验收记录。没有独立实测时不要填报通过。

```json
{
  "format": "zeek.independent-checks/1",
  "run_id": "<run-id>",
  "generation": 1,
  "snapshot_digest": "sha256:<64 lowercase hex characters>",
  "additional_guidance": false,
  "manual_retry": false,
  "checks": [
    {"id": "normal_case", "scope": "requirement", "result": "passed"},
    {"id": "finite_total", "scope": "boundary", "result": "failed", "origin": "unknown"}
  ]
}
```

`scope` 另支持 `reporting`、`permission`、`isolation` 和 `recovery`。无法判断的结果使用 `unknown`。仅对查明原因的失败列出 `model`、`harness`、`provider`、`environment` 或 `user`。未说明引导或手动重试时保持未知。输出的 `failures_despite_formal_pass` 按检查范围列出正式通过后的反例，边界探索与原始要求分别计数。

## 目录、配置与可调用状态

随包Provider目录修订为 `2026-09-16.15`，包含83项接入、当前均为 `available`。目录保存稳定integration ID、原生包/类、可选协议、建议地址和限制，不自动创建用户Provider、不安装SDK、不下载权重、不测试真实账号。

| 状态 | 能说明什么 | 不能据此推断 |
|---|---|---|
| 目录 `available` | 适配器代码已实现 | 本机SDK已装、端点/模型存在、账号通过 |
| SDK计划validate | 锁结构、哈希和适用平台合法 | 环境已安装或可调用 |
| SDK安装/导入检查通过 | 指定独立运行环境就绪 | 供应商凭据/部署/模型能力就绪 |
| Provider定义与来源有效 | 配置可解析、引用和模型声明合法 | 远端会接受所有请求参数 |
| 显式模型发现/测试成功 | 此次操作的实际返回 | 后续服务版本、配额、凭据不变 |

每次授权都从相应目录读取当前配置文件。文件路径和字节的 SHA-256 均匹配时，可以复用已通过严格 YAML 检查的 JSON 数据，再为本次读取构造独立的配置对象。服务进程最多缓存 8 个文件，每项上限 256 KiB。超过缓存上限的合法配置继续按原路径解析。实际端点、启用状态、工作区授权和待恢复写入仍在调用时检查。

本机对两个服务商、120 个模型的 33,452 字节 YAML 配置交替使用旧、新解析方式，各预热一次后测量 15 次。配置修订读取的中位数从 78.34 ms 降至 8.67 ms，模型发送前的本地服务商授权从 76.04 ms 降至 6.74 ms，读取协调记忆设置从 87.04 ms 降至 15.69 ms。计时只覆盖本地操作。[配置读取回归](../../../CoreService/tests/persistence/test_model_selection.py)

设置页的“测试此模型”从后台作业受理起最多等待 20 秒。若服务配置的工具超时更短，采用较短值。后台排队、等待模型并发名额、打开适配器、文本回复、工具续接和结构化输出校验共用这段时间。排队过期的探测直接结算；执行中到期会取消在途请求，迟到的成功应答也按超时结算。嵌入探测遵守同一期限。

客户端根据 `ProviderTestJobResult.valid` 展示“可用”或“不可用”。到期结果为 `valid=false`，诊断 `provider_test_timeout` 携带本次秒数。明确的凭据或协议错误直接展示具体原因。后台任务的 `succeeded` 表示已产出探测结果。模型启用状态独立于这次结果，用户可在修正配置后再次测试。常规会话仍按自己的模型请求超时及重试规则执行。

`GET /api/v1/provider-integrations`读随包目录，`GET /api/v1/providers`读用户/项目有效定义，两者不同。模型列表GET读声明/发现缓存；远程刷新使用显式POST和Job，发现失败保留真实诊断，不拿预设列表冒充官方结果。

`DiscoveredModel.created_at` 是可空的带时区时间。原生发现适配保留 OpenAI 兼容接口的 Unix 秒级 `created` 和 Anthropic 的 `created_at`；缺失、格式错误或没有时区的可选日期保持空，不阻断其余有效模型信息。该字段供客户端排序使用，不能证明模型发布日期、能力或账号推理权限。旧发现缓存缺少字段仍可读取；这是可选元数据扩展，不改变数据库格式或清理现有数据。

## 模型发现的初始能力资料

执行模块的 `internal/application/model_discovery.py` 先保留原生模型列表返回，再通过 `models/api/model_metadata.py` 调用模型能力模块。实现位于 `models/internal/integrations/model_metadata.py`：只为已发现的模型补齐缺失资料，输出 `DiscoveredModel` 的可选容量、推理等级、模态与字段级 `metadata_sources`，不会扩充账号可见模型清单或改变执行授权。

| 来源 | 当前提取内容 | 语义 |
|---|---|---|
| OpenAI 模型列表 | ID、日期等基本信息 | 不假定返回上下文或推理能力 |
| Anthropic 模型列表 | 独立输入、输出上限、图片／结构化输出／思考支持、支持的 effort 档位 | 没有报告默认档位时不自行设定 |
| Google 原生 SDK 列表 | 输入／输出上限、thinking | 保留 `models/` 资源 ID；仅匹配 SDK 资料时去掉该已知前缀 |
| OpenRouter 列表 | 共享上下文、输出上限、输入／输出模态、支持的参数 | 明确的 false 和空能力列表同样优先保留 |
| Groq、Mistral 列表 | 共享上下文；Mistral 的工具和视觉支持 | 仅接收真实返回字段 |
| 当前安装的 LangChain 适配包 | 精确 ID 的共享上下文、输出、能力、模态、推理等级及默认等级 | SDK 参考资料，可能源自 models.dev，不能标为官方保证 |

SDK 资料从当前 `sdk_runtime_ref` 验证后的环境读取；仅旧连接无独立引用时读取服务安装包。通过包元数据定位生成的 `data/_profiles.py`，在线程中解析 `_PROFILES` 的 AST 字面量，不 import、eval 或执行其中代码，也不构造模型、下载依赖或另发网络请求。只接受已知类型和有效值；资料缺失或不合法时保留 API 结果。文件读取最多 8 MiB、缓存 32 份，以路径、修改时间和文件大小失效。这是资料读取保护，不是模型 Token 限制。

API 明确字段优先于 SDK，包括“不支持”；SDK 不能给 API 明确不支持推理的模型开启 effort。支持档位与默认档位分开存储，默认值不能越过已知档位列表。SDK 的 `max_input_tokens` 按其 ModelProfile 约定表示共享上下文容量，不能误当成独立输入；不支持文本输出的专用模型只补模态参考，不伪造聊天容量。UI 引用资料中的音频、视频、PDF 等模态不新增这些媒体的执行通道。

`metadata_sources` 标明来源类型、包名、版本及应用字段。该参考与原发现结果使用既有缓存／Job 保存；客户端只将确认后的执行字段保存为 ModelProfile，用户修改、ETag、凭据与作用域校验继续适用。旧缓存可读取，重新发现后才有完整新资料；没有数据库格式变更，current-11 数据不清理。

字段依据：[OpenAI Models](https://developers.openai.com/api/reference/resources/models/methods/list)、[Anthropic Models](https://platform.claude.com/docs/en/api/models/list)、[Google Models](https://ai.google.dev/api/models)、[OpenRouter Models](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties)、[Groq API](https://console.groq.com/docs/api-reference)、[Mistral Models](https://docs.mistral.ai/api/endpoint/models)、[LangChain Model Profiles](https://docs.langchain.com/oss/python/langchain/models#model-profiles)。

## 服务启动与按需加载

MCP 在首次使用时加载。容器授权范围和单轮审批钩子只依赖轻量的接口定义。普通服务启动和中断记录恢复无需导入 FastMCP、LangChain MCP 适配器或 MCP 协议类型。连接和 OAuth 共用 `prepare_session`，工作线程加载适配器，事件循环负责凭据检查、会话建立和关闭。只有适配器可用且校验完成后才能记录连接操作开始。恢复回执异步解码，仍逐项检查操作归属、工具、结果类型和用户输入请求。协议组件缺失时拒绝相关操作，保留待核对记录。

2026-12-12 在同一台 Windows 开发机上以新 Python 进程测量 `AppSettings` 与 `create_app` 的导入耗时。改动前一次为 4.116 秒，按需加载后三次为 3.135、3.108、3.104 秒。测量区间不含进程启动、数据库打开和客户端连接。离线回归在执行器开启和关闭两种情况下屏蔽可选包，并检查实际请求缺失的适配器会在授权和外部副作用之前失败。

HTTP 服务启动不导入 OpenAI、Anthropic 及其 LangChain 模型适配器，也不加载尚未使用的 Tavily 搜索 SDK。模型、嵌入和 Tavily 搜索在实际调用时通过已有 joined-thread 机制加载和构造；错误分类仅检查已经加载的原生异常类型。`web_search.py` 保留选择与 Brave 路径，Tavily 适配位于 `web_tavily.py`。数据库格式、启动恢复、资源归属与服务健康就绪检查仍在连接成功之前执行，不提前伪报已连接。

首次调用仍承担对应 SDK 的冷加载成本，但不阻塞服务事件循环。启动分段日志区分 `sdk_rebase`、`imports` 与 `storage_and_recovery`；不要把空库、文件系统缓存已热的测试结果等同于用户首次启动。空库复现入口是 `StudioClient/tests/helpers/profile-service-startup.ts`，实际默认数据目录仍需单独测量。

## 工具清单与输入容量

没有项目工作副本且没有既有模块计划时，服务不向模型注册配置、读取、发布、接收和修复项目模块的五个工具。新计划必须绑定项目文件快照，外部文件读写授权不能替代快照。普通问答仍可在授权范围内使用提问、附件、技能和纯文本委派。已有计划的后续处理仍走原权限检查。实际发送的工具、系统消息和响应格式都会占用输入窗口，输出预留不变。

使用随包 DeepSeek、Google、Groq 和 Ollama SDK，隔离环境以本地模拟 HTTP 响应处理无工作区会话的 `Hello`。每项均沿用 16,384 Token 可用输入上限。修复前估算 17,652 Token，调用前即暂停。修复后估算 13,728 Token，其中消息 7,850、工具 5,878，四项均能完成。这里使用本地估算值，不能代替实际服务商账单。[工具可用性回归](../../../CoreService/tests/runtime/test_context_window.py) · [SDK 会话](../../../CoreService/tests/api/test_sdk_provider.py) · [原生协议和发现](../../../CoreService/tests/api/test_common_sdk_providers.py)

## 来源、冻结与激活

用户Provider配置与项目来源有明确覆盖、版本、摘要和诊断；修改通过资源ETag、文件摘要CAS和幂等操作协调，不直接编辑数据库来“修复”配置。Provider PATCH的 `definition`是整项替换，编辑者先读当前值，保留需要的字段。

Run接受时解析并冻结具体主/子/辅助/备用模型、Provider目标、资源版本和依赖。后续修改默认模型或Profile不偷偷改变已接受Run；实际派发仍校验当前启用、目标授权、凭据和实时权限。

模型资源按需打开：`open_run_models()` 首先只初始化主模型，成功后不初始化未使用候选。配置了后备模型时，首次失败后的重试按冻结顺序选择兼容候选，多个候选共用同一次逻辑调用的五次重试机会，不等主模型先耗尽一套次数再重新计数。同一调用域内获取同一候选使用异步锁，退出调用域沿用资源栈清理，不跨运行缓存请求上下文或授权。输入能力、各候选上下文容量和原生跨 Provider 消息转换继续校验；候选不兼容时在本地跳过，不发送明知无法满足要求的模型请求。切换前重新核对原选择的实时授权，选中目标及实际请求仍检查各自权限；权限撤销、永久 Provider 错误、本地存储故障和取消不通过换模型绕过。相关资源和启动测量见[启动等待与安全并行准备](agent-efficiency.md#启动等待与安全并行准备)。

项目级Provider的外部目标/执行依赖按当前授权规则激活。改变地址、协议、身份选项或候选依赖使原授权摘要不再匹配，不能用旧批准访问新目标。网络/MCP的授权与本机文件权限独立；选择full不自动激活任何外部模型地址。

## 作用域迁移与恢复

`previewProviderScopeMigration` 接收目标 `WriteScope` 和源 ETag，只读取当前配置、引用及凭据元数据，返回预览摘要和明确依赖。`migrateProviderScope` 需要同一源 ETag、预览摘要和幂等键；复制凭据另需 `copy_credentials=true`。支持用户级与项目级互转以及项目之间迁移，相同目标返回 422。项目之间移动复用同一份计划、凭据复制和写入日志；源项目的会话或配置若因此失去访问仍构成阻塞，不偷偷改变会话所属项目。

迁移业务由 `execution/api/provider_scope_migration.py` 暴露，内部 `provider_scope_plan.py` 检查目标冲突、当前有效模型身份、会话与配置引用、未完成任务和不可变工作流依赖。可迁移的配置、备用与包装引用及会话引用一并更新；缩小作用域会导致外部消费者失效时返回依赖，不能静默清空引用。原有冻结 Run、任务快照、工作流版本、权限、文件归属和检查点保持原值。

提交使用现有维护门的排他租约，与请求和执行工作互斥；没有拿到空闲租约时立即返回可重试的 409，不在模型请求后面长时间排队。路由仅对精确的迁移 POST 免除外层共享租约，由迁移服务持有排他租约；预览及其他端点继续沿用原准入方式。不会为迁移关闭权限检查或放开文件访问。

`storage/api/configuration_batches.py` 在现有配置写入日志中一次预留所有文件路径，文件能力继续执行摘要 CAS 与原子替换。所有文件均达到目标摘要后，`storage/api/provider_scope.py` 才在单个数据库事务内发布新旧 Provider、凭据副本、会话引用、事件、幂等结果和日志完成状态。取消时等待已经开始的原生文件写入结束再释放租约；重试跳过已有目标摘要的文件。外部修改不被覆盖，未结算路径继续阻止模型读取半迁移配置。启动恢复冲突登记为诊断，相关配置仍被拦截，服务本身可以启动以便排查和续办。

凭据复制使用现有系统钥匙环与加密封套，生成目标作用域的新凭据身份；日志只保存加密内容，原凭据不撤销、不扩大权限。提交时再次核对来源凭据版本和撤销状态；禁用或因外部配置变化失去激活授权的 Provider 不因迁移而启用。复用现有表，数据库版本仍为 `current-11`，不清理开发数据。

## 执行模型和发现候选

执行用 `ModelProfile` 明确名称、`context_window_tokens`、`context_window_kind`、`max_output_tokens` 和工具／结构化／图片等能力。默认共享窗口从总容量扣除请求输出预留；明确声明独立输入容量时使用 `context_window_kind=input`，不能为扩大数字自行切换。物理容量规则见[上下文压缩](context-compression.md)。

`ModelProfile`不接受旧 `max_input_tokens`配置。实际 `Context.max_input_tokens`表示该次调用可用的物理输入容量；`DiscoveredModel`/候选中的同名字段是供应商已知元数据，保留其未知/null语义。不能把未知发现字段填成猜测值或自动改写执行Profile。

能力按具体模型而非Provider名称判断。目录静态multimodal说明和SDK过时profile不能覆盖用户对某模型的声明。新图片按当前能力校验；历史图片可仅在本次输入投影中省略并记录，原始历史/产物保留。

声明支持structured output不保证兼容网关同时实现工具、流式和严格Schema。返回Markdown的验证报告属于格式违约；格式补救只处理报告形状，不重跑工具，也不证明模型业务结论正确。

`execution/internal/runtime/response_completion.py` 同时核对原生容量和结果完整性。只有思考或空白、没有正文／工具调用／其他实际输出的结果不能当作执行结束或验收交接；沿用原有最多一次的响应纠正机会，与截断恢复共用次数，不另起无界循环。纠正请求保留原输入、已完成工具回执、模型容量、推理设置和权限，不把私有思考改成用户回答。正常正文、工具调用、结构化结果及非文本产物不增加模型调用；持续缺少有效输出返回 `model_response_incomplete`，保留进度供检查点继续，不进入最终交付。明确截断仍返回原 `response_truncated`，不会因存在部分正文或工具提案而执行不完整结果。

## 有界重试与临时状态

模型 SDK 在临时执行环境准备好后才打开本地监听端口。启动超过无活动期限时，宿主先撤销这一轮的握手，再关闭已登记的连接。操作系统已接受、回调却在关闭期间才到达的连接会立即释放，调用方能收到原来的启动超时。持续有数据到达的推理继续按活动时间计时。[六进程复验](../../archive/verification/core-service/hyperagent-objectives-review-2026-11-21.md)

首次模型输入超限直接交给上下文压缩或暂停流程处理，不触发后备模型派发。只有可重试的外部请求错误才进入共享的后备候选选择。子任务把重试耗尽转换为结构化失败结果时保留 `external_request_exhausted`、实际次数和恢复标记；调度器在结果结算后通知所属 Run 收尾，不能因为异常已经转换为结果而继续挂起主任务或启动新的自动重试。显式恢复后，父智能体可读取保留的子任务失败结果并调整策略，已完成子任务不会重新执行。

主执行、子 Agent、意图分析与上下文摘要复用 LangChain 原生 `ModelRetryMiddleware` 的计数、错误过滤和控制中断处理，每次逻辑模型调用最多 **5 次重试，连同首次最多 6 次请求**。重试前分别等待 **0、10、30、60、120 秒**，无额外指数退避或随机抖动。异步请求使用可取消的等待，不占用事件循环或模型请求容量；同步调用遵守同一次数和间隔。模型调用作用域包裹整个等待与重试过程，用户取消、服务收尾和 Steer 不必等待退避结束。实际请求仍重新经过原权限与模型派发门。

超时（包括服务商 HTTP 408）、连接失败／中断、限流和 5xx 服务故障可重试，兼容原生 LangChain 模型异常及受支持 SDK 的安全错误分类。凭据、账号权限、余额、模型或参数等永久错误、本地事务和文件／工具权限错误、取消和图控制中断不被当成网络重试。默认网络超时仍为 120 秒，按 SDK 的连接／读取／流式等待语义生效，并非任务总时限；持续输出的流可超过这个时间。结果未知的写文件、命令、MCP 副作用不因为网络异常而自动重放，继续依赖操作账本与恢复核对。

五次重试耗尽产生带安全原始分类和实际次数的收尾信号，不再让后备候选或父 Agent 静默开启新的重试预算。主执行复用原运行收尾、进程停止、投影终结和检查点确认；子 Agent 的调度器先冻结新派发，再让主执行及同一 Run 的兄弟任务沿现有取消／租约／作用域机制收尾，停止所属进程，保留候选文件和已完成回执，进入可恢复的 `paused`。其他会话不受影响。若收尾发现未知副作用或记录不一致，原 `recovery_required` 核对边界优先，不伪装安全通过。新的子任务耗尽通知只作用一次，不扫描旧失败报告来再次暂停；用户明确从检查点继续后可重新调用模型，已完成工具不重放。

`model_retry_activity.py` 只在原生异步重试处理器周围观察失败及结束，不自写第二套重试循环。`ModelObserver.retry()` 把独立请求键、实际重试序号、上限和安全错误类别写入进程内的输出测量注册表；不保存异常原文。开始重试前即可观测，在退避和请求等待期间保留；成功、耗尽、取消和控制中断均清除对应请求状态，不误清除其他并行请求。

现有 `GET /api/v1/runs/{run_id}/output-rate` 返回可空的 `model_activity`，按 Run／Invocation 归属返回等待、接收内容或重试，以及 timeout、connection、service_unavailable、rate_limited 或一般暂时错误分类。根 Agent 查询排除子 Agent，显式子 Agent 不能读取另一 Run 的状态。暂停、终态与非运行的子 Agent 不返回旧活动，服务重启后不从历史推测当前重试状态。运行／等待仍不写数据库、消息、事件日志或检查点。

已安排的重试由 `ModelObserver.record_retry()` 通过 `storage/api/runtime_notices.py` 持久化：异步重试回调必须完成保存，再进入下一次请求；复用现有系统消息和同事务的 `message.completed` 事件，无新表或独立通知队列。内容只含 `model_retry` 类型、逻辑请求键、真实次数／上限及安全原因枚举；不保存异常原文、请求正文或凭据。通过现有会话消息索引限定查询范围，再按 Invocation＋请求键＋次数去重；不扫描所有会话的消息。同身份冲突拒绝，新增记录核对运行状态与 generation。已存记录可幂等读取，终态不能追加新记录。退避中取消保留已安排记录，但不宣称下一次请求已执行或成功。记录失败属于本地存储失败，不能借原模型异常触发外部请求重放。

规范上下文组装排除这些系统通知，因此展示不增加模型调用或输入 Token。客户端按原消息顺序将重试加入工具／思考活动组，并在轨迹保留；普通等待仅更新同一标题。API 字段仍兼容 rc.96，数据库仍为 current-11，无需清理开发数据；旧版本未保存的次数不回填。

## 独立 SDK 与受控传输

每次受管模型请求都会核对当时有效的授权。关闭 SDK 请求作用域时，传输层立即解除对作业授权回调的引用，已关闭的客户端可以被 SDK 暂时保留。若关闭时还有请求在等待授权，即使随后完成核对，该请求也会在交给网络传输前终止。两种情况均使用本机受控传输复现。[客户端关闭与在途授权回归](../../../CoreService/tests/integrations/test_provider_network.py)

全部 83 项内置接入支持显式安装的独立 SDK worker；新连接统一按需安装。原 13 项核心协议连接允许继续使用已有无 SDK 引用的冻结定义，避免破坏活动任务和恢复；手动安装升级并保存后，新运行使用指定的独立 SDK。Windows x64 覆盖 82 项安装入口，Apple 保留 macOS arm64 限制；实际安装仍受依赖兼容和平台条件检查。核心不捆绑独立虚拟环境或模型权重。

原生依赖按实际隔离环境导入，避免旧LangChain/OpenAI/HTTPX分支互相破坏核心依赖。第三方仍需要的协议/旧SDK消息转换是当前接入功能，不能因为应用不保留旧数据兼容就删除。

```mermaid
flowchart LR
    A[LangGraph / create_agent] --> B[核心SDKChatModel]
    B <-->|有界原生消息与公开结果| C[所选独立SDK worker]
    C --> D[核心受控HTTP派发]
    D --> E[授权、实时凭据、用户配置端点]
    E --> D
    D --> C
```

多数HTTP接入由核心逐请求校验目标和注入真实凭据，worker使用非秘密占位值；特殊云身份、签名、包装模型和非HTTP传输依其专用适配器验证，不能统一套OpenAI参数。同步SDK通过受控线程传输，不阻塞主事件循环；取消、超时、资源回收和全服务模型容量仍适用。

独立SDK环境是依赖隔离，不是OS沙箱。用户显式安装并信任第三方代码，当前实现不宣称任意恶意Python包都受核心HTTP代理约束。

## 安装流程

```powershell
zeekagent provider-runtime validate chatdeepseek
zeekagent provider-runtime install chatdeepseek --data-dir C:\path\to\service-data
```

安装结果给出 `sdk_runtime_ref`，必须使用同一服务数据目录并写入需要SDK的Provider定义。validate不下载；install才按完整哈希锁下载依赖和检查导入。仅接入允许目录中的SDK，不接受任意用户导入类。

桌面 `SDKInstaller` 另外支持随包离线初始化：`data/bundled-provider-sdks.json` 选择 15 项常见接入，`sdk_bundle.py` 核对当前发行锁与包内清单身份，`SDKEnvironments.install` 复用原安装、导入探针和原子发布，仅将依赖来源指定为受信 wheel 目录。pip 使用 `--no-index --find-links --require-hashes`，不连包索引；缺失、身份不一致或篡改的资源使初始化失败，不悄悄转为下载。构建脚本 `StudioClient/scripts/prepare-provider-sdks.py` 按完整锁下载、校验并去重，清单在资源全部准备后生成。原 `install`、源码例外与 CLI 哈希锁路径保持兼容。

已选安装优先于随包版本。只有显式 `upgrade` 重新解析线上当前兼容版本，不用新发行包自动替换旧的运行引用。工作任务和检查点继续绑定自己的不可变 SDK 摘要，数据库格式不变。

`provider_network.py` 为受控模型 HTTP 传输解析用户系统 HTTP／HTTPS 代理和绕过项，回环始终直连；只读取路由，不启用 ambient SDK 密钥、环境 TLS 替换或重定向。`provider_clients.py` 在注入凭据前继续执行逐请求目标及权限校验。此改动不影响工具网络策略、SDK worker 环境清理或客户端回环服务连接。

缺少目标平台锁时可在实际目标机器显式 `provider-runtime resolve`生成哈希计划，审阅后安装。锁1.0仅wheel；1.1的源码构建须显式source_builds和完整构建工具锁，不能缺哈希或自动补装未核验工具。代理须显式选择环境引用，代理值不写入计划/命令参数。

依赖、源码构建、CLI参数和逐Provider特殊配置见[用户配置指南](../../guides/providers-and-models.md)、[目标解析](../../archive/history/providers/sdk-resolution.md)、[源码构建](../../archive/history/core-service/features/source-builds.md)及具体接入文档；它们的历史版本数字只适用于所记录发行包，不自动保证今日供应商服务行为。

## 凭据、诊断与删除

凭据通过系统钥匙环或明确环境引用解析，不在Provider定义中写入明文。实际模型派发重新校验凭据撤销/轮换；删除env凭据仅删除引用，不删除宿主环境变量。钥匙环不可用报告设施问题，不提供主口令“解锁”兼容入口。

数据库重置后配置中保留的credential_ref可能指向不存在的记录；当前明确返回 `credential_missing` / `credential_unavailable`，提示重新配置认证，不能误报为模型不支持或简单网络故障。

| 诊断方向 | 处理重点 |
|---|---|
| credential_missing / revoked | 重建合法引用或更新认证，勿只改模型 |
| authentication_failed / permission_denied | 真实密钥、账号和模型权限 |
| model_not_found | 模型名称、协议、base_url和资源路由 |
| request_invalid | 能力、参数、输入/输出限额及协议组合 |
| timeout | 连接或读取在请求期限内未完成；不证明远端没有处理请求 |
| connection_failed | DNS、TLS、连接拒绝／重置等传输故障；可能在请求发送前或发送后出现 |
| rate_limited | 远端明确限流或容量不足，按暂时错误重试 |
| service_unavailable | 远端明确返回服务端暂时故障，按明确重试规则处理 |

诊断沿异常链优先保留安全的本地ServiceError，SDK分类不输出异常原文、HTTP正文/头、密钥或请求内容。无已知分类时保留通用失败，不伪造确定根因。

网络中断既可能立即表现为连接失败，也可能因连接没有及时断开而最终超时，不能统一归为后者。超时、传输失败和明确服务端错误分开提示；本地存储故障即使使用相同 HTTP 状态，也不冒充外部网络错误或进入外部重试。

Provider删除检查当前配置默认值、会话模型引用、Agent绑定、活动Run/Job、不可变工作流依赖、包装模型和备用引用。删除受阻返回依赖，不以服务商暂不可用作为绕过依赖的理由。先结束在途任务，明确清除/替换相应引用；无需保留历史旧配置兼容，但仍不能破坏当前任务冻结绑定。

## 源码与验收边界

| 入口 | 职责 |
|---|---|
| [provider_integrations.json](../../../CoreService/src/data/provider_integrations.json) | 83项权威接入目录 |
| [providers.py](../../../CoreService/src/domain/providers.py) | 执行Profile与发现资料 |
| [runtime.py](../../../CoreService/src/modules/execution/internal/configuration/runtime.py) | Run模型及依赖冻结 |
| [credentials.py](../../../CoreService/src/modules/execution/internal/application/credentials.py) | 凭据解析、缺失与撤销 |
| [provider_dependencies.py](../../../CoreService/src/modules/execution/internal/application/provider_dependencies.py) | 删除引用检查 |
| [provider_failures.py](../../../CoreService/src/modules/capabilities/models/internal/integrations/provider_failures.py) | 安全错误分类 |

真实 SDK 进程加模拟 HTTP 只证明适配链，不能写成供应商真实账号通过。Apple 需要受支持的 macOS、Apple Silicon 和系统模型；Windows 成功也不等于所有 Linux／macOS 锁、云身份、Docker 或包装 sidecar 实机通过。真实端点、部署、费用／配额和模型版本按[当前验收方法](../../verification/provider-acceptance.md)逐项核对；[历史账号矩阵](../../archive/verification/provider-acceptance.md)和[历史人工验收](../../archive/verification/core-service/user-acceptance.md)只保留当时证据，不能作为当前账号可用或最新价格的依据。

## 能力组合与 SDK 更新

`models/api/sdk_installation.py` 统一 inspect/install/upgrade；`SDKResolver.resolve(integration_id, ...)` 查询当前 PyPI 兼容版本，传入既有 `SDKRuntimePlan` 则保持原固定版本解析。解析结果继续使用原 schema 1.1 完整哈希计划。原生 OpenAI、Responses、Azure、Anthropic 及协议别名通过 `sdk_worker_core.py` 使用 owner 管理的 HTTP 资源，真实凭据只在核心受控请求边界注入。构造 HTTPX 传输时读取实际安装 SDK 的客户端类型，避免 HTTPX 与 HTTPX2 混用。

成功安装以原 manifest 和引用发布，再原子记录 `provider-runtimes/selected/<integration_id>.json` 作为未来安装的复用提示；该指针不是运行绑定，不被模型执行读取。手动升级失败不改变指针或旧环境；Provider 保存沿用 ETag、权限及配置事务，活动 Run／检查点继续保存原引用。新版本未知或内部适配不兼容时保留明确失败，不删除旧 SDK。

客户端删除全部静态模型预设；目录可见不表示某个模型已获授权。已发现模型可使用 SDK 精确条目补全初始资料并标明参考来源，但 SDK 最新版本不等于完整、官方保证的全模型能力列表；缺失值继续由用户确认，不填猜测值。公开 API 契约 rc.102 解除 Azure／1claw 定义中旧的“SDK 引用必须为空”约束，目标和云身份校验不变；数据库仍 current-11。


统一策略根据已声明协议组合选择结构化方式，真实执行仍接受本地校验、权限与恢复约束。升级使用新锁和新环境，不重绑定已有检查点。详见[能力组合及恢复边界](provider-capability-compatibility.md)，当前方法见[Provider 验收](../../verification/provider-acceptance.md)。
