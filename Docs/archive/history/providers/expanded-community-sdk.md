---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 十种社区 Provider 的原生 SDK 接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [当前能力](../../overview/current-capabilities.md) · [SDK 安装](sdk-runtimes.md) · [实施记录](../core-service/implementation.md)

I07m3i 在此前隔离桥接基础上接入十个原生类。目录修订为 2026-09-14.6，合计 **45 available / 38 pending**、34 个 SDK worker、48 种条目/协议组合；全部 83 项仍为内置目录条目，可执行状态与本机就绪状态分别返回。

## 安装矩阵

| 原生类 / integration_id | 固定发布包 | Core / OpenAI 集成 / OpenAI SDK | wheel 数 | 示例 base_url |
|---|---|---|---|---|
| ChatHubris / chathubris | langchain-hubris 0.1.1 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.hubris.pw/v1 |
| ChatOpenZoo / chatopenzoo | langchain-openzoo 0.1.0 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.openzoo.fun/v1 |
| ChatBrainiall / chatbrainiall | langchain-brainiall 0.1.2 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.brainiall.com/v1 |
| ChatDuel / chatduel | langchain-duel 0.1.0 | 0.3.86 / 0.3.35 / 2.54.0 | 40 | https://duelagents.com/v1 |
| ChatNetmind / chatnetmind | langchain-netmind 0.1.0 | 0.3.86 / 0.3.35 / 2.54.0 | 122 | https://api.netmind.ai/inference-api/openai/v1 |
| ChatNeuralwatt / chatneuralwatt | langchain-neuralwatt 0.1.0 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.neuralwatt.com/v1 |
| ChatThalam / chatthalam | langchain-thalam 0.1.0 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.thalam.ai/v1 |
| ChatGreenNode / chatgreennode | langchain-greennode 0.0.1 | 1.6.3 / 1.6.2 / 3.13.0 | 69 | https://maas.api.greennode.ai/v1 |
| ChatEmpirioLabs / chatempiriolabs | langchain-empiriolabs 0.1.0 | 1.6.3 / 1.6.2 / 3.13.0 | 39 | https://api.empiriolabs.ai/v1 |
| ChatTelnyx / chattelnyx | langchain-telnyx 1.0.0 | 1.6.3 / 1.1.9 / 1.109.1 | 41 | https://api.telnyx.com/v2/ai/openai |

锁定平台为 Windows x64 / Python 3.12，完整包版本与 wheel SHA-256 随核心 wheel 提供。安装才下载 SDK 及依赖；核心环境的 LangGraph/LangChain 与 uv.lock/requirements.lock.txt 不变。实际安装及验证结果见实施记录，不把 Windows 锁当作其他平台验收。

```powershell
zeekagent provider-runtime validate chathubris
zeekagent provider-runtime install chathubris --data-dir C:\path\to\service-data
```

可将 chathubris 换成表中任一 ID。将安装返回的 sdk_runtime_ref 用于已有 ProviderDefinition，明确提供模型、base_url 和凭据引用。示例地址只帮助配置，不能代替用户选择；服务不使用 SDK 中的示例模型或静态模型列表作为实际模型能力。

NetMind 发布包把 Jupyter 列为必需依赖，本锁保留完整依赖闭包，共 122 个 wheel；GreenNode 的原生包还声明 greennode SDK，共 69 个 wheel。不会为了缩小安装而伪称这些依赖可省略，也不会安装到核心环境或启动 Notebook/模型服务。模型权重不在安装计划中。

## 原生执行与差异处理

- Hubris、OpenZoo、Brainiall、Duel、Neuralwatt、Thalam 通过原生公开 HTTP 客户端参数注入受控传输。模型名称、地址、凭据占位、超时和禁用内部重试均明确设置，不依赖 Provider 或 OpenAI 环境变量回退。
- NetMind、GreenNode、EmpirioLabs 的构造只填完成资源，Telnyx 的构造还会忽略普通 HTTP 注入参数。四种接入均显式提供受控完成资源和根客户端，使普通流与 JSON Schema 路线使用同一核心转发边界。
- Duel、NetMind 使用 Core 0.3.86/OpenAI 集成 0.3.35，复用此前 AIMLAPI/Featherless 的官方消息投影；只变换本次输入，不回写原始历史。现代图片、工具 ID/参数/结果和纯文本索引的转换另有实际进程验证。
- Telnyx 使用 Core 1.6.3/OpenAI 集成 1.1.9/OpenAI SDK 1.109.1 的独立组合，不将其误称为 LangChain 0.3。已有核心安装不会被这个依赖上限降级。
- 缺少公开 reasoning 转换的类使用已有局部钩子，NetMind 已有的原生 reasoning_content 转换直接复用。原生解析、工具绑定、Schema 与 Agent 循环继续由 LangChain/LangGraph 承担。
- Thalam 的原生 SDK 归属请求头保持发送。Neuralwatt 的专有 energy/cost 信息取决于 SDK 路线和实际返回；本阶段未新增能耗/碳排或金额统计 API，不从 token 数推导这些值。

