# Windows 交付产物

构建日期：2026-09-12。平台：Windows x64。版本：0.1.0。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 16075264 | `233f35c03c287299c40af2b288c9cd2849a924f13a7af8e37ed9cd0a20dc2e41` |
| `src-tauri/target/release/zeekagent-core.exe` | 231424 | `f7311a350b25a8ca4a572389802bec3c181cff41b3bcd758196fe5d61584a4d7` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 55477727 | `6954751bc2d995f75c1b56d7986890d82b0b4ec1097c6765d1fdd940b9402e1f` |

产物保留在本机构建目录，不提交二进制到 Git。使用 `npm run desktop:build` 可以重新构建；不同构建环境或构建时间可能产生不同二进制校验值。

安装包包含 Sidecar 启动器、完整 Python 3.12.14 和 CoreService 运行依赖，默认自动启动服务。直接运行构建目录中的 Studio exe 时，需要保留同级 `zeekagent-core.exe` 和 `core-runtime/`。

Sidecar 基线已在 S09 验证自动启动、健康检查、真实工作区创建和退出清理。本次 S10 构建采用一体化标题栏，并在真实 Windows 程序中验证最大化／还原、双击标题、最小化及自定义关闭按钮；正常关闭后内置服务停止。深浅主题及窄视口标题区域证据见 [测试说明](testing.md)。验收使用独立 profile 和 WebView 数据目录。
