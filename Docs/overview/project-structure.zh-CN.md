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
| [contracts/api](../../contracts/api/) | OpenAPI 原文和工作区导入导出格式 |
| [tooling](../../tooling/) | 构建路径与架构检查 |
| [StudioClient/packages/client-core](../../StudioClient/packages/client-core/) | 不依赖 React 的会话状态、缓存、事件回放和目录翻页 |
| [StudioClient/packages/client-sdk](../../StudioClient/packages/client-sdk/) | 请求与事件接口、生成类型和校验器 |
| [StudioClient/packages/design-system](../../StudioClient/packages/design-system/) | 界面共享的视觉变量 |
| [evals](../../evals/) | 固定负载入口和会议室同题样本 |
| [StudioClient/src](../../StudioClient/src/) | React 页面、视图状态和语言资源 |
| [StudioClient/desktop](../../StudioClient/desktop/) | 宿主进程、隔离桥接、服务监管和浏览器 |
| [StudioClient/scripts](../../StudioClient/scripts/) | 打包、契约生成及文档检查 |
| [CoreService/src](../../CoreService/src/) | 领域模型、接口、执行模块、内置能力和存储 |
| [CoreService/tests](../../CoreService/tests/) · [StudioClient/tests](../../StudioClient/tests/) | 服务端与客户端回归 |
| [Docs](../README.zh-CN.md) | 指南、架构、接口说明、决策与验证 |
| [Prototypes](../../Prototypes/hyperagent-coordination/README.zh-CN.md) | 使用示例数据的独立设计实验 |
| `.dev/` | Git 忽略的[本地产物](../guides/development-artifacts.zh-CN.md) |

修改能力时先定位公开契约和测试。排查界面时，从操作标识沿桌面桥接找到组件。构建脚本依赖两个工程的同级路径，安装依赖时保留各自的作用域。

### 替换实现时从哪里入手

~~~mermaid
flowchart LR
  UI[Studio] --> State[client-core]
  State --> SDK[client-sdk]
  UI --> Bridge[Preload]
  Bridge --> Host[Electron]
  Host --> Runtime[Bundled runtime]
  Host --> API[HTTP / SSE]
  Schema[contracts/api] -.-> SDK
  Schema -.-> API
~~~

- **换 UI**　保留 client-core 的缓存与事件恢复，向 CoreApi 传入请求函数。桌面网络仍由受信任宿主管理，界面不直接联网。
- **换桌面运行时**　从[启动适配器](../../StudioClient/desktop/runtime/bundled.ts)和[构建脚本](../../StudioClient/scripts/prepare-sidecar.mjs)入手，分别检查服务、浏览器、监控、SDK 和离线维护。启动路径只能来自受信任的安装资源。
- **换执行引擎**　遵循[运行内核](../../CoreService/src/modules/agent/internal/kernel/)的单步执行接口。先证明旧检查点、取消、输入修订及未知效果恢复兼容，再替换图实现。

根目录执行 `npm run check:architecture`。检查会单独编译客户端核心与 SDK，并扫描服务端模块依赖及已登记的事务访问。
