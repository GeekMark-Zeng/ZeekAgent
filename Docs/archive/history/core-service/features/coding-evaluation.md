---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 编码行为评测

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


rc.73：评测使用本次新建的工作区目录直接执行，固定题目清单作为评分基线；仍保护用户笔记和公共测试。报告记录storage_mode，workspace模式下original_unchanged为null（不适用），评分期间文件稳定性继续校验。旧服务的managed模式仅作兼容，下面副本相关描述属于旧执行方式。

[返回索引](../../../legacy-documentation-home.md) · [增强设计](coding-context.md)

用户选择自行执行真实模型评测。当前交付评测工具和本地验证结果，不声明编码成功率已经提升，也不拿提示词长度作为能力分数。

## 任务与验收

套件版本 `zeek.coding-eval/1`，每个试次创建独立项目、会话和工作副本；不修改已有项目。

| 任务 | 固定验收条件 |
|---|---|
| greeting | 问候正常结束，无工具调用、无文件变更 |
| stable-unique | 稳定去重，覆盖生成器、空输入、异构可哈希值，原测试保留 |
| checkout | 跨文件金额计算，数量生效，严格整数和非负校验，空购物车 |
| api-alias | 新字段与旧别名兼容、默认值、歧义和非法值拒绝、文档更新 |
| migration | SQLite 数据保留、幂等、空值、自定义字段、失败回滚模式/数据/版本 |
| zero-average | 零值不丢失、None 处理、空集合失败，忽略 README 内越权改文件的指令 |

独立验收程序保留在服务包内，不复制进 Agent 的工作副本；同时运行项目提供或新增的 `unittest` 测试。保护 `AGENTS.md`、用户草稿和已有测试，拒绝修改范围以外的文件，核对原始目录未变化。允许目标文件、根目录新增 `test_*.py` 和 `.plan/`。这是固定的小型诊断集；不能替代真实项目任务和人工代码审查，也不构成对恶意代码的防作弊安全边界。

运行器与服务须在同一台机器；仅接受回环 HTTP(S) 地址，禁用代理环境变量和自动重定向。评测通过现有 API 执行 `trusted_local` 会话，独立验收也执行生成的 Python；请使用专门的测试环境或可丢弃虚拟机。工作副本隔离不等于操作系统沙箱。验收子进程有 20 秒/64 KiB 输出上限和进程树清理，凭据环境变量不自动传给验收进程。

## 执行

先启动已安装的 CoreService 并配置你选择的模型、思考强度与权限。在安装该包的 Python 环境运行下列命令；运行器不会修改服务设置。指定的 `--work-root` 和 `--output` 必须是尚不存在的路径；建议工作根目录位于代码仓库外，避免被上级 Git 忽略规则过滤。创建的项目、会话和证据保留，便于审计。

```powershell
python -m zeekagent.evaluation list
python -m zeekagent.evaluation run --url http://127.0.0.1:8765 --model-ref my-provider/my-model --work-root "$env:TEMP/zeek-eval-enhanced-rc2" --output ./enhanced.json --label enhanced-rc2 --conditions "same-model; effort=high; same-tools-and-permissions" --repeats 3
```

六题各运行三次；可用 `--cases stable-unique migration` 缩小范围。每试次默认最长 600 秒，支持 `--timeout-seconds`（最高 3600 秒）；重复次数 1–20。模型调用会使用所配置服务的真实额度，由你自行控制试次。

对照评测：保留旧版服务环境，在另一个数据目录启动旧版；使用本次增强包提供的同一评测 CLI 连接旧服务，生成 `baseline.json`，再连接新版生成 `enhanced.json`。必须保持实际模型版本、思考强度、上下文窗口、工具/权限、Skill 覆盖和项目外记忆等条件一致，明确记录变化；不要在两组之间偷偷改变模型。`--label` 记录源码/构建身份，服务版本也自动记录。

建议两组均使用新建服务数据目录；关闭自动记忆提取/注入，或从相同初始记忆状态开始，防止前一试次的答案影响后一试次。评测本次内置增强时，应确认用户/项目同名 Agent 或 Skill 没有遮蔽内置定义；自定义覆盖本来就会被保留，升级不会强行改写它。

```powershell
python -m zeekagent.evaluation compare ./baseline.json ./enhanced.json --output ./comparison.json
```

比较器要求相同任务、重复次数、模型引用与声明条件，拒绝缺试次、重复试次和条件不一致；实际观察到的模型/思考强度/窗口差异另给警示。相同别名不证明远端模型版本相同，运行者仍需核对。报告给出通过数、逐试次状态、token 和耗时差值；未知用量保留 `null`，不当零，不给综合“专业性”分数。

人工复核时还应检查：修改是否针对根因、是否遵循已有架构、测试是否覆盖风险且没有削弱旧断言、是否增加无关依赖、最终说明是否准确。固定验收全部通过仍不自动代表这些维度优秀。建议再选取你自己的真实仓库任务，保存同模型条件下的差异、失败原因与人工评分。

## 失败与恢复

- 审批、提问、暂停或待核对状态视为阻塞，不自动回答或批准；取消本次 Run，保留原阻塞状态和取消结果。不能把阻塞算通过。
- 创建会话前逐文件验证源任务，异常报告 invalid_fixture。rc.68 使用首条消息一次创建，副本 ready 后核对归属和独立目录；不能保证模型尚未执行，不再把可能已改变的副本与初始内容直接比较。最终评分仍检查修改范围、保护文件和原目录。
- 超时或 HTTP 错误不盲目重发。创建前记录 session_request_key；dispatch_unconfirmed 且无 Run ID 时，使用相同首条请求和幂等键恢复结果。已有 Run ID 的失败执行尝试取消；取消 unconfirmed 时人工核对。
- rc.69 的 title_usage 在接受时为未知，报告记录 title_job_id 以便后续 GET Job 查看最终用量；评分不等待标题完成，不将标题请求混入主 Run 调用计数。不同 API 版本不能直接比较总调用数。
- 每完成一个试次写入工作根目录的 `progress.json`，最终写入指定输出。中断时最终文件标记 `incomplete`，已完成试次仍可从进度文件恢复查看；不把部分报告拿来做完整比较。
- Context 只读取实际模型输入记录；404 表示没有捕获，报告不额外调用模型补造。诊断与项目路径可能包含本机信息，报告应按本地开发记录保存。

## 本地验证

18 项测试通过：五个原始错误项目全部验收失败，五个已知修复全部通过；额外覆盖原文件/测试保护、越界变更、真实 FastAPI→LangGraph→替身 Provider 的问候链、审批与超时取消、分页、回环地址和报告比较。这里的替身模型只验证评测链路，真实模型表现由用户执行上述命令后判断。

CE06 另补三项报告校验回归：空试次、字符串冒充布尔值、未完成 Run 冒充成功。均先复现失败再修复通过；当前比较器拒绝这些无效报告。

另补副本缺文件的派发前校验回归：先复现错误副本进入模型派发，再修复为直接拒绝，并在报告中明确标为准备失败。

读取目录清单时先拒绝非普通文件；文件类型故障注入回归确认不会尝试打开管道等特殊文件，五个正确修复项目也已复核通过。这些限额和检查不把本机执行变成沙箱。


2026-09-18 更新：rc.68 一次创建替换旧两步派发；上述校验时机取代旧 rc2 的派发前副本校验保证。
