---
status: current
reviewed: 2026-12-16
---

# 路线决策

2026-12-16 按用户逐项选择核对了原清单的 67 个编号。5 项实施，36 项继续延后，26 项丢弃。当前无遗漏或待定项。每个编号只对应一项决定，完成验证与验证通过分别记录。

## 本轮实施

实模范围为 OpenAI `gpt-6-luna` 共 8 次，V01 四次、V03 四次。每次使用新会话和独立目录，原题只发一次，不追加提示、不手动重试。五项目和跨模型对照不在本轮范围。V04 使用封存副本独立检查，不发额外请求。

| 编号 | 事项 | 验收条件 | 来源 |
|---|---|---|---|
| A06 | Qwen 与 QwQ 独立依赖 | 已实施。[隔离与恢复验证](../archive/verification/shared/sdk-routes-2026-12-16.md)覆盖 15 份随包环境，只有两条锁改变。 | [升级风险记录 SDK 依赖](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A07 | Electron 打包链旧依赖 | 已实施。[本地打包验证](../archive/verification/shared/windows-packaging-2026-12-16.md)核对 ASAR、解包版和 NSIS 内容。预发布工具仅用于构建，签名和发行仍延后。 | [升级风险记录 打包依赖](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| V01 | 修复后重跑双模式真实任务 | 已执行。[四目标对照](../archive/verification/shared/harness-retest-2026-12-16.md)中七工作区两组自动结案，会议室两组尚未结案。后续修复以原始记录回放验证。 | [双模式实测 目标判断](../archive/verification/shared/harness-2026-12-15.md) |
| V03 | 普通与 Goal 修复题 P3、P4 | 已执行。[四份修复题](../archive/verification/core-service/tide-repair-2026-12-16.md)均修复 6 个种子故障，普通 2/2、Goal 1/2 通过外部门槛，自主正式交付 0/4。[P4 后续封存复验](../archive/verification/core-service/tide-touch-2026-12-16.md)触摸与恢复 8/8，覆盖原先缺证的 5 项，首次结果保持不变。 | [对比方案 修复题](../verification/goal-standard-quality-comparison.md) |
| V04 | 留出业务场景回归 | 已执行。[留出题结果](../archive/verification/core-service/held-out-2026-12-16.md)记录六次库存回归、二十次浏览器检查及两类存储风险。 | [留出题历史 后续验证](../archive/verification/core-service/stock-pair-2026-11-09.md) |

## 继续延后

以下事项保留原范围，暂不排期、开发或启动验证。提及其他项目的历史材料不会自动改动这些决定。

### 执行与隔离

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| E03 | 子 Agent 再委派一层 | 目前子任务模板禁止继续委派。旧方案允许主任务下再嵌套两层工作。 | [早期需求覆盖表 R18-11](../archive/design/requirements/requirements-coverage.md) |
| E05 | 本机 microVM 隔离 | 此前已明确要求后续支持并暂缓，未选择平台和项目，当前不启动原型。 | [原延期决定 MV01](../archive/roadmap/microvm-sandbox.md) |
| E06 | 外部服务与浏览器手动配对 | 已有 Studio 持有的 Chromium 宿主。新增独立服务与宿主的受控配对和撤销。 | [浏览器宿主 宿主边界](../implementation/core-service/browser-sdk.md) |
| E07 | 独立进程的精确依赖追踪 | 已支持有明确输入的验证与保守失效。进一步跟踪动态导入、环境和外部资源。 | [早期执行实验 依赖闭包](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E08 | 工作副本写时复制 | 为支持的文件系统增加独立副本快速创建机制，保留不可变输入与清理。 | [早期执行实验 全快照](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |

### HyperAgent 与外部协作

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| H01 | 只读接入 GitHub | 读取指定仓库的 Issue、PR 和 CI 状态，创建可追溯的本地输入。 | [原协调设计 17 · 只读](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H02 | 订阅 GitHub 后续反馈 | 把新评论、CI 变化与原工单关联，处理重复事件、乱序、取消和来源授权。 | [原协调设计 17 · 订阅](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H03 | 飞书或其他通讯入口 | 从指定租户、群组或私聊消息产生独立委托和答复。 | [原协调设计 17 · 通讯](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H04 | 向外部平台发布结果 | 经单次授权发布评论或 PR，持久记录发件和远端确认。 | [原协调设计 17 · 外发](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H05 | 主动发现与定时派工 | 按显式规则观察指定来源、提示候选或定时发起任务。 | [原协调设计 17 · 定时](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H06 | 跨设备协调远程 Agent | 将工单派发到另一个受信服务，增加远端身份、租约及断线恢复。 | [原协调设计 17 · 远程](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H07 | 系统常驻服务 | 已有独立服务启动命令。增加桌面退出后的托管、状态、开机启动及停止协议。 | [原协调设计 17 · 常驻](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H08 | 端到端加密同步 | 选择性同步会话、记忆和配置。离线增量、冲突副本、删除传播和恢复密钥需一起设计。 | [早期需求覆盖表 R18-15/16/17](../archive/design/requirements/requirements-coverage.md) |

### 扩展与客户端

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| P04 | Plugin 市场与更新发现 | 在本地组合包基础上增加可信目录、语义化版本、更新提醒和跳过版本。 | [早期需求覆盖表 R18-05](../archive/design/requirements/requirements-coverage.md) |
| P05 | Plugin 更新与回滚 | 保留上一版，支持预检、受控升级、卸载和回滚。新增权限重新确认。 | [早期需求覆盖表 R18-06](../archive/design/requirements/requirements-coverage.md) |
| P06 | Plugin 传递依赖与锁文件 | 跨包求解版本、解释冲突，锁定精确依赖和来源。 | [早期需求覆盖表 R18-07](../archive/design/requirements/requirements-coverage.md) |
| P07 | 自定义斜杠命令 | 现有内置命令和补全之外，让用户注册有参数校验的命令。 | [早期需求覆盖表 R13-03](../archive/design/requirements/requirements-coverage.md) |
| P08 | Python 扩展执行宿主 | 目前只发现入口元数据和登记声明。实际加载工具、命令和工作流节点需独立生命周期。 | [早期需求覆盖表 R14-01](../archive/design/requirements/requirements-coverage.md) |
| P09 | 客户端扩展面板 | 开放受控的视图、面板插槽和版本化事件订阅。 | [早期需求覆盖表 R14-02](../archive/design/requirements/requirements-coverage.md) |
| P10 | 音视频与文档附件解析 | 在现有文本、图片能力上增加通用文档、音频、视频的受控解析。 | [早期需求覆盖表 R04-02 · D23](../archive/design/requirements/requirements-coverage.md) |
| P12 | 独立网页或命令行交互端 | 旧蓝图列出多种客户端。已有桌面和服务命令，额外交互前端需另做权限及认证设计。 | [原蓝图 多客户端](../archive/design/requirements/pre-design.md) |
| P14 | Provider SDK 自动升级 | 已有检查、手动升级和不可变绑定。是否增加后台检查和自动采用新版本。 | [模型管理 SDK 管理](../guides/providers-and-models.md) |
| P15 | 独立 PyPI 包与分平台 wheel | 为脱离桌面安装的核心库处理原生工具、平台选择与许可。 | [原蓝图 发行](../archive/design/requirements/pre-design.md) |

### 架构与依赖

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| A03 | 桌面传输独立进程 | 将大型 JSON 和 SSE 批处理从 Electron 主进程移到 utilityProcess。 | [桌面宿主 传输](../implementation/studio-client/electron-host.md) |
| A04 | React Flow 13 迁移评估 | 客户端锁定 12.11.6。独立核对工作流画布拖放、连线、撤销与持久化。 | [升级风险记录 末节](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A05 | SQLAlchemy 2.1 迁移评估 | 服务端锁定 2.0.52。单独复核连接池、事务取消、旧库恢复与并发。 | [升级风险记录 末节](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A08 | 另建工作副本后端 | 在现有受控工作副本外增加 Git worktree 等策略，用于候选发布。 | [协作备选 文件后端](../archive/design/discussions/adaptive-coding-orchestration.md) |
| A09 | 可交互的候选变更预览 | 在尚未接收的候选副本中预览应用，区分预览、接收、发布。 | [协作备选 候选预览](../archive/design/discussions/adaptive-coding-orchestration.md) |

### 验证与发布

| 编号 | 事项 | 范围 | 来源 |
|---|---|---|---|
| V02 | 跨模型兼容与盲测 | 冻结相同原文、工作区起点和外部检查，覆盖不同能力的模型、长上下文整理和边界缺陷。 | [原双模式方案 16.4 D](../archive/design/architecture/adaptive-harness-2026-12-14.md) |
| V05 | 24 小时稳定性回放 | 原先明确延期。旧构建曾跑过，近期架构和依赖变更后仅有短样本。需同负载末段原生堆及句柄采样。 | [架构测量 持续运行](../archive/verification/shared/2026-12-12-core-architecture.md) |
| V06 | Windows 正式发行与签名 | 已有本地解包和安装包路径。另审许可、证书、安装升级、卸载回退与正式发布条件。 | [桌面发行 发行](../guides/studio-development.md) |
| V07 | macOS 和 Linux 独立分发 | 验证原生资源、启动、权限撤销、钥匙环、Git 链接、文件归属、中断恢复与签名。 | [原发布矩阵 UA01/02/09/10](../archive/verification/core-service/user-acceptance.md) |
| V08 | 容器和独立浏览器环境矩阵 | 在具备环境的主机测试真实 Docker 隔离、网络权限、取消回收及适用的 WebKit 场景。 | [原发布矩阵 UA03](../archive/verification/core-service/user-acceptance.md) |
| V09 | 外部模型、云身份与本地平台 | 逐项验证服务商认证、云端凭据轮换、Apple 本机框架和包装服务的真实运行。 | [原发布矩阵 UA04/05/11/12](../archive/verification/core-service/user-acceptance.md) |
| V10 | 搜索、MCP 与对外分享 | 用专用测试账号检查搜索、抓取、MCP 多传输与 OAuth，另行核对 Gist 预览和未知结果恢复。 | [原发布矩阵 UA06/07/08](../archive/verification/core-service/user-acceptance.md) |
| V11 | 用户独立编码验收和发布签收 | 保留用户自行核对的代码质量、真实使用体验、目标平台和发布决定。 | [原发布矩阵 UA13/14](../archive/verification/core-service/user-acceptance.md) |

## 已丢弃

C01–C10、E01、E02、E04、E09–E12、P01–P03、P11、P13、P16、A01、A02、A10 共 26 项。详见[已丢弃事项和原始出处](../archive/roadmap/discarded-2026-12-16.md)。仅移除新增设想，保留现有产品行为和权限、隔离、恢复及验收保障。

## 已核对且无需重复立项的部分

| 旧规划或现象 | 当前实现 | 保留的边界 |
|---|---|---|
| 极简模式仍在未来清单 | [标准与极简](../design/architecture/adaptive-harness.md)共享执行图，已支持新任务选择、设置继承与冻结 | 不增加第三档，不绕过工具、权限和验收 |
| 检查点每次保存完整副本 | [分块存储](../implementation/core-service/checkpoint-storage.md)已支持内容复用、完整性和回读 | 保留当前存储方式，不引入 C09 |
| 手工压缩和可视化全未做 | 已有[手动、自动整理与来源统计](../implementation/core-service/context-compression.md)，客户端支持[用量与历史查看](../implementation/studio-client/panels-and-trace.md) | 不把每次压缩前后完整追溯当成已交付 |
| 每轮固定角色流水线、旧的模式切换流程 | [当前执行图](../design/architecture/agent-execution.md)按职责与收益协作，支持[模块局部和集成检查](../implementation/core-service/single-execution.md#模块验证回执和恢复) | 不恢复已替换的多条执行链 |
| 代码节点与受管命令、扩展声明混淆 | [工具](../implementation/core-service/tool-contracts.md)、[声明登记](../../CoreService/src/extensions.py)、[工作流节点](../implementation/core-service/create-zeek-agent.md)各自有独立合同 | 保留工作流画布，不把[子模板](../../CoreService/src/domain/agents.py)和[进程能力](../../CoreService/src/domain/models.py)预留字段当成支持 |
| 协调功能仍是原型 | [会话、指令、工单与交接](../design/architecture/hyperagent.md)已经接入本地服务。可复用结果汇报，明确验收义务单独核对 | H01–H07 只涉及新增的入口与执行环境 |
| 真实验证与离线回放混用 | [并发验收方法](../verification/concurrency.md)区分负载压力、稳定性与交付质量。P1、P2、P2R 和双模式六个历史样本各保留原结论 | 旧样本只代表对应版本 |
| 旧资源策略和旧客户端路线 | 只保留运行所需的模型物理能力、真实用量记录及执行安全边界。桌面由 Electron 宿主管理 | 明确撤销的策略及被替换的技术路线均不再作为候选 |

## 来源与变更

- 核对[早期需求覆盖表](../archive/design/requirements/requirements-coverage.md)第 18 节全部 17 条、正文中的后移事项、[原始决策](../archive/design/decisions/original-decisions.md)、各版设计的未来路线、实施差距、验证记录及现行代码入口。相同诉求合并，已演进的方案只列剩余差距。常规错误提示、运行时的待审批状态和一次性测试故障不算产品需求。
- **原需求映射**　R18-01 已有[双模式](../design/architecture/adaptive-harness.md)。R18-02–07 对应 P01–P06，R18-08–10 对应 C06–C08，R18-11 对应 E03，R18-12 对应 C09，R18-13–14 对应 C01–C03，R18-15–17 合并为 H08。

编号长期保留。重新安排延后或已丢弃事项需要新的明确决定。阶段验证按日期、构建、样本和适用范围单独记录，历史材料中的路线建议不改变本页决定。
