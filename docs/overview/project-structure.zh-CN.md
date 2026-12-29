---
status: current
reviewed: 2026-12-29
---

# 仓库地图

[English](project-structure.md) · [使用手册](../README.zh-CN.md)

**从根目录运行所有开发命令。** 先按[构建指南](../guides/studio-development.zh-CN.md)准备依赖。首次检出运行 `npm run setup`，日常运行 `npm start`。只开发原生服务时可用 `npm run core:setup`。两套构建分别使用根目录的 [npm 锁文件](../../package-lock.json)与 [Cargo 锁文件](../../Cargo.lock)。

## 从一个问题找到实现

| 问题 | 第一站 | 接着查 |
| --- | --- | --- |
| 切换模式后工具为什么变了？ | [标准策略](../../harnesses/standard/native/src/lib.rs)和[极简策略](../../harnesses/minimal/native/src/lib.rs) | [工具定义与别名](../../core/tools/src/lib.rs) → [运行时投影测试](../../core/runtime/tests/projection.rs) |
| 为什么下一轮看不到旧读数？ | [历史来源](../../adapters/storage/native/src/inference/context.rs) | [视图取舍](../../core/context/native/src/project.rs) → [模型输入](../../core/runtime/src/input.rs) |
| 为什么已执行却没有结案？ | [收尾检查](../../apps/server/src/runtime/journal.rs) | [验收判定](../../core/verification/native/src/decision.rs) → [独立补测](../../tests/compatibility/runtime/goal-supplement.test.mjs) |
| 为什么收到工单但还没开始？ | [派工条件](../../adapters/storage/native/src/hyper/dispatch.rs) | [领取条件](../../adapters/storage/native/src/execution/queue.rs) → [工作线程](../../apps/server/src/workers.rs) |
| 修改了服务字段，客户端为何仍读不到？ | [接口契约](../../contracts/api/) | [生成流程](../reference/api/openapi/README.zh-CN.md) → [SDK](../../packages/client-sdk/) → [界面状态](../../packages/client-core/) |

## 代码如何协作

下图表示主要调用路径。离线维护工具单独运行，修改资料前须先按[恢复指南](../guides/recovery.zh-CN.md)停服核对。

~~~mermaid
flowchart TD
  S[Studio 页面] --> B[客户端与桌面桥]
  B -->|受限 IPC| D[Electron 宿主]
  D -->|HTTP 与事件| R[服务装配]
  C[本机 CLI] --> R
  R --> T[运行时与调度]
  T --> P[模式与策略]
  R --> A[模型与工具]
  R --> J[存储适配器]
  O[离线维护] --> J
~~~

### 应用入口

| 目录 | 职责 |
| --- | --- |
| [apps/studio](../../apps/studio/) | React 页面和本地视图状态 |
| [apps/desktop](../../apps/desktop/) | Electron 宿主、沙箱预加载、服务监督与隔离浏览器 |
| [apps/server](../../apps/server/) | 服务装配、HTTP、事件流与启动配置 |
| [apps/cli](../../apps/cli/) | 本机服务命令行客户端、离线模型适配器检查 |
| [apps/supervisor](../../apps/supervisor/) | Studio 服务所有权、就绪与退出 |

### 客户端与协议

| 目录 | 职责 |
| --- | --- |
| [packages/client-core](../../packages/client-core/) | 缓存、增量更新、分页与断线恢复 |
| [packages/client-sdk](../../packages/client-sdk/) | 服务协议、生成类型和请求校验 |
| [packages/desktop-bridge](../../packages/desktop-bridge/) | 从渲染进程访问受控宿主接口 |
| [packages/design-system](../../packages/design-system/) | 共享控件、图标、语言资源和主题变量 |
| [contracts](../../contracts/) | OpenAPI、事件、运行时、IPC、工具与验收数据格式 |

### 核心、策略与外部操作

| 目录 | 职责 |
| --- | --- |
| [core](../../core/) | 领域对象、调度与取消、权限、协调、上下文、记忆、复核和工作流规则 |
| [harnesses](../../harnesses/) | 标准与极简策略，只能在已授权范围内选择工具 |
| [adapters](../../adapters/) | Rust HTTP、存储、凭据、模型、浏览器、文件、进程、网络和 MCP 适配器 |
| [resources](../../resources/) | 角色、技能、提示词、工作流示例、服务商和原生资源 |

### 开发、验证与维护

| 目录 | 职责 |
| --- | --- |
| [tests](../../tests/) | 跨层契约、模块、集成、兼容性、端到端与负载验证 |
| [evals](../../evals/) | 隔离的测试题、运行器与独立评分 |
| [tooling](../../tooling/) | 开发命令、构建打包、契约生成和边界检查 |
| [tooling/migration/native](../../tooling/migration/native/) | 离线导出、导入、恢复和已核对数据目录的切换 |
| [experiments](../../experiments/) | 独立的设计实验，生产构建不加载 |

## 修改一个能力

- **更换 UI** 时保留客户端状态与 [IPC 契约](../../contracts/ipc/)。React 页面通过受限桥接请求宿主能力。[导入检查](../../tooling/development/check-client-imports.mjs)覆盖客户端四个共享包与 IPC 契约，跳过生成目录。
- **更换执行策略** 时先划分[执行游标](../../core/runtime/src/state.rs)、[宿主](../../apps/server/src/runtime/)和[内核](../../core/kernel/native/)的责任。测试旧代次、等待、取消、结果未知、恢复和证据归属。新增工具按[注册流程](../implementation/core-service/tool-contracts.zh-CN.md)操作。
- **更换存储或模型适配器** 时让外部依赖留在边界层。核心与执行策略不直接引入数据库、传输和平台驱动。适配器不能反向依赖应用。[Rust 依赖检查](../../tooling/development/check-rust-architecture.mjs)覆盖工作区声明、目标平台和构建依赖，无法检查工作区外部依赖的整个传递链。
- **更换实现语言** 时先固定协议与行为样本。`npm run check:contracts` 核对生成结果和服务清单。`npm run check:architecture` 检查共享包与 [Cargo 工作区](../../Cargo.toml)边界。`npm run ci:architecture` 还会执行开发入口等测试。用[兼容性回放](../../tests/compatibility/)在独立服务上验证实际行为。

[构建和调试](../guides/studio-development.zh-CN.md) · [验证步骤](../verification/README.zh-CN.md) · [本地产物](../guides/development-artifacts.zh-CN.md)
