# 测试与验收

验收日期：2026-09-13。CoreService 源代码未在本任务中修改。

## S18：整页滚动回归

- 在隔离真实 WebView 的消息与上下文区域加入布局测试长文本，依次调整视口并尝试滚动根页面。修改前，1200×750 时 document 高 773px、scrollY=23；1440×520 时高 729px、scrollY=209，标题栏随之离开顶部。
- 仅设置 overflow:clip 的候选修复仍复现 23px 偏移；将 body 固定到视口并限制根节点／Grid 尺寸后，五种尺寸均通过：800×600、1200×750、1440×1200、1440×520、1440×1024。最终打包程序再次验证所有 scrollY=0、标题栏 y=0。
- 消息和上下文均可滚到末尾，设置页和弹窗正文可独立滚动；边缘滚轮与根页面 scrollTo 不移动外壳。模型菜单仍可展开，中文紧凑弹窗中窗口关闭按钮位于正确交互层级。
- TypeScript／Vite 和 Tauri／NSIS 构建通过，双主题截图见 [视觉验收](design/design-qa.md)。窗口正常退出码 0，Sidecar 停止，布局测试数据与临时脚本已清理。
- 本次只有 CSS 变更，使用真实浏览器布局回归，没有新增无法计算布局的 jsdom 样式断言，也没有重复前端／Rust／CoreService 全套。

## S16–S17：rc.52 与内置 Provider

- S16 先复现新协议／SDK 字段校验失败和原生协议显示错误，随后 18 项受影响前端、3 项 Node 契约通过；兼容文件最终 6 项通过。契约无漂移：151 操作／113 路径／302 模型／76 份文档。
- S17 快速接入测试覆盖只填 Key、安装先于凭据、真实引用绑定、失败／取消不写入、外部服务路径隔离、目录状态变化、连接过期、缓存发现、预设声明语义和 SDK 编辑器引用保留。完整前端 28 文件／163 项、完整 Rust 常规 22 项，各只执行一次，因为本批修改共享契约及 Rust Bridge。
- 真实随包检查：八个 SDK 锁产生唯一引用，未安装环境返回 false，不创建依赖目录（4.39 秒）。真实 Rust Bridge 安装 Groq 锁、再次检查为已安装、创建 Provider 保留引用且无 sdk_runtime_unavailable（39.17 秒）；未调用外部模型，临时目录由测试清理。
- 实际 Windows 程序通过 Tauri Channel 读回目录修订 2026-09-13.3、83 项／19 可用，以及 Groq 35 个包的未安装状态。前端仅填写测试 API Key，创建 OpenAI Provider 与 gpt-4.1-mini 配置，真实凭据为 system_keyring／available；Provider 响应和 localStorage 不含 Key。
- 深浅主题及 800×600 中文窗口验证完成；弹窗宽 700px，正文留白 24px。窄窗口文档 scrollWidth=793px，小于 800px 视口，底部按钮 y=569px 可见。测试窗口正常退出且 Sidecar 停止，测试钥匙环条目及隔离数据已清理。
- TypeScript、615 项静态文案、Tauri／NSIS 构建通过。没有重复 CoreService 的全量测试，也没有使用真实云账号或 Ollama 推理服务；macOS／Linux 和额外实例环境仍需各自验收。

```powershell
npm test -- tests/builtin-providers.test.tsx tests/provider-creation.test.tsx tests/provider-settings.test.tsx tests/provider-compatibility.test.tsx
npm test
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test provider_runtime bundled_catalog_plans_return_real_references_without_claiming_installation -- --ignored --test-threads=1
# Optional network installation test; the value is a variable name, not a proxy URL:
$env:STUDIO_TEST_PROXY_ENV = 'ALL_PROXY'
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test provider_runtime managed_bridge_installs_a_real_sdk_and_core_accepts_its_reference -- --ignored --test-threads=1
Remove-Item Env:STUDIO_TEST_PROXY_ENV
```

## S15：输入区模式／模型菜单

- 13 项定向测试通过：选择器位置、模型搜索和版本请求、保存期间发送保护及草稿保留、失败恢复、会话工作区范围、主 Agent 和默认模型；菜单覆盖 Portal、键盘、分组、空搜索、焦点恢复、外部点击及 IME；既有引导／排队用例继续通过。
- 顶部框架、输入区和共享菜单共同变化，因此本批次完整前端套件执行一次：26 个文件／145 项通过。真实 WebView 随后发现隐藏阶段聚焦失败，增强既有焦点测试后先复现两项失败，再修复，仅重跑菜单文件 4 项通过，没有重复完整套件。
- TypeScript 和 577 项静态文案检查通过。此次请求仍沿用现有 Rust／Channel，不涉及 Rust 或 CoreService 修改，未重复其测试套件。
- 真实 Tauri WebView 通过 Rust Channel 创建隔离的本地 Provider／会话，再通过实际界面搜索模型、按 Enter 选择、方向键切换 Plan。服务端读回 model_ref 为选择项、mode 为 plan，版本依次为 1／2／3；没有向 Provider 发起推理请求。空搜索与 Esc 焦点恢复通过。
- 深浅主题及 800×600 中文窗口的菜单、按钮间距和边界检查通过，截图见 [视觉验收](design/design-qa.md)。测试实例正常退出码为 0，内置 Sidecar 随之停止。初次调试焦点失败未计入通过结果，修复后完成以上验证。
- 最终 Tauri 编译及 NSIS 打包完成。打包曾因测试进程占用程序文件中断，关闭后用 `npx tauri bundle --bundles nsis` 成功重试；已标记的二进制在重复打包时出现 bundle-type 标记警告，本客户端未集成 updater 插件。隔离数据和临时脚本已清理。

```powershell
npm test -- tests/composer-selection.test.tsx tests/menu-select.test.tsx tests/conversation-actions.test.tsx
npm test
npm run typecheck
npm run check:locales
npm run desktop:build
```

## S14：rc.49 模型设置

- 34 项定向测试通过，新增 12 项模型配置／规则和 2 项观察上下文用例。本批次因共享 Schema 表单和请求校验变更，完整前端套件执行一次：24 个文件、136 项全部通过。
- Node 契约 3 项通过，生成检查覆盖 149 个接口、300 个模型和 73 份来源文档；65 个预编译请求校验器无漂移。类型、578 项静态文案检查及 Tauri／NSIS 构建通过。
- 扩展客户端 Rust live_core，真实 CoreService 向本地 OpenAI Chat 测试端点传递 high 强度与输出额度，流式回复及版本操作通过；Context 回传 32768 总窗口、2048 输出、30720 输入预算、high 请求强度。该定向用例耗时 9.05 秒，没有重复 Rust 普通套件或 CoreService 全套。
- 隔离桌面中编辑旧模型，确认初始转换窗口为 9000（8000＋1000），保存后只包含新窗口 128000、输出 8000 和 high／声明档位，另一模型逐字段一致。Provider 创建表单另保存新模型 65536／4096／high，未写入旧输入字段。
- 最新服务端随正常 Sidecar 打包；实际桌面和后端保存链路均未模拟成功。两条桌面验证路径使用禁用 Provider 与本机地址，不向外部模型发请求。双主题／中文证据见 [视觉验收](design/design-qa.md)；正常退出后 Sidecar 停止，测试数据已清理。

```powershell
npm test
npm run test:contracts
npm run check:contracts
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_core -- --ignored --test-threads=1
```

## S13：输入区对齐与模型参数只读核对

以下为服务端 rc.46 的历史记录；当前能力和验证以 S14 为准。

