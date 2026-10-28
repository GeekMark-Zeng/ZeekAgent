---
status: current
reviewed: 2026-10-28
---

# 开发日志与临时产物

统一根目录为 `.dev/`，根 `.gitignore` 使用 `/.dev/` 排除其全部内容。该目录及其中的日志、报告、截图、测试数据库均不随 Git 提交；目录按需创建。正式项目说明统一维护于 `Docs/`，见[文档结构规则](../STRUCTURE.md)。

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

## 测试与实例边界

报告保存命令、退出码、唯一用例身份及跳过原因。需要全量时固定收集清单，按进程分组并只接续未完成或失败项，不把旧日志算作新结果。

`pytest --basetemp` 会清理目标，因此只能使用本次明确创建的测试临时子目录，不能指向日志、profile 或工作区。涉及 Git / ripgrep 忽略规则的夹具使用系统临时目录的独立子目录，防止祖先 `.gitignore` 影响扫描；报告仍回写 `.dev/`。清理前核对绝对路径与归属，不修改系统临时目录权限。

正常客户端启动使用默认数据。只有自动化或隔离验收显式设置绝对 `STUDIO_PROFILE_DIR` 与独立 `ZEEK_USER_HOME`，同时隔离连接、日志、服务数据及用户配置；测试结束恢复环境变量，不让临时启动脚本成为正常入口。AppData 和真实工作区不属于产物整理对象。

用 `git check-ignore -v <path>` 确认规则，`git ls-files -- .dev` 应为空。一次性脚本完成后删除，工具环境与构建输入不按日志误删。正式日期限定报告与配套资源放 `Docs/archive/verification/`，当前使用说明放 `Docs/guides/`。
