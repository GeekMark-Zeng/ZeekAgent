---
status: current
reviewed: 2026-12-19
---

# 数据保护与恢复

[English](recovery.md) · [使用手册](../README.zh-CN.md)

| 要恢复什么 | 用哪条路径 |
| --- | --- |
| 继续任务 | 核对会话检查点与尚未明确的操作结果 |
| 找回数据库记录 | 校验备份并审阅恢复报告 |
| 恢复项目文件 | 单独核对 Git、任务变更及文件备份 |

### 升级已有 Studio 开发库

现行版本是 `current-26`。以实际打开这份库的构建所支持的版本范围为准。

1. 先在隔离的旧格式测试库验证升级、失败保护、重开、完整性和外键。记录原开发库的工作区、会话、消息和检查点清单。
2. 处理活动任务和结果未知的操作。正常退出 Studio，确认服务停止，从根目录运行 `npm run prepare:sidecar`。核对原数据目录确实存在且路径正确。
3. 查看维护日志和版本兼容说明。版本未知或恢复未完成时，先排除阻塞。

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio\core-dev'
$py = '.\StudioClient\desktop-resources\core-runtime\python.exe'
& $py -I -m zeekagent database --data-dir $dir status
& $py -I -m zeekagent database --data-dir $dir upgrade --help
~~~

4. 已是当前版本时只做核验。`current-11` 到 `current-25` 先备份，核对路径与可用空间后再升级。更早的 `current-10` 使用 `compact`。不能用空库替换已有开发库。

~~~powershell
& $py -I -m zeekagent database --data-dir $dir backup
if ($LASTEXITCODE -ne 0) { throw '备份失败' }
& $py -I -m zeekagent database --data-dir $dir upgrade
~~~

5. 对比记录、版本、完整性和外键。运行 `npm run desktop:dev`，打开原有工作区、会话和检查点核对内容。失败时保留恢复材料。确认无回退需要后只清理明确过时的迁移副本。保留用户备份、用途不明的副本和其他配置目录。

### 处理中断和恢复

先查看 `database --help` 及相应子命令的帮助。先用 `validate BACKUP_DIRECTORY` 校验，再用 `restore BACKUP_DIRECTORY` 恢复。查看 `status`，复查文件、凭据、配置和外部效果后，用 `activate` 确认报告。暂停的任务仍要单独决定是否继续。替换中断时，依恢复日志选择 `recover finish` 或 `recover rollback`。不要手工拼接 SQLite 文件和日志。
