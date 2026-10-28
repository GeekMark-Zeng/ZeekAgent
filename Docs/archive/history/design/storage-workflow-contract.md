---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService 存储、配置与工作流规格草案

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档总索引](../../legacy-documentation-home.md)

> 状态：**设计定稿候选，待用户整体确认**，不代表已批准实现。依据已确认 D01–D35；精确锁版、本地兼容与运行验证尚未完成。  
> 本次修订日期：2026-09-06；既有框架核验日期保持不变。  
> 本文只细化既有需求，不新增或删除 [122 项需求追踪](../../design/requirements/requirements-coverage.md)，不修改原蓝图，不包含 UI 或源代码实现。

总览见 [architecture-design.md](architecture-design.md)，产品决定见 [architecture-decisions.md](../../design/decisions/original-decisions.md)，HTTP、状态及事件字段见 [api-runtime-contract.md](api-runtime-contract.md)。框架依据见 [图能力核验](../../design/research/langgraph-capability-audit.md) 与 [集成能力核验](../../design/research/langchain-integrations-audit.md)。同一字段以 API 契约为公共定义，本文负责存储和编译约束。

D35 技术选择已确认：Python 3.12、FastAPI/Uvicorn、Pydantic 2、SQLAlchemy 2 async + aiosqlite/Alembic、HTTPX、PyYAML、jsonschema、python-jsonlogic 受限 profile、uv/setuptools、ruff/mypy、pytest。D34 搜索默认 Tavily、Brave 可选。本文的示例和待实施规格不再表示包级选型待决，但具体版本组合须在获准实施后锁定并验证。

## 1. 数据边界与约定

- 唯一业务数据库为 `~/.zeek/zeek.db`。项目目录只保存配置；用户数据目录保存副本、产物与密文。数据库不是每项目各一份。
- 应用表统一加 `zeek_` 前缀。官方 Saver/Store 管理其内部表、序列化和迁移；本文不定义或直接操作那些内部表。
- 对外 ID 为不透明字符串，内部生成后不可改变；不从文件路径或自增主键推导。并发版本字段统一为整数 `version`。
- 时间记录 UTC；持续运行预算使用单调时钟累计并持久保存毫秒值。不能用数据库时间差扣除审批等待。
- JSON 只接受有限数值、字符串、数组、对象、布尔及 null；拒绝重复键、NaN、Infinity。结构化契约具有独立 `schema_version`。
- 所有业务表都有 `created_at`；可变资源另有 `updated_at,version`。下表省略这些公共列，`?` 表示允许 null。
- `generation` 表示 Run 引导代次，`attempt_id` 表示实际尝试；二者不充当资源版本。恢复保留 Run，重试创建新的 Attempt。
- 内容 digest 使用 SHA-256。JSON 按固定键排序、UTF-8、固定数值编码生成规范字节；秘密只保存引用，不进入公开配置快照。

## 2. 用户数据与项目目录

```text
~/.zeek/
  zeek.db
  config.yaml
  mcp.json
  AGENTS.md
  agents/
  skills/<skill-name>/SKILL.md
  workspaces/<workspace-id>/copies/<copy-id>/
  snapshots/<snapshot-id>/manifest.json
  artifacts/sha256/<prefix>/<digest>
  plugins/<plugin-id>/<package-digest>/
  environments/<environment-digest>/
  credentials/
  backups/<backup-id>/
  cache/
  logs/
<project>/.zeek/
  config.yaml
  mcp.json
  agents/
  skills/<skill-name>/SKILL.md
  workflows/<workflow-name>.yaml
<working-copy>/.plan/
```

实施细化（I09b）：不可变文件清单及内容共同复用 Artifact BlobStore，由 `zeek_snapshots` 保存清单引用，暂不重复写 `snapshots/<id>/manifest.json` 索引；大输出和图片同样通过 Artifact 引用。工作副本是可变执行目录，不能作为历史文件版本的唯一保存位置。

实施细化（I19e）：MCP 服务器复用 `zeek_resource_catalog` 与不可变资源版本；`zeek_mcp_connections` 按服务器/会话唯一保存连接和启动 Job 引用，`zeek_mcp_tools` 保存目录摘要、版本与确认状态。启动使用既有 Job/Approval/Operation 协调，不持久化或假装恢复原生客户端句柄。

`credentials/` 仅保存加密格式/轮换所需非秘密元数据，不放明文 API Key，不新增客户端配对 token。D33 已选 keyring 在系统钥匙环保存随机主密钥、cryptography 加密数据库凭据；密文和引用位于 zeek.db，主密钥不另存此目录。

钥匙环不可用时只允许用户配置/修复系统钥匙环或改用环境变量引用；不实现主口令、KDF、口令解锁或明文备选。已有密文但读不到原主密钥时保留密文并返回不可用诊断，不能生成新主密钥覆盖。环境模式只保存变量名及引用元数据，实际值仅调用时读取，不写入数据库、配置快照、日志或导出。

