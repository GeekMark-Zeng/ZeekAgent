# ZeekAgent StudioClient

正式桌面客户端，采用 Tauri 2、Rust、React、TypeScript 和 Vite。界面以已确认的 Precision Console Demo 为基准。核心服务独立运行，关闭客户端不取消服务任务。

## 文档

- [架构设计](docs/architecture.md)：进程、模块、状态、传输、恢复与安全边界。
- [Channel 协议](docs/ipc-protocol.md)：命令、错误、订阅、文件传输与取消语义。
- [实现任务清单](docs/tasks.md)：分部分进度、验收标准和提交。
- [实施记录](docs/progress.md)：每部分具体变更与验证证据。
- [CoreService 能力清单](docs/feature-coverage.md)：功能与客户端入口、验证状态。
- [接口清单](docs/api-coverage.md)：全部公共 HTTP 操作及契约版本。
- [服务文档索引核对](docs/source-documents.md)：README 引用文档及内容摘要。

实现进度以任务和验收证据为准；接口目录不代表所有业务场景已经通过真实环境验收。
