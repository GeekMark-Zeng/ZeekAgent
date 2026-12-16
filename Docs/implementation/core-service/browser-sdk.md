---
status: current
reviewed: 2026-12-16
---

# 固定快照浏览器验证：Electron Chromium 与 Playwright SDK

## 当前路线

`run_browser` 使用固定 Playwright SDK 1.66.0，默认 `engine="chromium"`，由配对的 Electron 45 宿主驱动自带 Chromium。每个场景使用独立、非持久 Session 和启用沙箱的 WebContentsView，验证与客户端预览使用同一页面。显式 `engine="webkit"` 保留 Windows MXC／PSEC 原生隔离链路；不会在同一操作内静默切引擎。

默认 Chromium 只向桌面管理的本机服务开放。独立服务仍可正常启动；未配对时明确说明 Chromium 不可用，若真实 WebKit 预检通过则提供显式 WebKit，调用必须写出引擎。无需系统 WebView2 Runtime、COM 宿主或额外 Chromium 下载。当前未实现外部服务手动配对。

每次验证在自己的分区注册快照的 HTTP、HTTPS 和文件读取入口。关闭快照时，宿主撤销本次注册并中止仍在等待的 HTTP 转发。若初始化只成功了一部分，宿主仅清理已经取得的注册。验证结束后关闭连接并清理存储、缓存和临时输出。重复关闭返回同一次清理结果。[快照生命周期回归](../../../StudioClient/tests/browser-snapshot-site.test.ts)

桌面准备脚本会清理构建缓存与随包目标中的旧 WebView2 脚本、专用宿主、构建记录和许可证，避免旧 wheel 数据重新引入退役后端；不卸载系统 Runtime。最终产物有独立回归检查，新版本不携带旧 COM／native 构建目录。

浏览器专用的 `@playwright/mcp` 预设、启动器、MCP 执行器及其构建脚本已在 SDK 完整链路验证通过后删除。通用 MCP 的设置、协议、权限、提问恢复、网络传输及隔离后端仍保留。SDK 自身的发行包不做内部裁剪或修改；产品不通过其中的 MCP 服务器执行浏览器场景。

浏览器沿用现有任务合同、权限、操作账本与检查点，不接触用户主浏览器状态。数据库与维护边界见[存储与恢复](storage-and-recovery.md)。

收到停止或桌面宿主断开时，服务会主动唤醒正在等回执的验证。已入队的就绪报告必须再次通过停止状态和宿主代次检查，挂载的工作区应用才可启动。一次动作的账本写入期间发生撤权时，已写入的事实保留，后续动作得不到许可。快照文件的异步读取结束后也要再次核对执行身份，才能返回内容和更新入口摘要。[历史记录 · 撤权竞态和停止延迟](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器等待回执期间的停止与断线)

每项验证受理时会保存当前宿主的 Chromium 版本、宿主指纹和 SDK 信息。验证结束后，即使清理工作区应用期间已有新宿主配对，最终证据仍引用执行该项验证的构建。[回执归属回归](../../../CoreService/tests/integrations/test_desktop_browser_host.py)

配对 Chromium 在准备临时文件或隔离页面时失败，会在清理资源后向所属工作区提交起始回执。服务核实这是该项领取的第一条报告，且尚未确认页面就绪，随后持久记录这次失败。报告包含 `failure_phase=preparation`、退出码 1 和零个断言。工作区可以在故障解除后发起新的检查。挂载的工作区服务在浏览器安全条件核实后才启动。已经发出页面动作、宿主失联、或缺少明确准备阶段回执的异常继续按原恢复规则处理。[历史记录 · 故障与恢复实测](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器准备失败与迟到的领取回执)

