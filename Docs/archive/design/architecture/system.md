---
status: expired
reviewed: 2026-10-13
---

# ZeekAgent 当前总体架构

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

ZeekAgent由本机Python核心服务与Tauri桌面客户端构成。CoreService负责业务执行、权限、持久化和恢复；Studio负责交互及原生网络传输。文档与公共机器契约统一位于根 `Docs/`，源码职责见[项目结构](../../../overview/project-structure.md)，框架版本见[技术栈](technical-stack.md)。

## 进程与接口关系

```mermaid
flowchart LR
  UI[React UI与状态投影] -->|Tauri IPC| Rust[Rust命令与传输]
  Rust -->|HTTP与SSE| API[FastAPI本机入口]
  Rust -->|内置模式管理| Launcher[Sidecar启动器]
  Launcher --> Core[CoreService进程]
  Core --> API
  API --> UseCases[任务准入、配置与审批用例]
  UseCases --> Runtime[LangGraph与LangChain执行]
  Runtime --> Models[模型与SDK适配]
  Runtime --> Tools[文件、命令、MCP与Web工具]
  UseCases --> Data[SQLite、文件产物和快照]
  Runtime --> Data
  Tools --> Workspace[实际注册工作区与隔离执行环境]
```

一个服务统一管理多个工作区和会话，可接受多个客户端；同一会话只有一个有效主执行协调者，跨会话共享全服务模型容量。客户端断开HTTP/SSE不会取消服务已接受工作。内置服务随Studio启动并由其生命周期管理；退出Studio会停止内置服务，后续恢复靠持久状态。外部连接模式不接管外部服务进程。

React通过IPC使用Rust，HTTP解析、SSE订阅和文件传输留在Rust。客户端不读写服务数据库或通过Python内部类执行业务。内置服务打包是部署组合，不改变公开API边界；当前同仓构建还会读取CoreService源码、锁文件与公共契约，不能声称两端构建完全互不依赖。

## 服务内部分层

| 层 | 责任 | 代表入口 |
|---|---|---|
| `api` | 路由、请求/响应校验、HTTP错误、Host/Origin与资源生命周期边界 | [app.py](../../../../CoreService/src/modules/service/bootstrap.py) |
| `domain` | 严格领域对象、状态、接口参数与错误类别 | [runs.py](../../../../CoreService/src/domain/runs.py) |
| `application` | 首轮接受、配置冻结、审批、任务关系、交接与事务协调 | [runs.py](../../../../CoreService/src/modules/agent/internal/application/runs.py) |
| `runtime` | 主图、工具循环、委派/子调度、验证与恢复 | [driver.py](../../../../CoreService/src/modules/agent/internal/runtime/driver.py) |
| `persistence` | 业务仓储、事件/回执、官方检查点协调与保留引用 | [database_schema.py](../../../../CoreService/src/modules/storage/internal/persistence/database_schema.py) |
| `integrations` / `security` | 模型/SDK/MCP/进程外部适配与实际权限判定 | [permissions.py](../../../../CoreService/src/modules/execution/internal/security/permissions.py) |

API资源版本用于并发修改，Run代次和开发任务执行许可用于拒绝迟到执行，二者不互相替代。副作用操作有稳定身份和实际结果回执；HTTP幂等或数据库事务不能使外部文件/进程效果自动原子化。

## 对话与工作流执行

用户输入经准入建立Turn/Run，解析模式、模型、权限和资源来源，并冻结本次运行需要的配置。上下文组装包含有效历史、项目指令、选中Skill、适用记忆、模型工具和必要协作结果；来源和用量通过实际输入记录与诊断展示。

外层对话为 `StateGraph`，内层模型/工具循环为 `create_agent`。一般实现经过上下文/意图及调度、实施、适用验证和回复汇总；独立 Plan 模式及专用规划节点已删除，只讨论方案的请求在普通会话中遵守用户指定的范围。具体分支和验证条件见[实际Agent执行流程](../../implementation/core-service/agent-execution.md)及[主图源码](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py)。

Build（内部 `deepbuild`）由主 Agent 连续实施，按需启动只读通用任务。UltraBuild 根据实际并行收益派发通用实现、分析或验证任务，动态处理结果；任务由同一服务队列托管，主图内部等待与用户暂停分别保存。模式规则、容量和安全交接见[当前模式设计](build-modes.md)。

声明式工作流使用Agent、条件分支、人工审批、MCP工具、子图五类节点；编译验证、配置/权限、暂停和恢复服从同一服务边界。Python/JS任意代码节点尚属后续规划，不通过Shell或Agent节点静默替代，见[工作流说明](../../history/core-service/features/workflow-conversion.md)。

## 工作区、隔离与协作

当前文件工具直接操作注册工作区，不自动创建旧会话私有Git工作副本或要求审核后才把文件应用回原目录。快照与差异查看仍存在；分叉继承冻结会话历史并共享当前工作区，不把历史文件树还原成新分支。

开发协作同时维护任务内历史文件归属与跨任务活动占用。一个子任务负责的文件在整个开发任务内保持负责人；切换到Build可让主Agent临时执行，切回UltraBuild基于当前文件恢复原负责人。不同任务、跨会话及外部编辑还需冲突/摘要检查，见[工作区与工具](../../implementation/core-service/workspace-and-tools.md)。

文件工具边界不等于任意程序沙箱。当前按后端提供受信任本机执行、Windows原生受控隔离和可选本机Docker容器；有限快照命令与只读验证分别约束输入及可写结果，不自动开放实时工作区或宿主回退。microVM尚未实现，需求在[路线图](../../roadmap/microvm-sandbox.md)保留。

## 持久状态、恢复和呈现

当前业务数据库为 `current-4`，使用SQLAlchemy异步仓储；LangGraph官方Saver/Store管理图状态与记忆。消息、必要冻结版本、事件、操作/进程回执、任务合约、文件归属、交接和检查点有各自身份与保留引用。大文件内容和产物通过文件存储引用，不把每个流式累计状态永久复制成多份全文。

恢复先核对实际回执、许可和检查点：确认完成的动作复用结果；未知效果阻止盲目重发。当前软件只支持当前格式，不维护Alembic历史升级链，但有效任务的恢复、分叉、回放和显式备份保护继续保留，见[上下文与存储](../../implementation/core-service/context-and-storage.md)。

客户端会话保留关键结论与折叠工具摘要；上下文和轨迹随当前Agent会话切换，显示所属Agent。轨迹包括用户输入、上下文组装输入、工具调用和Agent回复，不展示思考或无意义心跳；独立执行详情/任务面板与固定消息功能已经删除，见[面板与轨迹](../../../implementation/studio-client/panels-and-trace.md)。

## 当前规范与历史依据

- 对接接口看[HTTP/SSE](../../reference/api/api-reference.md)、[OpenAPI](../../../reference/api/openapi/README.md)和[原生IPC](../../../reference/studio-ipc.md)。
- 需求和后来替代看[原始蓝图](../requirements/pre-design.md)、[原Dxx台账](../decisions/original-decisions.md)、[当前决策](../decisions/current-decisions.md)。
- 原工作副本、迁移链、阶段图与设计期待确认语句保留在[最初架构](../../history/design/architecture-design.md)中，不作为当前功能承诺。

当前代码和明确标注的验收证据分别说明“已实现”与“已验证”。本页仅核对当前源码及契约，不新增真实Provider、跨平台隔离或发布安装验收结论。
