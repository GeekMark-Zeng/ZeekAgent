# 独立 SDK 环境与模型调用

[返回索引](../README.md) · [模型配置](model-integration.md) · [API 兼容性记录](../api/breaking-changes.md)

## 当前交付范围

I07m3a 接入首个独立环境适配器 ChatDeepSeek。原生 SDK、流式消息和工具绑定在独立 Python 环境中运行；现有三协议仍使用原客户端。本阶段目录共 83 项，其中 11 项使用原受控客户端，ChatDeepSeek 使用 worker，其余 71 项仍为 pending。

```mermaid
flowchart LR
    A[LangGraph / create_agent] --> B[核心服务 SDKChatModel]
    B <-->|有界消息与公开结果| C[独立环境 ChatDeepSeek]
    C -->|请求 HTTP| D[核心服务受控 HTTP]
    D -->|实时授权与凭据| E[用户配置的 Provider]
    E --> D
    D -->|原生响应流| C
```

不把独立依赖环境称为操作系统沙箱。SDK 是用户明确安装并信任的代码；本实现为已接入的原生 HTTP 客户端提供受控传输，不宣称能约束任意恶意第三方 Python 代码。需要其他 SDK 的特殊构造、签名或非 HTTP 传输时，必须分别实现和验证，不能仅替换包名就标为可用。

## 安装

本阶段随 wheel 提供 Windows x64 / Python 3.12 的 DeepSeek 完整哈希锁。核心 wheel 只包含小型锁文件和桥接代码；执行安装命令时才下载 SDK 及依赖。

```powershell
zeekagent provider-runtime validate chatdeepseek
zeekagent provider-runtime install chatdeepseek --data-dir C:\path\to\service-data
```

validate 校验计划结构并输出 sdk_runtime_ref，不安装、不表示环境已就绪。install 使用相同服务数据目录，输出可写入 ProviderDefinition 的引用。Windows 内置锁固定 langchain-deepseek 1.1.0，完整依赖含 langchain-core 1.6.3、langchain-openai 1.6.2 和 openai 3.13.0；这些版本与核心进程的依赖隔离。

需要安装代理时，显式选择环境变量，不把代理值写入计划或参数列表：

```powershell
zeekagent provider-runtime install chatdeepseek --data-dir C:\path\to\service-data --proxy-env ALL_PROXY --timeout-seconds 900 --verbose
```

--proxy-env 仅影响安装进程，不改变模型连接策略。--verbose 将安装输出写到 stderr，stdout 仍输出 JSON。默认安装期限 600 秒，可覆盖；导入验证另有 30 秒上限。

也可将第一个位置参数换成审核过的 JSON 锁文件路径。计划包含 schema_version、integration_id、system、machine、requirements；requirements 使用现有完整 wheel 哈希结构，每个包必须给出名称、精确版本和 SHA-256。安装只允许 wheel，缺失依赖哈希或不匹配时失败，不转源码构建。当前只接受 ChatDeepSeek 计划；其他平台须提供对应平台锁，本阶段没有提供或验证 macOS/Linux 的 SDK 锁。

环境位于服务数据目录的 provider-runtimes/sdk_<digest>/environment。引用绑定整份计划，manifest 在安装及导入验证成功后原子发布。重复安装同一已完成计划复用环境；中断的半成品不可执行，重试只清理该引用对应的服务自有半成品。已完成环境不被升级命令原地覆盖；更换锁意味着新引用。

## Provider 配置

通过原有 Provider POST/PATCH 保存，以下是 definition 示例。sdk_runtime_ref 使用安装命令的真实输出；不接受任意 Python 路径或 SDK 导入路径。

```json
{
  "name": "deepseek-native",
  "integration_id": "chatdeepseek",
  "sdk_runtime_ref": "sdk_f7738f13c37b29c77ac5db0ac8df25c859fcdeec43587f2042782c9fbff27d43",
  "protocol": "openai_chat",
  "base_url": "https://api.deepseek.com",
  "credential_ref": "replace-with-your-credential-id",
  "model_profiles": [{
    "name": "replace-with-your-model-name",
    "context_window_tokens": 32768,
    "max_output_tokens": 4096,
    "vision": true,
    "tool_calling": true,
    "structured_output": false,
    "reasoning": true,
    "reasoning_effort": "high"
  }]
}
```

模型名、窗口、图片和思考能力由用户根据自己的端点设置；示例不承诺某个真实 DeepSeek 模型拥有这些能力。目录静态多模态标记不会覆盖用户设置。原生适配器或端点不支持时保留真实失败，不静默改参数。

环境缺失、损坏、平台不符或解释器缺失时，Provider 读回包含 sdk_runtime_unavailable 诊断，实际派发失败。安装环境不会自动创建或启用 Provider。sdk_runtime_ref 纳入运行冻结及项目激活指纹；更换引用后必须按原授权规则重新启用，旧运行不会被重定向。

## 运行与恢复边界

- 启动 worker 前先复核 Provider 授权；每个实际 HTTP 请求仍再次复核目标、状态和凭据。worker 不接收服务解析的 API key，HTTP 由原有核心客户端发送。本阶段 SDK HTTP 限于已配置根地址下的聊天完成 POST。
- 内部通信使用临时本机连接与随机认证值；它不属于客户端配对 API。worker 的环境不继承 Provider 密钥或安装代理，用户配置目录指向临时目录，关闭自动 tracing。同步 HTTP 被拒绝。
- 复用 NativeExecutor 的进程树所有权。模型取消、生成器关闭和模型作用域关闭会收束 HTTP 与 worker；当前每次模型调用启动一个进程，启动时间计入调用超时，尚未实现常驻进程池或本地大模型复用。
- 消息使用 JSON，保留正文、图片、公开 reasoning、工具调用 ID/参数增量、响应元数据和用量，不使用 pickle 或 default=str。ToolMessage.artifact 留在核心服务，只有原生模型可见内容传入 worker；不会因内部产物不可 JSON 序列化而阻止调用。
- SDK 异常按原生继承关系映射到核心版本的限流、连接、超时、权限及上下文溢出类型。核心权限拒绝保留原始 ServiceError，不被包装成可重试网络失败。未知 SDK/通信失败明确报错，不假造成功或自动重发未知调用。
- 单个内部 JSON 帧上限 32 MiB，worker 的 stdout/stderr 累计上限 256 KiB；响应块分段转发，避免等整份响应结束才显示文本。HTTP 和 SDK 私有日志不当作模型回答发布。

## 验证与限制

使用实际下载并校验的 39 个 wheel 安装独立环境，验证重复安装复用。首次无代理安装在本机网络条件下超时，没有发布 manifest；显式选择代理后同一计划成功，半成品得到受控替换。

实际 worker 通过模拟 HTTP Provider 验证文本/图片、公开 reasoning、用量、工具循环、结构化输出、限流/上下文溢出/超时、权限拒绝、提前流式输出和取消；完整 FastAPI 对话与 Context 读回也已验证。核心 SDK 与 worker SDK 使用不同版本，检查点和业务存储始终由核心进程持有。

这些结果不等于真实 DeepSeek 账户联调，不证明 LangChain 0.3 环境已经兼容，也不表示其他 71 项 SDK 或 macOS/Linux 已验收。自动依赖解析、更多平台锁、其他特殊工厂及完整发布验收继续由 I07m2b–m4 承接。
