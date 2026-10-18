---
status: current
reviewed: 2026-10-19
---

# 文档目录结构与维护规则

正式设计、讨论、说明、实现和验收材料统一放在仓库根目录 `Docs/`。一级目录按阅读目的组织，二级目录在需要时区分核心服务、客户端或专题；读者无需先知道文档过去属于哪个项目。

```text
Docs/
├── START_HERE.md               当前设计、实现、接口及验收入口
├── README.md                   已过期的旧阶段导航，保留追溯
├── INDEX.md                    自动生成的完整文章目录、状态、日期及内容指纹
├── STRUCTURE.md                分类、状态和维护规则
├── overview/                   当前能力、客户端入口、实际项目结构
├── design/
│   ├── architecture/           当前架构、技术栈、唯一执行体系设计
│   ├── requirements/           最初需求与稳定 Rxx 追踪
│   ├── decisions/              原 Dxx 台账和后续替代决定
│   ├── discussions/            原始协作讨论及后来决定
│   ├── research/               有日期和验证边界的框架调查
│   └── studio-client/          品牌规范及 assets/ 中的正式视觉证据
├── guides/                     使用、独立服务、开发运维和模型配置
├── implementation/
│   ├── core-service/           当前执行、工具、上下文、存储及模块专题
│   └── studio-client/          当前会话、面板和轨迹呈现
├── reference/
│   ├── api/                    HTTP/SSE、自动生成字段与操作目录和 OpenAPI
│   │   └── openapi/            JSON/YAML 及 paths/schemas 分片
│   ├── providers/              接入来源证据（标明审查时点）
│   ├── studio-ipc.md           原生桥接协议
│   └── third-party.md          分发依赖与许可说明
├── roadmap/                    已确认未来必需、暂缓或尚未定型的能力
├── verification/               验收要求、日期限定报告和事故记录
└── history/
    ├── TIMELINE.md             需求→讨论→决定→实施的时间导航
    ├── design/                 已部分过期的最初架构和契约
    ├── contracts/              原人工字段注释与已过期约束说明
    ├── core-service/           服务实施台账及专题演进
    ├── studio-client/          客户端实施/测试/视觉验收合并记录
    ├── providers/              SDK 接入阶段的独有构造和验证记录
    ├── releases/               日期限定候选包、哈希及发布边界
    └── maintenance/            历史盘点和提交索引
```

## 权威性与历史保留

运行中的服务与当前源码是实际行为依据。`reference/api/openapi/` 是可维护的机器契约，受契约测试核对；当前指南解释用法和安全边界，字段全集以模型和机器规范为准。

历史页面原文的“当前”“已实现”“待确认”只属于该阶段，不能覆盖新的决定。原始 Rxx/Dxx 编号不重排；后来的替代决定由[当前决策索引](design/decisions/current-decisions.md)说明。合并时保留章节来源、独有事实、实验数和产物身份，删去完全相同的重复段落。

`planned` 代表未来需求，例如 microVM 已被要求后续支持，但当前尚未实施或确定全部平台方案。

`expired` 表示该说明已被明确替代，必须在页首说明替代原因和当前入口。旧模式相关设计、功能和实验说明统一采用此状态；保留原文便于追溯，不再作为当前执行规则。新的阅读入口是 [START_HERE](START_HERE.md)。

## 新增与修改

- 普通文章使用 Markdown，页首带 `status: current|historical|planned|expired`、`reviewed: YYYY-MM-DD` front matter 和一个一级标题。
- 功能改动更新维护中的当前正文；讨论理由进入 decisions/discussions，实验和事故进入 verification/history。新实施日志不继续附加到使用手册。
- 使用仓库内相对链接。正式视觉基线进入 `design/studio-client/assets/`；本机原始截图、日志、JUnit、脚本和测试数据库放在被忽略的 `.dev/`。
- `Docs/` 文本统一 LF，正式 PNG 保持二进制。根 `.gitattributes` 固定换行，避免 Windows 检出后生成契约或内容指纹产生无意义漂移。
- API 操作表和字段参考由机器契约生成。完整文章目录只维护一份，不保留按客户端/服务分裂的重复总索引。

在 `StudioClient` 中执行：

```sh
npm run contracts
npm run check:contracts
npm run docs:index
npm run check:docs
npm run test:docs
```

`docs:index` 检查状态、日期和相对链接并生成 `INDEX.md`；`check:docs` 检测新增文章、内容漂移和失效链接，CRLF/LF 不会误报。内容指纹用于索引一致性，不代表功能测试覆盖。

## 位置例外

根 `README.md` 仅链接文档中心。`StudioClient/AGENTS.md` 是工具按目录加载的维护指令；`CoreService/src/builtin/skills/*/SKILL.md` 是运行时技能；`CoreService/src/vendor/` 的许可证和来源文件是分发资源。这些文件保留其加载或法律用途的位置，不作为分散的项目指南。依赖锁、测试夹具中的 Markdown、应用 HTML 和生成源码也不是说明文档。

CoreService 包元数据使用简短内联介绍，源码包不依赖项目外说明文件；完整服务指南只在 `guides/core-service.md` 维护。
