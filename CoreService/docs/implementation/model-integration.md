# 模型配置与原生适配边界

[返回文档总索引](../README.md) · [实施记录](progress.md)

本页记录 I07b 已实现的配置读取与模型工厂。HTTP 发起对话、Provider 配置写入/发现/测试、fallback 和完整配置覆盖仍在实施，不应把本页示例视为全部 V1 已可使用。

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

协议测试使用 HTTPX2 MockTransport 提供真实协议格式，再经过原生 SDK 和 LangChain 转换；没有向真实 Provider 发请求。它验证解析、认证、撤销及重试，不代表网络、供应商账户、限额或各平台已联调。图执行、并发与预算、消息持久投影及恢复在后续批次接入。
