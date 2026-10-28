---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# KServe 与 Parallel 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-15，I07m3v。两个接入均运行官方 LangChain 模型类，复用其请求构造，并通过已有受控 OpenAI 客户端解析 SSE。原生实现缺失的工具/图片历史、reasoning 与用量处理集中在共享适配器；不启动隐式协议探测、额外客户端或供应商资源管理。

| 接入 | 已安装 Windows x64 / Python 3.12 锁 | 配置 |
|---|---|---|
| ChatKServe | langchain-kserve 0.2.3、langchain-openai 1.6.2，共 39 包 | protocol=openai_chat；base_url 为明确服务根，实际聊天与发现走 /v1/chat/completions、/v1/models；model 为已部署模型 |
| ChatParallel | langchain-parallel 0.5.0、langchain-openai 1.0.0、openai 1.109.1，共 42 包 | protocol=openai_chat；示例根 https://api.parallel.ai；明确模型、凭据与 SDK 引用 |

```powershell
zeekagent provider-runtime install chatkserve --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
zeekagent provider-runtime install chatparallel --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

核心依赖不增加；依赖在安装阶段进入独立环境。包和构造辅助依赖均固定版本，更新须重新审核和验证。认证仍由核心逐请求注入，遵循当前配置与冻结执行目标；实际模型能力与用户声明控制图片、工具和思考参数，不使用目录静态能力表作为拒绝依据。

KServe 本接入只实现明确选择的 OpenAI Chat 协议，不探测、不转换成 V2 张量推理；服务和模型须预先部署。Parallel SDK 文档注明部分模型/服务端可能忽略 max_tokens、工具及其他参数，适配器完整传递用户设置，不据此承诺远端账单或生成长度严格封顶。实际账号验收必须核实所选模型。模型列表只查询真实端点，缺失时明确失败，不虚构目录。

工具与 JSON Schema 保持结构，max_tokens、停止词和 reasoning_effort 原样传入；未设置思考强度则省略。保留 Parallel 的公开 basis、interaction_id。用量只接受完整、一致、非负整数记录，不把缺失当零；错误流或响应身份变化不能成为成功回答。

通过 docs-langchain MCP 核对[官方目录](https://docs.langchain.com/oss/python/integrations/chat)，结合 reference-langchain 的 BaseChatModel 契约和固定发行包源码核实构造/传输：[KServe 0.2.3](https://pypi.org/project/langchain-kserve/0.2.3/)、[Parallel 0.5.0](https://pypi.org/project/langchain-parallel/0.5.0/)。

验证：30 项原生 SDK/HTTP 接口、32 项参数/错误流/原始用量/来源信息/固定版本以及 22 项目录/API 契约回归，共 84 项通过。使用实际 SDK 和受控模拟 HTTP；本批未重复全服务回归。真实账号、KServe 集群与其他平台仍待用户验收。

目录 64 available / 19 pending、51 SDK、67 条目/协议组合，修订 2026-09-15.10。API rc.56、151 操作/113 路径/305 Schema 不变，无字段或数据迁移。
