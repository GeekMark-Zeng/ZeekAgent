---
status: historical
reviewed: 2026-10-28
---

# 现行说明中迁出的阶段性材料

本页保留本次整理前混在当前指南中的旧版本清单、历史测试和迁移片段。其版本、授权、测试数量与环境只属于原记录时点，不构成当前实现、长期清理许可或当前环境验收。现行入口见[当前文档](../../START_HERE.md)。

## Removed execution migration inventory

Source: [Docs/implementation/core-service/single-execution.md](../../implementation/core-service/single-execution.md). Statements below are historical only.

## 已删除内容

- `builtin/build_mode_prompts.py` 及双主 Agent 构造循环。
- `domain/mode_handoffs.py`、`api/mode_handoffs.py`。
- `application/mode_handoffs.py`、`mode_handoff_configuration.py`、`mode_handoff_commit.py`、`mode_handoff_inputs.py`。
- 模式交接的两张表、repository、后台服务、调度拦截器及 `handoff_intent.py`。
- `runtime/build_mode_transition.py`，以及只用于模式切换的临时主 Agent 执行权表和访问分支。
- 旧 Build 独有的 `bounded_repair` 图和原始变更文件集裁剪分支；修复统一使用原受控主 Agent 路径。
- 会话、运行、开发目标中的模式字段；配置中的 `default_agent`、`collaboration_mode` 和跨模式交接信息。
- `/build` 命令、模式专用客户端组件、翻译、图标映射、样式和相应旧测试。

普通的任务接管、文件归属表、开发执行表和操作恢复没有删除。沙箱环境、Provider 认证等无关的 `mode` 字段保留。

## Dated task cache verification

Source: [Docs/implementation/core-service/task-cache-retention.md](../../implementation/core-service/task-cache-retention.md). Statements below are historical only.

## 本轮验证结果

90 个不同服务端场景通过。一次受影响测试清单最初为 80 项通过、5 项既有测试夹具初始化错误；原因是 TaskExecutor.register 已为异步方法，身份测试仍遗漏 await。补齐等待后 5 项权限断言通过，没有放宽身份、祖先权限或代次检查。后续只补测新增边界及重跑受修改影响的回收文件，不重复整套清单。

最近使用顺序与中断清理安全性均先复现失败，再修正并复验。用例确认回收后可恢复私有修改、任务身份和已完成操作数量不变，正式项目文件不因清理而删除或回滚。受影响模块通过严格 Mypy 和 Ruff；完整套件未运行，验证集中在候选、通用任务、恢复、会话删除和检查点保留链路。

本轮没有调用真实 Provider 重跑开发任务，没有重置开发数据库。TypeScript／Vite／Tauri debug 构建及 4 项打包服务测试通过。普通入口启动默认 current-8，服务健康、无诊断；数据库事件身份与重启前相同，quick_check 为 ok，外键检查无违规。打包和实际运行的 680 个 Python 模块均与源码一致。

## Dated SDK root package inventory

Source: [Docs/implementation/core-service/provider-capability-compatibility.md](../../implementation/core-service/provider-capability-compatibility.md). Statements below are historical only.

## 当前 SDK 根包清单

