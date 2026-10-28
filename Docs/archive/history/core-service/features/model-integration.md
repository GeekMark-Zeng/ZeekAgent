---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 模型配置与原生适配边界

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回文档总索引](../../../legacy-documentation-home.md) · [实施记录](../implementation.md)

本页记录 Provider 管理、模型发现、聊天/embedding 连接测试、配置读取、模型工厂、备用模型和后台对话；早期实施说明按其记录时间阅读。

2026-10-13：模型错误诊断增加本地异常链识别与安全分类。缺失的已保存凭据返回 `credential_unavailable`／`reason=credential_missing`，不会因 SDK 包装而变成笼统的连接错误。运行、模型尝试、Provider 探测和模型发现共用安全诊断；远程错误仅暴露分类及 HTTP 状态，不发布原始响应或密钥。Provider 删除仍校验当前引用；客户端提供具体引用说明和明确的会话解绑操作。见[管理与修复说明](../../../../guides/providers-and-models.md)。

当前 I07m3t / rc.56：83 项目录中 61 available / 22 pending，48 个 SDK worker 和 13 项核心客户端；六种协议含新增 cohere_chat，原始三种自定义协议保持兼容。工具、图片、思考和模型发现按具体接入说明与模型配置使用，见 [Cohere V2](../../providers/cohere-sdk.md) 及[完整能力清单](../../../overview/current-capabilities.md)。

历史 I07m3c / rc.52：当前目录为 **19 项 available / 64 项 pending**。新增 Gemini Developer API、Ollama、Groq、OpenRouter、Qwen/QwQ、Moonshot 原生 SDK，已有 DeepSeek 保留；详细平台锁、原生参数及发现路径见 [SDK 说明](../../providers/sdk-runtimes.md)。下文早期阶段的 11/12 项数字保留当时范围；当前完整状态及逐次更新见[能力清单与末尾历史](../../../overview/current-capabilities.md)。

## 模型选择

D39 已确认：本轮显式模型 → 会话模型 → 主 Agent 显式模型 → 工作区 `model_ref` → 服务 `default_model_ref`。本轮省略表示继续查会话；显式 null 跳过会话选择。无可用选择时返回缺少配置诊断，不猜测 Provider 或能力。

引用格式为 `provider/model`，按第一个 `/` 分割，模型名称可包含后续 `/`；Provider 可用名称或配置中的资源 ID。项目同名 Provider 覆盖用户定义；停用的覆盖项不会回退为用户配置。选择结果包含 Provider 定义、能力声明及选择来源，交由运行接受流程冻结。

当前读取用户数据目录的 `config.yaml` 和项目 `.zeek/config.yaml`。JSON 也是可接受的 YAML 子集；拒绝重复键、非字符串键、非有限数、对象构造标签、别名展开和越界链接，读取上限 4 MiB。秘密只使用 `credential_ref`，不放在文件中。

用户配置示例：

```yaml
schema_version: '1.0'
settings:
  default_model_ref: local/example-model
providers:
  local:
    enabled: true
    definition:
      name: local
      protocol: openai_chat
      base_url: http://127.0.0.1:11434/v1
      model_profiles:
        - name: example-model
          context_window_tokens: 8192
          max_output_tokens: 1024
          vision: false
          tool_calling: false
          structured_output: false
```

名称、端点及能力仅为示例，须根据实际服务声明。配置 `enabled` 的授权语义遵循 D28；运行集成必须在每次实际请求前重判启用状态、授权目标和凭据可用性。缺省为停用。配置文件不存在默认模型字段时，可由启动参数 `AppSettings.default_model_ref` 或 `ZEEK_DEFAULT_MODEL` 提供；文件中的显式 null 清除该兜底选择。

当前用户数据目录中的 Provider 可实际执行。项目文件中的 `enabled: true` 不能代替用户授权：目录先返回 `enabled: false` 和 `activation_required`，用户通过 Provider PATCH 显式启用，或通过创建接口设置 `enabled: true` 后才可使用。每次请求重新检查启用状态、端点、凭据引用及未完成配置写入。启用记录绑定目标和凭据，外部修改目标使旧授权失效；运行冻结的具体模型、能力和 Provider 身份保留，不会被后续模型列表修改或同名项目覆盖重定向。

