---
status: current
reviewed: 2026-12-19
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