路径由资源 ID 与 digest 生成。导入文件名不可直接拼接到用户目录；拒绝绝对路径、`..`、越界链接和归档解包逃逸。工作副本包含 D08 已确认的未提交/未跟踪未忽略文件，依赖、缓存和密钥默认不复制。

## 3. 应用业务表

以下是逻辑字段契约。D35 已选 SQLAlchemy 2 异步仓储、aiosqlite 与 Alembic 管理应用迁移；它们不接管框架内部表。精确版本与同库行为尚待验证。

| 表 | 主要字段与键 | 约束 / 权威职责 |
|---|---|---|
| `zeek_workspaces` | `id PK, canonical_root UNIQUE, display_name, vcs_kind, root_identity` | 原始目录身份；纯聊天不创建虚拟 Workspace |
| `zeek_sessions` | `id PK, workspace_id?, parent_session_id?, fork_anchor_id?, working_copy_id?, default_agent, model_ref?, context_epoch, archived_at?` | 会话树；祖先不能成环，工作区外键可空 |
| `zeek_graph_threads` | `thread_id PK, session_id, graph_version, config_digest, status` | 原执行线归属；一个 Session 可保留多条历史执行线，客户端不可任意指定 |
| `zeek_turns` | `id PK, session_id, ordinal, status, effective_run_id?` | `UNIQUE(session_id,ordinal)`；排队输入先创建 Turn |
| `zeek_runs` | `id PK, turn_id, thread_id, generation, status, slot_session_id? UNIQUE, config_snapshot_id, graph_digest, workflow_version_id?, elapsed_ms, checkpoint_sync` | queued 可多条且不占槽；同会话最多一个实际持槽 Run，待审/输入/暂停/取消清理/恢复核对仍持槽 |
| `zeek_run_inputs` | `id PK, run_id, turn_id, kind, expected_generation, applied_generation?, payload_ref, question_id?, status` | 区分 steer/answer/queued 输入；重复请求不重复应用 |
| `zeek_invocations` | `id PK, run_id, parent_id?, kind, agent_ref?, depth, model_ref?, generation, status, result_ref?` | 主/子 Agent 与工作流调用树；实际调用继承权限上限 |
| `zeek_attempts` | `id PK, run_id, invocation_id?, parent_attempt_id?, kind, attempt_number, status, started_at?, ended_at?` | kind 为 graph/model/tool；重试不能覆盖旧尝试 |
| `zeek_messages` | `id PK, owner_session_id, turn_id?, invocation_id?, attempt_id?, role, content_json, content_digest, status` | 原始业务消息；status 为 streaming/completed/failed/superseded |
| `zeek_session_messages` | `(session_id,ordinal) PK, message_id, inherited_from?, frozen_version?, pinned, context_epoch` | 会话有序视图；继承冻结版本，避免父消息继续流式更新影响分叉 |
| `zeek_message_versions` | `search_id INTEGER PK, message_id, version, snapshot_json` | `UNIQUE(message_id,version)`；未引用的流式最新状态滚动更新，封存及明确引用的版本不可覆盖；稳定search_id关联contentless FTS，见[流式存储](../../implementation/core-service/stream-storage.md) |
| `zeek_events` | `sequence INTEGER PK, event_id UNIQUE, epoch, session_id?, run_id?, attempt_id?, type, payload_json, committed_at` | sequence 为全服务提交顺序；删除历史不重排现存序号 |
| `zeek_service_meta` | `key PK,value_json` | 事件 epoch、应用 schema 版本、备份标识等；恢复备份后更新事件 epoch |
| `zeek_idempotency` | `(method,normalized_path,key) PK, request_hash, resource_id?, response_json?, status, expires_at?` | hash 包含请求体及 If-Match 等语义头；同 key 异语义拒绝，结果与业务变更同事务落库 |
| `zeek_operations` | `id PK, run_id?, job_id?, invocation_id?, generation?, action_digest, normalized_action, target_json, environment_ref, status, result_ref?` | Run/Job恰有一个所有者；支持非Agent的安装/分享等动作；状态为 not_started/running/succeeded/failed/unknown，未知结果不能换ID盲目重做 |
| `zeek_approvals` | `id PK, operation_id, run_id?, job_id?, generation?, interrupt_ref?, request_version, action_digest, status, decision_json?, expires_at?` | 所有者与Operation一致；有图则关联interrupt，无图则暂停持久Job；CAS；高危批准只绑定同一Operation，不生成Grant |
| `zeek_grants` | `id PK, scope, scope_id, fingerprint, target_json, environment_ref, source_grant_id?, revoked_at?, expires_at?` | 普通可复用授权；分叉重新校验后记录来源，不复制待审事项 |
| `zeek_artifacts` | `id PK, digest, relative_blob_key, media_type, byte_length, status, origin_json` | blob 内容不可变；相同 digest 可物理去重，授权仍按业务引用判断 |
| `zeek_artifact_refs` | `(owner_kind,owner_id,artifact_id,purpose) PK` | 产物保留依赖；没有引用且超过暂存期限才可回收 |
| `zeek_working_copies` | `id PK, workspace_id, session_id, root_path, kind, base_snapshot_id, base_head?, status` | kind 为 worktree/snapshot；操作路径不赋予原目录权限 |
| `zeek_snapshots` | `id PK, workspace_id?, manifest_ref, manifest_digest, effect_sequence, status` | 只在相关文件操作结果可确认时标记 ready |
| `zeek_changesets` | `id PK, working_copy_id, base_snapshot_id, proposal_snapshot_id, digest, status` | 不可变提案；审核与 apply 必须绑定 digest |
| `zeek_changeset_files` | `(changeset_id,file_id) PK, path, old_path?, kind, before_hash?, after_hash?, binary, decision` | rename 的新旧路径是一个审核单元；增删用空侧表示 |
| `zeek_apply_items` | `(operation_id,file_id) PK, expected_before_hash?, desired_after_hash?, status, observed_hash?` | 多文件应用日志；逐项核对，不假装文件系统批次原子 |
| `zeek_fork_previews` | `id PK, source_session_id, source_version, requested_message_id, frozen_prefix_ref, context_projection_ref, omitted_ids_json, candidate_anchors_json, digest, expires_at` | 不执行文件复制；内容或来源版本变化后旧预览不能直接确认 |
| `zeek_fork_anchors` | `id PK, source_session_id, message_ordinal, snapshot_id, projection_digest, confirmed_prefix_ref` | 消息前缀、实际文件边界和模型输入投影共同定位 |
| `zeek_checkpoint_refs` | `(thread_id,checkpoint_ns,checkpoint_id) PK, graph_version, config_digest, superstep, confirmed_at` | 仅缓存经框架确认的引用；不是 checkpoint State 副本 |
| `zeek_retention_pins` | `(target_kind,target_id,owner_kind,owner_id) PK, reason` | 保护分叉、审批、恢复和产物依赖；不可用清理目标数覆盖此约束 |
| `zeek_config_snapshots` | `id PK,digest UNIQUE,resolved_json,source_manifest_json,schema_version` | 冻结非秘密有效配置、来源与资源版本；权限撤销仍实时生效 |
| `zeek_credentials` | `id PK,kind,scope,scope_id,secret_source,env_var?,ciphertext?,crypto_metadata_json?,status` | D33 环境引用或钥匙环主密钥加密内容二选一；实际环境值不落库，仅返回引用/状态，不设口令模式 |
| `zeek_jobs` | `id PK,kind,dedupe_key UNIQUE,payload_json,status,attempts,next_attempt_at?,lease_until?,result_ref?` | 提取、导出、安装及后台 Shell 持久作业；D30 安全判定后续跑，D31 进程身份与查询/停止关联 job ID |
| `zeek_memory_mutations` | `id PK,namespace_json,item_key,mutation_kind,payload_json,status,index_status` | 跨 Store/业务事务的可重放写入意图，不是第二份记忆事实源 |
| `zeek_memory_suppressions` | `id PK,scope,scope_id,source_digest,content_fingerprint,created_by` | 人工删除抑制旧来源再次自动提取；不永久禁止用户明确重新记住 |
| `zeek_resource_versions` | `id PK,kind,qualified_name,source_scope,digest,definition_ref,status` | 工作流/Agent/Skill/MCP/Plugin 的不可变版本索引；有效文件仍由来源路径管理 |
| `zeek_resource_overrides` | `(scope,scope_id,kind,qualified_name) PK,enabled?,override_json,source_ref?` | 应用显式启禁和可修改覆盖；可禁用内置资源而不改内置文件，来源与覆盖顺序公开可查 |
| `zeek_plugin_installations` | `id PK,qualified_name,package_digest,environment_ref?,status,approved_plan_digest?` | active 之前要求校验与安装成功；多个 Plugin 独立存在 |
| `zeek_usage_records` | `(attempt_id,usage_kind,provider_record_id) PK,model_ref,actual_json?,estimate_json?,cost_json?` | 去重累计实际/估算用量；未知不是零，不重复计入 SSE 重放 |