- 样式变更不涉及业务分支，无新增单元测试；TypeScript／Vite 和 Windows Tauri／NSIS 构建通过，没有重复完整前端、Rust 或 CoreService 套件。
- 对当时服务端 ModelProfile 做 6 组 Python -B 只读校验：现有字段及 reasoning 布尔值有效；思考强度、思考预算和上下文窗口字段被拒绝，省略输入上限会报必填缺失。详见 [模型参数支持核对](model-parameter-support.md)。
- 真实桌面 1440px 深浅主题和 800×600 中文视口均测得 Workspace 与附件按钮高 29px、中心线偏差 0px、控件间距 8px、图文间距 6px，工具栏无横向溢出。窄视口按现有操作关闭检查器后验证可见输入区。
- 初次 WebView 调试连接未就绪未计入通过证据；后续实际窗口尺寸与截图验证完成。测试实例退出码 0，Sidecar 停止，隔离测试目录已清理。未修改任何 CoreService 代码。

## S12：Provider API Key 创建流程

- 4 个定向测试文件共 16 项通过，其中 10 项新增覆盖密码框、加密凭据绑定、两个阶段的幂等重试、钥匙环失败、环境变量、已有引用、无认证、先校验后写入、错误脱敏、多个模型／工作区保留和迟到连接响应。后续连接保护变更仅重跑创建文件中的 10 项。
- TypeScript、564 项静态文案检查、Windows Tauri 和 NSIS 构建通过。本次增加专用创建流程，未修改通用传输或 CoreService，未重复完整前端、Rust 或服务端套件。
- 真实桌面测试使用独立 profile、WebView 目录和无效测试密钥，Provider 禁用且地址为本机未监听端口，没有调用外部模型。实际输入密码框、提交，得到真实系统钥匙环凭据和 Provider 引用；凭据状态为 available，响应不回显密钥。
- Provider 配置／回执、日志和 localStorage 中未出现明文。隔离数据库凭据为密文，通过该测试主密钥解密核对成功，之后删除且确认该测试钥匙环项不存在。
- 实测宽 700px、正文内边距 24px，1440×960 首屏可见密码框；800×600 文档无横向溢出且底部按钮可见。中文和深浅主题截图见 [视觉验收](design/design-qa.md)。窗口退出码 0，Sidecar 随之停止。首次界面就绪等待及清理脚本错误未计为通过证据；随后真实操作和定向清理已完成。

```powershell
npm test -- tests/provider-creation.test.tsx tests/provider-settings.test.tsx tests/ui-contracts.test.ts tests/modal-focus.test.tsx
```

## S11：工作区入口与弹窗

- 定向运行 7 个测试文件，共 24 项通过：目录取消／新建／复用／大小写／并发冲突／连接过期／真实错误，入口选择和旧会话退出，新建会话全部字段，以及既有焦点、Schema、对话与 UI 契约。默认 Agent／模型省略的精确正文断言另在会话文件中定向通过。
- TypeScript、544 项静态中文文案检查和 Windows Tauri／NSIS 构建通过。只涉及入口、会话表单与样式，未重复完整前端、Rust 或 CoreService 套件。
- 真实 1440×960 WebView 中弹窗宽 620px、正文内边距 24px、底部内边距 16px／24px；800×600 文档宽仍为 800px，正文滚动且底部按钮可见。深浅主题、中文、高级字段截图见 [视觉验收](design/design-qa.md)。
- 原生目录选择窗口成功弹出；自动化不能稳定获得焦点，系统选择确认未计为通过。注册／复用逻辑由单元测试覆盖；另通过真实 Rust Channel 注册隔离测试目录，再从工作区选择器／会话表单创建会话，读取真实服务确认工作区绑定、默认 Agent 和执行模式。该检查不替代原生选择确认。
- 隔离测试窗口正常退出码为 0，Sidecar 随之停止。临时脚本、服务数据和 WebView profile 已清理。

```powershell
npm test -- tests/open-workspace.test.ts tests/workspace-entry.test.tsx tests/session-creation.test.tsx tests/modal-focus.test.tsx tests/schema-fields.test.tsx tests/conversation-actions.test.tsx tests/ui-contracts.test.ts
```

## S10：一体化标题栏

- 6 项窗口控件测试通过：原生最小化、最大化／还原状态同步、正常关闭、错误反馈、中文提示与监听清理、普通浏览器不暴露窗口命令。
- 22 项既有展示测试通过，覆盖主题、字体、Markdown、高亮和提示位置；类型、文案检查及 Windows 桌面构建通过。
- 使用独立 profile 和 WebView 数据目录，在真实桌面程序中通过 WebView2 调试接口验证：系统装饰关闭；导航和窗口控件同处 y=0、57px 高的顶部区域，控件右边缘贴齐 1440px 内容边缘。
- 实测最大化、还原、双击标题最大化、最小化后恢复、弹窗下控件可点击以及关闭按钮触发正常退出；退出后内置 CoreService 不再响应。调试端口只在该测试进程中启用。
- 800px WebView 视口下窗口控件右边缘为 800px，标题栏保持 57px；视口调整完成后使用真实鼠标悬停事件测得提示距按钮 6px。此项只验证标题区域的窄视口布局，不代表全部页面的 800×600 实机验收。
- 深浅主题证据见 [深色](design/window-integrated-dark.png)、[浅色](design/window-integrated-light.png)。本次只改变窗口外观、窗口 API 交互和相关提示，运行受影响测试而未重复前端／Rust／CoreService 全套。

## S09：Sidecar 验证

| 检查 | 结果 | 范围 |
|---|---|---|
| 完整前端套件 | 94 项通过 | 新增连接模式选择、Channel 服务身份与诊断，原有前端行为回归 |
| Rust 常规套件 | 18 项通过 | 原有 12 项传输测试，以及 6 项配置迁移、外部模式、就绪前请求隔离、配置验证和独立 profile 用例 |
| Node 契约 | 3 项通过 | 149 个 API 操作和请求约束仍一致 |
| `live_sidecar` | 4 项定向通过 | 并发只启动一次、真实工作区跨重启保留、外部服务不被关闭、数据锁冲突、启动超时及启动中退出清理 |
| `npm run test:sidecar` | 3 项通过 | 随包解释器／插件 venv 与 pip／原生命令／vendor ripgrep、父管道 EOF、强制终止启动器后的进程树清理 |
| 静态检查 | 通过 | TypeScript、530 项界面文案、OpenAPI／校验器无漂移 |
| Windows 桌面运行 | 通过 | 正常桌面环境创建 Studio 窗口，自动启动随包 CoreService，HTTP 健康检查 storage=ready；正常关闭窗口后客户端退出码为 0，服务端口不再响应 |

本次因为连接协议和共享请求桥接变化，完整前端与 Rust 常规套件各执行一次；之后只运行受影响的回归用例。真实 Sidecar 用例默认忽略，需先执行 `npm run prepare:sidecar`。CoreService 业务代码未变，因此没有重跑 CoreService 全量测试或所有历史业务联调。

工作区注册回归曾实际超时，定位到 Git 子进程继承了父控制 stdin；隔离该句柄后，创建和跨重启读取通过。数据目录冲突回归曾因主线程关闭正在读取的 Windows 管道而超时，修复后能及时返回启动失败。最终 EOF 退出回归已定向复测。普通执行沙箱中的窗口探测不作为原生窗口证据，桌面关闭验证在正常 Windows 桌面环境完成，使用 `STUDIO_PROFILE_DIR` 隔离服务数据。

