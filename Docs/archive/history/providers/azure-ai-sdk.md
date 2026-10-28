---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Azure AI 当前原生类接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [传统 Azure OpenAI 部署 API](azure-openai.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-16，I07m3aa。目录名称和 integration_id 保持 AzureAIChatCompletionsModel / azureaichatcompletionsmodel；在已固定的 langchain-azure-ai 1.2.10 中，这个公开符号实际映射到 AzureAIOpenAIApiChatModel。服务使用该当前官方类和 OpenAI v1 资源端点，依赖中不包含已退役的 azure-ai-inference。

```powershell
zeekagent provider-runtime install azureaichatcompletionsmodel --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

72 包 Windows x64 / Python 3.12 完整锁已安装，固定 langchain-azure-ai 1.2.10、langchain-openai 1.6.2、openai 3.14.0、azure-core 1.41.0。依赖在独立环境安装；不启动 Azure 项目管理、部署、托管 Agent、遥测上传或其他管理服务。

Provider 明确填写 sdk_runtime_ref、protocol=openai_chat、模型、凭据引用与 base_url。资源端点示例为 https://resource.services.ai.azure.com/openai/v1，实际调用根下 /chat/completions，不追加日期 API 版本。传统带日期部署 API 仍使用另一个 azurechatopenai 接入，本次没有更改它。

API key 或外部已取得的访问 token 均通过现有凭据引用提供原始值，核心逐请求附加 Bearer 认证。工作区/端点/模型和凭据保持既有冻结与授权规则，轮换实时生效。没有自动 Entra 登录、令牌获取/刷新、项目连接解析；这些能力仍单独保留待办，不因 azure-identity 已安装就标为实现。

复用原生 OpenAI 请求构造、标准图片/工具/Schema 转换及显式 reasoning_effort。核心提供同步和异步客户端资源，原生配置不创建隐藏客户端；工作进程不继承 Azure 项目、API 版本或凭据环境变量。只执行明确的 Chat 协议，不让 SDK 自动改走 Responses。

普通流与结构化输出使用不同的 SDK 事件封装，适配器分别识别实际片段并保留公开 reasoning 和原始用量；最终结构化快照不会重复计数。缺失/部分/异常用量保持未知，错误流和变化的响应身份明确失败。模型发现只查询该资源根的 /models；端点不提供时返回真实错误，不调用管理接口或虚构列表。

通过 microsoft-code-reference 技能和 Microsoft Learn MCP 核对[官方迁移说明](https://learn.microsoft.com/azure/foundry/how-to/model-inference-to-openai-migration)、客户端与流示例；结合 reference-langchain 的 BaseChatModel 契约和 [1.2.10 发行包](https://pypi.org/project/langchain-azure-ai/1.2.10/)公开符号、构造及 payload 源码核验。旧推理路线在本阶段提交前已移除，没有新增旧 API 的公共配置字段。

35 项真实 SDK/模拟 HTTP、工具、图片、参数、原始用量、版本、环境隔离与结构化流场景通过，另有 22 项目录/API 契约回归，共 57 项。结构化流两项先复现失败，修复后与原失败场景单独复验 3 项通过；没有把重复执行相加。类型和静态检查通过；本批未运行完整服务套件。真实 Azure 资源和其他平台仍待用户验收。

目录 69 available / 14 pending、56 SDK、72 条目/协议组合，修订 2026-09-16.3。API rc.56、151 操作/113 路径/305 Schema 不变；无新业务字段或数据库迁移。


2026-09-16 后续更新：本页记录初始明确端点接入阶段；自动身份获取与刷新已由 [I07m3am](cloud-identity.md) 完成。当前 V1 继续使用明确推理端点，模型管理目录、项目连接发现和部署不由身份配置自动开启。
