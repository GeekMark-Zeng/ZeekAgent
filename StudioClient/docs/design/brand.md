# ZeekAgent 标志与会话入口

S29，2026-09-17。

![ZeekAgent 标志](../../src-tauri/icons/128x128.png)

## 标志

蓝色圆角六角形表示核心，内部以留白构成字母 Z，对应 ZeekAgent。图形保持单色、几何化，不使用闪电或通用 AI 星形图案；留白直接透出背景，因此深浅主题都可使用同一轮廓。

SVG 使用 32×32 坐标。导航中的显示尺寸为 28px，助手头像为 21px，空会话入口为 42px。实际浏览器检查了 16／21／28／42／96px 的显示，32px 与 128px 原生 PNG 也已查看。深色沿用 #57b7f7，浅色随主题使用 #1678bd；桌面应用资产使用固定品牌蓝。

## 会话入口

主导航 Sessions 改为双圆形对话气泡 ChatsCircle，表示会话列表。单个对话面板继续使用带文字的单气泡 ChatCircleText。复制操作保留 Copy 图标，窗口按钮保持原有功能；会话入口不再使用重叠矩形。

按钮的文字标签、悬停提示和导航动作不变。导航 Logo 的水平／垂直中心偏移均为 0px。

## 维护

- `src/brand/mark.json` 是品牌图形的唯一几何来源。
- `src/brand/BrandMark.tsx` 渲染同一轮廓，支持现有 Glyph 的尺寸、颜色和 SVG 属性；标志不随图标字重或镜像选项改变。
- `scripts/generate-icon.mjs` 从同一份数据生成 `src-tauri/icons/source.svg` 和 `public/brand.svg`。
- `npm run icons` 生成 SVG 后调用 Tauri CLI，更新现有 ICO／ICNS／PNG 图标集。浏览器 favicon 和桌面安装包使用新图形。
- 修改图形后执行 `npm run icons`，检查小尺寸显示，再执行 `npm run desktop:build`。

此轮验证覆盖 Windows 构建和浏览器双主题显示；其他平台的已有图标文件同步生成，未宣称进行 macOS／移动端原生安装验收。
