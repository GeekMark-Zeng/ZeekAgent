---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Databricks 明确端点原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-16，I07m3ab。保留 ChatDatabricks 模型类与原生输入构造，将请求交给服务提供的受控 OpenAI 客户端。服务只使用显式工作区、模型和凭据，不构造默认 WorkspaceClient，不从机器登录状态发现或切换工作区。

```powershell
zeekagent provider-runtime install chatdatabricks --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

155 包 Windows x64 / Python 3.12 完整锁已安装，固定 databricks-langchain 0.20.0、langchain-openai 1.6.2、openai 3.14.0。完整依赖包含 MLflow、Unity Catalog、numpy/pyarrow 等较大库，全部位于独立环境，在安装阶段下载；不启动 MLflow 服务、自动跟踪、模型上传或部署。

Provider 明确填写 protocol=openai_chat、sdk_runtime_ref、凭据引用与完整 base_url，例如 https://workspace.cloud.databricks.com/serving-endpoints。model profile 的 name 指定实际已部署 serving endpoint。实际聊天调用根下 /chat/completions，模型名放在原生请求体中。此根由 databricks-openai 原生客户端的端点构造确认。

凭据引用提供个人访问 token 或外部取得的访问 token 原值，核心逐请求添加 Bearer 认证。没有自动 OAuth、AI Gateway 路由、工作区管理或端点部署；这些模式不能凭 SDK 已安装推断为可用。模型发现仅查询明确资源根下 /models，端点未提供时返回真实错误，不使用管理端权限补查。

保留图片、工具历史与嵌套 Schema，转发停止词、输出上限和 reasoning_effort。字段支持以实际模型和用户声明为准，不根据模型名称删除用户 Schema。公开 reasoning、custom_outputs、工具片段、完成原因与原始用量保留；只有完整一致的整数用量计入实际统计。

通过 docs-langchain MCP 核对官方目录，沿用 reference-langchain 的 BaseChatModel 原生接口，并核验固定 [databricks-langchain 0.20.0](https://pypi.org/project/databricks-langchain/0.20.0/)与 [databricks-openai 0.17.1](https://pypi.org/project/databricks-openai/0.17.1/)的输入、客户端和端点构造源码。

33 项实际 SDK/模拟 HTTP、参数、用量、版本、工作区环境隔离和公开元数据场景通过；另有 22 项目录/API 契约回归，共 55 项。类型与静态检查通过，本批未运行完整服务套件；真实工作区、在线模型和其他平台待用户验收。

目录 70 available / 13 pending、57 SDK、73 条目/协议组合，修订 2026-09-16.4。API rc.56、151 操作/113 路径/305 Schema 不变；无业务字段或数据库迁移。


2026-09-16 后续更新：本页记录初始明确端点接入阶段；自动身份获取与刷新已由 [I07m3am](cloud-identity.md) 完成。当前 V1 继续使用明确推理端点，模型管理目录、项目连接发现和部署不由身份配置自动开启。
