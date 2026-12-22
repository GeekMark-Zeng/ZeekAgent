---
status: current
reviewed: 2026-12-22
---

# 第三方依赖与分发

[English](third-party.md) · [使用手册](../README.zh-CN.md)

| 组件 | 依据 |
| --- | --- |
| 桌面端、Electron 与打包 | [package.json](../../package.json) · [npm 锁文件](../../package-lock.json) |
| 原生服务、CLI、监督进程、退出监视器、浏览器工作进程和迁移工具 | [Cargo 工作区](../../Cargo.toml) · [Cargo.lock](../../Cargo.lock) |
| 原生运行环境、隔离代理与浏览器 SDK | [装配脚本](../../tooling/packaging/prepare-sidecar.mjs) · [运行环境校验](../../tooling/packaging/native-runtime.mjs) · [第三方文件](../../resources/vendor/) |
| 旧版离线导出与兼容测试样本 | [pyproject.toml](../../pyproject.toml) · [uv.lock](../../uv.lock) · [旧版依赖约束](../../requirements.lock.txt) |

[构建 Studio](../guides/studio-development.zh-CN.md) 时使用根目录的 npm 和 Cargo 锁文件。随包核心服务运行时无需 Python，也不会临时安装模型 SDK。单独保留旧版锁定环境，供[离线导出](../guides/recovery.zh-CN.md)和兼容测试使用。实验项目独立管理依赖。

Windows 随包的 [Node 锁定清单](../../resources/browser_sdk/node-runtime.json)记录版本、可执行文件和许可证的 SHA-256。工作区优先使用已登记的系统 Node。系统未安装 Node 时，已装配的服务只向隔离进程开放通过校验的 `browser_sdk/node.exe`，不开放 SDK 目录。Python 和 npm 仍需单独的受信任安装。

### 升级与发布核对

1. 分批升级相关依赖。查看锁文件差异，重建受影响产物，检查服务启停、浏览器隔离、模型适配、旧数据和恢复。
2. 核对装配后的 `core-runtime` 目录，包括正式构建的可执行文件、固定版本的 `wxc-exec.exe` 隔离代理、`browser_sdk/` 和安装清单。保留 `RUST-NOTICES.txt`、`MXC-LICENSE.md` 以及客户端和浏览器依赖随附的第三方声明。
3. 按实际分发包复核文件、许可证和签名状态。切换数据目录的观察期内，保持已绑定的程序不变。
