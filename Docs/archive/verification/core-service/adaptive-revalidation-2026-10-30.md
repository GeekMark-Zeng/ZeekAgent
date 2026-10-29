---
status: historical
reviewed: 2026-10-30
---

# 自适应验证的多类型项目复验

本记录接续[前一批验收](adaptive-verification-2026-10-30.md)，区分已经通过的自动化、真实任务和仍在进行的验证。当前实现见[自适应验证](../../../implementation/core-service/adaptive-verification.md)及[工作区与工具](../../../implementation/core-service/workspace-and-tools.md)。本轮没有清理开发数据库、变更数据库格式或覆盖无关工作区文件。

## 历史失败项复跑

从上一轮全量 JUnit 提取原 27 个失败／错误用例，使用新的测试临时目录复跑，而非再次重复整个全量集合。26 项通过，嵌套 Workflow 收到引导的一个分支再次在八秒测试等待中超时；独立复现仍超时。数据库事件显示两个嵌套模型已经执行，引导被应用，但测试提前取消了尚未收束的持久化阶段。测试本来检查输入隔离及旧输出被替换，不定义八秒性能承诺。后续针对该测试的等待修正及验证单独记录，不改生产运行时限。

原始证据位于 `.dev/core-service/reports/adaptive-revalidation-20261030/`；首次 27 项日志为上一级 `adaptive-prior-failures-20261030.log`，JUnit 为 `prior-failures.xml`。环境跳过的 SDK／平台矩阵不计为已通过。

## 原子替换的路径对比与修复

新增真实原生 `WorkspaceExecutor` 探针，在私有 scratch 创建两个文件，真正执行 `os.replace`、检查新内容及源文件消失，再删除目标；同时确认原始项目路径不可改写，进程结束后私有路径已清理。覆盖普通命令和只读验证两种策略，没有 mock 替换操作。

| 所属测试路径 | 修复前结果 | 说明 |
| --- | --- | --- |
| 仓库 `.tmp` | 两项通过 | 不能据此否认上次真实任务的失败 |
| 开发 profile 的独立 `process-probes` | 两项在真正 `os.replace` 处报 WinError 5 | 与上一轮症状一致，创建和写入已成功 |
| 标准用户临时目录 | 两项通过 | 同一执行器、同一权限策略、同一探针 |

首次探针直接使用容器重定向后的 `TEMP`，还发现该嵌套目录不一定已创建；明确创建后才继续比较原子替换。另一次 profile 测试因测试父目录未创建而在夹具设置中失败，修正测试设置后才复现上表的真正 WinError 5。这些设置失败不作为产品验证结果。

读取目录权限掩码确认 profile 与标准临时目录的继承方式不同，但没有修改任何 ACL，也不据此断言具体内核拒绝点已经证明。修复只将每次执行的私有目录放在系统标准临时父目录中，继续使用原 MXC/PSEC 和 Job。仅授权本次随机 scratch，固定输入及宿主拒绝规则不变。父目录若位于项目或拒绝源路径中，则启动前拒绝。

原 profile 路径复验两项通过；相关原生进程、Node 子进程和工作区 Shell 集合 30 项通过；随后新增临时目录重叠拒绝分支，与原子替换及正常清理共四项通过。取消／超时测试还读取实际子进程报告的临时路径，确认所属进程树停止后该路径消失，两项通过。集合有重叠，不相加为唯一用例总数。证据包括 `scratch-profile-final.xml`（修复前失败）、`scratch-profile-fixed.xml`、`workspace-boundary.xml`、`scratch-overlap.xml`、`scratch-stop-cleanup.xml`。

模块边界、Ruff 及严格类型检查（1,164 个源码文件）通过；wheel 构建通过。一次 uv 构建因其默认 AppData 缓存原子替换同样被拒而失败，随后直接使用项目已有构建后端完成 wheel，没有放宽权限或改 SDK 版本。

此时真实客户端仍在运行旧冻结实现，不能将探针通过当作旧 CLI 完整验收已通过；重建后的项目复验另行记录。

## 真实项目矩阵

| 类型 | 独立目录 | 运行 |
| --- | --- | --- |
| Node.js 资源调度库 | `adaptive-scheduler-lab-20261030` | `run_06c5dbbe4eca4990ad0dccfb0621bbee` |
| 离线 SVG 迷宫编辑器 | `adaptive-maze-editor-20261030` | `run_f101be297cd6417ab157ab86105373b4` |
| 上轮 Python 对账 CLI | `adaptive-ledger-lab-20261030` | 待重建后的完整复验 |

这些任务由 Computer Use 在现有 ZeekTest 工作区提交；开发目录互不覆盖。Node 任务已经暴露“仅创建”范围与新项目迭代修正之间的解释问题，目前通过原提问通道澄清，并以原 Run、generation 1 继续；不将其写成完全无人干预成功，也不将排队或等待答复的时长算成主动模型耗时。最终结果、耗时及剩余问题在完成后追加。
