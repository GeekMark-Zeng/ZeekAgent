---
status: current
reviewed: 2026-12-27
---

# CoreService 的 Rust 架构

[English](core-service-rust.md) · [使用手册](../README.zh-CN.md)

以“修改这个文件并检查结果”为例，Studio 确定会话，服务端固定任务与授权，执行游标决定下一步，宿主执行操作并记录结果。每一层都可以独立测试。

~~~mermaid
flowchart TB
  R[Studio 界面] <-->|类型化 IPC| H[Electron 宿主]
  CLI[本机命令行] --> A
  H <-->|HTTP 与 SSE| A[原生 API]
  A --> S[应用服务与任务队列]
  S <--> J[(SQLite 记录与文件引用)]
  S --> T[任务宿主]
  T <--> C[执行游标]
  T --> P[执行策略与上下文]
  T --> M[模型适配器]
  T --> B[已授权工具与浏览器]
  T --> V[按策略启用验收]
  M --> E[执行回执]
  B --> E
  V --> E
  E --> J
  J -. 提交后的事件 .-> A
~~~

## 谁拥有进程

| 程序 | 责任 | 代码入口 |
| --- | --- | --- |
| Studio | 管理桌面窗口、类型化桥接、内置服务生命周期和浏览器视图 | [桌面宿主](../../apps/desktop/) |
| `zeekagent-supervisor` | 监督内置服务启动，在所属进程结束时协调退出 | [监督进程](../../apps/supervisor/) |
| `zeekagent-server` | 组装 HTTP 监听、存储、工作线程、运行宿主和浏览器配对 | [服务入口](../../apps/server/src/main.rs) |
| `zeekagent` | 查询本机服务，提供显式本地维护命令 | [命令行](../../apps/cli/) |
| `zeekagent-migrate` | 离线处理已停用的资料目录、迁移包、备份和经核对的切换 | [维护工具](../../tooling/migration/native/) |

内置服务监听本机回环地址，由系统分配端口。宿主将就绪回执与本次启动身份核对，私有输入通道传递浏览器配对材料。退出或丢失所属进程后，服务停止接收新任务。独立开发服务有单独的[生命周期和资料目录选择规则](../guides/core-service.zh-CN.md)。一个资料目录同一时刻只有一个写入方。Studio 启动时不会自动迁移数据库。