业务外键启用约束；历史引用默认限制删除，不随父 Session 级联清理。框架表外键不由应用强加，跨组件引用通过公开 API 核对。全文索引与目录缓存不是数据权威。

## 4. 事务、文件与框架一致性

1. REST 幂等检查、资源 version CAS、业务修改与业务事件在同一短事务完成；提交后才通知 SSE。网络和模型调用不占数据库写事务。
2. streaming 消息按批次更新可展示投影，增量事件携带 attempt/block/delta 标识；完成时封存最终版本与 digest。失败尝试不拼接成最终答案。
3. 有副作用工具先记录 Operation 及必要审批；再执行；最后保存结果引用与业务事件。崩溃窗口由操作实际结果核对，不靠事务回滚撤销外部动作。
4. 图 Saver 和 Store 使用各自事务。Run 的 `checkpoint_sync` 表示最近核对状态；同一 SQLite 文件不意味着三套写入自动原子。
5. 先写内容到临时产物、校验 digest、原子改名，再提交 Artifact ready 和引用。孤立临时文件可清理，已引用文件不得先删后补元数据。
6. apply 每项先校验当前目标 hash，再进行受控修改并记录结果；出现冲突停止相关项。恢复需比较实际 hash，状态 unknown 不允许直接再次覆盖。
7. SQLite 采用短事务、busy timeout 和受控连接生命周期；WAL、异步 Saver/Store 同库与备份行为必须做针对性验证，不以热复制单个 db 文件替代备份。

