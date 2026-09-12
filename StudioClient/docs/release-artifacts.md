# Windows 交付产物

构建日期：2026-09-12。平台：Windows x64。版本：0.1.0。

| 产物 | 字节数 | SHA-256 |
|---|---:|---|
| `src-tauri/target/release/zeekagent-studio.exe` | 15842304 | `e59416510853dae5d9e1dc630fa3757ec4611fc7f3fbe5aa45b6b2d41f2585a8` |
| `src-tauri/target/release/bundle/nsis/ZeekAgent Studio_0.1.0_x64-setup.exe` | 5340474 | `a4d1e698ce905c5539d91c7dbd4c82f735fa538355f10bda1f1c0b421ca0bb8a` |

产物保留在本机构建目录，不提交二进制到 Git。使用 `npm run desktop:build` 可以重新构建；不同构建环境或构建时间可能产生不同二进制校验值。

最终 exe 已执行启动烟雾检查：进程保持运行并成功创建窗口，随后结束该测试实例。CoreService 需要独立启动。
