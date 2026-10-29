---
status: historical
reviewed: 2026-10-25
---

# 双来源变更页验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 问题与结果

原面板只查询 working copy 下手动捕获的 ChangeSet；普通任务的操作回执和磁盘上的 Git 状态不是该列表的数据来源，因此会出现“文件已经改了，变更页仍没有内容”。

现改为「Git 工作区」和「最近任务」两个只读页签。前者读取当前仓库状态，后者复用正式写入回执和历史文件快照。客户端通过既有可信宿主调用四个新的 CoreService GET 接口；没有数据库格式变化，不重置开发数据，不触发模型任务，也不改变 Agent 文件归属、候选隔离、审批和恢复流程。

使用方法、API 与边界见[设计和实现](../../../implementation/studio-client/workspace-changes.md)。

## 回归证据

先验证缺少接口的请求返回 404、旧客户端缺少两个来源页签，再完成实现。补查发现 Git 私有读取未保留本地换行策略及 `info/exclude`，以及加载中切走再切回会因提前清理共享请求缓存而停留在加载状态；分别增加真实 Git 和前端竞态回归，先失败后修复。

| 验证 | 结果 | 主要断言 |
|---|---|---|
| `tests/api/test_change_views.py`、`tests/integrations/test_git_reads.py`、`tests/runtime/test_delivery_files.py` | 分批定向执行，合计 47 项通过、1 项跳过 | 暂存／未暂存分离、新仓库 SHA-1／SHA-256、嵌套目录、路径边界、index 字节及时间不变、私有配置、超时回收、真实记录快照、连续性、候选隔离及发布去重 |
| `tests/compatibility/test_openapi_bundle.py` | 7 项通过 | 模块化 API 与分发 JSON 一致；示例符合契约 |
| `tests/changes-panel.test.tsx` | 10 项通过 | 来源切换、最新 Run、旧响应不串会话、终态刷新、不可用预览、分页修订、隐藏面板、键盘操作及两个请求竞态 |
| `tests/working-copy-status.test.tsx` | 10 项通过 | 保留准备失败和恢复边界；任务页不吞掉 working copy 状态 |
| `npm run test:contracts` | 6 项通过 | 宿主／渲染端 operation、方法、模型引用与生成一致性 |
| 类型、格式、本地化和构建 | 通过 | 8 个新／变更服务模块 Mypy，10 个服务文件 Ruff，TypeScript、849 项静态文案、契约检查、生产构建和随包 CoreService 准备 |

唯一跳过项为当前 Windows 主机不能创建文件符号链接的 API 用例；其他相对路径、目录范围、Git 元数据、既有工作树链接及隔离检查实际执行通过。未运行无关全量套件；新增和复用边界已由受影响模块、真实 Git 与真实客户端覆盖，修复后仅重跑受影响项。

构建保留已有大 chunk 提示；依赖仍有 Starlette 与 LangChain MCP 的既有提示，不影响本次验证。Pytest 使用新的 `.dev/core-service/tmp/` 目录，避免旧用户临时目录 ACL 干扰。

## Computer Use 验收

使用正常 Electron 客户端及原开发数据，打开已有 Circuit Courier 会话：

- ZeekTest 非 Git 目录显示明确说明，仍可切换最近任务。
- 最近任务列出 10 个文件；README 显示 `+107 -0`，HTML 显示 `+64 -0`，可查看保存的 unified diff。
- `src/rules.js` 的写入链存在间隔编辑，展示“请分别查看保存的快照”，没有合成误导性的连续差异，也没有伪造增删行数。
- 检查中文和英文页签、状态、说明、选中效果以及列表与滚动条的留白；恢复正常客户端验收前的英文设置。

另在 `.dev/studio-client/profiles/changes-acceptance-*` 独立验收数据中，通过系统目录选择器打开现有 ZeekAgent 仓库。没有向默认开发库新增测试工作区：

- 未发送消息、未配置模型，新会话直接显示当前 `main` 分支的真实 Git 变更。
- 验收时列表为 38 条：19 条未暂存、19 条未跟踪；随后新增验收文档会自然改变数量，不将此数作为固定数据。
- `CoreService/src/modules/service/bootstrap.py` 展示 `+2 -0`，差异对应新增路由 import 与注册，证实真实 UI → 宿主 → 随包服务 → Git 的整条读取路径。
- 本次实现经验证后执行正常 Git 暂存，再点击刷新，列表变为「已暂存 42」，并显示 HEAD 到暂存区的差异；没有由客户端触发暂存。

隔离验收窗口首次显示曾为空白，重新加载后恢复，未出现服务或变更接口错误；正常客户端与已有历史读取未复现该现象。该次窗口状态单独保留为观察项，不以推测归因为变更 API，也不声称已修复一个没有确定根因的桌面绘制问题。

临时测试、编译日志保存在 `.dev/studio-client/reports/change-views-*`。验收没有覆盖用户项目文件，没有提交消息、执行任务或改变默认开发数据库版本。