| 接入 | 根包 | 本轮版本 | 锁目标 |
|---|---|---|---|
| `apertis` | `langchain-apertis` | 0.2.0 | win32 / AMD64 |
| `azureaichatcompletionsmodel` | `langchain-azure-ai` | 1.2.10 | win32 / AMD64 |
| `chatabso` | `langchain-abso` | 0.1.3 | win32 / AMD64 |
| `chatai21` | `langchain-ai21` | 1.2.0 | win32 / AMD64 |
| `chataimlapi` | `langchain-aimlapi` | 0.1.3 | win32 / AMD64 |
| `chatalephantai` | `langchain-alephantai` | 0.1.1 | win32 / AMD64 |
| `chatamazonnova` | `langchain-amazon-nova` | 1.0.1 | win32 / AMD64 |
| `chatanthropicvertex` | `langchain-google-vertexai` | 3.2.4 | win32 / AMD64 |
| `chatapplefoundationmodels` | `langchain-apple-foundation-models` | 0.2.0 | darwin / arm64 |
| `chatbaseten` | `langchain-baseten` | 0.2.5 | win32 / AMD64 |
| `chatbedrock` | `langchain-aws` | 1.9.0 | win32 / AMD64 |
| `chatbrainiall` | `langchain-brainiall` | 0.1.2 | win32 / AMD64 |
| `chatcerebras` | `langchain-cerebras` | 0.8.2 | win32 / AMD64 |
| `chatcloudflareworkersai` | `langchain-cloudflare` | 0.4.2 | win32 / AMD64 |
| `chatclovax` | `langchain-naver` | 0.1.1 | win32 / AMD64 |
| `chatcohere` | `langchain-cohere` | 0.6.0 | win32 / AMD64 |
| `chatcontextual` | `langchain-contextual` | 0.4.5 | win32 / AMD64 |
| `chatcrusoe` | `langchain-crusoe` | 0.2.2 | win32 / AMD64 |
| `chatdatabricks` | `databricks-langchain` | 0.21.0 | win32 / AMD64 |
| `chatdeepseek` | `langchain-deepseek` | 1.1.1 | win32 / AMD64 |
| `chatdiffbot` | `langchain-diffbot` | 0.2.0 | win32 / AMD64 |
| `chatdoubleword` | `langchain-doubleword` | 0.3.0 | win32 / AMD64 |
| `chatduel` | `langchain-duel` | 0.1.0 | win32 / AMD64 |
| `chatempiriolabs` | `langchain-empiriolabs` | 0.1.0 | win32 / AMD64 |
| `chatfeatherlessai` | `langchain-featherless-ai` | 0.1.2 | win32 / AMD64 |
| `chatfireworks` | `langchain-fireworks` | 1.7.1 | win32 / AMD64 |
| `chatgooglegenerativeai` | `langchain-google-genai` | 4.4.2 | win32 / AMD64 |
| `chatgradient` | `langchain-gradient` | 1.0.0 | win32 / AMD64 |
| `chatgreennode` | `langchain-greennode` | 0.0.1 | win32 / AMD64 |
| `chatgroq` | `langchain-groq` | 1.1.3 | win32 / AMD64 |
| `chathubris` | `langchain-hubris` | 0.1.1 | win32 / AMD64 |
| `chathuggingface` | `langchain-huggingface` | 1.2.3 | win32 / AMD64 |
| `chatinterfaze` | `interfaze-langchain` | 1.0.0 | win32 / AMD64 |
| `chatkalibr` | `langchain-kalibr` | 0.1.0 | win32 / AMD64 |
| `chatkinetica` | `langchain-kinetica` | 1.3.0 | win32 / AMD64 |
| `chatkserve` | `langchain-kserve` | 0.2.3 | win32 / AMD64 |
| `chatlitellm` | `langchain-litellm` | 0.11.1 | win32 / AMD64 |
| `chatmistralai` | `langchain-mistralai` | 1.1.6 | win32 / AMD64 |
| `chatmoonshot` | `langchain-moonshot` | 0.1.0 | win32 / AMD64 |
| `chatnebius` | `langchain-nebius` | 0.1.3 | win32 / AMD64 |
| `chatnetmind` | `langchain-netmind` | 0.1.0 | win32 / AMD64 |
| `chatneuralwatt` | `langchain-neuralwatt` | 0.1.0 | win32 / AMD64 |
| `chatnvidia` | `langchain-nvidia-ai-endpoints` | 1.5.0 | win32 / AMD64 |
| `chatocigenerativeai` | `langchain-oci` | 0.3.2 | win32 / AMD64 |
| `chatocimodeldeployment` | `langchain-oci` | 0.3.2 | win32 / AMD64 |
| `chatollama` | `langchain-ollama` | 1.1.0 | win32 / AMD64 |
| `chatopenrouter` | `langchain-openrouter` | 0.2.9 | win32 / AMD64 |
| `chatopenzoo` | `langchain-openzoo` | 0.1.0 | win32 / AMD64 |
| `chatparallel` | `langchain-parallel` | 0.5.0 | win32 / AMD64 |
| `chatperplexity` | `langchain-perplexity` | 1.4.1 | win32 / AMD64 |
| `chatpipeshift` | `langchain-pipeshift` | 0.1.1 | win32 / AMD64 |
| `chatpredictionguard` | `langchain-predictionguard` | 0.4.0 | win32 / AMD64 |
| `chatqwen` | `langchain-qwq` | 0.3.5 | win32 / AMD64 |
| `chatqwq` | `langchain-qwq` | 0.3.5 | win32 / AMD64 |
| `chatrunpod` | `langchain-runpod` | 0.2.0 | win32 / AMD64 |
| `chatsambanova` | `langchain-sambanova` | 1.1.1 | win32 / AMD64 |
| `chatsarvam` | `langchain-sarvamcloud` | 0.1.2 | win32 / AMD64 |
| `chatseekrflow` | `langchain-seekrflow` | 0.1.0 | win32 / AMD64 |
| `chattelnyx` | `langchain-telnyx` | 1.0.0 | win32 / AMD64 |
| `chatthalam` | `langchain-thalam` | 0.1.0 | win32 / AMD64 |
| `chattogether` | `langchain-together` | 0.4.0 | win32 / AMD64 |
| `chatupstage` | `langchain-upstage` | 0.7.7 | win32 / AMD64 |
| `chatvertexai` | `langchain-google-vertexai` | 3.2.4 | win32 / AMD64 |
| `chatwatsonx` | `langchain-ibm` | 1.1.2 | win32 / AMD64 |
| `chatwriter` | `langchain-writer` | 0.3.5 | win32 / AMD64 |
| `chatxai` | `langchain-xai` | 1.3.0 | win32 / AMD64 |
| `chatxinference` | `langchain-xinference` | 0.1.2 | win32 / AMD64 |
| `chatyutorinavigator` | `langchain-yutori` | 0.2.0 | win32 / AMD64 |
| `modelscopechatendpoint` | `langchain-modelscope-integration` | 0.1.1 | win32 / AMD64 |
| `spendguardchatmodel` | `spendguard-sdk` | 0.6.1 | win32 / AMD64 |

