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
