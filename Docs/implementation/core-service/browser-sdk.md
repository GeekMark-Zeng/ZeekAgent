---
status: current
reviewed: 2026-11-02
---

# 固定快照浏览器验证：Playwright SDK 与 WebView2

## 当前路线

`run_browser` 使用固定的 Node Playwright SDK 1.64.1。Windows 默认引擎为 WebView2；调用者可用 `engine="webkit"` 明确选择保留的 WebKit。两者均在原 MXC 1.0.0／PSEC 原生隔离中运行，不自动降级为其他引擎或宿主浏览器。

浏览器专用的 `@playwright/mcp` 预设、启动器、MCP 执行器及其构建脚本已在 SDK 完整链路验证通过后删除。通用 MCP 的设置、协议、权限、提问恢复、网络传输及隔离后端仍保留。SDK 自身的发行包不做内部裁剪或修改；产品不通过其中的 MCP 服务器执行浏览器场景。

浏览器沿用现有任务合同、权限、操作账本与检查点，不接触用户主浏览器状态。数据库与维护边界见[存储与恢复](storage-and-recovery.md)。

输入范围优先使用已经确认完整依赖的精确文件列表，包含页面、脚本、样式、图片及实际 fetch 的资源。资源集合需要目录时仍可使用子树，但目录下无关的 README 等文件变化也会使该目录回执失效。不能遗漏真实依赖来保持复用，服务也不会替模型猜测并裁剪目录。每个动作和断言都必须单独声明 `tool`；表单字段放在 `browser_fill_form.arguments.fields` 内，整批参数不合法时不执行页面动作。

范围闭合后，服务从实际固定快照清单检查入口是否为一个存在的文件；目录声明包含入口路径，不代表目录内已经有该文件。缺少入口返回 `browser_entry_unavailable` 及准确相对路径，在物化验证视图、注册操作或准备浏览器进程之前停止，不借用实时工作区文件。已确认完成的操作仍先返回原回执，恢复不会因当前入口变化而重新执行。

该入口使用隔离的 HTTPS 源，不是 `file://`。通过此处验收不能证明直接双击文件也可运行；交付文档必须准确说明实际支持的启动方式和所需运行时。外部 ES module 导入在普通浏览器安全策略下需要 HTTP 源，应提供本地服务启动步骤，不通过关闭浏览器安全设置来兑现未经验证的双击启动说明。此区别同时写入 Coding 提示和工具描述，没有额外模型调用或环境降级。

页面动作或断言失败后，SDK 在同一受限页面只读观察 `document.activeElement`，将可取得的 tag、id、role、type 和 content_editable 写入失败步骤与错误反馈。标识长度有界，不读取输入值或正文；这是主文档当时的焦点，不能声称已检查 iframe 或封闭 Shadow DOM 内部焦点。页面已关闭或无法观察时不伪造焦点，也不覆盖原错误。该观察不增加模型调用、页面交互或通过断言；原整批停止、超时、取消和进程树清理继续适用。

可见性优先使用 `browser_verify_element_visible`／`browser_verify_element_hidden`，参数为实际观察到的 `target`。后者通过真实渲染器确认元素不可见或已移除，而不是只检查 `hidden` 属性，或猜测 computed style 的 `display`／`visibility` 文本。`display:none` 的元素仍可能有 `visibility:visible`，这不表示它被绘制。CSS 将 `[hidden]` 元素重新显示时，隐藏断言必须失败；普通样式值观察也不会被记为通过断言。

`browser_drag` 的 `startTarget`／`endTarget` 是实际观察到的选择器，SDK 使用终点元素的一个可见位置，并不表示“追加到该列末尾”或“放在该卡片之前”。验证精确插入顺序时，应先核对落位区域及几何信息，再用 `browser_mouse_drag_xy` 或分步指针动作选择明确落点。预期顺序必须对应真实落点；没有顺序变化要求的点击／取消回归也不能凭猜测加入整列排序预期。工具执行、权限及断言规则不因这项说明改变。

## 控制链路

### 已有场景的局部参数修订

`run_browser` 结果及失败预览提供可直接复制进 `reuse` 的 `scenario_reference`，其中只有真实 `process_id` 和场景摘要 `digest`；原步骤数单列为 `scenario_call_count`，已执行动作失败时还提供零起始的 `failed_call_index`。修正长场景时省略 `calls`，复制引用并加入 `replacements`，仅提供原步骤的完整新 `arguments`；`replacements[].index` 不包含自动插入的首次导航。不能同时提交新调用列表，也不能删除、插入或改名原动作，原 `requirement` 保留。动作 Schema、输入字节、当前权限和实际断言继续验证，不把修改期望值当成通过证据。

