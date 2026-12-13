---
status: current
reviewed: 2026-12-12
---

# 检查点存储与无损压实

## 目标与边界

长任务中，相同图片、工具结果和消息会进入连续的 LangGraph 检查点；并行 `Send` 的待执行参数还可能再次包含这些内容。原先每行保存完整序列化字节，导致历史体积随重复上下文快速增长。本实现优化存储表示，保持图状态、检查点身份、父链、metadata、pending writes 和原始序列化字节不变。

不修改模型输入、图片分辨率、Token 配置、质量门禁、权限、文件归属或隔离规则，不改变主／子智能体的调度合同。不减少默认每线程 100 个检查点，也不删除受保护的恢复点、分叉点或暂停任务历史。这里的压缩是可逆的字节压缩，与模型上下文摘要不是同一种机制。

## 继续执行时的读取和归属

[运行调度器](../../../CoreService/src/modules/service/internal/runtime/dispatcher.py) 区分排队取消、父任务等待子任务、执行协程异常退出。最后一种情况会复查执行所有者与代次，停止相应的进程和子任务，在同一事务内将该运行未结案的尝试、半截回复和主调用标为中断，并发出恢复事件。此时用户能看到部分输出和待核对状态，系统不会重复调用模型、虚构用量或认定未知操作已经完成。服务重启时复用同一套[中断处理](../../../CoreService/src/modules/storage/internal/application/interrupted_executions.py)，只有独占启动阶段可以全库查找中断记录。[调度故障回归](../../../CoreService/tests/runtime/test_dispatcher_recovery.py)

HyperAgent 控制扫描失败时仍处理普通取消。有独立准入检查时，只领取通过检查的普通任务，保留工作区独占、共享执行名额和启动恢复限制。准入检查不可用时暂停本轮派发，下一次唤醒再试。

普通恢复、工作流单步、审批后继续和子任务唤醒共用[恢复队列](../../../CoreService/src/modules/storage/api/continuation_queue.py)。业务层先核对确认过的检查点、审批、原任务约束和未结算效果。存储层在同一事务内保存继续执行的请求和独立派发标识，提交后叫醒调度器。重复提交同一幂等请求不会再次入队。首次执行查不到已领取的恢复请求时只读，不排队争用业务写锁。

每次完成只消费当前运行、代次、调用和派发标识相符的记录。即使用户再次从同一检查点发起恢复，先前执行的迟到收尾也不能消费后来的请求。没有派发标识的旧记录继续按原检查点定位。内部协调等待期间只允许确属同一运行和代次、调用标识明确且租约有效的子任务持有正在执行的效果。未知效果仍须先核对。[继续执行回归](../../../CoreService/tests/runtime/test_run_continuation.py) · [效果归属回归](../../../CoreService/tests/api/test_operations.py)

恢复工具调用来源时，[检查点读取接口](../../../CoreService/src/modules/storage/api/checkpoint_heads.py)先选中每个命名空间的最新检查点，再校验和解码这些记录及其待处理写入。最新记录属于其他调用时不会回退寻找旧答案。历史浏览、回放和指定检查点读取仍可访问保留的历史版本，受租约约束的读取继续经过原有线程检查。

隔离回放在同一线程中写入 4 个命名空间，每个 50 个检查点，每个检查点包含 64 KiB 消息。取回同一组 4 条消息，预热一次后重复 5 次，读取中位耗时从 91.49 ms 降至 3.75 ms。该数据只衡量恢复消息来源的查询，不含模型推理。[工具历史回归](../../../CoreService/tests/runtime/test_continuation_tool_history.py)

## 实现位置与调用

以下路径以 `CoreService/src/modules/` 为根：

| 代码位置 | 职责 |
| --- | --- |
| `storage/internal/persistence/checkpoint_saver.py` | 业务写锁、原生连接锁、租约 fencing、取消后的提交或回滚收束。 |
| `storage/internal/persistence/checkpoint_io.py` | 与固定版本 SQLite Saver 对齐的读写、写入幂等、metadata 查询、父链和增量通道读取。 |
| `storage/internal/persistence/checkpoint_codec.py` | 不构造 Python 对象的 MessagePack 边界扫描、分块、SHA-256 和无损 zlib 编解码。 |
| `storage/internal/persistence/checkpoint_payloads.py` | 库内负载、块及引用关系的 SQL、原子计数与有界回收语句。 |
| `storage/internal/persistence/checkpoint_payload_validation.py` | 离线核验引用计数、完整负载和每块摘要。 |
| `storage/internal/persistence/checkpoint_compaction.py` | 从停止服务的数据库生成逐条核验的压实副本。 |
| `storage/api/checkpoint_compaction.py` | 暴露给服务维护模块的单一压实接口。 |
| `service/internal/application/database_maintenance.py` | 独占维护锁、磁盘预检、保留原库和复用既有替换／恢复日志。 |

