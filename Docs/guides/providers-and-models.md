---
status: current
reviewed: 2026-11-07
---

# Provider、模型与 SDK

本文区分接入目录、模型声明、SDK 环境、凭据与真实模型验证。内置目录不列举模型名称或容量预设；模型来自账号发现或用户明确配置，配置改变后需要验证实际组合。

## 三种对象

| 对象 | 含义 |
|---|---|
| ProviderIntegration | 服务提供的接入目录：协议、可用状态、厂商条件、SDK 与平台信息。不是用户账号已经通过认证的连接。 |
| Provider | 用户或工作区保存的实际连接实例，包含地址、协议、认证引用和模型配置。名称只用于本地识别，不决定请求会发往哪个服务。 |
| ModelProfile | Provider 内可执行的模型声明，配置总窗口、输出、图片、工具、结构化响应及思考能力。 |

模型发现返回的 `DiscoveredModel` 是第四种只读结果，可能缺少容量和能力。发现结果中的 `max_input_tokens` 是提供方报告的输入指标，不等于 ModelProfile 的共享 `context_window_tokens`，也不是已删除旧模型格式的兼容入口。

## 新建与编辑连接

在「设置 → 服务商与模型」创建连接，或在「内置服务商」中选择接入。普通表单显示名称、协议、服务地址、认证和启用状态，按厂商需要显示目标字段。「模型与高级设置」默认折叠；Provider ID、资源版本不是用户编辑项。

已配置服务商的标题右侧统一排列作用域标识、启用开关、「编辑服务商」和「删除服务商」，不再提供此处的通用“更多操作”菜单。详情只保留「模型」和「连接」两个页面；原备用模型、嵌入模型专用页面及其组件已移除。已有备用、嵌入配置仍保留在定义中，普通连接编辑不会清空；如需调整这些高级字段，可在编辑窗口的「模型与高级设置」中操作。

协议必须与目标实际提供的接口匹配。OpenAI Chat Completions、Responses 和 Anthropic Messages 是不同协议；把服务商改名、发现到同名模型或读取 `/models` 成功，都不能证明某种推理协议可用。

创建时可选择用户或工作区作用域。编辑通过原 Provider 的来源作用域保存，不借用当前侧栏碰巧选中的工作区。未编辑的模型、能力、备用模型和其他定义保留，保存携带当前资源版本；连接变化时要求重新打开表单。

| 认证方式 | 行为 |
|---|---|
| 保留当前凭据 | 编辑时保留引用，已保存的 Key 不显示。 |
| API Key | 使用密码输入框，经 TypeScript 桌面桥接交 CoreService 的加密凭据存储，Provider 只记录引用。 |
| 环境变量 | 保存变量名，值由 CoreService 进程环境解析，不把值写入配置。 |
| 已有凭据 | 输入已注册凭据的 ID；该值不是密钥本身，也不是任意系统密钥环名称。 |
| 无认证 | 适用于明确不要求密钥的本机或其他接口，不是鉴权失败后的自动降级。 |

内置服务继承启动 Studio 的环境。新增或修改环境凭据后，应重启相应进程。共享 API Key、云身份密钥和专用认证种类按实际接入规则校验，不能仅换 UI 认证类型绕过目标要求。

凭据与 Provider 是两个操作，不是同一个后端事务。凭据保存后清空密码框；Provider 创建失败显示已保存引用，重试复用它和本次请求语义，不盲目撤销可能被其他资源使用的凭据。系统钥匙环失败不会改存明文。

## 模型容量、能力与思考强度

| 字段 | 当前语义 |
|---|---|
| `name` | 发送给目标服务的模型、部署或路由 ID，具体含义依接入而定。 |
| `context_window_tokens` | 正整数；默认表示共享输入与输出的总窗口，必须大于输出上限。显式独立输入类型时表示提供方声明的输入容量。 |
| `context_window_kind` | `shared`（默认）或 `input`（独立输入）。仅按提供方明确能力选择，不从模型名称猜测或擅自增加容量。 |
| `max_output_tokens` | 模型最大输出能力。当前可用性验证阶段直接作为单次请求上限和输出预留，计入输出的思考也占该容量；没有额外的阶段 Token 额度。 |
| `vision` / `image_media_types` | 用户声明的图片能力和适用类型，不从模型名称猜测。 |
| `tool_calling` | 实际支持工具调用。 |
| `structured_output` | 实际支持该接入所要求的结构化输出；仅支持 JSON Object 不自动等于严格 JSON Schema。 |
| `reasoning` | 用户声明的思考能力。 |
| `reasoning_effort` | 显式请求强度，省略或 null 表示使用 Provider 默认，不表示模型一定不思考。 |
| `reasoning_effort_levels` | 用户声明支持的档位，空列表表示未知。有声明时强度必须属于列表，档位不可重复。 |
| `capability_source` | 区分 declared/discovered/tested 来源；客户端手工修改模型保存为 declared。 |

