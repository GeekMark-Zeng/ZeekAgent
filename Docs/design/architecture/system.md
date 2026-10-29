---
status: current
reviewed: 2026-10-29
---

# 当前系统架构

ZeekAgent 将桌面 UI 与 Agent 核心服务分离。客户端可以管理自己拥有的本机服务进程，也可连接满足契约的独立本机服务；执行、权限、数据与恢复由 CoreService 决定。

```mermaid
flowchart LR
    UI[React renderer] --> IPC[Sandbox preload: named IPC]
    IPC --> Host[Electron TypeScript host]
    Host -->|HTTP / SSE| API[CoreService service / public APIs]
    API --> Agent[create_zeek_agent / LangGraph]
    Agent --> Tasks[Dynamic work agents / contracts]
    Agent --> Tools[Authorized tools / operation receipts]
    Tasks --> Tools
    Tools --> Isolated[Candidate and validation snapshots / isolated processes]
    Agent --> Quality[Verification / delivery authorization]
    API --> Store[SQLite / checkpoints / blobs]
    Tools --> Store
    Quality --> Store
```

## 边界

renderer 不持有 Node、服务凭据或任意文件系统能力。preload 只暴露具名接口，宿主验证调用来源和参数，代理 HTTP/SSE 并校验响应。Electron sandbox、contextIsolation 和导航限制是客户端边界，不替代服务工具的隔离。

CoreService 按 Agent 编排、上下文、记忆、受控执行、能力适配、状态存储和服务装配划分模块，共享类型及访问端口位于 contracts；现有持久化领域类型保留在 domain。职责、固定通信标准及已登记的存量事务适配见[模块说明](core-service-modules.md)。API 接收操作和输入后由后台运行执行；SSE 是可恢复的事实投影，不是唯一状态来源。重连通过快照和游标恢复。

`create_zeek_agent` 是会话和 workflow 共用的完整图。主 Agent 自主选择策略，动态子 Agent 必须通过任务合同和权限准入；无需预定义固定专业角色。候选修改、集中接收、真实快照验证及最终交付授权分别承担写入、验收和对用户结案的职责。

SQLite 业务状态、原生 LangGraph 检查点、操作日志和产物引用共同保证恢复。已确认操作复用回执，结果未知先对账；数据库恢复不能回滚项目文件或外部效果。删除会话、工作区记录及缓存的范围与项目文件严格分离。

当前机器接口见[API](../../reference/api/api-reference.md)，执行细节见[完整执行实现](../../implementation/core-service/single-execution.md)，客户端边界见[宿主实现](../../implementation/studio-client/electron-host.md)。
