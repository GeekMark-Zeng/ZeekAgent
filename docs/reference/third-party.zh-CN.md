---
status: current
reviewed: 2026-12-19
---

# 第三方依赖与分发

[English](third-party.md) · [使用手册](../README.zh-CN.md)

| 组件 | 依据 |
| --- | --- |
| 桌面端、Electron 与打包 | [package.json](../../package.json) · [npm 锁文件](../../package-lock.json) |
| Python 服务 | [pyproject.toml](../../pyproject.toml) · [uv.lock](../../uv.lock) · [运行时约束](../../requirements.lock.txt) |
| 随包环境 | [装配脚本](../../tooling/packaging/prepare-sidecar.mjs) · [第三方文件](../../resources/vendor/) |

分批升级相关依赖。查看锁文件差异，重建受影响产物，检查服务启动、浏览器隔离、模型适配和数据兼容。分发时保留第三方声明与许可证，发布前按实际包内容复核。

在根目录用 npm 和 uv 分别管理前端与服务端依赖，各用一份锁文件。实验项目独立管理依赖。
