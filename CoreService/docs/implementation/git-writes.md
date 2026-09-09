# 显式 Git 写入

[任务清单](task-list.md) · [API 参考](../api/api-reference.md#creategitoperation)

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

本批交付 HTTP/后台任务入口；Agent 的 Git 写工具仍在任务清单中单独跟踪，避免把接口覆盖误记为模型工具已接通。接受 changeset 不触发自动 commit/push。