同会话执行槽、作业领取和审批都使用业务 CAS/唯一约束防重复；不以 Python 内存锁作为跨重启事实源。D30 已确认自动恢复持久队列及可确认安全任务、待审保持待审、未知副作用暂停核对；对已完成且可核对的同一操作复用结果，不重复执行或重复请求同一批准，撤销则实时重判。

D31 的后台 Shell 使用受控任务 ID 查询和停止，保存执行环境、进程身份及运行预算关联；重启不能仅凭可能复用的 PID 认领进程。V1 非交互实时输出、退出码、超时和进程树取消继续保留，PTY 移至 V2。

D47 明确覆盖工作区文件操作：已授予 workspace_full 时，边界内文件读写、批量/递归删除不触发额外高危确认；权限配置文件的内容修改同样适用，但不自动改变强制权限或激活外部目标。真实越界目标及工作副本审核合入按各自既定规则处理。

## 5. 原始历史、记忆与可重建索引

| 数据 | 唯一事实源 | 可重建部分 |
|---|---|---|
| 消息、公开工具记录、会话树 | 应用消息与关联表，必要时 Artifact 正文 | 消息 FTS、列表摘要、上下文投影 |
| 图恢复状态 | 官方 Saver | 已确认 checkpoint 引用和运行诊断 |
| 用户/项目记忆内容与来源 | 官方 Store item.value | 中英文关键词索引、语义向量索引 |
| 文件历史 | Snapshot manifest + 被引用的内容 blob | diff、变更统计、工作副本 |
| 当前配置 | 明确来源文件及显式启禁记录 | 注册目录、有效配置缓存 |

记忆 namespace 为用户或 workspace；业务元数据放 `value`，包括 `content,category,status,confidence,source_ids,source_digest,supersedes,retain_forever`。Store 没有独立 `metadata` 写参数。

手动“记住”独立于自动提取开关。写工具/接口的显式 scope 优先，缺省为当前 workspace，无工作区则为 user；需要跨项目复用时明确 user scope，读写响应始终返回实际作用域。凭据使用专用凭据配置，不通过 B 层记忆存储 API key 或 OAuth token。

D22 关键词路径：规范化查询 → 可重建索引返回 namespace/key → Store 取权威值 → 再检查 active/删除抑制 → 排序并注入。语义检索也要经过最终状态检查。

建议关键词投影将中英文混合文本拆为规范英文词与 CJK 单字/双字 token，原文另存展示字段；相同预处理用于查询。先限定可解释的精确 token 查询，不宣称自然语言理解。分词实现与 FTS 配置在依赖锁定后验证。

写入记忆采用 mutation journal：记录意图 → 幂等 Store put/delete → 更新搜索投影并完成 journal。中途失败可按同 key 重放；读取不能把未同步的索引条目当作有效记忆。

人工删除先提交 suppression 和删除意图，再删除 Store item/索引；读取立即排除 suppression 命中的旧来源。提取任务同时比对来源 digest 与规范内容指纹，防止换 key 复活旧知识。用户明确新写入可生成新的来源与撤销抑制记录。

“永不遗忘”只禁止自动过期/清理，仍按相关性及 token 预算注入。原始会话/记忆默认不自动删除；clear 递增 `context_epoch`，不删 A 层历史，也不自动删除 B 层记忆。

## 6. 消息分叉、快照锚点与原线恢复

- fork-preview 冻结请求消息前缀及版本；原始前缀保留，未闭合 tool-call/result 组仅在有效模型输入投影中回退或省略，并明确 `omitted_message_ids`。
- 文件锚点必须由已确认副作用及不可变 manifest 证明。没有精确锚时预览列出可用边界；确认请求显式选锚，服务不静默换成更早文件版本。
- 预览绑定源 Session version、前缀 digest、投影 digest、snapshot digest 和有效期；确认时重新校验，父会话继续运行不能改写冻结前缀。
- 确认后创建新 Session、Thread、消息关联、独立副本及快照引用；新 Run 根据投影重新准备上下文，不复制 pending writes、未决审批或运行中子 Agent 现场。
- 普通 Grant 只在目标映射、环境及权限上限重新校验后继承，并记录来源；未决 ApprovalRequest 不复制，高危操作仍逐次确认。
- 多步副本创建由 fork job 管理：先 preparing，完成物理副本与引用后才 ready；失败不暴露为可执行会话，已创建的无引用暂存物可回收。
- checkpoint 恢复只接受所属原 Thread 的保留引用和兼容 graph/config 版本。指定记录已清理时返回过期，不自动替换最近 checkpoint。
- 旧 checkpoint 回放会重新执行后续节点；D30 要求先核对 Operation，安全任务自动恢复，待审不自动批准，未知远端写入暂停核对；已完成可确认结果复用，权限撤销实时重判。

