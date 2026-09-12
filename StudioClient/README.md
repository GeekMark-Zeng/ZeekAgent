# ZeekAgent StudioClient

正式桌面客户端，采用 Tauri 2、Rust、React、TypeScript 和 Vite。界面以已确认的 Precision Console Demo 为基准。核心服务独立运行，关闭客户端不取消服务任务。

**启动 Studio 不会自动启动 CoreService，开发模式和安装后的程序都需要先另行启动服务。** 两个终端的启动步骤、前端／Rust／Python 调试方法见 [运行与调试指南](docs/run-and-debug.md)。

## 使用

Windows x64 安装包：`src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe`。直接启动程序：`src-tauri/target/release/zeekagent-studio.exe`。构建产物不提交 Git，可按下面的命令重新生成。

1. 按 [CoreService 启动说明](../CoreService/README.md#启动服务)启动本机服务，默认地址为 `http://127.0.0.1:8765`。
2. 启动 Studio，在右上角「本地服务」中确认连接。浏览器预览仅用于前端开发，连接服务需要桌面程序。
3. 在「设置 → 工作区」注册目录，在「设置 → 服务商与模型」添加连接和独立模型，然后创建会话。

```powershell
cd StudioClient
npm ci
npm run desktop:dev
# Build the Windows executable and installer:
npm run desktop:build
```

首次使用、工作流与恢复操作见 [使用指南](docs/user-guide.md)。

## 文档

- [架构设计](docs/architecture.md)：进程、模块、状态、传输、恢复与安全边界。
- [Channel 协议](docs/ipc-protocol.md)：命令、错误、订阅、文件传输与取消语义。
- [实现任务清单](docs/tasks.md)：分部分进度、验收标准和提交。
- [实施记录](docs/progress.md)：每部分具体变更与验证证据。
- [CoreService 能力清单](docs/feature-coverage.md)：功能与客户端入口、验证状态。
- [接口清单](docs/api-coverage.md)：全部公共 HTTP 操作及契约版本。
- [逐接口入口映射](docs/ui-operation-map.md)：149 个操作对应的界面或协议处理路径。
- [服务文档索引核对](docs/source-documents.md)：README 引用文档及内容摘要。
- [运行与调试指南](docs/run-and-debug.md)、[开发与构建](docs/development.md)、[运行与故障处理](docs/operations.md)。
- [测试与验收](docs/testing.md)、[视觉验收](docs/design/design-qa.md)。
- [Windows 交付产物与校验值](docs/release-artifacts.md)。

实现进度以任务和验收证据为准；接口目录不代表所有业务场景已经通过真实环境验收。
