---
status: expired
reviewed: 2026-10-13
---

# 显式 Git 写入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[任务清单](../implementation.md) · [API 参考](../../../../reference/api/operations.md#creategitoperation)

`POST /workspaces/{workspace_id}/git-operations` 创建服务拥有的 Git Job。target 只接受已注册工作区 ID 或属于该工作区的就绪原生工作副本 ID，拒绝任意路径。expected_head 使用完整对象 ID；首次提交使用 unborn。本接口以 Git HEAD 作并发前置条件，不使用业务资源的 If-Match。

## 内容与目标

- 原目录 commit 使用接受时冻结的暂存内容，不自动加入未跟踪或未暂存文件。没有选中改动时失败，包括空仓库的空提交。
- 分离 HEAD 的工作副本 commit 明确选择 branch=HEAD。采集当前合格文件与基线的路径并集，使用私有 index 生成 tree，排除路径仍保留原提交中的内容。提交后只替换未被外部修改的副本 index；外部 index 变化或锁占用时保留并报告诊断。
- push/pull 指定已配置 remote 和具名目标分支；push 使用 push URL。一个 remote 有多个目标时要求先消除歧义。支持 HTTPS、SSH 和绝对本地路径，拒绝内嵌密码和自定义 remote helper URL。
- pull 要求 index 与工作目录干净，抓取冻结的远端对象并只允许快进。不会自动 stash、rebase 或创建合并提交。
- force 仅用于 push；main/master 强推进入逐次持久审批，实际派发使用精确远端对象的 force-with-lease。

## 持久化与恢复

冻结 index 登记为保留产物；准备的 index、tree 与 commit 身份保存后才开始引用写入。commit 使用原生 commit-tree/update-ref，后者带旧 HEAD 比较条件；钩子、签名和内容过滤器不执行。

Job 在业务事务内预留工作区写入范围。工作副本还要求没有活动 Run、后台进程或快照采集，并预留副本。已知失败或成功释放预留，待审批和未知结果继续保留。共享 Git 管理目录另有进程文件锁。

每次引用写入、推送或拉取都有 Operation。派发后连接丢失、超时或异常按未知结果处理，不盲目重试。用户核对后通过 Job resume 继续；已确认成功的结果直接回填，并校验目标分支和 HEAD。提交成功但 index 同步中断可独立恢复，不再创建第二个提交。

## 验证与边界

使用本机真实 Git 仓库和 bare remote 验证暂存提交、工作副本排除内容、快进、首次空提交拒绝、强推批准/拒绝及未知推送不重放。网络账号认证与其他操作系统仍需交付验收。

接受 changeset 不触发自动 commit/push。HTTP Job 与 Agent 工具分别使用 Job 和 Run 的审批/恢复入口，共享具体 Git 准备、派发和结果验证逻辑。

## Agent 工具（I10h）

版本 23 起，Build 默认提供 git_commit、git_push、git_pull。输入包括 branch、expected_head，提交另需 message，推送/拉取另需 remote；push 可指定 force。工具目标固定为当前会话的原生工作副本，不能传入任意路径或原目录。Plan、旧 Run、只读权限和仅获个别文件写权限的子调用不注册这些工具；工作流节点仍须满足自身及全部祖先权限。

每次 Git 写入都展示精确提案并等待本次用户批准，不通过文件 workspace_full 或旧 Grant 推断用户已经要求提交/推送。读取远端 HEAD 之前先批准访问该远端和分支，随后冻结观察到的对象，再审批具体写操作；拒绝或审批后更换远端不会触发访问。远端观察失败只产生失败的读操作，不伪造写入成功。

提交准备复用私有 index 和不可变 tree/commit，原始工作区文件与分支保持不变。准备 index 作为 Run 保留产物，Operation 保存精确提案；原生 interrupt 恢复同一次工具调用。运行时核对工作区身份、Git 共同目录和 worktree 回链，在副本文件锁与共同 Git 文件锁内串行派发；活动后台进程、其他仓库 Job 和待核对效果阻止操作。

写入后结果保存失败时隔离 Operation 并将 Run 置为 recovery_required；不继续模型或再次提交。若提交及收据已成功，仅 index 同步中断，恢复读取既有提交结果并补完 index。真实 Git 测试验证这些边界，具体数量见实施记录；本机 bare remote 不代表外部认证和其他平台已验收。
