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

健康和清理 Job 状态在物理回收期间保持可查询。长连接豁免只针对上述只读通知路由，没有放开普通文件读取、写请求、权限验证或共享引用回收门禁。

会话清理等待空闲时不抢占前台写入队列。私有记录、任务缓存与检查点仍在独占区按日志回收；后续全库共享字节标记改用允许前台读写的共享租约，快照清单在受控线程读取，并按摘要与长度去重。标记完成后只尝试短暂取得独占区，在同一 SQLite 连接上重新核对 `PRAGMA data_version`，一致才删除未引用字节；期间有新提交或仍有活动读者则保留日志、等待空闲并重新标记，不信任旧扫描结果。取消会等待文件线程收束，不让回收与未结束的磁盘读取并行。

## 显式离线维护

先停止服务，再使用 `zeekagent database --data-dir PATH` 的 `backup`、`compact`、`validate`、`restore`、`status`、`activate`、`recover` 子命令。参数以 `database_cli.py` 或 CLI 帮助为准。备份产生一致 SQLite 副本与清单；恢复校验格式、SQLite 完整性及检查点共享块摘要，通过恢复日志管理替换中断。`compact` 保持业务状态不变，不触发恢复后的任务重新执行或外部效果回滚；成功后原库仍在 `rescue_<id>` 中保留，活动数据库变小不等于这份回退文件自动消失。

恢复后先审核报告，再用明确的 restore ID 和 review digest 启用。待处理任务仍需显式恢复；数据库替换不自动重跑任务，也不替代文件、凭据、配置和外部效果对账。中断替换通过 `recover finish|rollback` 处理，不能手工拼接 WAL 或把未知状态当成空库重建。

主要实现：[service/application/database_maintenance.py](../../../CoreService/src/modules/service/internal/application/database_maintenance.py)、[storage/persistence/backups.py](../../../CoreService/src/modules/storage/internal/persistence/backups.py)、[service/application/checkpoint_retention.py](../../../CoreService/src/modules/service/internal/application/checkpoint_retention.py)、[service/application/blob_retention.py](../../../CoreService/src/modules/service/internal/application/blob_retention.py)、[agent/runtime/delivery_publication.py](../../../CoreService/src/modules/agent/internal/runtime/delivery_publication.py)。会话清理只处理应用拥有的私有数据，不删除工作区项目目录。