当前可用性验证阶段已删除应用层 Token 额度。请求直接使用模型声明的最大输出能力；例如共享总窗口 1,000,000、最大输出 384,000，本阶段输入容量为 616,000。阶段、思考强度和摘要不再分配单独额度。完整列表及保留的容量校验见[历史 Token 预算移除记录](../archive/implementation/core-service/token-budget-removal.md)。明确独立输入／输出的模型使用 `context_window_kind=input`，不要直接拼成共享窗口；既有模型默认共享，不自动改变配置。

思考强度采用小写字母开头、长度 1–32 的字母/数字/下划线/连字符。配置强度或档位需要开启思考能力；关闭能力同时清除强度设置。SDK 与厂商实际支持的档位仍需单独确认，UI 的常用选项不是在线探测结果。

会话模型菜单可覆盖 `reasoning_effort`，选择默认表示继承该模型。切换模型时清除原会话强度，避免把一家的值带给另一模型。模型与强度变更用于后续轮次，已发出的请求继续使用冻结配置。

「使用默认模型」清除会话 `model_ref`，由服务继承解析 Agent、工作区和全局配置。全局会话/意图/摘要模型在「模型用途」配置；记忆提取和 embedding 有单独用途。没有可用配置时明确失败，不自动选择列表第一项。

## 用户级与项目级互相迁移

在「设置 → 服务商与模型」选中连接，点击「编辑服务商」。下方“已启用”旁边的「作用域」下拉框显示当前用户或工作区名称，选项包含“用户”和各个可用工作区；列表较长时可搜索或继续加载。选择不同目标后进入已选好目标的迁移预览，选择当前项不会发起迁移。有未保存改动时先保存，再选择作用域，避免丢失草稿；保存中或服务连接变化后不能进入迁移。

支持用户级与项目级互转，也支持工作区之间迁移。先预览，核对涉及的配置文件、会话引用、凭据副本和阻塞原因，再确认迁移。同名或同标识的目标连接不会被覆盖；已有会话不会自动换工作区，跨工作区移动会令源会话或配置失去访问时仍会拦截，需先明确处理依赖。

迁移会更新可迁移的会话模型引用和配置引用，保留原有任务历史、权限与检查点。运行中、排队、暂停待恢复的相关任务及不可变工作流版本等依赖会阻止迁移。用户级连接缩小到项目级时，如果全局默认值、其他项目或会话仍依赖它，也会阻止迁移；先明确调整这些引用，不会自动清空默认值或更换模型。

凭据需要改变作用域时，必须单独勾选同意复制。目标凭据获得新的引用并使用目标作用域，原凭据保留，供其他连接或已有记录使用；密钥内容不会展示。迁移不会自动启用原本禁用或因外部修改而失去授权的项目连接。将连接移到用户级后，仍需在「模型用途」显式选择并保存全局默认模型。

迁移要求服务处于空闲状态。连接中断或文件暂时不可写时，请在同一迁移表单中选择「继续迁移」；客户端保存不含密钥的原请求身份，服务根据持久日志继续，已完成的文件写入不会重复执行。服务重启也会尝试完成已接收的迁移。外部编辑与待迁移文件发生冲突时，会保留编辑并拦截相关配置使用，必须先处理冲突后继续原迁移，不会强行覆盖文件。

## 发现、测试与上下文用量

点击「发现模型」打开专用弹窗，支持按模型 ID 或名称搜索、多选和全选当前搜索结果。默认按服务商实际返回的创建日期从新到旧排序，无日期项排在最后，同日期或都无日期时按 ID 排序；不从模型名称猜测发布日期。已配置项标记为不可重复选择，切换搜索词保留已选项。长列表只在弹窗内滚动，不再占用设置页正文，也不保留原来的向下箭头分页按钮。