reasoning_effort 是否配置、图片是否允许由模型声明及用户设置决定；目录中静态的图片勾选不构成拒绝依据。原生 SDK 或实际模型拒绝参数时返回真实错误，不改换模型或静默删除明确设置。

## API 与验收边界

沿用 Provider 目录/CRUD、Turn/Run、Context、消息、模型发现 Job 和现有安装 CLI，无新增公共字段、路径、协议值或数据库迁移。OpenAPI 保持 **rc.52：151 操作 / 113 路径 / 302 Schema**。目录 ETag 和新类型降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。

十种接入均使用 openai_chat，模型发现沿用受控 GET {base_url}/models，结果缓存与执行 ModelProfile 分开。模拟列表可验证 Job/分页/缓存过程，不证明某个真实账号能列出全部官方模型；SDK 内置静态名称也不冒充在线目录。

实际安装 SDK 配合模拟 HTTP 验证图片、强度、精确模型/端点、输出额度、工具续轮、Schema、取消/撤销、限流、公开 reasoning 及 API Run/Context/发现流程。真实账号、macOS/Linux SDK 锁、Docker 与全服务正式验收继续保留。其余 38 项还有专用认证、部署参数、传输和平台要求，未因本批接入而自动标为可执行。

## 核验来源

通过 docs-langchain MCP 检索官方目录，并通过 reference-langchain MCP 核对 BaseChatOpenAI：基类面向标准 OpenAI 字段，非标准返回需要原生类或局部补充。参考服务未收录 ChatTelnyx 等部分社区类，其构造、继承及额外依赖以维护者发布的精确 wheel 源码和 PyPI 元数据补充核验。

- [LangChain 聊天集成目录](https://docs.langchain.com/oss/python/integrations/chat/index#all-chat-models)、[BaseChatOpenAI 参考](https://reference.langchain.com/python/langchain-openai/chat_models/base/BaseChatOpenAI)。
- [ChatHubris 上游](https://hubris.pw/docs/integrations/langchain)与[langchain-hubris 0.1.1](https://pypi.org/project/langchain-hubris/0.1.1/)。
- [ChatOpenZoo 上游](https://github.com/staccDOTsol/langchain-openzoo)与[langchain-openzoo 0.1.0](https://pypi.org/project/langchain-openzoo/0.1.0/)。
- [ChatBrainiall 上游](https://app.brainiall.com/docs)与[langchain-brainiall 0.1.2](https://pypi.org/project/langchain-brainiall/0.1.2/)。
- [ChatDuel 上游](https://duelagents.com)与[langchain-duel 0.1.0](https://pypi.org/project/langchain-duel/0.1.0/)。
- [ChatNetmind 上游](https://github.com/protagolabs/langchain-netmind)与[langchain-netmind 0.1.0](https://pypi.org/project/langchain-netmind/0.1.0/)。
- [ChatNeuralwatt 上游](https://neuralwatt.com)与[langchain-neuralwatt 0.1.0](https://pypi.org/project/langchain-neuralwatt/0.1.0/)。
- [ChatThalam 上游](https://thalam.ai/docs)与[langchain-thalam 0.1.0](https://pypi.org/project/langchain-thalam/0.1.0/)。
- [ChatGreenNode 上游](https://github.com/greennode-ai/langchain-greennode)与[langchain-greennode 0.0.1](https://pypi.org/project/langchain-greennode/0.0.1/)。
- [ChatEmpirioLabs 上游](https://docs.empiriolabs.ai)与[langchain-empiriolabs 0.1.0](https://pypi.org/project/langchain-empiriolabs/0.1.0/)。
- [ChatTelnyx 上游](https://developers.telnyx.com/docs/inference/models)与[langchain-telnyx 1.0.0](https://pypi.org/project/langchain-telnyx/1.0.0/)。