## Provider 管理

- `POST /providers` 使用 `Idempotency-Key`；`write_scope` 明确为 user 或 workspace，workspace 必须给出已注册的 `workspace_id`。创建、重复请求和恢复后的请求返回同一结果。
- `GET /providers` 返回用户有效目录；带 `workspace_id` 时按项目同名覆盖返回有效目录。已知稳定 ID 仍可读回被覆盖的用户资源；名称和 ID 都可用于模型引用。
- `PATCH /providers/{id}` 和 DELETE 使用 `If-Match`；definition 和列表整项替换。外部文件编辑会更新资源版本，保存前再核对具体定义及原始文件摘要，防止覆盖并发编辑。
- `GET /providers/{id}/models` 返回已声明模型与缓存的发现条目，使用冻结分页；同名时显式声明优先，不因读列表访问远端。
- 删除只移除可写来源，保留历史版本。当前会话、非终态 Run、默认模型或 fallback 仍引用它时返回依赖诊断。

稳定资源 ID 与来源作用域绑定，不依赖文件遍历顺序。读取发现不会改写配置；显式保存采用规范 YAML，保留其他 Provider 和 settings 的值。保存过程有持久变更意图：文件原子替换后才发布资源与启用记录；数据库发布失败可恢复，外部编辑冲突不会被覆盖。尚未完成的写入暂时阻止该来源的目录发布和模型派发，健康/能力接口报告恢复诊断。

凭据不存在、环境变量缺失或系统钥匙环不可用时返回诊断，配置文件始终只保存凭据引用。启用 Provider 只授权其声明用途，不触发连接测试或模型费用。

## 模型发现与未知能力

`POST /providers/{id}/models/discover` 显式创建发现 Job，支持 OpenAI Chat/Responses 的模型列表与 Anthropic 分页列表。调用官方 SDK，不实现另一套协议解析。发现不要求预先配置 model_profiles，也不发聊天请求。

D41 的 `DiscoveredModel` 以 `kind: discovered` 区分执行配置，保留模型调用标识和 Provider 返回的已知信息。OpenAI 列表中的上下文/能力缺失值保持 null；Anthropic 明确返回的 false 与字段缺失区分。tool_calling 等未提供能力仍是未知。source=provider 表示端点声明，不能当作连接测试证明；LangChain 静态资料不自动填入发现字段。

缓存和 Job 结果在同一业务事务发布；失败保留上次成功缓存，较早接受的 Job 迟到时不覆盖新缓存。缓存绑定端点与凭据作用域，目标变化后不再显示旧目标的缓存。发现不改写 config.yaml，不自动填入执行用 ModelProfile；用户须显式补齐并保存执行配置。

请求前重新检查启用状态、目标和凭据；发现仅允许 GET 模型列表端点，不跟随重定向。累计响应受配置的字节限制，拒绝编码响应以避免解压绕过限制；重复分页会停止并报错。GET 模型列表始终只读本机声明/缓存。

## 显式连接测试

`POST /providers/{id}/tests` 以 `Idempotency-Key` 接受后台任务，返回 Job ID；通过 `GET /jobs/{id}` 查询结果，或从服务事件流观察 `job.status`。当前已支持三种聊天协议，使用原生模型适配发送一次短请求，输出上限为配置值与 32 的较小值，不启用自动重试和备用模型。多个模型时必须明确 `model_ref`；只有一个模型时可省略。

客户端断开后测试继续；与正常对话共享模型并发限制。Job 成功完成只表示测试流程完成，`result.valid` 表示端点测试是否通过；失败诊断不回显供应商原始错误或秘密，无法获得的用量保持未知。运行中或待核对的测试会阻止删除其 Provider。

停机取消在途 I/O，尚未确认的测试结果进入 `recovery_required`，不自动重复可能产生费用的请求。用户可查看结果后显式发起新的测试。

## 独立 embedding 与连接测试

Provider 可配置 `embedding_profile`，其中 base_url、model、credential_ref 独立于聊天模型；协议固定为 OpenAI 兼容 embedding，即使父 Provider 使用 Anthropic 聊天也不改变。启用 Provider 表示授权其明确声明的 embedding 目标；每次派发重新检查当前目标、凭据、启用状态及项目显式激活指纹。

