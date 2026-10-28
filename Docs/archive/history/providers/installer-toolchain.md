---
status: historical
reviewed: 2026-10-13
---

# 固定依赖安装工具链

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/provider-runtime.md) and the documentation index.

[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [目标机器解析](sdk-resolution.md)

2026-09-16，I27d。核心服务固定依赖 pip 26.2.1。SDK/Plugin 的新环境使用 Python venv --without-pip 创建，再通过核心固定 pip 的 --python 参数管理目标解释器；不再依赖不同 Python 安装附带的 ensurepip 版本，也不在业务安装过程中自动升级工具。

本机 Python 3.12.14 附带 pip 25.0.1。它对 extra == "v1" 与 extra=hosting 的比较抛出 InvalidVersion，导致合法 wheel 无法安装；langchain-azure-ai 的 v1/hosting extras 触发了此问题。已用本地 HTTP 索引与最小 wheel 复现失败，修复后实际安装成功，未选中的可选依赖没有被安装。

使用 pip 官方支持的 [管理其他解释器](https://pip.pypa.io/en/latest/topics/python-option/)方式。安装保留显式包索引、完整 wheel 哈希、仅二进制包、隔离配置、超时、取消及失败处理；解析仍是 dry-run，只输出可审核计划，不安装 SDK。已有 SDK 引用和环境不被修改。

只有 pip 新增到核心锁；uv.lock 中所有既有包版本保持不变，requirements.lock.txt 已同步导出。pip 是安装工具，厂商 SDK 和大依赖仍安装在独立环境。开发源码更新后需同步核心依赖；仅替换源码而跳过依赖安装不属于完整升级。

验证：本地 wheel 复现修复前 1 项失败，修复后与安装/发布/解析回归共 37 项通过；ruff/mypy 通过。新工具实际完成 DeepSeek 目标机器依赖解析，返回不可变计划；Azure 依赖解析也越过旧 extras 错误并成功生成报告。没有将依赖解析写成 Azure 模型调用成功。本批未运行完整服务套件。

API rc.56、151 操作/113 路径/305 Schema 及目录 68/15 不变。无业务字段、权限或数据库迁移；属于安装行为修复，完整发布与其余云 SDK 接入继续。
