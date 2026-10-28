---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Writer 与 Yutori 原生 SDK

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md#providers)

2026-09-14，I07m3m。新增 ChatWriter 和 ChatYutoriNavigator，仍使用 openai_chat 入口；目录为 54 available / 29 pending，41 个 SDK worker、13 项核心客户端、57 种条目/协议组合，修订 2026-09-14.12。核心依赖和 HTTP Schema 不变。

```powershell
zeekagent provider-runtime install chatwriter --data-dir C:\path\to\service-data
zeekagent provider-runtime install chatyutorinavigator --data-dir C:\path\to\service-data
```

依赖在上述显式安装时下载。本轮 Windows x64 / Python 3.12 的两份完整 wheel 哈希锁实际安装通过；需要代理时可追加 `--proxy-env ALL_PROXY`，代理值不进入计划或命令行。没有为这些 SDK 改变核心 Python 环境。

| 接入 | 固定组合及规模 | 地址与请求 |
|---|---|---|
| chatwriter | langchain-writer 0.3.5、writer-sdk 2.3.0；36 个包，独立 LangChain Core 0.3 | 根地址默认 https://api.writer.com；原生 POST /v1/chat、GET /v1/models |
| chatyutorinavigator | langchain-yutori 0.2.0；49 个包，独立 LangChain Core 1.x | 默认 https://api.yutori.com/v1；原生 Chat Completions |

LangChain 目录通过 docs-langchain MCP 核对；原生构造、传输和消息转换依据固定发行包源码及实际进程验证。[Writer 集成](https://pypi.org/project/langchain-writer/0.3.5/)、[Writer SDK](https://pypi.org/project/writer-sdk/2.3.0/)、[Yutori 集成](https://pypi.org/project/langchain-yutori/0.2.0/)、[Yutori 文档](https://docs.yutori.com)。

## Writer

构造真实 Writer/AsyncWriter 并注入服务拥有的 HTTP 客户端。API key 使用非秘密占位值，凭据和目标在核心每次派发前复核。原生模型字段要求 max_retries 大于零，但注入的两个 SDK 客户端明确关闭内部重试；服务继续拥有整体重试策略。

旧原生集成按 palmyra-x5 这个固定名称选择图片转换，还把工具参数写成 Python 字典字符串。适配保留原生角色/工具转换，使用其图片格式转换处理已经通过模型能力检查的内容，并用标准 JSON 编码工具参数；palmyra-x5 保留原生 parameters 字段，其他模型使用 arguments。源历史不被改写，用户为其他模型声明图片能力后不会被固定名单覆盖。

流仍由原生 SDK 解析。补齐延续 delta 的 assistant 角色，保留分片并行工具参数与实际公开 reasoning；独立记录原始 usage，重复相同记录只结算一次，不把缺失字段或相互矛盾的记录补成零。reasoning_effort 经 SDK 的显式 extra_body 扩展送出，实际端点和具体模型必须支持，失败仍明确返回。

模型发现使用 Writer SDK 的 models.list()，读取 models 集合中的 id 和展示名称，不调用模型、不猜测能力或上下文窗口。服务传输仅允许冻结根地址下的 POST /v1/chat 或发现阶段的 GET /v1/models，没有开放任意 SDK 请求路径。

## Yutori

复用 ChatYutoriNavigator 的原生 ChatOpenAI 派生类，明确传入模型、端点、受控客户端与占位凭据；不读取本机 Yutori CLI 登录状态。图片和 reasoning_effort 按用户的实际模型设置派发，公开 reasoning 转为标准消息块；显式请求流式 usage。

这项接入只调用 Navigator 聊天接口，不实现浏览器控制客户端，也不接入 SDK 的 scouting、搜索等额外工具。模型返回的动作只有在本次 Agent 已注册对应工具且权限允许时才可执行。模型发现沿现有兼容 /models 路线，真实端点若不提供该接口会返回诊断，不凭预设模型列表伪装发现成功。

## 验证与兼容性

本批 41 个不同新增参数/专项场景以及 41 个已有 SDK、发现和目录回归，共 82 个不同场景分批验证，包含原生进程、图片/强度/输出上限、工具续轮、结构化结果、公开 reasoning、取消/撤销、错误分类、部分/重复/矛盾用量、两种工具参数别名、实际 HTTP Run/Context 和 Writer 官方模型列表响应形状。实际结果见[实施记录](../core-service/implementation.md)；真实供应商账号及其他平台实机仍未验收。

实际 wheel 构建及 541 项源码/数据字节核对、安装展开后的 CLI、ruff、三平台目标类型检查及文档链接/锚点核对通过。

API 保持 rc.54、151 操作/113 路径/304 Schema，没有新增字段、协议或数据库迁移。目录状态/ETag 以及 SDK 安装引用变化见[兼容性记录](../../reference/api/breaking-changes.md)。Parallel/Pipeshift 等其他条目没有因本次源码核对就被标为可用。
