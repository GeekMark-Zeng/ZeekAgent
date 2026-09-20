# CoreService 模型参数支持核对

核对日期：2026-09-20。当前基线：OpenAPI `1.0.0-rc.75`，新增会话独立思考强度；详见[服务端语义](../../CoreService/docs/implementation/session-model-settings.md)。下方服务端证据和旧验证记录保留S14（rc.49）的历史背景，当前入口与能力以下表为准。

## 当前能力与客户端入口

| 配置 | 服务端支持 | 客户端行为 |
|---|---|---|
| 最大上下文窗口 | `context_window_tokens`，共享输入与输出，总窗口必须大于输出上限 | 模型编辑、Provider 创建和模型契约表单只提供这一窗口输入 |
| 最大输出 Token | `max_output_tokens`，在总窗口内预留；提供方计入输出的思考 Token 包含在此额度中 | 与总窗口分别填写，不额外重复预留思考 Token |
| 思考强度 | 模型 Profile 的 `reasoning_effort`，省略或 null 使用 Provider 默认 | 启用思考能力后选择或填写；留空时不提交强度 |
| 支持的思考档位 | `reasoning_effort_levels`，用户声明，非空时强度必须属于列表 | 用逗号分隔声明后提供下拉选择；空列表允许填写明确档位，不推测厂商支持情况 |
| 会话独立强度覆盖 | SessionFromMessage/Session/SessionPatch 的 `reasoning_effort`；null继承模型默认 | 输入区模型菜单用紧凑分档滑块选择，松开后保存且菜单保持打开；声明档位优先，未知时提供常用档位，支持说明仅放在悬停/辅助文本。仅更新当前会话，在新轮次生效；切换模型时恢复默认，不修改Provider或其他会话 |
| 旧输入上限 | `max_input_tokens` 仅供兼容，与总窗口互斥 | 不显示为可编辑字段；旧模型被编辑时转换草稿，保存前提示确认 |

“Use default model（使用默认模型）”清除会话模型覆盖，交给服务按已有配置解析。全局默认在“设置 → Model assignments（模型分配）→ Default conversation model（默认会话模型）”中设置并保存；Agent显式模型和工作区模型优先于服务全局默认。完整顺序为本轮指定 → 会话指定 → 主Agent指定 → 工作区配置 → 服务默认；没有配置时明确报错，不自动选择列表第一项。来源见[模型选择契约](../../CoreService/docs/implementation/model-integration.md)。

## 服务端证据

- [ModelProfile](../../CoreService/src/zeekagent/domain/providers.py) 声明总窗口、输出上限、思考强度及档位列表，并校验窗口互斥、总窗口大于输出、档位唯一、思考能力与档位成员关系。
- `input_token_limit` 对新配置返回 `context_window_tokens - max_output_tokens`；旧配置仍直接返回其输入上限，没有再次扣减输出。
- [ModelFactory.open](../../CoreService/src/zeekagent/integrations/models.py) 将非空 `reasoning_effort` 交给原生模型适配器，并传递显式能力资料；[服务端模型集成说明](../../CoreService/docs/implementation/model-integration.md) 记录三协议实际映射：OpenAI Chat 的 `reasoning_effort`、Responses 的 `reasoning.effort`、Anthropic 的 `output_config.effort`。
- [Context](../../CoreService/src/zeekagent/domain/contexts.py) 返回本次观察的总窗口、输出上限和请求强度。null 强度表示没有指定或旧记录，不据此断言模型不思考，也不猜测其最终默认档位。
- [Session／Turn 契约](../../CoreService/docs/api/openapi/openapi.json) 仍只通过 `model_ref` 选择模型，没有新的会话或轮次强度字段。

## 客户端校验与旧配置

强度采用小写字母开头、总长 1–32 的字母／数字／下划线／连字符，不硬编码某家供应商的固定枚举。配置强度或档位列表必须启用 `reasoning`。关闭思考能力同时清除该模型的强度设置；选择 Provider 默认不发送强度。

新模型只保存 `context_window_tokens` 和 `max_output_tokens`。例如 128000／8000 对应 120000 的可用输入预算。客户端在发送请求前检查总窗口大于输出上限，也校验档位成员关系，避免先保存凭据再发现明显的模型参数错误。

编辑旧模型时，将原输入上限 I 和原输出上限 O 转为总窗口草稿 C = I + O，并提示确认；在用户改变数值前，可用输入预算保持 C − O = I。这里是保持旧预算的客户端编辑转换，不代表发现了模型厂商真实的总窗口。保存只替换本次编辑的模型；未编辑的其他模型、旧运行及服务端原始配置不自动迁移。未知总窗口在模型摘要中显示未设置，不将推导值冒充服务端已配置值。

上下文面板以总窗口为分母，同时展示输出预留和实际请求的强度；旧上下文没有总窗口时，保留其输入预算显示并标明含义，不杜撰历史数据。

## 验证

- 前端回归覆盖新字段、默认强度省略、自定义档位、能力关闭、非法窗口、档位约束、旧模型编辑转换和其他模型保留。
- 136 项完整前端测试、3 项契约测试及契约生成无漂移检查通过；客户端与 Rust 操作表仍覆盖相同 149 个接口。
- 扩展客户端 Rust `live_core` 用例，通过真实 CoreService 向本地协议测试端点发出 `reasoning_effort: high`，并验证流式消息及上下文读回：总窗口 32768、输出上限 2048、输入预算 30720、请求强度 high。这个测试不代替外部模型账号的支持性测试。
- 桌面界面与打包验收见 [测试说明](testing.md)。最新 CoreService 已由正常 Sidecar 构建流程打入客户端；没有修改服务端源文件。
