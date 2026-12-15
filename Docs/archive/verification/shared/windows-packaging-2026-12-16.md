---
status: historical
reviewed: 2026-12-16
---

# Windows 打包链与产物核对

[路线决策 A07](../../../roadmap/decisions.md)只涉及开发工具和安装产物。2026-12-16 本地构建，Node 26.5.1、npm 11.17.0、Electron 45.7.0，未执行安装、卸载、签名或发布。

## 选择和风险

稳定版 26.18.0 经 ASAR 和 Windows Squirrel 的临时目录清理两条路径引入 `glob 7.2.3`。[上游公告](https://github.com/advisories/GHSA-c6wh-w8c3-cv3g)涉及含花括号路径的绝对忽略规则。直接替换旧回调接口会破坏消费者。采用上游配套的 [electron-builder 27.0.0-alpha.17](https://github.com/electron-userland/electron-builder/releases/tag/electron-builder%4027.0.0-alpha.17) 并精确锁定，取消自定义翻转开关脚本，迁移到[新版配置](https://www.electron.build/docs/migration/v27-config-changes/)。候选锁与实际安装锁的包节点逐一相等。`npm ls` 只剩 `@electron/asar 4.3.4` 和 `glob 14.0.9`，`npm audit` 返回 0 个已知告警。此结论仅针对当日 Studio npm 锁，不代表预发布版已达到发行条件。

## 观察与复验

- 先在含花括号的目录试打包。未迁移的 `npmRebuild` 被明确拒绝。修正配置层次后，新测试检出源 Electron 的 `default_app.asar` 一同进入成品。打包前清理限定在解包输出内，资源目录被重定向时拒绝执行。生成目录和脚本指纹共 6 项通过。
- 首次生成 NSIS 时在线下载失败。使用官方 [7-Zip](https://github.com/electron-userland/electron-builder-binaries/releases/tag/7zip%401.1.0) 和 [NSIS](https://github.com/electron-userland/electron-builder-binaries/releases/tag/nsis%402.0.4) 发行包，逐项核对内置 SHA-256 后在缓存重建。NSIS 3.13 的独立编译器还需要 `NSISDIR`，按官方启动器的目录设置修正测试子进程，原先失败的超过 260 字符的中文路径重命名通过。
- `npm run desktop:build` 完成。归档只有 `app.asar`，主程序、preload、页面入口及图标与构建输出逐字节相同。EXE 中实际的 [ASAR 完整性](https://www.electronjs.org/docs/latest/tutorial/asar-integrity)条目和六个安全开关符合预期。4 项归档测试、图标所有尺寸及 6 项随包服务测试通过。
- 从本次 NSIS 取出内嵌 7z，校验压缩块，逐一核对 20,803 个解包文件的相对路径、长度、CRC，差异 0。另对主 EXE、`app.asar`、`studio-runtime.json` 比较 SHA-256，均一致。旧目录中先前同名安装包不计。
- 用真实客户端打开上轮隔离配置，历史会话和工作区可见。开发启动、内置服务和进程监控三组实机用例通过 17 项，1 项安装 SDK 的可选用例默认未启用。[SDK 独立安装与恢复](sdk-routes-2026-12-16.md)另行核对。

| 文件 | SHA-256 |
|---|---|
| `ZeekAgent-Studio-0.1.0-x64-setup.exe` | `7ecf3f7f11aa746090aecd9188e9d58050d65c27f582985e3aaeff6c96196f5d` |
| `zeekagent-studio.exe` | `340fee1e6e82d02f553b0f3e7feee57b3f255bf08b0662f08e44df763bb84b24` |
| `resources/app.asar` | `6798957826c4196f8c33393c31c8cb0eeddb585d362f3c4e010bede47b8406cb` |

随包服务 `sourceHash` 为 `8e1b5c18b4bc7419a743a7ac9f47ce00babba0bde75256c47485d97361f4270c`。本页只描述这次打包的字节。