[API 监听器](../../adapters/api/native/src/listener.rs)和 [HTTP 快照预览](../../apps/desktop/browser/snapshot-site.ts)共享按 [Fetch 规范](https://fetch.spec.whatwg.org/#port-blocking)维护的[端口清单](../../contracts/api/fetch-blocked-ports.json)。最多检查 8 个动态候选，只有选定的监听器接收请求。其余套接字会关闭。手动指定的服务端口保持原值，选择端口不会重试业务操作。

### Studio 如何判断服务能执行什么

[健康检查与能力接口](../../adapters/api/native/src/capabilities.rs)描述当前服务实例。已挂载执行器的服务报告 `agent`、`branch`、`approval`、`mcp_tool`、`subgraph` 五类工作流节点和 `trusted_local` 后端。在 Windows 上启用容器后，还要检查本地 Linux 容器引擎和按摘要固定的命令镜像，确认可用才会报告 `isolated` 容器后端。检查不会拉取镜像或启动容器。仅提供接口的服务和只读核对服务都不声明执行后端。交互式伪终端仍不可用。

探测在数据库事务外进行，时限为 750 毫秒。相同配置在 5 秒内可以复用引擎探测结果，命中可用缓存时仍会核对磁盘上的配置摘要。如果已启用的沙箱不可用，`getHealth` 返回 `degraded` 和 `sandbox_unavailable`。此时仍可连接服务，需要隔离的任务不会自动改用本地执行。

能力清单只用于发现。每次启动操作都要重新核对工作区、有效权限、待处理决定和当时的执行策略。

## 一条消息怎样执行

1. [渲染进程](../../apps/studio/)先显示待发送的消息。预加载脚本只提供[桥接契约](../../contracts/ipc/)声明的能力，受信任宿主校验操作并发送请求。重发同一写入时沿用幂等键，改变请求含义时必须用新键。
2. [API 适配器](../../adapters/api/native/src/)检查路由、请求大小、回环地址与浏览器来源。依赖现有状态的操作还要提供资源版本或执行代次。服务记录对话轮次、运行与调度项。排队成功只代表已受理。
3. [调度器](../../core/scheduler/)跟踪可用容量与唤醒信号。[工作线程](../../apps/server/src/workers.rs)通过租约领取就绪任务。模型调用、文件快照、子进程执行在数据库写事务外完成。提交结果时宿主再次核对所有权。
4. [执行游标](../../core/runtime/src/state.rs)在 `Model`、`Tools`、`AwaitAnswer`、`Review` 和 `Complete` 之间切换。[运行宿主](../../apps/server/src/runtime/)提供实际观察结果并完成输入输出。恢复游标时必须匹配原运行、执行代次和执行主体。
5. 服务记录操作结果、检查点和用户可见事件。客户端读取已提交的状态并持续订阅。重连时根据[事件位置](../reference/api/api-events.zh-CN.md)续读，游标失效时重新获取快照。

## 谁做决定

| 问题 | 负责模块 | 约束 |
| --- | --- | --- |
| 下一步做什么 | [运行时](../../core/runtime/)和[任务策略](../../harnesses/) | 策略限定模型可选的操作。 |
| 本次能看到什么 | [上下文](../../core/context/native/)与[存储投影](../../adapters/storage/native/src/context/) | 从已授权来源构建工作视图。精简视图不改变持久化历史。 |
| 操作能否执行 | [权限策略](../../core/security/native/)、[工具契约](../../core/tools/)与执行宿主 | 按当前状态检查作用域、输入版本、有效权限、审批和隔离。 |
| 哪些结果需要验收 | [验收模块](../../core/verification/native/)与[复核宿主](../../apps/server/src/review.rs) | 将原文要求与当前文件、获准读取的内容和实际执行结果绑定。 |
| 委派成果归谁 | [任务委派](../../core/delegation/native/)与[跨工作区协调](../../core/coordination/native/) | 同时保留原始指令、接收方、范围和成果版本。 |

### 任务模式

**极简模式**由一个工作区 Agent 决定如何调查、测试、修复和交付，也可以管理自己的工作上下文。最终答复应说明实际做了什么。宿主仍会核对待结算操作。新建极简任务的正式验收状态为 `not_required`。

**标准模式**支持受限委派，并按策略决定是否启动验收。**Goal** 使用标准模式，保留独立复核要求。复核员使用固定输入和单独的只读权限。补引用、补执行和修产品缺陷会进入不同的处理路径。详见[验收判定](verification.zh-CN.md)。

**HyperAgent** 单独保存会话和目标。每轮可以直接回复、澄清或派工。有效计划在执行前把原文要求分给工作区，每张工单对应工作区会话。汇报保留来源身份和成果版本，普通委派总结与正式验收分别记录。详见[多工作区协调](../guides/hyperagent.zh-CN.md)。

## 持久化与恢复

~~~mermaid
sequenceDiagram
  participant H as 宿主
  participant J as 操作记录
  participant X as 外部动作
  H->>J: 校验权限并登记意图
  J-->>H: 操作标识与当前执行方
  H->>X: 发起一次操作
  alt 已确认结果
    X-->>H: 返回实际结果
    H->>J: 再次核对归属并结算
    J-->>H: 返回已提交进度
  else 结果未确定
    H->>J: 保留待核对操作
    J-->>H: 等待核对
  end
~~~

[有界写队列](../../adapters/storage/native/src/writer.rs)分开计量排队、获取写锁和事务耗时，控制请求有独立队列。读取使用单独的连接，通过 SQLite WAL 查看一致的已提交状态。仅凭请求超时无法推断外部操作已经撤销。

[检查点](../../adapters/storage/native/src/execution/checkpoints.rs)绑定会话、运行、执行代次和配置。**继续**在核对当前边界后接续符合条件的原任务。**重放**要求原任务已结束、会话空闲，且[影响预览](../../adapters/storage/native/src/execution/replay/preview.rs)仍然有效。它使用当前文件开启一次新执行，已有审批和验收结果不授权新的动作。会话分叉另有自己的对话边界。详见[回看与恢复](../guides/review.zh-CN.md)。

### 历史资料

[历史格式读取器](../../adapters/storage/history-rs/)离线处理支持的旧库布局。应从停用副本导出，导入单独目录，核对审查摘要，再检查会话、检查点、设置和凭据可用性。切换绑定和回退路径都核实之前，保留原始资料及配套程序。详见[离线恢复命令](../guides/recovery.zh-CN.md)。

## 模型与工具边界

[模型类型](../../core/models/)描述角色、内容、工具调用、结束方式和用量。[服务商适配器](../../adapters/models/native/)选择协议、核对能力、绑定获准使用的路由和凭据版本。发现模型、保存配置和获准发起请求是三个不同状态。[模型设置](../guides/providers-and-models.zh-CN.md)说明了选择顺序。

写入前检查目标路径与文件版本。命令使用已批准的程序和固定输入。浏览器通过配对的[浏览器宿主](../../adapters/browser/native/)隔离存储。MCP 工具使用[专用传输层](../../adapters/mcp/native/)并遵守相同的操作边界。任何工具的输出都不能给下一次调用追加授权。

## 修改其中一层

- 替换界面时，保留类型化桥接、事件位置和操作语义，用实际宿主验证客户端。
- 修改执行策略时，保持序列化兼容，覆盖模型、工具、提交与恢复之间的中断，核实已完成的操作不会重复执行。
- 新增服务商时，先用回环端点检查编码、流式响应、工具结果、取消和拒绝路径，再做实模验证。
- 改变存储布局时，走[离线流程](../guides/recovery.zh-CN.md)，分别验证正向迁移与回退。

[仓库地图](../overview/project-structure.zh-CN.md) · [接口与行为核对](../verification/rust-port.zh-CN.md) · [发布检查表](../roadmap/core-service-rust-migration.zh-CN.md)
