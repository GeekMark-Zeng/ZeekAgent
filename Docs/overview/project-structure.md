---
status: current
reviewed: 2026-10-13
---

# 项目结构与模块职责

本页描述维护中的正式目录。文档集中在仓库根 `Docs/`；模块目录不再放独立项目指南。分类和完整索引见[文档结构](../STRUCTURE.md)、[完整目录](../INDEX.md)，早期规划目录见[历史架构](../history/design/architecture-design.md)。

## 仓库入口

```text
ZeekAgent/
├── README.md                     文档中心入口
├── Docs/                         全项目正式文档、契约和设计证据
│   ├── README.md                 按阅读目的导航
│   ├── INDEX.md                  自动生成的完整文章目录
│   ├── STRUCTURE.md              分类、状态和维护规则
│   ├── overview/                 当前能力与项目结构
│   ├── design/                   需求、架构、决策、讨论与品牌
│   ├── guides/                   使用、开发、运维与模型配置
│   ├── implementation/           当前模块实现说明
│   ├── reference/                HTTP/SSE、OpenAPI、IPC与接入依据
│   ├── roadmap/                  已确认未来需求
│   ├── verification/             日期限定的验收与事故证据
│   └── history/                  最初设计及后续实施沿革
├── CoreService/                  Python核心服务
├── StudioClient/                 Tauri桌面客户端
├── .gitignore                    全仓通用忽略规则
└── .dev/                         本机日志和临时产物，整体忽略
    ├── core-service/
    ├── studio-client/
    └── shared/
```

正式文档按用途分类，不以原来属于哪个项目划分总索引。[演进时间线](../history/TIMELINE.md)连接最初需求、讨论、决定和实施。`historical` 文章保留当时事实，当前行为看维护中的说明和代码。

## CoreService

```text
CoreService/
├── src/
│   ├── api/                     HTTP路由、请求边界和资源生命周期
│   ├── domain/                  领域对象、严格数据契约和错误
│   ├── application/             用例、任务准入、审批和事务协调
│   ├── configuration/           资源发现、配置和运行配置冻结
│   ├── runtime/                 Agent图、工具、子任务和执行恢复
│   ├── persistence/             当前数据库、仓储、检查点和保留引用
│   ├── integrations/            模型、SDK、MCP、进程和搜索适配
│   ├── security/                权限判定、凭据安全和授权边界
│   ├── builtin/                 内置Agent定义和运行时Skill
│   ├── evaluation/              编码评测
│   ├── data/                    Provider目录与SDK运行时锁
│   ├── vendor/                  随包原生工具、来源和许可
│   ├── __init__.py              Python包入口
│   ├── __main__.py              模块命令入口
│   └── cli.py                   服务命令入口，其余专项CLI同层
├── tests/                       按生产职责组织的测试及公共夹具
├── build_backend.py             Python包发现与分发构建
├── pyproject.toml               项目、依赖、入口与检查配置
├── uv.lock                      开发和可选依赖精确锁
├── requirements.lock.txt        分发安装约束
└── MANIFEST.in                  源码包资源清单
```

`src/` 直接包含模块，`pyproject.toml` 把它映射为逻辑包 `zeekagent`。导入、CLI和安装包仍使用该命名空间，不存在旧 `src/zeekagent/` 转发目录。通过包安装进入开发环境，避免用 `PYTHONPATH=src` 代替安装。内置Skill、SDK锁、原生工具与Python包一起分发。

HTTP路由处理传输，业务事务在 `application`，执行策略在 `runtime`，数据库访问在 `persistence`。服务不依赖React或Rust内部代码。[独立服务手册](../guides/core-service.md)说明安装与验证；[总体架构](../design/architecture/system.md)说明请求和进程关系。

## StudioClient

```text
StudioClient/
├── src/
│   ├── brand/                   品牌组件和资源
│   ├── bridge/                  React到Tauri的IPC桥接
│   ├── contracts/               从公共契约生成的类型、校验器和支持清单
│   ├── features/                按产品功能组织的界面
│   ├── layout/                  布局约束
│   ├── locales/                 英文与中文文案
│   ├── state/                   选择、缓存和事件投影
│   └── styles/                  主题与样式
├── src-tauri/
│   ├── src/                     原生入口、commands、transport和sidecar
│   ├── tests/                   原生传输与真实服务联调
│   ├── contract/                生成的原生操作清单
│   ├── capabilities/            Tauri权限声明
│   └── icons/                   应用图标与分发资源
├── sidecar/                     Python启动入口、Rust launcher和包完整性测试
├── scripts/                     契约、文档索引、资源与服务打包工具
├── tests/                       前端与生成工具测试
├── public/                      静态分发资源
├── AGENTS.md                    按目录加载的维护指令
├── package.json                 前端命令与依赖
└── package-lock.json            前端依赖精确锁
```

React通过IPC使用Rust；HTTP、SSE与文件传输属于Rust；业务执行属于CoreService。`src/contracts/`、`src-tauri/contract/` 是应提交的生成源码，先修改[机器契约](../reference/api/openapi/README.md)，再运行生成脚本，不能手改产物。内置服务装配仍依赖两个项目的同仓相对位置，外部服务连接通过公开接口。

## 正式资源与本机产物

- 文档及正式视觉基线归 `Docs/`；API JSON/YAML与分片也在该目录，生成工具读取现行路径。
- `StudioClient/AGENTS.md`、`CoreService/src/builtin/skills/*/SKILL.md`、`src/vendor/` 中许可/来源属于维护指令或运行时分发资源，保留其加载位置；不是分散的项目指南。
- `.dev/<模块>/logs/`、`reports/`、`screenshots/`、`profiles/`、`tmp/` 保存日志、报告、截图、独立实例和临时夹具，见[开发产物规则](../guides/development-artifacts.md)。
- `.venv/`、`node_modules/`、`.tools/`、`.sidecar-build/`、`target/`、`build/`、`dist/` 和旧本机缓存由工具管理并按规则忽略，不属于上面的正式源码树。
- 当前数据格式只约束应用数据，不表示自动删除用户文件；本轮文档整理不迁移真实AppData或项目工作区。

新增源码按内聚职责进入现有模块；代码和注释使用英文，单个代码文件不超过1,500行。移动文件同步更新脚本、导入、资源清单和文档链接，不保留旧路径兼容层。