```json
{
  "entry_path": "board/index.html",
  "input_paths": ["board/index.html", "board/app.js", "board/styles.css"],
  "reuse": {
    "process_id": "<copy scenario_reference.process_id>",
    "digest": "<copy scenario_reference.digest>",
    "replacements": [
      {
        "index": 1,
        "arguments": {
          "function": "() => document.title",
          "expected": "Required board title"
        }
      }
    ]
  }
}
```

上面的占位值必须替换为当前工具实际返回值。来源必须是同 Run、generation、Invocation 的已确定完成浏览器进程及操作；未知结果、其他智能体或其他会话不能被借用。入口、引擎和输入路径必须与来源完全一致，新执行仍捕获当前字节并执行原完整步骤。复用的是场景描述，不保留旧页面状态，也不跳过失败场景中先前通过的步骤；宿主文件、网络和下载边界保持原样。

修订来源与原请求摘要写入已有操作元数据。相同调用从检查点恢复时直接使用已经冻结的完整场景，再由原操作回执去重或未知结果协调，不重新访问可能已回收的来源，也不重新执行已完成的工具。参数身份不符仍拒绝恢复。没有新增数据库表、开发库初始化、外部依赖或模型调用；收益是减少长 JSON 的重复生成，真正通过且输入仍有效的旧回执仍优先复用。

```mermaid
flowchart TD
    A[主 Agent 或已准入的工作 Agent 调用 run_browser] --> B[任务权限、文件归属、代际与操作账本]
    B --> C[封闭输入快照与整批参数校验]
    C --> D[所属 Windows Job / PSEC / AppContainer]
    D --> E[固定 Node SDK worker]
    E --> F{显式引擎}
    F -->|默认 WebView2| G[SDK 自定义 CDP transport]
    G --> H[匿名标准输入输出管道]
    H --> I[私有 Win32 / WebView2 COM 宿主]
    I --> J[独立 Runtime 实例、用户目录和渲染器]
    F -->|WebKit| K[SDK 启动私有 WebKit]
    J --> L[真实交互、断言、页面树和截图]
    K --> L
    L --> M[逐步返回、核对归属、确认继续]
    M --> N[结束完整进程树，再导入所属产物]
    N --> O[持久回执与质量门禁]
    O --> P[检查点复用或明确的失败、未知结果]
```

标准的 WebView2 CDP 示例使用本机调试端口。实测当前隔离连同容器内自回环连接也返回 `WSAEACCES=10013`，因此没有开放调试端口或网络例外。固定 SDK 版本的公开类型支持 `connectOverCDP(transport, options)`；本实现使用该接口，将消息通过匿名管道交给 `CallDevToolsProtocolMethodForSession`，原生事件经 `GetDevToolsProtocolEventReceiver` 返回。没有导入 SDK 私有模块、修改其源码、命名管道监听器、WebSocket 服务或 HTTP 代理。

WebView2 的 COM CDP 接口已经附着于当前页面，而 SDK 期待浏览器级主会话。因此适配器只转换主页面的会话信封：目标身份从原生 `Target.getTargetInfo` 获取，页面及子会话事件来自真实 CDP。它不合成页面内容、输入结果、断言或成功状态。不可用的协议命令如实失败；不以空对象伪装其结果。

`noDefaults=true` 避开 WebView2 不允许的浏览器级下载覆盖命令。下载由原生 `DownloadStarting` 直接取消；权限请求、新窗口、页面宿主对象和 WebMessage 禁用。焦点仿真单独启用，不授予宿主输入注入。此选项不是关闭沙箱。

## 隔离边界

