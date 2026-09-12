# Windows 交付产物

构建日期：2026-09-12。平台：Windows x64。版本：0.1.0。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 16078848 | `96e8c94790fe5e9d8c767dacb502c26f7177479779261e6b9db1b11047824f02` |
| `src-tauri/target/release/zeekagent-core.exe` | 231424 | `f7311a350b25a8ca4a572389802bec3c181cff41b3bcd758196fe5d61584a4d7` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 55482866 | `41b3b1c28a31fbeb100edee9b20274781a1e5edc08d7a6c2e575dafb33ae8881` |

产物保留在本机构建目录，不提交二进制到 Git。使用 `npm run desktop:build` 可以重新构建；不同构建环境或构建时间可能产生不同二进制校验值。

安装包包含 Sidecar 启动器、完整 Python 3.12.14 和 CoreService 运行依赖，默认自动启动服务。直接运行构建目录中的 Studio exe 时，需要保留同级 `zeekagent-core.exe` 和 `core-runtime/`。

Sidecar 基线已在 S09 验证自动启动、健康检查、真实工作区创建和退出清理。本次 S10 构建采用一体化标题栏，并在真实 Windows 程序中验证最大化／还原、双击标题、最小化及自定义关闭按钮；正常关闭后内置服务停止。深浅主题及窄视口标题区域证据见 [测试说明](testing.md)。验收使用独立 profile 和 WebView 数据目录。

当前安装包已包含 S11 的弹窗留白、工作区目录入口和专用会话表单。通过真实 Rust／CoreService 验证注册及会话绑定，双主题、中文和窄视口布局完成；原生目录自动确认的焦点限制见 [测试说明](testing.md)。
