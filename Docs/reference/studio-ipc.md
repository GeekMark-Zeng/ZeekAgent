---
status: current
reviewed: 2026-10-13
---

# Rust 与 React 的 IPC / Channel 协议

本页按当前 Tauri 命令注册、BridgeEvent 和前端调用核对。React 不直接请求 CoreService；HTTP、SSE、文件传输和 SDK 安装在 Rust/随包入口处理。

## 命令入口

| 命令 | 输入 | 结果 |
|---|---|---|
| `service_request` | `request { request_id, operation, path, query, headers, body }`、Channel | response / error |
| `subscribe_events` | `subscription { subscription_id, session_id, run_id, after, exclude_deltas }`、Channel | stream_state / stream_event / 启动 error |
| `cancel_request` | request_id，可为订阅身份 | 直接取消客户端令牌，无 Channel 业务结果；不调用 cancelRun。 |
| `connection` | request_id、可选 endpoint/mode、Channel | connection / error，managed 等待服务就绪。 |
| `provider_runtime` | request_id、`request { integration_id, action, proxy_env }`、Channel | response / error |
| `upload_file` | request_id、purpose、可选 session_id、Channel | transfer_progress、response / error |
| `download_file` | request_id、artifact_id、filename、Channel | transfer_progress、file_saved / error |
| `choose_directory` | request_id、Channel | selection，取消时 path 为 null。 |
| `list_system_fonts` | request_id、Channel | response.data.families / error，无需服务连接。 |
| `open_external` | request_id、HTTP(S) url、Channel | response / error，打开系统浏览器。 |
| `record_client_diagnostic` | source、category、stack | 直接写本机诊断，无 Channel/HTTP 业务结果。 |

使用 Channel 的命令以 Channel 事件交付业务结果，不能把 invoke 完成当成服务执行成功。前端持续持有 Channel 至请求完成或订阅清理，忽略错误身份及关闭后的迟到事件。cancel_request 和 record_client_diagnostic 是不使用 Channel 的本机控制/诊断例外。

工作区目录检查使用 `service_request` 的公开 `getWorkspaceAvailability`，由 CoreService 所在主机判断。已删除的 `inspect_workspace_directories` 不再注册或调用。

## 结果类型与请求语义

- response：request_id，以及 response.status/headers/data 和可选 body_base64。204 与 JSON null 有明确处理，下载不伪装成 JSON 字符串。
- error：request_id，以及 code/message/retryable/status/服务 request_id/details。服务诊断保留在 details，错误不回显密钥和原始 SDK 请求/响应。
- connection：request_id、endpoint、mode、data_dir、log_path、diagnostic_log_path；外部模式没有内置数据/服务日志目录，客户端诊断路径仍可存在。
- selection：request_id、path；file_saved：request_id、path、bytes；transfer_progress：request_id、bytes、可选 total。
- stream_state：subscription_id、state、可选 error；stream_event：subscription_id、独立签名 cursor 和服务事件信封。

Rust 只允许生成操作白名单的 operation_id，按规范编码路径/查询和校验必要头。写请求携带版本和幂等身份；要求幂等键而未提供时使用本次请求 UUID。结果不确定的重试沿用原正文与身份，412 不静默覆盖，写请求不自动重发。

普通响应最大 32 MiB，大文件走原生下载。普通 HTTP 总/读取上限 60 秒，首条消息创建为 90 秒，连接上限 5 秒；这些传输超时不代表服务必然取消任务。服务尚未配置或 ready 时明确报错，不回退到旧端口。

## SSE

Rust 处理 UTF-8 分片、多行 data、CRLF、心跳和签名 Last-Event-ID。stream_state 为 connected/reconnecting/reset_required/failed/closed。断线从最后已处理游标重连，默认退避从 500 ms 开始，上界 10 秒；服务 retry 提示在受控区间使用。

410 结束原订阅并返回 reset_required，前端经 Rust 重读冻结快照和分页，重建后续订，不跳过历史。事件 ID/sequence 用于投影去重，不能代替恢复游标。

`exclude_deltas` 用于无会话正文消费者的全局目录流：Rust 过滤增量交付，同时推进正确游标；当前会话订阅仍接收完整增量。取消订阅仅停止网络/Channel 更新，不改变 Run 状态。

## 本机 SDK、字体与诊断

provider_runtime 只接收实际目录中的 integration_id、inspect/install 和代理环境变量名。Rust 绑定当前 managed 服务的数据目录及进程拥有关系，拒绝 UI 指定任意 URL、Python、锁文件、目录或密钥。外部模式返回 managed_service_required，由服务主机自行 CLI 安装。

返回数据包含 SDK 引用、installed、包信息和平台；只有 installed=true 才能称为安装完成。检查锁得到引用不代表已安装，安装不证明账号或模型可用。取消、切换连接和退出收束拥有的安装进程，详见[Provider 与模型](../guides/providers-and-models.md)。

list_system_fonts 在后台读取本机字体族，排序去重，不读取/传输字体文件，不依赖 CoreService。字体不可用或为空返回 system_fonts_unavailable；其他 OS 的代码支持不等于已完成对应系统实机验收。

record_client_diagnostic 的 source 限 window/promise/react。前端报告异常类别和栈帧位置，不报告可能含模型正文/密钥的错误消息，速率最多每分钟 20 次。Rust 保留最多 64 个类别字母/数字和 8,192 个栈字符，经现有脱敏日志记录为 frontend_error；诊断失败不改变服务任务。

## 文件与安全

系统文件选择器在 Rust。上传是真实流和 multipart 字段；下载先读产物元数据，流入同目录临时文件，长度/SHA-256 一致后原子替换，失败保留原目标。

生产 CSP 不允许 React 直连 CoreService 或任意远端。Rust 只接受回环服务地址，不走 HTTP 代理、不跟随重定向；open_external 只允许无 URL 用户凭据的 HTTP(S) 地址，由用户显式打开。

## 验证记录的使用

早期 IPC 文档记录过 12 个 Rust 传输场景和 5 个前端 Channel 场景，这属于当时验收，不是本轮文档整理重新执行的结果。当前契约生成、类型、传输和真实 Sidecar 检查按[开发手册](../guides/development.md)选择，历史证据见[客户端实施与验证](../history/studio-client/implementation.md)。本页的源码核对不替代真实外部 Provider、OAuth、SDK 网络安装或跨平台验收。
