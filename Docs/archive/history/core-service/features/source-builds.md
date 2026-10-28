---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 按需 SDK 的显式源码构建

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [SDK 环境](../../providers/sdk-runtimes.md) · [安装工具链](../../providers/installer-toolchain.md)

2026-09-16，I27e。Watsonx 所需的 ibm-cos-sdk、ibm-cos-sdk-core、ibm-cos-sdk-s3transfer 2.14.3 在 PyPI 只有源码归档，原来的 wheel-only 安装流程无法完成依赖安装。现增加显式源码构建能力，依赖仍在用户安装 SDK 时下载，不把这些大型 SDK 放进核心 wheel。

默认锁格式 1.0 的行为不变：只接受 wheel，序列化不增加默认空字段，64 个已有安装引用重新读取均保持有效。需要源码时使用 SDKRuntimePlan 1.1，明确提供排序且唯一的 source_builds 包名，以及完整 build_requirements 锁。源码包必须在运行依赖锁中，来源归档和构建依赖都必须有精确版本及 SHA-256；构建与运行依赖重叠时版本必须一致。

安装步骤是创建全新独立环境，先按哈希安装锁定的构建工具 wheel，再对 source_builds 中的包开放源码格式。其他依赖仍只接受 wheel。使用核心固定 pip、--require-hashes、--no-build-isolation 和 --check-build-dependencies，不让 pip 自动建立并解析另一个未锁定构建环境。源码后端实际需要但未提供的依赖会导致构建失败；不会因此自动下载补齐。SOURCE_DATE_EPOCH 固定为 1980-01-01，构建阶段使用独立 HOME 路径。

源码构建会执行所选来源包的构建后端，属于受信任的本机安装；独立 Python 环境不是操作系统安全沙箱。锁标识来源包和构建工具，不承诺不同操作系统/编译器得到逐字节相同的本地构建产物。需要编译器而环境未具备时明确失败，不安装未完成的 SDK，不写成功 manifest。

解析器沿用明确 PyPI 来源和当前主机校验，只为 source_builds 中的包接受精确命名的 .tar.gz/.zip；其他来源、未声明源码、哈希缺失和版本冲突继续拒绝。解析前先准备已锁定构建工具，生成的 1.1 计划保留构建锁与源码清单。CLI validate/resolve/install 的 JSON 结果在使用 1.1 时附带 source_builds；1.0 输出不变。旧版本核心不能读取 1.1 锁，须先升级，见[兼容性记录](../../../reference/api/breaking-changes.md)。HTTP API 保持 rc.62、151 操作/113 路径/308 Schema。

验证：43 个不同安装/解析/锁引用场景通过，覆盖真实本地源码构建、默认拒绝源码、错误哈希、缺失构建依赖不自动下载和旧锁稳定性。真实 IBM 验证采用 setuptools 80.9.0、wheel 0.45.1 的独立哈希锁，三个 COS 2.14.3 来源包全部构建；langchain-ibm 1.1.0 / ibm-watsonx-ai 1.7.2 的 54 个运行依赖安装完成，通过 pip check 与原生 ChatWatsonx 导入检查。该证据只证明安装路径，Watsonx 推理接入仍在独立任务中继续。

固定来源：[ibm-cos-sdk](https://pypi.org/project/ibm-cos-sdk/2.14.3/)、[ibm-cos-sdk-core](https://pypi.org/project/ibm-cos-sdk-core/2.14.3/)、[ibm-cos-sdk-s3transfer](https://pypi.org/project/ibm-cos-sdk-s3transfer/2.14.3/)。源码与工具哈希随实际 SDK 1.1 锁保存，不依赖网页显示的可变 latest 标签。
