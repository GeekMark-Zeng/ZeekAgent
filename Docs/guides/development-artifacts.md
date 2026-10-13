---
status: current
reviewed: 2026-10-13
---

# 开发日志与临时产物

核对：2026-10-13。统一根目录为 `.dev/`，根 `.gitignore` 使用 `/.dev/` 排除其全部内容。该目录及其中的日志、报告、截图、测试数据库均不随 Git 提交；目录按需创建。正式项目说明统一维护于 `Docs/`，见[文档结构规则](../STRUCTURE.md)。

```text
.dev/
  core-service/
    logs/<日期或任务>/
    reports/<日期或任务>/
    screenshots/<日期或任务>/
    profiles/<实例>/
    tmp/<任务>/
  studio-client/
    logs/<日期或任务>/
    reports/<日期或任务>/
    screenshots/<日期或任务>/
    profiles/<实例>/
    tmp/<任务>/
  shared/                     跨模块检查结果与本机迁移清单
```

报告可在同一任务目录保存其配套日志，便于追溯。每次验证使用单独目录；记录命令、退出码、范围及环境跳过原因，不把旧日志当作本轮结果。一次性脚本验证后删除，不作为产品或长期工具留下。

## 2026-10-12 归档记录

归档前，各下列位置已被忽略；`git ls-files -ci --exclude-standard` 没有返回已跟踪的忽略文件。本次归档 2,028 个文件，共 81,254,840 字节，逐文件核对 SHA-256；本机清单为 `.dev/shared/artifact-moves-2026-10-12.json`。

| 原位置 | 归档内容 | 当前位置 |
|---|---|---|
| `CoreService/.tools/` 顶层 | 日志、JUnit、审计 JSON | `.dev/core-service/{logs,reports}/imported/tools/` |
| `CoreService/.tmp/` 顶层及已确认的验证子目录 | 日志、结果清单、JUnit | `.dev/core-service/{logs,reports}/imported/tmp/`，保留原任务名 |
| `StudioClient/.validation/` 顶层 | 构建和验收日志 | `.dev/studio-client/logs/imported/validation/` |
| `StudioClient/.validation/s67-audit/`、`evidence/` | 本机验收截图 | `.dev/studio-client/screenshots/imported/` |
| `StudioClient/.tmp/` | 临时日志 | `.dev/studio-client/logs/imported/tmp/` |
| `StudioClient/` 顶层两份 cleanup 日志 | 上轮构建及打包检查 | `.dev/studio-client/logs/imported/root/` |

原目录中工具链、安装环境、构建缓存、历史测试实例及用途未确认的文件保持原位。其中 `.tools/wheel-base-requirements.txt` 是环境构建输入；不把它当日志移动。正式文档和视觉回归基线仍提交 Git。

## 开发命令

以下命令在仓库根目录执行。先建父目录再启动验证；`pytest --basetemp` 会清理指定临时目录，所以它只能指向本次任务专用的 `tmp` 子目录，不能指向日志或 profile。

```powershell
New-Item -ItemType Directory -Force .dev/core-service/reports/local-check,.dev/core-service/tmp | Out-Null
$previousGitCeiling = $env:GIT_CEILING_DIRECTORIES
$env:GIT_CEILING_DIRECTORIES = (Resolve-Path .dev).Path
Push-Location CoreService
try {
    .venv/Scripts/python.exe -m pytest tests/configuration/test_current_formats.py `
        --basetemp=../.dev/core-service/tmp/current-formats `
        --junitxml=../.dev/core-service/reports/local-check/result.xml `
        *> ../.dev/core-service/reports/local-check/pytest.log
    if ($LASTEXITCODE -ne 0) { throw "CoreService verification failed; inspect the report." }
} finally {
    Pop-Location
    $env:GIT_CEILING_DIRECTORIES = $previousGitCeiling
}
```

需要完整回归时按文件分批运行，保留用例身份和每组退出码。仅重跑失败、初始化未成功或修改涉及的用例，不重复执行已通过的全量。

大量重复创建完整应用的 API 测试宜使用新进程分批，避免长时间测试进程的夹具内存累计拖慢后续用例。2026-10-12 全量验收采用每批不超过 50 项，这是当时的执行策略，不是永久产品限制。完整验收以固定收集清单核对所有唯一用例的最终结果；中断后，只接续未报告结果的用例，保留已有日志、JUnit及接续边界记录。

涉及真实文件扫描、Git／ripgrep忽略规则的测试，夹具不能放在仓库的`.dev/`下：祖先`.gitignore`可能令测试文件整体被忽略，`GIT_CEILING_DIRECTORIES`也不控制所有扫描器。此类用例使用系统临时目录下按任务新建的独立子目录（例如`$env:TEMP/zeek-storage-check-<唯一标识>`）作为`--basetemp`，报告仍写回`.dev/`。遇到默认`pytest-of-*`目录权限问题时也可使用这个方式，不修改系统临时目录权限。测试结束只清理本次明确创建且已核对路径的子目录。

这里仅为测试进程设置 Git 搜索边界，避免 `.dev` 内普通夹具目录被识别成外层 ZeekAgent 仓库；测试自行创建的 Git 仓库仍正常识别。省略 `--basetemp`、使用系统临时目录时通常无需此设置。

桌面验证使用独立 profile，同时隔离用户级配置发现：

```powershell
$profilePath = Join-Path (Get-Location) '.dev/studio-client/profiles/manual'
New-Item -ItemType Directory -Force $profilePath | Out-Null
$env:STUDIO_PROFILE_DIR = (Resolve-Path $profilePath).Path
$env:ZEEK_USER_HOME = Join-Path $profilePath 'user-home'
Push-Location StudioClient
try { npm run desktop:dev } finally { Pop-Location }
```

该 profile 的日志位于 `logs/`，服务数据位于 `core-dev/`（debug）或 `core/`（release），连接配置也归该实例。测试完成后按需要关闭终端或清除这两个环境变量。正式用户的 AppData 数据和崩溃日志保持原位；不要通过修改正式默认路径整理开发记录。

## 检查 Git 排除

```powershell
git check-ignore -v .dev/core-service/reports/local-check/result.xml
git ls-files -- .dev
git ls-files -ci --exclude-standard
```

第一条应显示根忽略规则；后两条应为空。不要使用 `git add -f` 提交原始日志、真实用户数据或本机配置。正式文档只记录必要结论和可复现命令，原始证据留在 `.dev`；需要长期共享的、经过检查的测试 fixture 应放在所属项目的测试目录。