## Dated provider upgrade and account verification

Source: [Docs/implementation/core-service/provider-capability-compatibility.md](../../implementation/core-service/provider-capability-compatibility.md). Statements below are historical only.

## 真实服务与启动验收

2026-10-18，正常客户端使用默认 current-8 目录启动，健康接口 `ok`、存储 `ready`、无诊断。保留原框架版本后，原数据库通过只读预检；无需清库或修改版本保护。

当前 `api.deepseek.com` 的 `deepseek-v4-flash` 已用 langchain-deepseek 1.1.1、新 SDK 引用 `sdk_5c208e3f8a003b6ca60dc2da441ab3c6c23ca8960bdf2dfd36c478867328710e` 验证：

- 原配置默认思考强度：正式 Provider Test Job 通过文本、工具调用及原始消息续轮、JSON 输出和本地 Schema 校验；实际用量 657 Token。
- 原任务使用的 `high` 思考强度：通过正式模型解析、会话强度覆盖、目标授权和凭据管道进行同一组检查；数据库设为只读，全部通过，实际用量 656 Token。没有修改保存的默认强度。

两次检查均不执行项目工具、不续跑原失败任务。不能外推为 V4 Pro、图片、其他账号／端点或全部强度档位通过。其余真实服务验收保持待执行。

## 回归结果与兼容性修复

一次全量执行 4,931 项：4,840 通过、83 失败、8 项环境跳过。未重复执行全量；失败项按根因修复并定向复验，补充新增回归后重新收集当前 4,977 项名称，逐项合并结果为 **4,969 通过、8 跳过、0 剩余失败、0 遗漏**。原始日志、JUnit 和逐项对账位于 `.dev/studio-client/{logs,reports}/provider-upgrade-20261018/`；人工单项 CLI 结果与 XML 结果分别记录，不把未执行写成通过。

全量首次包含连带升级的框架组件；最终固定回原检查点框架后，单独复验框架契约、检查点保留、原失败项及受影响的能力／错误边界。最终组合的 109 项能力、原生 SDK 错误和框架契约回归通过。没有通过清库或放宽检查点版本守卫消除失败。

主要修复及复核：

- Cloudflare 0.4.2 增加流式回调关键字参数，适配器接受新签名，继续保留原用量、工具片段、显式模型和参数。
- Anthropic Vertex 新依赖要求 HTTPX2 客户端；按原生客户端构造签名选择受控传输类型，保留区域、项目、令牌及取消检查。
- NVIDIA 1.5.0 会给明确的代理前缀追加 `/v1`；恢复用户声明的完整基础地址，由 owner 继续校验最终请求目标，并关闭新版的可选用量遥测。
- LiteLLM 的延迟流式异常继续保留显式模型身份拒绝；不允许 SDK 路由前缀改写目标，也不让已隐藏的 SDK 500 覆盖本地拒绝。
- 补齐本地 JSON 的输出合同观测。测试按真实选择的 JSON／工具格式响应；不再假定普通工具能力必然要求强制报告工具。
- 新 SDK 不再把本地权限／凭据拒绝包装成连接异常；测试断言真实拒绝原因、无额外 HTTP 和无自动重试。
- 校正过期夹具中的通用主 Agent 定义、命名验证项及必要的项目整体审查预期，保留只读权限、文件归属、模块并行和完整验证要求；没有为了测试通过删除产品验证。
- `Run.reason` 补齐已有的非空序列化 Schema 标注，保持公开契约及实际省略空值的行为一致。

