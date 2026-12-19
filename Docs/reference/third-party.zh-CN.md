---
status: current
reviewed: 2026-12-19
---

# 第三方依赖与分发

[English](third-party.md) · [使用手册](../README.zh-CN.md)

| 组件 | 依据 |
| --- | --- |
| 桌面端、Electron 与打包 | [package.json](../../StudioClient/package.json) · [npm 锁文件](../../StudioClient/package-lock.json) |
| Python 服务 | [pyproject.toml](../../CoreService/pyproject.toml) · [uv.lock](../../CoreService/uv.lock) · [运行时约束](../../CoreService/requirements.lock.txt) |
| 随包环境 | [装配脚本](../../StudioClient/scripts/prepare-sidecar.mjs) · [第三方文件](../../CoreService/src/vendor/) |

分批升级相关依赖。查看锁文件差异，重建受影响产物，检查服务启动、浏览器隔离、模型适配和数据兼容。分发时保留第三方声明与许可证，发布前按实际包内容复核。

根包负责转发命令。客户端依赖属于 StudioClient，服务依赖属于 CoreService，原型有自己的锁文件。
