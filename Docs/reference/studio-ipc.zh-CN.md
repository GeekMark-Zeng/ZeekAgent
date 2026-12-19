---
status: current
reviewed: 2026-12-19
---

# 桌面桥接

[English](studio-ipc.md) · [使用手册](../README.zh-CN.md)

| 层次 | 职责 |
| --- | --- |
| [渲染进程](../../StudioClient/src/) | 根据状态展示界面，发起指定操作并收集用户选择 |
| [沙箱桥接](../../StudioClient/desktop/) | 在进程边界暴露有限的类型化动作 |
| [宿主](../../StudioClient/desktop/main/) | 监管服务，处理 HTTP、事件流、文件及窗口生命周期 |
| [契约](../../StudioClient/packages/client-sdk/generated/) | 规定操作标识、参数和结果结构 |

### 添加一个操作

1. 更新[机器契约](api/openapi/README.zh-CN.md)，重新生成绑定。
2. 由宿主校验操作、参数、载荷大小和发送方。渲染进程不直接访问服务网络和文件系统。
3. 进度沿现有事件流更新。导航后取消过时订阅，范围或连接变化后丢弃失效响应。
4. 覆盖取消、重连、权限拒绝和异常响应。保留沙箱、内容安全策略和隔离的浏览器配置。
