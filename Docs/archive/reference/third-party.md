---
status: historical
reviewed: 2026-10-13
---

# 第三方来源与分发材料

> Archived dependency evidence only; see [current distribution notes](../../reference/third-party.md).

[返回索引](../legacy-documentation-home.md) · [候选版交付](../history/releases/core-service/README.md)

本页说明当前分发材料与来源，末尾保留 0.1.0rc1 的依赖元数据快照，不替代第三方原始许可证。核心 wheel 不捆绑 Python 解释器、SDK 虚拟环境、模型权重或容器镜像；Studio Sidecar 则另附固定 Python 运行时，不能把两种交付形式混为一谈。

## 随包内容

- 项目自身 Python 源码、接入目录和 70 份 SDK 哈希锁。
- ripgrep 15.2.0 的 Windows x64、macOS x64/arm64、Linux x64 二进制；每份包含来源 URL、归档/二进制 SHA-256、COPYING、MIT/Unlicense 及 PCRE2 许可材料。见[原生资产清单](../history/core-service/features/vendor-ripgrep.md)。
- Windows x64 的 Microsoft eXecution Container 1.0.0 执行器与 MIT 原始许可；固定来源、包完整性、执行器摘要和发布者记录见[manifest](../../../CoreService/src/vendor/mxc/win32-x86_64/manifest.json)及[许可文件](../../../CoreService/src/vendor/mxc/win32-x86_64/LICENSE.md)。来源记录不等于本轮重新进行签名或平台验收。
- SDK 桥接采用项目实现及公开 SDK 接口；SDK 包在显式安装时从其锁定来源下载。69 份 Windows SDK 锁已实际安装，Apple macOS 锁须在指定平台安装验收。

核心依赖版本/分发哈希以 uv.lock 为准；配套 requirements.lock.txt 固定安装版本。Provider 可选依赖的版本、来源哈希与构建工具在 src/data/sdk-runtime-locks/ 中逐项记录。源码构建只允许明确的锁 1.1 例外，见[构建边界](../history/core-service/features/source-builds.md)。

项目自身尚未指定再分发许可证；维护者在对外发布前应明确许可与版权声明。本页没有擅自为项目选择开源许可证。系统服务账号、供应商服务条款和镜像再分发不在 wheel 内。

## 0.1.0rc1 Windows 干净安装的历史依赖元数据

下表保留原验收环境的版本和许可证元数据。当前精确安装结果以锁文件和构建产物为准；表中的核心包版本、历史安装数量和未知许可项不表示当前发布已完成审核。

以下来自实际独立安装环境的发行包 METADATA，共 123 项（含核心包）；它记录供应方声明，未声明项需由维护者核对上游许可文件。可选 Docker extra 不在该基础环境中，其他操作系统的条件依赖也不以本表代替实际锁解析。长许可证正文仅列前 150 字符，其完整文件留在发行包中。