- 原 `workspace_policy` 的网络、UI 和 DACL 策略未改变：外网、入站、宿主回环拒绝，剪贴板与宿主输入注入拒绝，禁止 DACL 回退，不增加 capability。
- HTML、JS、CSS 和资源只能来自声明的固定快照；真正的工作区目录显式拒绝。SDK 路由只服务固定 `https://preview.zeek.invalid` 的常规文件，拒绝链接、越界、`.git`、非 GET／HEAD、外部请求及 WebSocket。
- SDK／原生宿主是受信任的打包依赖。只增加所选系统 WebView2 版本目录的精确只读依赖路径，没有扩大项目读写范围。Runtime 只能从系统安装位置选择，不能由场景指定程序、参数、profile 或连接地址。
- 每次场景使用新 scratch 和用户数据目录，不接触 Studio 主 WebView、Electron preload、现有浏览器状态或 Provider 凭据。Agent 只能传入准入的动作及页面内函数，不能执行任意 Node 脚本、上传文件或安装依赖。
- 原生宿主在缺少 AppContainer 或所属 Job 时拒绝启动。每个步骤继续前，父级用**自己的 Job 句柄**核对 Node、宿主、WebView2 浏览器及辅助进程；同时核对 AppContainer，以及渲染器受限令牌和 Win32k 限制。无法核实即终止，不能继续操作。
- 实现不使用 `--no-sandbox`、沙箱关闭标志、ACL 修改、宿主回退、Electron 迁移或 Linux 容器。

WebView2 网络辅助进程默认可能包含 `--service-sandbox-type=none`，它仍受外层 AppContainer／PSEC 和所属 Job 约束。渲染器内部沙箱由令牌和缓解策略单独核实，不能用渲染器结果代替其他进程的核对。

## 场景合同和证据

单场景接受最多 128 个有序动作，长航线可直接使用 SDK 原生按键逐步通关，避免为了旧的 32 步上限另造测试交互或合成键盘事件。整批仍先校验再执行，首个错误停止；单工具超时、最大 600 秒场景超时、输出边界、只读输入及 AppContainer／Job／Win32k 检查不变。每次场景仍从空存储开始，需要连续状态的动作应放在同一场景。结果的 `context_lifecycle` 明确区分入口加载前的空环境、同场景刷新保留存储，以及不同调用之间不继承页面和存储；这只是对现有隔离语义的说明，不引入共享浏览器状态。

连续的同步按键可以使用 `{"tool":"browser_press_keys","arguments":{"keys":["ArrowRight","ArrowDown","z"]}}`，复用单键动作的原生 Playwright 输入实现，依次按下并释放每个键，减少重复动作外壳。每个键仍计入整场景 128 个展开动作的保护范围；序列本身不增加断言数。失败会给出已完成的按键数量，停止后续步骤，不把前缀当成整体通过。异步动画、导航或加载需要在批次之间使用原有观察与等待条件，不承诺快速连续按键能替代状态同步。动作 Schema、沙箱、固定输入、场景复用和进程恢复规则相同。

入口与输入均以工作区根为基准：`entry_path="game/index.html"` 对应 `input_paths=["game"]` 或该页面及资源的精确路径，不能把子目录内入口 `index.html` 与根相对输入混用。未覆盖入口时，错误定位到 `input_paths`，给出配套示例；不自动改写路径或扩大文件范围。场景成功只证明记录中的检查，正式验收与最终交付仍由运行时质量门禁决定。

`browser_press_key.key` 表示一个按键或组合键（例如 `ArrowRight`、`Control+Z`），不是整串航线。离散步进使用重复点按或 `browser_press_keys`，不能传入 `RRDD` 之类的自定义字符串。需要让连续游戏循环观察按住状态时，使用 `{"tool":"browser_press_key","arguments":{"key":"ArrowRight","hold_ms":350}}`，经 SDK 原生 `keyboard.press(..., {delay})` 在按下与松开之间保留指定时长，随后释放。`hold_ms` 为可选整数，范围 0～5000 毫秒，省略或 0 保持原点按语义；不是等待页面就绪，也不是通过断言。它不模拟系统自动重复按键，依赖重复 `keydown` 的页面仍应明确发送点按。场景总时限、动作数量、原生输入和所属清理边界不变，不新增长驻的按住会话或执行工具。

同场景内的 `browser_reload` 接受空参数对象，刷新当前页面并保留该场景的浏览器存储，不要求模型重写入口 URL。需要在真实入口初始化前设置测试条件时，先用 `browser_add_init_script` 的 `script` 字符串注册页面 JavaScript，再刷新并执行实际断言。例如 `{"tool":"browser_add_init_script","arguments":{"script":"localStorage.setItem('draft','saved');"}}` 后跟 `{"tool":"browser_reload","arguments":{}}`，可以直接测试入口恢复，无需为设置存储另造 HTML 页面。脚本不会在注册时执行，且同一场景后续页面加载会继续应用；需要不同条件的独立场景应分开运行。