原始会话可引用同一不可变消息或 Artifact，但其工作目录和有效上下文独立。删除父会话不自动销毁子会话依赖；具体显式删除请求必须先返回依赖诊断。

## 7. 配置发现、覆盖与版本

### 7.1 唯一优先级

| 低 → 高 | 来源 | 适用资源 |
|---|---|---|
| 1 | 内置 Python/default resources | Agent、工具及默认配置；不可原位修改 |
| 2 | 旧兼容路径，如项目 `.agent/skills/`、`.agent/AGENTS.md` | 已声明兼容资源；低优先级，不因在项目内而提升 |
| 3 | 用户通用 `~/.agents/skills/`、`~/.agents/AGENTS.md` | Skill、通用指令 |
| 4 | 用户 Zeek `~/.zeek/` | config、mcp、agents、skills、AGENTS |
| 5 | 项目通用 `.agents/skills/`、根/子目录 `AGENTS.md` | Skill、作用域指令 |
| 6 | 项目 Zeek `.zeek/` | config、mcp、agents、skills、workflows |

不是每种资源都支持每个目录；不得自动扫描新的通用 Agent/Provider 路径。Plugin 独立 namespace，不通过改变标准 Skill name 挤入上述同名覆盖链。

AGENTS 是累积指令而非 YAML 对象合并：用户先、项目后、目标路径祖先到最近子目录；子目录内容只用于该路径任务。指令优先级仍服从 D16，文件内容不授予执行权限。

### 7.2 合并与无效值规则

| 输入情况 | 确定行为 |
|---|---|
| 字段省略 | 继承低层值或 schema 默认值；记录实际来源 |
| 标量显式提供 | 完全替换，空字符串只在该字段允许时有效，不表示“继承” |
| `null` | 仅 nullable 字段接受；显式清空该字段；非 nullable 字段报错 |
| `[]` | 清空整列表；tools/skills/sub_agents 等所有列表都整项替换，不追加去重 |
| 对象字段 | 按 schema 已声明键递归覆盖；`{}` 不抹掉继承子键，删除用显式字段清空或资源禁用 |
| 同来源同名定义 | 报冲突，不依赖遍历顺序选最后一个；不同来源按固定优先级 |
| 新导入未知字段 | 严格报错；已安装生态 Skill 可保留扩展元数据并返回诊断，不把未知字段执行为策略 |

Agent `extends: builtin` 固定以同名内置定义为基底，再应用该文件显式字段；不把其他用户文件当继承祖先。完全自定义 Agent 只用 schema 默认与自身字段，必须提供必需项。项目同名 Agent 覆盖用户定义，不能自动拼接两份 tools 列表。

`model_ref:null` 表示跟随有效主模型；`credential_ref:null` 仅在允许无认证的连接中有效。删除一个来源文件只移除该来源，低层定义可重新显现；若用户意图禁用，必须保存 `enabled:false` 覆盖。

蓝图中的 Agent `model` 字段作为旧格式输入别名映射至公共 `model_ref`；两者同时声明而不同时报冲突。导入保留原始文档与诊断，显式保存新schema时才输出规范字段；不静默改写用户已有配置。MCP `type` 到协议对象的映射同样在边界层完成，不要求用户改成底层库的参数名。

配置变更先解析、校验、计算有效配置，再写临时文件并原子替换。Run 冻结资源 digest、来源和非秘密配置；模型/模式下一轮生效，已撤销 Grant 或禁用工具仍在下一次实际调用前实时检查。

## 8. Plugin manifest 与独立依赖

manifest 草案字段：`schema_version,name,version,description,components,requirements,permissions`；组件路径限定包内；`components` 分别列 MCP 配置、Skill 目录和工作流定义。包身份为 qualified name + package digest，SemVer 不替代内容校验。

`requirements` 建议支持 Plugin runtime kind/version、精确依赖锁引用和环境参数；D26 的 Plugin 独立环境/镜像与安装审批仍属于 V1。D29 已将工作流 code 节点及其依赖构建移至 V2，不能借 Plugin 字段在 V1 重新启用该节点，也不能把建议字段当作任意宿主安装脚本入口。

导入顺序：受控解包 → 严格格式/路径/引用校验 → 生成包含下载/安装动作的计划 digest → 用户批准 → 独立环境安装 → 检查组件可用性 → 激活版本。失败保留诊断，绝不激活半成品或安装到 CoreService 环境。

多个 Plugin 可同时启用；裸名仅在可见候选唯一时解析，否则返回候选完整名。MCP 与 Skill 的 namespace 只改变服务发现标识，不篡改上游协议原始 tool name 或 Skill name。

已确认 D32：版本更新新增权限/执行依赖仍需审查、同步 Grant 跨设备重验证、增量优先原生 DeltaChannel 实测；V1 保存 manifest/digest/环境引用和演进接口，不实现市场/云同步或提前启用增量格式。

