# CoreService 实施记录

[返回文档总索引](../README.md) · [任务清单](task-list.md)

本文件按重要改动记录实现范围、验证、限制和提交标题。提交短哈希在后续记录中补充；本条记录与对应改动同次提交，可用标题在仓库 Git 历史中定位。

## 2026-09-06 · I00 实施启动

- 用户明确要求开始编码、先列任务清单、重要改动完成后记录并提交；不再沿用设计阶段的待实现授权状态。
- 建立 I00–I27 清单，覆盖既有 V1 功能、API/模型契约及跨平台交付；V2 与客户端边界保持既定决定。
- 所有新文件限定在 `CoreService/`。当前仓库提交基线为 `8b526a7`，启动时工作区干净。
- 已核对目录、技术栈、已确认决策与需求分组；正在按模块读取完整规格和核验实际依赖。
- 验证：本次只新增实施文档与导航，不运行应用测试。
- 提交标题：`docs(core): record implementation plan and authorization`。

后续状态以任务勾选和实际验证结果为准，不能由“接口已设计”推断“服务已实现”。

## 2026-09-06 · I01 工程与框架依赖

- I00 提交：`c0897ff`。
- 建立 Python 3.12、uv/setuptools 包、精确依赖锁、类型标记和 ruff/mypy/pytest 配置；本地辅助工具与缓存留在被忽略的 CoreService 目录内。
- 核对两个 LangChain MCP 来源，并以实际包验证嵌套图 v3 流、Saver/Store 同库重开、interrupt 恢复、新 MCPAdapter 工具调用及受限 JSONLogic；没有引入 Deep Agents。
- 验证：`pytest tests/compatibility -q` 4 项通过，ruff/mypy/锁一致性/构建通过。只运行新增的兼容测试集合，没有额外运行全量套件。
- 限制：当前是工程基础，尚无业务 HTTP 接口；外部服务、其他操作系统和 OAuth 等验证未完成，详见 [依赖验证记录](dependency-validation.md)。
- 提交标题：`build(core): establish pinned Python and LangGraph foundation`。

## 2026-09-06 · I02 可启动服务与本机协议边界

- I01 提交：`d3b5cc4`。
- 增加 `zeekagent` / `python -m zeekagent` 启动入口，默认回环端口 8765；环境变量与命令行配置、用户数据目录、lifespan 管理的 SQLAlchemy/Saver/Store 独立连接和 WAL 初始化已接通。
- 实现 `getHealth`、`getCapabilities`，响应按设计 schema 校验；另提供运维 `/readyz` 和仅包含当前实现的 `/openapi.json`。没有为未实现业务注册占位成功接口；未开启 Swagger/ReDoc UI。
- 检查实际连接来源、Host、精确浏览器 Origin，禁用代理头信任；提供受限 CORS、请求 ID、统一错误、JSON 大小上限及重复键/非有限数值拒绝。校验失败和内部错误不回显请求敏感值。
- 验证：新增 26 项 API/配置场景。首次运行中的断言问题修正后仅重跑对应集合；内部 500 错误缺少 CORS 的问题先用测试复现，再修复并定向复测。相关场景现均通过；ruff/mypy、锁定环境同步及两个 CLI 入口验证通过。
- 本轮只运行受影响 API 测试及修复集合，未重复兼容测试或全量套件。已知依赖警告为 Starlette 对 AnyIO 旧别名的弃用提示，未影响当前结果。
- 限制：尚无业务迁移、资源写入、运行队列或模型执行；能力数组据实保持为空。HTTP 请求体当前只开放 JSON，文件上传随产物接口接入。单数据目录实例锁和业务事务随 I03 实现。
- 提交标题：`feat(core): add local FastAPI service and transport boundaries`。

## 2026-09-06 · I03 持久化基础与迁移

