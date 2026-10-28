---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# PredictionGuard 原生参数与完整流式接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-15，I07m3w。保留 ChatPredictionGuard 原生模型类、字段和参数构造，使用受控 OpenAI 兼容客户端执行明确的 Chat 端点。固定上游 SDK 的构造会发送连接探测，流式解析丢失工具/用量且拒绝图片，图片处理还会自行访问文件或下载 URL；这些路径由经过验证的传输适配替代，不将任意第三方 SDK 视为已受操作系统沙箱约束。

```powershell
zeekagent provider-runtime install chatpredictionguard --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

42 包 Windows x64 / Python 3.12 完整锁已安装；langchain-predictionguard 0.3.0、predictionguard 2.11.2、langchain-core 0.3.86、langchain-openai 0.2.14、openai 1.109.1 与核心环境分离。Provider 填入 sdk_runtime_ref、openai_chat、明确 base_url/模型/凭据引用；示例根 https://api.predictionguard.com，实际路径 /chat/completions、/models，不自动追加 /v1。

输出上限映射为 max_completion_tokens。官方 Chat 文档声明图片、工具及 reasoning_effort，适配器按用户模型声明传递，不以目录空白标注作为限制。未声明的 Schema 能力不自动开启，声明后转发给端点验证。原生 top_k/input/output 参数经过兼容客户端的 extra_body 传递；服务没有因此新增这些过滤器的配置入口。

保留标准图片/工具历史、嵌套 Schema、停止词、公开 reasoning、工具 index/id、完成原因和原始用量。只有完整且一致的整数用量计入实际统计；取消/撤销关闭受控流，HTTP 与流内错误明确失败，真实凭据不进入 SDK 进程。

通过 docs-langchain MCP 核对目录，结合 reference-langchain BaseChatModel 契约、固定发行包源码及官方 [Chat API](https://docs.predictionguard.com/api-reference/api-reference/chat-completions)、[模型目录](https://docs.predictionguard.com/api-reference/api-reference/models)核对参数和路径。SDK 不再发构造探测或自行下载图片。

32 项原生/HTTP/参数/原始用量/错误流/版本场景通过。初次其中一项断言使用旧 max_tokens 字段，按官方协议改成 max_completion_tokens 后单项复验通过；另有 22 项目录/API 和 2 项 KServe/Parallel 工具回归通过，共 56 个不同场景。本批未运行完整服务套件；真实账号和其他平台待用户验收。

目录 65 available / 18 pending、52 SDK、68 条目/协议组合，修订 2026-09-15.11。API rc.56、151 操作/113 路径/305 Schema 不变，无数据迁移；其余接入与发布终验继续。