正常执行仍调用 `ManagedSqliteSaver` 的 LangGraph 接口；业务模块不直接读取共享块。业务状态和块均在同一个 SQLite 文件内，备份仍然是自包含的数据库，原图附件／文件产物原有的保留规则也继续生效。

## 存储格式

检查点分块格式在 `current-11` 引入，后续至 `current-26` 均沿用这一格式，只支持已验证的 `langgraph-checkpoint-sqlite 3.2.0`。小于 2 KiB 的序列化值直接使用原有格式；更大的值分为不超过 256 KiB 的块。MessagePack 的大字符串／二进制叶子是稳定切分边界，构造器扩展内的嵌套值同样可以分块。未知格式或无法识别的扩展作为不透明字节保留。所有内容都能按原顺序恢复，阈值只影响存储方式，不限制内容大小。

| 表 | 保存内容 |
| --- | --- |
| `checkpoints` / `writes` | 原身份和元数据不变；大值的 type 为 `zeek-checkpoint/1`，BLOB 保存负载摘要。 |
| `zeek_checkpoint_payloads` | 原序列化类型、总字节数、有序块摘要清单及负载引用计数。 |
| `zeek_checkpoint_chunks` | 去重数据块、原字节数、编码方式、块引用计数。只在 zlib 比原值小时使用压缩。 |
| `zeek_checkpoint_parts` | 每个负载使用的数据块集合；清单中允许一个块出现多次。 |

主消息和 `Send` 参数即使重复包含同一原图，也会引用同一组数据块。摘要覆盖序列化类型和原始负载，读取验证每个块与完整负载；缺块或损坏会阻止恢复，不能忽略错误继续执行。此机制不增加反序列化权限或新的可执行对象白名单。

## 事务、清理与恢复

写入数据块、负载、原生检查点／中间写入、引用计数属于同一个 SQLite 事务。沿用原业务写锁顺序与子任务租约验证；取消必须等提交或回滚收束后才传播。正常中间写入保留首次成功结果，保留通道依旧按原生 Saver 的规则更新，防止恢复重复覆盖已完成操作。

读取检查点及其数据块使用同一 SQLite 读快照，避免并发历史清理删掉刚查到的负载。`alist`、按 checkpoint ID 读取、历史父链和原生增量通道均通过同一还原路径。

原有保留策略决定哪些检查点可删；SQL 触发器同步更新引用计数，独立维护批次只删除零引用负载和块。删除一个线程不会删除另一个线程仍引用的内容。每批回收数量有界，释放的 SQLite 页面可以后续复用；数据库文件立即缩小需要显式离线压实，不在任务运行时执行全库 VACUUM。

## 现有数据库的处理

在独立服务的 Python 环境中运行：

```powershell
python -m zeekagent database --data-dir 'C:\path\to\data' compact
```

1. 获得既有 `service.lock`；服务仍运行、未完成数据库恢复或格式／框架版本不兼容时拒绝操作。维护路径不允许符号链接、junction 或共享硬链接文件。
2. 检查临时空间，在同一数据目录下创建独立暂存目录，使用 SQLite backup API 取得一致副本。`current-10` 至 `current-25` 都可在压实时升级，`current-26` 可直接压实。
3. 转换副本内检查点和 writes，每条转换都从实际写入的块还原，并与原字节完全比较。行数、身份、元数据、业务表和配置不变。
4. 在副本上 `VACUUM INTO`，再做 SQLite 完整性、外键、引用计数、块摘要和全负载验证。
5. 复核原数据库与 WAL 的文件身份、长度和修改时间，保留原数据库及 WAL／SHM 文件集合到 `rescue_<id>` 后再次复核。若另一个绕过服务锁的进程改写原库，拒绝用旧副本覆盖更新。通过既有 durable journal 安装新库；替换中断时启动被拦截，可使用 `database recover finish` 或 `database recover rollback`。
6. 输出原大小、活动库大小、保留检查点数量及回退目录；不自动删除这份原库。成功压实不自动恢复暂停任务，不回放工具，不改工作区项目文件。

磁盘容量分别统计活动库和保留的原库。回退后使用与原格式兼容的服务，或再次执行显式升级。常规 `database backup` 生成带摘要的备份，离线还原时会验证共享负载完整性。[存储与恢复](storage-and-recovery.md)

## 验证要求

回归覆盖重复原图与 `Send`、pending writes、未知序列化字节、缺块失败、共享负载最后一个引用回收、并发读／清理、租约 fencing、取消／提交失败、原生中断恢复及分叉、增量通道、旧库迁移、业务／记忆保留和替换中断回滚。容量比较必须同时报告活动库与保留的回退副本，不能把减少逻辑重复误报为已经释放全部磁盘空间。

SQLite 压实使用官方 [VACUUM INTO](https://www.sqlite.org/lang_vacuum.html) 行为；引用计数依赖事务内 [SQL 触发器](https://www.sqlite.org/lang_createtrigger.html)。
