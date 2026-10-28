---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Pipeshift 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [同步传输](synchronous-sdk.md)

2026-09-15，I07m3s。ChatPipeshift 通过原生集成和其 OpenAI SDK 接通，使用 openai_chat。必须配置明确模型、base_url、credential_ref 和已安装 sdk_runtime_ref；目录示例端点为 https://api.pipeshift.com/api/v0，实际请求在根下添加 /chat/completions。不会静默使用原生集成中的默认模型、硬编码端点或环境密钥。

```powershell
zeekagent provider-runtime install chatpipeshift --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

完整 Windows x64 / Python 3.12 哈希锁 63 包已实际安装，固定 langchain-pipeshift 0.1.1、langchain-core 0.3.86、langchain-openai 0.2.14、openai 1.109.1；LangChain Community 的依赖闭包单独安装，核心环境不降级。安装成功后发布不可变环境引用，按需下载依赖，不下载模型权重。

框架执行器和消息接口经 docs-langchain/reference-langchain MCP 核对；专有符号查询无结果时检查实际发行包与[官方仓库](https://github.com/pipeshift-org/langchain-pipeshift)。固定 0.1.1 实现存在三个缺口：构造器覆盖已传客户端并使用固定地址；虽然有 max_tokens 等字段，实际请求只传模型/消息/stream；工具消息、绑定及流用量未完整处理。

服务保留原生模型类、默认参数与请求构造入口，注入核心拥有的原生同步 OpenAI 客户端，通过 LangChain 官方工具和消息转换补齐结构化图片、工具历史与嵌套 Schema。实际发送 max_tokens、stop、显式 reasoning_effort、工具和结构化输出参数，标准流转换复用固定 LangChain 版本，保留工具 index/id、公开 reasoning 与完成原因。未配置强度时省略字段，不用默认 high 代替用户选择。

模型能力仍取决于实际模型和用户声明；参数传输通过不代表所有 Pipeshift 模型都支持图片、思考或严格 Schema。函数工具、图片详情和停止词不丢失，原始消息不修改。模型发现沿用受控 /models，端点未实现时返回错误并允许手动配置，不以本地 SDK 常量冒充官方在线列表。

新增测试先复现底层 SDK 将布尔 token 转成整数 1 的问题，再将原生流的 usage 保留为原始字典，统一检查完整、非负整数和合计一致性。缺失/部分/布尔/小数或冲突用量保持未知，重复同值只记一次；仍使用 SDK 原生 SSE 解码。该转换钩子只对固定版本启用，其他 SDK 不受全局修改影响，每次调用完成后恢复。

本阶段 29 个 Pipeshift 新增场景、3 个 AI21 强度省略/精确传值补充与 22 项已有目录/API 回归，共 54 个不同场景通过；失败后只定向复跑用量和工具流 7 项。覆盖实际 SDK 进程、HTTP Run/Context、模型列表 Job、图片/工具/Schema、错误/取消/撤销、并行流、复杂历史与用量。测试见[公共矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[同步专项](../../../../CoreService/tests/integrations/test_synchronous_sdk_models.py)、[HTTP 接入](../../../../CoreService/tests/api/test_common_sdk_providers.py)。SDK 连接受控模拟 HTTP，真实账号和其他平台尚未验收；本轮未执行完整服务测试套件。

API 仍为 rc.55、151 操作/113 路径/304 Schema，无字段或协议新增。目录为 59 available / 24 pending、46 SDK、13 核心客户端、62 条目/协议组合，修订 2026-09-15.5；缓存/降级说明见[兼容性记录](../../reference/api/breaking-changes.md)。正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备），余下特殊接入、云身份及最终联合/真实服务/跨平台验收仍未完成。