这两个动作沿用公开 SDK、当前固定快照路由和原生步骤确认。初始化脚本只有页面世界权限，不接受 `path`、Node 对象或宿主文件；刷新不能传入任意 URL。整批参数在导航前拒绝非法字段。设置与刷新均不增加断言数，不能以成功设置测试环境替代产品行为验证。SDK 脚本和 Schema 原本已计入环境指纹，能力更新会正常使不匹配的旧浏览器证据失效，完成操作的恢复仍返回原回执，不重复执行。

示例可在一次调用中完成状态变化、存储重开、断言和截图：

```json
{
  "entry_path": "game/index.html",
  "input_paths": ["game"],
  "engine": "webview2",
  "calls": [
    {"tool": "browser_click", "arguments": {"target": "button#start"}},
    {"tool": "browser_verify_text_visible", "arguments": {"text": "Playing"}, "requirement": "The game starts"},
    {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
    {"tool": "browser_take_screenshot", "arguments": {"type": "png", "filename": "narrow.png"}}
  ]
}
```

动作名称继续使用 `browser_*`，属于 ZeekAgent 场景合同，不代表 MCP 调用。精确参数在 `builtin/browser_sdk/schemas.json` 中维护；整批在启动浏览器之前校验。使用观察到的唯一 CSS 或 role selector，不接受其他工具产生的临时 ref。参数错误给出具体 `calls[n].arguments` 字段与涉及的 schema；启动前未能执行步骤时仍保留相应定义。纠错阶段已有 `search_tools` 时，可用 `query: "run_browser.browser_press_key", include_schema: true` 查询单个动作的参数，复用当前父工具准入过滤，不启动页面、快照或进程。不要仅为查询参数，对尚不存在的入口运行空场景。

显式使用空 `calls` 时仍检查实际存在的入口，返回初始观察及全部已实现动作的 schema，包含原生鼠标移动、按下／抬起、坐标拖动、表单及选择动作；这是真实页面检查，不是无输入的能力发现。已执行场景不重复返回通过预校验的 schema，包括普通断言失败；动作、失败原因、页面证据和隔离证明照常保留。能力发现不是每次请求自动注入的额外模型调用。

`browser_evaluate.arguments.function` 接受零参数函数或页面表达式，例如 `() => document.title`、`async () => { return document.title; }`、`(() => document.title)()`。允许末尾分号。固定包装函数通过 SDK 在页面里解析一次：函数调用一次，已执行表达式直接返回其结果；不再给结果盲目拼接 `()`。不会在 Node 中执行用户源码，也不会捕获错误后换一种包装重新执行。语法错误、运行错误、单次超时继续产生失败回执，不能因函数返回而伪造 `browser_verify_*` 断言。

计算样式、页面几何或复杂状态条件使用 `browser_verify_expression`，参数同为 `function`，例如 `() => document.documentElement.scrollWidth <= document.documentElement.clientWidth`。页面内只执行一次；未提供 `expected` 时，异步结果必须严格为布尔 `true`，`false`、数字 `1` 等非布尔值、异常和超时均失败，并停止后续动作。非布尔结果保留真实观察值，并提示在 `arguments.expected` 中提供明确预期或比较所观察的状态；不得把对象强转为 true，也不得用常量 true 代替检查。只有实际成功的该动作计入断言数。普通 `browser_evaluate` 即使包含自定义 `throw` 仍是观察动作，不静态猜测源码中是否包含断言，也不把旧观察回执追认为正式断言。该动作没有新增 Node 执行、宿主访问或文件权限。

需要观察具体数量、文本或复合状态时，可提供显式 JSON `expected`，例如 `{"function":"() => document.title","expected":"Task Board"}`。结果与预期进行严格深比较，失败保留 actual／expected 差异、步骤序号和要求标签，避免只有 `false` 而不得不重跑整个场景获取实际值。预期来自需求和确认的测试前置条件，不能复制失败观察来放宽结果；原有无 `expected` 调用语义不变。真实交互结论应使用原生指针／键盘动作，脚本派发的合成事件不能证明焦点或指针捕获行为。

每个 `calls` 元素固定为 `{"tool":"browser_click","arguments":{"target":"button#start"},"requirement":"Start the game"}`。参数不能平铺，`name`／`action` 不是别名；错误反馈包含完整有效结构，且在任何动作执行前拒绝。原生动作 Schema 仍校验整批调用，未知动作和额外字段不会自动修正为另一种操作。