严格 mypy 全服务检查 701 个模块，发现一处新增适配器类型问题并单独修复复验；最终 11 个受影响模块检查通过。受影响文件 Ruff、客户端类型／语言／契约、TypeScript／Vite／Tauri debug 构建通过。客户端只有文案变化，未重复执行整套交互与 Rust 测试。

8 项跳过为 4 项未配置不可变 Linux 测试镜像的真实容器场景，以及 4 项宿主缺少符号链接权限的场景。Apple Foundation Models 仅完成适用平台锁解析；Windows 不执行其设备推理，不能冒充 macOS 实机验收。

最终客户端已重新构建并从正常入口启动，窗口响应正常，健康接口 `ok`、存储 `ready`、无诊断。实际打包目录的 685 个 Python 模块和 77 个 JSON 资源均与源码一致，受影响的 Sidecar 一致性测试通过；没有增加 profile 或临时启动脚本。

真实测试及最终重启后的原运行版本、执行代次、3 个检查点和 21 条写入记录摘要一致，SQLite quick_check 为 `ok`、外键错误为零，仍为 current-8；没有自动续跑或重做原任务。仅当前 Provider 的默认 SDK 引用按版本化 API 切换到新安装，原冻结 SDK 与检查点不改写；继续旧任务仍须满足前述目标校验。

## Retired event evolution appendix

Source: [Docs/reference/api/api-events.md](../../reference/api/api-events.md). Statements below are historical only.

## 历史事件演进附录（rc.13 起）

> 下列内容保留当时事件设计与实施经过。rc.13 的变更接受、合入和放弃流程已随直接工作区模式退役，不能作为当前调用说明；后续仍适用的事件以本文现行部分、当前机器契约和源码为准。

changeset.changed 可由无 Run 的会话审核或后台 Job 产生，run_id 与 generation 允许 null；session_id 仍标明所属会话。payload 保留 changeset_id/version/digest/status，并可带 working_copy_id/file_count。按版本读回提案和文件分页，不能将旧事件中的审核状态套用到新提案。job.status 同步报告采集、合入和显式放弃后的结算任务。

2026-09-07 rc.14：只读文件工具发出 `tool.execution` 和持久 `message.completed`。无副作用的只读调用没有 Operation，`operation_id` 为 null；有副作用工具继续关联真实 Operation。Attempt 为 cancelled 的读取使用 failed 工具状态事件，详情可读取对应 Attempt。

I10b 增补：文件写工具登记 Operation 后发出真实 operation_id；登记前拒绝的调用仍可为 null。写入或写后快照结果不确定时工具事件为 unknown，Run 保留 recovery_required。成功目标文件通过工具结果关联到 Run 产物列表。

2026-09-08 rc.15：`phase.change` 增加可空 `intent` 和 `details`。意图阶段的结构化分类与 Provider 公开输出通过这两个字段读回，不作为普通助手消息发布；用量仍由真实模型 Attempt 和 `token.usage` 记录。阶段 skipped 必须带原因，`needs_verification=true` 表示待验证的决策，不能视为测试已通过。Run 快照的 PhaseSummary 保留相同字段和累计用量。

2026-09-08 rc.16：阶段 payload 增加 generation，与 iteration 分别表示目标代次和该代次中的检查/修复轮次。details.reports 附带快照、配置摘要、子调用、真实进程收据与 stale；新一轮验证不覆盖旧失败。原生结构化工具确认通过 message.completed 保存为实际公开工具消息，不制造 tool.execution/Operation。最终汇总保留用户对未完成项的实际答复。

2026-09-09 rc.26：新增 workflow.node。事件直接投影 LangGraph 原生 tasks；execute 与 complete 分别对应已保存结果和逻辑完成步骤，completed 不等于整条工作流已成功。根工作流和显式子图使用 graph_path/node_id 定位，工具包装 Agent 的内部模型步骤不冒充工作流节点。相同任务恢复时对同一状态去重，等待之后仍会产生实际完成事件。SSE 游标继续使用签名 cursor，不能将 event_id 当作 after。公开事件不附带节点原始输入或输出，状态内容经 debug/state 读取。

