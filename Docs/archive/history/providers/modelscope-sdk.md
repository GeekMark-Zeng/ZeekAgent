---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# ModelScope 原生聊天接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [目标机器解析](sdk-resolution.md)

2026-09-14，I07m3k。`ModelScopeChatEndpoint` 接入既有 `openai_chat` 路线；当前共 50 available / 33 pending，38 个独立 SDK worker、12 项核心客户端、53 种条目/协议组合。目录修订为 2026-09-14.9。

## 安装和配置

```powershell
zeekagent provider-runtime install modelscopechatendpoint --data-dir C:\path\to\service-data
```

将返回的 sdk_runtime_ref 填入 ProviderDefinition，指定 `integration_id=modelscopechatendpoint`、`protocol=openai_chat`、实际模型名称与凭据引用。默认参考端点为 `https://api-inference.modelscope.cn/v1`，用户地址不会被自动改写；图片能力与 reasoning_effort 以具体模型及用户声明为准。

实际发行包名是 **langchain-modelscope-integration**，不是初始目录记录的 langchain-modelscope。本阶段修正了随包目录；原始证据表保留历史，当前机器信息以目录 API 为准。[官方仓库](https://github.com/modelscope/langchain-modelscope)、[固定发行版本](https://pypi.org/project/langchain-modelscope-integration/0.1.1/)。已通过 docs-langchain MCP 核对官方聊天目录，并结合实际 wheel 核验构造、转换及依赖。

Windows x64/Python 3.12 完整哈希锁含 68 个包，实际安装验证完成。固定集成 0.1.1、langchain-community 0.3.31、langchain-openai 0.2.14、openai 1.109.1；独立 LangChain Core 为 0.3.86。核心进程依赖不变，较大依赖在安装阶段下载。也可使用 `provider-runtime resolve` 在目标机器重新生成计划；服务把上述必需辅助包作为显式求解根，避免上游漏报的依赖再次消失。

## 原生适配边界

上游根模块会导入 embedding 与本地 pipeline，即使只需要远端聊天；聊天模块还间接使用未在发行元数据中声明的 langchain-community。受控工厂校验固定集成及辅助 SDK 版本，保留真实包/类身份，只加载原生聊天模块。安装导入检查与运行共用同一入口，拒绝不匹配版本。已验证没有加载 torch、modelscope.pipelines 或该包的 embeddings 模块，不下载模型权重；没有实现该包的本地 embedding 功能。

继续使用原生 ModelScopeChatEndpoint、OpenAI 客户端与 LangChain Agent 循环。工厂明确提供 modelscope_sdk_token 占位值和受控完成资源/根客户端，真实凭据留在核心，每次 HTTP 派发前解析；旧 OpenAI 集成没有 use_responses_api 字段，不把它当作未知参数发送给端点。

旧 OpenAI 集成直接在流函数中转换消息，较新版本的 chunk 转换覆盖点不适用。服务仅观察原生流中公开返回的 reasoning/reasoning_content，并通过原生上下文管理器关闭流，再映射成公开 reasoning 块；没有另写 SSE 解析器。工具参数/结果、JSON Schema 输出、图片、用量、错误和取消继续走原生实现及核心受控传输。

## 验证与未验收项

18 个不同专项场景分批通过，覆盖原生导入/版本拒绝、图片/强度/输出额度、公开思考、工具续轮、结构化输出、目标撤销、取消、HTTP 错误、Provider 配置及实际 HTTP Run/Context。68 包安装与独立原生进程真实执行通过；新 resolver 已实际生成包含全部辅助包的完整计划。代码入口为 [SDK 工厂](../../../../CoreService/src/modules/capabilities/models/internal/integrations/sdk_worker_models.py)、[受控导入](../../../../CoreService/src/modules/capabilities/models/internal/integrations/sdk_worker_imports.py)，专项入口为 [ModelScope 测试](../../../../CoreService/tests/integrations/test_modelscope_sdk.py)。

模型发现沿用现有受控 `/models`；是否有该端点以及账号可见模型由实际服务决定，没有把模拟结果写成官方在线目录验证。真实 ModelScope 账号和其他 OS 实机验证仍未完成；其他 33 项 Provider 保持 pending。

没有 HTTP 字段、协议枚举或数据库迁移变化；API 保持 rc.53、151 操作/113 路径/303 Schema。目录包名、可用状态、版本/导入限制与降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。
