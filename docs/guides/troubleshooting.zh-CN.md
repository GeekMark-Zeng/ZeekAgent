---
status: current
reviewed: 2026-12-28
---

# 任务卡住时怎么查

[English](troubleshooting.md) · [使用手册](../README.zh-CN.md)

| 现象 | 按顺序排查 |
| --- | --- |
| `ENOENT … package.json` | 进入同时包含 `package.json` 和 `Cargo.toml` 的仓库根目录，执行 `npm run desktop:dev` |
| PowerShell 拒绝 npm.ps1 | 把 `npm` 换成 `npm.cmd` |
| 缺少 Electron 可执行文件 | 首次安装用 `npm run setup`，单独恢复 Electron 用 `npm run setup:electron` |
| Fetch 提示 `bad port` | 系统分配的空闲端口可能被 [Fetch 规范](https://fetch.spec.whatwg.org/#port-blocking)禁用。内置服务和 HTTP 快照预览会在公布地址前筛选动态端口。手动指定的外部服务端口需要自行选用允许的端口。 |
| 1420 端口已占用 | 检查先前打开的开发窗口，正常退出 |
| 无法连接 | 核对连接模式、数据路径和[服务日志](development-artifacts.zh-CN.md)。外部服务还要检查就绪状态 |
| 数据库格式旧 | 退出 Studio，按[离线维护步骤](recovery.zh-CN.md)升级。保留现有数据目录 |
| 工单一直没开始 | 检查审批、工作区选择、自动派工、正在占用目录的任务与并发名额 |
| 模型请求需要恢复核对 | 在工作区会话查看请求结果。即使缺少回执，服务商也可能已处理请求。保留原运行，核实前避免再次发送。旧记录可能没有具体失败原因。 |
| 测试通过但目标没结束 | 展开各项要求，核对输入版本、测试引用与独立复核结果 |
| 删除一直在等待 | 查看活动操作和缺失的回执。先核对未知结果再重试 |

进程可能已经写入数据时，先核对操作回执和实际目标。反馈问题时附上版本、运行模式、时间、脱敏错误和最小复现步骤。移除凭据、提示词和私有项目内容。