```powershell
cd StudioClient
npm run prepare:sidecar
npm run test:sidecar
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test sidecar_config
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_sidecar -- --ignored --test-threads=1
```

## S01–S08 原始交付记录

| 检查 | 结果 | 范围 |
|---|---|---|
| `npm test` | 89 项通过，16 个文件 | 展示、字体、Markdown／高亮、提示位置、Channel、缓存、事件投影、各业务操作和焦点 |
| 最后界面回归 | 2 项定向通过 | 多行 Agent 指令使用文本域；diff 使用真实 hunk 行号；全套通过后未重复运行整套 |
| `npm run test:contracts` | 3 项通过 | 149 个操作／方法、Rust 必需头、请求与响应引用 |
| `cargo test --no-default-features` | 12 项通过；4 个真实服务用例默认忽略 | 本地 HTTP、SSE、身份、重连、取消、上传和下载完整性 |
| `live_core --ignored` | 1 项单独通过 | 真 CoreService＋本地 OpenAI 协议服务：配置、版本化会话、多个流式增量、最终 Markdown、快照和上下文 |
| `live_workflow --ignored` | 1 项单独通过 | 真 CoreService：图／YAML、编译版本、断点、状态、单步、人工回答与终态 |
| `live_resources --ignored` | 2 项单独通过 | 真 CoreService：安装／审批、记忆检索、工作区导出、工作副本审阅／应用 |
| `npm run check:contracts` | 通过 | OpenAPI、300 个模型、65 个静态校验器、71 份来源文档无漂移 |
| `npm run check:locales` | 524 项静态 UI 文案及操作名称覆盖 | 服务诊断、用户文本、代码和原始字段值不强行改写 |
| TypeScript／Vite 生产构建 | 通过 | 无需运行时动态代码生成，依赖和校验器已分包 |
| Windows x64 Tauri／NSIS | 通过 | 实际 exe 和安装包已生成 |
| 原生启动烟雾检查 | 通过 | 进程持续运行、窗口创建成功，测试实例随后结束 |

本批次完整前端和 Rust 客户端套件各执行一次；其他开发检查均按受影响用例运行。没有运行 CoreService 全量测试，因为未修改该服务。4 个真实服务用例创建并清理独立数据目录，默认忽略避免普通单元测试意外启动后台服务。

## 重现命令

```powershell
cd StudioClient
npm ci
npm run check:contracts
npm run check:locales
npm test
npm run test:contracts
npm run typecheck
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features

# Require an installed CoreService Python environment:
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_core -- --ignored
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_workflow -- --ignored
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_resources -- --ignored
npm run desktop:build
```

真实联调默认使用 `CoreService/.venv/Scripts/python.exe`；其他环境可通过 `STUDIO_CORE_PYTHON` 指定已安装 CoreService 的解释器。

## 验收限制

- 本地 OpenAI 协议服务用于确定性流式联调，不代表 OpenAI／Anthropic／其他付费服务的实网验收。
- 外部 MCP、OAuth、embedding、搜索凭据、Docker、Gist 发布与远端 Git 操作需要目标环境；本次没有代用户发布、推送或发送外部消息。
- macOS／Linux 打包和平台凭据存储尚未实机验收，当前交付 Windows x64。
- Computer Use 的原生应用访问授权超时，未把原生窗口的自动点击验收写成通过；已完成原生进程／窗口创建检查、浏览器中同源前端视觉检查及 Rust 对真实 CoreService 的联调。
- 截图与尺寸对照见 [视觉验收](design/design-qa.md)。完整操作入口不等于对所有外部副作用逐个实跑。

## S19：停靠布局回归

- 完整前端套件执行一次，29 文件／167 项通过；新增边界修复后只跑 `tests/docking.test.tsx`，最终 7 项通过。覆盖分组／排序／尺寸和浮动序列化、关闭／重新打开、恢复默认时保留草稿、操作菜单、损坏存储／未知面板／外部弹窗拒绝、窄窗口约束，以及快速浮动标题条拖动。
- 针对三个问题先确认失败再修复：三列总宽 634px 超出 564px；组件卸载后浮动窗口尺寸保存为 0；首个鼠标位移较大时浮动移动被误判为停靠。已有进程停止／检查点恢复测试在 `RunOutputPanel` 拆分后继续通过。
- 最终 Tauri 生产程序实际拖动变更到左侧、输出到右侧标签栏、Shift 拖出上下文；草稿内容不变，刷新与关闭后重新启动均恢复布局分组。普通浮动标题条拖动及边角缩放通过，尺寸从 300×300px 变为约 372×354px；分隔线将对话从 576px 调为 641px。
- 1440×1024、1200×750、1440×520、800×600 验证整页 scrollY=0、标题栏 y=0。800×600 的浮动窗口为 300×300px，边界位于内容区域内；深色、浅色及中文截图见 [视觉验收](design/design-qa.md)。
- TypeScript、616 项静态文案及 Tauri／NSIS 构建通过。最终测试窗口退出码 0，Sidecar 健康端点不可达；使用隔离 profile，仅创建测试会话，未调用模型。临时验证脚本和数据已清理。
- 本批修改共享会话布局，因此执行一次完整前端套件；后续仅重复受影响的停靠测试。Rust 与服务端未修改，未重复其全量测试。

```powershell
npm test -- tests/docking.test.tsx tests/service-bindings.test.tsx
npm test
# After the boundary fixes, only the affected file:
npm test -- tests/docking.test.tsx
npm run typecheck
npm run check:locales
npm run desktop:build
```

## S20：工作流拖动回归

- 修复前真实桌面三次连续拖动采样 173 帧，54 帧所有节点都隐藏，108 次隐藏样式变化。节点与连线文档数据没有删除，但受控节点每次重建都会丢失测量尺寸，造成节点与连线反复等待重新测量。
- 先增加组件测试，确认拖动及外部文档更新后的尺寸保留用例失败；修复后 `workflow-canvas.test.tsx` 3 项与 `workflow-model.test.ts` 7 项通过。验证尺寸和拖动状态保留、外部编辑和断点／状态同步、删除节点及关联边，并确认运行时测量不写入文档。
- 开发桌面同样 173 帧采样隐藏数为 0。最终生产桌面采样 161 帧，节点隐藏及连线缺失均为 0，视口变换保持不变。Canvas／YAML 切换、刷新草稿及 800×600 画布均保留节点、边及移动位置；双主题截图见 [视觉验收](design/design-qa.md)。
- TypeScript 及 Tauri／NSIS 构建通过。使用独立 profile，不运行工作流或请求模型；正常退出后 Sidecar 健康端点不可达。只修改工作流画布组件，因此只执行受影响的 10 项测试，未运行完整前端、Rust 或 CoreService 套件。

```powershell
npm test -- tests/workflow-canvas.test.tsx tests/workflow-model.test.ts
npm run typecheck
npm run desktop:build
```

## S21：画布高度与页面留白（2026-09-14）

- 先在 1920×1200 真实桌面测量：画布固定 440px，调试栏下方约 305.6px 空白。改为纵向弹性布局后，画布随窗口剩余高度扩展，底部只留 16px。
- 三种常规视口中，画布高度分别为：1920×1200 → 729.6px；1440×1024 → 553.6px；1200×900 → 435.6px。工作流页无额外垂直溢出，根页面 scrollY 始终为 0。
- 800×600 中画布保持 320px 最小高度，可以滚动工作流页到达调试栏；Document 的约 1660px 内容在编辑区域内独立滚动。深浅主题与中文紧凑窗口截图见 [视觉验收](design/design-qa.md)。
- 本次只修改 CSS，按测试策略使用实际 WebView 几何、可见性和滚动验证，没有新增单元测试或执行前端／Rust／CoreService 全量套件。构建使用 `npm run desktop:build`，包含 TypeScript／Vite 和 Tauri／NSIS 检查。
- 最终生产包重复通过上述四种视口检查；正常退出码 0，Sidecar 健康端点随之停止。临时验证数据与脚本清理，保留必要截图。

