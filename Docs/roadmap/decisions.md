---
status: current
reviewed: 2026-12-15
---

# 待决清单

这是候选事项的盘点。共 67 项，按可独立决定的范围拆分，编号长期保留。建议栏只是评估，全部等待用户决定。原定延期的 microVM 和全天回放保持延期。未做选择的事项不进入排期，不启动额外模型调用、后台作业、外部写入或发行。

可直接按编号回复，例如“实现 C01、C04，丢弃 E09，继续延后 V05，其他保留待定”。“丢弃”只移除描述中的增量设想，现有能力和验收保障继续保留。需要专门环境或单独授权的事项即使选择实现，也要按实际范围安排。验证项目中的决定对应是否安排该批验证，不能用取消测试来宣称相关能力通过。

## 范围与核对方法

- 核对[早期需求覆盖表](../archive/design/requirements/requirements-coverage.md)第 18 节全部 17 条、正文中的后移事项、[原始决策](../archive/design/decisions/original-decisions.md)、各版设计的未来路线、实施差距、验证记录及现行代码入口。相同诉求合并，已演进的方案只列剩余差距。常规错误提示、运行时的待审批状态和一次性测试故障不算产品需求。
- **原来明确延期**的项目包括 E01、E04、E05、V05。C01–C03、C06–C09、E03、H08、P01–P06 来自原 V2 规划。H01–H07 来自协调设计第 17 节。其他条目还包含历史讨论中的备选和只在测得瓶颈后才考虑的优化，未把讨论视为原先承诺。
- **优先考虑**　C01 用于复盘遗漏，C04 衡量窗口预测误差，A01 减少跨层事务依赖，V01 确认实际派工与交付效果。V01 可先只选会议室，再决定剩余场景。该顺序不要求同时开展四项。
- **原需求映射**　R18-01 已有[双模式](../design/architecture/adaptive-harness.md)。R18-02–07 对应 P01–P06，R18-08–10 对应 C06–C08，R18-11 对应 E03，R18-12 对应 C09，R18-13–14 对应 C01–C03，R18-15–17 合并为 H08。

## 上下文与长任务

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| C01 | 压缩前后对照 | 已有来源分组、可整理量、压缩事件和原文定位。补时间线及同一段内容的前后对照。 | **实现**　便于定位究竟在哪一步遗漏约束，不需要新的模型调用。 | [早期需求覆盖表 R18-13](../archive/design/requirements/requirements-coverage.md) |
| C02 | 标记摘要遗漏 | 允许按单次压缩标记遗漏或不准确并定位原文，保留原摘要和来源。 | **实现**　比只记录赞踩更能复现具体错误。 | [早期需求覆盖表 R18-14](../archive/design/requirements/requirements-coverage.md) |
| C03 | 摘要详细程度偏好 | 用户选择保留更多细节或仅保留要点。仍保护原始要求和关键回执。 | **延后**　先从 C02 汇总真实缺失类型，再决定是否值得增加选项。 | [早期需求覆盖表 R18-14](../archive/design/requirements/requirements-coverage.md) |
| C04 | 按工具预测下一步输入增长 | 现有历史增长估计已生效。增加文件、检索、浏览器等工具各自的误差校准。 | **实现**　先离线比对误差和误触发率，再决定是否影响整理时机。 | [当前压缩策略 现有限制](../implementation/core-service/context-compression.md) |
| C05 | 后台预生成摘要 | 仅在已有请求前台等待明显时异步准备，发布前核对来源与修订。 | **延后**　有额外模型调用、取消和失效竞争。先量化等待。 | [早期压缩设计 第 206 行](../archive/design/architecture/context-compression-redesign.md) |
| C06 | 代码关系索引 | 按 AST 建立符号、导入与调用关系，增量更新变更文件。先从只读查询起步。 | **实现**　能帮跨文件修改确认影响范围，也能按样例核对准确率。 | [早期需求覆盖表 R18-08/09](../archive/design/requirements/requirements-coverage.md) |
| C07 | 关系索引参与模型请求 | 按需加载 C06 查到的局部关系，区分源码事实和推断。 | **延后**　先验证索引命中和权限过滤，再评估是否自动注入。 | [早期需求覆盖表 R18-10](../archive/design/requirements/requirements-coverage.md) |
| C08 | 用模型自动补推隐式关系 | 后台分析反射、约定和动态依赖，持久记录推断关系。 | **丢弃**　持续调用成本高，推断过时会误导依赖检查。保留显式查问。 | [早期需求覆盖表 R18-09](../archive/design/requirements/requirements-coverage.md) |
| C09 | 原生增量检查点试验 | 当前已分块去重并校验恢复。只比较 DeltaChannel 的额外收益，不另建存储体系。 | **延后**　先看真实剩余重复量，再验证断链、压实和旧库恢复。 | [原决策 D32 · R18-12](../archive/design/decisions/original-decisions.md) |
| C10 | 模型评分与模式推荐 | 现有能力资料仅描述技术能力。旧设想包括分级、推荐和自动换模式。 | **丢弃**　保留用户选择与真实对照数据，避免少量样本替用户决策。 | [原双模式方案 4.2](../archive/design/architecture/adaptive-harness-2026-12-14.md) |