| 发行包 | 版本 | 许可证元数据 |
|---|---|---|
| aiofile | 3.12.3 | Apache-2.0 |
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.3 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache 2.0 |
| aiosqlite | 0.22.1 | MIT License |
| alembic | 1.19.2 | MIT |
| annotated-doc | 0.0.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| anthropic | 1.4.0 | MIT |
| anyio | 4.15.1 | MIT |
| attrs | 26.1.0 | MIT |
| Authlib | 1.8.0 | BSD-3-Clause |
| beartype | 0.22.9 | MIT License Copyright (c) 2014-2025 Beartype authors. Permission is hereby granted, free of charge, to any person obtaining a copy of this software... |
| cachetools | 7.1.8 | MIT |
| caio | 0.12.2 | Apache-2.0 |
| certifi | 2026.7.22 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.1 | MIT |
| click | 8.5.0 | BSD-3-Clause |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause |
| cyclopts | 4.24.0 | Apache-2.0 |
| distro | 1.9.0 | Apache License, Version 2.0 |
| dnspython | 2.8.0 | ISC |
| docstring_parser | 0.18.0 | MIT |
| email-validator | 2.3.0 | Unlicense |
| exceptiongroup | 1.3.1 | MIT License |
| fastapi | 0.141.1 | MIT |
| fastmcp | 4.0.3 | Apache-2.0 |
| fastmcp-slim | 4.0.3 | Apache-2.0 |
| filelock | 3.32.5 | MIT |
| frozenlist | 1.8.0 | Apache-2.0 |
| greenlet | 3.5.5 | MIT AND PSF-2.0 |
| griffelib | 2.3.0 | ISC |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.12.0 | BSD-3-Clause |
| httpx | 0.28.1 | BSD-3-Clause |
| httpx2 | 2.12.0 | BSD-3-Clause |
| idna | 3.19 | BSD-3-Clause |
| jaraco.classes | 3.4.0 | MIT License |
| jaraco.context | 6.1.2 | MIT |
| jaraco.functools | 4.6.0 | MIT |
| jiter | 0.16.0 | MIT |
| joserfc | 1.7.5 | BSD-3-Clause |
| jsonpatch | 1.33 | Modified BSD License |
| jsonpointer | 3.1.1 | Modified BSD License |
| jsonref | 1.1.0 | MIT |
| jsonschema | 4.26.0 | MIT |
| jsonschema-path | 0.5.0 | Apache-2.0 |
| jsonschema-specifications | 2025.9.1 | MIT |
| keyring | 25.7.0 | MIT |
| langchain | 1.4.0 | MIT |
| langchain-anthropic | 1.7.1 | MIT |
| langchain-core | 1.6.2 | MIT |
| langchain-openai | 1.6.0 | MIT |
| langchain-protocol | 0.0.19 | MIT |
| langchain-tavily | 0.2.18 | MIT |
| langgraph | 1.2.11 | MIT |
| langgraph-checkpoint | 4.2.0 | MIT |
| langgraph-checkpoint-sqlite | 3.1.1 | MIT |
| langgraph-prebuilt | 1.1.0 | MIT |
| langgraph-sdk | 0.4.4 | MIT |
| langsmith | 0.12.2 | MIT |
| Mako | 1.4.1 | MIT |
| markdown-it-py | 4.2.0 | MIT License |
| MarkupSafe | 3.0.3 | BSD-3-Clause |
| mcp | 2.1.1 | MIT |
| mcp-types | 2.1.1 | MIT |
| mdurl | 0.1.2 | MIT License |
| more-itertools | 11.1.0 | MIT |
| multidict | 6.7.1 | Apache License 2.0 |
| openai | 3.8.0 | Apache-2.0 |
| openapi-pydantic | 0.5.1 | MIT |
| opentelemetry-api | 1.44.0 | Apache-2.0 |
| orjson | 3.12.0 | MPL-2.0 AND (Apache-2.0 OR MIT) |
| ormsgpack | 1.12.2 | Apache-2.0 OR MIT |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pathable | 0.6.0 | Apache-2.0 |
| pathspec | 1.1.1 | Mozilla Public License 2.0 (MPL 2.0) |
| pip | 26.2.1 | MIT |
| platformdirs | 4.11.7 | MIT |
| propcache | 0.5.2 | Apache-2.0 |
| py-key-value-aio | 0.4.5 | Apache-2.0 |
| pycparser | 3.0 | BSD-3-Clause |
| pydantic | 2.13.5 | MIT |
| pydantic-settings | 2.15.0 | MIT |
| pydantic_core | 2.46.5 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| PyJWT | 2.13.0 | MIT |
| pyperclip | 1.11.0 | BSD |
| python-dotenv | 1.2.3 | BSD-3-Clause |
| python-jsonlogic | 0.2.0 | MIT |
| python-multipart | 0.0.32 | Apache-2.0 |
| pywin32 | 312 | PSF |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause |
| PyYAML | 6.0.3 | MIT |
| referencing | 0.37.0 | MIT |
| regex | 2026.9.3 | Apache-2.0 AND CNRI-Python |
| requests | 2.34.2 | Apache-2.0 |
| requests-toolbelt | 1.0.0 | Apache 2.0 |
| rich | 15.0.0 | MIT |
| rich-rst | 2.1.0 | MIT |
| rpds-py | 2026.6.3 | MIT |
| sniffio | 1.3.1 | MIT OR Apache-2.0 |
| SQLAlchemy | 2.0.52 | MIT |
| sqlite-vec | 0.1.9 | MIT License, Apache License, Version 2.0 |
| sse-starlette | 3.4.11 | BSD-3-Clause |
| starlette | 1.6.0 | BSD-3-Clause |
| tenacity | 9.1.4 | Apache 2.0 |
| tiktoken | 0.14.0 | MIT License Copyright (c) 2022 OpenAI, Shantanu Jain Permission is hereby granted, free of charge, to any person obtaining a copy of this software ... |
| truststore | 0.10.4 | MIT |
| typing-inspection | 0.4.4 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uncalled-for | 0.4.0 | # Released under MIT License Copyright (c) 2025 Chris Guidry. Permission is hereby granted, free of charge, to any person obtaining a copy of this ... |
| urllib3 | 2.7.0 | MIT |
| uuid_utils | 0.17.0 | BSD-3-Clause |
| uvicorn | 0.52.4 | BSD-3-Clause |
| watchfiles | 1.2.0 | MIT |
| websockets | 16.1.1 | BSD-3-Clause |
| xxhash | 4.0.1 | BSD-2-Clause |
| yarl | 1.24.5 | Apache-2.0 |
| zeekagent-core | 0.1.0rc1 | Not declared in installed metadata |
| zstandard | 0.25.0 | BSD-3-Clause |


## 2026-10-24：浏览器 MCP 运行时

桌面构建增加官方 `@playwright/mcp@0.0.83`（Apache-2.0），按其锁文件使用匹配的 Playwright / WebKit；附带构建环境的 Node.js 运行时。包、浏览器及 Node 分发中的许可文件应随原始目录保留。Python Playwright SDK 没有成为 CoreService 依赖。浏览器工具和原生隔离的责任划分见[浏览器 MCP](../../implementation/core-service/browser-sdk.md)。
