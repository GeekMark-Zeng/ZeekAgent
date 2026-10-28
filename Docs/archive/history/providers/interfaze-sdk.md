---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Interfaze 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md#providers)

2026-09-14，I07m3l。ChatInterfaze 使用独立原生 SDK 与现有 openai_chat 路线，当前目录为 52 available / 31 pending，39 个 SDK worker、13 项核心客户端、55 种条目/协议组合，修订 2026-09-14.11。

```powershell
zeekagent provider-runtime install chatinterfaze --data-dir C:\path\to\service-data
```

ProviderDefinition 设置 integration_id=chatinterfaze、protocol=openai_chat、安装返回的 sdk_runtime_ref、实际模型与凭据引用。参考端点为 `https://api.interfaze.ai/v1`，来自 SDK 官方常量，不覆盖用户显式地址。

Windows x64/Python 3.12 完整锁共 42 个包，实际安装和原生进程调用通过；组合为 interfaze-langchain 1.0.0、interfaze 1.0.3、langchain-core 1.6.3、langchain-openai 1.6.2、openai 2.54.0。较大依赖仍在安装时下载，核心依赖不变。官方目录经 docs-langchain MCP 核对，构造、消息与边带语义以实际固定 wheel 为证据；参考 [Interfaze 文档](https://interfaze.ai/docs)、[集成发行包](https://pypi.org/project/interfaze-langchain/1.0.0/)。

工厂复用 ChatInterfaze 原生客户端、输入/工具/Schema 转换和流解析，并注入核心拥有的 HTTP 客户端。API key 按每次请求重新授权与解析，SDK 使用非秘密占位值；图片能力及 reasoning_effort 由用户的实际模型配置决定。

Interfaze 的公开 reasoning 位于响应顶层或原生 SDK 识别的边带标签中。服务保留 SDK 的去重和标签分离，再把实际公开 reasoning 映射成标准 reasoning 内容块；precontext 保留为响应元数据，不伪装成 CoreService 之前实际注入的上下文来源。没有公开 reasoning 时不推测内容。供应商缓存、MOA 和附加信息开关保持原生默认值，本阶段不增加相应 HTTP 配置字段。

17 个不同专项场景通过：配置、图片/强度/输出上限、工具续轮、结构化输出、取消/撤销、错误分类、公开 reasoning、顶层字段/分片标签的去重，以及实际 HTTP Run/Context/发现调用。发现仍取决于实际端点是否实现 `/models`；真实 Interfaze 账号和其他平台实机尚未验收。专项入口：[边带信息](../../../../CoreService/tests/integrations/test_interfaze_sdk.py)、[原生 SDK](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[HTTP 运行](../../../../CoreService/tests/api/test_common_sdk_providers.py)。

API 保持 rc.54、151 操作/113 路径/304 Schema，没有新增公共字段、协议值或数据库迁移。目录状态/ETag、SDK 安装与降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。