## 执行与隔离

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| E01 | 工作流代码节点 | 在现有 Agent、分支等节点之外，支持 Python 和 JavaScript 代码、锁定依赖和可重建运行环境。 | **延后**　先明确节点副作用、安装来源与沙箱边界。 | [原决策 D29](../archive/design/decisions/original-decisions.md) |
| E02 | 工作流节点独立选择 Goal | 已有共用执行图，单独决定是否允许在工作流定义里声明每个节点的复核策略。 | **延后**　先解决父子策略冲突和恢复时沿用哪一版的问题。 | [验收原方案 第 311 行](../archive/design/architecture/goal-verification-policy.md) |
| E03 | 子 Agent 再委派一层 | 目前子任务模板禁止继续委派。旧方案允许主任务下再嵌套两层工作。 | **延后**　涉及父级撤权、死锁、任务归属与失败传播。 | [早期需求覆盖表 R18-11](../archive/design/requirements/requirements-coverage.md) |
| E04 | 交互式终端 PTY | 当前支持受管后台命令及停止。扩展为需要持续输入的进程与终端。 | **延后**　需要输入所有权、秘密不回显、断线重连和进程回收。 | [原决策 D31](../archive/design/decisions/original-decisions.md) |
| E05 | 本机 microVM 隔离 | 此前已明确要求后续支持并暂缓，未选择平台和项目，当前不启动原型。 | **延后**　沿用上次决定，单独评估启动开销、文件交换和可运维性。 | [原延期决定 MV01](../archive/roadmap/microvm-sandbox.md) |
| E06 | 外部服务与浏览器手动配对 | 已有 Studio 持有的 Chromium 宿主。新增独立服务与宿主的受控配对和撤销。 | **延后**　涉及身份、网络和页面归属，不能直接信任外部控制端。 | [浏览器宿主 宿主边界](../implementation/core-service/browser-sdk.md) |
| E07 | 独立进程的精确依赖追踪 | 已支持有明确输入的验证与保守失效。进一步跟踪动态导入、环境和外部资源。 | **延后**　无法证明读集完整时仍须使旧证据失效。 | [早期执行实验 依赖闭包](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E08 | 工作副本写时复制 | 为支持的文件系统增加独立副本快速创建机制，保留不可变输入与清理。 | **延后**　先证明物化耗时占比，再核对跨卷、链接及写入隔离。 | [早期执行实验 全快照](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E09 | 冲突自动合并 | 在版本冲突时尝试三方文本或语义合并并自动发布。 | **丢弃**　自动接受容易覆盖用户修改。让原负责人用新基线解决冲突。 | [候选交付方案 冲突处置](../archive/design/discussions/developer-candidate-publication.md) |
| E10 | 按服务商拥塞调节请求并发 | 已有全局名额和错误重试。按服务端限流反馈动态调整各路由并发和公平性。 | **延后**　先积累不同提供方的排队与真实限流数据。 | [早期执行实验 并发](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E11 | 按任务类型自动换模型 | 现有主用、辅助和备用绑定由配置指定。另由系统替任务选择其他模型。 | **丢弃**　路由涉及数据授权和结果可复现性，保留用户明确配置。 | [早期执行实验 模型绑定](../archive/verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| E12 | 角色模板中心与自动岗位配置 | 已有任务合同、Agent 定义和模板引用。是否再为固定岗位维护独立角色系统。 | **丢弃**　重复现有定义机制，也会重新引入固定流程。 | [协作备选 协作模板](../archive/design/discussions/adaptive-coding-orchestration.md) |

## HyperAgent 与外部协作

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| H01 | 只读接入 GitHub | 读取指定仓库的 Issue、PR 和 CI 状态，创建可追溯的本地输入。 | **实现**　适合先试单向、手动选择的真实研发任务，不需要公开发布。 | [原协调设计 17 · 只读](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H02 | 订阅 GitHub 后续反馈 | 把新评论、CI 变化与原工单关联，处理重复事件、乱序、取消和来源授权。 | **延后**　先验证 H01 的身份、归属和去重。 | [原协调设计 17 · 订阅](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H03 | 飞书或其他通讯入口 | 从指定租户、群组或私聊消息产生独立委托和答复。 | **延后**　先明确来源身份、跨会话隔离、可见范围和撤销。 | [原协调设计 17 · 通讯](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H04 | 向外部平台发布结果 | 经单次授权发布评论或 PR，持久记录发件和远端确认。 | **延后**　对外写入要有独立确认和未知结果核对，不能复用读取授权。 | [原协调设计 17 · 外发](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H05 | 主动发现与定时派工 | 按显式规则观察指定来源、提示候选或定时发起任务。 | **延后**　与现有工单主动汇报不同，需先明确触发、去重、暂停和退出。 | [原协调设计 17 · 定时](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H06 | 跨设备协调远程 Agent | 将工单派发到另一个受信服务，增加远端身份、租约及断线恢复。 | **延后**　本地隔离和租约不能直接扩展到多机。 | [原协调设计 17 · 远程](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H07 | 系统常驻服务 | 已有独立服务启动命令。增加桌面退出后的托管、状态、开机启动及停止协议。 | **延后**　先确定退出后哪些任务允许继续、如何提示和撤销。 | [原协调设计 17 · 常驻](../archive/design/architecture/hyperagent-2026-12-15.md) |
| H08 | 端到端加密同步 | 选择性同步会话、记忆和配置。离线增量、冲突副本、删除传播和恢复密钥需一起设计。 | **延后**　不上传凭据、项目或检查点，设备间需重新验证授权。 | [早期需求覆盖表 R18-15/16/17](../archive/design/requirements/requirements-coverage.md) |

## 扩展与客户端

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| P01 | 工作流模板目录 | 浏览官方、社区或私有模板，查看节点、来源、权限、案例及评价。 | **延后**　先有可维护的模板来源，再做分发和排序。 | [早期需求覆盖表 R18-02](../archive/design/requirements/requirements-coverage.md) |
| P02 | 模板依赖检查与安装 | 安装前解析所需 MCP、技能与工作流依赖，逐项确认，允许回滚。 | **实现**　可以先服务已有的本地模板导入，不依赖在线社区。 | [早期需求覆盖表 R18-03](../archive/design/requirements/requirements-coverage.md) |
| P03 | 工作流发布与审核 | 提交本地调试过的版本、变更说明和权限声明，区分社区发布与官方审核。 | **延后**　依赖 P01 和 P02，还要定义签名与撤回。 | [早期需求覆盖表 R18-04](../archive/design/requirements/requirements-coverage.md) |
| P04 | Plugin 市场与更新发现 | 在本地组合包基础上增加可信目录、语义化版本、更新提醒和跳过版本。 | **延后**　先解决锁定与回退，避免升级破坏执行。 | [早期需求覆盖表 R18-05](../archive/design/requirements/requirements-coverage.md) |
| P05 | Plugin 更新与回滚 | 保留上一版，支持预检、受控升级、卸载和回滚。新增权限重新确认。 | **延后**　依赖 P06 的可复现安装，默认不要自动替换运行环境。 | [早期需求覆盖表 R18-06](../archive/design/requirements/requirements-coverage.md) |
| P06 | Plugin 传递依赖与锁文件 | 跨包求解版本、解释冲突，锁定精确依赖和来源。 | **实现**　先确保同一份组件能被另一台机器安全复现。 | [早期需求覆盖表 R18-07](../archive/design/requirements/requirements-coverage.md) |
| P07 | 自定义斜杠命令 | 现有内置命令和补全之外，让用户注册有参数校验的命令。 | **延后**　需界定与 Skill、MCP 和工作流的差异。 | [早期需求覆盖表 R13-03](../archive/design/requirements/requirements-coverage.md) |
| P08 | Python 扩展执行宿主 | 目前只发现入口元数据和登记声明。实际加载工具、命令和工作流节点需独立生命周期。 | **延后**　先明确兼容性和隔离，不能在核心进程任意导入。 | [早期需求覆盖表 R14-01](../archive/design/requirements/requirements-coverage.md) |
| P09 | 客户端扩展面板 | 开放受控的视图、面板插槽和版本化事件订阅。 | **延后**　需先确定可访问数据，不向扩展暴露通用 IPC。 | [早期需求覆盖表 R14-02](../archive/design/requirements/requirements-coverage.md) |
| P10 | 音视频与文档附件解析 | 在现有文本、图片能力上增加通用文档、音频、视频的受控解析。 | **延后**　按真实格式优先级拆分，明确数据发送与临时文件处理。 | [早期需求覆盖表 R04-02 · D23](../archive/design/requirements/requirements-coverage.md) |
| P11 | IDE 集成 | 将本地会话、代码定位和差异查看接入开发工具。 | **延后**　先确定目标 IDE 与必要交互，避免复制整个 Studio。 | [原蓝图 早期入口](../archive/design/requirements/pre-design.md) |
| P12 | 独立网页或命令行交互端 | 旧蓝图列出多种客户端。已有桌面和服务命令，额外交互前端需另做权限及认证设计。 | **延后**　有明确部署场景再选入口。 | [原蓝图 多客户端](../archive/design/requirements/pre-design.md) |
| P13 | 本地模型常驻和权重管理 | 现有模型连接之外，在应用内管理权重、设备选择、加载与释放。 | **丢弃**　已有本地模型服务可接入，不宜再维护一套推理服务。 | [原能力记录 未交付](../archive/history/core-service/capability-evolution.md) |
| P14 | Provider SDK 自动升级 | 已有检查、手动升级和不可变绑定。是否增加后台检查和自动采用新版本。 | **延后**　需先保证旧任务可恢复、变更可追溯和撤销有效。 | [模型管理 SDK 管理](../guides/providers-and-models.md) |
| P15 | 独立 PyPI 包与分平台 wheel | 为脱离桌面安装的核心库处理原生工具、平台选择与许可。 | **延后**　与现有 Python 项目安装和桌面捆绑分发区分。 | [原蓝图 发行](../archive/design/requirements/pre-design.md) |
| P16 | 可视化状态依赖图 | 已有工作流画布、执行轨迹和来源明细。另展示状态、证据与上下文依赖的可追溯关系。 | **延后**　优先做 C01，确认还缺哪些定位能力。 | [原能力记录 图形呈现](../archive/history/core-service/capability-evolution.md) |

## 架构与依赖

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| A01 | 收拢剩余事务适配 | 共享事务已有明确边界。按业务链将存量直接表访问移入存储模块，调用者只用具名操作。 | **实现**　优先处理同时负责来源、权限与发布的写链，每迁移一条就去掉对应例外。 | [模块边界 存量适配](../design/architecture/core-service-modules.md) |
| A02 | 大批删除的原子提交峰值 | 删除已支持前台快速返回和后台回收。先复测大目录的最终提交，再考虑拆批。 | **延后**　删除路径已演进，旧测量不能证明当前仍需改动。不得破坏共享引用一致性。 | [删除测量 历史峰值](../archive/verification/studio-client/deletion-locks-2026-11-08.md) |
| A03 | 桌面传输独立进程 | 将大型 JSON 和 SSE 批处理从 Electron 主进程移到 utilityProcess。 | **延后**　先测点击与丢帧，避免无证据地增加进程和 IPC。 | [桌面宿主 传输](../implementation/studio-client/electron-host.md) |
| A04 | React Flow 13 迁移评估 | 客户端锁定 12.11.6。独立核对工作流画布拖放、连线、撤销与持久化。 | **延后**　隔离前端变更，避免与后端迁移同批。 | [升级风险记录 末节](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A05 | SQLAlchemy 2.1 迁移评估 | 服务端锁定 2.0.52。单独复核连接池、事务取消、旧库恢复与并发。 | **延后**　先收集 A01 的事务基线，再决定迁移窗口。 | [升级风险记录 末节](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A06 | Qwen 与 QwQ 独立依赖 | 两份随包 SDK 环境仍有上游绑定。复查兼容版本和可替换适配，保留可回退的冻结环境。 | **实现**　单独检查这两条路由，不要把版本强制覆盖到其余环境。 | [升级风险记录 SDK 依赖](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A07 | Electron 打包链旧依赖 | 当前锁里仍有 @electron/asar 3.4.1 和 glob 7.2.3。评估可兼容的上游打包链。 | **实现**　应在正式发行前核对真实打包结果，不能只改锁文件。 | [升级风险记录 打包依赖](../archive/verification/shared/2026-12-13-dependency-upgrade.md) |
| A08 | 另建工作副本后端 | 在现有受控工作副本外增加 Git worktree 等策略，用于候选发布。 | **延后**　仅在普通复制和 E08 都不能满足需求时考虑。分支与路径仍需明确授权。 | [协作备选 文件后端](../archive/design/discussions/adaptive-coding-orchestration.md) |
| A09 | 可交互的候选变更预览 | 在尚未接收的候选副本中预览应用，区分预览、接收、发布。 | **延后**　已有结果差异和受控浏览器。需要独立说明预览数据及副作用范围。 | [协作备选 候选预览](../archive/design/discussions/adaptive-coding-orchestration.md) |
| A10 | 学习型任务耗时预测 | 现有依赖和可用名额之外，根据历史样本训练调度耗时预测。 | **丢弃**　真实样本不足，先保持调度可解释。 | [协作备选 调度策略](../archive/design/discussions/adaptive-coding-orchestration.md) |

## 验证与发布

| 编号 | 选择范围 | 现状与缺口 | 建议与理由 | 出处 |
|---|---|---|---|---|
| V01 | 修复后重跑双模式真实任务 | 前次 6 个真实目标中 2 个完整交付、2 个部分交付、2 个在派工前停止。修复后的独立实模对照仍待安排。 | **实现**　先复验受阻场景，再决定是否扩到五、七工作区。另行确认实模用量。 | [双模式实测 目标判断](../archive/verification/shared/harness-2026-12-15.md) |
| V02 | 跨模型兼容与盲测 | 冻结相同原文、工作区起点和外部检查，覆盖不同能力的模型、长上下文整理和边界缺陷。 | **延后**　已有匹配回放，真实采样涉及数据外发与费用，不自动报名。 | [原双模式方案 16.4 D](../archive/design/architecture/adaptive-harness-2026-12-14.md) |
| V03 | 普通与 Goal 修复题 P3、P4 | P1、P2、P2R 已测。两道固定缺陷修复题仍未完成，后续不同题目不能代替。 | **实现**　能直接检验发现关键缺陷的能力，需要独立实模授权。 | [对比方案 修复题](../verification/goal-standard-quality-comparison.md) |
| V04 | 留出业务场景回归 | 用未给模型看过的库存、恢复等业务链检查首次交付，记录漏检和错误宣告。 | **实现**　先跑确定性外部检查，防止只在已知样例上得分。 | [留出题历史 后续验证](../archive/verification/core-service/stock-pair-2026-11-09.md) |
| V05 | 24 小时稳定性回放 | 原先明确延期。旧构建曾跑过，近期架构和依赖变更后仅有短样本。需同负载末段原生堆及句柄采样。 | **延后**　保持原延期安排，短测结果不能替代。 | [架构测量 持续运行](../archive/verification/shared/2026-12-12-core-architecture.md) |
| V06 | Windows 正式发行与签名 | 已有本地解包和安装包路径。另审许可、证书、安装升级、卸载回退与正式发布条件。 | **延后**　签名、发布及许可选择均需单独决定。 | [桌面发行 发行](../guides/studio-development.md) |
| V07 | macOS 和 Linux 独立分发 | 验证原生资源、启动、权限撤销、钥匙环、Git 链接、文件归属、中断恢复与签名。 | **延后**　需目标操作系统实机，不能用 Windows 结果外推。 | [原发布矩阵 UA01/02/09/10](../archive/verification/core-service/user-acceptance.md) |
| V08 | 容器和独立浏览器环境矩阵 | 在具备环境的主机测试真实 Docker 隔离、网络权限、取消回收及适用的 WebKit 场景。 | **实现**　按平台确认隔离，缺少引擎时保持拒绝，记录实际覆盖。 | [原发布矩阵 UA03](../archive/verification/core-service/user-acceptance.md) |
| V09 | 外部模型、云身份与本地平台 | 逐项验证服务商认证、云端凭据轮换、Apple 本机框架和包装服务的真实运行。 | **延后**　需匹配平台和测试账户。真实模型、Kalibr 和 SpendGuard 的外部授权各自核对。 | [原发布矩阵 UA04/05/11/12](../archive/verification/core-service/user-acceptance.md) |
| V10 | 搜索、MCP 与对外分享 | 用专用测试账号检查搜索、抓取、MCP 多传输与 OAuth，另行核对 Gist 预览和未知结果恢复。 | **延后**　先选实际需要的接入。公开发布必须单独授权。 | [原发布矩阵 UA06/07/08](../archive/verification/core-service/user-acceptance.md) |
| V11 | 用户独立编码验收和发布签收 | 保留用户自行核对的代码质量、真实使用体验、目标平台和发布决定。 | **延后**　测试汇总可辅助决策，不能代替维护者的最终签收。 | [原发布矩阵 UA13/14](../archive/verification/core-service/user-acceptance.md) |

## 已核对且无需重复立项的部分

| 旧规划或现象 | 当前实现 | 保留的边界 |
|---|---|---|
| 极简模式仍在未来清单 | [标准与极简](../design/architecture/adaptive-harness.md)共享执行图，已支持新任务选择、设置继承与冻结 | 不增加第三档，不绕过工具、权限和验收 |
| 检查点每次保存完整副本 | [分块存储](../implementation/core-service/checkpoint-storage.md)已支持内容复用、完整性和回读 | C09 只评估额外收益 |
| 手工压缩和可视化全未做 | 已有[手动、自动整理与来源统计](../implementation/core-service/context-compression.md)，客户端支持[用量与历史查看](../implementation/studio-client/panels-and-trace.md) | 不把每次压缩前后完整追溯当成已交付 |
| 每轮固定角色流水线、旧的模式切换流程 | [当前执行图](../design/architecture/agent-execution.md)按职责与收益协作，支持[模块局部和集成检查](../implementation/core-service/single-execution.md#模块验证回执和恢复) | 不恢复已替换的多条执行链 |
| 代码节点与受管命令、扩展声明混淆 | [工具](../implementation/core-service/tool-contracts.md)、[声明登记](../../CoreService/src/extensions.py)、[工作流节点](../implementation/core-service/create-zeek-agent.md)各自有独立合同 | 保留工作流画布，不把[子模板](../../CoreService/src/domain/agents.py)和[进程能力](../../CoreService/src/domain/models.py)预留字段当成支持 |
| 协调功能仍是原型 | [会话、指令、工单与交接](../design/architecture/hyperagent.md)已经接入本地服务。可复用结果汇报，明确验收义务单独核对 | H01–H07 只涉及新增的入口与执行环境 |
| 真实验证与离线回放混用 | [并发验收方法](../verification/concurrency.md)区分负载压力、稳定性与交付质量。P1、P2、P2R 和双模式六个历史样本各保留原结论 | 本次清单不会重启旧实模任务。旧样本只代表对应版本 |
| 旧资源策略和旧客户端路线 | 只保留运行所需的模型物理能力、真实用量记录及执行安全边界。桌面由 Electron 宿主管理 | 明确撤销的策略及被替换的技术路线均不再作为候选 |

## 修改规则

用户确认后在本页保留编号和决定，已选实现的事项再拆验收条件与优先级。淘汰的方案转入历史。已交付的行为更新现行说明，阶段验证保留日期和适用范围。原始链接仅用于追溯，历史文档中的“当前”“下一阶段”不改变这里的状态。
