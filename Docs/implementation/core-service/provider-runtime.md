---
status: current
reviewed: 2026-10-31
---

# Provider、模型与 SDK：当前实现

本页区分目录登记、依赖安装、配置授权、凭据可用和真实模型验证。接入与平台版本从随包目录及锁读取，不把旧环境安装结果当作当前可用性。

## 目录、配置与可调用状态

随包Provider目录修订为 `2026-09-16.15`，包含83项接入、当前均为 `available`。目录保存稳定integration ID、原生包/类、可选协议、建议地址和限制，不自动创建用户Provider、不安装SDK、不下载权重、不测试真实账号。

| 状态 | 能说明什么 | 不能据此推断 |
|---|---|---|
| 目录 `available` | 适配器代码已实现 | 本机SDK已装、端点/模型存在、账号通过 |
| SDK计划validate | 锁结构、哈希和适用平台合法 | 环境已安装或可调用 |
| SDK安装/导入检查通过 | 指定独立运行环境就绪 | 供应商凭据/部署/模型能力就绪 |
| Provider定义与来源有效 | 配置可解析、引用和模型声明合法 | 远端会接受所有请求参数 |
| 显式模型发现/测试成功 | 此次操作的实际返回 | 后续服务版本、配额、凭据不变 |

`GET /api/v1/provider-integrations`读随包目录，`GET /api/v1/providers`读用户/项目有效定义，两者不同。模型列表GET读声明/发现缓存；远程刷新使用显式POST和Job，发现失败保留真实诊断，不拿预设列表冒充官方结果。

## 来源、冻结与激活

用户Provider配置与项目来源有明确覆盖、版本、摘要和诊断；修改通过资源ETag、文件摘要CAS和幂等操作协调，不直接编辑数据库来“修复”配置。Provider PATCH的 `definition`是整项替换，编辑者先读当前值，保留需要的字段。

Run接受时解析并冻结具体主/子/辅助/备用模型、Provider目标、资源版本和依赖。后续修改默认模型或Profile不偷偷改变已接受Run；实际派发仍校验当前启用、目标授权、凭据和实时权限。

模型资源按需打开：`open_run_models()` 首先只初始化主模型，主模型经过原有有界重试仍发生可重试错误后，才依次初始化后备候选；成功后不初始化其余候选。同一调用域内获取同一候选使用异步锁，退出调用域沿用资源栈清理，不跨运行缓存请求上下文或授权。后备模型仍使用接收时冻结的定义和顺序，初始化及实际请求均检查实时授权；权限撤销、永久 Provider 错误、本地存储故障和取消不通过换模型绕过。输入能力兼容检查及原生跨 Provider 消息转换继续生效。相关资源和启动测量见[启动等待与安全并行准备](agent-efficiency.md#启动等待与安全并行准备)。

项目级Provider的外部目标/执行依赖按当前授权规则激活。改变地址、协议、身份选项或候选依赖使原授权摘要不再匹配，不能用旧批准访问新目标。网络/MCP的授权与本机文件权限独立；选择full不自动激活任何外部模型地址。

## 执行模型和发现候选

执行用 `ModelProfile` 明确名称、`context_window_tokens`、`context_window_kind`、`max_output_tokens` 和工具／结构化／图片等能力。默认共享窗口从总容量扣除请求输出预留；明确声明独立输入容量时使用 `context_window_kind=input`，不能为扩大数字自行切换。物理容量规则见[上下文压缩](context-compression.md)。

`ModelProfile`不接受旧 `max_input_tokens`配置。实际 `Context.max_input_tokens`表示该次调用可用的物理输入容量；`DiscoveredModel`/候选中的同名字段是供应商已知元数据，保留其未知/null语义。不能把未知发现字段填成猜测值或自动改写执行Profile。

能力按具体模型而非Provider名称判断。目录静态multimodal说明和SDK过时profile不能覆盖用户对某模型的声明。新图片按当前能力校验；历史图片可仅在本次输入投影中省略并记录，原始历史/产物保留。

声明支持structured output不保证兼容网关同时实现工具、流式和严格Schema。返回Markdown的验证报告属于格式违约；格式补救只处理报告形状，不重跑工具，也不证明模型业务结论正确。

## 独立 SDK 与受控传输

13项复用核心受控客户端，70项使用按需安装的独立SDK worker；其中现有锁覆盖69个Windows x64/Python3.12接入和Apple的macOS arm64/Python3.12。核心wheel仅含桥接与锁，不捆绑这些虚拟环境、容器镜像或模型权重。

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
| rate_limited / timeout / connection_failed | 配额、网络、TLS、服务连接与请求期限 |
| service_unavailable | 服务商返回错误，按明确重试规则处理 |

诊断沿异常链优先保留安全的本地ServiceError，SDK分类不输出异常原文、HTTP正文/头、密钥或请求内容。无已知分类时保留通用失败，不伪造确定根因。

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

统一策略根据已声明协议组合选择结构化方式，真实执行仍接受本地校验、权限与恢复约束。升级使用新锁和新环境，不重绑定已有检查点。详见[能力组合及恢复边界](provider-capability-compatibility.md)，当前方法见[Provider 验收](../../verification/provider-acceptance.md)。
