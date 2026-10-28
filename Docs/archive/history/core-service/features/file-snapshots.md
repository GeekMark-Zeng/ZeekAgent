---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 文件快照内容底座

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> rc.73 更新：新任务已改为[直接读写工作区](../workspace-tool-evolution.md)。下文工作副本及审核应用流程保留为历史实现与恢复说明。

[返回文档总索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [实施记录](../implementation.md)

当前工作副本、文件工具前后快照、审核/分叉与运行边界均已接入。以下 I09a/I09b 是早期分步记录；本次文件回执和快照缺失的恢复规则见文末 I26g4b，最终发布状态以任务清单为准。

## 已实现：I09a

本批交付内部 `SnapshotContentStore`，接收调用方已经取得的文件字节，不遍历工作区或执行 Git。它复用附件的 `BlobStore`，按 SHA-256 去重保存内容；不可变清单记录相对路径、内容摘要、字节数和可执行位，也可保存空目录名称。

文件和目录排序后生成规范 JSON，同样的树不受枚举顺序影响；内容、路径或执行位变化产生不同摘要。发布前逐个核验引用内容，读取时验证清单和文件的长度、摘要及严格 schema。损坏、缺失、重复路径、文件/目录冲突和不支持的清单版本明确失败，既有快照内容不会随新版本发布而被替换。

清单中的路径只是内部相对键，不能直接当作本机路径使用；拒绝绝对路径、父级穿越、反斜杠、冒号、空路径段、NUL 和 `.git` 元数据。尚未实现恢复，因此这些检查不构成实际写文件的路径授权或目标平台兼容性检查。

## 已实现：I09b 工作副本准备

D63–D68 已确认。HTTP 创建工作区会话（包括 Plan）在同一事务中保存 Session、WorkingCopy 和唯一的 `working_copy` Job。Session 返回 working_copy_id；GET `/api/v1/working-copies/{copy_id}` 返回状态、job_id、实际捕获时间、基线、目录及诊断。准备期间 kind/root_path 只是待准备描述，不能用于执行；ready 后 root_path 指向实际完成的尝试目录。

服务后台先采集稳定基线，再创建独立目录；Run 领取查询跳过未 ready 副本，等待不占执行槽。失败保留会话和诊断，使用已有 Job resume 接口显式重试。没有工作区的纯聊天不分配副本。启动时为未归档且缺少副本的旧工作区会话补建准备 Job；旧归档会话重新启用时也补建缺失副本。

普通有提交的 Git 根目录及 linked worktree 使用原生 `git worktree add --detach --no-checkout`，再通过 `read-tree` 初始化索引，由服务写入原始快照字节；不会 checkout/smudge 内容或执行 hooks，不自动 commit/push。unborn 和仓库子目录使用快照，保留明确诊断。稀疏检出、子模块、LFS、未排除的嵌套仓库和非普通文件明确失败。Git 跟踪文件的当前改动、删除及未跟踪未忽略文件均按实际内容处理。

非 Git 目录使用 pathspec 的 GitIgnoreSpec 读取作用域 `.gitignore`；默认排除和额外排除优先于 Git 跟踪状态。默认列表见 `persistence/workspace_capture.py`，包括 node_modules、.venv/venv、常见 Python/uv 缓存、.env 系列（example/sample 除外）、.ssh/.aws/.azure/.gnupg、常见私钥及 credentials 文件。此列表不承诺识别任意业务文件中的秘密。

用户 config.yaml 的 `settings.working_copies` 支持：

```yaml
settings:
  working_copies:
    max_file_bytes: 67108864
    max_files: 100000
    max_total_bytes: 2147483648
    prepare_timeout_seconds: 300
    capture_attempts: 3
    exclude: ["build/"]
    include: [".env", "node_modules/selected-file"]
```

这些是服务启动配置，修改后重启生效。include 是精确相对文件名，可解除默认/ignore 排除，不能解除 `.git` 或显式 exclude；不支持目录通配纳入。项目 `.zeek/config.yaml` 的同名节只能包含 additive exclude，不能通过否定模式或 include 放宽用户规则。服务数据目录不能位于被复制的工作区内部，避免递归采集服务自身数据。

## 持久性与仍未完成的边界

- 普通文件以原始字节保存，硬链接物化为独立文件；非 Windows 平台保存可执行位，Windows 不假装提供 POSIX 权限语义。所有文件和目录必须适合目标宿主，物化路径碰撞或创建失败会使整个准备 Job 失败。
- 采集比较目录清单与文件设备/inode/类型/长度/时间，读取前后还核对文件句柄身份。Windows DirEntry 缓存不包含完整身份，因此使用 Path.lstat；文件句柄核验不混用 Windows 不同 stat 接口的 ctime 定义。持续变化最多重试三次，不提供外部编辑器原子快照。
- 稳定基线先登记 `zeek_snapshots`、Artifact 内容元数据和保留引用，再物化副本。清单自身也保存在共享内容 blob，由 Snapshot 数据库引用定位；不重复写一份 snapshots 目录文件索引。完整性故障拒绝恢复。
- 捕获前失败的重试会重新采集；基线已持久化后重启或物化失败重试复用原基线，即使原目录随后发生变化。每次物化使用新的服务私有 attempt 目录，不覆盖已有内容；取消时等文件线程退出再允许 Job 重新排队。Git 子进程受控终止并回收；每次创建 Git worktree 前重新核对已登记原目录的 device/inode，原目录被替换则拒绝继续。
- 本批不自动删除失败/中断尝试目录及对应 Git 管理记录，避免把仍可能被引用的路径误删；这些残留的保留/回收由 I25 承接。工作副本中的 Git 管理指针不能直接挂进未来容器执行器，受控 Git 工具入口仍由 I10/I11 完成。
- I09c/I09d 已接入[逐文件/整批审核、冲突应用和重命名识别](changesets.md)，并保存提案与累计基线；分叉、工具前后文件快照和运行恢复锚点尚待调用方接入。实际工具派发仍须基于 ready 副本解析执行路径，不能沿用原目录路径作为写权限。

## 框架边界与验证

2026-09-07 通过 `docs-langchain` 和 `reference-langchain` 核对：[LangGraph checkpoint 历史](https://docs.langchain.com/oss/python/langgraph/checkpointers#get-state-history)与 [StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)保存图状态。由此划分职责：图执行线继续使用原生 Saver；宿主文件的内容版本由现有附件存储和本清单层承接，不能把恢复 checkpoint 当作已恢复工作区文件。不引入 Deep Agents。

新增 32 项定向测试通过，覆盖重建 Store 后读取、原始二进制/换行/空文件、执行位、内容去重、版本独立性、路径及树冲突、缺失/损坏内容、规范编码和不可变模型。Ruff、格式与 mypy（156 个源文件）通过。本批是未接入运行链的独立底座，无数据库迁移或共享代码修改，未执行完整套件。


原生 Git 行为核验（2026-09-07）：使用 [worktree 的 detached/no-checkout](https://git-scm.com/docs/git-worktree)、[read-tree 索引初始化](https://git-scm.com/docs/git-read-tree)、[check-attr 批量属性读取](https://git-scm.com/docs/git-check-attr)；已在 Git 2.55.0.windows.3 的临时仓库运行真实测试。没有在用户项目中创建额外测试 worktree，也未进行网络下载、提交或推送。


I09b 最终验证：一次完整回归 576 项通过、3 项宿主权限跳过；随后旧会话/恢复源身份修复分别通过 27 项和 2 项定向测试。Ruff/格式/mypy（165 源文件）、OpenAPI rc.12 标准和等价性检查通过。macOS/Linux 及容器尚未实机验证。

## 文件工具回执与缺失快照（I26g4b）

适用于工作副本内的 write_file、edit_file、delete_file、delete_directory。结果核对与正常回执、重复调用共用效果身份和字段约束；收到无效成功结果时保持 unknown，不提前关闭修正入口。

| 字段 | 约束 |
|---|---|
| operation_id / path / status | 对应原 Operation、原相对路径与 succeeded |
| digest | 匹配冻结的目标文件摘要；删除为 null |
| before_tree_digest / deleted_entries | 仅目录删除提供，分别匹配冻结子树摘要及变更条目数量；数量必须是 JSON 整数 |
| before_snapshot_id / after_snapshot_id | 完整侧匹配原动作预分配的 ID，不能互换或借用其他快照 |
| before_manifest_artifact_id / after_manifest_artifact_id | 完整侧必须提供对应清单产物 |
| before_file_artifact_id / after_file_artifact_id | 完整侧存在目标普通文件时必须提供；目标缺失或为目录时为 null |
| snapshot_status | 可省略，默认 complete；显式 unavailable 才允许缺少快照侧 |

已有快照必须实际存在且由本操作持有，工作区及产物的 Run/快照归属都一致。清单和所有引用文件通过现有 SnapshotContentStore 校验摘要、长度与规范格式，包含本次未直接修改的文件。随后对照全部冻结变更路径的前/后状态；目录删除的 before 清单还须匹配完整子树摘要，不能遗漏或夹带条目。

客户端通过 `GET /runs/{run_id}/artifacts` 可以分页取得本 Run 操作的前后快照清单及目标文件产物，即使 Operation 仍为 unknown、完整回执尚未保存。查询不逐项暴露快照内其他文件，清单仍可通过产物内容接口读取。新建产物的 origin.snapshot_role 为 manifest/file，并保留 snapshot_id/run_id；旧记录没有 role 时仍可查询，需结合文件名和内容识别。

大文件读取在 SQLite 写事务之外执行。提交时重查快照元数据及所属关系，并复核产物元数据；核对记录、结果、快照与产物保留引用原子保存。错误 ID/归属/状态或字段类型为 422，缺少快照/产物为 404，内容损坏/缺失为 503，期间删除或变更为 409。失败不占用幂等键，修正后可以重新提交。

如果用户确认文件效果已完成，但无法提供某侧可校验快照，可以显式承认历史缺口。例如新文件写入后的快照未落库，前侧清单仍在：

```json
{
  "operation_id": "operation_example",
  "path": "new.txt",
  "status": "succeeded",
  "digest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "snapshot_status": "unavailable",
  "before_snapshot_id": "snapshot_before",
  "before_manifest_artifact_id": "artifact_before_manifest",
  "before_file_artifact_id": null,
  "after_snapshot_id": null,
  "after_manifest_artifact_id": null,
  "after_file_artifact_id": null
}
```

示例放在 OperationResolution.result 中，摘要和已有 ID 必须来自实际冻结动作与保留产物。缺失侧三个引用必须全部为 null，至少缺少一侧；仍提供的另一侧不能跳过验证。服务不会把预分配但未落库的 ID 当作真实快照，不依据计划合成快照，也不把当前目录倒填成旧历史。已有快照内容损坏不会自动降级；需要调用方明确修正回执，承认相应缺口。

核对后原 Run 可显式继续，同一文件操作返回保存的结果并保留 snapshot_status，不再执行写入或删除。后续正常快照捕获可以形成新的消息边界；从新消息分叉恢复该时刻的实际文件状态，包括用户后来编辑的内容。缺失的旧快照仍保持缺失，两者不混淆。

框架核验：[节点重入与幂等](https://docs.langchain.com/oss/python/langgraph/graph-api#re-execution-and-idempotency)、[StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)已通过 docs-langchain/reference-langchain 核对。继续复用 LangGraph Saver 和既有内容存储，没有把图 checkpoint 当作文件系统回滚，也没有引入 Deep Agents。