## S22：rc.67 兼容、身份与 SDK（2026-09-16）

- 先复现 19 个新协议／配置被旧契约拒绝的用例，再生成 151 操作、313 Schema、124 来源文档和 65 个校验器。新配置、9 种身份、凭据互斥、路径、安装顺序与编辑保留均有断言。
- 因修改共享契约和国际化，完整前端套件执行一次：33 文件／213 项通过。后续只跑受影响测试：Apple 提示修复后的 18 项、未知标识符保护后的身份／云表单 22 项通过。另有 3 项 Node 契约、类型、629 项静态文案及生成无漂移检查通过。
- Rust 全套首次停在新增测试的比较类型编译错误；修复后只运行受影响 `provider_runtime`，6 项常规测试通过。平台拒绝、参数白名单、取消和外部服务隔离均有覆盖，没有重复完整 Rust 或 CoreService 套件。
- 真实随包 69 种 Windows SDK 锁逐一检查：39.12 秒，返回唯一引用，均未误报安装、不创建依赖目录；验证包含 Watsonx source_builds。Groq 真实隔离安装、再次检查和 CoreService 接受引用：38.14 秒。没有安装全部 69 套依赖，也没有使用真实云账号调用模型。
- 生产桌面通过真实 Rust Channel 创建 AzureOpenAI 的 API 日期版本、环境变量凭据并读回正确引用；切换 Azure CLI 隐藏 Key、显示独立认证 SDK；Watsonx 配置和源码锁提示可见；Apple 本机 URI 有效、无凭据且拒绝 Windows 安装。双主题、中文 800×600：弹窗 x=50、宽 700px、无横向溢出、scrollY=0。
- 窗口正常关闭退出 0，日志确认 Sidecar 完成关闭；验证使用独立 profile，没有访问用户 Provider 或钥匙环密钥。首次沙箱内 WebView 没有就绪，结束该测试进程后改用批准的隔离桌面启动；UI 验证脚本错误字段标签已修正。截图见 [视觉验收](design/design-qa.md)。
- 最终包的 Apple 平台提示、中文紧凑窗口再验证通过；脚本区分外层连接设置与内层模型 details 后正确定位。所有隔离 Sidecar 健康端点均停止，临时数据及一次性脚本清理；发布产物校验值已更新。

本批命令：

```powershell
npm test
npm run test:contracts
npm run check:contracts
npm run typecheck
npm run check:locales
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test provider_runtime
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test provider_runtime bundled_catalog_plans_return_real_references_without_claiming_installation -- --ignored
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test provider_runtime managed_bridge_installs_a_real_sdk_and_core_accepts_its_reference -- --ignored
npm run desktop:build
```

## S23：rc2 Skill 与输入诊断（2026-09-16）

- 先复现 9 项界面／请求缺口，再实现。新增用例覆盖只读 Skill 启禁、最新 ETag、禁止改定义／删除、同名覆盖、412 不重试、连接切换后禁止迟到写入；Context 覆盖主／子调用、分项、工具观察三态、项目简报省略／截减、旧记录与未知字段。
- 定向 13 项通过；完整前端 35 文件／227 项通过（本批一次，因共享资源操作及国际化变动）。3 项 Node 契约通过；生成无漂移证实 API／SDK 契约未变，来源文档 127 份；TypeScript、650 项静态文案检查通过。
- `live_core` 指向随包 rc2 解释器，14.54 秒通过：真实 Rust 请求修改 builtin Skill 状态不触碰定义，创建工作区、运行本机协议端点、观察 SSE 与最终消息；新诊断包含系统／对话分项、工具名、实际项目快照／清单摘要，保留原上下文窗口及思考参数断言。
- 随包完整性新增 1 项通过（0.181 秒）：包版本与当前 CoreService 项目一致，五项 Skill 的正文 SHA-256 相同，七角色都包含 zeek.coding/1。没有执行第三方真实模型质量评测。
- 原生生产 UI 通过 Rust Channel 启禁 zeek-debugging，版本 1→2→3 且 definition 不变；本地模型输入估算为系统 2028、对话 22、工具 3059、响应格式 0，与 Context 读回一致，Provider 模拟用量单独展示。
- 初次截图发现 dl 继承全局双列样式，虽无横向溢出但长路径被挤入窄列；限定组件为逐行布局，后续只做构建与真实几何／截图验收，不重复业务测试套件。没有修改 Rust 生产库或 CoreService，未运行它们的全量套件。
- 最终包几何断言：1440×1024 各行占满 503px，800×600 占满 207px，行左边界一致且 scrollWidth 不超过宽度。深浅主题、中文、展开原始来源通过；窗口退出 0，所有隔离健康端点停止，临时脚本及 profile 清理。最终安装包校验值见 [交付产物](release-artifacts.md)。

```powershell
npm test -- tests/builtin-skills.test.tsx tests/context-diagnostics.test.tsx tests/context-model-settings.test.tsx tests/operation-context.test.ts
npm test
npm run test:contracts
npm run check:contracts
npm run typecheck
npm run check:locales
$env:STUDIO_CORE_PYTHON = (Resolve-Path 'src-tauri/resources/core-runtime/python.exe').Path
cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_core -- --ignored
npm run test:sidecar -- BundleTests.test_bundled_coding_resources_match_the_current_service_source
npm run desktop:build
```

## M02：main 两端重建与启动（2026-09-16）

重新安装锁定依赖、构建 CoreService wheel／完整运行时、重编译 Studio release 并生成 NSIS 安装包。服务端 Ruff、mypy（543 文件）、依赖兼容性和 13 项兼容性测试通过；客户端 5 项契约测试、契约生成和 650 项文案检查通过。

两个构建问题均先复现后修复：LF／CRLF 导致文档指纹误报；release 运行时副本遗留 dev0／rc1 元数据，实际健康接口版本错误。新增 2 项生成器回归和 4 项 Rust 构建清理回归。随包测试可通过 STUDIO_TEST_RUNTIME_DIR 指向实际发布副本，修复后源运行时、最终 release 副本各自的 4 项检查均通过。

真实 Rust 联调 8 项通过，覆盖对话 SSE／模型参数／Context、资源／记忆／导出、工作副本、工作流及 Sidecar 生命周期。最终生产 GUI 健康版本 rc2、8 次流式界面更新、Markdown／代码高亮、目录和 Context 读取通过；正常关闭退出 0，Sidecar 停止。使用本机协议端点与独立 profile，没有调用用户云账号；临时脚本和数据已清理。

本次没有修改前端业务或服务端源码，因此只执行构建相关定向回归和真实联调，未重复它们的全量业务套件。完整命令、检查范围与截图见 [main 整体构建验证](main-build-verification.md)。

## S24：隐藏标签菜单层级（2026-09-17）

