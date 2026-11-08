---
status: current
reviewed: 2026-11-08
---

# 当前存储、缓存与恢复边界

## 数据组成

CoreService 使用单服务实例锁、SQLite WAL、原生 LangGraph Saver/Store、操作日志和内容寻址存储。业务状态、执行代次、检查点、消息流、产物与保留引用共同构成恢复依据，不是只保留聊天文本。

业务短查询通过 16 个连接的有界异步池复用 SQLite 连接，等待超过 15 秒返回明确容量错误；连接归还先 rollback，异常游标持有时的最终关闭回滚仍保留。原生 Saver／Store 独立连接、业务与检查点共享写锁、BEGIN 重试及不重放事务正文规则不变。连接池不等于允许多条业务写事务无序并行，容量和验证方法见[并发验收](../../verification/concurrency.md)。

当前数据库格式为 `current-11`，来源是 [storage/persistence/database_schema.py](../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)。不匹配的旧格式会拒绝启动，没有静默升级、自动清空或旧图兼容执行。唯一显式迁移入口是离线 `database compact`：同一框架版本的 `current-10` 可以无损转换检查点存储，不改图和任务身份。正常客户端使用默认数据目录，独立服务使用显式目录或 `~/.zeek`；详细路径见[开发指南](../../guides/studio-development.md)和[服务指南](../../guides/core-service.md)。

开发库初始化、删除凭据及恢复备份是不同维护操作。历史用户授权只属于当次操作，不能从旧文档推导当前仍允许清理数据。项目文件、外部服务与系统凭据状态不能由数据库快照自动回滚。

## 消息和检查点

消息流保存稳定来源、版本和发布身份。最终答复发布核对 Run、代次、配置及待处理输入；已有同一来源的发布复用，冲突结果不能追加为第二次交付。SSE 是带游标的投影，客户端通过一致快照补齐缺失事件。

恢复沿用原生检查点和已保存工具回执，保留权限、任务合同、文件归属及冻结输入。已完成操作不会重放；运行中、已失败、被取消和结果未知分别处理。恢复前需核对现有配置、文件与外部效果，不能因为检查点存在就跳过这些条件。

原生检查点和 pending writes 的较大序列化负载使用库内内容寻址块去重，并做无损压缩。重复图片、源码和上下文只保存共享字节；读取时在同一个 SQLite 读快照内完整还原并验证摘要，然后才交给原有序列化器。不会缩图、截断上下文或减少模型输入。原有检查点保留数量、固定引用、分叉和暂停任务保护不变；维护只回收引用计数为零的负载与数据块。具体表、事务和验证边界见[检查点存储与无损压实](checkpoint-storage.md)。

## 缓存与持久引用

`task-workspaces/<task_id>` 是可重建候选缓存。回收器核对任务状态、占用、发布回执、恢复字节、路径与链接安全后清理；活动或结果未知的目录保留。持久快照和仍被引用产物不适用候选软容量淘汰，具体规则见[缓存保留](task-cache-retention.md)。

验证 scratch 在所属进程收束、证据导入后清理。无引用字节由独立回收器检查持久引用和并发变化后回收；不是按文件年龄直接删除。缓存空间目标不等于整个数据库或历史总量的硬上限。

## 在线删除与长连接

工作区删除先检查所属运行、子 Agent、占用、进程及结果未知的操作，再在短事务中隐藏工作区和会话；项目目录始终保留。单会话删除接受后交给可恢复的 `session_delete` Job 回收私有记录，共享消息、产物引用与原项目文件保留。遇到活动或结果未知的操作仍明确返回阻塞项，不强制删除或伪造任务结束。

普通请求和执行任务继续通过维护门禁与物理回收互斥。全局事件、浏览器事件以及工作区 `file-events` 观察流不持有覆盖整个连接生命期的读租约。文件观察流只发送失效通知，不返回文件内容或路径；发布时仍复核工作区登记及目录身份，删除登记后停止通知。否则文件树打开的长连接会让物理回收永久等待，而排队的回收又会阻挡后续发送消息、删除等写请求。

