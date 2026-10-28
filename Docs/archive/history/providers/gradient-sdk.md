---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# DigitalOcean Gradient 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [同步传输](synchronous-sdk.md)

2026-09-15，I07m3t。ChatGradient 通过原生 pydo.inference.Client 接入 Serverless Inference。使用 DigitalOcean 模型访问 key；虽然 SDK 使用 Azure Core HTTP 管道，不需要 Azure 账号、Entra 登录或 Azure 凭据。

```powershell
zeekagent provider-runtime install chatgradient --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

55 包 Windows x64 / Python 3.12 完整锁已实际安装，固定 langchain-gradient 1.0.0、pydo 0.39.0、azure-core 1.41.0、langchain-core 1.6.3、langchain-openai 1.6.2。SDK 依赖在安装时下载到独立环境，核心不增加依赖。使用时显式配置 sdk_runtime_ref、模型、凭据和 base_url；示例根为 https://inference.do-ai.run，不追加 /v1。SDK 实际聊天路径 /v1/chat/completions，模型发现路径 /v1/models。

官方 LangChain 目录经 docs-langchain MCP 查到；reference-langchain 未提供 ChatGradient 专有符号，因此结合 BaseChatModel 的原生执行器说明、固定发行包和[DigitalOcean Serverless Inference 文档](https://docs.digitalocean.com/reference/api/reference/serverless-inference/)核对。通过 microsoft-code-reference 技能及 Microsoft Learn MCP 核对 [RequestsTransport](https://learn.microsoft.com/python/api/azure-core/azure.core.pipeline.transport.requeststransport?view=azure-python) 的 session、session_owner、use_env_settings 参数及原生 Pipeline 用法。

## 受控原生执行

复用 ChatGradient 的模型字段和参数构造、pydo 原生请求及 SSE 解码、Azure Core 原生管道。提供受控 Requests session，将其请求交给已有 HTTPX/worker 通道；关闭环境代理、隐式重试和重定向。传输按实际分片返回，不等待缓冲区填满，工具参数流与取消保持可用；模型 key 在核心逐请求解析后注入。DigitalOcean 控制平面、Agent 部署和资源管理 API 不在此接入范围。

固定上游的流实现会省略部分绑定参数、只读最后一块用量，并把异常转成带 [ERROR] 的模型文本。服务补齐停止词、显式 reasoning_effort、标准图片/工具历史/Schema，使用原生请求与标准分片转换；异常向核心传播，不写成成功回答。未设置强度时省略字段，实际模型能力以用户声明和端点支持为准，不按目录静态标注否定图片。

SDK 的原始字典用量保持原类型，仅完整一致的非负整数参与实际 token 统计；缺失、部分、布尔、小数或冲突记录保持未知，重复同值只计一次。公开 reasoning、工具 index/id 和完成原因保留。

补充测试还复现了 AI21、Cloudflare、Gradient 的 5 个错误流被当作空成功的场景。共享转换器现拒绝明确 error 帧，并在流结束时要求存在有效 Chat 响应；Pipeshift 的相关回归也通过。纯用量或错误封装不再代表成功。兼容性与恢复影响见[变更记录](../../reference/api/breaking-changes.md)。

## 验证与交付边界

30 个 Gradient 原生/HTTP/参数/版本场景、8 个共用错误帧和 2 个 Gradient 损坏流场景，共 40 个新增场景；另有 3 个其他 SDK 正常工具流和 22 个目录/API 回归，共 65 个不同场景通过。错误流测试先得到 5 失败/3 通过，修复后与正常工具流定向复验 14 项通过；未运行完整服务套件。

测试入口：[公共原生矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[错误帧与工具流](../../../../CoreService/tests/integrations/test_synchronous_sdk_models.py)、[损坏流](../../../../CoreService/tests/integrations/test_gradient_sdk.py)、[HTTP Run/Context](../../../../CoreService/tests/api/test_common_sdk_providers.py)。使用实际 SDK 与受控模拟 HTTP；真实 DigitalOcean 账号和其他平台未验收。

API 仍为 rc.56、151 操作/113 路径/305 Schema，无新字段或数据库迁移。目录 61 available / 22 pending、48 SDK、13 核心客户端、64 条目/协议组合，修订 2026-09-15.8。正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备），其他专用 SDK、云身份及联合/真实服务/跨平台终验继续。