## task-relationship-routing dated verification

Source: [Docs/implementation/core-service/task-relationship-routing.md](../../implementation/core-service/task-relationship-routing.md). Statements below are historical only.

## 验证

先通过回归复现旧实现的 16 项失败，再验证正常延迟、中等置信度、新旧目标准入、极低置信度边界、错误分类、草稿保留、同请求重试、子任务上下文排除及 epoch 清除。

具体测试范围、桌面验证和提交结果记录在 [Studio 实施记录](../history/studio-client/implementation.md)。未把阈值用例当作真实模型准确率评测，也不将框架回归声称为所有 Provider 的实测。

本轮 80 项不同后端关联场景和 9 项客户端场景通过，包含任务生命周期、原目标续接、去重、上下文、保留清理及任务约束安全，其中单独补验模型授权错误仍原样保留，不改成任务选择。硬链接安全用例首次因执行沙箱拒绝创建测试夹具而失败，仅该项在适当权限下复测通过。Ruff、三模块 Mypy、TypeScript、中文文案、格式及 233 篇文档索引检查通过；没有重复运行无关全量套件。

正常默认 current-10 客户端重建启动后，通过 Computer Use 在已有 ZeekTest 的「子 Agent 结果双通道实测与验收」会话发送两条纯文字请求，均使用默认自动关系，没有手动选择。测试前该会话两个目标均已完成，确实经过完成目标后的关系判断路径。

| 请求 | 实际运行 | 目标归属 | 运行面板耗时 |
|---|---|---|---|
| 继续刚才的奇偶分析，解释负奇数取余 | `run_d3773dc1221942999fc5da14b8adc478` | 继续原 `development_7b6ad2a1d40745cfa4a2bb652a50b570` | 14 秒 |
| 无关的新问题，解释 Grid 与 Flexbox | `run_295755f60a6b4d45a76927194367d0b5` | 新建 `development_f31889fdfc434bc986da349bfee558d6` | 10 秒 |

表中时间是运行面板的活动耗时，不包含发送前的关系分类等待，不能作为端到端性能对照。两次均自然显示一句中文回答、状态 `succeeded`、检查点 `confirmed`；各自子任务与命令进程记录均为 0，没有重跑旧任务。极低置信度及技术故障分流使用确定性回归验证，本轮没有在真实 Provider 上故意制造故障或声称已校准置信度。

随包三个变更服务模块与最终源码一致。原 current-10 数据、Provider 和凭据保留，客户端继续正常启动；不初始化数据库，不改变项目文件权限和恢复规则。

## agent-output-channels dated verification

Source: [Docs/implementation/core-service/agent-output-channels.md](../../implementation/core-service/agent-output-channels.md). Statements below are historical only.

## Computer Use 实测

下列记录保留此前双视图阶段的实测证据；当前客户端按上文“只呈现回答”的规则显示。

2026-10-21，正常启动打包客户端，在现有 ZeekTest 工作区新建只读测试会话 `session_9e53bef640d84250b9acf657928dd9c8`，保留旧小游戏及全部项目文件。初次运行 `run_731d218fc8d84980bbc0cec4637981e2` 因上述开发基线误拦截未创建子任务，不能计为交付成功。修复后在同一开发任务中继续，运行 `run_6dd641c1ca1f4fec83955ac009b81eab` 创建并接受了一个子任务 `agent_task_205eea58968e43a6a770ff880dfcf9bb`。

界面确认“回答”显示模型生成的两句中文分析，另一个“Agent 信息”视图保留技术摘要和原始记录。数据库确认子调用只有 1 次模型请求，唯一一条 `agent_task_answer` 消息，运行成功、检查点同步确认；总运行约 36.5 秒。父级交接保留技术摘要，未夹入回答正文；本项调用没有文件读取、写入、命令或网络工具权限，基线为 `null`。本项不是小游戏的重新开发或重新验证，也不把纯文字分析算作项目质量验收。

这次实测进一步发现父级对省略回答字段的误解，按上面的 `user_output` 元数据方案补修；原报告和历史回答不回写。

第二项独立只读测试 `run_331df188e89e49a5972b9ba7a7196b32` 分析奇偶函数，约 32 秒完成，子任务 `agent_task_beb0fd37102f4c52bbb4695be864a870` 被接受，完成消息仍只有一条，检查点同步确认。首次输出 JSON 尾部损坏，沿用有界格式修复后恢复，因此本项有 2 次模型请求；没有执行工具，不是工作重跑。这项也暴露了精简视图与事件丢失 `user_output`，已先复现再补齐。不能把它计为父级表述已经正确的验证。

