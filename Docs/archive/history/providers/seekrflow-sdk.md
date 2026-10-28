---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# SeekrFlow 原生请求与模型列表

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-16，I07m3z。保留 ChatSeekrFlow 模型类与 seekrai 原生请求构造、SSE 行解析。旧 LangChain 实现会把输入转换成不符合标准的列表，并丢失对话/工具历史；旧异步客户端还漏传工具字段、将网络分片当成完整 SSE 行。适配器修正这些路径，使用明确模型、完整标准消息和受控 HTTP。

```powershell
zeekagent provider-runtime install chatseekrflow --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

61 包 Windows x64 / Python 3.12 完整锁已安装，包含 langchain-seekrflow 0.1.0、seekrai 0.4.4、langchain 0.3.30、langchain-core 0.3.86、langchain-openai 0.2.14。较大的 numpy/pyarrow 等依赖随独立 SDK 环境安装，不进入核心服务环境，不启动文件上传、微调、部署或训练任务。

Provider 显式配置 openai_chat、sdk_runtime_ref、模型、凭据与 base_url。原生 SDK 默认根 https://flow.seekr.com/v1；聊天路径为 /inference/chat/completions，模型发现使用同步原生列表契约 /flow/pt-models。旧 SDK 异步列表路径不同，本服务固定上述路径，不尝试多个管理接口。

SeekrFlow 原生 Authorization 头使用 key 原值，不额外加 Bearer。SDK 进程仅看到占位值；核心逐请求解析真实凭据并验证权限和冻结目标。原生构造默认值、环境变量或客户端传来的认证头均不能覆盖它。

图片/工具历史、嵌套 Schema、停止词、max_tokens 和 reasoning_effort 按用户模型声明传入；公开 reasoning、工具片段和原始用量保留。是否支持具体参数由部署模型和端点决定，旧目录和旧消息结构不作为静态上限。列表使用实际 id，保留显示名，不从模型名称猜能力；缺少 data、重复 ID、空 ID 等明确失败。

依据固定 [LangChain 集成发行包](https://pypi.org/project/langchain-seekrflow/0.1.0/)和 [seekrai 0.4.4](https://pypi.org/project/seekrai/0.4.4/)的请求、认证、列表与 SSE 源码，沿用已通过 reference-langchain 核对的 BaseChatModel 契约。

31 项原生/HTTP/参数/版本场景、5 项专用列表场景及 33 项模型发现/目录/API 契约回归，共 69 个不同场景通过。最初 SDK 尚未安装完时的 fixture 错误未计入通过；安装完成后验证实际 worker。HTTP 路径断言按原生 /inference/chat/completions 修正后单独复验通过。类型和静态检查通过，本批未运行完整服务套件；真实账号与其他平台待用户验收。

目录 68 available / 15 pending、55 SDK、71 条目/协议组合，修订 2026-09-16.2。API rc.56、151 操作/113 路径/305 Schema 不变；认证和专用路径只作用于新接入，无已有 API 破坏性变更。