弹窗优先读取服务缓存并自动读完分页，不因重新打开页面而再次探测服务商；没有缓存时发起模型发现 Job，或由用户点击「刷新模型」显式获取最新目录。关闭再打开弹窗会复用尚未完成的 Job，不重复提交。发现、鉴权失败与需要恢复的操作仍展示真实状态和原因。

多选后点击「配置所选模型」，逐项确认容量与能力，再一次性保存。已知输入指标使用独立输入容量类型，未知值要求补全；不根据模型名称自动猜测工具、视觉或结构化输出能力。保存携带打开弹窗时的 Provider 版本，保留已有模型、凭据引用、连接、备用及其他定义；版本冲突保留本次草稿并显示错误，不自动覆盖新配置。发现结果本身不代表模型可执行，仍需有效 ModelProfile。不支持发现的部署或包装接入要求手工填写模型 ID。

连接测试和推理测试使用服务实际 Job。聊天测试依次检查文本、无副作用工具调用及原始消息续轮、结构化输出与本地 Schema 校验，并汇总请求用量。SDK 安装成功、目录发现成功和真实模型请求成功是三种不同证据。测试成功只说明该次请求通过，不能证明所有结构化格式、工具、图片和强度档位均支持。

运行、模型尝试、连接测试和发现共用安全错误分类。本地凭据缺失可能被 SDK 包装成连接异常，服务保留实际本地原因；远端错误分类不公开原始响应、请求或密钥。

上下文面板展示当前会话有效窗口、输入容量、预测整理点、输出能力及本地估算，Provider usage 单独记录。整理点由输入误差与近期增长决定，区别于物理容量；只读查询不会触发摘要，最后一次简短交付请求不代表整个工作窗口。实际 observed Context 也不证明远端收到请求或推理成功。null/缺失值保持未知，不补零、不推测默认档位；工具参数未被观测时，不能把空名字列表当成实际没有工具。上下文窗口保持当前会话归属，不随智能体列表切换；输出速度按所选 Agent 查询，估算不是账单。详见[当前上下文实现](../implementation/core-service/context-compression.md)。

## 内置接入与账号模型

全部 83 项接入统一只提供连接及 SDK 安装入口，不展示或自动写入静态“支持模型”清单。客户端只保留厂商显示名称、默认协议和地址；新连接的 `model_profiles` 为空，已有 Provider 的模型和容量设置不被覆盖。

连接后在「模型」页显式执行模型发现，按服务商当前账号实际返回的 ID 选择，或手工添加模型／部署 ID。不提供发现 API 的厂商会明确提示手工配置；发现失败不会换成预设列表。返回中缺少窗口、输出、图片或工具能力时保持未知，用户依据实际模型资料补齐并测试，不从 SDK 版本推断能力。