最终版本启动后，运行 `run_38ec3f28d3da4603bb08c352df6c5a47` 只核对已保存结果。主 Agent 通过实际任务工具收到 `user_output`，明确更正“只有信息、没有回答”的误判，说明回答在子任务页单独展示。运行成功、检查点同步确认，没有新增任务或子 Invocation，也没有重新执行先前的分析。客户端保留在正常开发入口，默认数据仍为 `current-10`，没有清库或覆盖 ZeekTest 文件。

成本是同一次报告多输出少量说明文字，没有新增模型请求或后台润色流程。信息页按需渲染完整记录，不能据此宣称模型耗时已经降低。

## Past output channel investigation and Codex comparison

Source: [Docs/implementation/core-service/agent-output-channels.md](../../implementation/core-service/agent-output-channels.md). Historical only.

## 为什么看起来很多子 Agent 都失败了

2026-10-21 核对 Circuit Courier 实测任务时，8 个子任务关联的当前 Invocation 都是 `succeeded`。工作结论却不同：两项开发交付和一项后续检查已有支持证据；三项早期检查因缺少快照输入受阻；两项正式检查保留了缺陷或缺少浏览器证据的限制。缺文件问题已在之前修复，历史结论不能被改写为通过。

旧界面混合呈现执行状态、检查结论及中途工具错误，失败检查使用与执行错误相同的红色标识。部分模型把最终报告作为 JSON 文本返回，界面直接将其作为回答显示。执行正常结束时，用户也会读到机器摘要、路径、回执 ID 和快照信息。

| 层次 | 含义 | 示例 |
| --- | --- | --- |
| Invocation 执行 | 本次调用是否正常返回 | 超时、Provider 错误、取消、成功结束 |
| 交付或验证报告 | 工作是否符合要求 | `ready`、`passed`、发现缺陷的 `failed`、缺证据的 `blocked` |
| 协调与最终验收 | 主 Agent 或服务是否接受结果 | 待接受、已接受、正式验证未收集、证据失效 |

成功提交受阻报告不等于执行崩溃，也不等于质量通过。主 Agent 仍需决定修复代码、补齐证据、协调环境或说明限制。

## 为什么上一版仍然只有信息

上一版只加入可选 `user_answer` 和两个阅读视图，没有建立“子任务结束时必须有可读结果”的发布规则。2026-10-21 再次只读核对开发数据库：8 条当前子调用均生成于当天上午 09:16—10:12，早于此次输出通道改动，保存的报告都没有 `user_answer`。因此当前界面空白首先是旧记录的展示问题，不能据此断言新模型已经漏答；但可选字段也确实不能保证新任务始终生成回答。

## Codex 源码对照

核对 `openai/codex` 提交 `d138398cef7d49e46fe33f1d0ddbd2ca0ed16aa4`（2026-10-21 获取），没有直接引入其代码或 SDK：