## 9. 工作流文档模型与节点契约

D48–D53 已确认，以下实施 profile 替代本节早期“建议子集”的未定表述：

- 条件只注册 python-jsonlogic 原生 var、==、!=、>、>=、<、<=、if。if 条件及最终结果严格为 boolean；比较使用已知标量类型，拒绝布尔/数字混用、集合比较和隐式格式转换。变量仅可使用 input/state 下的静态 RFC 6901 路径，不开放 URI 编码、@scope、负数/非规范数组索引或动态 var。
- 节点增加可选 join=all/any，多前向前驱时必填；循环登记回边不计为前向前驱。移除登记回边后必须无环，每条回边必须闭合从其 entry 到来源节点的前向路径。
- 文档增加 initial_state，默认空对象；必须通过 state_schema，不填充 schema.default。
- State 全 Run 保留。replace 使用原生单值通道，每个 super-step 只允许一个写入；merge_disjoint 按字段对象的一级键合并，unique_by_id 按指定稳定 ID 累计并排序。同键/ID 的重复值按规范 JSON 比对，相同幂等、不同冲突，不按到达顺序覆盖。
- state_writes 是递归字段映射树；叶子必须为 from 或 value Binding，普通字面对象放 value 中转义；不能写宿主管理的循环计数器。
- Schema profile 支持 type（含可空列表）、properties、required、additionalProperties、items、minItems/maxItems/uniqueItems、minLength/maxLength、minimum/maximum/exclusiveMinimum/exclusiveMaximum、enum、const、$defs 和非递归本地 $ref。title/description/default/examples 是注释；$schema 仅接受 Draft2020-12。其余关键词明确拒绝；$ref 不能附加约束兄弟字段进行隐含组合推导。引用展开有深度/数量限额，不读取远程或文件引用。

这些静态检查不代替跨节点绑定类型证明、资源解析、互斥分支汇合证明及真实执行编译；尚未完成的校验不得通过占位执行器标成可执行版本。

顶层字段为 `schema_version,id,version,input_schema,output_schema,$defs,state_schema,reducers,nodes,edges,loops,entry,output_bindings`。保存为不可变 ResourceVersion；修改生成新 digest，Run 固定该版本及全部子图/资源 digest。D29 明确 V1 仅支持以下五种节点类型，原蓝图 code 节点保留为 V2。

JSON Schema 建议使用 Draft 2020-12 的受限子集：object/array/string/number/integer/boolean/null、required、properties、additionalProperties、enum、边界及本地 `$ref`。禁止远程 `$ref`；每个节点 schema 解析时共享本文档 `$defs`。不声称 JSON Schema 能静态证明任意代码或模型输出。

绑定采用 `{from: "/input/topic"}` 或 `{value: "literal"}`，二者互斥；只读取 JSON 数据，不支持模板插值、属性访问或调用函数。全局绑定根只含 input、state、nodes；节点条件根只含其已验证 input 与所需受控状态。

| 节点 type | 必需配置 | 输出及失败边界 |
|---|---|---|
| `agent` | agent_ref、model_ref、input/output_schema、bindings、tools | 使用 create_agent 与结构化输出；结果校验失败走节点错误策略 |
| `branch` | input_schema、bindings、ordered rules、default_to | 返回 `{matched:boolean,route:string}`；第一个 true 路由；非 boolean 或缺数据报错 |
| `approval` | input/output_schema、bindings、prompt、decision_field | interrupt 等待结构化用户输入；这是流程输入，不隐含高危操作批准 |
| `mcp_tool` | server_ref、tool_name、input/output_schema、bindings | 用已选 MCPAdapter；实际参数仍经工具权限与审批入口 |
| `subgraph` | workflow_ref、workflow_digest、input/output_schema、bindings | 编译时解析固定版本及接口；显式子图可内部断点，不能运行时替换代码 |

V1 导入、保存校验和执行入口都拒绝 `type: code`，返回 `node_type_not_supported`，details 包含 `node_id,node_type,current_phase: V1,supported_phase: V2`；不能静默忽略节点或用 Agent/Shell 自动代跑。V2 保留 Python/JS 代码、类型化 JSON I/O、隔离运行时和依赖构建的原始目标；V1 的显式 run_shell 工具与 Plugin 独立依赖不受此阶段迁移影响。

`on_error.mode` 为 pause/terminate/skip；skip 必须提供静态且通过 output_schema 的 `replacement_output`。错误输出不存在时不继续运行依赖该输出的节点。默认 pause，不能用模型提示词自行决定绕过。

条件解释器已由 D35 选为 `python-jsonlogic`，使用其 OperatorRegistry、类型检查和求值；PyYAML 负责受控 YAML 解析，jsonschema 负责 JSON Schema 验证，Pydantic 2 定义公共数据契约。Zeek profile 仅允许经核验的布尔/比较/有界字段访问，限制表达式长度、深度和输入规模，不开放 map/reduce/自定义 Python operator；精确锁版及组合验证尚未执行。

