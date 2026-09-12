# Windows 交付产物

构建日期：2026-09-12。平台：Windows x64。版本：0.1.0。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 16045056 | `b19bc412f87ae630cf1dea4b9059758a21e26df02b3986a02cf18beeef1bf62e` |
| `src-tauri/target/release/zeekagent-core.exe` | 231424 | `f7311a350b25a8ca4a572389802bec3c181cff41b3bcd758196fe5d61584a4d7` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 55454750 | `fb6c07377724c44f5115614ba9950e0effd5f0d7146bcc28867c8760a80585fa` |

产物保留在本机构建目录，不提交二进制到 Git。使用 `npm run desktop:build` 可以重新构建；不同构建环境或构建时间可能产生不同二进制校验值。

安装包包含 Sidecar 启动器、完整 Python 3.12.14 和 CoreService 运行依赖，默认自动启动服务。直接运行构建目录中的 Studio exe 时，需要保留同级 `zeekagent-core.exe` 和 `core-runtime/`。

最终构建已在正常 Windows 桌面环境验证：Studio 窗口创建后自动启动内置 CoreService，健康检查与真实工作区创建通过；正常关闭窗口后客户端退出码为 0，服务停止响应。服务控制入口源码与 release 运行时副本的 SHA-256 一致。验收使用独立 profile，临时服务数据在验证后清理。
