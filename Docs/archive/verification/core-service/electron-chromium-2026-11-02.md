---
status: historical
reviewed: 2026-11-02
---

# Electron Chromium 实施与验证记录

本文记录本次迁移的阶段证据；功能仍在实施，不能作为已经完成全量验收的声明。默认开发数据库 current-10 不变，没有清理会话、凭据或工作区。

## P0／P1：原生链路与执行边界

用户在审阅《Electron Chromium 浏览器方案》后授权按方案实施。采用方案明确列出的原生内嵌安全模型：可信 Electron 主进程持有 SDK 和页面级 CDP，网页使用独立 Session、Chromium renderer sandbox，不能访问 Node 或 Studio preload。此模型不等同于旧的整棵进程树 AppContainer；新回执使用 `electron_sandboxed_snapshot_v1`，明确写入 `outer_appcontainer: false`，不复用旧宿主的安全字段。

新增宿主通道通过内建服务的私有 stdin 配对，密钥不进入命令行、renderer 或模型工具。专用 API 不进入 OpenAPI 操作目录；网页 Origin、错误密钥、旧 epoch 和二次领取均拒绝。场景与所有者由服务分配，网页不能提供任意主机路径或 CDP 端点。

复用 Process 输出账本，在下一步许可前持久记录步骤意图与完整结果。相同序号、相同内容的确认重发返回原结果；身份相同而数据不同则拒绝。断连或超时后的未知效果进入现有核对流程，不能重发点击。没有新增表或数据库版本。

阶段检查：浏览器参数、修订及宿主定向集合最初 50 项通过。补充断连与不安全 renderer 负例后，宿主文件共 9 项通过（首次因本机 pytest 临时目录 ACL 无法建立夹具，换用仓库拥有的独立临时目录；其中一项新断言错误地读取了 `done` 行，修正为按 `kind` 检查后复验通过）。Ruff、3 个新增模块 Mypy 与客户端类型检查通过。

## 原生宿主集成发现

真实 Electron 45／Chromium 156／Playwright 1.64.1 链路验证了可信按键、持续按键、刷新存档、后台动画、390×844 视口、截图和跨场景空存储。正式宿主集成测试通过，不只依赖伪造 CDP 返回值。

最初的长等待来自测试夹具传入超出窗口内容区的预览尺寸，Electron 未处理异常弹出原生对话框并阻塞。先用 Computer Use 读取错误窗口确认，再修正夹具；没有修改产品边界来接受越界尺寸。另一个真实缺陷是首次后台页面没有可渲染的尺寸与可见表面，导致正常点击稳定性检查超时；后台页面现在保留在 Studio 原生视图下方，显示预览时移动同一视图到前方，不重建页面或跳过 actionability。

资源处理同时由 SDK route 和 Session HTTPS handler 复用同一固定快照响应函数，协议层没有 DNS 回退。外部网络另有 webRequest、WebSocket 拒绝和私有只拒绝代理；WebRTC 使用代理限制策略，不依赖 JavaScript 覆盖全局对象。完整网络负例、实窗层级及真实任务验收仍需完成后补充。

第一阶段提交仍保留 WebView2 默认值，未删除可用旧后端。只有新后端完整安全与恢复检查通过后，才切换默认并删除无消费者的旧实现。
