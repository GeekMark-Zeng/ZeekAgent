---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Xinference 远端原生客户端接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-15，I07m3x。保留 ChatXinference 原生模型接口，使用 xinference-client 的 AsyncRESTfulChatModelHandle 构造请求和原生 SSE 解码。服务接入已经部署的 Chat 模型；配置中的模型名就是实际 model UID，不把模型系列名称自动映射成其他部署。

```powershell
zeekagent provider-runtime install chatxinference --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

49 包 Windows x64 / Python 3.12 完整锁已安装：langchain-xinference 0.1.2、xinference-client 1.16.0、langchain-core 0.3.86、langchain-openai 0.2.14。上游 LangChain 包要求客户端小于 2，因此没有混装不兼容的 3.x。只安装远端客户端依赖，不安装推理服务器、模型权重或模型管理程序。

Provider 显式配置 protocol=openai_chat、sdk_runtime_ref、服务根 base_url、已部署模型 UID 和可选凭据引用。示例根 http://127.0.0.1:9997；实际路径为 /v1/chat/completions，模型发现单独使用 GET /v1/models。按既有网络授权规则允许目标；构造不访问 /v1/cluster/auth 或单模型管理接口，也不隐式启动模型。

原生 handle 的会话由受控 HTTP 替代，认证留在核心，响应、取消和异常路径统一关闭。旧客户端流迭代器没有释放响应的保证，适配器显式持有并回收响应。图片/工具消息、停止词、输出上限和 reasoning_effort 按用户模型声明传入。该字段不自动改译成某个模型模板的 enable_thinking；所部署模型须实际支持所选参数。

标准工具片段、公开 reasoning、完成原因与原始用量保留。缺失、部分或不一致的用量保持未知，错误流不能变成成功。初次错误验收复现 7 个 HTTP 分类被 ResponseNotRead 覆盖的场景，修复为在抛出 HTTP 错误前读取受控错误响应，复验全部通过。

通过 docs-langchain MCP 确认目录，结合 reference-langchain BaseChatModel 契约、固定发行源码及 [Xinference Chat API](https://inference.readthedocs.io/zh-cn/v2.9.0/models/model_abilities/chat.html)核对 UID、请求路径与生成参数。

31 项实际 SDK/模拟 HTTP 场景通过，另有 22 项目录/API 契约回归，共 53 项；类型和静态检查通过。本批未运行完整服务套件，真实 Xinference 服务和其他平台按用户验收文档执行。

目录 66 available / 17 pending、53 SDK、69 条目/协议组合，修订 2026-09-15.12；API rc.56、151 操作/113 路径/305 Schema 不变。新增可用条目，没有 API 字段或数据库迁移。
