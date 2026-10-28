---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 包装型 Provider：Kalibr 与 SpendGuard

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 变更](../../reference/api/breaking-changes.md)

2026-09-16，I07m3al。两个条目调用已配置的真实模型，而不是把路由或额度服务误当成聊天端点。Kalibr 固定 langchain-kalibr 0.1.0 / kalibr 1.14.4（59 包）；SpendGuard 固定 spendguard-sdk 0.6.1 / protobuf 5.29.6（46 包）。两份 Windows Python 3.12 依赖锁已实际安装。

## 共同执行边界

接受任务时解析并冻结底层模型引用及其 Provider、能力和上下文配置，最多八个路由候选。只允许一层包装，循环或嵌套包装被拒绝。包装模型声明的上下文、输出上限及能力不能超过任一候选；不通过自动换模型掩盖不兼容配置。

每次选中候选后重新校验包装 Provider 和底层 Provider，底层模型继续走核心 ModelFactory、原生协议、凭据解析与受控 HTTP。图片、工具 Schema、工具结果、reasoning_effort 与结构化输出保留；实际模型引用附在公开响应元数据中。回调只对外层计量，避免重复统计用量。实际用量未知时仍是未知。

当前配置、运行快照和未完成的模型测试/记忆任务均保护底层 Provider 引用；即使用户更改了包装配置，尚未完成的旧 Job 仍保护其冻结的旧引用。旧配置无 dependencies 字段仍可读取，新快照保存冻结的叶子绑定。

## Kalibr

配置 integration_id=chatkalibr、protocol=kalibr_router、明确 Intelligence 根 base_url、已安装 sdk_runtime_ref、credential_ref 及 kalibr：

- tenant_id：明确租户。
- goal：路由目标名称。
- paths：最多八个键值对；键为 Kalibr 候选 model_id，值为本服务已配置的 provider/model 引用。

原生 KalibrIntelligence.decide 通过核心受控通道请求 POST /api/v1/routing/decide，发送目标和候选 ID，不发送对话原文。租户和 API Key 由核心固定。返回的模型必须在冻结候选中；返回新增工具或模型参数时明确拒绝，不能改写核心权限或输出上限。

关闭 SDK 默认自动埋点、后台 AGENTS.md 同步、路径注册、隐式评分/报告、提示词修复与额外模型重试。该接入提供受控路由决策，不宣称开启了 Kalibr 全部后台产品功能。路由故障明确失败，不静默猜测候选。

## SpendGuard

配置 integration_id=spendguardchatmodel、protocol=spendguard、base_url=local://spendguard，无 API Key 引用，设置已安装 sdk_runtime_ref 与 spendguard：

- model_ref：底层 provider/model。
- socket_path：本机绝对 Unix socket 路径；需要运行原生 SpendGuard Sidecar 及支持该传输的平台。
- tenant_id、budget_id、window_instance_id：Sidecar 的明确身份。
- unit：官方 UnitRef JSON；本接入仅支持 kind=TOKEN，token_kind 为 input_token、output_token 或 total_token，unit_id 必须非空。
- pricing：官方 PricingFreeze JSON，如 pricing_version；字段严格交给固定版本 protobuf 校验。
- claim_amount_atomic：用户明确设置的正整数预留量。

原生 SpendGuardChatModel 执行握手、PRE 决策、底层模型调用与 POST 结算/释放。调用签名绑定本次模型尝试 ID，不只使用消息条数。决策前再次请求核心授权；仅 CONTINUE 执行，DEGRADE 不修改核心配置，外部停止/跳过/审批需求会阻止调用，不能替代核心审批。工具绑定保留受控包装。

核心没有重新引入 V1 全局硬预算；这是用户显式选用的外部额度 Provider。实际 token 用量存在时按所选单位结算；未知时使用用户预留量作为外部估算，不把它当作实际用量或远端账单。内层失败沿用原生失败释放流程；进程被强制终止或 Sidecar 失联时依赖 Sidecar 的预留 TTL 收敛，不能宣称远端结算已确认。真实 Sidecar 的策略、审批、TTL、失联恢复和 Unix socket 支持列入人工验收。

两个包装型条目的模型发现返回 422，候选与底层模型都来自显式配置引用。

## 验证与契约

本阶段 39 项针对性测试通过：5 项真实 Kalibr SDK/受控 HTTP 场景，4 项已安装 SpendGuard SDK 配合 Sidecar 方法替身的生命周期场景，5 项冻结/能力约束场景，3 项 HTTP 测试/引用保护场景和 22 项目录契约回归。Sidecar 替身不是实际 Sidecar 验收。

API rc.66 新增 KalibrOptions、SpendGuardOptions、ProviderDefinition.kalibr/spendguard、kalibr_router/spendguard 协议与本地 SpendGuard URI；312 Schema，151 操作/113 路径不变。严格客户端须更新。OpenAPI YAML 将 Provider 定义及选项拆入独立文件，使用 YAML 的工具必须携带这些文件；单文件 JSON 可继续直接使用。

至此目录 83 项均有代码接入，其中 Apple 和 Sidecar 等仍受平台与外部依赖约束。自动云身份和最终发布回归继续跟踪，不能把目录接通计数当作发布验收通过。
