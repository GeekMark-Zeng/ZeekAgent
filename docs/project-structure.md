# 项目结构

更新：2026-10-13。本页描述当前实际目录；早期方案中的 `orchestration/`、`execution/`、`migrations/` 等规划目录不作为当前维护依据。

## 仓库入口

```text
ZeekAgent/
├── README.md                  项目入口
├── .gitignore                 全仓通用忽略规则
├── docs/
│   ├── project-structure.md   当前目录职责
│   ├── development-artifacts.md
│   ├── verification/          跨模块复审结论
│   └── history/               带日期的跨项目历史记录
├── CoreService/               Python 核心服务
├── StudioClient/              Tauri 桌面客户端
└── .dev/                      本机开发产物，全部忽略
    ├── core-service/
    ├── studio-client/
    └── shared/
```

仓库根目录只放跨项目入口和配置。各模块的源码、测试、构建工具和正式文档留在所属项目；跨项目维护说明放 `docs/`。历史盘点移入 `docs/history/`，不作为当前行为说明。

## CoreService

```text
CoreService/
├── src/
│   ├── api/                   HTTP 路由、请求边界与依赖
│   ├── domain/                业务模型、数据契约和错误类型
│   ├── application/           用例协调、事务和任务接受
│   ├── configuration/         设置、权限及资源配置加载
│   ├── runtime/               Agent 图、工具、协作与执行恢复
│   ├── persistence/           当前数据库、仓储、检查点及备份
│   ├── integrations/          模型、MCP、进程、文件等外部适配
│   ├── security/              权限和安全边界
│   ├── builtin/               内置 Agent 和 Skill
│   ├── evaluation/            编码评测能力
│   ├── data/                  运行时目录数据和 SDK 锁
│   └── vendor/                随包原生工具、许可证和来源
├── tests/                     按生产模块分组，fixtures/support 为共用夹具
├── docs/
│   ├── api/                   当前 API 及 OpenAPI 规范
│   ├── architecture/          架构和已确认设计
│   ├── requirements/          需求与覆盖关系
│   ├── implementation/        功能说明和带日期的实施记录
│   ├── references/            框架能力核验
│   └── release/               发布验收说明
├── build_backend.py           Python 构建入口
├── pyproject.toml             项目、依赖和检查配置
├── uv.lock                    开发依赖锁
├── requirements.lock.txt      分发安装约束
└── MANIFEST.in                源码分发清单
```

服务不依赖客户端代码。API 只处理传输边界，业务接受及事务放 `application`，执行图和工具放 `runtime`，数据库访问归 `persistence`。测试的 `compatibility/` 验证当前固定版本框架的契约，不是应用旧版数据兼容层。

`src/` 直接包含模块目录及 `__init__.py`、`__main__.py`、CLI 等入口文件。`pyproject.toml` 通过 `package-dir` 将其映射为 `zeekagent` 包；模块导入、命令行和安装包中的命名空间统一使用 `zeekagent`。源码不再嵌套同名目录，也不保留旧路径转发或软链接。内置 Skill、SDK 锁及原生工具仍与包一起分发。

开发环境通过 `uv sync --locked` 安装，类型检查使用 [CoreService 开发命令](../CoreService/README.md#开发与验证)；不要通过把 `src/` 加入 `PYTHONPATH` 来代替包安装。客户端的资源生成和服务打包均直接读取 `CoreService/src/`。

## StudioClient

```text
StudioClient/
├── src/
│   ├── brand/                 品牌组件和资源
│   ├── bridge/                React 与 Tauri IPC
│   ├── contracts/             从 CoreService 生成的类型、校验器和清单
│   ├── features/              按产品功能组织的界面
│   ├── layout/                布局规则
│   ├── locales/               文案与翻译
│   ├── state/                 资源缓存、选择和事件投影
│   └── styles/                主题及样式
├── src-tauri/
│   ├── src/                   原生入口、commands、transport、sidecar 等
│   ├── tests/                 原生传输、生命周期和真实服务联调
│   ├── contract/              生成的原生操作目录
│   ├── capabilities/          Tauri 权限声明
│   └── icons/                 应用图标源和分发资源
├── sidecar/                   Python 启动入口、Rust launcher 及包完整性测试
├── scripts/                   契约生成、打包和质量检查工具
├── tests/                     前端与生成器测试
├── public/                    静态分发资源
├── docs/
│   └── design/                正式视觉验收及必要的参考基线
├── AGENTS.md                  客户端维护约定
├── package.json               命令及前端依赖
└── package-lock.json          前端依赖锁
```

React 通过 IPC 使用 Rust；HTTP、SSE 和文件传输属于 Rust；业务执行仍属于 CoreService。`src/contracts/` 与 `src-tauri/contract/` 是可复现的生成源码，必须提交，但不能手改；先更新服务规范，再运行 `npm run contracts`。构建时两端通过契约和 Sidecar 装配关联，因此同仓构建需要保留两个项目的相对位置。

## 本机目录及新增文件规则

- `.dev/<模块>/logs/`、`reports/`、`screenshots/`、`profiles/`、`tmp/` 分别保存日志、验证结果、临时截图、隔离实例和临时夹具；详细规则见[开发产物管理](development-artifacts.md)。
- `.venv/`、`node_modules/`、`.tools/`、`.sidecar-build/`、`target/`、`build/`、`dist/` 等由工具管理，按项目忽略。它们可能包含绝对路径，不为了目录整齐直接搬动；重新创建环境时再调整所属位置。
- 旧 `.tmp/`、`.validation/` 中剩余的是历史测试环境或构建缓存，保持忽略；新日志和记录不再写入这些位置。不删除用途未确认的数据，不迁移 AppData 中真实用户数据。
- 正式设计、API、操作指南和结论归 `docs/`；一次命令的控制台输出、JUnit、原始截图归 `.dev/`。保留必要的正式视觉参考，不能把测试依赖的 fixture 移到忽略目录。
- 新功能优先进入已有职责模块，按内聚职责拆文件；源码及生成代码每个文件不超过 1,500 行。避免为每次任务增加根目录文件或重复的工具脚本。
- 移动文件时同步更新导入、脚本、文档链接、生成清单；不保留旧路径转发层。Git 忽略不影响已经跟踪的文件，需同时检查索引。
