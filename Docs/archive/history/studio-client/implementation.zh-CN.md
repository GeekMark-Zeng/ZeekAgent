---
status: historical
reviewed: 2026-12-19
---

# 桌面端集成核对

[English](implementation.md) · [使用手册](../../../README.zh-CN.md)

| 变更 | 已核对的行为 |
| --- | --- |
| 独立契约 | 服务端兼容性检查和客户端生成共用根目录的接口定义 |
| 根目录入口 | 用独立空白配置打开 Electron，设置正常加载，关闭窗口后服务退出 |
| 参考页生成 | 中英文操作标识和字段名由同一份契约生成 |
| 文档与测试分离 | 封存回放数据和服务商基线跟随测试保存，移除过时文章不再改变测试输入 |

参见[构建指南](../../../guides/studio-development.zh-CN.md)和[样本结果](../../../verification/results.zh-CN.md)。
