# ZeekAgent StudioClient

S98：会话默认显示独立回答和紧凑工具摘要，相邻操作折叠、失败仍可见；原输出面板改为“轨迹”，随当前Agent会话切换，支持实际思考／工具／输出／回答的筛选、搜索和定位。顶部阶段指示已移除。呈现规则、数据边界及验证见[会话摘要与执行轨迹](docs/conversation-trace.md)。

当前交互更新：输入框默认至少三行，权限与Agent模式在左侧相邻显示，采用无边框按钮；模型入口位于右侧。执行环境与运行中消息处理直接放在会话顶部，移除中间“会话设置”弹窗。模型菜单宽260px，切换模型和保存思考强度后保持打开，紧凑滑块松开后保存。权限对后续工具调用即时生效，模式与思考强度用于新轮次，执行环境在会话创建时固定。子 Agent 输出通过运行标签打开独立页签。服务端契约为 rc.76，前端继续只通过 Rust HTTP/SSE 与公开 API 交互。

S59：模型列表采用纯文字齐左方案，取消空图标列。窗口缩小时先收起左侧会话栏，再收起右侧工具栏；变更、上下文、执行详情、输出、进程和检查点默认集中在右侧。收起后可临时覆盖展开，放大窗口恢复布局和选中Tab；输入工具栏始终单行，桌面窗口最小宽度560px。详见[面板布局](docs/panel-layout.md)及[本轮视觉验收](docs/design/s59-model-picker-qa.md)。

S60修复右栏收起后正文残留，标签与内容会一起隐藏；检查器开关和面板布局菜单采用不同图标。

S61完成主要界面和通信链路审计：修复窄屏工作流重叠、MCP配置类型识别、关闭订阅后的迟到错误，以及设置分组、间距和文案问题。完整范围、验证证据和原生窗口验收限制见[UI与通信检查](docs/ui-communication-audit.md)。

S64使用Computer Use完成NewTes工作区的真实坦克大战开发会话；实际产物、权限边界、发现的问题及修复证据见[实机冒烟测试](docs/tank-battle-smoke.md)。

S65：设置 → 常规的 UI／代码字体支持搜索本机已安装字体，保留内置预设和独立偏好；字体、界面语言及代码预览语言统一使用小圆角选择菜单。字体读取由客户端原生层完成，无需连接 CoreService。

S67：设置页按用途组织常用项与高级参数；Workspace显示可读概览，完整配置与来源折叠；模型、记忆、权限、执行和数据页面补充说明与单位，服务商表单统一等宽菜单及文字操作。九页审查、截图与验证边界见[设置页检查记录](docs/settings-ui-audit.md)。

正式桌面客户端，采用 Tauri 2、Rust、React、TypeScript 和 Vite。界面以已确认的 Precision Console Demo 为基准，默认通过 Sidecar 启动随客户端打包的 CoreService。

当前任务直接读写注册的工作区目录，“变更”用于查看差异。旧会话文件的恢复、权限与删除语义见[直接工作区说明](../CoreService/docs/implementation/direct-workspace.md)。

**启动 Studio 会自动启动并连接内置 CoreService，退出时关闭自己启动的服务。** 外部服务模式仍可手动选择。启动、打包和前端／Rust／Python 调试方法见 [运行与调试指南](docs/run-and-debug.md)。

## 使用

Windows x64 安装包：`src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe`。直接启动程序：`src-tauri/target/release/zeekagent-studio.exe`。构建产物不提交 Git，可按下面的命令重新生成。

1. 安装并启动 Studio，客户端自动启动内置服务，无须自行安装 Python 或单独启动 CoreService。
2. 在右上角「本地服务」中查看连接、数据目录和日志；也可选择外部 CoreService 并填写已有服务的地址。浏览器预览仅用于前端开发。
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

- [项目结构](../docs/project-structure.md)、[开发日志与临时产物](../docs/development-artifacts.md)。
- [架构设计](docs/architecture.md)：进程、模块、状态、传输、恢复与安全边界。
- [服务兼容性核对](docs/service-compatibility-audit.md)：破坏性变更、当前能力、客户端缺口与修复证据。
- [内置服务商与 SDK](docs/builtin-providers.md)：API Key 快速接入、模型预设来源、SDK 安装与边界。
- [面板停靠与布局](docs/panel-layout.md)：拖拽分栏、标签合并、浮动、尺寸和布局恢复。
- [Channel 协议](docs/ipc-protocol.md)：命令、错误、订阅、文件传输与取消语义。
- [实现任务清单](docs/tasks.md)：分部分进度、验收标准和提交。
- [实施记录](docs/progress.md)：每部分具体变更与验证证据。
- [CoreService 能力清单](docs/feature-coverage.md)：功能与客户端入口、验证状态。
- [模型参数支持核对](docs/model-parameter-support.md)：思考强度、上下文窗口和输入／输出 Token 的服务端边界。
- [接口清单](docs/api-coverage.md)：全部公共 HTTP 操作及契约版本。
- [逐接口入口映射](docs/ui-operation-map.md)：151 个操作对应的界面或协议处理路径。
- [服务文档索引核对](docs/source-documents.md)：README 引用文档及内容摘要。
- [运行与调试指南](docs/run-and-debug.md)、[开发与构建](docs/development.md)、[运行与故障处理](docs/operations.md)。
- [测试与验收](docs/testing.md)、[视觉验收](docs/design/design-qa.md)。
- [Windows 交付产物与校验值](docs/release-artifacts.md)。

实现进度以任务和验收证据为准；接口目录不代表所有业务场景已经通过真实环境验收。

工作区目录失效时，顶部和会话分组显示状态，输入区保留历史／草稿并提供重新检查及重新关联目录。状态由CoreService主机检查，客户端不再自行探测项目目录。详见[工作区状态](../CoreService/docs/implementation/workspace-availability.md)。
