# CoreService 模型参数支持核对

核对日期：2026-09-13。范围为当前仓库的 OpenAPI、Python 数据模型、模型构造及上下文运行逻辑。仅读取服务端源码并执行无写入的模型校验，没有修改 CoreService 代码。

## 结论

| 用户希望配置的内容 | 当前服务端支持情况 | 客户端本次处理 |
|---|---|---|
| 模型思考强度，如 low／medium／high | 不支持。没有思考强度字段、思考预算字段或对应请求参数映射 | 不增加无效的选择器 |
| 最大上下文窗口与最大输出 Token，省略输入 Token | 不直接支持。没有独立的总上下文窗口字段，输入上限仍为必填 | 保留输入和输出上限，不擅自改名或换算 |
| 最大输出 Token | 支持，使用 `max_output_tokens` | 保留现有配置 |
| 公开推理输出能力 | 支持布尔声明 `reasoning` | 保留现有能力开关；它不表示思考强度 |

## 思考强度的证据

- [ModelProfile](../../CoreService/src/zeekagent/domain/providers.py) 只有 `reasoning: StrictBool = False`，没有 `reasoning_effort`、`thinking_budget` 或档位枚举。
- [SessionCreate／SessionPatch](../../CoreService/src/zeekagent/domain/resources.py)、[TurnCreate](../../CoreService/src/zeekagent/domain/runs.py) 与 [OpenAPI](../../CoreService/docs/api/openapi/openapi.json) 没有会话／轮次层的思考强度覆盖参数；Agent 定义也只引用模型，不提供该参数。
- [ModelFactory.open](../../CoreService/src/zeekagent/integrations/models.py) 将 `reasoning` 放入模型能力资料的 `profile.reasoning_output`，没有向 OpenAI Chat、Responses 或 Anthropic 请求传递思考强度／预算设置。
- [StrictModel](../../CoreService/src/zeekagent/domain/models.py) 使用 `extra="forbid"`，因此不能通过在配置 JSON 中添加未知字段来绕过接口限制。

这里核对的是 CoreService 的暴露能力，不是对截图中某个模型厂商能力的判断。模型或 SDK 自身即使有相关参数，当前 CoreService 也没有对应配置入口与请求映射；客户端不能指定思考档位。

## 上下文窗口与输入上限的证据

`ModelProfile` 必填 `max_input_tokens` 和 `max_output_tokens`，两者均为正整数；OpenAPI 同时声明这两个字段为 required，并禁止额外属性。没有 `max_context_tokens` 或 `context_window`。

运行时的 [上下文压缩中间件](../../CoreService/src/zeekagent/runtime/context_compression_middleware.py) 取 `binding.profile.max_input_tokens` 作为输入预算；[输入限制检查](../../CoreService/src/zeekagent/runtime/context_limits.py) 针对估算输入超限返回诊断。`max_output_tokens` 则在模型构造时传入 `max_tokens`，用于输出上限。

因此，当前输入上限不能直接等同于“输入加输出的总上下文窗口”。客户端也不应无依据地把两者相加用于展示，或把“总窗口减最大输出”当作所有模型都正确的输入上限；服务端没有保存总窗口、独立输入限制或统一换算规则的完整契约。按用户要求，本次不修改服务端，也不实施这种隐式换算。

## 只读验证

使用仓库现有虚拟环境的 Python `-B`，仅导入 `ModelProfile` 并调用 `model_validate`；不启动服务、不写入配置，也不生成字节码。结果如下：

| 校验输入 | 结果 |
|---|---|
| 现有输入／输出上限与必填能力字段 | 接受 |
| 现有字段增加 `reasoning: true` | 接受 |
| 增加 `reasoning_effort: "high"` | 拒绝：`extra_forbidden` |
| 增加 `thinking_budget: 1024` | 拒绝：`extra_forbidden` |
| 删除输入上限，使用 `max_context_tokens` | 拒绝：输入上限 `missing`，新字段 `extra_forbidden` |
| 保留输入上限，增加 `context_window` | 拒绝：`extra_forbidden` |

要支持所需交互，需要未来由服务端明确提供总上下文窗口语义、输入预算规则，以及分协议／模型的思考强度配置和派发映射；这部分未在本次实施。
