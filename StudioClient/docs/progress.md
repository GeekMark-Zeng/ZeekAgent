# 实施记录

## 开始实施：2026-09-12

用户明确授权正式实现，目录为 StudioClient，要求复刻 Demo、Rust 网络层、Tauri Channel、完整覆盖／架构／任务文档、完成后删除 Demo，并逐部分自动提交。

实现分支：`codex/studio-client`。初始跟踪文件无用户未提交改动；ClientPrototype 为此前生成的未跟踪原型，暂时保留作对照。

CoreService README 中旧统计与当前实现不一致；客户端统计以机器规范和实际 API 为准。服务整体发布及外部环境仍有自己的待验收范围，客户端不会用接口数量抹平这些边界。

## S01：架构与契约基线

- 建立正式客户端架构、功能清单、任务与实施文档。
- 从 OpenAPI `1.0.0-rc.46` 生成 149 个操作、111 条路径、300 个 TypeScript 模型和 Schema 分片，Rust／前端使用同一来源的操作目录。
- 核对 README 引用的 71 份 Markdown，记录文件摘要和章节入口；旧文档计数不作为客户端统计。
- `node scripts/generate-contracts.mjs --check` 通过；3 项契约测试通过，覆盖操作集合、并发／幂等头保留与 Schema 引用完整性。
- 提交主题：`docs(studio): establish architecture and CoreService contract baseline`。此部分不代表网络层或功能已经接入；后续状态独立追踪。

## S02：Rust 传输与 Channel

- 实现 Tauri 2 Windows 主工程、严格回环 HTTP、生成目录路由、响应／错误、版本／幂等头和取消身份。
- Rust SSE 支持 UTF-8／CRLF 分片、多行 data、心跳、有序交付、签名游标重连、410 恢复信号；不自动重试写操作。
- 系统文件选择、multipart 流上传、校验摘要后原子下载、连接设置及外部授权 URL 打开均在 Rust。
- React 唯一业务入口为 Channel bridge；普通浏览器中明确要求打开桌面客户端，不存在 fetch 降级。
- 12 项 Rust 传输测试及 5 项 Channel 测试通过；`cargo check --features desktop`、前端类型检查通过。首次桌面编译发现 Tauri 异步 State 参数必须返回 Result，按要求修正并重新编译通过。
- 本部分提交主题：`feat(studio): implement Rust transport and Tauri Channel bridge`。真实资源界面与业务流程继续 S03–S07。

## S03：视觉组件、主框架与真实资源状态

- 迁移已确认的主题、布局样式、图标、双字体、Markdown、高亮和 6px／1000ms 提示组件，保留视觉参考图；生产状态为空或服务读取结果，不装载原型 seed。
- 建立会话／资源导航、连接对话框、Channel 资源缓存、冻结分页、旧连接响应隔离、Schema 表单、原生上传／下载入口与结构化错误展示。
- 22 项展示测试及 7 项缓存／Schema 测试通过；构建和类型检查通过；浏览器验证无 Tauri 时只显示桌面连接要求，不直接请求服务。
- 发现条件 allOf 覆盖本体属性的问题，先用 WriteScope 默认字段回归测试复现失败，再修复 Schema 展开和生成 TypeScript 类型；定向复测通过。
- 独立 CoreService 联调实例使用 `.validation/core`、127.0.0.1:8766；不使用用户日常数据目录。详细会话、设置、工作流和活动页面继续 S04–S07，本部分仅完成基础层。
- 本部分提交主题：`feat(studio): migrate approved shell and service resource foundation`。