- 在隔离浏览器页面挂载实际 DockLayout 与生产样式，将 6 个工具标签合并到 290px 宽面板，点击「4」打开隐藏列表。修复前菜单存在但 wrapper 的 z-index 为 auto，使用 `document.elementFromPoint` 检查各行命中区域，4 项全部失败；屏幕上没有可见列表。
- 补齐主题弹层层级后，同一组 4 项断言全部通过。实际指针点击执行详情、检查点后，选中标签和面板正文同步切换；对话草稿仍为原值。
- 深色英文、浅色中文及 350px 浮动面板验证通过；中文列表 6 项、浮动列表 3 项均可命中。Esc 关闭、菜单边界和根页面 scrollY=0 通过。
- 本次只修改 CSS，验证直接针对浏览器绘制和交互，不用不具备真实布局的单元测试重复断言样式字符串。`npm run desktop:build` 完成 TypeScript、Vite、Rust release 和 NSIS 打包；没有重复前端业务、Rust 或 CoreService 全量测试。临时验证页面已清理；此次未新增原生桌面运行验收，既有 M02 记录保留。

## S25：标签菜单视觉统一（2026-09-17）

真实浏览器复核深色英文、浅色中文和浮动组：菜单宽 204px，每行实际高度 34px，取消继承的额外内边距和活动底线；当前项显示蓝色背景与勾选，菜单内可见关闭按钮为 0，标签栏关闭按钮继续存在。6 项中文菜单和 5 项浮动菜单的鼠标命中检查通过；切换到执行详情、检查点后正文对应更新，未发送草稿保留，Esc 关闭和 scrollY=0 通过。

本次为纯 CSS 调整，使用实际截图、几何和交互验收；未新增逻辑单元测试或运行前端／Rust／服务端全量套件。`npm run desktop:build` 验证类型检查、Vite、Tauri 和 NSIS 打包，临时验证页面已清理。

## S26：图标、关闭按钮与菜单清理（2026-09-17）

- 新增回归通过公开布局 API 和真实溢出菜单 DOM 触发关闭，先确认失败：面板已移除但菜单仍在。修复后 `npm test -- tests/docking.test.tsx` 的 8 项全部通过，覆盖此次菜单关闭和已有移动／分组／浮动／草稿／恢复行为。
- 实际浏览器验证七类标签与隐藏列表具有前置 16px 图标；标题左边距分别为标签栏 36px、菜单 34px（含图标），关闭按钮距右侧分别为 8px、10px。英文深色、中文浅色和 350px 浮动组检查通过。
- 从菜单关闭非选中「进程」后，菜单关闭、进程消失、原「上下文」仍选中；从标签栏关闭当前「执行详情」后正常回到其他面板，草稿保持不变。没有用 CSS 字符串断言代替实际几何验证。
- 生产构建 `npm run desktop:build` 通过。改动局限于停靠控件，图标注册仅为新增映射，没有运行完整前端业务／Rust／服务端测试。临时验证页面已清理。

## S27：悬停控件与紧凑菜单（2026-09-17）

- 浏览器实测菜单宽 160px，行高 34px。初始 5 个关闭按钮 opacity=0、pointer-events=none；指针移到 Context 后仅该行 opacity=1，移到 Output 后仅 Output 可见且勾选隐藏，移出列表后所有关闭按钮再次隐藏，勾选恢复。三个状态的菜单宽度、标题位置不变。
- 浅色中文和浮动组同样保持 160px 菜单与默认隐藏的关闭按钮。Context 文档堆叠图标和其他语义图标通过实际渲染复核；键盘聚焦按钮时正常显示。
- 实际 Enter 操作先复现菜单关闭而面板未关闭。新增 Enter／Space 两项回归先失败，修复后仅运行 `npm test -- tests/docking.test.tsx`，10 项全部通过；最终浏览器 Enter 删除进程面板并关闭菜单，草稿未丢失。
- `npm run desktop:build` 完成类型检查、Vite、Tauri 和 NSIS 打包。改动限于停靠呈现和按钮键盘交互，未运行完整业务／Rust／CoreService 测试，临时验证页面已清理。

## S28：共享菜单与图标覆盖（2026-09-17）

- OperationMenu 新增用例先复现三项失败：点击外部仍展开、菜单位于裁切父层、键盘无默认焦点。统一组件后外部点击／Escape／方向键执行及最新 ETag、作用域读回保护均通过。
- `menu-icons.test.tsx` 覆盖全部 151 个 OperationId，比较 179 组固定功能实际渲染的完整图形，没有重复；动态条目不继承触发按钮图标，重复图标配置会留空。菜单来源、逐操作映射、17 文件中的 28 个原生 select 例外见 [完整核对表](menu-icon-audit.md)。
- 定向 31 项通过；新测试的 listChangeSets 参数由误写的 workspace_id 查询修正为 copy_id 路径后，只重跑该文件 5 项。因为修改共享组件，本批再运行唯一一次完整前端套件，37 文件／242 项通过（12.54 秒）。类型和 650 项静态中文文案检查通过。
- 实际浏览器：三个标题组的按钮垂直偏移、图标相对按钮横纵偏移均为 0px；变更操作菜单 9 图标、面板动作 9 图标、布局菜单 8 图标均非重复。深色英文与浅色中文、阻止冒泡的外部按钮仍可关闭菜单、Esc 焦点返回、方向键／Enter 单次动作和草稿保留通过。
- `npm run desktop:build` 通过 TypeScript、Vite、Rust release 和 NSIS 打包。ui-vendor 为 566.55kB／gzip 144.97kB，Vite 提示单块超过 500kB，但构建正常完成。没有修改 Rust／服务端实现，也没有重复它们的全量测试。浏览器验证使用独立界面夹具，不宣称新增原生桌面／云账号验收；临时页面已清理。

## S29：品牌与会话图标（2026-09-17）

- `npm run icons` 从统一几何数据生成 SVG 与 Tauri 图标集。查看原生 32px／128px PNG，留白 Z 正常；实际浏览器检查深浅主题下 16／21／28／42／96px、导航和助手头像，所有品牌实例路径一致。
- 导航 Logo 水平／垂直中心偏移均为 0px；深色填充 rgb(87,183,247)，浅色 rgb(22,120,189)，根页面 scrollY=0。会话图标为双对话气泡，不再使用 Copy 的重叠矩形。
- `npm test -- tests/presentation.test.tsx tests/menu-icons.test.tsx tests/window-controls.test.tsx`：3 文件／31 项通过。类型检查和 `npm run desktop:build` 的 TypeScript／Vite、Rust release、NSIS 打包通过。
- 仅视觉和图标资产调整，未新增逻辑单元测试或重复前端／服务端全量套件。临时验证页面已清理；生成了既有其他平台图标，但没有执行那些平台的原生运行验收。

## S30：连线删除与节点属性（2026-09-17）

- 先确认两个回归失败：边选中状态未保留；节点与关联边删除回调覆盖。`workflow-canvas.test.tsx` 的 7 项最终通过，覆盖尺寸保留、删除选择清理、分支路由和原子删除。
- `workflow-model.test.ts` 7 项、`node-inspector.test.tsx` 3 项、`menu-icons.test.tsx` 3 项通过，共 20 项不同测试。属性编辑保留 Schema、权限、绑定和额外字段，JSON 与分组表单可往返。
- 类型检查、657 项中文文案检查以及 `npm run desktop:build` 通过。ui-vendor 为 572.95kB，保留 Vite 非阻断体积提示。
- 隔离浏览器夹具复用生产组件，验证指针选线、Delete、Backspace、垃圾桶删除、分支规则入口、节点与连线同时删除，深色中文／浅色英文与 720px 断点；验证后清理。不把本次检查描述为原生桌面或服务端联调。
- 改动集中于工作流交互／样式及新增图标，未重复前端全量和未受影响的 Rust／CoreService 测试。

