---
status: current
reviewed: 2026-12-19
---

# 仓库地图

[English](project-structure.md) · [使用手册](../README.zh-CN.md)

从仓库根目录启动。两个工程各自管理依赖锁和构建环境。

| 路径 | 职责 |
| --- | --- |
| [package.json](../../package.json) · [scripts](../../scripts/) | 统一命令与 Python 入口选择 |
| [StudioClient/src](../../StudioClient/src/) | React 页面、本地状态、语言资源和生成的契约类型 |
| [StudioClient/desktop](../../StudioClient/desktop/) | 宿主进程、隔离桥接、服务监管和浏览器 |
| [StudioClient/scripts](../../StudioClient/scripts/) | 打包、契约生成及文档检查 |
| [CoreService/src](../../CoreService/src/) | 领域模型、接口、执行模块、内置能力和存储 |
| [CoreService/tests](../../CoreService/tests/) · [StudioClient/tests](../../StudioClient/tests/) | 服务端与客户端回归 |
| [Docs](../README.zh-CN.md) | 指南、架构、接口定义、决策与验证 |
| [Prototypes](../../Prototypes/hyperagent-coordination/README.zh-CN.md) | 使用示例数据的独立设计实验 |
| `.dev/` | Git 忽略的[本地产物](../guides/development-artifacts.zh-CN.md) |

修改能力时先定位公开契约和测试。排查界面时，从操作标识沿桌面桥接找到组件。构建脚本依赖两个工程的同级路径，安装依赖时保留各自的作用域。