SDK 版本和模型目录是两件事：升级 SDK 解决调用适配，不能授予账号模型权限，也不能保证任意新模型兼容某种工具／思考／Schema 组合。例如 OpenAI 的[模型列表 API](https://developers.openai.com/api/reference/resources/models/methods/list)只返回账号可见模型及基本信息；其他厂商继续使用各自已实现的发现接口。

Ollama 需要已运行服务和已下载模型；Studio 不下载模型权重。vLLM、自有兼容接口和包装路由需要实际实例。地区端点需匹配账号和 Key，不自动将所有厂商请求发送到一个猜测地址。

## SDK 按需安装与手动升级

CoreService 提供 SDK 安装 CLI，没有公共安装 HTTP API。Studio 通过专用 `providerRuntime` preload 方法调用随包入口，接入包名固定来自允许目录，下载时查询当前 PyPI 兼容版本，生成完整哈希锁后安装。

```mermaid
sequenceDiagram
    participant UI as React
    participant Host as Electron Host
    participant Installer as Bundled SDK Installer
    participant Core as CoreService
    UI->>Host: providerRuntime / IPC
    Host->>Installer: Integration ID, Action, Managed Data Directory
    Installer->>Installer: Resolve Current SDK, Verify Hashes, Install or Reuse
    Installer-->>Host: Runtime Reference and Installed State
    Host-->>UI: IPC Response
    UI->>Host: Create Credential / Save Provider
    Host->>Core: Public HTTP API
```

桌面入口只接受登记的 integration ID、`inspect/install/upgrade` 和代理环境变量名。renderer 不能指定包名、版本、索引 URL、Python、脚本、数据目录或凭据。安装器使用 pip 的[公开解析报告](https://pip.pypa.io/en/stable/reference/installation-report/)，仅接受 PyPI 的 HTTPS 制品、完整 SHA-256、实际宿主平台和 Python 3.12；拒绝直接 URL、撤回版本、预发行包和任意源码构建。已有 Watsonx 的显式源码例外继续保持原版本及构建工具哈希锁，不扩大源码执行范围。

Windows 客户端随包提供 15 项常见接入的 SDK：OpenAI、Azure OpenAI、Anthropic、DeepSeek、Google Gemini、Groq、OpenRouter、Qwen、QwQ、Moonshot、Ollama、Mistral、Together、Fireworks 和 xAI。首次连接从本地哈希锁定的 wheel 资源初始化独立环境，无需访问 PyPI；相同依赖在安装包中仅保存一份。它们仍需用户配置相应凭据、服务地址或本地模型服务，SDK 不是模型权重，也不保证账号权限。

其他接入首次连接下载当前兼容 SDK，再保存凭据和 Provider；安装失败或取消不创建连接。同一接入已有安装优先复用，不在应用启动或打开设置时联网升级，也不会预先展开全部 15 个环境。全部 83 项接入覆盖安装机制，其中 Apple 仍受 macOS／设备条件限制；Windows 客户端不将平台不支持伪装成可安装。

「连接 → Provider SDK」提供「检查 SDK」「安装 SDK」及已有引用时的「升级 SDK」。手动升级重新解析当前兼容版本，安装到新摘要目录；通过导入检查后只更新编辑草稿，**保存连接后才应用**。检查不会覆盖已有引用。当前安装版本在结果中显示；后续自动升级尚未实现。

升级不原地改写旧环境，不修改活动任务和检查点的冻结引用，不重新执行已完成操作。新版本无法满足受控适配器依赖组合或导入检查时明确失败，原版本继续保留；“当前兼容版本”不保证等于上游任意破坏性主版本。涉及内部构造钩子的适配器仍受已审核版本组合约束，不能用升级绕过安全检查。

只有 managed 服务使用客户端本机安装路径。external 模式在实际服务主机解析、检查并安装新锁：

```powershell
zeekagent provider-runtime resolve <integration_id> --latest --output sdk-plan.json --data-dir <actual-data-directory>
zeekagent provider-runtime install sdk-plan.json --data-dir <actual-data-directory>
```

然后将返回引用保存到 Provider。原 `resolve` 不带 `--latest` 时继续按历史锁解析；已有锁可继续显式安装用于恢复。代理填写环境变量名，例如 `ALL_PROXY`，不传其值。SDK 安装不等于真实账号或模型调用验收，仍应执行「测试此模型」。数据库保持 current-11，无需清理开发数据。

## 模型请求的系统代理

模型发现、测试、推理和嵌入共用的受控 HTTP 客户端读取用户配置的系统代理，Windows 在没有环境覆盖时读取 Internet Settings；也支持 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 及系统绕过列表。只接受 HTTP／HTTPS 代理，回环本地模型始终直连。未配置代理时继续直连，不添加代理、不修改系统网络设置。

代理只改变到已授权服务端点的网络路线。每次请求仍检查端点、路径、模型与当前权限，凭据仍按作用域在派发前解析；TLS 证书校验保持开启，不读取环境中的证书替换项，不跟随跨地址重定向。客户端到本地 CoreService 的回环 HTTP 不使用该代理。实现使用 Python 的[系统代理读取接口](https://docs.python.org/3/library/urllib.request.html#urllib.request.getproxies)和显式 HTTP 传输参数，不直接打开 HTTP 客户端的全部环境信任。

SDK 下载代理与模型请求代理是两条路径：安装入口的代理环境变量只作用于显式联网安装／升级，随包离线初始化不使用网络。发现模型成功表示模型目录可达，实际推理仍需验证账号权限和模型参数组合。

## 厂商目标与云身份

这些配置仅在实际接入需要时填写，不是每个兼容接口都要配置的表单清单。

| 接入 | 目标与模型含义 |
|---|---|
| AzureChatOpenAI | 资源地址、API 日期版本；模型 ID 为部署名称。 |
| Shroud/1claw | Agent ID、上游服务商，使用其 Agent Key。 |
| Cloudflare | 账户 ID。 |
| Abso | fast/slow 路由名称。 |
| Vertex Gemini/Anthropic | 项目、区域、API 版本，模型为 Publisher 模型 ID。 |
| Bedrock | 区域、可选基础模型提示，模型 ID 或推理配置 ARN。 |
| Watsonx | API 版本、项目或空间、基础模型/部署及 IAM/Bearer 认证。 |
| OCI | compartment、方言、认证模式、profile 路径及服务目标。 |
| Kalibr | goal、tenant、已配置 Provider/模型的路由映射。 |
| SpendGuard | `local://spendguard`、底层模型引用、预算和外部 Sidecar。 |
| Apple | `local://apple-foundation-models`、system 模型和兼容 Mac 环境。 |

| 身份来源 | 凭据/前置条件 |
|---|---|
| Azure CLI | 服务主机已登录 CLI，按需填写 tenant/配置。 |
| Azure client secret | client/tenant 和凭据中的客户端密钥。 |
| Azure managed identity | 可用托管身份与按需 client/scope。 |
| Google ADC | 服务主机已有 ADC，按需绝对配置路径。 |
| Google service account | 凭据中的服务账号 JSON。 |
| AWS profile | 服务主机 profile/默认身份和按需配置路径。 |
| AWS keys | 凭据中的 access/secret 及可选 session token。 |
| Databricks profile | 服务主机 profile 和按需配置路径。 |
| Databricks OAuth | client ID 和凭据中的客户端密钥。 |

身份和文件路径在 CoreService 所在主机解析，要求绝对路径或 `~/`。Studio 不替用户登录 CLI，也不上传主机身份文件。无密钥身份清除互斥 Key 引用；有密钥模式继续使用凭据资源。

AzureChatOpenAI 使用云身份时可独立安装认证 SDK，引用放入 `cloud_identity.sdk_runtime_ref`。其他接入依实际目录要求使用主 SDK。无发现能力的部署/包装接入手工配置模型，不靠猜测制造“一键可用”。

## 删除与故障处理

Provider 健康状态和依赖引用是不同问题。一次运行失败不会清除会话选择，其他会话、默认设置、Agent、备用模型、工作流和活动任务也可能阻止删除。

删除页面展示实际依赖。用户明确点击解除某会话模型选择时，先重新读取该会话，再以版本条件提交 `model_ref=null`；若已经改选其他 Provider，不清空新的选择。历史消息和运行不删除，解除后仍由用户重新确认 Provider 删除，后端活动任务保护不会绕过。

| 错误类别 | 排查方向 |
|---|---|
| 本地凭据/环境/钥匙环不可用 | 检查引用、服务进程环境和存储；数据库重置不恢复配置中旧凭据 ID。 |
| 鉴权/权限 | 重新保存正确 Key，核对账号、区域、部署及模型授权。 |
| 模型/路由不存在 | 确认协议、服务基础地址和实际模型/部署 ID。 |
| 限流/配额 | 根据服务返回的重试信息和账号额度处理。 |
| 超时/连接 | 分清 SDK 本地初始化、网络和目标服务，不只看通用包装异常。 |
| 参数/结构化响应拒绝 | 核对该接入支持的参数和模型能力；不自动伪造能力或切换协议。 |
| 版本冲突 | 刷新 Provider，再审核保存。 |

相关代码位于 `src/features/providers/`、`src/features/conversation/ComposerSettings.tsx`、`CoreService/src/domain/providers.py` 和 `CoreService/src/modules/capabilities/models/internal/integrations/provider_failures.py`。使用入口见 [用户指南](studio-client.md)，SDK/运行时调试见 [运行与调试](studio-development.md)。历史 S108 凭据事故及历次厂商接入验收应放历史栏目，不作为本次真实推理通过证明。

## 能力组合验证与 SDK 更新

服务商测试会验证文本、工具续轮和当前结构化输出策略，普通回复成功不足以证明全部能力可用。SDK 升级使用新依赖锁和新环境，原检查点的冻结引用保留。详见[能力组合、升级及恢复边界](../implementation/core-service/provider-capability-compatibility.md)。
