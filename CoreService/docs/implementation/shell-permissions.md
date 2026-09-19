# Shell 权限、工作副本与消息封存排查

> rc.73 更新：新任务已改为[直接读写工作区](direct-workspace.md)。下文工作副本及审核应用流程保留为历史实现与恢复说明。

核对日期：2026-09-19。API仍为rc.72，无新增接口和数据库迁移。

## 当前现场

Run `run_48ded1a6d4a44598a19b69ead12db2b8` 使用 Build / trusted_local；用户和工作区 max_level 均为 full，automatic_level 为 workspace_full。builtin:build、builtin:tester 自身 permission 是 workspace_full。

两种Shell拒绝有不同原因：

- 首次委派 tester 的 writable_paths=[]，没有授予整份工作副本写入范围。任意命令可能产生缓存、测试产物或修改多个文件，不能把空范围或单文件范围当成整份副本授权。
- 后续委派使用 ["."]，但本机Shell仍被Agent自身（以及父Agent）的workspace_full上限挡住。修改自动授权等级不能覆盖硬上限。

这两种拒绝发生在创建进程之前，不代表Python、PowerShell或测试命令执行失败。报告中的测试没有实际运行，不能补记为通过。

## 在客户端修改的位置

1. 全局：**设置 → 权限**，查看automatic_level与max_level。单个项目：**设置 → 工作区 → 编辑工作区配置 → permissions**。
2. Agent：选中目标工作区，进入**Agents → builtin:build → 创建可编辑的覆盖配置**，保留名称build与extends=builtin，设置permission=full；tester等需要本机Shell的子Agent也须建立相应覆盖。自定义Agent可直接编辑。创建后的模式应选中对应的项目覆盖，不要继续显式指定builtin:build。
3. 修改后发起**新一轮Run**。旧Run保留接受时的权限上限，放宽当前配置不会自动放宽旧Run。

本例全局和工作区max_level已经足够，不需要先将所有automatic_level改为full。输入框中的Workspace只是工作区绑定提示，不是权限切换器。

权限含义：workspace_readonly允许只读；workspace_full允许工作副本内的文件操作；full可以允许本机范围的执行。trusted_local中的任意Shell不能仅凭cwd限制在工作区内，因此要求所有用户、项目、Agent与父Agent上限满足full，且命令仍走逐次审批。如果需要命令在隔离的工作区环境执行，应使用配置好的isolated后端；该后端允许workspace_full，但仍有容器、网络和委派范围要求。

本次没有自动修改真实用户或Agent权限，也没有将workspace_full悄悄解释为完整主机权限。

## 工作文件删除语义

当前目录是服务数据目录里的**持久托管工作副本**，不是每次退出就清除的系统Temp目录。计划、代码和测试产物先在此保存，通过“变更”审核并应用后才更新原始项目。

| 操作 | 托管数据行为 | 原始项目 |
|---|---|---|
| 正常退出/重启 | 已准备好的工作副本保留 | 不变 |
| 归档会话/工作区 | 保留数据 | 不变 |
| 删除单个会话 | 后台session_delete Job清理该会话托管副本、可回收历史和产物；失败可恢复清理 | 不删除 |
| 删除工作区 | 级联逻辑删除并隐藏会话，当前不会逐个启动物理清理Job | 不删除 |

仍被分叉等资源引用的消息/附件、独立记忆、升级备份和已下载导出不属于“全部删除”。细节见[生命周期说明](resource-lifecycle.md)。有活跃Run、进程或未知结果Operation时，删除可能被阻止，不能仅以资源在界面消失认定清理已完成。

## 本次修复

### Shell可用性与实际权限一致

模型请求不再把已知被权限或委派范围禁止的run_shell作为可用工具提供；系统上下文和公开Context诊断中说明阻塞层、权限及修改方式。旧调用与实际执行仍在授权入口重新校验，未放宽任何安全边界。容器运行环境、解释器是否安装等事实仍需另行确认，不能从权限可用推断命令一定能运行。

### The model message is already sealed

现场最后一个tester模型Attempt已成功，消息也已completed，随后其子图与根Run失败。复现测试确认两条缺陷路径：完整模型消息先封存时尚有缓冲增量未写入；并发的投影收尾与完整消息追加未使用同一锁。两者都可在封存后继续追加而触发409。

修复将事件消费、flush、收尾封存串行化；完整消息先排空缓冲，再按最终结果封存，并避免重复追加已流出的全文。持久层“封存后不得改写”的保护继续保留，不吞掉冲突或重开完成消息。

验证与提交记录见[实施记录](progress.md)。
