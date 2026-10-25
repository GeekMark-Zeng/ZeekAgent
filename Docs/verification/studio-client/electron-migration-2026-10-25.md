---
status: planned
reviewed: 2026-10-25
---

# Electron 迁移实施与验收记录

方案：[迁移计划](../../roadmap/studio-electron-typescript-migration.md)。基线为 `813999d`，继续 `main`；分阶段提交，不推送。

## 当前状态

迁移实施中，尚未完成最终验收。下述阶段记录不等同于全部通过；完整门禁仍按方案 V01–V18 执行。

## 基线与状态接续

- 现有桌面内容区域 1440×1024，DPR 1，WebView2 155。当前操作清单 162 项，OpenAPI `1.0.0-rc.90`。
- 已用 Computer Use 启动实际客户端采集中文深色欢迎页；截图保存在 `.dev/studio-client/screenshots/electron-migration/`，完整视觉矩阵尚未完成。
- 临时白名单导出已取得外观、主题、Dockview 布局与 managed 服务任务观察记录；没有导出 Provider 密钥、数据库或工作区项目文件。导出文件为 `.dev/studio-client/reports/electron-migration/legacy-state.json`，包含摘要与 viewport/引擎元数据，不提交私有状态。
- 导入模块覆盖白名单、冲突前置检查、幂等与失败回滚，4 项定向测试通过。

## 传输层

新增 TypeScript 宿主模块直接消费当前生成操作与请求体校验器，不修改服务端协议。保留回环 origin、代理禁用、重定向禁用、5 秒连接期限、60/90 秒请求期限、32 MiB 响应保护、4 MiB SSE 帧保护、版本与幂等身份。

14 项传输测试通过：非法目标与头、路径编码、请求体校验、版本冲突不重放、二进制/204、取消、UTF-8/CRLF 分片、未完成帧、游标签名续订、410 恢复、消费确认、真实 multipart、摘要失败保留目标、成功下载替换。首次测试中把仅要求版本的 PATCH 误当成要求幂等的操作，已将该测试改为契约同时要求两者的 DELETE，未改变实际协议。

类型检查：`tsc --project desktop/tsconfig.json` 通过。此阶段只运行相关测试，没有运行全量前端套件。

## 服务端变更账本

截至本阶段，`CoreService/` 无修改。桌面进程监督器拟放在 `StudioClient/sidecar/`，复用随包 Python 和 pywin32，不把 Electron 耦合引入服务业务。

## 待完成的交付门禁

IPC/窗口、原生功能、Python 进程树、状态正式导入、真实 UI/交互、像素矩阵、安装与升级、性能、旧源码与忽略产物清理、清理后重建尚未验收，不记为通过。
