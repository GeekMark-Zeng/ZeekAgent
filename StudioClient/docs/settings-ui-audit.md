# S67 设置页检查与修正

2026-09-23。按实际任务检查常规、工作区、服务商与模型、模型用途、记忆、权限、执行、保留策略、数据与恢复共九页，并检查服务商连接子页。沿用现有主题、字体、图标和前后端边界，未修改用户服务配置。

## 逐页结果

| 步骤 | 页面 | 原问题与修正 | 当前状态 | 本机截图 |
|---|---|---|---|---|
| 1 | 常规 | 保留字体/主题即时保存；隐藏无关的服务保存按钮，连接管理入口显示文字。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/01-general-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/01-general-after.png) |
| 2 | Workspace | 原始 JSON 占据主体、操作图标散落、原生选择框不统一。改为项目身份、默认行为、上下文与记忆概览；来源与完整配置折叠，加载/失败/空状态明确。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/02-workspace-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/02-workspace-after.png)／[等宽菜单](../../.dev/studio-client/screenshots/imported/s67-audit/02b-workspace-menu-after.png) |
| 3 | 服务商与模型 | 连接地址和 SDK 内部参数混杂，操作只显示图标，模型内部引用显眼。改为连接/认证分区，高级接入折叠、常用操作显示文字；六类表单选择器统一。 | 通过 | [原列表](../../.dev/studio-client/screenshots/imported/s67-audit/03-providers-before.png)／[新列表](../../.dev/studio-client/screenshots/imported/s67-audit/03-providers-after.png)／[原连接表单](../../.dev/studio-client/screenshots/imported/s67-audit/03b-provider-connection-before.png)／[新连接表单](../../.dev/studio-client/screenshots/imported/s67-audit/03b-provider-connection-after.png) |
| 4 | 模型用途 | 只有三个选择框，用途和默认值含义不清。按对话、意图、摘要分区，说明模型继承，失效引用仍保留并标识。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/04-model-assignments-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/04-model-assignments-after.png) |
| 5 | 记忆 | 提取、检索和数值调优混在一起。拆分用途区域，低频数量设置放入高级检索，管理/重建/任务记录入口显示文字。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/05-memory-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/05-memory-after.png) |
| 6 | 权限 | 旧服务默认值看起来像当前会话权限。优先解释会话入口与三种权限，将旧配置兼容参数折叠。工具列表明确区分无限制与空列表禁止全部。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/06-permissions-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/06-permissions-after.png) |
| 7 | 执行 | 长表单直接暴露字段名、重复“保持不变”，开关也是原生选择框。按执行、规划验证、上下文、搜索、快照组织，开关、单位和简短说明替代机械参数展示。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/07-execution-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/07-execution-after.png) |
| 8 | 保留策略 | 历史、备份、分支临时数据混排，时间单位不直观。分为历史备份与分支预览，分钟展示有效期，低频容量参数折叠。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/08-retention-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/08-retention-after.png) |
| 9 | 数据与恢复 | 字节整数和安装参数占满页面。优先显示导出大小/有效期，使用 MiB/分钟；分享和安装调优折叠，恢复说明与完整配置入口独立。 | 通过 | [原页面](../../.dev/studio-client/screenshots/imported/s67-audit/09-data-before.png)／[修正后](../../.dev/studio-client/screenshots/imported/s67-audit/09-data-after.png) |

上述截图由本轮 Computer Use 捕获并核对，保存在忽略目录 `.dev/studio-client/screenshots/imported/s67-audit/`（仓库根目录），用于本机检查，不随源码提交。页面展开区域通过原生截图直接核对；表中截图覆盖主要内容，不表示所有高级字段同时显示在一张图内。

## 一致性和可访问性

- 设置选择器统一使用共享 Portal 菜单，宽度跟随触发框；保留搜索、键盘选择、Escape 和焦点恢复。
- 操作按钮保留文本；高级区域具有展开状态；输入框有名称，布尔项使用开关语义。长路径/引用可换行，内容区域按宽度改为单列。
- 560×850 中文浅色隔离预览检查 Workspace、执行、服务商列表与连接表单。页面宽度均未超过560px；工作区触发框479px，连接协议触发框和弹层均441px，协议弹层位于x=56–497。修复设置标签栏滚动条覆盖和英文漏项。
- 窄屏预览使用显式虚构本地状态，与实际 CoreService 断开，临时源码及浏览器标签已清理、视口已恢复。热更新过程出现过夹具重复挂载提示，完整重新加载后的控制台没有错误或警告。未通过截图宣称完整读屏器或 WCAG 合规。

## 数据与验证

工作区、模型、记忆和设置组分别先补失败复现。最终前端完整套件执行一次：75个测试文件、481项用例通过；类型检查与806项静态中文文案检查通过。后续仅微调样式和补充动态文案，没有重复全量测试。

保存仍走已有 Rust Channel 与公开接口。工作区资源/配置分别使用自己的版本，服务配置保留 ETag；更新局部字段不会覆盖其他组。MiB/分钟/百分比转换回原契约单位，压缩比例开区间仍由公共校验约束；`allowed_tools=null` 和 `[]` 的含义分别保留。辅助模型未选时继承对话模型，默认对话模型为空不会自动选择一个服务商。

本轮没有修改 CoreService、公共接口、权限策略或默认限制，也没有提交真实凭据、重建索引、调用模型、安装 SDK 或恢复数据库。真实配置写入行为由组件/桥接请求测试验证；本机 UI 只进行查看、导航和展开操作。
