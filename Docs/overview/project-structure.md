---
status: current
reviewed: 2026-12-12
---

# 项目结构与模块职责

本页描述维护中的正式目录。文档集中在仓库根 `Docs/`；模块目录不再放独立项目指南。分类和完整索引见[文档结构](../STRUCTURE.md)、[完整目录](../INDEX.md)，早期规划目录见[历史架构](../archive/history/design/architecture-design.md)。

## 仓库入口

```text
ZeekAgent/
├── README.md                     文档中心入口
├── Docs/                         全项目正式文档、契约和设计证据
│   ├── README.md                 按阅读目的导航
│   ├── INDEX.md                  自动生成的当前文章与计划目录
│   ├── STRUCTURE.md              分类、状态和维护规则
│   ├── overview/                 当前能力与项目结构
│   ├── design/                   当前架构、执行边界与品牌
│   ├── guides/                   使用、开发、运维与模型配置
│   ├── implementation/           当前模块实现说明
│   ├── reference/                HTTP/SSE、OpenAPI、IPC与接入依据
│   ├── verification/             当前验证方法与验收要求
│   └── archive/                  独立索引、旧设计、阶段报告和历史资源
├── CoreService/                  Python核心服务
├── StudioClient/                 Electron/TypeScript桌面客户端
├── .gitignore                    全仓通用忽略规则
└── .dev/                         本机日志和临时产物，整体忽略
    ├── core-service/
    ├── studio-client/
    └── shared/
```

正式文档按用途分类，不以原来属于哪个项目划分总索引。[演进时间线](../archive/history/TIMELINE.md)连接最初需求、讨论、决定和实施。`historical` 文章保留当时事实，当前行为看维护中的说明和代码。

## CoreService

```text
CoreService/
├── src/
│   ├── modules/                 按功能模块划分的公开接口与内部实现
│   │   ├── hyperagent/         跨工作区选择、分派计划与验收归属
│   │   ├── agent/              完整 Agent、任务协作、验证和交付
│   │   ├── context/            上下文、压缩、窗口和来源
│   │   ├── memory/             长期事实、检索、提取和生命周期
│   │   ├── execution/          权限准入、受控调用和效果核对
│   │   ├── capabilities/       模型、浏览器、MCP、网页、文件和进程
│   │   ├── storage/            事务、仓储、检查点、事件和产物
│   │   ├── service/            HTTP/SSE、服务装配和生命周期
│   │   └── contracts/          共享值、访问端口和错误语义
│   ├── domain/                  保持稳定身份的领域与持久化类型
│   ├── builtin/                 内置Agent定义和运行时Skill
│   ├── evaluation/              编码评测
│   ├── data/                    Provider目录与SDK运行时锁
│   ├── vendor/                  随包原生工具、来源和许可
│   ├── __init__.py              Python包入口
│   ├── __main__.py              模块命令入口
│   └── cli.py                   服务命令入口，其余专项CLI同层
├── tests/                       现有回归、模块契约与公共夹具
├── module-boundaries.toml        固定依赖标准和模块测试入口
├── storage-adapters.json         存量事务适配访问清单
├── tools/                       模块边界检查、定向测试及维护工具
├── build_backend.py             Python包发现与分发构建
├── pyproject.toml               项目、依赖、入口与检查配置
├── uv.lock                      开发和可选依赖精确锁
├── requirements.lock.txt        分发安装约束
└── MANIFEST.in                  源码包资源清单
```

`src/` 直接包含模块，`pyproject.toml` 把它映射为逻辑包 `zeekagent`。导入、CLI和安装包仍使用该命名空间，不存在旧 `src/zeekagent/` 转发目录。通过包安装进入开发环境，避免用 `PYTHONPATH=src` 代替安装。内置Skill、SDK锁、原生工具与Python包一起分发。

各模块使用 `api/` 暴露接口，`internal/` 保存自身实现。`modules/service/bootstrap.py` 负责 HTTP 适配。`modules/service/internal/runtime/core_runtime.py` 管理一次服务的启动和清理，`assembly.py` 负责装配服务依赖，`job_bindings.py` 注册后台处理器。跨模块私有导入、运行时循环及新增未登记的直接存储访问由静态检查拒绝。存量事务适配清单及完整职责见[模块说明](../design/architecture/core-service-modules.md)。服务不依赖 React 或 Electron 宿主内部代码。[独立服务手册](../guides/core-service.md)说明安装与验证；[总体架构](../design/architecture/system.md)说明请求和进程关系。

无循环约束同时覆盖九个顶层模块和六个能力子模块，允许依赖分别由 `module-boundaries.toml` 的 `modules` 和 `capabilities` 表声明。模块不是独立发布单元，部分业务文件仍通过已登记的存量适配直接访问存储，不能据目录结构推断所有耦合已经消除。各模块的完整位置、允许依赖、实际通信、端口注入和剩余边界见[服务端源码地图](../design/architecture/core-service-modules.md#源码地图)。

## StudioClient

```text
StudioClient/
├── src/
│   ├── brand/                   品牌组件和资源
│   ├── bridge/                  React到沙箱preload的具名桥接
│   ├── contracts/               从公共契约生成的类型、校验器和支持清单
│   ├── features/                按产品功能组织的界面
│   ├── layout/                  布局约束
│   ├── locales/                 英文与中文文案
│   ├── state/                   选择、缓存和事件投影
│   └── styles/                  主题与样式
├── desktop/                     TypeScript主进程、preload、IPC、传输和服务监督
├── build-resources/             原图标与安装资源
├── sidecar/                     Python监督器、控制入口和运行时完整性测试
├── scripts/                     契约、文档索引、资源与服务打包工具
├── tests/                       前端与生成工具测试
├── public/                      静态分发资源
├── AGENTS.md                    按目录加载的维护指令
├── package.json                 前端命令与依赖
└── package-lock.json            前端依赖精确锁
```

React通过具名IPC使用受信任的TypeScript宿主；HTTP、SSE与文件传输属于宿主；业务执行属于CoreService。宿主和renderer共用 `src/contracts/` 中应提交的生成源码，先修改[机器契约](../reference/api/openapi/README.md)，再运行生成脚本，不能手改产物。内置服务装配仍依赖两个项目的同仓相对位置，外部服务连接通过公开接口。

## 正式资源与本机产物

- 文档及正式视觉基线归 `Docs/`；API JSON/YAML与分片也在该目录，生成工具读取现行路径。
- `StudioClient/AGENTS.md`、`CoreService/src/builtin/skills/*/SKILL.md`、`src/vendor/` 中许可/来源属于维护指令或运行时分发资源，保留其加载位置；不是分散的项目指南。
- `.dev/<模块>/logs/`、`reports/`、`screenshots/`、`profiles/`、`tmp/` 保存日志、报告、截图、独立实例和临时夹具，见[开发产物规则](../guides/development-artifacts.md)。
- `.venv/`、`node_modules/`、`.tools/`、`desktop-resources/`、`dist-desktop/`、`build/`、`dist/` 和旧本机缓存由工具管理并按规则忽略，不属于上面的正式源码树。
- 当前数据格式只约束应用数据，不表示自动删除用户文件；文档与应用数据维护是不同操作。

新增源码按内聚职责进入现有模块；代码和注释使用英文，单个代码文件不超过1,500行。移动文件同步更新脚本、导入、资源清单和文档链接，不保留旧路径兼容层。