## S31：节点编辑与 JSON 高亮（2026-09-17）

- `node-inspector.test.tsx` 新增失败回归先确认缺少 Node ID 输入。最终 5 项通过，覆盖显式改名、重复名称反馈及取消；待提交 ID 会阻止旧文档误保存。
- `rename-node.test.ts` 10 项验证入口／边／分支／循环／嵌套绑定／输出／坐标的完整重命名、Pointer 转义及非引用数据不变，拒绝重复／空／四种保留名称；源文档保持不变。
- `inspector-resize.test.tsx` 2 项覆盖实际指针事件、键盘、宽度边界、持久化和双击复位；`schema-fields.test.tsx` 7 项覆盖 JSON 高亮、HTML 转义、无效草稿、错误恢复、外部更新以及既有表单语义。两项属性栏标签回归通过明确的本地化 aria-label 修复。
- 其余 `workflow-canvas`、`workflow-model`、`provider-creation`、`provider-cloud-ui`、`provider-compatibility`、`service-bindings`、`session-creation`、`connection-dialog` 八文件／44 项通过。本批合计 68 个不同用例；采用受影响组件及表单定向回归，未重复完整前端或未变更的 Rust／CoreService 套件。
- 浏览器验证实际拖动到 522px、刷新保持、双击恢复 328px，改名后边与下游 from 读回更新、重名错误不改图；JSON 输入层与高亮层 scrollTop 均为 92px，原生 Ctrl+Z 可恢复缺失括号并清除错误。双主题双语言通过，浏览器错误日志为空。
- `npm run desktop:build` 的类型检查、Vite、Rust release 和 NSIS 打包通过，另有 662 项静态中文文案检查。浏览器测试为隔离夹具，无生产工作流改写、无新增服务端联调。

## S32：Workspace 选择菜单（2026-09-18）

- `npm test -- tests/workspace-picker.test.tsx tests/workspace-entry.test.tsx tests/menu-select.test.tsx tests/composer-selection.test.tsx tests/operation-menu.test.tsx`：五文件／24 项通过。新增路径搜索、同名工作区准确选择、全部工作区／重复选择、固定文案翻译与用户名称保留，以及左侧锚点定位验证。
- `npm run typecheck` 和 `npm run check:locales`（661 项静态 UI 文案）通过；`npm run desktop:build` 完成前端、Rust release 和 Windows NSIS 打包。
- 实际浏览器检查深色中文和浅色英文菜单，圆角、阴影、路径与当前项勾选一致；按 Beta 路径搜索后 Enter 切换成功，外部点击和 Esc 关闭正常，焦点回到触发按钮。
- 验证为临时隔离 UI 夹具，不调用服务，完成后关闭并清理。共享菜单新增参数为可选项，既有消费者回归通过；未运行无关全量前端／Rust／服务端套件。

## S33：用户 SVG 与进程图标（2026-09-18）

- `npm run icons` 更新图标集，查看 32px／128px PNG。浏览器检查暗色和浅色下原始 #1779E1→#00BAD1 渐变、16／21／32／42／96px、导航／头像／欢迎页，8 个渐变 ID 唯一且引用有效。
- `npm test -- tests/presentation.test.tsx tests/menu-icons.test.tsx tests/window-controls.test.tsx`：3 文件／31 项通过；类型检查通过。
- 首次 Windows 构建后，新增 `npm run test:windows-icon` 回归先失败：EXE 未包含新图像。resource.lib 的时间仍为旧构建，tauri-build 未追踪 ICO 变更。补充 Cargo 图标依赖后重建，产物测试逐一检查 16／24／32／48／64／256px 的全部 ICO 图像，确认进入 Windows EXE。
- `npm run desktop:build` 完成 Vite、Rust release、NSIS；图标检查需要先构建 Windows release，独立于通用 Vitest 套件。未运行无关前端业务／Rust 网络／CoreService 全量测试，也未声称重新执行原生桌面操作流程。
- 临时浏览器夹具与页面已清理。原始用户 SVG 文件未修改；同源生成的其他平台资产未做跨平台安装验证。

## S34：消息位置与首次发送创建（2026-09-18）

- `new-session-entry.test.tsx` 的两项回归先失败，确认新建仍弹出表单、空白草稿被第一条会话替代；修改后通过。
- `new-conversation.test.tsx` 7 项覆盖首次发送才创建／启动、首轮失败复用会话及请求标识、创建响应未确认时原请求重试、连续发送与切换保护、草稿参数预选、返回空白页和附件首发。测试通过真实 ConversationPage／Composer 驱动公共桥接，不直接测试私有方法。
- `session-title.test.ts` 3 项覆盖首行清理、长标题 grapheme 边界、附件默认值。既有 `composer-selection` 5 项、`session-creation` 2 项、`ui-contracts` 1 项与 `conversation-actions` 4 项通过；本批共 7 文件／24 个不同用例。测试夹具最初将 randomUUID 直接作为状态初始化函数导致 Crypto this 绑定错误，修正后仅重跑该文件，之后新增场景只运行受影响文件。
- 类型检查、662 项本地化静态检查、`npm run desktop:build` 的 TypeScript／Vite／Rust release／NSIS 构建，以及 `npm run test:windows-icon` 通过。Vite 保留 ui-vendor 体积的非阻断提示。
- 实际浏览器通过临时内存服务替身加载生产 App、Dockview、样式和 Composer。确认首次 Enter 后创建短标题并同步顶部与列表，用户头像／消息在右、助手在左，新建无弹窗、输入聚焦及再次新建恢复空白，深色英文与浅色中文通过。临时验证页及脚本清理，没有真实会话或模型调用，不替代原生 Tauri／CoreService 联调。
- 未修改服务端和 Rust 网络层，改动集中于会话交互及布局，故只运行上述定向回归与生产构建，未重复无关全量套件。

## S35：rc.68 会话创建与标题（2026-09-19）

- 先修改 `new-conversation.test.tsx` 的新契约断言，8 项在旧两步实现上失败。迁移后通过，验证只调用 createSessionFromMessage、完整 input、不传 title、不调用首条 createTurn、服务端标题缓存、首轮 Run、失败不选中假会话、同键重试和切换保护。额外验证无会话时不执行会话专用命令。
- 定向范围：new-conversation、new-session-entry、session-creation、session-start-contract、session-title-usage、state-api、composer-selection、conversation-actions、ui-contracts、menu-icons，共 10 文件／42 个不同用例全部通过。新增高级表单原请求重试、标题用量显示／清理；旧标题截取测试随算法移除。未重复完整前端套件；失败表单仅重跑对应文件。
- `npm run typecheck`、`npm run check:locales`（668 项）和 `npm run check:contracts` 通过。`npm run test:contracts` 五项通过；TypeScript／Rust 目录与服务一致，151 操作、113 路径、314 Schema、128 份来源文档。
- `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test transport`：13 项通过。新延迟回归在修复前 60 秒收到 connection_failed，修复后真实 TCP 响应延迟 61 秒仍能正确解析 session/run/title_usage。普通请求及 SSE 保持原有 60 秒 Client，只有创建使用 90 秒读取与总上限。
- 设置 PYTHONPATH 为仓库 CoreService/src，运行 `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_core --test live_resources --test live_workflow -- --ignored`：4 项通过。隔离临时 profile，真实 Python 服务与 Rust HTTP／SSE；模型响应由本机协议替身提供。确认新标题、Location／Session ETag、标题用量、幂等重放只生成一次标题、历史仅一条首发用户消息、消息增量、人工改名、资源／工作副本与工作流完整路径；无付费或外部模型调用。
- `npm run desktop:build` 重新打包当前服务源码的 Sidecar，并完成 TypeScript／Vite、Rust release、NSIS。构建仍显示 Vite ui-vendor 体积与 LangChain MCP beta 的非阻断提示。
- 最终 `target/release/core-runtime/python.exe -I` 检查实际随包接口 operationId 为 createSessionFromMessage、201 为 SessionStarted、input 必填且没有 title；五个关键源码文件与仓库字节一致。`npm run test:windows-icon` 通过。没有将源码环境联调描述为原生 UI 验收，也未重复无关完整套件。

