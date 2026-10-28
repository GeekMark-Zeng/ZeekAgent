---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 限制、额度与竞品依据

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

核对日期：2026-09-19；当前 API rc.72。这里区分任务费用、模型容量、阶段策略、资源保护与权限，不能把它们统称为“额度”。

## 本次决定

项目没有按任务累计 Token 或金额强制停机的预算。模型自身的上下文与输出能力仍须遵守；不能通过删除本地判断让服务商支持更大的请求。

旧意图分析默认 512、随后 4096 都是项目选择的工程参数，没有找到针对本项目模型组合的基准实验或行业标准作为依据。512 已在实际 DeepSeek 请求中导致推理消耗完输出预算、结构化结果为空。仅把数值改大不能解决额外硬上限缺乏依据的问题。

因此 rc.72 取消意图阶段默认独立额度及 4096 上限：省略或 null 继承模型 `max_output_tokens`；只有显式正整数才额外取小。旧 Run 与用户显式配置继续冻结，不擅自回写。

## 竞品公开证据

| 产品 | 官方资料能确认的限制 | 对本项目的意义 |
|---|---|---|
| Claude Code | 模型输出上限可配置且受模型容量约束；有并发、Shell 超时、工具结果长度等限制 | 并非无限输出和无限资源；没有据此推出“意图分析必须 4096”的依据 |
| Cline | 网关有产品默认输出上限（该公开源码说明为 32000）、模型能力和用户覆盖；请求侧结合上下文决定 | 模型能力与产品默认策略应分开描述，不能把任意产品默认值伪装成模型能力 |
| OpenCode | `steps` 是可选限制；未设置时可持续迭代到模型停止或用户中断；有上下文压缩策略 | 不能将 Agent 的迭代次数视为所有产品统一的固定额度 |

资料：[Claude Code 环境变量](https://code.claude.com/docs/en/env-vars)、[Cline 官方仓库的模型能力与请求限制说明](https://github.com/cline/cline/blob/main/sdk/packages/llms/src/catalog/README.md#catalog-data-vs-request-limits)、[OpenCode Agent steps](https://opencode.ai/docs/agents/#max-steps)、[OpenCode 上下文压缩](https://opencode.ai/docs/config/#compaction)。这些是核对时的公开信息；闭源产品未公开某个内部阈值不等于不存在。

## 本项目主要限制清单

数值来自当前源码默认值，并不代表推荐给所有项目的最佳值；除模型容量外，没有声称这些具体数字是竞品标准。

| 位置 | 默认值或边界 | 作用与配置性质 |
|---|---|---|
| 模型请求 | 配置的 context_window_tokens / max_input_tokens / max_output_tokens | 按实际模型声明及服务商容量；推理也可能消耗输出预算 |
| 意图分析 | **默认无额外额度**；显式正整数与模型输出上限取小 | rc.72 已取消默认 4096 和写死最大值；不是任务总费用限制 |
| 上下文压缩 | 输入达到预算的 85% 时触发；保留近期20轮、事实边界50；摘要输出2048、分块8192 | 可配置的压缩策略；摘要还受模型与当前输入空间约束 |
| 记忆注入 | top_k=5，最多2048估算Token | 可配置；限制每次注入，并非删除已存记忆 |
| 项目简报 | 最多768 Token，并受输入空间约束；空间不足时省略 | 当前固定的辅助事实预算；独立于主任务推理与输出，诊断说明截断 |
| 标题生成 | 首条输入最多4000字符、标题最多80字符；Job 60秒 | 后台附属功能；失败不应阻止主任务；当前包含固定策略 |
| Provider 连接测试 | 输出最多32 Token，期望简短回执 | 仅连接探测，不是实际任务模型额度 |
| Agent / 模型并发 | 每Run活跃子Agent 5；全局模型请求10 | `limits` 可配置；不是一个任务只能调用5次子Agent |
| 工具 / Run 时间 | 单次工具120秒；Run活跃执行3600秒 | `limits` 可配置；人工等待不计入活跃时间。当前均要求正整数，不能把它们说成默认无限 |
| 自动验证修复 | 默认3轮修复，当前Schema允许0–3；最多32个检查 | 防止反复自动修改；仍是项目策略，未发现对应数字的行业依据；本次未删除此边界 |
| 进程 | 最多10个进程、输出上限4 MiB | 服务资源配置；避免持续输出耗尽内存/磁盘 |
| Web / 工具结果 | Web响应4 MiB、预览2000字符、重定向默认5；read_artifact 默认2000、最多16384字符 | 限制单次读取/展示，完整结果可作为Artifact；不同工具边界不能视为模型输出预算 |
| 工作副本捕获 | 单文件64 MiB、10万文件、总计2 GiB、准备300秒 | 工作副本配置，控制复制和快照成本；超限需明确失败 |
| Diff 预览 | 1 MiB、10000行 | 预览保护，不是代码文件只能写这么大 |
| 请求/文档解析 | 请求16 MiB；文档深度64、元素10万 | 解析资源保护；另有分页、字段长度、归档安装等领域边界 |
| 保留与清理 | 事件7天、每线程100检查点、升级备份5份 | 可配置保留策略；受仍被引用/受保护记录约束 |
| 图执行保护 | 摘要/若干后台模型图使用 recursion_limit=8；工作流等另有图边界 | 执行图保护，不代表所有 Agent 只能推理8步；当前仍含内部固定值 |
| 客户端 | HTTP等候、预览长度、列表分批加载 | 展示/传输边界，不自行裁定服务端任务额度或权限 |

源码入口：[阶段设置](../../../../../CoreService/src/domain/pipeline.py)、[公共限制与记忆设置](../../../../../CoreService/src/domain/models.py)、[上下文设置](../../../../../CoreService/src/domain/context_compression.py)、[验证设置](../../../../../CoreService/src/domain/verification.py)、[服务配置](../../../../../CoreService/src/config.py)。后续调整任何策略时，应说明失败场景、配置入口及超限诊断；不能仅以“竞品有类似限制”证明某个具体数值合理。

## 文件位置与权限

文档和代码写入会话工作副本，这是现有正式架构，开发版与安装版一致。原工作区通过变更审核和应用更新；不是因为 dev 阶段尚未接好文件系统。该设计支持并行会话、差异审核、冲突检测与失败恢复；是否增加直接写原目录模式是独立产品选择。

Plan 或 Build 的内部规划阶段只允许只读与 `.plan/` 写入。Shell 还受 Agent 上限、执行模式及授权策略控制。截图中的“Writing is prohibited”来自规划工具范围，而不是 Token 额度；本次另外修复了 `needs_plan=false` 仍被复杂度强制拉回规划的问题，没有解除有效权限边界。

Context 的来源身份用于追溯实际参与输入的消息、规则、技能与记忆及其版本，帮助解释上下文遗漏或内容变更。客户端应优先展示可读的来源与内容摘要，将 ID/digest 留在版本详情；读取来源须走公开 API，不能直连服务数据库或读取服务内部工作目录。