健康、清理 Job 状态以及工作区／会话基本信息、会话活动投影在物理回收期间保持可查询。这些路由只读取数据库元信息，继续核对可见性，已删除记录仍返回 404；消息正文、文件和普通写请求继续遵守维护门禁。

会话清理等待空闲时不抢占前台写入队列。先在锁外收集已经封闭的会话归属、候选产物和事件主键，重新确认没有活动占用后保存清理清单。事件、私有表记录和会话关联按最多 128 行一批提交；共享消息按最多 8 条一批核对和回收。每批释放维护锁及数据库写锁，阶段游标和消息计数与相应删除在同一事务中提交。流片段等大量叶记录用父身份限定范围，不把每个片段复制进清理日志；没有游标变化的批次不重复改写日志。当前正在清理的自身树链接先在已删除会话的范围内解除，以便跨批次保持外键完整性。

产物引用判断只把候选记录载入 Python；SQLite 在其余 JSON 中投影精确匹配的候选身份，候选之间的引用与快照固定引用按队列传播。仍需读取相关数据库页，但不再把整个产物库载入内存或反复在 Python 中遍历。共享字节标记使用允许前台读写的共享租约，快照清单在受控线程读取，并按摘要与长度去重。目录标记完成后，在同一读连接上核对 `PRAGMA data_version`，并在持有业务写锁时重新确认后才提交目录回收；字节回收同样在独占区复核版本，有并发提交或仍有读者则重新标记。取消会等待文件线程收束，原清理日志仍可继续执行。

任务缓存清理保留原路径、链接、项目重叠及文件锁检查。已撤销会话的私有检查点在线程级回收时继续使用 Saver 的写锁、业务写入排序、引用计数和取消收束，不占用全局文件维护门禁。数据库仍保持 `current-11`；旧版完整 `cleanup` 日志直接续清，新分阶段日志独立保存进度，不迁移或重建原库。

调度器给 `session_delete` 一个独立且最多一项的后台名额，普通 Job 仍按原 `max_workers` 限制。清理等待空闲时不会占满模型测试、工作副本等前台依赖的全部名额，也不并行重复扫描多个会话。工作区逻辑删除不再等待已删除会话的内部清理 Job；真实活动任务、文件占用及这些 Job 关联的未知效果仍会阻止删除。

## 显式离线维护

先停止服务，再使用 `zeekagent database --data-dir PATH` 的 `backup`、`compact`、`validate`、`restore`、`status`、`activate`、`recover` 子命令。参数以 `database_cli.py` 或 CLI 帮助为准。备份产生一致 SQLite 副本与清单；恢复校验格式、SQLite 完整性及检查点共享块摘要，通过恢复日志管理替换中断。`compact` 保持业务状态不变，不触发恢复后的任务重新执行或外部效果回滚；成功后原库仍在 `rescue_<id>` 中保留，活动数据库变小不等于这份回退文件自动消失。

恢复后先审核报告，再用明确的 restore ID 和 review digest 启用。待处理任务仍需显式恢复；数据库替换不自动重跑任务，也不替代文件、凭据、配置和外部效果对账。中断替换通过 `recover finish|rollback` 处理，不能手工拼接 WAL 或把未知状态当成空库重建。

主要实现：[service/application/database_maintenance.py](../../../CoreService/src/modules/service/internal/application/database_maintenance.py)、[storage/persistence/backups.py](../../../CoreService/src/modules/storage/internal/persistence/backups.py)、[service/application/checkpoint_retention.py](../../../CoreService/src/modules/service/internal/application/checkpoint_retention.py)、[service/application/blob_retention.py](../../../CoreService/src/modules/service/internal/application/blob_retention.py)、[agent/runtime/delivery_publication.py](../../../CoreService/src/modules/agent/internal/runtime/delivery_publication.py)。会话清理只处理应用拥有的私有数据，不删除工作区项目目录。
