---
status: current
reviewed: 2026-11-07
---

# 当前客户端架构

客户端使用 Electron / TypeScript 的受信宿主、沙箱 preload 和 React renderer。所有 CoreService HTTP/SSE、响应解析、文件上传下载、本机目录选择及子进程归属由 `StudioClient/desktop/` 处理；renderer 只使用受约束的桥接接口。

传输仍由主进程异步处理，配合独立控制通道、有界队列和连接池；不因并发任务数量直接引入 `utilityProcess`。完整应用负载同时覆盖历史会话、大 Diff 与真实 Chromium 场景；优先减少历史查询和离屏布局，容量与进程拆分的判据见[并发验证方法](../../verification/concurrency.md)。

界面采用一体化外框、导航轨、工作区侧栏、固定主会话和可停靠检查器。主会话不是 Dockview 标签，不接收其他面板停靠；子 Agent 通过标题栏智能体列表选择，在同一固定区域查看，返回按钮恢复主视图。

应用状态区分当前会话、运行、执行段、Agent 与加载代次。切换会话先获取一致快照，迟到的旧请求不能回填新会话。工具、阶段回复和最终交付按服务身份与顺序呈现，结束后的折叠不删除事实或影响恢复。

设置、主题、字号、屏幕空间菜单和 Toast 共用现有视觉系统。菜单子窗口不具有桌面 bridge；导航、失焦和窗口生命周期按所有权清理。主窗口只管理自己拥有的内置服务，不能结束外部独立服务。

实现与协议见[Electron 宿主](../../implementation/studio-client/electron-host.md)、[IPC](../../reference/studio-ipc.md)、[会话与面板](../../implementation/studio-client/panels-and-trace.md)、[任务交付展示](../../implementation/studio-client/execution-delivery.md)。
