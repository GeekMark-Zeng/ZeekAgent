---
status: current
reviewed: 2026-12-29
---

# 第三方依赖与分发

[English](third-party.md) · [使用手册](../README.zh-CN.md)

**发布前分开核对两件事。** 锁文件说明构建选中了哪些依赖，安装包清单和随包声明说明用户实际会收到哪些文件。先从对应组件找到依据。

| 组件 | 依据 |
| --- | --- |
| 桌面端、Electron 与打包 | [package.json](../../package.json) · [npm 锁文件](../../package-lock.json) |
| 原生服务、CLI、监督进程、退出监视器、浏览器工作进程和迁移工具 | [Cargo 工作区](../../Cargo.toml) · [Cargo.lock](../../Cargo.lock) |
| 原生运行环境、隔离代理与浏览器 SDK | [装配脚本](../../tooling/packaging/prepare-sidecar.mjs) · [运行环境校验](../../tooling/packaging/native-runtime.mjs) · [第三方文件](../../resources/vendor/) |
| 离线导出与历史核对 | [迁移命令](../../tooling/migration/native/) · [历史读取](../../adapters/storage/history-rs/) · [兼容测试](../../tests/compatibility/) |

[构建 Studio](../guides/studio-development.zh-CN.md) 时使用根目录的 npm 和 Cargo 锁文件。服务与[离线维护程序](../guides/recovery.zh-CN.md)由同一个 Rust 工作区构建。服务商路由和模型资料以[内置数据](../../resources/providers/model-profiles/README.zh-CN.md)提供，发请求时不会临时安装模型 SDK。实验项目单独管理依赖。

Windows 随包的 [Node 锁定清单](../../resources/browser_sdk/node-runtime.json)记录版本、可执行文件和许可证的 SHA-256。工作区优先使用已登记的系统 Node。系统未安装 Node 时，已装配的服务只向隔离进程开放通过校验的 `browser_sdk/node.exe`，不开放 SDK 目录。npm 等其他项目工具需要单独的受信任安装。

## 升级与发布核对

1. 分批升级相关依赖。查看锁文件差异，重建受影响产物，检查服务启停、浏览器隔离、模型适配、旧数据和恢复。
2. 核对装配后的 `core-runtime` 目录，包括正式构建的可执行文件、固定版本的 `wxc-exec.exe` 隔离代理、`browser_sdk/` 和安装清单。保留 `RUST-NOTICES.txt`、`MXC-LICENSE.md` 以及客户端和浏览器依赖随附的第三方声明。
3. 按实际分发包复核文件、许可证和签名状态。切换数据目录的观察期内，保持已绑定的程序不变。

## 选择相应的验证

| 变化 | 至少核对 |
| --- | --- |
| 客户端或桌面运行时 | [启动和重连](studio-ipc.zh-CN.md)、构建、打包检查和隔离资料中的交互 |
| 模型协议或能力资料 | 工具参数、流式结果、明确不支持的参数、既有配置的编辑行为 |
| 原生依赖或浏览器 SDK | [隔离边界](../architecture/tools.zh-CN.md)、命令回执、浏览器配对、旧资料读取与恢复 |
| 安装器或程序清单 | [干净环境检查与分发](../guides/studio-development.zh-CN.md#分发前的核对)。核验完整性与发布者签名时分别记录结果 |

[按改动选择测试](../verification/README.zh-CN.md) · [离线能力数据](../../resources/providers/model-profiles/README.zh-CN.md)
