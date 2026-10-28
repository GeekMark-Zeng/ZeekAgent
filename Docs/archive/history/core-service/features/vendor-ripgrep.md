---
status: historical
reviewed: 2026-10-13
---

# ripgrep 分发清单

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

核心 wheel 内置 [ripgrep 15.2.0 官方发行版](https://github.com/BurntSushi/ripgrep/releases/tag/15.2.0)。四个平台资产来自固定版本 GitHub Release；下载归档先与官方 Release API 提供的 SHA-256 比较，再仅提取可执行文件与许可材料。每个平台的 `manifest.json` 保存下载地址、归档摘要、二进制摘要与字节数，运行时校验二进制后使用。

| 服务平台目录 | 官方构建目标 |
|---|---|
| win32-x86_64 | x86_64-pc-windows-msvc |
| darwin-x86_64 | x86_64-apple-darwin |
| darwin-arm64 | aarch64-apple-darwin |
| linux-x86_64 | x86_64-unknown-linux-musl |

每份目录保留官方 `COPYING`、`LICENSE-MIT`、`UNLICENSE`，并附带二进制所用 PCRE2 10.45 的[官方许可证](https://github.com/PCRE2Project/pcre2/blob/pcre2-10.45/LICENCE.md)。二进制来源和许可证均随 wheel 与 sdist 分发。

PEP 517 构建后端仍委托 setuptools 构建，只为 wheel 中四个已知原生资产设置 Unix 可执行权限。它不更改文件内容或 RECORD，也不在安装/服务运行阶段联网。缺少任一目标资产时构建失败，避免发布不完整的通用 wheel。源码归档包含构建后端，Git 记录 Unix 可执行位；从 Windows 构建的 wheel 同样保留 macOS/Linux 安装所需权限。

普通 Python 依赖仍在安装阶段下载；Docker SDK 为可选 extra，容器镜像由显式准备命令下载。本次 wheel 约 8.1 MB，增加的是固定小型搜索程序，不打包 Python 环境或容器镜像。

验证：30 项构建后端与搜索定向测试通过，实际离线构建 wheel/sdist；安装 wheel 后完成 Windows 原生正则/忽略大小写搜索。已检查四个平台二进制摘要、字节数、许可文件和 wheel 权限。Linux/macOS 未在当前 Windows 主机实际执行，跨平台验收仍未关闭。
