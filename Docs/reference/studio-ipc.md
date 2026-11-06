---
status: current
reviewed: 2026-11-06
---

# Studio 桌面桥接协议

桌面边界实现于 `StudioClient/desktop/shared/bridge.ts`，React 调用适配在 `StudioClient/src/bridge/channel-client.ts`。版本为 1。旧 Tauri command/Channel 已由沙箱 preload 中明确命名的方法替代；不向 renderer 暴露 `ipcRenderer`、Node 或任意文件操作。

## 方法与结果

| 方法 | 语义 |
|---|---|
| `handshake` | 校验宿主/preload 版本；返回可选能力 `browser-preview-v1`、`browser-tabs-v1` 及已验证的偏好白名单导入 |
| `serviceRequest` | 按生成的 operation ID 请求服务，返回真实 HTTP 终态 |
| `configure` | 选择 managed/external 回环连接并等待内置服务就绪 |
| `providerRuntime` | 目录内 SDK inspect/install，保留拥有关系、超时与取消 |
| `chooseDirectory` | 原生选择目录，用户取消返回空选择 |
| `uploadFile` / `downloadFile` | 原生对话框、真实字节传输、消费确认后的进度 |
| `openExternal` | 打开不含凭据的 HTTP(S) 外链 |
| `listSystemFonts` | Chromium Local Font Access 枚举真实字体族，排序去重 |
| `cancel` | 取消客户端活动，不推断服务端已取消 |
| `subscribe` | 返回解除订阅函数；事件与状态按序回调 |
| `diagnostic` | 受限前端异常类别与栈，宿主脱敏落盘 |
| `window` | 最小化、最大化/还原、关闭、状态及尺寸事件 |
| `browser` | `state`／`onChanged` 读取所属执行状态；`display` 接收会话、执行 ID、窗口内 DIP 矩形与滚动偏移；`inspect` 请求步骤边界后的人工检查或结束检查 |
| `browsing` | 用户网页的 state／create／navigate／back／forward／reload／stop／display／close，状态订阅和受控新标签事件；只接受用户标签 ID 与已准入 HTTP(S) 地址 |

普通请求保留 UUID `request_id`。结果类型仍包括 `response`、`connection`、`selection`、`file_saved`、`error`；错误保留 code/message/retryable/status/request_id/details。HTTP status、ETag、Location、Retry-After、二进制 base64 和 204 语义不变。

## 安全与身份

主进程验证指定窗口、主 frame、固定来源、协议版本、方法、参数与大小。服务操作读取同一份 `src/contracts/operations.json` 和 CSP 兼容校验器。只允许回环 origin、已声明路径/查询/头，不透传任意 URL、Host 或 Origin，不使用代理或跟随重定向。

写操作保留 If-Match 和 Idempotency-Key，不重发未知结果的写请求，也不使用新版本静默覆盖冲突。连接、窗口文档和事件交付各有生命周期身份，旧操作的迟到响应不能污染新连接。普通调用 32 个执行、128 个排队；控制调用独立保留 8 个执行、16 个排队名额；事件订阅 16 个；传输／SDK 4 个执行、8 个排队。队列满或等候超过 15 秒返回 `desktop_busy`，排队期间已取消的请求不会发送；详见[容量与负载门槛](../verification/concurrency.md)。

## SSE 与文件

SSE 的 `stream_state` 为 connected/reconnecting/reset_required/failed/closed。保留 UTF-8 分片、BOM、CR/LF/CRLF、多行 data、心跳与签名游标。默认退避从 500 ms 开始、上界 10 秒。410 要求重取冻结快照再恢复，不能跳过历史。

交付确认包含独立 epoch 和 sequence，每次最多一个未确认事件，15 秒消费超时明确进入恢复。`exclude_deltas` 传给服务端，在读取 JSON 负载前跳过文本增量，保留签名游标推进；过滤选项绑定作用域，完整运行流及存储增量不变。取消订阅不会取消业务 Run。

`subscribe` 还支持独立的 `workspace_id` 文件通知作用域，与 `session_id`、`run_id` 和 `after` 互斥。宿主将其映射到声明的 `/workspaces/{workspace_id}/file-events`；重新连接不发送业务 `Last-Event-ID`，收到 `workspace.watch_ready` 后同步视图。`workspace.files_changed` 只使 Git 视图失效，不充当执行成功、历史回放或权限授权的证据；所有既有消息确认和背压边界保持不变。

普通 HTTP 响应上限 32 MiB，单个 SSE 帧上限 4 MiB；连接 5 秒，普通请求总/读取 60 秒，首条消息创建 90 秒。大文件走流式上传/下载，下载通过长度和 SHA-256 校验后才替换原目标。

## 本机功能和生命周期

SDK 操作只接受内置 catalog 的 integration ID、inspect/install 和代理环境变量名。inspect 30 秒、install 660 秒；未知平台、目录身份、返回 SDK 引用不匹配明确失败。客户端没有任意脚本执行 IPC。

原生权限仅授予可信主窗口需要的字体查询与清洁剪贴板写入，拒绝页面请求的其他权限。生产 renderer 采用 `studio://app`、严格 CSP、context isolation、sandbox 和禁用 Node，外链不能导航主窗口。

内置服务由桌面专属 Python 监督器及 Windows Job 持有；external 服务不归客户端。关闭先收束客户端活动和内置服务，日志/存储落盘后结束窗口。独立监视器记录真实宿主退出，详细机制见[宿主实现](../implementation/studio-client/electron-host.md)。

验证命令见[开发指南](../guides/studio-development.md)。迁移中的实测、尚未通过项和服务端变更账本见[验收记录](../archive/verification/studio-client/electron-migration-2026-10-25.md)，历史测试数量不作为本轮证明。

## 浏览器宿主边界

浏览器能力是版本 1 的可选、增量具名接口。`browser` 只用于验证预览，不向 renderer 暴露 CDP、URL 导航、页面脚本或主机路径；主 frame／来源鉴权不变，宿主核对 session 与 execution 归属、矩形和偏移范围，不能用其他会话的 ID 展示或接管页面。前后台切换不创建页面或改变测试视口；原生输入屏障在自动验证期间保持独占，人工检查会使该场景的自动证明失效。

独立的 `browsing` 允许可信 Studio 用户界面导航普通标签页。`browser`／`browser:<UUID>` 身份与验证执行 ID 不互通，网页没有 preload／IPC／Node 权限，不共享 Studio 或验证 Session。请求、页面跳转、重定向和弹窗经过 HTTP(S) 与服务地址准入，拒绝主机文件和系统协议。状态和新标签事件不进入智能体轨迹、回执或检查点；完整语义见[浏览器标签页](../implementation/studio-client/browser-tabs.md)。

Electron 主进程与内建服务之间另有配对 HTTP／SSE 通道。密钥经私有 stdin 下发、epoch 约束连接，接口不进入 `operations.json` 或模型工具目录，Origin 请求拒绝。该通道只接受服务分配的固定场景与资源租约；结果以相同身份有限重发，页面动作不自动重发。独立外部服务当前不能调用此桌面能力。实际安全配置、WebKit 与恢复语义见[浏览器实现](../implementation/core-service/browser-sdk.md)。
