# 模型配置与原生适配边界

[返回文档总索引](../README.md) · [实施记录](progress.md)

本页记录配置读取、模型工厂和已接入的后台对话。Provider 配置写入/发现/测试、fallback、工具及完整配置覆盖仍在实施。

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
          max_input_tokens: 8192
          max_output_tokens: 1024
          vision: false
          tool_calling: false
          structured_output: false
```

名称、端点及能力仅为示例，须根据实际服务声明。配置 `enabled` 的授权语义遵循 D28；运行集成必须在每次实际请求前重判启用状态、授权目标和凭据可用性。缺省为停用。配置文件不存在默认模型字段时，可由启动参数 `AppSettings.default_model_ref` 或 `ZEEK_DEFAULT_MODEL` 提供；文件中的显式 null 清除该兜底选择。

当前用户数据目录中的 Provider 可实际执行；项目配置可引用用户 Provider，但项目自身声明的 Provider 在显式激活资源接口交付前返回依赖诊断。项目文件中的 `enabled: true` 不能代替用户授权。每次请求仍重新检查 Provider 的启用状态、协议、目标及凭据；接受时冻结的模型不会因排队期间修改配置而被替换。

## 发起后台对话

在配置模型并启动服务后，可在 PowerShell 中执行：

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
$session = Invoke-RestMethod -Method Post -Uri "$base/sessions" `
  -Headers @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() } `
  -ContentType 'application/json' `
  -Body '{"workspace_id":null,"execution_mode":"trusted_local"}'
$accepted = Invoke-RestMethod -Method Post -Uri "$base/sessions/$($session.id)/turns" `
  -Headers @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() } `
  -ContentType 'application/json' `
  -Body '{"input":{"content_blocks":[{"type":"text","text":"Explain what you can help with."}]}}'
curl.exe -N "$base/events?run_id=$($accepted.run_id)"
```

接受响应为 202，后台工作由服务持有。重复相同幂等键及请求只返回原接受结果；断开 SSE 或创建请求的客户端不取消工作。可通过 Run 与 snapshot 读回完整状态。`cancel` 和 `inputs` 同时需要 `Idempotency-Key`、读取到的 `ETag` 作为 `If-Match`，以及请求中的目标 generation；精确字段见 [API 文档](../api/api-reference.md)。

当前外层 StateGraph 负责上下文、阶段记录和 checkpoint，内层原生 create_agent 负责模型调用。工具尚未注册，因此意图、验证和修复按原因跳过；Plan 提供计划并等待显式切换，不能执行文件修改。图片的协议适配已存在，但服务 Artifact 解析器尚未接入，图片运行会明确报依赖缺失。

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

## 验证边界

协议测试使用 HTTPX2 MockTransport 提供真实协议格式，再经过原生 SDK、LangChain、StateGraph、SQLite Saver 和业务投影；没有向真实 Provider 发请求。已验证 HTTP 接受、断开后继续、排队/并发、引导、取消、时长暂停、关闭清理及重启队列。它们不代表供应商账户、真实网络、恢复全部中断现场或各平台已联调。