- [消息与协作活动类型](https://github.com/openai/codex/blob/d138398cef7d49e46fe33f1d0ddbd2ca0ed16aa4/codex-rs/protocol/src/items.rs)分别包含普通 Agent 消息、协作工具调用和子 Agent 活动。用户阅读的回答有独立的消息表示。
- [终态派生](https://github.com/openai/codex/blob/d138398cef7d49e46fe33f1d0ddbd2ca0ed16aa4/codex-rs/core/src/agent/status.rs)把正常完成与最终消息关联；终态包含错误时派生错误状态，不把所有终止都当作成功。
- [完成通知](https://github.com/openai/codex/blob/d138398cef7d49e46fe33f1d0ddbd2ca0ed16aa4/codex-rs/core/src/agent/control/completion.rs)在运行时捕获终态后，独立发出子 Agent 完成活动，并向父 Agent 排队投递结果通信。
- [等待工具](https://github.com/openai/codex/blob/d138398cef7d49e46fe33f1d0ddbd2ca0ed16aa4/codex-rs/core/src/tools/handlers/multi_agents/wait.rs)订阅子任务状态，将结构化状态返回调用方，而不是让用户从内部协作 JSON 中猜测工作是否结束。

借鉴的是“可读消息、运行状态、协作结果分别建模和投递”。源码并不能证明 Codex 强制模型生成两份独立长报告，也不能保证任何模型永不漏答。ZeekAgent 仍需自己的机器证据报告、质量门禁和原子发布保障。

## Past output channel regression results

Source: [Docs/implementation/core-service/agent-output-channels.md](../../implementation/core-service/agent-output-channels.md). Historical only.

## 验证与性能边界

上一版的 83 项后端、707 项客户端全量及 30 项界面补修记录仍保留在对应提交。本轮先复现非空字段未强制、没有发布可读消息、旧记录没有结果说明，以及原生解析器造成重复生成，再修复。

- 首轮后端相关 119 项通过：包含模型完成 Schema、原子发布与回滚、幂等重试、原生单调用分析、格式修复、恢复、回执、权限和执行 Journal/API。
- 客户端相关 37 项通过，TypeScript、中文文案、格式及 7 个改动后端模块的类型检查通过。
- 上述自动回归使用模拟 Provider；真实模型和界面验证另行记录，不把自动回归当作在线生成成功。

补充定向检查包括 46 项分析、固定快照、Workflow 范围和验证恢复用例；失败的两个分析端到端用例修复文件环境准备后单独复验通过。随后文件工具与读取权限 16 项、回答通道及交接回执 20 项、精简视图与事件及调度恢复 34 项通过，数字包含交叉回归，不作为独立用例相加。新增模块和文件环境补修的类型检查、Ruff、客户端构建均通过。未重复全量套件。

历史实测见[归档记录](retired-current-sections-2026-10-28.md)，当前验收要求见[验证方法](../../verification/README.md)。

## Past development artifact cleanup

Source: [Docs/guides/development-artifacts.md](../../guides/development-artifacts.md). Historical only.

## 2026-10-12 归档记录

归档前，各下列位置已被忽略；`git ls-files -ci --exclude-standard` 没有返回已跟踪的忽略文件。本次归档 2,028 个文件，共 81,254,840 字节，逐文件核对 SHA-256；本机清单为 `.dev/shared/artifact-moves-2026-10-12.json`。

| 原位置 | 归档内容 | 当前位置 |
|---|---|---|
| `CoreService/.tools/` 顶层 | 日志、JUnit、审计 JSON | `.dev/core-service/{logs,reports}/imported/tools/` |
| `CoreService/.tmp/` 顶层及已确认的验证子目录 | 日志、结果清单、JUnit | `.dev/core-service/{logs,reports}/imported/tmp/`，保留原任务名 |
| `StudioClient/.validation/` 顶层 | 构建和验收日志 | `.dev/studio-client/logs/imported/validation/` |
| `StudioClient/.validation/s67-audit/`、`evidence/` | 本机验收截图 | `.dev/studio-client/screenshots/imported/` |
| `StudioClient/.tmp/` | 临时日志 | `.dev/studio-client/logs/imported/tmp/` |
| `StudioClient/` 顶层两份 cleanup 日志 | 上轮构建及打包检查 | `.dev/studio-client/logs/imported/root/` |

原目录中工具链、安装环境、构建缓存、历史测试实例及用途未确认的文件保持原位。其中 `.tools/wheel-base-requirements.txt` 是环境构建输入；不把它当日志移动。正式文档和视觉回归基线仍提交 Git。

## 开发命令

以下命令在仓库根目录执行。先建父目录再启动验证；`pytest --basetemp` 会清理指定临时目录，所以它只能指向本次任务专用的 `tmp` 子目录，不能指向日志或 profile。

```powershell
New-Item -ItemType Directory -Force .dev/core-service/reports/local-check,.dev/core-service/tmp | Out-Null
$previousGitCeiling = $env:GIT_CEILING_DIRECTORIES
$env:GIT_CEILING_DIRECTORIES = (Resolve-Path .dev).Path
Push-Location CoreService
try {
    .venv/Scripts/python.exe -m pytest tests/configuration/test_current_formats.py `
        --basetemp=../.dev/core-service/tmp/current-formats `
        --junitxml=../.dev/core-service/reports/local-check/result.xml `
        *> ../.dev/core-service/reports/local-check/pytest.log
    if ($LASTEXITCODE -ne 0) { throw "CoreService verification failed; inspect the report." }
} finally {
    Pop-Location
    $env:GIT_CEILING_DIRECTORIES = $previousGitCeiling
}
```

需要完整回归时按文件分批运行，保留用例身份和每组退出码。仅重跑失败、初始化未成功或修改涉及的用例，不重复执行已通过的全量。

大量重复创建完整应用的 API 测试宜使用新进程分批，避免长时间测试进程的夹具内存累计拖慢后续用例。2026-10-12 全量验收采用每批不超过 50 项，这是当时的执行策略，不是永久产品限制。完整验收以固定收集清单核对所有唯一用例的最终结果；中断后，只接续未报告结果的用例，保留已有日志、JUnit及接续边界记录。

涉及真实文件扫描、Git／ripgrep忽略规则的测试，夹具不能放在仓库的`.dev/`下：祖先`.gitignore`可能令测试文件整体被忽略，`GIT_CEILING_DIRECTORIES`也不控制所有扫描器。此类用例使用系统临时目录下按任务新建的独立子目录（例如`$env:TEMP/zeek-storage-check-<唯一标识>`）作为`--basetemp`，报告仍写回`.dev/`。遇到默认`pytest-of-*`目录权限问题时也可使用这个方式，不修改系统临时目录权限。测试结束只清理本次明确创建且已核对路径的子目录。

这里仅为测试进程设置 Git 搜索边界，避免 `.dev` 内普通夹具目录被识别成外层 ZeekAgent 仓库；测试自行创建的 Git 仓库仍正常识别。省略 `--basetemp`、使用系统临时目录时通常无需此设置。

桌面验证使用独立 profile，同时隔离用户级配置发现：

```powershell
$profilePath = Join-Path (Get-Location) '.dev/studio-client/profiles/manual'
New-Item -ItemType Directory -Force $profilePath | Out-Null
$env:STUDIO_PROFILE_DIR = (Resolve-Path $profilePath).Path
$env:ZEEK_USER_HOME = Join-Path $profilePath 'user-home'
Push-Location StudioClient
try { npm run desktop:dev } finally { Pop-Location }
```

该 profile 的日志位于 `logs/`，服务数据位于 `core-dev/`（debug）或 `core/`（release），连接配置也归该实例。测试完成后按需要关闭终端或清除这两个环境变量。正式用户的 AppData 数据和崩溃日志保持原位；不要通过修改正式默认路径整理开发记录。

## 检查 Git 排除

```powershell
git check-ignore -v .dev/core-service/reports/local-check/result.xml
git ls-files -- .dev
git ls-files -ci --exclude-standard
```

第一条应显示根忽略规则；后两条应为空。不要使用 `git add -f` 提交原始日志、真实用户数据或本机配置。正式文档只记录必要结论和可复现命令，原始证据留在 `.dev`；需要长期共享的、经过检查的测试 fixture 应放在所属项目的测试目录。

## Retired mode interface removal inventory

Historical removal inventory from `Docs/reference/api/single-execution.md`; current fields are defined by the machine contract.

## 2026-10-23 上下文契约调整

`ContextSettings` 删除 `recent_turns` 和 `fact_boundary_turns`；公开修改请求拒绝这两个旧字段，已保存配置与冻结快照在读取时忽略退休字段。新增 `ModelProfile.context_window_kind`，默认 `shared`，只有明确独立输入容量才使用 `input`。`SessionContextWindow` 新增输入容量、误差余量、预计增长、整理建议和窗口类型；整理点与物理容量分开，不表示账单或任务额度。本次不变更数据库表结构。详见[实现说明](../../implementation/core-service/context-compression.md)及生成字段目录。

## 删除的操作

| 旧操作 | 处理 |
|---|---|
| `POST /api/v1/runs/{run_id}/switch-mode` | 删除 |
| `GET /api/v1/runs/{run_id}/mode-switch` | 删除 |
| `/build` 命令 | 从命令类型、目录与执行器删除 |

继续原任务使用原有检查点继续入口；重新执行仍是另一种操作。不存在通过模式切换恢复任务的路径。

## 删除的字段和模型

| 资源/请求 | 删除字段 |
|---|---|
| 会话、会话创建/修改、首条消息创建 | `mode` |
| 回合创建、回合重新执行、运行 | `mode` |
| 运行 | `handoff_source_run_id` |
| 主 Agent 定义 | `collaboration_mode` |
| 服务设置、设置修改、工作区配置修改 | `default_agent` |
| 开发目标 | `mode` |
| 内部冻结配置 | `mode`、`collaboration_mode`、`handoff_source_run_id`、`handoff_context` |

`RunModeSwitch`、`ModeSwitch` 模型删除。旧字段不是弃用别名，严格请求模型将其当作额外字段拒绝。

`execution_mode` 保留：它指定 `trusted_local` 或 `isolated` 执行环境。`agent_ref` 保留在工作流节点和任务来源等确实需要引用 Agent 的地方，不构成会话模式选择。
