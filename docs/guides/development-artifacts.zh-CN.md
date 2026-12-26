---
status: current
reviewed: 2026-12-26
---

# 查找数据和日志

[English](development-artifacts.md) · [使用手册](../README.zh-CN.md)

| Windows 路径 | 内容 |
| --- | --- |
| `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev` | 日常桌面开发库和资源 |
| `%LOCALAPPDATA%\dev.zeekagent.studio\core` | 安装版数据 |
| `%APPDATA%\dev.zeekagent.studio\connection.json` | 连接偏好 |
| `%LOCALAPPDATA%\dev.zeekagent.studio\logs` | 桌面与服务日志，开发版查看 `studio-dev.log` 和 `core-dev.log` |
| `.dev/core-service/local` | 根命令启动的独立服务默认数据 |
| `.dev/studio-client/releases/electron` | 解包应用和安装包产物 |

隔离测试使用绝对路径 `STUDIO_PROFILE_DIR`，该目录里的数据、连接配置和日志优先。外部服务自行管理其数据目录。

临时文件放在 `.dev/core-service` 或 `.dev/studio-client` 下，按任务分组。清理前核对归属和未结操作。`.dev` 可能包含长期使用的独立库，不能整目录清空。参见[离线维护](recovery.zh-CN.md)。

### 回收构建空间

| 目录 | 清理前核对 |
| --- | --- |
| `target/debug/incremental` | Cargo 可重新生成这些文件。等使用该工作树的构建和测试都结束后再处理。 |
| `.dev/rust` | 分清临时构建、可丢弃的测试用例、离线依赖、封存输入、核对中的资料和冷备副本。仅凭目录名称无法判断用途。 |
| `.dev/studio-client/tmp` 和 `.dev/studio-client/cache` | 先检查桌面程序、浏览器和安装器进程。保留复现本次构建所需的工具和输入。 |

在工作树根目录用 `cargo clean --profile dev --dry-run` 预估全部调试构建的清理范围，它也包括增量缓存以外的内容。不要删除已登记的程序、当前测试运行时、未完成的 `.swap` 目录、`.hold` 标记或[恢复](recovery.zh-CN.md)所需的备份。Windows 可能按多个路径重复统计同一份硬链接文件，清理后应核对磁盘实际可用空间。
