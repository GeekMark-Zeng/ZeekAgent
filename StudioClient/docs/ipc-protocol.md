# Rust 与 React 的 Channel 协议

## 命令入口

| 命令 | 前端输入 | Channel 结果 |
|---|---|---|
| `service_request` | request_id、operation、path、query、headers、body | response／error |
| `subscribe_events` | subscription_id、session_id／run_id、after | stream_state／stream_event |
| `cancel_request` | request_id／subscription_id | 只取消客户端传输，不调用服务取消 Run |
| `connection` | request_id、可选 endpoint、可选 mode（managed／external） | connection／error；内置模式等待就绪后响应 |
| `upload_file` | request_id、purpose、可选 session_id | transfer_progress、response／error |
| `download_file` | request_id、artifact_id、建议 filename | transfer_progress、file_saved／error |
| `choose_directory` | request_id | selection，用户取消时 path 为 null |
| `list_system_fonts` | request_id | response.data.families 字体族名称数组／error；本机原生字体库读取，排序去重，无需服务连接 |
| `inspect_workspace_directories` | request_id、directories（workspace_id／root_path） | response.items 中的 available／missing／inaccessible／unknown；仅读取目录元数据 |
| `open_external` | request_id、用户选择的 HTTP(S) URL | response／error |

所有业务结果经命令传入的 `Channel<BridgeEvent>`。invoke 的完成只表示调用结束，不从返回值取业务数据。前端持续持有 Channel 至请求完成或订阅清理，忽略不匹配 request_id 的响应。

`list_system_fonts` 在后台线程读取本机字体集合，返回名称，不读取或传输字体文件。字体库不可用或集合为空时返回 `system_fonts_unavailable`。界面离开设置后放弃迟到结果；该本地命令不改变服务连接或运行任务。Windows 使用 DirectWrite，macOS／Linux 交由 font-kit 的 CoreText／Fontconfig 实现；S65 已实际验证 Windows，其他平台未实机验证。

## HTTP 结果

`connection` 结果包含 `endpoint`、`mode`、`data_dir` 和 `log_path`。后两个字段在外部模式下为 null；内置地址是本次子进程通过私有 stdout 返回、经过启动随机身份校验的回环地址。前端不启动进程、不读取启动文件、不接触 shell 插件权限。

服务配置成功前，所有业务请求均返回 `service_not_ready`。切换连接首先撤销旧连接并取消其传输；启动失败不会继续向旧端口请求。`sidecar_missing`、`sidecar_start_failed`、`sidecar_exited`、`sidecar_timeout` 等错误通过原有 Channel 返回，启动诊断包含日志及数据路径。

response 包含 status、headers、data，以及非 JSON 内容的可选 body_base64。ETag、Location、X-Request-ID 等响应头保持原值。error 包含 code、message、retryable、status、服务 request_id、服务 details 与响应头。普通响应最多 32MiB；大文件通过原生下载直接保存，避免进入 React 堆。

Rust 操作目录与前端类型均来自 OpenAPI；未列出的 URL／头／参数不能穿透。必填版本头缺失时在发请求前报错；规范要求幂等键且调用者未提供时，使用本次 UUID 请求身份作为键。写请求没有自动重试。

rc.70 的 deleteWorkspace／deleteSession 均使用 service_request，无请求正文，必须有 If-Match 和稳定幂等键。前者 204 映射为 data=null，后者 202 返回 JobAccepted；重试沿用同一 requestId 和版本，不能用 invoke 返回值推断删除或清理已完成。依赖冲突细节继续保留在 error.details.service 中。

## Provider SDK 本机命令

`provider_runtime` 接收 `request_id`、`request { integration_id, action, proxy_env }` 和 Channel。action 仅为 inspect／install；代理仅接受环境变量名。命令不接收 URL、Python 路径、锁文件、数据目录或 Provider 密钥。

结果沿用 response／error：data 包含 integration_id、sdk_runtime_ref、installed、packages、system、machine。只有 installed=true 才可称为已安装；检查锁得到引用不等于已安装。安装仅适用于当前内置服务，取消、切换连接和退出使用现有活动请求令牌收束拥有的安装进程。外部模式返回 managed_service_required，由外部服务自身 CLI 安装。详见 [SDK 说明](builtin-providers.md)。

## SSE 订阅

stream_state 为 connected、reconnecting、reset_required、failed、closed。stream_event 包含完整公开事件信封及独立签名 cursor。Rust 解析帧并按序交付，前端去重和投影；UI 生命周期重建必须从快照恢复，不从遗留消息猜测游标。

断线按 0.5–10 秒有界退避重连，继续使用此前交付的游标。410 结束该订阅并发送 reset_required，由前端通过 Rust 重新读取快照和冻结分页，重建投影后续订。客户端取消网络流不取消服务任务。

## 文件与安全

系统选择器在 Rust 调用，前端不获得任意文件读取能力。上传采用真实文件流和规范 multipart 字段。下载先读取 Artifact 元数据，流入同目录临时文件，验证字节数和 SHA-256 后原子替换用户选择的目标；失败时清理临时文件并保留原目标。

生产 CSP 不允许 React 直连 CoreService 或任意远端。Rust 仅接受回环服务地址，不使用代理，不跟随重定向；localhost 显式解析为回环。密钥正文不写入客户端日志。

## 当前验证

Rust 定向测试覆盖 12 个传输场景，前端 5 个 Channel 场景。Tauri Windows 命令已通过编译。实际外部 Provider／OAuth 等验收单独记录，不由这些本地协议测试替代。
