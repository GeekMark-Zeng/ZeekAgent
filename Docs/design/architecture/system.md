---
status: current
reviewed: 2026-12-15
---

# 当前系统架构

ZeekAgent 将桌面 UI 与 Agent 核心服务分离。客户端可以管理自己拥有的本机服务进程，也可连接满足契约的独立本机服务；执行、权限、数据与恢复由 CoreService 决定。

```mermaid
flowchart LR
    UI[React renderer] --> IPC[Sandbox preload: named IPC]
    IPC --> Host[Electron TypeScript host]
    Host -->|HTTP / SSE| API[CoreService service / public APIs]
    API --> Runtime[CoreRuntime / RuntimeServices]
    Runtime --> Coordinator[HyperAgent / workspace dispatch]
    Runtime --> Scheduler[RunDispatcher]
    Coordinator -->|Managed work| Scheduler
    Runtime --> Jobs[JobDispatcher]
    Scheduler --> Agent[create_zeek_agent / LangGraph]
    Agent --> Tasks[Dynamic work agents / contracts]
    Agent --> Tools[Authorized tools / operation receipts]
    Tasks --> Tools
    Tools --> Isolated[Candidate and validation snapshots / isolated processes]
    Tools --> BrowserPort[Authorized browser execution port]
    BrowserPort -->|Paired fixed scenario and reports| Host
    Host --> BrowserPage[Separate Chromium Session / sandboxed page]
    Agent --> Quality[Verification / delivery authorization]
    Runtime --> Store[SQLite / checkpoints / blobs]
    Jobs --> Store
    Store -->|Scoped event replay| API
    Tools --> Store
    Quality --> Store
```

## 一次执行由谁负责

[HyperAgent](hyperagent.md)维护会话和目标并分派工单。[工作区主 Agent](agent-execution.md)获得经服务确认的任务合同。直接提交与协调派发共用[同一套执行辅助和上下文机制](adaptive-harness.md)，进入模型请求前按本次可用能力组装。模型只能提出动作，最终权限、来源版本、文件归属和未知效果由服务核验。

同一个服务进程内，HTTP 路由与后台执行共享一套工作区授权、事务和恢复记录。执行器可以脱离 HTTP 独立启动验证。这样工具准入、状态变更与回执仍可使用本机事务完成，模型、浏览器与工作区进程继续各自隔离。测量范围与限制见[并发回放](../../verification/concurrency.md)和[工具合同](../../implementation/core-service/tool-contracts.md)。

| 情况 | 负责的组件 | 决策依据 |
| --- | --- | --- |
| 普通会话与跨工作区任务同时到达 | `RunDispatcher` | 共享运行名额、已预留工单、工作区归属与原运行代次 |
| 中断后恢复执行 | `GraphIteration`、继续请求队列 | 当前调用、派发身份和已确认的检查点。会话与 Workflow 各自检查配置 |
| 工具执行与模型用量结算 | `InvocationTools`、`AgentPolicy`、`ExecutionJournal` | 本次可用工具、实时权限与冻结上限、已封存的尝试和回执 |
| 运行或后台作业意外退出 | `RunDispatcher`、`JobDispatcher` | 只处理原持有者留下的记录。已替换的执行器不能写回，效果未知时保留核对要求 |
| 历史记录翻页 | `Paginator` | 在同一读事务中确认会话可见性、签名、筛选和有效期，重用首次读取的结果 |
| 用户收到审批或阶段成果 | 通知日志、`EventRefresh`、`CoreApi` | 以实际读取的可见记录为准，同一数据库代次内按事件位置合并重复刷新 |
| 客户端重连 | `EventLog` | 按签名游标读取已提交的事件，超出保留窗口则重新取得快照 |

状态变更经过三步。服务先核验调用和执行权限，后台作业或智能体再提交结果，最后由对应订阅读取已提交的数据。提交前失败要回滚。收到取消时如果提交已经开始，必须等提交或回滚完成。通知列表的事件位置只用于判断某次读取涵盖哪些变更，不能代替审批、已读、重新连接或继续执行所需的凭据。

## 边界

默认容量为 5 个活动主任务、全服务 10 个模型请求、每个任务 5 个子智能体执行槽。运行排队与模型等待分开管理；桌面普通请求、控制请求和事件流分别限流并复用连接。SQLite 业务连接有界复用，原生检查点与写锁规则不变。具体调用位置、数值和复测门槛见[并发容量与验收](../../verification/concurrency.md)。

renderer 不持有 Node、服务凭据或任意文件系统能力。preload 只暴露具名接口，宿主验证调用来源和参数，代理 HTTP/SSE 并校验响应。Electron sandbox、contextIsolation 和导航限制是客户端边界，不替代服务工具的隔离。

CoreService 的八个功能模块分别负责 HyperAgent 协调、Agent 编排、上下文、记忆、受控执行、能力适配、状态存储和服务装配。共享类型及访问端口位于 `contracts`，持久化领域类型位于 `domain`。职责、固定通信标准及存量事务适配见[模块说明](core-service-modules.md)。

[CoreRuntime](../../../CoreService/src/modules/service/api/runtime.py) 管理一次启动到退出所需的恢复、调度、依赖和清理。普通会话与 HyperAgent 派发的工作区任务通过同一运行调度器领取。工具执行读取当前权限并受原来的权限上限约束。后台作业单独领取与结算。提交后按订阅范围唤醒 SSE，断线时由持久日志、快照与签名游标恢复。

这些模块均位于 `CoreService/src/modules/`，通过公开 Python 接口、窄端口和装配层注入的回调在同一服务内协作。后台调度读取持久状态并受租约约束，父子 Agent 使用持久任务事件和邮箱；只有客户端接入、SDK／隔离进程及外部服务跨越各自的传输边界。模块划分没有引入微服务、模块间 HTTP 或一模块一数据库。完整源码地图、顶层依赖表和接收／执行／恢复调用链见[服务端架构与通信](core-service-modules.md)。

`create_zeek_agent` 是会话和 workflow 共用的完整图。主 Agent 自主选择策略，动态子 Agent 必须通过任务合同和权限准入；无需预定义固定专业角色。候选修改、集中接收、真实快照验证及最终交付授权分别承担写入、验收和对用户结案的职责。

SQLite 业务状态、原生 LangGraph 检查点、操作日志和产物引用共同保证恢复。已确认操作复用回执，结果未知先对账；数据库恢复不能回滚项目文件或外部效果。删除会话、工作区记录及缓存的范围与项目文件严格分离。

当前机器接口见[API](../../reference/api/api-reference.md)，执行细节见[完整执行实现](../../implementation/core-service/single-execution.md)，客户端边界见[宿主实现](../../implementation/studio-client/electron-host.md)。

默认浏览器执行通过 `capabilities.browser` 的私有宿主端口委派给 Electron；只有页面执行与展示位于客户端，授权、固定输入、操作／Process 账本、质量和恢复仍由服务裁决。服务装配注入可选宿主，外部服务不具备配对能力时明确返回不可用，显式 WebKit 保留原隔离后端。此默认安全配置保留真实 renderer sandbox，但不等于旧整树 AppContainer；实际字段和通信见[浏览器实现](../../implementation/core-service/browser-sdk.md)。
