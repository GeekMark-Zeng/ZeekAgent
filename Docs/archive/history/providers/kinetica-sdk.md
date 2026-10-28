---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Kinetica SQLAssist 接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3af。固定 `langchain-kinetica 1.3.0`、`gpudb 7.2.3.12` 与 52 包 Windows x64/Python 3.12 哈希锁，实际独立环境已安装。配置 `integration_id=chatkinetica`、`protocol=kinetica_sql`、已安装 `sdk_runtime_ref`、明确数据库 JSON API 根及 Bearer 凭据引用。模型 Profile 的名称描述该服务端模型，实际返回的模型名称保留在响应元数据。

接入复用 ChatKinetica 的消息转换，向明确根路径下的 `/chat/completions` 请求 SQLAssist 生成结果。数据库表结构、规则与样例通过输入消息提供；不自动读取数据库 context，不运行 GENERATE PROMPT，也不自动执行生成的 SQL。工作区文件/工具的既有权限流程保持原有语义。

避免原生构造器通过环境变量寻找数据库、读取服务器属性或切换集群：服务使用已授权的异步 HTTP，认证由核心实时注入。两层原生 `status=OK` / `data` 封装均要校验，再读取唯一的 assistant completion；外层或内层失败不会成为成功消息。完整响应一次投影，保留实际公开思考与实际用量，缺少或不一致的 token 计数保持未知。

用户声明的图片、思考强度、工具和 Schema 输入继续保留或透传，不根据 LangChain 目录标签否决；但 SQLAssist 默认用途是生成 SQL，扩展能力必须由实际配置的服务器实现。输出上限、模型名及可选参数随请求发送，服务不声称所有数据库版本都实现这些参数。标准图片块转换为传输消息，工具结果保留调用 ID，扩展端点返回的工具调用仍交给核心 Agent 执行。本次自定义能力测试使用模拟服务器，不代表官方 SQLAssist 多模态/工具功能承诺。

没有内置模型发现接口，发现请求返回 422 model_capability_unsupported，用户显式配置 Profile。当前认证为明确 Bearer token；没有自动 OIDC 登录/刷新，也不从 KINETICA_USER/KINETICA_PASSWD 隐式获取身份。

API rc.60 新增 kinetica_sql 协议；151 操作、113 路径、306 Schema 不变。严格枚举客户端读取更新目录或配置新 Provider 前需升级类型；旧请求/序列化不变，无数据库迁移。

验证覆盖原生消息/上下文、明确目标与凭据、两层错误封装、未知用量、扩展图片/工具两轮/公开思考、HTTP Run/Context、协议拒绝与 SDK 版本。来源：[LangChain 目录](https://docs.langchain.com/oss/python/integrations/chat)（docs-langchain 核对）、[Kinetica 认证](https://docs.kinetica.com/7.2/api/concepts/)、[SQL-GPT 概念](https://docs.kinetica.com/7.2/aws/sql-gpt/concepts/)，以及上述固定版本的 ChatKinetica 和 GPUdb 原始 JSON 请求源码。真实数据库与其他平台按[用户验收](../../verification/core-service/user-acceptance.md)执行。
