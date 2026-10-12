# ZeekAgent

本仓库包含 Agent 核心服务和桌面客户端。核心服务负责执行、权限、持久化与恢复；客户端负责交互及原生传输。

| 入口 | 用途 |
|---|---|
| [项目结构](docs/project-structure.md) | 目录职责、依赖边界和新增文件的归属 |
| [开发产物管理](docs/development-artifacts.md) | 日志、报告、截图、隔离数据目录及 Git 排除规则 |
| [本轮复审记录](docs/verification/2026-10-12-cleanup.md) | 2026-10-12 清理复核、修复和验证结果 |
| [内置服务启动修复](docs/verification/2026-10-12-service-startup.md) | 旧数据保留、默认开发环境恢复与启动错误提示 |
| [CoreService](CoreService/README.md) | Python 服务安装、启动、API 和服务设计 |
| [StudioClient](StudioClient/README.md) | 桌面客户端运行、构建、测试和界面文档 |

当前应用尚未正式发布，只支持当前数据格式，不自动升级旧开发数据库。旧数据应保留，开发验证使用独立目录，见[当前格式说明](CoreService/docs/implementation/pre-release-cleanup.md)。

正式源码、依赖锁、契约和文档纳入 Git。临时开发产物统一放在根目录 `.dev/`，按模块分类，该目录整体被忽略。