- I02 提交：`fae3377`。
- 增加应用独有的 Alembic `0001_foundation` 迁移及 `zeek_schema_version`，不手工建框架表。迁移放在 Python 包内，确保 wheel 安装后可定位；这是对原顶层 migrations 目录规划的打包调整。
- 增加 `filelock 3.32.5` 作为原生跨进程锁的薄集成；同数据目录仅一个服务实例，关闭后释放。未自行编写平台锁实现。依据：[filelock](https://py-filelock.readthedocs.io/en/latest/)、[Alembic 连接共享](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)。
- 应用/框架升级前使用 SQLite backup API 生成包含 WAL 内容的一致备份与 SHA-256 清单；成功初始化后保留最近配置数量的自有备份，不清理无关文件。不自动降级数据库，不将备份生成等同完整恢复接口。
- 业务写事务使用 `BEGIN IMMEDIATE`；提供资源版本 CAS、按方法/路径/幂等键去重、请求体与语义头摘要、事务内事件及提交后通知。事件 sequence 删除后不复用，epoch 跨普通重启保持。
- 增加独立的分页快照缓存表；首次查询固定有序内容和页大小，游标绑定查询摘要，默认 900 秒到期，返回 410 后重新查询。事务中清理过期缓存，原始业务记录不随快照过期删除。
- 验证：19 项持久化测试通过；因共享连接/启动路径与跨模块改动，在本次提交准备阶段仅运行一次完整套件，49 项通过。ruff/mypy、wheel 构建通过；将 wheel 独立安装到临时目录后，从安装包实际运行迁移及框架存储初始化，验证通过，临时目录已清理。
- 限制：具体工作区/会话仓储由 I04 接入；事件订阅、运行恢复和完整备份恢复接口由后续任务承接。本轮没有新增公共业务操作数量。
- 提交标题：`feat(core): add transactional storage and safe database upgrades`。

## 2026-09-06 · I04 工作区、会话与原始历史

- I03 提交：`60a566f`。
- 增加 `0002_conversations` 迁移，保存工作区、会话、轮次、原始消息、消息不可变版本和会话消息视图；FTS5 仅为检索投影，不代替原始消息。
- 接入工作区/会话创建、列表、读取、版本化修改，支持无工作区会话、归档过滤、明确清空 nullable 字段及稳定分页。目录注册的只读准备在写事务外完成；幂等重放不会再次依赖源目录仍然存在。
- 接入轮次/消息读回、历史分页、按角色/调用过滤及中文/英文关键词搜索；中英文直接相邻时分别规范化，查询中的逻辑字样按关键词处理，SQL 值全部参数绑定。
- 当前提供 15 个设计内操作、11 条路径。运行时 OpenAPI 与能力目录一致，必需幂等/版本头有明确描述；另保留就绪和 OpenAPI 运维入口。发起运行接口随 I05 接入，没有用虚构 Run ID 返回成功。
- 验证：新增 19 项资源与历史场景。设计 schema 检查先发现并复现公开摘要缺少 `sha256:` 前缀、FastAPI 子路由未进入能力目录的问题，修复后只重跑对应失败集合；内部幂等摘要格式保持兼容。
- 提交前因跨资源、共享摘要与事务准备路径改动，运行一次完整套件，68 项通过；ruff/mypy、运行时 OpenAPI 标准校验通过。当前最大源文件 386 行。
- 限制：工作副本、实际模型执行、子 Agent、分叉、压缩、生态管理和工作流仍按后续清单实现；当前会话配置可保存模型引用，但执行前的 Provider 能力解析尚未接入。
- 提交标题：`feat(core): persist workspaces sessions and searchable history`。

## 2026-09-06 · I05a 持久事件补发基础

- I04 提交：`37d5b01`。
- 增加按服务/会话/Run 范围读取的有界事件日志，游标固定 epoch、序号和过滤范围并校验 HMAC；签名材料为内部游标元数据，与客户端认证及 Provider 凭据无关。
- 普通重启保留游标有效性；保留清理后保存下界，SQLite 自增上界在全部事件删除后仍有效。过期返回 410 和对应恢复链接，篡改/跨过滤范围使用返回 400。
- 读取事务在发送网络数据前结束，每批最多 128 条；提交后通知采用广播事件，避免多个消费者相互清除唤醒。保留清理只删除连续前缀，心跳不消耗业务序号。
- 复用 FastAPI 的公开 `format_sse_event` 与 `EventSourceResponse`，仅增加发送超时和生成器关闭。慢发送由 Starlette 归类为客户端断开；头已发送后只关闭流，不伪装 HTTP 错误正文。
- 验证：事件日志及受影响事务测试 28 项通过；3 项 SSE 传输场景通过，首次发现 Starlette 将发送超时转换为 `ClientDisconnect` 后修正断言，仅重跑失败项。ruff/mypy 通过。本次仅运行相关集合，未重复完整套件。
- 限制：本次为 I05 的可独立提交部分，未增加 HTTP 操作；首次订阅和自动重连优先级已通过 grilling 提出 Q36/Q37，等待确认后接入路由，运行队列继续实现。
- 提交标题：`feat(core): add durable event replay and bounded SSE transport`。

## 2026-09-06 · I05b 持久运行队列与输入控制

- I05a 提交：`ab45cff`。
- 增加 `0003_runs` 迁移，保存独立 Graph Thread、不可变 Run 配置、运行队列、输入和问题；数据库唯一槽保证同会话串行，不同会话可同时领取。
- Turn、原始用户消息、queued Run 和创建事件同事务接受，幂等重放不重复产生历史；配置在接受时冻结，会话之后修改默认模式/模型不改变已接受 Run。
- 实现取消、终态防迟到回调、等待期间保留槽、未领取取消不夺取其他 Run 的槽，以及中断 worker 的保守恢复标记。已保存队列可在普通重启后领取。
- 引导先保存 pending，在执行边界一次应用并递增代次；答案须匹配同代次未解决问题及输入 schema，不单独递增目标代次。重复请求重放原接受结果；原始历史保留输入来源。
- 验证：新增 12 项运行场景；取消后遗留 pending 输入先用测试复现，再修复为同事务拒绝并清空。提交准备阶段因共享历史表和迁移改动运行一次完整套件，96 项通过；ruff/mypy 通过。
- 限制：本次为业务运行控制，后台实际执行器与 HTTP 接口继续接入；自动恢复可确认安全任务需要 I06/I08 的 checkpoint/Operation 核对，当前中断活动 worker 保守进入 recovery_required，待审状态保持待审。
- 提交标题：`feat(core): persist run scheduling and safe-boundary inputs`。

## 2026-09-06 · I07a 凭据与模型执行前置

- I05b 提交：`f8d8bac`。为接通真实模型执行，先实现 I07 的凭据依赖，再组合队列与内层 Agent；这不减少 I05/I06 的待办范围。
- 增加 `0004_credentials`，提供凭据创建、读取元数据、版本化撤销三个 API，当前运行时 OpenAPI 共 18 个操作、13 条路径。
- 只支持环境引用或系统钥匙环：钥匙环使用明确的系统后端，Fernet 认证加密 DB payload 并绑定凭据 ID、用途和工作区；OAuth payload 同样加密。原主密钥不可读时拒绝创建替代密钥。
- 环境变量实时解析，不把值保存进 DB、幂等响应或事件；撤销只撤销服务引用，不删除宿主变量。秘密输入使用 SecretStr/writeOnly，公开读取和错误不回显秘密。
- 增加只读幂等重放查询，确保重复凭据导入可直接返回原接受结果，不再次依赖系统钥匙环；新导入的秘密摘要参与请求一致性检查，实际值不进入幂等记录。
- 验证：新增 12 项凭据/API 场景通过；受影响事务、迁移及基础 API 的 45 项回归通过。ruff/mypy、运行时 OpenAPI 标准验证通过。本批只运行相关集合，没有再次运行完整套件。
- 限制：系统钥匙环行为通过注入的测试 Vault 验证协议及失败边界，尚未写入真实系统钥匙环或完成三平台集成验收；没有引入明文/口令备选。Provider 配置、发现/测试、模型流和 OAuth 授权流程继续实现。
- 提交标题：`feat(core): add scoped encrypted credentials and environment references`。

## 2026-09-06 · I05c SSE HTTP 与恢复快照

- I07a 提交：`6289081`。
- 按用户确认的 D36/D37 接入事件订阅：无游标时 Run 回放、服务/会话实时；非空 Last-Event-ID 优先，不要求它与初始 URL after 相等，无效选中游标不回退。人工文档、运行契约、模块化 OpenAPI 与分发 JSON 同步。
- 增加 Run 读回、轮次 Run 列表和一致业务快照。快照中的消息为会话原始视图，超出首批时提供冻结分页；业务事件游标与快照同事务捕获，checkpoint 核对状态单独标记。
- 将保留清理放进服务拥有的维护任务，SSE 按批读取并在网络发送前释放连接；批量、心跳、发送超时和清理间隔可配置。
- 实测当前 FastAPI 对声明为 EventSourceResponse 的端点会进入生成器处理路径；本实现显式返回原生 SSE 编码响应，避免对 coroutine 重复包装，同时保留发头前错误校验。
- 断连时 SQLAlchemy 连接未归还的警告已用严格回收检查复现；增加 AnyIO CancelScope 保护有界读取与连接关闭，网络发送和等待不在保护范围。AnyIO 原本已在锁中，现显式列为直接依赖，版本仍为 4.15.1。
- 验证：新增 15 项 HTTP/SSE/快照场景；修复后按失败项复测。因本批涉及 lifespan、取消、共享历史读取及分页，提交前运行一次完整套件，123 项通过，无连接回收警告；ruff/mypy、设计两种 OpenAPI 与运行时规范校验通过。当前实际提供 22 个操作、17 条路径。
- 限制：Run 主动发起与实际模型/工具执行继续接入；问题/输入恢复扩展 D38 已获确认，将在下一独立变更加入快照和只读分页。审批与调用快照随其真实业务写入模块接入，不宣称本批已实现这些执行能力。
- 提交标题：`feat(core): expose reconnectable event streams and run snapshots`。

## 2026-09-06 · I05d 问题与输入恢复

- I05c 提交：`5f897c5`。
- 用户确认 D38，补充 RunQuestion、RunQuestionPage、RunInputPage；RunSnapshot 包含持久问题和完整输入状态，增加两个只读分页操作。它们不依赖 SSE 保留期。
- 明确区分问题 pending、answer_received、answered、superseded、cancelled；输入继续使用原有状态，读回不会再次应用。快照首批与 questions/inputs/message 续页、业务事件游标在同一事务视图捕获。
- 完整设计升级至 `1.0.0-rc.2`：143 个操作、106 条路径、274 个模型。更新模块化 YAML、分发 JSON、字段文档、接口参考、架构决定和总索引；保持既有 122 项需求 ID。
- 验证：新增 5 项恢复场景及受影响的 2 项快照场景，共 7 项通过；ruff/mypy 通过。两种设计规范完全一致，OpenAPI 标准、274 个 schema 和 3 个受影响示例校验通过。运行时规范验证通过，实际提供 24 个操作、19 条路径。
- 本次只运行输入恢复与快照集合，没有重复 I05c 已通过的完整套件。下一步继续 Provider、模型默认值和实际图执行；Q39 已提出，尚未将建议当作已确认选择。
- 提交标题：`feat(core): recover durable run questions and inputs from snapshots`。

## 2026-09-06 · 运行时钟与领取顺序修正

- I05d 提交：`0a0436f`。
- 核对存储契约发现两处边界：状态切换按 UTC 时间差累计预算，系统时钟前跳会虚增运行时间；同会话领取优先按时间排序，时钟后跳可能颠倒 Turn 顺序。分别先写反例并确认失败。
- 增加 `0005_run_clocks`，按进程实例 epoch 保存单调纳秒锚点，累计毫秒与锚点同事务更新；等待状态不计时，重启不能把另一个单调时钟基准或停机时间计入任务。提供实际执行器可定期调用的累计入口。
- 领取时先排除同会话仍有更早 ordinal 的 queued Run，再在不同会话之间选取候选。UTC 时间继续作为展示信息，不改变会话轮次顺序。
- 验证：两个失败反例修复后通过；另验证精确累计、重复采样不重复计费、等待不累计及重启 epoch，加上受影响的运行/迁移回归，合计 20 项通过。ruff/mypy 通过。本次只运行相关集合，未重复完整套件。
- 提交标题：`fix(core): stabilize run timing and queue order across clock changes`。

## 2026-09-06 · I07b 主模型选择与原生协议适配

- 上一提交：`61b21df`。
- 用户确认 D39，补充服务默认模型和完整优先级；配置读取返回具体选择来源，显式 null 跳过会话选择。同步 ServiceSettings/SettingsPatch 与设计规范 `1.0.0-rc.3`，操作/路径/模型数量保持 143/106/274。
- 增加 Provider 与能力声明 DTO、受限 YAML 配置读取和三协议异步模型工厂。原生 SDK 每次发送前经必需授权回调及实时凭据解析，不借用宿主环境中的其他密钥，不自动跟随重定向；撤销对后续请求生效。
- 模型重试复用原生中间件，SDK 重试关闭；权限拒绝即使被 SDK 包装也不会当瞬时连接故障重试。Anthropic 起始输入用量与客户端所有权差异集中在薄适配中，仍使用原生协议转换。
- 验证：新增模型配置 19 项、三协议 10 项行为测试。开发中先复现 YAML 别名展开、环境认证、用量和权限重试边界，再定向修复；本批涉及共享启动配置、领域模型与 SDK 依赖，提交前运行一次完整套件，161 项通过，仅有此前已记录的 4 项依赖警告。
- ruff 源码/测试检查与 mypy 通过；两种设计规范一致，标准校验、274 个 schema 和受影响示例通过。运行时仍为 24 个操作/19 条路径。原始蓝图代码片段的格式未修改。
- 限制：未连接真实 Provider，尚未开放实际发起执行入口；Provider 管理、全量配置、全局并发/预算、fallback、持久模型输出与图运行在后续批次完成。详见[模型适配边界](model-integration.md)。
- 提交标题：`feat(core): add native model adapters and explicit model selection`。

## 2026-09-06 · I05e 接受时冻结有效配置

- I07b 提交：`52dcdfc`。
- 增加运行配置准备器，在短写事务外读取用户/项目配置；同一次读取解析 D39 模型、能力、服务预算与搜索/记忆覆盖，并保存来源摘要。Run 保存的具体配置不受后续文件修改影响。
- 准备后检查 Session version，防止把旧模式/模型与新会话状态混合接受；冲突返回可重试 409，未产生 Turn、消息或 Run。幂等重放优先返回已接受结果，不依赖原配置文件仍然存在。
- 无效或 null 预算对象明确报错，不静默回退为无限额。凭据引用保留为引用，实际秘密不进入配置快照。
- 验证：新增 7 项接受/冻结场景；模型选择及运行队列受影响回归 35 项。首次定向运行修正测试方法名后只复测两个失败项，合计 42 项通过。ruff/mypy 通过。使用 `python -m pytest` 保证定向运行可导入共享测试契约；本批未重复完整套件。
- 本批提供调度器可注入的配置准备器，实际 HTTP 发起运行仍随图执行器接入，不增加占位 API。
- 提交标题：`feat(core): freeze effective model and limits at turn admission`。

## 2026-09-06 · I06a 调用、尝试与输出持久化

- I05e 提交：`15fda7c`。
- 增加 `0006_execution` 迁移与 Invocation/Attempt 资源：同一执行标识重复记账返回原记录，重试建立独立 Attempt。事务内 ordinal 固定派发顺序，避免系统时钟回拨颠倒历史。
- 流文本与 Provider 公开 reasoning 按块分别保存；一批更新生成一版消息，与对应 SSE 增量事件同事务提交。片段标识去重，冲突批次整体回滚；最终版本封存摘要，失败/取消的部分输出保留，旧代次输出标为 superseded。
- 每个实际模型尝试独立保存用量，重复完成不再次累计；未知用量不当作零，未知或混合币种不推定可相加费用。调用状态和 Run 用量投影保持独立，不因迟到输出重启任务。
- 增加 listAttempts/listInvocations/getInvocation，RunSnapshot 包含真实调用及冻结续页。运行时共 27 个操作、22 条路径；设计规范已有这些操作，无需新增协议范围。
- 验证：新增 16 项执行/输出/分页/费用场景。时钟顺序和未知币种费用先确认失败再修复；因迁移、共享消息版本和快照读回均有变化，提交前运行一次完整套件，182 项通过。随后补充费用边界并只复测相关两项，不重复完整套件。ruff/mypy 与运行时 OpenAPI 校验通过。
- 任务清单已勾选 I06a，I06b、I05/I06/I07 整项继续保留未完成；真实后台模型执行、工具及恢复继续接入，不把本批读写基础标为完整 Agent 交付。
- 提交标题：`feat(core): persist execution attempts and streamed message history`。

## 2026-09-06 · I06b 原生图流与模型生命周期适配

- I06a 提交：`ca524d8`。
- 将外层 StateGraph/内层 create_agent 的原生 v3 模型输出映射到已实现的消息与尝试记录；正常协议块按批写入，非流式模型返回的原生 AIMessage 也能投影公开文本/reasoning。只解释框架事件，不重写供应商协议解析器。
- 原生回调负责实际模型尝试与用量，v3 消费负责展示输出。完成回调与最终清理串行，避免取消期间互相封存同一尝试；重复历史投影不当作新的输出。
- 通过原生 awrap_model_call 扩展点管理在途模型 handler；取消先停止并等待这些请求，再关闭图流与业务投影。受控 HTTP 响应测试验证连接释放和部分输出保留，不依赖睡眠长度猜测模型是否已完成。
- 核对 docs-langchain 的 v3/自定义中间件文档及 reference-langchain 的 AsyncGraphRunStream/awrap_model_call，并以已安装版本确认：非流式回退仍可能产生 AIMessage；节点主动抛 CancelledError 会转换为 NodeCancelledError。关闭后的新派发使用明确的服务错误，不能误报成功。
- 验证：三种真实 SDK 协议格式经过外层图、原生 Agent、SQLite Saver 与业务投影的 3 项测试通过；重试、失败部分输出、在途 HTTP 取消、停止后禁止派发及公开 reasoning 共 5 项通过。开发中的失败仅定向复测，ruff/mypy 通过。本批仅运行这 8 项相关组合测试，未重复 I06a 的完整套件。
- 限制：协议响应由本地 MockTransport 提供，未访问外部 Provider；本批仍未开放后台发起运行入口。任务清单中 I06b 保持未完成，继续接入服务队列、上下文、预算和 checkpoint 核对。
- 提交标题：`feat(core): bridge native graph streams with durable model lifecycle`。

## 2026-09-06 · D40 硬预算范围调整

- 上一提交：`59fd78f`。
- 用户选择 V1 只保留用量展示，token／费用硬预算移到 V2。删除 V1 Limits 的 token_budget/cost_budget；配置遇到这些字段明确拒绝，避免接受后却不执行限制。
- 保留用量/费用事实与估算/未知状态、运行时长、并发、工具超时和模型上下文窗口保护。冻结配置测试改用运行时长验证，历史记录不改写为当时已采用 D40。
- 同步架构决定、需求矩阵、任务清单、字段文档和两种 OpenAPI，完整设计升级为 `1.0.0-rc.4`，仍为 143/106/274；运行时仍为 27/22。
- 验证：2 项 V2 字段拒绝、能力读回及 7 项冻结配置场景共 10 项通过；ruff/mypy、两种设计规范一致性/OpenAPI 标准、274 个 schema 及受影响示例检查通过。范围调整仅运行相关集合，未重复完整套件。
- 提交标题：`refactor(core): defer token and cost hard budgets to v2`。

## 2026-09-06 · 输入投影与引导顺序修正

- D40 提交：`7193522`。
- 上下文接入前，分别复现图片引导写入原始历史时丢失 detail，以及系统时钟回拨使两条引导反向生效的问题。
- 图片投影保留请求的 detail；引导复用 Run 已持久保存的 pending_input_ids 接受顺序，不依赖 UTC 或已过期的 SSE 记录，不增加重复排序存储。投影不一致时先要求核对，不能猜测执行顺序。
- 验证：两个失败反例修复后通过，问题/输入恢复及运行控制受影响集合共 23 项通过；ruff/mypy 通过，顺带修正上一批测试函数的格式。仅运行相关集合，未重复完整套件。
- 任务清单同步该修复；后台图执行与上下文集成继续进行。
- 提交标题：`fix(core): preserve steering order and image input detail`。

## 2026-09-06 · I06b 当前运行的模型输入投影

- 上一提交：`a3bfb46`。
- 在同一数据库读取视图中限定 Run 所属轮次及冻结 context_epoch；后续排队消息不提前注入，子调用详情不挤入主上下文，主调用摘要保留。投影使用原生 HumanMessage/AIMessage/ToolMessage，不修改原始历史。
- 未完成/失败/被替代消息、孤立或缺失结果的工具组不当作已完成输入；不补造工具成功结果。工具参数、结构化结果和错误状态按公开记录转换，Provider 特有内容省略时给出来源诊断。
- 图片必须经过明确的 Artifact 解析器，先校验 Vision 能力并保留 detail；缺失解析依赖明确报错。数据库读取逐条受字节上限约束，解析后的图片与总模型输入也受同一可配置投影大小保护，避免引用展开绕过内存限制。
- 验证：13 项轮次隔离、子调用边界、消息状态、工具组、公开 reasoning、图片/大小场景通过。图片展开绕过总量限制先复现，再修复；开发失败仅在本模块定向复测。ruff/mypy 通过，未重复完整套件。
- 限制：完整 Artifact 读取、原生摘要/分层/pin、上下文资源 API 和实际后台执行继续实现；本批未增加 HTTP 操作，也不将字节保护等同已移到 V2 的 token/费用硬预算。
- 提交标题：`feat(core): prepare scoped and compatible model conversation input`。

## 2026-09-06 · I06b 后台对话与运行控制接入

- 上一提交：`34c20ae`。外层 StateGraph、内层原生 create_agent 与 v3 适配已连接服务拥有的后台队列；增加 createTurn、cancelRun、submitRunInput，实际运行时共 30 个操作、23 条路径。
- 接受请求只负责持久入队，客户端关闭不终止执行；同会话按轮次 FIFO，跨会话受全局并发上限控制。引导在安全边界进入新代次，下一轮才采用会话模型/模式更改。
- 在途模型取消先停止并等待原生 handler，再关闭图流和 HTTP 客户端、封存部分输出与尝试。活动时长使用单调时钟，达到上限暂停；关闭服务保存恢复状态，重启领取已持久接受的排队任务。checkpoint 与当前 Run、代次和配置摘要核对后发布确认记录。
- 开发中先复现并修复：busy_action=reject 忽略排队工作；关闭期间监视任务互相等待；暂停任务取消后不释放槽；OpenAPI 合并丢失必需幂等头；配置文件的全局并发未在启动时加载。修复后分别定向复测。
- 全局并发、事件保留与备份限制在服务启动时加载；每轮时长等配置接受时冻结。主运行用 LangSmith 官方 context 明确关闭未配置的远程 tracing，LangSmith 0.12.2 从传递依赖改为直接依赖，锁仍为 146 个包。
- 验证：新增 17 项后台/HTTP 行为场景。因本批修改 lifespan、共享运行控制、配置与原生图集成，提交前运行一次完整套件，226 项通过，仅有 4 项已知依赖警告。ruff 检查/格式和 mypy 通过；两种设计 OpenAPI 一致、标准与 274 个 schema 校验通过，运行时 OpenAPI 也通过。
- 任务清单已勾选 I06b，并更新 README 和模型启动示例。I05/I06/I07 整项保持未完成：当前是无工具的对话图，意图/验证/修复明确记录跳过原因；Provider 管理与项目显式激活、文件/命令、完整上下文及中断恢复等继续实现。协议测试使用原生 SDK 加模拟 HTTP 响应，未向真实 Provider 发送请求。
- 提交标题：`feat(core): run persistent conversations with background graph execution`。

## 2026-09-06 · I07c 配置文件变更协调

- 后台对话提交：`060d3e1`。增加 `0007_configuration_mutations` 与文件变更协调器，先持久保存意图，再原子替换来源文件，最后在同一业务事务中完成资源投影及变更结果。每个文件仅允许一个待核对意图，重复完成返回已保存结果。
- 用原始字节摘要检测来源变化，临时文件写完并刷新后替换；保留已有访问模式，新文件采用私有临时文件权限。只定位用户 `config.yaml` 或工作区 `.zeek/config.yaml`，拒绝链接根和非普通文件，读写均限制 4 MiB。
- OS 写入开始后取消需等待其结束，保留尚未发布的意图供恢复；文件已成为目标内容时不重写。恢复遇到外部编辑转为 conflict，保留外部内容并允许基于新版本重新保存。数据库完成失败回滚投影，原意图仍可重放。
- 验证：10 项配置变更场景、4 项迁移/备份回归通过；ruff/mypy 通过。删除了一个被已有领域验证提前拒绝的重复测试；没有再跑上一批刚完成的全量 226 项测试，因为本批仅新增独立协调器及迁移，既有运行路径尚未接入。
- 本批未增加 HTTP 操作，I07c 已在任务清单勾选。Provider 管理下一步使用该协调器发布来源与启用记录，不能把基础能力视为 Provider CRUD 已完成。
- 提交标题：`feat(core): journal atomic configuration file changes for recovery`。

## 2026-09-06 · I07d Provider 来源管理与显式激活

- 配置协调器提交：`b5941a2`。增加 `0008_providers`，将来源文件投影为稳定 ID、版本化 Provider 与不可变历史版本；提供创建、有效目录、读回、PATCH、删除及声明模型分页，共 6 个操作。运行时现为 36 个操作、26 条路径。
- 用户/项目同名定义按已确认覆盖顺序选择；ID 可明确引用对应来源，显式重命名保持已发现 ID。读取不改写文件，保存使用受控 YAML 和前一批协调器，保留其他配置项；未发布的文件意图不能被普通目录读取抢先当作成功配置。
- 项目文件中 enabled=true 只表示声明，必须经显式 API 启用或启用式创建；批准绑定端点/协议/凭据引用和作用域。后续目标变更使旧批准失效，停用与凭据变更在每次派发前重判；没有发送自动连接测试请求。
- Provider 删除前检查当前默认模型、会话、非终态 Run 与 fallback 引用，历史版本保留。系统钥匙环/环境凭据缺失返回可读诊断，秘密不写入来源文件。
- 先复现并修复两处边界：模型列表改变误使已接受任务失效；ETag 检查后、读取写入基准前的外部编辑可能被旧定义覆盖。现冻结 Provider 稳定身份/模型能力，派发仅重新检查实时执行条件；保存同时核对资源摘要和原始文件字节摘要。
- 验证：新增 18 项 Provider 场景，涵盖 HTTP/CAS、分页、并发创建、故障恢复、作用域激活、引用保护和外部修改。因本批接入 lifespan、共享模型选择与派发权限，提交前运行一次完整套件，254 项通过，仅有 4 项已知依赖警告。ruff/格式/mypy 与两种设计规范一致性、OpenAPI/274 schema 校验均通过。
- 任务清单已勾选 I07d，README 与模型接入文档同步当前接口。I07 整项仍待远端发现、连接测试与 fallback；真实供应商网络、账户及平台联调未进行。
- 提交标题：`feat(core): manage provider sources and explicit workspace activation`。

## 2026-09-06 · I07e 后台 Job 持久基础

- Provider 管理提交：`099ad62`。新增 `0009_jobs`、Job 服务和受限后台派发器；接受记录与事件同事务，按接受 ordinal 领取，每次领取有新的 worker token，迟到完成不能覆盖新尝试。
- 完成前严格校验结果种类及必填结果；重复完成不重复发布状态事件。超时先等待 handler 清理再记录失败，服务关闭等待在途 handler 结束；可重试的安全读取重新排队，结果不确定的动作保留 recovery_required。
- 此基础为模型发现和显式连接测试准备；发现结果的未知能力结构已提出 Q41，尚待用户确认。独立审计通过 docs-langchain/reference-langchain 与已安装 SDK 核实：OpenAI 列表不提供完整能力，Anthropic 能力也可能缺失；不能把未知填为 false 或虚构容量。
- 验证：9 项 Job 场景与 4 项迁移/备份回归通过，Job/JobAccepted/JobEvent 通过设计 schema 校验；ruff/mypy 通过。本批新增独立模块，尚未接入共享应用 lifespan，因此只运行相关集合，未重复上一批 254 项完整套件。
- 任务清单已勾选 I07e；当前实际 API 数量保持 36/26，未开放没有真实处理器的后台执行接口。
- 提交标题：`feat(core): persist background jobs with exclusive dispatch and recovery`。

## 2026-09-06 · I07f 原生备用模型链与模型归属

- 后台 Job 提交：`44a7c47`。复用 ModelFallbackMiddleware 进行顺序模型替换和协议缓存标记清理，外围 handler 门控控制错误边界及图片/工具/结构化输出能力；没有复制原生循环或重新实现供应商协议。
- 在接受时从同一组来源文件冻结备用模型顺序及能力，按具体 Provider 身份和模型去重，不递归展开备用链。原生模型工厂附带本次选定模型的回调元数据；Attempt 与用量记录使用它，不把备用调用记到主模型名下。
- 每个候选统一使用首次请求后三次重试。先复现并修复“全部瞬时失败被终结而非暂停”，以及“本地可重试存储错误会触发另一模型请求”；权限/存储/取消/引导不借备用路径绕过。失败尝试的未知用量继续保留未知。
- Attempt、AttemptEventPayload、UsageEventPayload 增加可空 model_ref，旧记录或非模型尝试可未知；设计升级至 `1.0.0-rc.5`，仍为 143/106/274。运行时操作数量维持 36/26；Q41 的发现结构继续保留待确认。
- 验证：新增 12 项备用链/能力/取消/存储错误场景及 2 项非模型身份校验。因本批修改共享尝试日志、模型配置、原生运行和公开 schema，提交前运行一次完整套件，277 项通过，仅有 4 项已知依赖警告。ruff/格式/mypy、两种 OpenAPI 一致性及全部 schema 校验通过。
- 任务清单勾选 I07f，模型接入与依赖核对文档同步。完整上下文窗口管理、执行线恢复、远端发现/连接测试及真实供应商联调仍由剩余任务承接。
- 提交标题：`feat(core): run native model fallbacks with explicit attempt attribution`。

## 2026-09-06 · I07g 显式聊天连接测试

- 上一提交：`2e66bf0`。接入 POST Provider tests 与 GET Job：通过原生三协议适配执行一次短请求，持久保存有效性、诊断和真实用量；重复幂等请求不重复调用模型，多个模型时要求明确选择。
- Job 执行器与 Run 共用全局模型信号量，客户端断开不取消测试；关闭等待 I/O 收束，结果未知的测试进入 recovery_required，不自动重发。先复现并修复待处理 Job 未被 Provider 删除依赖检查覆盖的问题。
- 本批已支持聊天测试；embedding 明确返回依赖未就绪，后续随 I16 接入。模型测试不使用重试/fallback，也不改写模型能力声明。
- 用户本轮明确接受 Q41，已记录 D41 并更新任务清单：发现数据允许未知能力，执行配置继续严格校验；独立发现结构及其 API 变更在下一批完成。
- 验证：新增 11 项协议/幂等/诊断/生命周期/并发/依赖场景。因修改共享 lifespan 和全局并发，提交前运行一次完整套件，288 项通过；ruff/mypy、运行时 OpenAPI 校验通过。当前实现 38 个操作、28 条路径；未进行真实供应商联调。
- 提交标题：`feat(core): execute durable provider connection probes`。

## 2026-09-06 · I07h D41 模型发现与独立缓存

- 上一提交：`740a073`。落实 D41：新增 DiscoveredModel，未知上下文/能力为 null，端点明确的 false 保留；ModelProfile 继续严格作为执行配置，发现不改写 config.yaml，也不自动启用模型。
- 使用官方 OpenAI/Anthropic SDK 的列表与分页，提取其公开字段；共用经过回归的受控 SDK 客户端，实时重判端点、启用状态和凭据。限制 GET 模型列表路径、不跟随重定向、累计响应字节和重复分页；编码响应明确拒绝，防止解压绕过上限。
- 增加 `0010_discoveries`。Job 结果与缓存同事务发布，失败保留旧缓存，旧 Job 迟到不覆盖更新的发现；缓存绑定目标与作用域，读取只组合声明/缓存，同名声明优先。
- 设计升级到 1.0.0-rc.6，增加 1 个模型，维持 143 个操作、106 条路径；总 schema 为 275。模型目录及发现结果的字段文档、索引、两种 OpenAPI 和架构同步。运行时增加发现操作，现为 39 个操作、29 条路径。
- 验证：新增 11 项发现、未知值、分页、边界与缓存事务场景。因提取共享 SDK 客户端并修改 Job 结果发布和公开结构，提交前运行一次完整套件，299 项通过；ruff/mypy、模块化与单文件 OpenAPI 一致性、标准及 275 schema 校验通过。供应商响应由 MockTransport 提供，未进行真实账户联调。
- 任务清单勾选 I07h。I07 整项仍保留未完成，embedding 等剩余执行适配继续承接，后续权限、工具、记忆及工作流任务继续按清单推进。
- 提交标题：`feat(core): discover provider models without guessing capabilities`。

## 2026-09-06 · I15a 附件存储与原生图片输入

- 上一提交：`f043099`。新增 `0011_artifacts`、按 SHA-256 存储的原子 blob 与不可变元数据，发布事务同时记录幂等响应和 artifact.created。上传严格检查 multipart 字段与请求总大小，识别图片签名/UTF-8 文本；不透明导入包不解析执行。
- 新增上传、元数据、单区间下载和运行引用分页四个接口，运行时达到 43 个操作、33 条路径。下载与模型读取校验摘要/长度，文件名不参与存储路径；缺失/损坏返回明确错误。
- 图片加载接入真实后台图与三协议原生适配，投影总大小、视觉/MIME 能力和备用模型兼容性在请求前执行。测试发现标准图片转换丢失 detail，采用原生支持的 image_url 形式保留 OpenAI 参数，Anthropic 由原生集成转换。
- 用户已确认 Q42/Q43，记录 D42/D43：embedding 期望维度与可选请求参数分开，embedding 测试使用独立配置且禁止 model_ref。适配器与对应机器契约在下一批实现。
- 验证：新增 20 项附件/协议/兼容性场景；受影响集合 32 项通过。因改动共享请求中间件、运行上下文和迁移，提交前完整回归一次，319 项通过，4 项已知依赖警告。ruff/格式/mypy、275 schema 与两种设计 OpenAPI 一致性、运行时 OpenAPI 标准校验通过。模型响应为 MockTransport，未宣称真实供应商联调。
- 清单勾选 I15a，增加[附件交付说明](artifacts.md)。I15 整项继续保留未完成，导出/Gist、生成产物和保留依赖后续承接。
- 提交标题：`feat(core): persist artifacts and execute native image inputs`。

## 2026-09-06 · I07i 独立 embedding 与 D42/D43

- 上一提交：`c8ea6e6`。复用 OpenAIEmbeddings 与官方 SDK raw response，独立配置端点/模型/凭据，原始文本与 float 编码；不引入 Deep Agents、第三方 tokenizer 或自建向量算法。
- D42 的 request_dimensions 仅显式配置时发送，必须等于 dimensions；响应在 SDK 类型转换前校验输入数量、顺序索引、向量宽度和有限数值，拒绝布尔坐标。SDK 返回的 input/total usage 旁路记录，缺失保持未知，不猜费用。
- D43 embedding 测试无需聊天 Profile，禁止 model_ref；接入现有持久 Job/共享并发、幂等和停机核对。实时复核 embedding 目标与独立凭据，仅允许指定 POST /embeddings，不跟随重定向或自动重试；响应有累计字节上限。
- 设计升级至 `1.0.0-rc.7`，143 操作/106 路径/275 schema 数量不变；模块化与单文件规范、数据模型说明、模型接入文档、索引和任务清单同步。运行时仍为 43 操作/33 路径。
- 验证：新增 15 项 embedding 测试，覆盖三个父聊天协议、维度参数、非法向量、未知用量、独立实时凭据、目标变更、响应限额、失败无重试和模型选择拒绝。因修改共享客户端/策略/Provider schema/lifespan，提交前完整回归一次，334 项通过，4 项已知依赖警告；ruff/格式/mypy、两种 OpenAPI 一致性与 schema 校验通过。未调用真实供应商。
- 清单勾选 I07i，I16 的记忆事实/索引、自动提取和上下文注入继续实施。Q44 已向用户提出记忆 embedding Provider 选择规则，CRUD/关键词不依赖该答复，可继续推进。
- 提交标题：`feat(core): execute independent native embedding probes`。

## 2026-09-06 · I16a 官方 Store 记忆与关键词恢复

- 上一提交：`5ac8e42`。新增 `0012_memories`，通过官方 Store 公共异步方法保存唯一事实；稳定 user_id 与用户/项目 namespace 持久化，API 时间/版本存在 value，避免原生替换写入重置创建时间。
- 接入手动创建、读取、CAS 修改、删除和关键词搜索五个 HTTP 操作。作用域按已定规则推导，原生 Store 值、永久保留标记、来源与置信度可读回；不以自动提取开关限制手工写入。
- 业务意图 → Store → 索引/事件/幂等完成，跨连接不持业务写锁。失败意图按同 key 重放，启动可恢复；删除先写 suppression，Store 删除失败也立即排除旧事实。先复现并修复空来源摘要误匹配无关记忆的问题。
- FTS5 复用中英文规范化分词，仅召回 key，结果重新读取 Store 并检查 active/未完成意图/抑制。关键词投影可以重建；缺失 Store 事实不伪装成索引命中。内部冻结分页仍尊重后续显式删除。
- Q44 语义索引 Provider 和 Q45 列表 HTTP 默认范围仍待答复，没有擅自采用默认选项。自动提取、语义索引、列表 HTTP 及上下文注入继续保留未完成，见[记忆交付边界](memories.md)。
- 验证：新增 16 项记忆行为/故障场景，包括真实 Store 写入前后中断、重启恢复、删除失败抑制、CAS 竞态、中文检索和索引重建。因共享 lifespan 与数据库迁移，本批完整回归一次，350 项通过，4 项已知依赖警告；ruff/格式/mypy、设计一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 48 操作/36 路径。
- 清单勾选 I16a，I16 整项继续保留未完成；未进行外部 embedding 调用。
- 提交标题：`feat(core): persist native memories with recoverable keyword indexing`。

## 2026-09-06 · I08a 操作台账与未知结果核对

- 上一提交：`5c56080`。新增 `0013_operations`、强类型 Operation/ExecutionContext、稳定所有者/逻辑键、规范化参数摘要及执行尝试身份。同身份变更参数拒绝，已确认结果幂等重读，unknown 不允许直接重复派发。
- 接入运行操作分页、单操作读取、结果核对三个 HTTP 操作。核对同时验证 ETag/正文版本、摘要和真实证据 Artifact，保存不可变核对记录与 retention pins；核对不自动执行、恢复任务或授予权限。
- 启动先检查 running 与已有 unknown 操作，再启动 Run/Job 调度器。未知副作用的任务进入 recovery_required，覆盖 Job 的普通 restart 策略；先复现并修复“已经记录 unknown 的 Job 在重启时被重新排队”的漏洞。
- 该台账仅供受控执行器记录状态，不是权限服务。审批/Grant、真实工具执行、原生 interrupt 恢复继续承接；Q46 权限配置与 Q47 大范围删除标准待答复。审计还确认 ApprovalEvent 的 Job 所有者空值契约需在审批批次修正，不需用户再次决定。
- 验证：新增 11 项操作身份、结果幂等、证据核对、旧尝试和 Run/Job 恢复场景。因共享 lifespan、迁移和调度恢复，本批完整回归一次，361 项通过，4 项已知依赖警告；ruff/格式/mypy、两种设计规范一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 51 个操作、39 条路径。
- 清单勾选 I08a，增加[台账边界说明](operations.md)，I08 整项仍未完成。
- 提交标题：`feat(core): journal operations and reconcile unknown effects`。

## 2026-09-06 · I22a 工作流草案解析与格式转换

- 上一提交：`192d616`。新增五类 V1 节点、Binding、错误策略、循环和 WorkflowDocument 严格结构模型；JSON/YAML 中 code 节点返回专门的 V1/V2 诊断。
- 接入 graph/JSON 与 YAML 草案互转，保留 display、用户 schema、声明字段和依赖。结果明确 requires_confirmation，不创建 Run/Job/WorkflowVersion，也不生成占位 compiled digest；conversation 推断返回明确依赖未就绪。
- YAML 拒绝重复键、别名、构造标签、日期对象与非有限数。工作线程解析前扫描深度与结构预算，两个限制可用环境变量配置；转换响应同时受字节上限保护。未使用来源字段给出可见诊断。
- 先复现并修复布尔 false 被 Literal[0] 当循环初值 0 接受的问题。JSON Schema 检查仅为元语法，图语义/资源/权限尚未完整校验，不能称为可执行版本。
- 根据 docs-langchain/reference-langchain 与已安装库核验，已提出 Q48–Q53：条件语言、join、初始 State、循环 reducer、state_writes 和 Schema 子集，均待用户答复；Q44–Q47 也仍待答复，统一记录在[决策文档](../architecture/architecture-decisions.md#待确认的实施语义q44q53)。
- 验证：新增 22 项转换、五类节点、危险 YAML、幂等、结构限额、错误诊断和解析期间健康响应场景。因共享 AppSettings/lifespan 与新增复杂公开结构，本批完整回归一次，383 项通过，4 项已知依赖警告；ruff/格式/mypy、两种规范一致性/275 schema、运行时 OpenAPI 校验通过。运行时为 52 个操作、40 条路径。
- 清单勾选 I22a，增加[草案转换说明](workflow-conversion.md)，I22–I24 完整验证/编译/执行仍未完成。
- 提交标题：`feat(core): parse and convert declarative workflow drafts`。

## 2026-09-06 · D44–D53 确认与 I16b 记忆列表

- 上一提交：`ce63adb`。记录本轮全部决定，取消 Q44–Q53 待答标记。D47 按用户修改覆盖 D10：workspace_full 内文件操作免高危确认，包括批量/递归删除及权限配置文件内容修改；不采用原 10 文件阈值建议。强制权限和配置激活、真实路径范围、工作副本审核合入按分别已定的规则生效。
- D45 记忆列表已接入 HTTP：省略 workspace_id 只列用户级，指定时只列该项目；复用既有冻结分页和显式删除抑制。API 说明及两种 OpenAPI 同步，运行时达到 53 操作/40 路径。
- 验证：受影响记忆 API 16 项通过，覆盖列表用户/项目隔离、无效工作区及设计响应 schema；ruff/mypy 通过。改动只新增路由委托，沿用已验证服务逻辑，因此未重复完整套件。
- D44 的语义索引、D46/D47 权限入口及 D48–D53 工作流静态语义继续按未完成清单推进，不把决策确认记作功能完成。
- 提交标题：`feat(core): apply confirmed decisions and expose scoped memory lists`。

## 2026-09-06 · I22b/I23a 已确认工作流语义

- 上一提交：`06dc121`。D49/D50 的 join、initial_state 已加入模型与两种 OpenAPI，设计升级至 `1.0.0-rc.8`，操作/路径/schema 数仍为 143/106/275；运行时维持 53 操作/40 路径。
- D53 受限 Schema profile 验证本地非递归引用、类型/界限和允许关键词，展开受预算保护，不加载远程/文件。初始 State 不依赖 schema.default；D52 写入叶子只接受 from/value，skip 的静态替代输出必须符合输出 schema。
- D49 图结构校验多前驱 join、边和目标、循环身份/回边；移除回边后为 DAG，回边须确实闭合前向路径。尚未完成跨节点绑定类型、交叉循环与互斥汇合证明，不对外伪装完整可执行验证。
- D48 复用 python-jsonlogic 的原生注册表、类型检查和求值；严格 boolean 条件与标量比较、拒绝布尔/数字混用，限制变量为静态 input/state 路径。未实现完整 JS 操作符或自定义解释器。
- D51 reducer 提供确定性合并/稳定 ID 排序；replace 沿用 LangGraph 原生通道。真实 StateGraph 验证多分支数据保留和同一步多写拒绝，尚未接入完整工作流编译器。
- 验证：工作流受影响集合累计 64 项通过（55 项条件/结构/转换、8 项 reducer、1 项新增回边检查），ruff/格式/mypy 与 OpenAPI 校验通过。本批集中于工作流模块且未修改共享 lifespan/数据库，未重复完整套件；上轮完整回归为 383 项。
- 清单勾选 I22b/I23a，完整 I22–I24 仍未完成。提交标题：`feat(core): enforce confirmed workflow state and condition rules`。

## 2026-09-06 · I08b 审批资源、精确 Grant 与运行快照

- 上一提交：`154299a`。增加迁移 0014、严格审批/Grant 模型和六个 API；审批从已有 Operation 构造，首个有效决定通过 CAS 生效，正文 request_version 与资源 ETag 分别校验。相同幂等请求重放，未提供的编辑/授权范围拒绝。
- 普通请求可生成服务提供范围内的精确 Grant，撤销保留审计；匹配核对当前作用域、目标、执行上下文和来源链。高危请求不生成可复用 Grant。当前仅提供 approve/reject，恢复响应如实为 resume_queued=false。
- Run 快照与审批列表共享固定分页视图；审批过期、引导换代、Run/Job 结束同步失效并移除 pending 引用。先复现并修复未决审批仍能成功结束 Run，以及 Job 审批事件错误要求非空 Run 字段的问题。
- rc.9 修正 ApprovalEvent 所有者分支；完整设计仍为 143 操作/106 路径/275 schema，运行时达到 59 操作/45 路径。
- 验证：审批定向 12 项通过，新增终止保护回归后，本批因迁移与共享生命周期执行一次完整套件，438 项通过、4 项已知依赖警告。Ruff/格式/mypy、源文件语言/行数检查、模块化 YAML/单文件 JSON 一致性及两种 OpenAPI 标准校验通过。
- 清单新增 I08b，边界见[审批记录与授权](approvals.md)。权限策略、实际工具派发、编辑重审、Grant 派生和原生 checkpoint 恢复继续实施；不把审批记录当作已执行授权。
- 提交标题：`feat(core): persist approvals and revocable exact grants`。

## 2026-09-06 · I08c 强制限制与自动授权判定

- 上一提交：`0f03c51`。独立 PermissionPolicy 返回 allow/deny/ask 及原因；可信动作事实与模型工具参数分开，强制工具/文件范围限制先于自动级别判断。
- D47 工作区内所有文件操作免高危确认，不引入删除数量阈值或文件类型限制。Plan 只给予 write_file 的 .plan/ 文件例外；路径解析检查父目录穿越和全部源/目标，最终链接删除与跟随链接操作区分。
- 网络/MCP 目标用途、配置激活和 Git 写入显式意图保持各自已定规则，full 自动文件权限不激活外部目标。实际配置读取、工具风险分类、Grant/审批及沙箱派发尚未接入此核心，清单只勾选 I08c。
- 验证：最终定向测试 32 项通过、2 项符号链接测试因宿主权限跳过；Ruff/格式/mypy 通过。此批仅新增未接线的独立策略及测试，未修改共享运行链，因此不重复前一批已通过的 438 项完整套件。边界见[权限判定核心](permissions.md)。
- 提交标题：`feat(core): evaluate permission ceilings and workspace file scope`。

## 2026-09-06 · I15b/I15c/I25a 冻结会话导出、精确 Gist 发布和 Job 恢复

- 上一提交：`d37fc31`。通过 grilling 确认并记录 D54–D58：附件 ZIP、接受时冻结、Gist 文本及服务额度、预览生命周期和显式 Job 恢复。核心服务新增五个 HTTP 操作，未增加 UI。
- 导出在接受事务中冻结持久消息版本、公开执行记录与附件引用，再由 Job 生成 HTML/Markdown/JSON 或确定性 ZIP。主对话/子摘要与显式详情选择、图片/其他产物独立选择、清单和完整性校验已接入。稳定生成 Artifact ID 和保留引用避免中断重放重复登记。
- 分享预览完整保存文本文件、description、public/secret、摘要及到期时间；同一预览只有一个发布 Job。GitHub 凭据按用途/作用域在网络派发前实时解析；固定 GitHub 端点、单次 POST、禁止重定向、响应有界。明确拒绝和未知效果分别记录，未将不确定网络结果自动重试。
- D58 增加 Job 操作分页和带版本/幂等的显式恢复。未知效果须先通过原 Operation resolutions 提供证据核对；确认成功后回填保存结果而不重发，仅确认未执行者重新派发。共享 Job 接受事务支持冻结源与任务同事务，迁移 0015 持久化预览与唯一发布引用。
- OpenAPI rc.10：完整设计 145 操作/108 路径/277 schema；运行时 64 操作/50 路径。API 参考、模型、配置默认值、架构决定、总索引和任务清单同步更新。
- 验证：新增导出 13、分享 16、Job 恢复 3 项定向测试通过；受影响 Job/附件 28 项通过。本批涉及共享 Job/lifespan、配置与迁移，完整套件仅执行一次，502 项通过、2 项符号链接权限跳过、4 项已知依赖警告。Ruff/格式/mypy（148 源文件）、语言/行数检查、两种 OpenAPI 标准及语义一致性、文档本地引用检查通过。
- 没有实际向 GitHub 发布，也未将 MockTransport 验证描述为真实账号联调。完整保留清理、工具生成来源、跨平台/原生 Agent 恢复和其余核心模块仍按未完成清单承接；详见[导出、分享与恢复](exports.md)。
- 提交标题：`feat(core): export and share frozen conversations with recoverable jobs`。

## 2026-09-07 · I16c/I17a 相关 Store 记忆与实际输入来源

- 上一提交：`73acd79`。通过 grilling 确认 D59–D62；新增共享 Top-K、每次请求重新检索、独立开关/预算/故障降级，以及实际上下文只读语义。记忆工具、自动提取与语义索引未冒充已完成。
- 基于 LangChain 原生 awrap_model_call/ModelRequest.override 注入不可信事实，保留系统块；用户/当前项目合并关键词召回，Store 权威读回、去重/状态/删除抑制后按完整记忆条目估算预算。三协议、原生重试与 fallback 均验证实际请求与来源。
- 迁移 0016 保存每个模型 attempt 的实际消息/记忆来源版本及摘要、输入摘要、模型标识、声明上限、估算、诊断和独立 provider usage。两个上下文 GET 首次调用前返回 404，不额外调用模型；后续记忆更改不重写历史来源。
- 先复现后修复：Store aget 异常错误返回通用 500；检索期间的新引导仍触发旧模型输入；上下文捕获期间取消遗留 running 模型尝试。检索后重新核对代次/待处理输入，模型尝试在新的异步捕获前即纳入取消清理。
- 规范 rc.11：设计仍为 145 操作/108 路径，新增 ContextSource 后为 278 schema；运行时 66 操作/52 路径。清单勾选 I16c/I17a，详细边界见[相关记忆与上下文](context-memory.md)。
- 验证：第一批新增记忆/上下文/三协议/fallback 定向 15 项通过；引导修复及既有上下文/Driver/记忆回归 34 项通过。因共享模型调用链与迁移，全量仅运行一次，518 项通过、2 项符号链接权限跳过、4 项已知依赖警告。随后补充取消期间捕获的复现/修复，最终相关运行链 18 项通过，按测试政策未重复全量。Ruff/格式/mypy（154 源文件）、两种 OpenAPI 标准/语义一致性及语言/行数检查通过。
- 未验证真实 Provider 或其他宿主平台；独立记忆估算不替代完整输入窗口保护。I16/I17 整项继续承接语义索引、自动提取、pin/摘要/clear 与其他上下文来源。
- 提交标题：`feat(core): inject scoped memories and record model input provenance`。

## 2026-09-07 · I09a 不可变文件清单与共享内容存储

- 上一提交：`e5cc062`。推进 I09 前通过 grilling 核对既有契约并提出 Q63–Q68，尚待用户答复；独立完成不依赖这些选择的内容存取底座，没有擅自确定采集或安装策略。
- 新增冻结的 FileManifest/SnapshotFile/SnapshotBlob 内部模型和 SnapshotContentStore，复用附件 BlobStore。规范排序、SHA-256、原始字节/执行位/空目录、内容去重、冲突路径及完整性检查均有实际实现。
- 通过两项 LangChain MCP 核对原生图状态与宿主文件版本的职责边界；原生 Saver 保持不变。当前不执行工作区遍历/恢复，不登记公共 Snapshot 或 Artifact 元数据，不将仅有内容 blob 描述为完整可恢复文件锚点。
- 验证：文件快照定向 32 项通过；Ruff/格式/mypy（156 源文件）通过。此批仅新增未接线的内部模块，无共享运行链、配置或迁移变化，因此未运行完整套件。清单仅勾选 I09a，I09 整项保持未完成，API 规范与实际操作数均不变。
- 提交标题：`feat(core): add immutable file snapshot content manifests`。


## 2026-09-07 · I09b 稳定采集与持久工作副本准备

- 上一提交：`463f919`。用户确认 Q63–Q68；同步 D63–D68、工作副本配置和异步基线语义。新增迁移 0017、WorkingCopy GET、working_copy JobResult 与启动/会话创建的副本准备接线。
- 会话、准备任务和副本身份同事务创建；Run 领取前检查副本 ready。稳定基线复用附件内容存储并登记 Artifact、Snapshot 及保留引用，重启后继续使用已落库内容。失败保留会话并经既有 Job resume 显式重试，取消先收束线程再重新排队。
- 普通 Git/linked worktree 使用 detached/no-checkout + read-tree；dirty tracked、未跟踪非忽略、删除和二进制由服务物化原始内容。unborn/子目录回退快照，子模块/嵌套仓库/稀疏/LFS 明确失败。pathspec 1.1.1 从既有锁提升为直接依赖，锁仍为 146 个包；不引入 Deep Agents。
- Windows 真实测试暴露 DirEntry 身份字段为零、文件句柄与路径 ctime 定义不同，已按 Path.lstat 和句柄稳定字段修正。另先复现再修复旧归档会话重新启用未补建副本，以及 Git 恢复错误使用被替换的原目录的问题。
- 验证：原生采集/物化第一批 14 项通过，新增稳定采集/子模块/硬链接 4 项通过、1 项符号链接权限跳过；API 准备/恢复/排队/纯聊天场景通过。因共享 Job/Run/lifespan 和迁移，本批完整套件仅运行一次，576 项通过、3 项宿主符号链接权限跳过、4 项既有依赖警告（9 分 13 秒）。之后的旧会话修复执行 27 项受影响测试、Git 源目录修复执行 2 项定向回归，全部通过，未重复全量。
- Ruff/格式/mypy（165 源文件）、语言/行数、模块化 YAML/单文件 JSON 等价与两种 OpenAPI 标准校验通过。规范 rc.12 为 145 操作/108 路径/280 schema；运行时 67 操作/53 路径。
- I09b 勾选，完整 I09 继续承接审核/冲突应用、分叉和工具前后快照。失败尝试目录/Git 管理记录的回收仍归 I25；不把 Windows 本机验证描述为 macOS/Linux 或容器验收。
- 提交标题：`feat(core): prepare durable isolated working copies for sessions`。


## 2026-09-07 · I09c/I09d 不可变提案、审核与可恢复合入

- 上一提交：`2f50de5`。用户接受 Q69–Q74，并授权后续实现细节自主决定；记录 D69–D74，不再为字段和常规异常分支反复提问。
- 迁移 0018 保存 ChangeSet/ChangeFile、采集预留和工作区合入权。创建提案改为持久后台 Job，版本/幂等绑定副本；采集预留阻止新 Run，完成后提供不可变前后内容、目录/执行位、结构依赖、唯一同内容 rename、文本 diff 和完整 Artifact 引用。
- 审核只更新当前提案；原目录与副本不受 reject 改写。apply 严格绑定所选前置状态，整批预检零写入、中途冲突停止；显式目录操作拒绝未审核子项，成功路径更新累计基线并保留初始快照。逐项 Operation 记录两端状态，不执行 commit/push。
- 未知效果先核对再 resume，成功收据复用、确认未执行者才重试。补充 abandon 接口：所有未知项核对后取消中断任务，只结算成功项并释放占用。增加 refresh_target_base 显式采集原目录当前状态并重新审核，刷新本身不写项目文件。
- 先复现后修复原目录被替换时应返回整批冲突而非遗留失败任务；保存成功收据时取消会遗留 running Operation，现将该窗口纳入未知结果收束。已成功写入后发生的新用户编辑不会被恢复覆盖。
- 定向验证覆盖冻结审核、拒绝/重审、部分基线、预存/中途冲突、rename 两端、目录替换/未审核子项、Git 空目录、内容/diff 下载、采集预留、旧提案、事件规范、未知恢复及显式放弃。
- 因共享 Job/Run/lifespan、迁移和文件副作用，本批仅执行一次完整套件：601 项通过、3 项宿主符号链接权限跳过、4 项既有依赖警告（11 分钟）。随后显式刷新与取消窗口的 2 项定向验证通过，最终六个受影响模块复跑 52 项通过、1 项权限跳过；按测试政策未重复全量。
- Ruff/格式/mypy（176 源文件）、语言/文件行数、OpenAPI 标准及模块化/单文件等价校验通过。规范 rc.13 为 146 操作/109 路径/284 模型；运行时 74 操作/59 路径。所有代码、测试和文档限于 CoreService，文件合入测试仅操作临时项目。
- 清单勾选 I09c/I09d；Agent 文件工具/分叉调用方、后台进程写入租约、保留清理和其他宿主平台验收仍按后续任务承接。详见[审核与应用](changesets.md)。
- 提交标题：`feat(core): review and apply immutable changesets with recoverable effects`。

## 2026-09-07 · I08d/I10a 原生只读文件执行与权限复核

- 上一提交：`463f981`。继续落实未完成清单，按用户授权自主确定常规实现细节，未增加需要逐项确认的问题。
- 主 Agent 通过原生 create_agent/ToolNode 和 StructuredTool 注册 read_file/list_directory/search_files，复用 awrap_tool_call；框架能力由 docs-langchain/reference-langchain MCP 和当前安装包签名核验。没有引入 Deep Agents 或自定义 ReAct 调度。
- 新 Run 冻结用户/项目 settings.permissions，两层硬限制独立保存，实际派发前重读当前配置并取交集，限制收紧立即生效、放宽不扩张当轮权限。执行检查运行代次、取消、待处理引导及就绪副本身份；当前只注册受信任本机会话副本只读工具。
- 读取、列举和 pathspec 嵌套 gitignore 搜索有明确大小/数量/深度/时间边界；拒绝越界、Git 管理目录、链接、junction 和 Windows 路径别名。先复现 `.git./config` 绕过，再修复路径别名验证。取消时等待读取线程退出，才结束 Run。
- 每个工具调用保存 Attempt、结果消息和事件；下一轮可重建完整原生工具消息组。同轮后续模型请求前协调流投影、封存完整助手输出并保存来源映射；进一步先复现并修复回答 source_ids 与下一轮 Context 缺失工具来源的问题。
- 无副作用读取不制造 Operation，tool.execution.operation_id 可为 null；同步 API 文档及 rc.14 的模块化/分发规范。设计数量维持 146 操作/109 路径/284 模型；运行时维持 74 操作/59 路径。
- 定向验证包括 Build/Plan 实际 SDK 协议工具往返、并行结果、独立副本内容、历史复用、实时禁用、冻结防扩权、隔离模式无本机回退、无效参数/越界错误、线程取消，以及上下文版本/摘要。最终上下文修正的四个受影响模块 34 项通过；没有连接真实 Provider 或宣称已完成其他宿主平台验收。
- 因本批涉及共享运行调度、配置快照及流投影，执行一次完整回归：632 项通过、4 项宿主符号链接权限跳过、4 项既有依赖警告，耗时 11 分 22 秒。全量启动后补充的回答/后续轮次来源修正使用上述 34 项定向集合验证，按测试政策不重复全量。
- Ruff/格式检查、mypy（180 源文件）、源代码语言/文件大小与文档链接检查通过；OpenAPI 两种格式等价、标准与全部 Schema 校验通过。全部改动限定 CoreService，Git 提交从仓库根目录执行。
- 已勾选 I08d/I10a，更新索引、权限与模型接入说明，详见[只读文件工具](file-tools.md)。写入/编辑/删除、ripgrep、Git/网络、Shell/容器、会话/Agent 权限和批准后原生恢复继续保留未完成。
- 提交标题：`feat(core): execute native read-only tools with durable permission checks`。

## 2026-09-07 · I10b/I09e 普通文件写入与前后快照

- 上一提交：`c05527c`。继续完成未勾选任务，沿用用户对实现细节自主决策的授权，没有新增逐项确认问题。
- 原生 ToolNode/StructuredTool 接入 write_file、edit_file、delete_file；Build 可修改普通文件，Plan 仅开放 .plan/ 中的 write_file。read_file 返回原始文件摘要；创建要求不存在，覆盖/精确编辑/删除校验 expected_digest，重复字符串替换需显式 replace_all。复用现有受控应用执行器完成父目录创建、独占文件创建、fsync/替换和文件 unlink。
- 接受时冻结 file_tool_version=2；旧配置按 1 保留读取能力，升级不自动扩张旧 Run。实际派发再次校验冻结/当前权限、服务硬上限、运行代次/引导和副本身份；修改副本配置内容不会激活原项目配置。本批同一主调用内的文件工具串行，避免前后快照与其他读写交叉。
- 受控写前/写后目录快照复用稳定采集、内容存储和 Artifact 保留引用；Operation 保存稳定调用身份和成功收据。返回两份快照/manifest 和目标前后文件 Artifact，成功目标（删除时为旧文件）可在 Run 产物列表下载。工具生成的 .env/缓存目标明确进入后续快照与提案采集，其他排除规则和 Git 管理目录保护保留。
- 领取 Operation 后的失败、取消或写后快照问题转 unknown，立即保留 Run 为 recovery_required，后续模型/修改停止。先复现并修复领取已提交但返回值丢失的取消窗口，避免遗留 running Operation 和普通 failed Run。成功收据重放不会覆盖之后的用户编辑，改变同一调用参数会拒绝。
- 新增 21 项文件写入/重放定向用例通过；覆盖 Build/Plan、摘要冲突、唯一/全量替换、硬上限、旧 Run 能力、忽略目标审核、产物下载、部分效果和取消窗口。既有原生读取工具的受影响回归也已通过。全部文件操作验证仅使用临时项目和模拟模型响应，没有联系真实 Provider。
- 因本批修改共享执行链、Operation 和快照发布，执行一次完整套件：654 项通过、4 项宿主符号链接权限跳过、1 项引导测试失败（11 分 54 秒）。报告确认失败为合法的 Run 版本竞争 412：测试原先假定读取版本后立即提交必定成功。现让测试确定性地使用过期版本，并按契约重新读取版本重试；该用例补测通过，未放宽服务 CAS。
- 最后复现并修复相同内容去重时文件产物可能沿用其他路径名称的问题，快照发布可指定目标名称优先，同时保留 Blob 去重。新增用例通过；最终文件写工具与审核模块 26 项定向回归通过。按测试政策未重复完整套件，当前没有未解决的测试失败。
- Ruff/格式、mypy（183 源文件）、源代码语言/非 Markdown 文件行数、文档链接检查通过。OpenAPI 模块化/分发一致、标准与 284 个 schema 校验通过；API rc.14 维持 146 设计操作/109 路径，运行时 74 操作/59 路径。澄清登记前拒绝的工具调用允许 null operation_id，没有新增 REST 路由。
- 清单勾选 I10b/I09e，更新索引、模型接入、权限及[文件写入交付边界](file-mutations.md)。目录/根目录删除、任意消息文件锚点/分叉、完整批准/Run 恢复、ripgrep/Git/网络和 Shell/容器仍未完成，I09/I10 整项不勾选。
- 提交标题：`feat(core): journal file mutations with controlled snapshots`。

## 2026-09-07 · API 参考中文化校对

- 按用户要求校对整份 api-reference.md，翻译全部操作摘要、参数说明和通用规则，保留英文路径、字段、模型标识及协议示例。覆盖 146 个操作，不只修改文档后半部分。
- 修正总表中过时的 SSE 游标说明：非空 Last-Event-ID 优先于 after；更新决策引用范围至 D01–D74。未改动机器契约或实现逻辑。
- 比较修改前后 operationId 顺序、全部链接及代码示例，均保持一致；扫描英文自然语言残留和 diff 空白问题通过。纯文档改动不新增测试，也不运行应用全量测试。
- 提交标题：`docs(core): translate API reference descriptions into Chinese`。

## 2026-09-07 · I10c/I27a 内容搜索与依赖解析

- 文档校对提交：`14057be`。随后继续实现 search_content，复用原生 StructuredTool、权限/运行边界、工具记录与工作线程收束。
- 从现有目录扫描器获取普通文件候选，遵循嵌套 gitignore；按路径、文件/总输入大小、命令行长度及匹配数量分批。ripgrep 禁用配置加载和目录遍历，不经过 Shell，解析 JSON 并校验返回行与副本实际内容。
- vendor 按平台查找并验证固定版本/真实摘要，随后 PATH，缺失时有限固定文本回退；不假装支持回退正则或忽略大小写。新 Run 冻结 file_tool_version=3，旧运行不扩权。没有添加外部运行依赖或下载 ripgrep 二进制。
- Windows PATH 实际验证 ripgrep 15.2.0。先复现并修正 CRLF 前额外回车处理；验证忽略规则、Unicode、作用域/截断、参数注入防护、损坏 vendor、无候选时的无效表达式、输出格式错误、进程超时回收、实时禁用及 Native Agent 持久结果。
- 五个受影响模块 64 项定向测试通过；最终进程深度限制和 Windows 查找修正后，内容搜索及 Agent 集成 28 项通过。修改集中于文件工具扩展与版本冻结，未修改共享存储或生命周期，本批不运行全量测试。Ruff/格式及 mypy（186 源文件）通过。
- 清单勾选 I10c/I27a，文档索引和交付边界同步。未附带平台二进制/许可证/真实清单，未宣称其他平台或隔离执行已完成，I10/I27 整项保留未完成。
- 先复现再修复 Windows 当前目录同名程序遮蔽 PATH 的问题，依赖查找只接受绝对 PATH 目录和原生可执行文件名。源码包/wheel 构建成功，核对新模块与源码一致，构建缓存未进入分发包；平台二进制仍未附带。
- 提交标题：`feat(core): add bounded ripgrep content search`。

## 2026-09-07 · I10d 显式二进制读写与字节分页

- 上一提交：`d5b1c56`。按用户要求继续未完成清单，补齐当前文件工具的任意字节传输；实现、测试和文档均限于 CoreService。
- 通过 docs-langchain/reference-langchain 核对原生 StructuredTool/Pydantic 参数模型。Build/Plan 的 read_file 增加 Base64 字节分页、整个原始文件摘要与可选跨页摘要前置条件，禁止混合行/字节分页；文本模式保留既有结果结构。
- Build write_file 增加显式 utf-8/base64 编码，严格校验字母表、填充和填充位，按解码后字节限制文件大小。继续复用摘要冲突检查、权限实时复核、父目录创建、Operation、前后快照和原始字节 Artifact。二进制变更进入既有审核且不生成伪文本 diff。
- 新 Run 冻结 file_tool_version=4，旧运行保留原有输入结构；Plan 的写入仍为原文本结构和 .plan/ 路径例外。没有新增依赖、REST 路由或 OpenAPI 资源变更，也没有绕过原目录审核或增加文件高危确认。
- 六个受影响模块共 69 项测试通过，覆盖完整字节值、空文件/BOM/换行、4 MiB 上限、严格编码、页边界/跨页变化、生成产物下载与审核、读取摘要后的覆盖和删除、旧 Run/Plan 契约、实时禁用，以及已有文件读写/搜索/收据重放回归。使用临时项目和模拟模型协议；未联系真实 Provider。
- Ruff/格式、mypy（188 源文件）、语言/代码文件行数、文档链接和 Git 空白检查通过。修改集中于文件编码适配和能力版本，未修改共享存储、生命周期或调度，本批不运行完整套件；既有两项 LangGraph v3 实验性警告保留。
- 清单勾选 I10d，新增[二进制读写交付边界](encoded-files.md)，更新总索引及文件/内容搜索文档。I10 整项继续保留未完成，目录删除、Git/网络、Shell/容器和完整恢复仍按原清单推进。
- 提交标题：`feat(core): support bounded binary file reads and writes`。

## 2026-09-07 · I10e 会话 Git 状态、差异与历史

- 上一提交：`116b030`。继续完成未勾选清单，新增 git_status、git_diff、git_log；仅为就绪 Git worktree 的受信任本机 Build/Plan 注册。新运行冻结 file_tool_version=5，旧运行和 snapshot 副本不自动获得 Git 查询。
- 通过 docs-langchain/reference-langchain 核对 StructuredTool/输入模型，继续使用既有 ToolNode、工具串行锁、冻结/实时权限、Attempt/消息/SSE。Git 原生参数、环境、porcelain 及对象目录机制经官方文档核验。
- 每次查询使用临时 Git 管理目录/配置和索引，只读共享对象；清除继承 GIT_* 路由，关闭原仓库/全局/系统配置、外部 diff/textconv/fsmonitor、可选索引更新与联网。检查工作副本、Git 指针反向绑定、HEAD/索引变化；子进程有界输出、超时终止并等待退出。
- 状态保留索引/工作目录两列；diff 区分 head/staged/unstaged，明确不含未跟踪内容；日志支持字面路径、摘要分页及 expected_head 防跨执行线拼接。SHA-1/SHA-256、二进制提示、截断和无法续页的原因均已实现，没有原目录写入或 Git commit/push。
- 定向测试先发现并修复默认日志附加 `.` 路径过滤导致空提交消失的问题；随后原生运行复现 Windows 长副本路径下 Git 将 HEAD 当作候选文件名并报 Filename too long，增加明确的修订/路径分隔符 `--` 后 Build/Plan 均通过。
- 八个受影响模块共 107 项通过，2 项因宿主无法创建符号链接而跳过，保留两项既有 LangGraph v3 实验性警告；覆盖真实 Git 状态/差异/历史、配置不执行、索引保护、SHA-256、输出/超时收束、原生 Agent 往返、版本冻结、实时禁用，以及已有文件工具和权限回归。另补充 Windows 超过 260 字符的实际工作文件路径用例，1 项通过。
- Ruff/格式、mypy（191 源文件）、源码语言/文件行数、文档链接和 Git 空白检查通过。此批未修改共享存储、服务生命周期或调度，按测试政策执行相关集合，不运行完整套件。未连接真实 Provider，其他宿主平台/容器仍待 I27 验收。
- 更新任务清单并勾选 I10e，新增[Git 只读交付边界](git-reads.md)及索引，更新各文件工具的版本说明。设计 API 仍为 rc.14、146 操作/109 路径/284 模型，运行时 REST 无新增；I10 的 Git 写入、网络工具和 I11 执行器仍未完成。
- 提交标题：`feat(core): add isolated read-only Git tools for session copies`。

## 2026-09-08 · I17b 模型输入估算与上下文超限暂停

- 上一提交：`02ac243`。继续推进未完成清单，在原生模型输入观察边界增加冻结容量检查，覆盖系统/历史、相关记忆、工具定义与响应格式。重试、工具后的模型调用和备用候选分别检查，没有新增依赖或自定义 Agent 循环。
- 通过 docs-langchain/reference-langchain 及当前安装包核对 count_tokens_approximately 与 ContextOverflowError。先用真实 AIMessage 复现空列表内容携带独立 tool_calls 时大参数只计为少量 token，再补充仅用于计数的工具块；实际请求不改写，已嵌入的调用不重复计数。
- 本地超限在登记模型 Attempt/Context/助手流之前阻止 HTTP 派发；图 Attempt 保存模型引用、估算与容量，Run 暂停。Provider 标准溢出同样暂停，不重试相同输入。已有历史、工具结果、文件效果与最后实际 Context 保留，未伪装成自动压缩或已支持完整 resume。
- 主模型超限不自动换模；因瞬时错误已进入的备用链可跳过容量不足候选，权限/配置错误仍立即停止。Context 增加现有 diagnostics 字段内的消息/工具/格式估算明细，provider usage 独立；输入摘要仍对应原生消息组。模型输入额度与输出上限分别配置，估算不保证 Provider 精确窗口或账单。
- 定向六模块 44 项通过，覆盖三协议记忆、大工具定义/结果、计数视图、冻结配置、容量不足候选/更大备用模型、原生远端溢出与既有模型/记忆回归。共享运行测试夹具使用 16384 输入额度，避免普通工具回归使用仅适合小请求的 2048 容量；专门的超限用例仍显式使用小额度。
- 本批涉及共享模型观察、错误收束与备用链，提交前完整套件仅执行一次：761 项通过、4 项宿主符号链接权限跳过、4 项既有依赖警告，耗时 15 分 59 秒；没有未解决失败，未重复全量。Ruff/格式、mypy（192 源文件）、语言/文件行数和文档链接检查已通过。wheel/源码包构建成功，新模块与源码一致；OpenAPI 仍通过标准校验，保持 rc.14 的 146 操作/109 路径/284 模型。
- 清单勾选 I17b，新增[输入估算交付边界](context-limits.md)，同步索引、模型/记忆接入、运行契约和 API 模型说明。自动摘要、pin/压缩/clear、完整暂停恢复及真实 Provider 精确边界仍保留未完成。
- 提交标题：`feat(core): pause model runs that exceed declared input limits`。
