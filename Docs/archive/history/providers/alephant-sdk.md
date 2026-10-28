---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# AlephantAI 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-15，I07m3u。使用 `langchain_alephantai.ChatAlephantAI`，原生类继承 ChatOpenAI，显式接收 api_key、model、base_url 与受控 HTTP 客户端。原生 `alephantai 0.1.0` 常量确认默认地址为 `https://ai.alephant.io/v1`；服务仍要求用户明确选择端点。

```powershell
zeekagent provider-runtime install chatalephantai --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

42 包 Windows x64 / Python 3.12 完整哈希锁已安装，包含 langchain-alephantai 0.1.1、alephantai 0.1.0、langchain-openai 1.6.2、langchain-core 1.6.3。较大依赖在安装时下载到独立环境，核心依赖不增加。将安装返回的 sdk_runtime_ref 填入 Provider，选择 openai_chat、实际模型与凭据引用。

复用原生消息转换、工具绑定和 Schema 处理，通过已有转换补齐公开 reasoning 分片。图片与 reasoning_effort 依据模型声明和用户设置传入，不由目录静态表否定。SDK 只得到密钥占位；核心逐请求解析真实凭据并验证端点、权限和运行目标。关闭隐式重试及环境代理，模型发现使用受控 GET /models，是否提供列表以实际网关为准。

通过 docs-langchain MCP 核对 LangChain 模型和多模态契约，通过 reference-langchain 核对 BaseChatModel 原生执行与工具绑定；专有构造根据 [0.1.1 发行包](https://pypi.org/project/langchain-alephantai/0.1.1/)源码核实。

验证：15 项真实 SDK/模拟 HTTP 场景覆盖文本/图片、工具两轮、结构化结果、公开思考、用量、取消/撤销、HTTP 错误、配置读回、HTTP Run/Context 与列表；22 项目录与 API 契约回归通过。未运行完整服务套件；真实账号及其他平台按用户验收文档执行。

目录 62 available / 21 pending、49 SDK、65 条目/协议组合，修订 2026-09-15.9。API rc.56、151 操作/113 路径/305 Schema 保持不变；这是兼容新增，尚不代表完整服务已可发布。
