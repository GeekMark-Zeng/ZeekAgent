# Windows 交付产物

构建日期：2026-09-13。平台：Windows x64。版本：0.1.0。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 16218624 | `5e36cd653cc33eefc148f487d2f56955cce491e60c397eb66608a9ed923681aa` |
| `src-tauri/target/release/zeekagent-core.exe` | 232448 | `8434514f029f3534108cdb982800cf583a223f9ae55c236f4709a89f7f044e4e` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 55885072 | `fef92adc86779bc2662634531ca0d362bd440cef247122845624c03d316bc2eb` |

产物保留在本机构建目录，不提交二进制到 Git。使用 `npm run desktop:build` 可以重新构建；不同构建环境或构建时间可能产生不同二进制校验值。

安装包包含 Sidecar 启动器、完整 Python 3.12.14 和 CoreService 运行依赖，默认自动启动服务。直接运行构建目录中的 Studio exe 时，需要保留同级 `zeekagent-core.exe` 和 `core-runtime/`。

Sidecar 基线已在 S09 验证自动启动、健康检查、真实工作区创建和退出清理。本次 S10 构建采用一体化标题栏，并在真实 Windows 程序中验证最大化／还原、双击标题、最小化及自定义关闭按钮；正常关闭后内置服务停止。深浅主题及窄视口标题区域证据见 [测试说明](testing.md)。验收使用独立 profile 和 WebView 数据目录。

当前安装包已包含 S11 的弹窗留白、工作区目录入口和专用会话表单。通过真实 Rust／CoreService 验证注册及会话绑定，双主题、中文和窄视口布局完成；原生目录自动确认的焦点限制见 [测试说明](testing.md)。

当前安装包包含 S12 的 Provider API Key 输入和自动凭据绑定。已通过真实 Windows 钥匙环保存、Provider 引用及双主题界面验证；继续保留 Sidecar 和前述工作区功能。

当前安装包包含 S13 的输入区 Workspace 对齐和间距修正，双主题与窄视口已验证。模型配置继续遵循现有服务端契约；思考强度和总上下文窗口未增加虚假入口。

当前安装包已更新至 S14 客户端与 CoreService rc.49：支持共享上下文窗口、输出限制及模型思考强度。最新服务端经正常构建流程打入 Sidecar，已验证实际模型编辑及创建读回。S13 中未支持模型参数的说明仅适用于当时的旧基线。

当前安装包包含 S15：模式和模型移至输入区发送按钮左侧，使用统一圆角菜单，支持模型搜索、Provider 分组、键盘选择和保存期间发送保护。真实桌面模型／模式读回、深浅主题及 800×600 中文窗口已验证，保留 rc.49 Sidecar 及之前全部功能。

当前安装包更新至 S16–S17 与 CoreService rc.52：151 个接口契约、五种协议、内置 Provider 独立目录、API Key 和常用模型预设、SDK 安装桥接及发现缓存。Sidecar 包含当前服务及 SDK 安装入口，实际桌面凭据绑定、双主题／中文／窄视口和正常退出已验证；SDK 依赖按所选接入首次安装，不把八套依赖全部预装。预设与环境限制见 [内置服务商](builtin-providers.md)。

当前安装包包含 S18 的窗口滚动边界修复：外壳固定在视口内，各内容区域独立滚动。五种视口、双主题和中文弹窗通过最终程序验证；内置服务继续使用 rc.52。
