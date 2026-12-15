---
status: historical
reviewed: 2026-12-16
---

# 2026-12-16 丢弃的增量设想

这 26 项已从[现行路线决策](../../roadmap/decisions.md)移除，保留编号、原始边界和来源供追溯。表中描述的是当时讨论的增量，不撤销已有能力，不占待办或延后名额。

## 上下文与长任务

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| C01 | 压缩前后对照 | 已有来源分组、可整理量、压缩事件和原文定位。补时间线及同一段内容的前后对照。 | [早期需求覆盖表 R18-13](../design/requirements/requirements-coverage.md) |
| C02 | 标记摘要遗漏 | 允许按单次压缩标记遗漏或不准确并定位原文，保留原摘要和来源。 | [早期需求覆盖表 R18-14](../design/requirements/requirements-coverage.md) |
| C03 | 摘要详细程度偏好 | 用户选择保留更多细节或仅保留要点。仍保护原始要求和关键回执。 | [早期需求覆盖表 R18-14](../design/requirements/requirements-coverage.md) |
| C04 | 按工具预测下一步输入增长 | 现有历史增长估计已生效。增加文件、检索、浏览器等工具各自的误差校准。 | [当前压缩策略 现有限制](../../implementation/core-service/context-compression.md) |
| C05 | 后台预生成摘要 | 仅在已有请求前台等待明显时异步准备，发布前核对来源与修订。 | [早期压缩设计 第 206 行](../design/architecture/context-compression-redesign.md) |
| C06 | 代码关系索引 | 按 AST 建立符号、导入与调用关系，增量更新变更文件。先从只读查询起步。 | [早期需求覆盖表 R18-08/09](../design/requirements/requirements-coverage.md) |
| C07 | 关系索引参与模型请求 | 按需加载 C06 查到的局部关系，区分源码事实和推断。 | [早期需求覆盖表 R18-10](../design/requirements/requirements-coverage.md) |
| C08 | 用模型自动补推隐式关系 | 后台分析反射、约定和动态依赖，持久记录推断关系。 | [早期需求覆盖表 R18-09](../design/requirements/requirements-coverage.md) |
| C09 | 原生增量检查点试验 | 当前已分块去重并校验恢复。只比较 DeltaChannel 的额外收益，不另建存储体系。 | [原决策 D32 · R18-12](../design/decisions/original-decisions.md) |
| C10 | 模型评分与模式推荐 | 现有能力资料仅描述技术能力。旧设想包括分级、推荐和自动换模式。 | [原双模式方案 4.2](../design/architecture/adaptive-harness-2026-12-14.md) |

## 执行与隔离

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| E01 | 工作流代码节点 | 在现有 Agent、分支等节点之外，支持 Python 和 JavaScript 代码、锁定依赖和可重建运行环境。 | [原决策 D29](../design/decisions/original-decisions.md) |
| E02 | 工作流节点独立选择 Goal | 已有共用执行图，单独决定是否允许在工作流定义里声明每个节点的复核策略。 | [验收原方案 第 311 行](../design/architecture/goal-verification-policy.md) |
| E04 | 交互式终端 PTY | 当前支持受管后台命令及停止。扩展为需要持续输入的进程与终端。 | [原决策 D31](../design/decisions/original-decisions.md) |
| E09 | 冲突自动合并 | 在版本冲突时尝试三方文本或语义合并并自动发布。 | [候选交付方案 冲突处置](../design/discussions/developer-candidate-publication.md) |
| E10 | 按服务商拥塞调节请求并发 | 已有全局名额和错误重试。按服务端限流反馈动态调整各路由并发和公平性。 | [早期执行实验 并发](../verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E11 | 按任务类型自动换模型 | 现有主用、辅助和备用绑定由配置指定。另由系统替任务选择其他模型。 | [早期执行实验 模型绑定](../verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E12 | 角色模板中心与自动岗位配置 | 已有任务合同、Agent 定义和模板引用。是否再为固定岗位维护独立角色系统。 | [协作备选 协作模板](../design/discussions/adaptive-coding-orchestration.md) |

## 扩展与客户端

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| P01 | 工作流模板目录 | 浏览官方、社区或私有模板，查看节点、来源、权限、案例及评价。 | [早期需求覆盖表 R18-02](../design/requirements/requirements-coverage.md) |
| P02 | 模板依赖检查与安装 | 安装前解析所需 MCP、技能与工作流依赖，逐项确认，允许回滚。 | [早期需求覆盖表 R18-03](../design/requirements/requirements-coverage.md) |
| P03 | 工作流发布与审核 | 提交本地调试过的版本、变更说明和权限声明，区分社区发布与官方审核。 | [早期需求覆盖表 R18-04](../design/requirements/requirements-coverage.md) |
| P11 | IDE 集成 | 将本地会话、代码定位和差异查看接入开发工具。 | [原蓝图 早期入口](../design/requirements/pre-design.md) |
| P13 | 本地模型常驻和权重管理 | 现有模型连接之外，在应用内管理权重、设备选择、加载与释放。 | [原能力记录 未交付](../history/core-service/capability-evolution.md) |
| P16 | 可视化状态依赖图 | 已有工作流画布、执行轨迹和来源明细。另展示状态、证据与上下文依赖的可追溯关系。 | [原能力记录 图形呈现](../history/core-service/capability-evolution.md) |

## 架构与依赖

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| A01 | 收拢剩余事务适配 | 共享事务已有明确边界。按业务链将存量直接表访问移入存储模块，调用者只用具名操作。 | [模块边界 存量适配](../../design/architecture/core-service-modules.md) |
| A02 | 大批删除的原子提交峰值 | 删除已支持前台快速返回和后台回收。先复测大目录的最终提交，再考虑拆批。 | [删除测量 历史峰值](../verification/studio-client/deletion-locks-2026-11-08.md) |
| A10 | 学习型任务耗时预测 | 现有依赖和可用名额之外，根据历史样本训练调度耗时预测。 | [协作备选 调度策略](../design/discussions/adaptive-coding-orchestration.md) |