示例使用已选解释器的 JSON Pointer 变量格式，区别于一般 JS JSONLogic 的点路径；不承诺完整 JS 兼容或原生硬成本预算。[官方操作符机制](https://jsonlogic.readthedocs.io/latest/usage/index.html)、[变量路径](https://jsonlogic.readthedocs.io/latest/usage/resolving_variables.html)

循环必须声明 counter、最大迭代和唯一回边；计数由受控图节点更新，不能由 LLM/代码输出修改。每次进入循环体计一次，达到上限后下一次回边暂停。未登记环、跨环交叉回边或无界嵌套环在 V1 编译时拒绝。

reducer 从固定目录选择：单写 replace；不相交键合并 merge_disjoint；按稳定业务 ID 合并并排序的 unique_by_id。同键不同值报冲突；禁止依到达顺序覆盖及用户导入 reducer callable。节点结果按 invocation/iteration 保存，最新输出投影仅在该节点完成后更新。

## 10. 五种 V1 类型的六节点 YAML 示例

以下纯英文数据示例演示 schema，不是已安装可运行工作流；Agent、模型、MCP 服务和子图引用必须先解析成功。模型生成短文，只读 reviewer Agent 审查后可有界修订，用户确认后调用格式化工具及固定子图。六个节点覆盖五种 V1 类型，其中两个为 Agent；不包含 code 节点。

```yaml
schema_version: "zeek.workflow/1"
id: "reviewed-note"
version: "1.0.0"
$defs:
  Topic:
    type: object
    required: [topic]
    properties: {topic: {type: string, minLength: 1}}
    additionalProperties: false
  Draft:
    type: object
    required: [text]
    properties: {text: {type: string}}
    additionalProperties: false
  Score:
    type: object
    required: [accepted]
    properties: {accepted: {type: boolean}}
    additionalProperties: false
  Decision:
    type: object
    required: [approved]
    properties: {approved: {type: boolean}}
    additionalProperties: false
input_schema: {$ref: "#/$defs/Topic"}
output_schema: {$ref: "#/$defs/Draft"}
state_schema:
  type: object
  properties: {reports: {type: object, additionalProperties: {type: string}}}
  additionalProperties: false
reducers: {reports: {kind: merge_disjoint}}
entry: draft
nodes:
  draft:
    type: agent
    agent_ref: "builtin:build"
    model_ref: "provider:default"
    permission: workspace_readonly
    tools: []
    input_schema: {$ref: "#/$defs/Topic"}
    output_schema: {$ref: "#/$defs/Draft"}
    bindings: {topic: {from: "/input/topic"}}
    prompt: "Write a short note for the supplied topic."
  score:
    type: agent
    agent_ref: "builtin:code-reviewer"
    model_ref: "provider:default"
    permission: workspace_readonly
    tools: []
    input_schema: {$ref: "#/$defs/Draft"}
    output_schema: {$ref: "#/$defs/Score"}
    bindings: {text: {from: "/nodes/draft/output/text"}}
    prompt: "Review the note and return whether it is clear and complete."
    on_error: {mode: skip, replacement_output: {accepted: false}}
  route:
    type: branch
    input_schema: {$ref: "#/$defs/Score"}
    bindings: {accepted: {from: "/nodes/score/output/accepted"}}
    rules:
      - when: {var: "/input/accepted"}
        to: approve
    default_to: draft
  approve:
    type: approval
    input_schema: {$ref: "#/$defs/Draft"}
    output_schema: {$ref: "#/$defs/Decision"}
    bindings: {text: {from: "/nodes/draft/output/text"}}
    prompt: "Approve this note for formatting."
    decision_field: approved
    on_reject: terminate
  format:
    type: mcp_tool
    server_ref: "local-format"
    tool_name: "format_note"
    input_schema: {$ref: "#/$defs/Draft"}
    output_schema: {$ref: "#/$defs/Draft"}
    bindings: {text: {from: "/nodes/draft/output/text"}}
  summarize:
    type: subgraph
    workflow_ref: "builtin/text-summary@1.0.0"
    workflow_digest: "sha256:2222222222222222222222222222222222222222222222222222222222222222"
    input_schema: {$ref: "#/$defs/Draft"}
    output_schema: {$ref: "#/$defs/Draft"}
    bindings: {text: {from: "/nodes/format/output/text"}}
    state_writes: {reports: {summary: {from: "/output/text"}}}
edges:
  - {from: draft, to: score}
  - {from: score, to: route}
  - {from: approve, to: format}
  - {from: format, to: summarize}
  - {from: summarize, to: END}
loops:
  - id: improve
    counter: improve_iteration
    entry: draft
    back_edge: {from: route, to: draft}
    initial: 0
    max_iterations: 3
    on_exhausted: pause
output_bindings: {text: {from: "/nodes/summarize/output/text"}}
```

branch 输出为固定内置 schema；`state_writes` 的 `/output` 指当前节点已验证输出，其余绑定不能读取此根。此例的 reports 仅一条写入，演示 reducer 声明；并发多节点写同名键不同值时必须失败，不能后到覆盖。

approval 仅在 approved=true 时走正常边，false 按 on_reject 结束。branch rules/default_to 已是条件边，不在 edges 再添加重复出边；loop 只约束已声明回边，不产生第二套调度器。

## 11. 校验与原生图编译

1. 安全解析 YAML，限制大小/深度和别名展开，拒绝自定义标签及重复键；规范化 JSON 后计算文档 digest。
2. 校验文档/节点 schema，V1 遇 code 返回 `node_type_not_supported(current_phase=V1)`；解析本地 `$ref` 并生成绑定输入类型图，未知资源、变量或输出字段报定位诊断。
3. 固定 Agent/Provider/工具/子图版本，检查实际能力和父级权限交集；递归子图引用循环在编译时拒绝。
4. 受限 JSONLogic registry 建树、类型检查，要求最终 boolean；校验所有条件目标、默认边、循环计数及 skip 替代输出。
5. 多写 State 字段必须配置确定性 reducer；循环可重复输出写入按显式迭代键隔离，计数和 Run 元数据仅由宿主编排层写入。
6. 构造 StateGraph 的已知节点、条件边、显式子图和循环控制节点；Agent 节点使用 create_agent，审批用 interrupt/Command，fan-out 用 Send。
7. 记录 compiler_version、document_digest、全部资源 digest 与依赖锁摘要，调用原生 compile；运行前校验输入，节点间和最终输出再次校验。
8. 调试停在 super-step 或显式节点边界；State 检查器读取公开 JSON 投影。恢复使用相同编译身份，不能悄悄升级子图继续旧 checkpoint。

严禁 `eval`、`exec`、由 YAML import Python 对象、字符串拼接生成宿主表达式或加载用户 reducer 函数。D29 的自由 Python/JS 工作流节点及镜像/依赖构建属于 V2；V1 工作流不暴露此执行入口。JSONLogic 库选择不改变这一边界，Agent 的显式 Shell 工具仍经过既有权限和执行入口。

## 12. 保留、迁移与验收

D27 默认：SSE 事件7天；每执行线 checkpoint 目标100个但保护依赖；升级备份5份；会话/记忆不自动删除。Snapshot、Artifact 和消息冻结版本按引用保留，缓存可重建；这些策略不能用一条全局 TTL 混同。

checkpoint 清理经所选 Saver 的公开能力执行，若缺少安全粒度则保留并报告超过目标，不直接 SQL 删除框架表。D32 已确认增量优先原生 DeltaChannel 实测、保护祖先依赖，V1 仅留接口；不能提前启用未经验证的磁盘格式或先自建 JSON Patch saver。

升级先创建一致性备份并保存应用/框架包版本清单；应用迁移与框架 setup 各管所属 schema。迁移失败不启动执行任务；回滚不得用新版本已写坏的数据覆盖唯一可用备份。数据库恢复后切换事件 epoch，旧 SSE cursor 返回过期。

离线恢复入口及防重放规则见[数据库恢复](../core-service/features/database-restoration.md)：恢复前持有目录锁，暂存迁移与校验通过后保留原始文件救援副本；恢复后先审核启用，再显式恢复旧任务。数据库之外的文件、凭据设施和外部效果须另行核对，旧配置写入不能随启动自动执行。

实施后按最小影响范围验证：同库初始化与恢复、审批/幂等事务、Store journal 与索引重建/删除抑制、消息分叉冻结及未闭合工具投影、重命名/二进制 apply 冲突、配置省略/null/空列表、五种 V1 类型/拒绝 code/有界循环/reducer冲突/skip类型、固定子图恢复与依赖保护。

当前仅形成 Markdown 规格与英文 YAML 数据示例，未创建实现代码、安装依赖或运行测试；不宣称这些约束已经通过验收。D28–D35 的网络、阶段、恢复、Shell、V2、凭据、搜索和技术栈决定已同步；V1 五种节点类型及拒绝 code 不变。本文待用户整体确认，随后另行取得实施授权；精确锁版和本地兼容验证属于实施工作。


## I09c/I09d 存储落地补充（2026-09-07）

迁移 0018 以 zeek_changesets/zeek_changeset_files 保存不可变提案和独立的审核/applied 状态；WorkingCopy 的 capture_job_id 是持久采集预留，zeek_apply_owners 按工作区保存唯一合入 Job。后台进程写入租约随 I11 接入，不能绕过采集预留。

每个合入条目复用 Operation 的稳定逻辑键和结果记录。成功集合生成新的累计 Snapshot，旧快照不覆盖；重启后根据同一 Job 的成功收据重建进度，不重复写项目文件。Snapshot/Artifact 的保留引用保护提案、初始基线和累计基线。

创建请求默认比较当前累计基线；显式刷新目标基线用于冲突后重新审核，保留初始快照。目录操作不递归删除，文件/目录替换要求选择结构依赖并检查未审核子项。unknown 先核对，明确放弃时只结算已成功项，不继续剩余文件。
