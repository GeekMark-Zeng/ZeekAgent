---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Windows 交付产物

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本页为 S95 release 产物记录。后续 S96 启动错误提示及 S97 流式存储修复已更新调试版及随包运行时，尚未重建下列 release 产物；见[启动修复记录](../shared/2026-10-12-service-startup.md)及[存储修复记录](../../implementation/core-service/stream-storage.md)。下列源码一致性结论以 S95 构建时为准。

S98会话摘要和轨迹已更新源码及前端构建；独立debug可执行文件被正在运行的开发进程占用，未覆盖，也未重建安装包。开发模式可通过Vite热更新加载UI，详见[会话轨迹说明](../../../implementation/studio-client/panels-and-trace.md)。

构建日期：2026-10-12。平台：Windows x64。版本：0.1.0。随包 CoreService：0.1.0rc2，API：1.0.0-rc.79（161 操作、120 路径、325 模型）。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 18645504 | `282a5683c08d1c540b10fff4484052f02746e6af6b7a3b6cfe49376274d8ab2c` |
| `src-tauri/target/release/zeekagent-core.exe` | 232448 | `01073cb9d92d2596b6822bf520d0fa5a64e88dff935ca2634c0d63405f9c4cb9` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 59682942 | `c29a1d796313ea3d4a76416e2177f7933409e7297024491b58d5baee20c3a5af` |

打包清单的 `sourceHash` 为 `2a79140233c61221ad1ded5a1810046891f28e5095c4db8233c6be746ffdaad7`。Sidecar 资源目录和 release 副本中的 593 个 Python 源文件均与当前 CoreService 源码逐字节一致，已删除模块没有再次进入包中。Python 版本为 3.12.14。

## 当前内容与数据规则

- 内置模式为 UltraBuild、Build（内部 `deepbuild`）和 Plan；每任务子 Agent 并发只使用一个设置，默认 5。
- 本包包含发布前兼容层清理，以及本轮复审发现的标题生成竞态、权限说明、外部编辑参数说明和备份清单校验修正。
- 仅支持当前数据库和连接配置格式，不自动升级旧开发数据。保留原数据文件，使用独立 profile 验证，见[运行与调试](../../guides/development.md)。
- 安装包不包含开发日志、临时测试数据或原始验收截图。开发记录统一放仓库根目录 `.dev/`，见[开发产物管理](../../../guides/development-artifacts.md)。

## 验证范围

前端 582 项、Rust 46 项独立测试、5 项契约生成测试及 4 项打包运行时检查通过。Rust 检查包含真实服务的对话、跟进任务、工作流、工作区变更、导入导出、生命周期、打包服务和字体。两个仅由父测试调用的子进程探针随父测试执行；需要联网安装 SDK 的可选测试未运行。

后端完整验证和本轮目录整理结果见[复审记录](../shared/2026-10-12-cleanup.md)。构建、类型、中文文案与契约漂移检查通过；构建仍提示第三方 UI 分包超过 500 kB，这属于体积提示，不代表构建失败。

当前产物尚未进行代码签名或对外发布；未重新执行依赖真实模型账号的整轮游戏开发。此前各版本的界面验收和修复证据见[实施记录](../../history/studio-client/implementation.md)，不将历史测试数量计入本轮。

## 重新生成

在 `StudioClient` 运行 `npm run desktop:build`。构建产物留在工具约定的 `src-tauri/target/` 并被 Git 忽略；直接分发可执行文件时需同时保留对应的 `core-runtime/` 和 Sidecar，不能仅复制 Studio 可执行文件。
## S97补充（2026-10-12）

流式存储去重已更新随包资源和debug程序（current-2、594个Python模块），本页上方的release与安装包仍是S95产物，**不包含此次存储修复**。使用本轮修复应启动当前debug构建或重新执行桌面构建。实现和验证见[流式存储记录](../../implementation/core-service/stream-storage.md)。

## S99补充（2026-10-12）

内置资源与debug构建已包含单个无效技能的隔离修复，594个Python模块与当前源码一致，sourceHash为`b762632040eab716239c41d99451c1a29953d03330c4da8568e863cfc351a78b`。开发环境自动重新启动服务后，当前共享目录读取200；没有修改用户技能文件。上方release和安装包仍未重建。验证见[技能来源](../../history/core-service/features/skills.md)。
