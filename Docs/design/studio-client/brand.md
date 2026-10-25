---
status: current
reviewed: 2026-10-25
---

# ZeekAgent 品牌标志

S33，2026-09-18。当前标志来自用户提供的 `zeekagent-svg_zeekagent-mark.svg`，替代 S29 的六角 Z。

![ZeekAgent 标志](../../../StudioClient/build-resources/icon.png)

## 图形与显示

保留源 SVG 的 `0 0 48 48` viewBox、两条路径、5.2 描边宽度、圆端点和圆连接，以及从 #1779E1 到 #00BAD1 的线性渐变和 #00BAD1 中央标记。深浅主题都使用原始品牌色，不改成主题单色。源图的透明留白也保留。

左上角导航的 SVG 显示框为 42px，助手头像为 30px，欢迎页为 88px，以抵消源 SVG 留白对视觉尺寸的影响；图形没有裁剪、变形或重绘。浏览器 favicon、Windows 应用／进程图标和安装包同步使用此图形。

欢迎页标志围绕自身中心做 4.8 秒轻微呼吸，缩放范围为 1–1.04，附带低强度青色光晕，不改变布局尺寸或横向位置。仅在系统没有要求减少动态效果时播放；其他导航和头像不增加动效。中文欢迎标题和说明按字号补偿末尾全角标点的留白，使可见文字与标志在视觉上对齐；英文不增加该补偿。此调整只改变欢迎页展示，不重建图标资产。

## 维护

- `src/brand/mark.json` 保存从用户 SVG 提取的路径、渐变和描边数据。
- `BrandMark.tsx` 生成独立的渐变 ID，同页多个标志不会引用彼此的定义；支持现有 Glyph 尺寸及 SVG 属性，颜色固定采用提供的品牌色。
- `scripts/generate-icon.mjs` 从同一数据生成 `build-resources/source.svg` 和 `public/brand.svg`。
- `npm run icons` 更新 Windows ICO 与 PNG 图标文件；原始用户文件不修改，生成 SVG 的描述性标题使用英文。
- `electron-builder.yml` 使用 `build-resources/icon.ico`。迁移沿用原图标二进制；品牌变更后重新打包并验证 exe 的全部尺寸图像。
- 修改图形后执行 `npm run icons`、`npm run desktop:build` 和 `npm run test:windows-icon`；最后一个命令检查已构建 Windows EXE 是否包含 ICO 每个尺寸的图像数据，需要先完成 Windows release 构建。

会话入口仍使用双对话气泡，与品牌标志独立。此次检查覆盖双主题、16／21／32／42／96px、头像和欢迎页，以及 Windows ICO 与 EXE 产物；其他平台图标同步生成，但未进行对应系统安装验收。