D42：dimensions 是期望向量/Store 索引宽度；新增可空 request_dimensions，仅显式设置时发送给端点，并要求等于 dimensions。不自动把必填的向量宽度作为远端请求参数，兼容固定维度服务。响应必须包含匹配输入数量、顺序索引、预期宽度和有限数值，拒绝布尔值、缺项或错误维度。

D43：向现有 Provider tests 接口提交 `{"test_kind":"embedding"}`，使用该 Provider 的独立配置；model_ref 不允许同时出现。无需配置聊天 Profile。任务共享模型并发限制、持久 Job、幂等和停机核对规则，不自动重试/fallback，不跟随重定向；缺配置返回 503，不改成聊天探测。

适配器复用 [OpenAIEmbeddings](https://reference.langchain.com/python/langchain-openai/embeddings/base/OpenAIEmbeddings)，注入服务拥有的原生 SDK 客户端，设置 `check_embedding_ctx_length=False` 和 float 编码，直接发送文本，避免假定兼容服务采用 OpenAI tokenizer。SDK 的 raw response 入口用于在类型转换前校验向量并记录真实 usage，随后仍交回原生解析与 LangChain。缺失 input/total 用量为 null，费用不猜测。累计响应字节有上限，不接受压缩编码响应。该实例可供官方 Store 接受的 Embeddings 接口使用；记忆 CRUD、索引选择和检索尚在 I16 实施。

## 发起后台对话

在配置模型并启动服务后，可在 PowerShell 中执行：

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
$started = Invoke-RestMethod -Method Post -Uri "$base/sessions" `
  -Headers @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() } `
  -ContentType 'application/json' `
  -Body '{"workspace_id":null,"execution_mode":"trusted_local","input":{"content_blocks":[{"type":"text","text":"Explain what you can help with."}]}}'
$session = $started.session
$accepted = $started.run
$session.title
curl.exe -N "$base/events?run_id=$($accepted.run_id)"
```

首条消息创建响应为 201 SessionStarted，包含临时 session.title、已接受的 run 和后台 title_job_id；正式标题及独立用量通过 Job/Session 读取；后续 turns 才返回 202。不要重复发送首条消息。后台工作由服务持有。重复相同幂等键及请求只返回原接受结果；断开 SSE 或创建请求的客户端不取消工作。可通过 Run 与 snapshot 读回完整状态。`cancel` 和 `inputs` 同时需要 `Idempotency-Key`、读取到的 `ETag` 作为 `If-Match`，以及请求中的目标 generation；精确字段见 [API 文档](../../../reference/api/api-reference.md)。

当前外层 StateGraph 负责上下文、阶段记录和 checkpoint，内层原生 create_agent 负责模型及工具调用。I10a/I10b 已在就绪的受信任本机会话副本中注册普通文件读写工具，见[交付边界](../workspace-tool-evolution.md)；意图分类、验证和修复仍按原因跳过。Plan 可读取文件、将计划写入 .plan；实现其他文件修改前仍须显式切换到 Build。服务 Artifact 图片解析已接入三种模型协议，按主模型/备用模型能力验证。

`settings.limits` 的全局并发、事件保留和升级备份配置在启动时生效；目前修改这些服务参数后需要重启。每轮运行时长、工具超时等限制在接受时重新读取并冻结。默认模型请求并发 10、活动运行时长 3600 秒，时长达到上限时暂停并结束在途请求；恢复接口交付前可显式取消释放会话。V1 只展示 token/费用，未知值保留未知，不接受 token/费用硬预算字段。

服务重启会领取持久的 queued 任务；中断的执行保持 `recovery_required`，不猜测它已经安全完成。模型模式与选择在下一轮生效，引导在当前模型完成后的安全边界进入新代次。模型输出、公开 reasoning、真实尝试和用量持久保存，checkpoint 与业务身份核对后才发布确认事件。

主运行显式关闭 LangSmith 远程 tracing，宿主环境变量不会开启未经配置的遥测；公开执行记录仍保存到本机数据库。后续外部观测配置由对应模块接入。

## 原生协议与薄适配

| 协议 | 原生组件 | 已验证行为 |
|---|---|---|
| OpenAI Chat | ChatOpenAI / OpenAI SDK | 流文本、公开用量、受控认证头 |
| OpenAI Responses | ChatOpenAI，显式 use_responses_api | 原生事件转换、用量、禁用隐式 previous_response_id 和服务端存储 |
| Anthropic Messages | ChatAnthropic / Anthropic SDK | 原生文本流、起始/末尾用量兼容、受控认证头 |

不重新实现三种协议解析器。当前固定的 ChatAnthropic 没有公开的 SDK 客户端注入字段，因此用独立薄子类覆盖客户端所有权入口；消息转换仍委托原组件。部分合法流仅在 `message_start` 提供输入用量：只为末尾未提供的字段补入起始值，末尾明确值优先，不叠加两份输入用量。

模型工厂只支持受控异步路径。SDK 不自动选择宿主环境凭据；每次发送前调用必需的授权回调，实时解析凭据引用，校验端点范围，不自动跟随重定向或代理环境变量。同步传输明确拒绝。HTTP 客户端关闭受有界取消保护。

重试复用原生 ModelRetryMiddleware：首次请求后最多三次指数退避重试，SDK 自带重试关闭。仅明确瞬时模型错误可重试；SDK 包装的权限拒绝等服务错误按原始原因判断。失败向运行层抛出，不生成伪装成正常回答的失败消息。

备用模型通过 Provider 的 `fallback_model_refs` 按顺序配置，例如 `["secondary/model-name"]`。接受运行时从同一组来源文件解析并冻结这些具体模型；重复模型和主模型自身引用去重，不递归扩展备用 Provider 自己的列表。声明的引用必须可解析，后续配置修改在下一轮生效。

派发复用原生 ModelFallbackMiddleware 的模型替换和跨协议缓存标记处理，每个候选使用统一的三次重试策略。只对瞬时模型错误尝试备用模型；权限、参数、引导、取消和本地存储故障不触发新的模型 I/O。图片、工具调用和结构化输出与候选能力不兼容时跳过该候选；I17b 已接入[输入估算与超限暂停](../context-execution-evolution.md)，已进入备用链的容量不足候选可以跳过；主模型超限不自动切换模型。自动摘要和完整上下文管理继续实施。

全部瞬时模型请求失败时 Run 暂停，保留调用/尝试、部分输出和 checkpoint，等待后续恢复操作；也可显式取消释放会话。每个 Attempt 及用量事件记录本次选定的 `model_ref`，失败尝试的未知用量仍保持未知，不因备用模型成功而将前面请求当作零用量。

## 验证边界

协议测试使用 HTTPX2 MockTransport 提供真实协议格式，再经过原生 SDK、LangChain、StateGraph、SQLite Saver 和业务投影；没有向真实 Provider 发请求。已验证 HTTP 接受、断开后继续、排队/并发、引导、取消、时长暂停、关闭清理及重启队列。它们不代表供应商账户、真实网络、恢复全部中断现场或各平台已联调。

## 历史输入与模型切换（版本 32）

新运行对历史图片按所选模型能力转换：不支持 Vision 或对应 MIME 时，仅在本次输入中放入明确的图片省略说明，保留同一消息的文本和稳定来源。富工具结果中的图片采用同一规则，仍保留工具调用/结果配对及文本；完整原始结果与图片产物不修改。Context 的 historical_image_omitted 诊断给出消息、块或内容位置及原因，切回兼容模型后仍可展开原图。

当前轮次新提交图片按模型能力契约校验，不自动降级新输入。显式重放保留冻结输入规则。消息固定及 protected_context_incompatible 特殊分支已在 S106 移除。

手动摘要把图片和工具调用当作被引用的历史资料，因此本地的引用结构校验不要求摘要模型具备 Vision/工具执行能力。真实模型绑定及权限不变，摘要请求只接收引用文本，不执行历史工具或声称看见未提供的图片。预览 token 计量基于引用投影，最终原图展开仍受完整输入保护。

## 总上下文窗口与思考强度（I07j / I07k）

推荐填写 context_window_tokens 和 max_output_tokens；例如总窗口 128000、输出上限 8000，服务可用输入额度为 120000。计算涵盖完整输入估算：系统提示、历史、记忆、工具定义/结果和结构化输出格式。自动压缩以可用输入额度触发，各候选模型和子调用独立计算。不要把输出上限填写成总窗口，两者相等或倒置会被拒绝。

旧 max_input_tokens 继续表示输入额度，不能与新字段同时填写；旧文件、冻结运行和序列化摘要保持原样，不自动加总或二次扣减。Provider API 的模型列表可以原样读回新配置，目录补全显示总窗口、输入额度和输出上限。发现结果保持供应商原始已知字段，不臆测总窗口。具体边界见[上下文限制](../context-execution-evolution.md)。

ModelProfile 现支持 reasoning_effort。通过现有 Provider 创建/PATCH 的 model_profiles 保存；这是具体模型配置，随接受运行冻结，后续修改在新运行生效。主/子 Agent、备用模型和辅助模型各使用自身 Profile；不会把主模型的档位强加给其他模型。本阶段没有新增会话级或本轮强度覆盖字段。

```yaml
reasoning: true
reasoning_effort: high
reasoning_effort_levels: [low, medium, high]
```

reasoning 仍是能力声明。配置非空强度或档位列表要求 reasoning=true；档位必须唯一，已声明列表非空时，请求强度必须在列表中。省略强度或 null 不传参数；空列表表示未知，允许显式档位，但不代表端点必定支持。字符串不限制为某家供应商的固定枚举，接受小写字母开头、总长 1–32 的字母/数字/下划线/连字符。空字段不改变旧 Profile 序列化和冻结配置摘要。

LangGraph 无需新增思考节点，继续使用原生 create_agent 和 [LangChain 思考参数](https://docs.langchain.com/oss/python/langchain/models#reasoning)。当前三种协议原生映射如下：

| 服务协议 | 实际请求参数 |
|---|---|
| openai_chat | reasoning_effort |
| openai_responses | reasoning.effort |
| anthropic_messages | output_config.effort |

自定义端点沿用选定协议；端点未实现参数或具体模型不支持时返回真实调用失败，不静默忽略或更换档位。Anthropic 等平台的 thinking 语义由已固定的原生适配器处理，本服务不把所有模型都强设为 adaptive。Context.reasoning_effort 是本次请求值，null 不代表模型没有思考，也不猜测供应商默认档位。

[OpenAI 的思考模型说明](https://developers.openai.com/api/docs/guides/reasoning)指出思考 token 占用上下文，并纳入输出 token 额度；服务不在 max_output_tokens 之外再加一份同样的思考预留。只输出 Provider 公开返回的信息，不把内部思考 token 数当作可读取的完整思考文本。本机 token 估算并非 Provider 精确计数或窗口能力保证。


## 图片能力声明优先（I07l）

执行资格依据具体 ModelProfile.vision/image_media_types。LangChain 聊天目录的多模态列以及 SDK 自带的静态 profile 仅是能力资料，不能覆盖用户对具体模型的设置，也不能用 ChatXXXX 类名建立图片黑名单。服务把用户声明传入原生模型的 profile，LangChain 官方支持[覆盖过时的模型资料](https://docs.langchain.com/oss/python/langchain/models#model-profiles)。

V1 沿用已确认的文本＋图片输入范围。上传后的图片产物通过原生消息格式传入模型；原始历史和产物保留。vision=false 仍是用户明确关闭图片输入；格式限制依 image_media_types 生效。实际适配器无法编码或端点拒绝图片时报告真实失败，不能据此预先禁用同 Provider 下所有模型。自动模型发现只提供独立缓存，不能改写已声明的执行 Profile。

验证使用三协议实际请求和原生 Agent，并以 SDK 中 image_inputs=false 的模型标识路由到本地模拟端点，证明显式 vision=true 仍会发送图片。这个测试不声称该标识对应的真实云模型支持图片。真实 DeepSeek 等端点是否支持特定模型输入，需要按账户模型和接口再测。

## 全目录扩展的实施边界（I07m）

2026-09-13 新增要求将官方聊天目录的全部 83 项视为内置接入类型，范围超过初版三协议。已完成[前 33 项](../../../reference/providers/provider-native-evidence.md)和[后 50 项](../../../reference/providers/provider-community-evidence.md)的构造与依赖核查。I07m2a 现将全部 83 项作为随 wheel 发布的内置目录，提供两个只读 API；I07m3a 进一步接入 ChatDeepSeek worker，仍有 71 项特殊/独立 SDK 运行入口未实现，目录如实返回 pending。

下一阶段继续特殊工厂和按需安装的独立环境。多项最新集成包仍依赖 langchain-core<0.4，与本服务 1.x 无法共装；不同 SDK 的 OpenAI/HTTPX 依赖也互相冲突，因此不能提供把所有包硬装进核心环境的 extras。依赖隔离、模型消息桥接、特殊云认证、平台限制和真实调用证据会单独验收；安装只下载所选接入需要的包。目录的多模态标注始终不参与这层执行资格判定。


## 内置目录与已接通的协议（I07m2a）

GET /api/v1/provider-integrations 返回完整目录，GET /api/v1/provider-integrations/{integration_id} 返回单项。目录与用户/项目的 Provider 配置资源分开；不自动创建端点或安装 SDK。当前 83 项与 2026-09-13 官方目录逐项对应，稳定 ID 由目录原名转小写、非字母数字折为连字符，用户以实际返回的 ID 为准。

| 可用条目 | 协议 |
|---|---|
| ChatOpenAI | openai_chat、openai_responses |
| ChatAnthropic、ChatAnthropicTools | anthropic_messages；后者明确别名到当前原生 ChatAnthropic |
| vLLM、Auxen、DaoXE、FuturMix、Snowflake Cortex REST API、TokenMix、Tuning Engines | openai_chat |
| Synthorai | openai_chat、anthropic_messages |

以上 11 个条目共 13 个选择组合复用既有受控原生客户端，没有另写 wire 解析器。可以通过 POST/PATCH ProviderDefinition 配置 integration_id、protocol、base_url、credential_ref 和 model_profiles。default_base_urls 仅为建议，部署专用地址仍需用户明确填写；不限制用户自定义端点。创建/修改参数不会把 directory flags 加入能力筛选，vision 和 reasoning_effort 仍完全使用具体 Profile。

示例（模型标识和能力须按自己的端点配置）：

```json
{
  "name": "my-vllm",
  "integration_id": "vllm",
  "protocol": "openai_chat",
  "base_url": "http://127.0.0.1:8000/v1",
  "model_profiles": [{
    "name": "my-model",
    "context_window_tokens": 32768,
    "max_output_tokens": 4096,
    "vision": true,
    "image_media_types": ["image/png", "image/jpeg"],
    "tool_calling": true,
    "structured_output": false
  }]
}
```

integration_id 省略或 null 不进入序列化，旧 Provider 激活指纹和冻结运行保持原样。显式设置后参与运行冻结和项目激活指纹；文件改换类型使旧项目授权失效，重新启用也不能改写旧运行已冻结的类型。未知、pending 或协议不匹配的类型在创建/PATCH 时返回 422，不激活半成品。pending 表示服务尚未实现该原生适配器，不代表供应商或模型不支持图片；已有自定义协议配置继续按其明确协议执行。

本阶段验证使用本机原生 SDK 与模拟端点，包含 13 种选择的图片/思考请求、配置读回、错误拒绝、项目重新激活和冻结目标。没有调用这 11 家真实端点，也未安装其余可选 SDK。目录已纳入 wheel 资源，真正的隔离运行安装入口由 I07m3 承接。


I07m3a 增补：ChatDeepSeek 已通过独立 SDK 环境接入，使用 sdk_runtime_ref，当前目录为 12 项 available / 71 项 pending。上表 11 项的原客户端路线保留；安装、HTTP 代理、消息/工具/错误映射和具体限制见[SDK 运行文档](../../providers/sdk-runtimes.md)。ProviderDefinition 的旧请求/序列化保持兼容，新功能对严格客户端的影响单列于[API 变更记录](../../../reference/api/breaking-changes.md)。
