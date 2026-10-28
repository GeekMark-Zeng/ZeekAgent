---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService 0.1.0rc1 发布候选

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


本页保留 rc1 历史材料；当前编码增强候选见 [0.1.0rc2](rc2.md)。

[文档索引](../../../legacy-documentation-home.md) · [能力与全部 API](../../../overview/current-capabilities.md) · [人工验收手册](../../../verification/core-service/user-acceptance.md) · [回归证据](../../../verification/core-service/release-regression.md)

本次交付仅包含 Agent 核心服务。包版本 0.1.0rc1、设计 API 1.0.0-rc.67、Provider 目录 2026-09-16.15。83 项接入均有代码实现；70 个可选 SDK 在用户显式安装时下载，核心 wheel 不打包虚拟环境、模型权重或容器镜像。客户端、PTY、工作流代码节点、全局硬预算等范围以已确认的 V1/V2 决策为准。

本地发布验证：固定清单 3,434 通过、8 环境跳过；另新增契约测试 1 项通过。唯一首次超时已定向复核，无未解决失败；清单无漏项/重复。ruff、三平台类型检查、安装/升级/恢复及依赖检查通过。正式发布仍待下述人工验收。

## 候选版与正式发布

候选包供验收使用，不宣称全部供应商真实账号或四个平台已通过。当前 Windows x64 的干净安装、历史 wheel 升级、HTTP 资源、重启、离线备份/恢复、安装后的原生 SDK 桥接及随包 ripgrep 已验证；完整自动化结果见回归页。待用户执行的账号、设备、Docker、钥匙环、Apple 和 Sidecar 项目均在[验收手册](../../../verification/core-service/user-acceptance.md)中给出步骤、通过标准和记录格式。

代码和文档没有发布到包仓库或生产环境，也没有推送 Git。维护者完成适用人工项目、确认项目自身许可及支持矩阵后，再决定正式发布。不要将未验收项填写为通过。

## 构建与安装

需要 Python 3.12；源码环境使用 uv.lock 固定版本：

~~~sh
uv sync --locked
uv run ruff check src tests
uv run --no-editable --reinstall-package zeekagent-core mypy
uv build --no-build-isolation
~~~

候选分发目录为 CoreService/dist/0.1.0rc1。wheel、sdist、安装约束、机器 OpenAPI、验收文档及来源材料在发布归档中；SHA256SUMS 用于校验，release-manifest.json 记录源码提交、版本和文件身份。分发归档不包含源码环境或任何真实凭据。

安装命令和各平台差异见[人工验收准备](../../../verification/core-service/user-acceptance.md#开始前)。仅基础安装时下载核心依赖；Docker SDK 为 sandbox extra，镜像使用显式 prepare；Provider 使用 provider-runtime validate/resolve/install。

## 数据升级与恢复

升级前停服并备份，保留旧 wheel/依赖锁。当前应用迁移头为 0033_installations；服务在必要升级前自动备份。候选版不引入新的数据库迁移。基础环境 123 个发行包的依赖检查及 sandbox extra 安装后的 124 包检查均通过；69 个独立 SDK 环境也已逐一通过依赖检查。真实容器引擎仍需 UA03。

已用 2026-09-09 留存的 0.1.0.dev0 wheel 创建工作区、会话及原生 Store 记忆，升级候选版后核对保留，再实际执行 backup/validate/restore/status/activate；恢复后内容与备份一致。这不代替真实长任务/跨平台的故障验收，详见[恢复说明](../../core-service/features/database-restoration.md)。

新协议、专用配置、云身份字段和 OCI 相对路径收紧的迁移要求集中见[API 兼容性记录](../../../reference/api/breaking-changes.md)。模块化 OpenAPI 与单文件 JSON 有持续一致性测试，客户端可用设计 JSON 生成类型，并用运行时 /openapi.json 核对实际接口。

## 材料导航

| 材料 | 用途 |
|---|---|
| [当前能力](../../../overview/current-capabilities.md) | 全部服务能力、151 个操作、83 个内置条目及历史变化 |
| [API 参考](../../../reference/api/api-reference.md) | 请求、响应、版本、幂等与调用顺序 |
| [数据模型](../../../../reference/api/api-models.md) | 313 个设计 Schema 的字段与约束 |
| [OpenAPI](../../../../reference/api/openapi/README.md) | 模块化 YAML、分发 JSON 和验证说明 |
| [122 项验收台账](../../../verification/core-service/acceptance-ledger.md) | 原始需求、实现、测试与人工证据对应 |
| [人工验收](../../../verification/core-service/user-acceptance.md) | 不能在当前环境代做的实机/账号任务 |
| [Provider 验收矩阵](../../../verification/provider-acceptance.md) | 逐条真实模型/端点/身份验收记录 |
| [第三方来源](../../../../reference/third-party.md) | 原生资产、安装依赖和许可元数据 |

## 候选文件摘要

| 文件 | 字节数 | SHA-256 |
|---|---|---|
| zeekagent_core-0.1.0rc1-py3-none-any.whl | 8530769 | 631844d38119b57ad9efcf1d846d672da83dba04c4d086859ec078c78661965c |
| zeekagent_core-0.1.0rc1.tar.gz | 8070577 | 0037359c5829f9fb87204d490e5cd11a8c2f9cd0814b7b4db36f5348d03df9a1 |

归档内 SHA256SUMS 校验其随附文件；分发目录的 SHA256SUMS 另包含 ZIP 自身。release-manifest.json 指向最终源码提交与版本；regression-evidence.json 保存本次固定用例及复核/跳过结果。