## S36：准备失败与排队可见性（2026-09-19）

- 先运行 `working-copy-status.test.tsx`，4 项失败确认缺少对话失败提示、错误的空变更状态、无准备状态刷新和缺少 failed Job 恢复入口。
- 修复后执行 `npm test -- tests/working-copy-status.test.tsx tests/new-conversation.test.tsx tests/ui-contracts.test.ts tests/job-registry.test.ts`：4 文件／20 项通过。准备状态模块 7 项包括精确 Job 定位、禁用未就绪捕获、无 Run 事件时刷新／终态停止、版本绑定恢复，以及 running／aborted／failed Operation 阻止恢复。语言夹具修正后通过。
- `npm run typecheck`、`npm run check:locales`（673 项）和 `npm run desktop:build` 通过。变更集中于副本状态呈现和已有恢复入口，未重复全量前端／Rust／CoreService 套件。
- 故障诊断通过只读数据库和文件路径检查完成，没有修改用户会话、创建目录、调用付费模型或改服务端。诊断仅有通用 job_failed，无异常栈；已确认排队 Run、失败副本／Job 与当前原目录缺失，不声称曾执行自动恢复。

## S37：异步标题与首轮优先（2026-09-19）

- `async-session-title.test.tsx` 最初 5 项全部失败，复现标题 Job 不发现／不更新、旧回执覆盖新标题等问题；迁移后通过。新增重开失败缓存和断线停止轮询后共 7 项通过，覆盖 Run 已结束仍能发布、lost receipt 查询、applied=false 保护、历史 404、旧 rc.68 用量、标题失败不重发和缓存版本保护。
- `npm test -- tests/async-session-title.test.tsx tests/session-title-usage.test.tsx tests/new-conversation.test.tsx tests/session-start-contract.test.ts tests/session-creation.test.tsx tests/state-api.test.ts tests/menu-icons.test.tsx tests/operation-menu.test.tsx tests/ui-contracts.test.ts tests/working-copy-status.test.tsx`：首批 48 项通过；最后两项新增后只重跑标题文件，总计 10 文件／50 个不同测试通过。工作副本失败提示继续正常。
- 类型检查、679 项静态中文文案检查、生成漂移检查通过；`npm run test:contracts` 五项通过。契约为 rc.69／152 操作／114 路径／315 Schema，Rust 与前端映射一致，新增菜单图形未与旧菜单重复。
- `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_core -- --ignored` 通过，使用仓库 CoreService/src 和独立临时 profile。验证原子首轮和 SSE 输出、临时标题、后台 Job 查询／正式标题／最终用量、原幂等回执与 Session 最新值区别、人工重命名。模型为本地 OpenAI 协议替身，不声称外部模型质量。
- `npm run desktop:build` 完成新 Sidecar、前端、Rust release 和 NSIS。最终 release Python 以 -I 隔离启动，确认 getSessionTitleJob、SessionStarted.title_job_id、SessionTitleJobResult 均存在；六个关键服务模块与源码逐字节一致。
- 未修改 Rust 传输超时或服务端实现，故未重复 61 秒传输测试和无关前端／Rust／CoreService 全量套件；未新增原生 UI 实机验收。构建保留 Vite ui-vendor 大块和 LangChain MCP beta 的非阻断提示。

## S38：配置错误后的编辑解锁（2026-09-19）

- 两项新增回归在修复前失败：缺少模型后 Message.readOnly 仍为 true，高级表单在 422 后 fieldset 仍禁用。
- `npm test -- tests/new-conversation.test.tsx tests/session-creation.test.tsx tests/composer-selection.test.tsx`：三文件／21 项通过。按真实 Rust 错误封装构造 503＋details.service.configuration_required，验证输入、删除附件入口、执行方式、Agent／模型恢复可操作；修改文字并选择模型后，新请求带新正文／新模型／新键，原附件保留。高级表单同样可纠正并重发。
- 普通 503、408 和 idempotency_conflict 保留原请求身份，既有连接中断重试与防重复提交回归继续通过。
- `npm run typecheck` 和 `npm run desktop:build` 的前端／Rust release／NSIS 通过。Toast 仅添加不拦截点击的样式，未新增无意义样式单测。改动局限于创建失败状态，未重复前端、Rust 或服务端全量套件，未宣称进行了新的原生 UI 联调。

## S39：通知与侧栏管理（2026-09-19）

- 先复现五项失败回归：通知无关闭按钮、单条会话无归档／恢复及错误处理入口、缺失目录未分组禁选。
- 定向执行 sidebar-actions、new-session-entry、workspace-picker、menu-select、workspace-entry、workspace-availability、menu-icons 七个前端文件，共 27 个不同测试通过。覆盖新鲜 ETag、并发错误保留原条目、不误选会话、恢复入口、焦点重查、连接切换丢弃迟到结果及原菜单键盘／搜索行为；开发中仅重跑受影响范围。
- `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test workspace_directories`：4 项通过。使用临时真实目录，验证现存／缺失／文件替代目录、恢复后重新识别、相对路径未知及批量上限；验证被检目录和文件没有被改写。
- 类型检查、682 项静态中文文案检查通过。桌面构建首次发现 Tauri 异步命令持有 State 需返回 Result，修正签名后前端、Rust release 与 NSIS 完整构建通过，复用既有 rc.69 Sidecar。
- 隔离浏览器夹具复用正式组件，验证深浅主题／中英文、缺失分组与分隔、归档分类、通知显示时可编辑及关闭后状态节点移除；夹具和预览服务已清理。浏览器证据不等同于原生文件检查或真实服务归档联调。
- 未修改 CoreService 契约及传输逻辑，未重复无关完整前端、Rust、服务端套件。工作区删除因当前无 API 且有不改服务端的既有约束，未计为已完成或已验证。

## S40、S42：rc.70 生命周期（2026-09-19）