文本可见性按全部匹配项判断：`browser_verify_text_visible` 与 `browser_wait_for.text` 等待至少一个可见匹配；`browser_wait_for.textGone` 只有在不存在可见匹配时才通过。隐藏的菜单、模板或离屏页面内的同名文本不能造成误失败，也不能掩盖仍然可见的文本。`browser_verify_list_visible` 对每个条目应用同一规则，但查询仍限定在 `target` 内。实现先使用公开的 [Locator.filter({visible:true})](https://playwright.dev/docs/api/class-locator#locator-filter)，再执行 SDK 原生等待，不绕过超时或用观察值伪造断言。WebView2／WebKit 的隐藏同名元素、全隐藏、仍可见以及容器外匹配均有原生隔离回归覆盖。

场景最多 128 个动作，单次场景最长 600 秒，并保留输出字节边界，不增加任务总时限或模型 Token 预算。动作顺序执行，首错停止。只有 `browser_verify_*` 的真实成功断言才计入执行验证；打开页面、求值和截图不能独自通过必需的执行质量门禁。

页面树由真实 SDK 可访问性快照生成，截图由真实浏览器生成。完整文本、图片及长求值结果作为有操作归属的产物保留，模型预览沿用已有精确页面树差分。图片能力模型继续收到原生图片块；纯文本模型不能声称看过图片。

后续可以通过 `read_artifact(artifact_id=截图编号)` 直接查看原始截图，无需重跑场景。图片回读继续核对会话、任务归属和输入授权，并校验当前模型的图片格式能力；不能从兄弟任务的报告文字获得访问权。图片不接受字符分页。已结束阶段的旧图只有在摘要与 MIME 精确匹配且当前有回读能力时才投影为引用，当前浏览器结果仍原生展示。

向独立验收提供可复用进程回执时，每份浏览器报告直接保留最近一份**完整**页面树，仍位于原步骤，避免为查看末态而先读取一个很小的产物。其他页面树通过原产物引用访问；若报告没有完整页面树，则不将部分观察冒充完整末态。所有动作、逐步结果、错误、断言数及产物引用均保留。历史工具消息压缩仍移出全部旧页面树，不因这个验收视图恢复整段历史。保留页面状态不授予旧 selector/ref 新的操作权限，也不使不匹配的输入、环境或归属回执通过质量门禁。

同名截图在 scratch 内带独立步骤前缀，产物仍使用调用者提供的显示名；后一步不能覆盖前一步像素。控制台与网络观察保留完整 JSONL 产物，预览明确标注总数及完整性；超过原有 16 MiB 文件边界会明确失败，不截断后冒充完整证据。

## 回执、取消和恢复

执行复用 `ValidationTools`、`ProcessService`、现有操作 ID 和只读快照回执。新记录注明 `validation_backend=playwright_sdk`、引擎及场景，环境指纹包括 SDK、脚本、原生宿主构建身份及所选 Runtime／WebKit。引擎和环境变化会使旧证据不再匹配，不把 WebKit 或旧 MCP 结果冒充新 WebView2 的结果。

SDK worker 返回一个完整步骤后等待父级确认，父级检查停止请求和原生归属后才允许下一步。正常结束、显式取消、单次调用超时或启动／断言失败都会关闭完整所属 Job，然后才导入专属输出，随后删除临时目录。已接收步骤在受控取消／超时报告中保留，后续动作不再执行。

已提交的完整操作恢复时直接还原持久回执和图片，不再启动浏览器。原生工具消息使用通用产物还原路径，旧 `mcp-result.json`／`native_mcp_result` 继续可读；新浏览器使用 `tool-result.json`／`native_tool_result`。通用 MCP 仍使用自己的协议和旧标记。

进程执行结束不等于场景验证通过。只有退出码为零且正常结束的浏览器调用才标为工具成功；场景失败、超时或取消返回工具错误，简短预览保留 `browser_error` 及原进程回执。失败的已提交操作仍可还原错误结果和完整证据，不能因显示为失败而重新启动浏览器。只打开页面的成功观察继续与质量门禁所需的有效断言分开判断。

服务被强制中断且没有最终确认时，仍由原有恢复机制标记结果未知并阻断自动重放；不尝试从某个 DOM 步骤重建页面，也不把“已经输出进度”当作完整操作提交。未完成的旧后端操作不会静默切换为 SDK 重新执行。阶段内断电恢复与部分页面状态续接不在本轮新增范围内。

## 构建和维护位置

除桌面脚本外，下表代码位置均相对 `CoreService/src/`。

| 位置 | 职责 |
| --- | --- |
| [capabilities/browser/integrations/browser_sdk_runtime.py](../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_sdk_runtime.py)、`browser_sdk_capability.py` | 固定版本、明确选引擎、环境指纹、真实点击预检及短期缓存 |
| [capabilities/browser/integrations/browser_sdk_process.py](../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_sdk_process.py) | 参数校验、原生执行、步骤确认、停止、证据导入及报告 |
| [capabilities/browser/integrations/browser_security.py](../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_security.py) | 所属 Job、AppContainer、渲染器缓解策略核对 |
| [capabilities/processes/integrations/native_stdio.py](../../../CoreService/src/modules/capabilities/processes/internal/integrations/native_stdio.py) | 与协议无关的有归属双向进程；浏览器与通用 MCP 分别使用 |
| `builtin/browser_sdk/launch.cjs`、`actions.cjs`、`preview.cjs` | SDK 批次、公开动作实现与只读资源路由 |
| `builtin/browser_sdk/webview2.cjs`、`native/host.cpp` | 匿名 CDP transport 与私有 COM 宿主 |
| [agent/runtime/browser_tools.py](../../../CoreService/src/modules/agent/internal/runtime/browser_tools.py)、`verification_evidence.py` | 任务准入、产物、回执恢复、质量门禁 |
| `StudioClient/scripts/prepare-browser-sdk.mjs`、`prepare-webview2-host.mjs` | 构建时安装锁定 SDK／WebKit、校验 Microsoft SDK 包并编译原生宿主 |

桌面构建固定 `Microsoft.Web.WebView2 1.0.3650.58`，校验官方 NuGet 包 SHA256，使用 Windows SDK／MSVC 编译 x64 宿主并生成源／二进制摘要。打包 Node、SDK、匹配的 WebKit 和许可；复用本机已安装的 Microsoft WebView2 Runtime。任务运行时不编译、不下载安装，独立 CoreService 部署也需要准备同样的浏览器运行时。

此实现缩减了 MCP 初始化和目录查询，没有增加模型调用。但 SDK 连接 WebView2 属于 CDP 路线，不能据此承诺所有浏览器级 SDK 功能或其他 Runtime 版本都兼容，也不能将小场景耗时外推为整轮 Coding 任务加速。完整证据及边界见[本轮验收](../../archive/verification/core-service/playwright-webview2-2026-10-24.md)。

已有[历史长任务实测](../../archive/verification/core-service/browser-sdk-long-task-2026-10-24.md)保留当时的场景、修复和耗时。它不能证明当前环境或所有 Runtime 版本已通过，新的真实验证按[当前验收方法](../../verification/README.md)记录。

验证调用形状错误时仍整批拒绝、零动作执行。若 `browser_verify_expression` 将 `expected` 错放在调用顶层，反馈明确指向 `arguments.expected` 并提供完整正确调用，要求保持原预期值，不回显可能私密的夹具值。复合断言优先返回具名状态对象并显式严格比较，以便失败回执定位具体不一致；不自动纠正、忽略或放宽断言。对象结果漏填预期时，失败回执保留实际对象并提示 `arguments.expected`；不能把对象强转为 true，也不会自动补预期或继续后续动作。

## 官方参考

- [Playwright WebView2](https://playwright.dev/docs/webview2)、[connectOverCDP 与 noDefaults](https://playwright.dev/docs/api/class-browsertype#browser-type-connect-over-cdp)。自定义 transport 的准确签名由固定 1.64.1 发行包的公开 `ConnectOverCDPTransport` 类型及实际连接核验。
- [SDK 页面求值与宿主环境分离](https://playwright.dev/docs/evaluating)、[page.evaluate](https://playwright.dev/docs/api/class-page#page-evaluate)。固定版本的字符串求值不会自动调用函数，因此函数／表达式区分在受控页面包装中进行。
- [WebView2 原生 CDP](https://learn.microsoft.com/microsoft-edge/webview2/how-to/chromium-devtools-protocol)、[多会话调用](https://learn.microsoft.com/microsoft-edge/webview2/reference/win32/icorewebview2_11)。
- [WebView2 安全开发](https://learn.microsoft.com/microsoft-edge/webview2/concepts/security)、[进程信息](https://learn.microsoft.com/microsoft-edge/webview2/reference/win32/icorewebview2environment8)。