这条准备边界也覆盖控制器打开空白页、准备连接 Chromium 的过程。桌面一旦提交就绪回执，服务就可能开始启动挂载的应用。此时即使确认响应仍在路上，丢失原页面也要保留进度供核对。动作意图、重传与故障回执共用本次执行的顺序，其他工作区可以继续验证。[历史记录 · 就绪确认与故障回执的顺序](../../archive/verification/shared/concurrency-2026-12-15.md#网页退出时仍在途的动作回执)

输入范围优先使用已经确认完整依赖的精确文件列表，包含页面、脚本、样式、图片及实际 fetch 的资源。资源集合需要目录时仍可使用子树，但目录下无关的 README 等文件变化也会使该目录回执失效。不能遗漏真实依赖来保持复用，服务也不会替模型猜测并裁剪目录。每个动作和断言都必须单独声明 `tool`；表单字段放在 `browser_fill_form.arguments.fields` 内，整批参数不合法时不执行页面动作。若将步骤说明写入不接受该字段的 `calls[i].arguments.requirement`，预检会给出出错字段和正确位置 `calls[i].requirement`。服务不回显说明内容，不自动挪动或合并字段，须由调用方修正后重新提交。

范围闭合后，服务从实际固定快照清单检查入口是否为一个存在的文件；目录声明包含入口路径，不代表目录内已经有该文件。缺少入口返回 `browser_entry_unavailable` 及准确相对路径，在物化验证视图、注册操作或准备浏览器进程之前停止，不借用实时工作区文件。已确认完成的操作仍先返回原回执，恢复不会因当前入口变化而重新执行。

入口默认 `entry_mode="preview"`，使用隔离 HTTPS。配对 Chromium 另支持 `file` 和 `http`：前者在真实 `file://` 页面源下读取所属快照字节，检验文件协议的资源、存储与页面行为；后者使用宿主创建的临时回环静态 HTTP 服务。它们仍只访问同一份固定快照，不读取实时工作区，也不开放任意宿主路径或服务器。WebKit 当前只支持 preview，不支持的组合在执行前拒绝。

首次导航记录实际 URL；显式 `browser_navigate` 仍填写原逻辑 HTTPS 入口，由宿主映射到已选择的传输。回执与场景复用保留 `entry_mode`，复用时不能偷换入口类型。文件协议验收不证明 Windows 文件关联或其他浏览器版本；静态 HTTP 验收也不证明 README 中任意项目后端或 `python -m http.server` 命令已启动。交付说明必须准确，承诺的自有服务启动需要独立命令证据。外部 ES module 导入在正常文件协议安全策略下可能失败，不能关闭浏览器安全设置来通过验收。

网页原生 `alert`／`confirm` 使用 `browser_expect_dialog` 在触发前声明一次精确类型、消息和 accept 布尔值，随后另行断言页面结果。未出现、未声明或内容不匹配都会失败；未声明的弹窗取消，不无限阻塞。早期 Electron 45.0.0 宿主会在 CDP 已处理时仍创建原生窗口，目前固定并验证 45.7.0，因此只对所属验证页绑定版本限定的对话框适配器，保留真实 Blink 回调，避免原生展示，关闭时取消待处理回调并恢复原处理器。没有覆盖网页的 `window.confirm`、全局自动确认或改动普通用户浏览页。Electron 的 `window.prompt` 仍不支持，不声称已经验证。版本或监听器合同变化时拒绝启动，必须重新验收适配器。

Chromium 的 `browser_download {target:'#export'}` 通过一次原生点击捕获一份实际下载，返回原始文件产物及文件名、MIME、字节数、SHA-256；只允许所属主框架、相同页面来源，下载只能写到宿主生成名称的当前执行临时目录。无主机保存路径参数；未声明下载仍禁止。16 MiB 大小边界、十秒完成等待、关闭取消与执行结束清理适用；WebKit 在执行前拒绝此动作。下载完成不属于内容通过断言，需要读取产物，依据业务数据另行核对。替换 Blob、URL 或锚点点击只能检查应用生成逻辑，不能代替真实文件交付。

`browser_upload {target:'#import-file',download_step:0}` 可在同一场景中把此前实际下载的原始字节选入真实文件输入框，包括隐藏的 input。`download_step` 是不含自动导航的 `calls` 零起始编号，也由下载结果返回。只接受本场景已完成下载，选入前再次核对字节摘要；没有任意路径、跨任务文件或新的网络权限。先声明可能出现的确认框，再验证导入后状态及重载。该动作验证网页文件选择与应用导入逻辑，不操作或声称验收了操作系统原生文件选择窗口。

当此前恰好有一次下载时，可以把 `download_step` 写为 `"only"`。服务在准入前解析为明确的零起始索引，场景修订使用同样的规则。没有下载、多个下载、引用尚未发生的下载或明确给出错误数字时都会拒绝，并提示当前可用的编号，不会猜选文件。

测试损坏备份保护与恢复可在同一旅程先尝试坏文件。拒绝后必须再次断言原数据受到保护，再选入此前下载的正确备份。立即恢复和刷新后的数据各需独立验证。不能用上传前的旧断言、成功提示或其他进程的截图代替。

页面动作或断言失败后，SDK 在同一受限页面只读观察 `document.activeElement`，将可取得的 tag、id、role、type 和 content_editable 写入失败步骤与错误反馈。标识长度有界，不读取输入值或正文；这是主文档当时的焦点，不能声称已检查 iframe 或封闭 Shadow DOM 内部焦点。页面已关闭或无法观察时不伪造焦点，也不覆盖原错误。该观察不增加模型调用、页面交互或通过断言；原整批停止、超时、取消和进程树清理继续适用。

可见性优先使用 `browser_verify_element_visible`／`browser_verify_element_hidden`，参数为实际观察到的 `target`。后者通过真实渲染器确认元素不可见或已移除，而不是只检查 `hidden` 属性，或猜测 computed style 的 `display`／`visibility` 文本。`display:none` 的元素仍可能有 `visibility:visible`，这不表示它被绘制。CSS 将 `[hidden]` 元素重新显示时，隐藏断言必须失败；普通样式值观察也不会被记为通过断言。

`browser_drag` 的 `startTarget`／`endTarget` 是实际观察到的选择器，SDK 使用终点元素的一个可见位置，并不表示“追加到该列末尾”或“放在该卡片之前”。验证精确插入顺序时，应先核对落位区域及几何信息，再用 `browser_mouse_drag_xy` 或分步指针动作选择明确落点。预期顺序必须对应真实落点；没有顺序变化要求的点击／取消回归也不能凭猜测加入整列排序预期。工具执行、权限及断言规则不因这项说明改变。

浏览器下载声明为 `application/json` 时，证据入库在验证 UTF-8 与文本控制字符后保留 JSON 类型，`read_artifact` 可以按原分页规则读取原字节。即使宿主安全临时文件名以 `.bin` 结尾，也不依据扩展名错误降级为二进制；JSON MIME 本身不证明业务结构有效。无效 UTF-8、二进制控制字节、跨会话或仅供导入的附件仍按原规则拒绝。此修复不改写旧证据、不重放下载，也不改变下载来源、大小、摘要和任务授权边界。

## 控制链路

### 受控的坏文件与已损坏存档

`browser_upload` 不带 `fixture` 时仍从本场景已完成的 `browser_download` 选择原始字节。需要真实检查拒绝行为时，可在同一次上传指定 `fixture: {kind: 'replace', path: ['orders', 0, 'date'], value: '2024-02-30'}`，只替换已有路径上的一个标量；也可指定 `fixture: {kind: 'invalid_json'}` 选择不可解析的 JSON。派生输入必须来自本场景有权使用且摘要仍匹配的 UTF-8 JSON 下载。派生操作限 512 KiB、路径最多 12 层，只在内存中生成；不接收宿主路径，不修改原件，也不把派生文件算成原样回导。回执分别记录原摘要、新摘要、源下载步骤和派生类型。直接回导的原有文件边界保持不变。

`browser_corrupt_saved_json {key: 'observed-ledger-key', download_step: 0}` 在当前隔离页面读取一个实际存在的 JSON `localStorage` 项，记录损坏前规范化数据的 SHA-256，并安装不可解析标记。只在当前场景持有有限数量的摘要，不在回执保存原账本正文。重新打开页面后，`browser_verify_saved_json {key: 'observed-ledger-key', state: 'protected'}` 检查坏字节是否被启动逻辑覆盖。再经用户可用的文件入口选入无 `fixture` 的原备份，`state: 'restored'` 检查完整数据与原摘要一致。最后重载并再次执行相同检查。验证要求的是等价 JSON 数据，空白和对象键顺序不影响结果，数组顺序、类型和数值仍需一致。这组动作不操作用户自己的浏览器数据或历史任务。

### 已有记录的全字段编辑证据

`browser_begin_form_edit {target:"#edit-form"}` 在编辑已有记录前读取可见、启用且可编辑的原生字段，记录当前视口和原值。其后的 `browser_fill_form`、`browser_type`、`browser_select_option` 将真正发生变化的值记在页面之外的 SDK 状态中；页面脚本不能直接制造这份记录。没有开始此证据流程时，原生输入保持原行为。输入导致控件消失时，观察失败不覆盖输入操作本身的结果。

保存并重新打开表单后，`browser_verify_form_values` 接收容器及 `fields:[{target:"#name",value:"New name"}]`，逐一核对实际显示值、原生输入值与编辑前原值。每一个可见可编辑字段都必须覆盖，并且确实发生变化；遗漏库存、输入未改变、脚本代填、保存忽略字段、把预期降低为错误保存值均会失败。同名 radio 组按一个选择计算，多选列表保留完整数组，数值输入允许等价的数字格式；只读、禁用、隐藏及文件输入不计入编辑字段。这不是自定义组件的通用语义解析器，仍需选择正确的实际表单容器与控件。

持久化验收还需要同一场景内保存后断言、reload／navigate、重新打开表单后的字段断言，正式门禁检查动作顺序及视口。SDK 新文件随 Electron 与显式 WebKit 后端一起打包并计入资产指纹，不提供任意宿主文件、网络或权限通道。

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
    A[主智能体或已准入工作智能体] --> B[权限、文件归属、代次、操作账本]
    B --> C[封闭输入快照与整批校验]
    C --> D{明确引擎}
    D -->|Chromium| E[DesktopBrowserExecutor / 私有配对通道]
    E --> F[Electron BrowserHost / 独立 Session]
    F --> G[所属页面的定向 CDP / 共享 SDK runner]
    D -->|WebKit| H[NativeStdioChannel / PSEC / WebKit worker]
    G --> I[步骤意图、真实结果与产物]
    H --> I
    I --> J[已有 Process 账本与质量门禁]
    F --> K[同页面只读预览 / 后台]
    K --> L[人工接管：确认步骤边界后暂停]
    L --> M[保留记录，结束后要求新场景验证]
```

## 宿主通信与隔离边界

Windows 上的浏览器快照服务通过标准输入输出连接原生隔离进程。旧实现把子进程的配置根目录放在服务数据目录的多层子目录中，Windows 容器还会在该路径下追加 `Packages\sandbox.{GUID}\AC\Temp`。本机同一份服务在 141 字符数据目录中能保存记录，在 151 字符目录中则等不到首个回执。三工作区场景下，页面已经收到点击，随后因未显示「已保存」而进入结果待核对。

服务现从系统临时目录和应用数据目录中选择较短且位于只读源、运行时和禁止路径之外的位置，为每次执行创建独立的可写临时目录。策略文件单独保存在应用数据目录。进程退出后先收集产物，再回收本次执行的临时目录。相同的 151 字符路径修复后在 0.253 秒返回 HTTP 201，保留了原请求期限。三进程并行下，实际读取、仅提供文件和辅助服务三种交付换版用例均通过。[原生通道和目录回收](../../../CoreService/src/modules/capabilities/processes/internal/integrations/native_stdio.py) · [保存、重开与目录边界回归](../../../CoreService/tests/integrations/test_snapshot_application.py) · [三工作区换版回归](../../../CoreService/tests/api/test_hyperagent_version_chain.py)

三工作区验收遇到待核对工单时，会读取该工单的原生执行状态。若服务已经确认有结果未知的操作，验收立即报出具体工单和原因。用原失败库的副本回放，从开始查询到报出页面工单耗时 0.323 秒，早先会等待 90 秒。成功库副本在 0.560 秒内读回了三份真实执行回执。

每次进入 `CoreRuntime.serve()` 都创建独立的 `DesktopBrowserHost`，由 `RuntimeAssembly` 注入 `ProcessService`。能力模块不依赖桌面 UI。桌面主进程通过内建服务的私有 stdin 传递随机配对密钥，服务启动参数、日志、模型及 renderer 均不携带该密钥。专用路由位于 `service/internal/api/browser_hosts.py`，不进入 OpenAPI／普通操作目录；网页 Origin、错误密钥、旧 epoch、重复领取或冲突报告均拒绝。

同一次运行中，桌面宿主可以按原协议断线续接。服务退出后关闭未取走的浏览器工作并撤销旧注册，再次启动必须重新配对。即使宿主在同一进程中复用了运行时对象，上一轮的 epoch 也不能续接或领取新工作。[运行时复用回归](../../../CoreService/tests/runtime/test_core_runtime.py)

控制通道传输获准的整场景、资源请求和有序结果，不提供通用 CDP／Node 执行入口。CDP 只存在于 Electron 内部，并绑定所属 WebContents；拒绝应用级 Browser 控制、其他 target 和伪造 child session。共享 runner 使用公开 SDK，根会话封套适配不伪造页面内容、点击或断言。

默认 Chromium 的安全配置是 `electron_sandboxed_snapshot_v1`。每次领取后，Studio 用安装包内的同一可执行文件启动一个专属 Electron 进程。受信监督程序先加入 Windows 作业对象，再创建该进程，并按两侧的真实进程身份绑定原生窗口。Studio 持有服务端配对密钥、执行标识和回执序号。一次性凭据只认证本次执行的本地管道；工作进程可以通过它请求这次获准的资源、挂载应用和回执。服务探测页独立运行，用户可接管的页面必须归属于具体工作区会话和 Run。

真实页面启动时核对 Chromium renderer 沙箱、页面内 `process`／`require` 不可用，以及使用独立 Session。可信 SDK 运行于本次验证进程，回执继续记录 `outer_appcontainer: false`。Studio 关闭或回收无响应的工作进程时，Windows 作业对象一并结束其子进程。源进程意外退出立即撤销其资源请求；已提交就绪回执的任务保留原进度供核对。[每次执行的宿主与权限](../../../StudioClient/desktop/browser/isolated-executions.ts) · [Windows 作业对象](https://learn.microsoft.com/windows/win32/procthread/job-objects)

资源只能来自服务封闭的固定快照。Electron Session 协议 handler 与 WebKit SDK route 共用 `preview.cjs` 的读取规则，只允许 GET／HEAD 常规文件，拒绝路径逃逸、链接、`.git` 和缺失资源。Electron 按选定模式映射私有文件命名空间或静态 HTTP 源；回环服务器需要只有可信宿主持有的随机租约，其他本机客户端直接访问返回 403，结束时关闭监听和连接。不存在任意 HTTPS／DNS 或宿主文件回退；webRequest、WebSocket 拒绝与每个宿主的私有只拒绝代理共同封闭其他网络。WebRTC 使用代理限制策略，代理不解析、保存或转发请求；不靠页面 JavaScript 覆盖全局对象作为安全边界。下载、新窗口、工作区外文件与页面权限均拒绝。

每场景空存储、页面内 JavaScript、键鼠、Canvas、同场景刷新与 worker／iframe 保持原语义；场景结束关闭所属视图、清空 Session 并删除私有输出目录。不会清理用户浏览器、系统 Runtime、开发数据库或工作区项目文件。WebKit 继续通过原 `NativeStdioChannel` 与 PSEC 执行，不将 Chromium 的 renderer 证明写成 WebKit 的安全字段。

## 同页面预览与人工检查

智能体启动 Chromium 场景时，客户端为当前会话自动打开对应[浏览器标签](../studio-client/browser-tabs.md)。实时标签展示执行自动操作的原生页面，截图产物由单独的“验证预览”面板显示。同时执行的场景具有各自标签，后续步骤不抢回用户的选择。受限 `browser.state/display/inspect` IPC 继续只接收会话／执行身份、面板内 CSS 像素矩形及滚动偏移，宿主按工作台缩放换算为原生窗口坐标，不接收导航 URL、脚本、CDP 方法或宿主路径；状态可返回页面标题、实际 URL 与按执行归属的最后截图。地址栏只读，不能修改固定场景。隐藏请求按具体执行收束，已结束或非当前标签的清理不能隐藏另一个场景。普通浏览器仍使用独立 Session 和 IPC，不能授予验证权限或充当回执。切会话、隐藏标签、应用弹窗、悬停提示及退出继续收束所属原生表面，不产生另一个执行页面或重放动作。

后台页面保留原 Chromium 视口。Windows 上，每次更换文档时，宿主会短暂以完全透明、无法获得焦点及接收鼠标的状态激活合成器，观察到原页面的两个动画帧后收起原生窗口。点开预览会把这个页面定位到 Studio 面板。默认视口为 1280×720、设备比例为 1，场景可通过 `browser_resize` 修改。工作台缩放与滚动只影响原尺寸裁切。自动运行时由原生输入屏障拦截人工输入；用户申请接管后还要等到步骤持久确认。验收截图仍由原始页面在实际视口下生成。[后台绘制与原生预览回归](../../../CoreService/tests/integrations/test_recyclable_browser_host.py)

用户显式“手动检查”先等待当前步骤结果持久确认，再停止后续自动动作并释放输入。结束手动检查后，该场景返回明确的未通过原因，保留既有步骤；后续需要新的自动验证场景，不从受人工干预的页面继续接受旧证明。源文件不因人工检查被修改。人工状态、前缀断言或查看截图本身不作为最终质量通过。

## 场景合同和证据

单场景接受最多 128 个有序动作，长航线可直接使用 SDK 原生按键逐步通关，避免为了旧的 32 步上限另造测试交互或合成键盘事件。整批仍先校验再执行，首个错误停止；单工具超时、最大 600 秒场景超时、输出边界、只读输入及对应引擎的获准安全配置不变。每次场景仍从空存储开始，需要连续状态的动作应放在同一场景。结果的 `context_lifecycle` 明确区分入口加载前的空环境、同场景刷新保留存储，以及不同调用之间不继承页面和存储；这只是对现有隔离语义的说明，不引入共享浏览器状态。

连续的同步按键可以使用 `{"tool":"browser_press_keys","arguments":{"keys":["ArrowRight","ArrowDown","z"]}}`，复用单键动作的原生 Playwright 输入实现，依次按下并释放每个键，减少重复动作外壳。每个键仍计入整场景 128 个展开动作的保护范围；序列本身不增加断言数。失败会给出已完成的按键数量，停止后续步骤，不把前缀当成整体通过。异步动画、导航或加载需要在批次之间使用原有观察与等待条件，不承诺快速连续按键能替代状态同步。动作 Schema、沙箱、固定输入、场景复用和进程恢复规则相同。

入口与输入均以工作区根为基准：`entry_path="game/index.html"` 对应 `input_paths=["game"]` 或该页面及资源的精确路径，不能把子目录内入口 `index.html` 与根相对输入混用。未覆盖入口时，错误定位到 `input_paths`，给出配套示例；不自动改写路径或扩大文件范围。场景成功只证明记录中的检查，正式验收与最终交付仍由运行时质量门禁决定。

`browser_press_key.key` 表示一个按键或组合键（例如 `ArrowRight`、`Control+Z`），不是整串航线。离散步进使用重复点按或 `browser_press_keys`，不能传入 `RRDD` 之类的自定义字符串。需要让连续游戏循环观察按住状态时，使用 `{"tool":"browser_press_key","arguments":{"key":"ArrowRight","hold_ms":350}}`，经 SDK 原生 `keyboard.press(..., {delay})` 在按下与松开之间保留指定时长，随后释放。`hold_ms` 为可选整数，范围 0～5000 毫秒，省略或 0 保持原点按语义；不是等待页面就绪，也不是通过断言。它不模拟系统自动重复按键，依赖重复 `keydown` 的页面仍应明确发送点按。场景总时限、动作数量、原生输入和所属清理边界不变，不新增长驻的按住会话或执行工具。

同场景内的 `browser_reload` 接受空参数对象，刷新当前页面并保留该场景的浏览器存储，不要求模型重写入口 URL。需要在真实入口初始化前设置测试条件时，先用 `browser_add_init_script` 的 `script` 字符串注册页面 JavaScript，再刷新并执行实际断言。例如 `{"tool":"browser_add_init_script","arguments":{"script":"localStorage.setItem('draft','saved');"}}` 后跟 `{"tool":"browser_reload","arguments":{}}`，可以直接测试入口恢复，无需为设置存储另造 HTML 页面。脚本不会在注册时执行，且同一场景后续页面加载会继续应用；需要不同条件的独立场景应分开运行。

这两个动作沿用公开 SDK、当前固定快照路由和原生步骤确认。初始化脚本只有页面世界权限，不接受 `path`、Node 对象或宿主文件；刷新不能传入任意 URL。整批参数在导航前拒绝非法字段。设置与刷新均不增加断言数，不能以成功设置测试环境替代产品行为验证。SDK 脚本和 Schema 原本已计入环境指纹，能力更新会正常使不匹配的旧浏览器证据失效，完成操作的恢复仍返回原回执，不重复执行。

### 原生单指点按和恢复验证

`browser_tap` 只接受一个 `target`，使用当前配对 Chromium 页主文档中的唯一 CSS 选择器。控件须可见、启用并能实际命中。完全透明、被遮挡、禁用或不唯一的控件不能作为触摸目标。一次点按只发送一组按下和抬起，失败后停止场景，不补发鼠标点击。WebKit 在执行前拒绝此动作。缩窄页面仍然只改变布局。

[配对宿主](../../../CoreService/src/builtin/browser_sdk/electron-touch.cjs)通过当前页面的 [Chromium 触摸仿真](https://chromedevtools.github.io/devtools-protocol/tot/Emulation/#method-setTouchEmulationEnabled)和[触点输入](https://chromedevtools.github.io/devtools-protocol/tot/Input/#method-dispatchTouchEvent)发出点按。隔离世界核对目标、单一触点、受信事件、主触摸指针和视口。确认顺序为 `pointerdown → touchstart → pointerup → touchend`。场景页和 Studio 渲染进程均拿不到调试句柄。这里验证的是 Chromium 的触摸事件链，不覆盖实体设备、滑动、长按或多指手势。

下例假设游戏会保存当前状态。先设置窄屏，再点按、核对结果并在同一页刷新。`calls` 下标从 0 开始，自动打开入口的步骤不计入。点按为第 1 步，引用触摸结果用第 2 步，引用刷新恢复用第 2 和第 4 步。正式检查还要根据实际产品核对保存的业务数据。

```json
{
  "entry_path": "game/index.html",
  "input_paths": ["game"],
  "engine": "chromium",
  "calls": [
    {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
    {"tool": "browser_tap", "arguments": {"target": "button#start"}},
    {"tool": "browser_verify_text_visible", "arguments": {"text": "Playing"}, "requirement": "The game starts"},
    {"tool": "browser_reload", "arguments": {}},
    {"tool": "browser_verify_text_visible", "arguments": {"text": "Playing"}, "requirement": "The game resumes"},
    {"tool": "browser_check_viewport", "arguments": {"width": 390, "height": 844, "no_horizontal_overflow": true}},
    {"tool": "browser_take_screenshot", "arguments": {"type": "png", "filename": "narrow.png"}}
  ]
}
```

### 参数与证据索引

动作名称继续使用 `browser_*`，属于 ZeekAgent 场景合同，不代表 MCP 调用。精确参数在 `builtin/browser_sdk/schemas.json` 中维护；整批在启动浏览器之前校验。使用观察到的唯一 CSS 或 role selector，不接受其他工具产生的临时 ref。参数错误给出具体 `calls[n].arguments` 字段与涉及的 schema；启动前未能执行步骤时仍保留相应定义。纠错阶段已有 `search_tools` 时，可用 `query: "run_browser.browser_press_key", include_schema: true` 查询单个动作的参数，复用当前父工具准入过滤，不启动页面、快照或进程。不要仅为查询参数，对尚不存在的入口运行空场景。

参数校验后，runner 还在已隔离的空白页面中编译整批求值表达式与初始化脚本，检查语法而不调用其内容。发现语法错误就记录带原调用位置的失败，尚不导航入口或执行任何业务动作，避免错误隐藏在场景后半段而导致前面的交互被重跑。语法通过不代表表达式成立，后续仍按真实状态执行原动作和断言，运行时异常也不会自动重试。

`browser_select_option` 支持按当前页面的精确标签选择，例如 `{"target":"#dependent-select","labels":["Build"]}`。SDK 在执行时查找该选项，使用观察到的标签、内部值和索引交给原生选择动作。同名、缺失、禁用或带 `hidden` 标记的选项返回错误。成功回执返回 `selected_values`。失败回执保留原错误，并附有限的真实标签、值和禁用状态。旧 `values` 参数继续交给原有 SDK 匹配，仍支持空字符串选项。标签和 `values` 两种参数须选其一。[动态选项回归](../../../CoreService/tests/integrations/test_browser_control_observations.py)

浏览器即时回执和复核复用回执在完整执行成功且有断言时提供 `assertion_viewports`。它将提交动作的零基下标按此前最近一次成功设置的宽度分组。`390px`、`1280px` 是明确指定的 CSS 宽度，`no_browser_resize` 仅说明未显式调整，不能证明桌面或窄屏。不同宽度的步骤不能互借。`touch_steps` 标识已确认的点按，`touch_assertions` 标识其后可引用的原生结果断言，`reload_pairs` 在显式视口内列出刷新前后工具、参数相同的断言对。压缩后的复核目录也保留视口与两类结果下标。该索引用于定位，既不修改 `assertion_references` 中的引用，也不能替代正式验收对快照、归属、动作次序和业务结果的核对。

`browser_resize` 返回 CSS 像素下的视口、文档可用区和滚动范围。页面呈现到待验状态后，`browser_check_viewport` 按 `width` 和 `height` 核对视口尺寸。启用 `no_horizontal_overflow` 时，比较文档滚动宽度与文档可用宽度，纵向滚动条会占用可用宽度。几何检查失败会停止场景。计算表达式失败时也附上当时的几何数据，并保留原断言与错误。尺寸与溢出是布局条件，页面操作仍须引用实际业务断言。[真实 Chromium 几何回归](../../../CoreService/tests/integrations/test_browser_control_observations.py)

显式使用空 `calls` 时仍检查实际存在的入口，返回初始观察及全部已实现动作的 schema，包含原生鼠标移动、按下／抬起、坐标拖动、表单及选择动作；这是真实页面检查，不是无输入的能力发现。已执行场景不重复返回通过预校验的 schema，包括普通断言失败；动作、失败原因、页面证据和隔离证明照常保留。能力发现不是每次请求自动注入的额外模型调用。

`browser_evaluate.arguments.function` 接受零参数函数或页面表达式，例如 `() => document.title`、`async () => { return document.title; }`、`(() => document.title)()`。允许末尾分号。固定包装函数通过 SDK 在页面里解析一次：函数调用一次，已执行表达式直接返回其结果；不再给结果盲目拼接 `()`。不会在 Node 中执行用户源码，也不会捕获错误后换一种包装重新执行。语法错误、运行错误、单次超时继续产生失败回执，不能因函数返回而伪造 `browser_verify_*` 断言。

计算样式、页面几何或复杂状态条件使用 `browser_verify_expression`，参数同为 `function`，例如 `() => document.documentElement.scrollWidth <= document.documentElement.clientWidth`。页面内只执行一次；未提供 `expected` 时，异步结果必须严格为布尔 `true`，`false`、数字 `1` 等非布尔值、异常和超时均失败，并停止后续动作。非布尔结果保留真实观察值，并提示在 `arguments.expected` 中提供明确预期或比较所观察的状态；不得把对象强转为 true，也不得用常量 true 代替检查。只有实际成功的该动作计入断言数。把 `expected` 放入普通 `browser_evaluate` 的参数时，预检明确指出该字段的位置和断言动作名称，不回显待检值、不自动改写或执行。普通 `browser_evaluate` 即使包含自定义 `throw` 仍是观察动作，不静态猜测源码中是否包含断言，也不把旧观察回执追认为正式断言。该动作没有新增 Node 执行、宿主访问或文件权限。

需要观察具体数量、文本或复合状态时，可提供显式 JSON `expected`，例如 `{"function":"() => document.title","expected":"Task Board"}`。结果与预期进行严格深比较，失败保留 actual／expected 差异、步骤序号和要求标签，避免只有 `false` 而不得不重跑整个场景获取实际值。预期来自需求和确认的测试前置条件，不能复制失败观察来放宽结果；原有无 `expected` 调用语义不变。真实交互结论应使用原生指针／键盘动作，脚本派发的合成事件不能证明焦点或指针捕获行为。

每个 `calls` 元素固定为 `{"tool":"browser_click","arguments":{"target":"button#start"},"requirement":"Start the game"}`。参数不能平铺，`name`／`action` 不是别名；错误反馈包含完整有效结构，且在任何动作执行前拒绝。原生动作 Schema 仍校验整批调用，未知动作和额外字段不会自动修正为另一种操作。

文本可见性按全部匹配项判断：`browser_verify_text_visible` 与 `browser_wait_for.text` 等待至少一个可见匹配；`browser_wait_for.textGone` 只有在不存在可见匹配时才通过。隐藏的菜单、模板或离屏页面内的同名文本不能造成误失败，也不能掩盖仍然可见的文本。`browser_verify_list_visible` 对每个条目应用同一规则，但查询仍限定在 `target` 内。实现先使用公开的 [Locator.filter({visible:true})](https://playwright.dev/docs/api/class-locator#locator-filter)，再执行 SDK 原生等待，不绕过超时或用观察值伪造断言。共享可见性实现的隐藏同名、全隐藏、仍可见与容器外匹配由 WebKit 原生回归覆盖，Chromium 另有真实宿主链路验证。

`browser_verify_list_visible` 可指定 `item_role` 来核对容器中一种 ARIA 角色的完整可见列表。此时 `items` 是按页面顺序排列的完整可访问名称，数量、顺序和逐项名称都必须一致。依赖列表可用每行带前置与后续任务名称的操作按钮验证配对，避免受分隔箭头或空格影响。失败回执指出可见数量或首个名称不符的位置，页面树仍随回执保存。普通文本模式继续逐项核对容器内至少一个可见匹配。[Chromium 回归](../../../CoreService/tests/integrations/test_browser_control_observations.py)

场景最多 128 个动作，单次场景最长 600 秒，并保留输出字节边界。动作顺序执行，首错停止。只有 `browser_verify_*` 的真实成功断言才计入执行验证；打开页面、求值和截图不能独自通过必需的执行质量门禁。

页面树由真实 SDK 可访问性快照生成，截图由真实浏览器生成。完整文本、图片及长求值结果作为有操作归属的产物保留，模型预览沿用已有精确页面树差分。图片能力模型继续收到原生图片块；纯文本模型不能声称看过图片。

后续可以通过 `read_artifact(artifact_id=截图编号)` 直接查看原始截图，无需重跑场景。图片回读继续核对会话、任务归属和输入授权，并校验当前模型的图片格式能力；不能从兄弟任务的报告文字获得访问权。图片不接受字符分页。已结束阶段的旧图只有在摘要与 MIME 精确匹配且当前有回读能力时才投影为引用，当前浏览器结果仍原生展示。

活跃验收中，继续调用其他工具不等于已经完成图片判断。只有带该图准确产物 ID 的可见结论，或本轮原生答复结束，才将该图转为可恢复引用；未评价的其他图保持原始像素。这样后续无关步骤可以保留结论和引用，同时避免在只有工具调用、尚未记录视觉发现时提前丢图。无法确认摘要、格式或回读条件时仍保留原图，不以节约 Token 为由降低视觉验收。

向独立验收提供可复用进程回执时，每份浏览器报告直接保留最近一份**完整**页面树，仍位于原步骤，避免为查看末态而先读取一个很小的产物。其他页面树通过原产物引用访问；若报告没有完整页面树，则不将部分观察冒充完整末态。所有动作、逐步结果、错误、断言数及产物引用均保留。历史工具消息压缩仍移出全部旧页面树，不因这个验收视图恢复整段历史。保留页面状态不授予旧 selector/ref 新的操作权限，也不使不匹配的输入、环境或归属回执通过质量门禁。

同名截图在 scratch 内带独立步骤前缀，产物仍使用调用者提供的显示名；后一步不能覆盖前一步像素。控制台与网络观察保留完整 JSONL 产物，预览明确标注总数及完整性；超过原有 16 MiB 文件边界会明确失败，不截断后冒充完整证据。

## 回执、取消和恢复

执行复用 `ValidationTools`、`ProcessService`、现有操作 ID 和只读快照回执。新记录注明 `validation_backend=playwright_sdk`、引擎及场景，环境指纹包含共享资产摘要、实际 Electron／Chromium／SDK 版本与桌面宿主构建摘要，或显式 WebKit 的原生运行时身份。引擎和环境变化使旧证据不再匹配，旧结果不会冒充新引擎证明。

会话正式验收收集既有浏览器回执时，调用 `BrowserValidation.environment` 重新计算同一身份，不再以普通命令环境直接比较包含 Chromium 宿主身份的摘要。宿主不可用、身份变化或场景元数据无效时不提供候选；工作区归属、输入字节、捕获配置、进程结果和实际断言仍分别校验。候选只是可供独立验收审阅的执行证据，不会自动产生通过报告，也不触发重新执行。WebKit 继续使用原有运行时身份规则。

Chromium 每步先记录意图并等待许可，完整结果和产物持久确认后才允许后续动作。确认响应丢失时最多重发 3 次相同序号、相同内容的报告；不重发领取或页面动作。取消、超时、宿主断连或崩溃后的未知效果保留账本并阻止自动重放。WebKit 继续沿用受控 stdio 的逐步确认与完整 Job 清理。两条路径共享动作、快照、严格断言和错误焦点观察实现，控制台及网络 JSONL 保留完整受管产物。

每项桌面验证有两个报告队列槽位。收到下一条报告时，服务先保留序号与内容摘要，待队列有空位再同时入队并推进序号。等待期间 HTTP 请求结束，相同报告可在重连后补交一次。已提交报告的重发可以直接取得原确认，即使后续报告正在排队。宿主断开后立即释放其配对名额，唤醒队列两端。正在持久写入的检查点仍按原执行归属结算，新宿主可以同时领取其他工作区的验证。[回执与恢复回归](../../../CoreService/tests/integrations/test_desktop_browser_host.py) · [真实 Electron 重连](../../../CoreService/tests/integrations/test_electron_browser_preparation.py)

浏览器领取采用独立的短连接和一次性尝试标识。没有收到有效领取回应时，同一配对宿主可在 5 秒领取期限内或超时后通过私有控制通道确认本次准备失败。服务只对尚无任何报告、未被其他尝试领取且宿主代次匹配的执行接收这种确认。确认后拒绝迟到的领取和资源请求，按首次准备失败结算，不能产生通过证据。页面已就绪、无法确认、已有报告或其他尝试的状态仍受原恢复边界约束。页面动作和领取都不自动重送。

联合验收挂载工作区服务时，同时核对工作区权限、当前浏览器执行和停止状态。服务在启动前、启动完成时、实际发送页面请求前及采纳结果前检查执行归属。等待授权时停止任务或断开宿主，排队请求会结束。已经投递到工作区的请求按原执行核对，迟到的响应不能成为正式验收证据。[挂载生命周期回归](../../../CoreService/tests/integrations/test_browser_mount_lifecycle.py)

桌面浏览器先配对，再打开专属事件流。服务确认有读者后才允许工作区提交新验证。流意外断开时，原桌面使用配对密钥和上一次的注册凭据申请续接。续接响应丢失可以取回同一份新凭据，新的事件流打开后旧凭据立即失效。另一宿主已接替时拒绝旧宿主续接。取消重连或关闭客户端会中断待处理的握手，原验证保留检查点待核对。

已提交的完整操作恢复时直接还原持久回执和图片，不再启动浏览器。原生工具消息使用通用产物还原路径，旧 `mcp-result.json`／`native_mcp_result` 继续可读；新浏览器使用 `tool-result.json`／`native_tool_result`。通用 MCP 仍使用自己的协议和旧标记。

进程执行结束不等于场景验证通过。只有退出码为零且正常结束的浏览器调用才标为工具成功；场景失败、超时或取消返回工具错误，简短预览保留 `browser_error` 及原进程回执。失败的已提交操作仍可还原错误结果和完整证据，不能因显示为失败而重新启动浏览器。只打开页面的成功观察继续与质量门禁所需的有效断言分开判断。

服务被强制中断且没有最终确认时，仍由原有恢复机制标记结果未知并阻断自动重放；不尝试从某个 DOM 步骤重建页面，也不把“已经输出进度”当作完整操作提交。未完成的旧后端操作不会静默切换为 SDK 重新执行。阶段内断电恢复与部分页面状态续接不在本轮新增范围内。

## 构建和维护位置

| 位置 | 职责 |
| --- | --- |
| `CoreService/src/domain/browser_tools.py` | 新场景参数；`RecordedBrowserScenario` 仅用于读取含旧引擎的历史回执 |
| `CoreService/src/modules/agent/internal/runtime/browser_tools.py` | 权限、快照、执行器选择、持久工具回执与质量关联 |
| `CoreService/src/modules/capabilities/browser/internal/integrations/desktop_host.py` | 私有宿主身份、唯一领取、资源范围、有序／幂等确认 |
| 同目录 `desktop_executor.py` | 复用 Process 账本，步骤许可、证据导入及异常协调 |
| 同目录 `browser_sdk_runtime.py`、`browser_sdk_capability.py` | 固定版本、环境指纹与真实点击／断言预检缓存 |
| 同目录 `browser_sdk_process.py` | 保留的显式 WebKit 原生隔离执行器 |
| `CoreService/src/builtin/browser_sdk/scenario-runner.cjs`、`actions.cjs`、`observations.cjs`、`preview.cjs` | 两宿主共用的动作、观察、快照与资源响应 |
| 同目录 `electron-touch.cjs` | 限于所属主页面的单触点输入、事件见证与资源释放 |
| 同目录 `electron.cjs`／`launch.cjs` | 所属 Electron 页面的公开 CDP transport／薄 WebKit CLI |
| `CoreService/src/domain/browser_touch.py` 与 `CoreService/src/modules/agent/internal/runtime/browser_touch_evidence.py` | 逐步确认并从归属进程的完整原始输出复核 |
| `StudioClient/desktop/browser/` | Native View、Session、输入独占、前后台与接管生命周期、网络拒绝 |
| `StudioClient/src/features/browser/` | 检查器状态、布局、滚动与受管截图；不执行浏览器引擎 |
| `StudioClient/scripts/prepare-browser-sdk.mjs` | 构建时准备锁定 SDK、Node、WebKit 与许可 |

不再构建或分发 `webview2.cjs`、COM `host.cpp/host.exe`、专属安全审计或 WebView2 SDK 编译脚本。保留旧 `webview2` 值的最小只读解码；新请求仅接受 Chromium／WebKit，旧未完成操作不能换新引擎继续点击。

实现、失败调查、自动化证据及尚未完成的实窗验收见[本轮记录](../../archive/verification/core-service/electron-chromium-2026-11-02.md)。历史 WebView2／MCP 记录只说明当时结果，不能作为新宿主的安全或速度证明。单次工具与本地微基准不代表整轮 Coding 的模型耗时已经改善。

## 官方参考

- Electron 的 [WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)、[Debugger](https://www.electronjs.org/docs/latest/api/debugger)、[独立 Session](https://www.electronjs.org/docs/latest/api/session) 与 [protocol](https://www.electronjs.org/docs/latest/api/protocol)。
- [Electron 安全建议](https://www.electronjs.org/docs/latest/tutorial/security)与[renderer sandbox](https://www.electronjs.org/docs/latest/tutorial/sandbox)。
- [Playwright connectOverCDP](https://playwright.dev/docs/api/class-browsertype#browser-type-connect-over-cdp)与[页面求值](https://playwright.dev/docs/evaluating)；公开 transport 的准确签名由锁定 1.66.0 发行包与真实连接核验。