- 首批 5 项生命周期缓存测试和 3 项删除界面测试在适配前失败。随后执行 lifecycle-cache、lifecycle-dialog、workspace-lifecycle、new-conversation、state-api、working-copy-status、sidebar-actions、workspace-picker、session-creation、menu-icons，共 10 文件／61 项通过；覆盖新鲜 ETag、204 无正文、202 Job、原键重试、依赖冲突、归档／恢复、维护元数据、缓存过期与首轮退役。
- `npm run typecheck`、`npm run check:locales`（713 项静态文案）、`npm run check:contracts` 通过；`npm run test:contracts` 五项通过，154 操作／114 路径／316 Schema，删除的 If-Match／Idempotency-Key 前后端一致。
- `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_lifecycle -- --ignored` 一项完整临时环境用例通过。实际启动 CoreService，使用客户端 CoreClient 执行归档、恢复、级联逻辑删除和私有会话清理；重复 DELETE 返回原回执、旧游标拒绝为 410、普通访问 404、deleted=true 返回维护版本、清理结果和原目录保留均有明确断言。重登记同一路径产生新 ID，旧删除回执不影响新注册。
- 浏览器隔离夹具复用正式组件，验证深色英文／浅色中文管理页、删除说明、维护入口和计数呈现。仅使用临时数据；未删除用户实际项目或会话，未宣称原生窗口端到端操作。
- 更新后 Sidecar／TypeScript／Vite／Rust release／NSIS 构建成功。最终 release 解释器确认带 /api/v1 前缀的两条 DELETE、新增生命周期字段和 SessionDeleteJobResult；28 个变更服务模块与源码字节一致。首次临时检查遗漏路由前缀导致断言失败，按实际前缀修正后通过，未修改服务实现。
- 按影响范围运行前端和真实 Rust 联调，未重复全量前端、Rust或 CoreService 套件；没有新增用户数据操作或外部付费模型调用。

## S43：输入框高度自适应（2026-09-19）

- `composer-height.test.tsx`：六项回归，验证多行增长／删除收回、长草稿高度上限与内部滚动、末尾光标可见、面板调整与中间编辑保留阅读位置、宽高变化重新换行、发送清空恢复单行。最初四项在固定高度实现上失败；末尾光标用例也先确认失败后修正。
- `npm test -- tests/composer-height.test.tsx tests/composer-selection.test.tsx tests/new-conversation.test.tsx` 首批三文件／23 项通过；补充光标回归后仅重跑高度文件六项。共 25 个不同用例通过，`npm run typecheck` 通过。
- 隔离浏览器预览使用生产 Composer 与样式，无模型调用：三行文本高度 74px；660px 面板收窄至 340px 后按软换行增长；40 行长文本在 600px／300px 面板内分别限制为约 239px／119px，末尾粘贴光标可见。清空后回到 36px、无内部滚动，页面滚动位置为 0。深浅主题和系统／衬线字体正常，浏览器错误日志为空。
- `npm run desktop:build` 通过 TypeScript、Vite、Rust release 和 NSIS 打包。既有 ui-vendor 大块提示不阻断构建；Sidecar 源码未变更，复用 rc.70 运行时。
- 改动限于输入区尺寸与滚动行为，没有修改请求协议、Rust 或 CoreService，因此未运行全量套件。浏览器验证不等同于新增原生桌面端到端验收；临时夹具及服务已清理。

## S44：后续轮次与失败反馈（2026-09-19）

- 先运行 conversation-failure，四项全部失败，确认对话区缺少失败提示。修复后执行 `npm test -- tests/conversation-failure.test.tsx tests/conversation-actions.test.tsx tests/run-projection.test.ts tests/new-conversation.test.tsx`，四文件／28 项通过。
- 新测试使用实际 ConversationPage、Composer、useRunStream 和 RunProjection，通过桥接夹具模拟第二轮被接受、终态失败、第三轮正常发送；断言原因可见、历史保留、不误提交 steer，重新打开能读取当前代次阶段原因。缺失原因和旧代次原因也有独立断言。
- `cargo test --manifest-path src-tauri/Cargo.toml --no-default-features --test live_followup -- --ignored`：一项通过。正式 Rust CoreClient 对临时 CoreService 提交第二轮，验证 HTTP 202、独立 Turn、SSE 多个增量、终态 succeeded 和两轮完整消息。使用本机协议模型及关闭独立分析流水线的既有夹具，验证后续轮次协议，不验证外部 Provider 能力。
- 对真实故障仅只读检查已关闭服务的持久状态，确认第二轮因模型能力声明失败；没有改写真实会话或模型配置。没有为诊断启动真实用户 profile，也没有外部模型调用。
- 深色英文、浅色中文／窄面板浏览器验证通过，输入框可继续编辑，浏览器错误日志为空；临时页面与服务清理完成。类型检查、717 项静态文案检查和完整桌面构建通过，未新增原生窗口端到端验收。
- 只运行受影响前端模块及一项原生 API 联调，未执行全量前端、Rust 或 CoreService 套件；服务实现与请求协议没有修改。

## S45–S46：运行界面与流式性能（2026-09-19）

- 新增四项呈现、两项运行状态、两项通知／思考投影、两项页面错误恢复、一项快照／最终消息裁剪用例。其中六项针对旧行为先失败；覆盖隐藏思考正文但保留回答、直接显示工具错误、详情按需构建、流式追加不丢代码复制状态、Thinking／等待状态、100 条增量合并一次通知及终态立即发布、页面恢复与健康子组件保留。
- 因涉及共享 Markdown 和流式状态，执行一次完整前端套件，56 文件／343 项：330 通过，13 失败。失败均来自旧夹具：两个 Provider 文件未提供 desktopAvailable，working copy 夹具未返回 ready。修正夹具后以名称过滤只重跑失败的 13 项，全部通过，没有重跑整套。后续新增页面恢复与快照裁剪分别定向通过，总计 57 文件／346 个不同用例通过。
- 类型检查、725 项文案检查通过；桌面构建完成 TypeScript／Vite、Rust release、NSIS。未修改 Rust 网络或 CoreService，未执行它们的全量测试。
- 隔离浏览器用正式 App、Dockview、RunProjection、消息和设置页面模拟持续更新：119,500 条事件、449 次通知，六次尺寸往返及设置导航保持可操作；深浅主题、中文、工具展开／错误摘要、模型按钮 14px 间距通过，浏览器错误为空。夹具及其独立 Vite 缓存已清理。没有对真实服务发送任务或放宽权限。
- 原生最大化／还原及用户设置错误页未完成同条件复现，不能将上述浏览器证据替代原生验收。只读指定 Run 的检查点确认结构化输出 JSON 解析失败；完整诊断和边界见 [运行界面报告](runtime-ui-diagnostics.md)。

## S47：规划交接与运行控件（2026-09-19）

新增回归涵盖单一停止按钮、Enter 引导/排队、重复取消和离线限制、状态连接丢失、同代次 Plan 终态交接、最新 ETag、新 Build Turn、未知接受同键重试、迟到成功、跨代次保护、成功文件回执、最新版本/删除/完整分页与 Artifact 预览。先确认缺陷失败，再修复。

本批完整前端套件执行一次：60 文件 / 366 项通过。5 项 Node 契约测试、TypeScript 和 737 项中文静态文案检查通过。服务端三个受影响模块共 22 项通过，原始规划提示回归先失败。未运行无改动的 Rust 全量或重复服务全量。

隔离浏览器页面复用正式 RunActivity/Composer/PlanOutcome，通过专用临时别名替换 Channel，没有连接用户服务。可视核对深色英文1200px、浅色中文480px、深色中文380px；计划预览返回真实组件中的 Markdown，点击 Build 到达夹具接受状态。真实账户模型是否遵循修正后的提示仍取决于实际模型响应；没有重新执行用户贪吃蛇任务。

## S48：意图预算与 Plan 确定性分支（2026-09-19）

服务端回归覆盖旧512预算下的推理空正文失败、新默认可完成意图决策、显式/模型上限与已接受配置冻结、安全诊断和事件/Attempt一致性；37个不同用例通过。客户端先以真实的intent=plan/status=skipped形状复现缺少Build入口，再修正显示条件；计划交接12项、运行失败4项通过，另5项契约检查与类型/漂移检查通过。未改Rust业务逻辑，未重复全量套件。未对用户真实模型自动重试，默认4096不是任意模型输出质量保证。
