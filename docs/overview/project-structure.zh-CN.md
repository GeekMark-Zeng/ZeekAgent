---
status: current
reviewed: 2026-12-22
---

# 仓库地图

[English](project-structure.md) · [使用手册](../README.zh-CN.md)

在根目录运行 `npm start`。首次准备客户端执行 `npm run setup`，开发原生服务时执行 `npm run core:setup`。npm 与 Cargo 分别读取根目录锁文件。`npm run fixtures:setup` 为离线转换、对照测试与契约检查准备锁定的 Python 环境。

~~~mermaid
flowchart LR
  UI[Studio] --> Client[client-core]
  Client --> SDK[client-sdk]
  UI --> Bridge[desktop-bridge]
  Bridge --> Host[Electron]
  Host -->|HTTP / SSE| Server[Server]
  CLI[CLI] --> Server
  Server --> Engine[Engine adapter]
  Engine --> Kernel[Kernel]
  Engine --> Policy[Harness]
  Engine --> Review[Verification]
  Engine --> Store[Storage]
  Contracts[Contracts] -.-> SDK
  Contracts -.-> Server
~~~

| 目录 | 职责 |
| --- | --- |
| [apps/studio](../../apps/studio/) | React 页面和本地视图状态 |
| [apps/desktop](../../apps/desktop/) | Electron 宿主、沙箱预加载、服务监督与隔离浏览器 |
| [apps/server](../../apps/server/) | 服务装配、HTTP、事件流与启动配置 |
| [apps/cli](../../apps/cli/) | 命令行、离线数据库维护和 SDK 管理 |
| [packages/client-core](../../packages/client-core/) | 缓存、增量更新、分页与断线恢复 |
| [packages/client-sdk](../../packages/client-sdk/) | 服务协议、生成类型和请求校验 |
| [packages/desktop-bridge](../../packages/desktop-bridge/) | 从渲染进程访问受控宿主接口 |
| [packages/design-system](../../packages/design-system/) | 共享控件、图标、语言资源和主题变量 |
| [contracts](../../contracts/) | OpenAPI、事件、运行时、IPC、工具与验收数据格式 |
| [core](../../core/) | 领域对象、调度与取消、权限、协调、上下文、记忆、复核和工作流规则 |
| [harnesses](../../harnesses/) | 标准与极简策略，只能在已授权范围内选择工具 |
| [adapters](../../adapters/) | 执行框架、数据库、模型、浏览器、文件、进程、网络及 MCP |
| [resources](../../resources/) | 角色、技能、提示词、工作流示例、服务商和原生资源 |
| [tests](../../tests/) | 跨层契约、模块、集成、兼容性、端到端与负载验证 |
| [evals](../../evals/) | 隔离的测试题、运行器与独立评分 |
| [tooling](../../tooling/) | 开发命令、构建打包、契约生成和边界检查 |
| [experiments](../../experiments/) | 独立的设计实验，生产构建不加载 |

### 修改一个能力

- **更换 UI**　保留 [客户端状态](../../packages/client-core/) 和 [消息契约](../../contracts/ipc/)。只有受信任的宿主可以直接访问服务。
- **更换引擎**　实现 [运行接口](../../core/ports/api/run_lifecycle.py)，由 [运行内核](../../core/kernel/lifecycle.py) 驱动每一步。检查旧代次、等待、取消、未知操作和检查点恢复，保留证据与当前输入的绑定。
- **更换实现语言**　先固定协议和行为测试。`npm run check:contracts` 核对生成类型与 JSON Schema。`npm run check:architecture` 检查依赖方向与已登记的事务访问。

[构建和调试](../guides/studio-development.zh-CN.md) · [验证步骤](../verification/README.zh-CN.md) · [本地产物](../guides/development-artifacts.zh-CN.md)
