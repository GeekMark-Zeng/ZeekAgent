---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Diffbot RAG Chat 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-16，I07m3y。保留 ChatDiffbot 模型类与 diffbot-python 的原生 RAG payload 构造，通过受控 OpenAI 兼容客户端发送 Chat 请求和解析 SSE。固定 SDK 将模型写死并仅提取文字，服务适配为明确使用用户选择的模型，保留完整消息和公开响应。

```powershell
zeekagent provider-runtime install chatdiffbot --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

45 包 Windows x64 / Python 3.12 完整锁已安装：langchain-diffbot 0.1.1、diffbot-python 0.2.3、langchain-openai 1.6.2；依赖在安装时下载到独立环境。Provider 明确填写 sdk_runtime_ref、openai_chat、模型、凭据与 base_url。已安装 SDK 常量为 https://llm.diffbot.com/rag/v1/chat/completions，因此服务配置根为 https://llm.diffbot.com/rag/v1。

图片、工具、Schema 和 reasoning_effort 依据用户模型声明转发，不将目录静态否定或旧 SDK 的纯文本转换当成模型能力上限。适配器不保证在线 RAG 模型实际接受所有参数；须通过用户账号验收核实。模型发现只访问配置根的 /models，端点未提供时明确失败，不虚构列表。

公开 reasoning、工具 index/id、完成原因与原始用量保留。只将完整一致的非负整数用量记为实际统计；错误流、身份变化和 HTTP 失败不能写成成功。认证、端点和运行权限逐请求验证，不开启 Diffbot 的知识图谱、抓取、提取或其他管理端点。

通过 docs-langchain MCP 核对目录，结合 reference-langchain 的 BaseChatModel 契约与固定发行源码：[langchain-diffbot 0.1.1](https://pypi.org/project/langchain-diffbot/0.1.1/)、[diffbot-python 0.2.3](https://pypi.org/project/diffbot-python/0.2.3/)。本次未以在线文档推断未验证的模型能力。

31 项真实 SDK/模拟 HTTP、参数、原始用量和版本场景通过，另有 22 项目录/API 契约回归，共 53 项；类型和静态检查通过。本批未运行完整服务套件，在线 Diffbot 与其他平台仍待用户验收。

目录 67 available / 16 pending、54 SDK、70 条目/协议组合，修订 2026-09-16.1；API rc.56、151 操作/113 路径/305 Schema 不变，没有数据迁移。
