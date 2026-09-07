# 内容搜索工具

[返回索引](../README.md) · [文件工具](file-tools.md) · [任务清单](task-list.md)

## I10c：已交付范围

`search_content` 已接入主 Agent 的原生工具链，支持 Build 和 Plan。它沿用工作副本、权限冻结/实时禁用、安全边界、Attempt、工具消息和上下文来源记录；读取不创建副作用 Operation。`file_tool_version` 从 3 开始提供内容搜索（I10e 的新运行使用 5），旧版本 1/2 的运行不会自动获得内容搜索能力，版本 2 的写工具保持可用。

```json
{"pattern":"function_name","path":".","regex":false,"case_sensitive":true,"limit":200}
```

pattern 为非空单行字符串，最多 4096 字符；禁止换行和 NUL。path 为副本相对文件或目录路径，默认根目录 `.`。默认按区分大小写的固定文本搜索；regex=true 使用 ripgrep 的默认正则引擎，不开放 PCRE2、跨行模式或任意命令参数。limit 默认 200、最大 1000，按匹配行计数。

返回 matches、truncated、backend、binary_source、diagnostics 及限额/排除统计。每个匹配包含相对 path、从 1 开始的 line_number、最多 512 字符的行首 text，以及 line_truncated。预览可能未覆盖长行后部的匹配，可按行号调用 read_file。结果按路径和行号排列；达到匹配数或 64 KiB 结果预算后明确标记 truncated，不声称返回全部结果。

## 文件选择与执行

复用现有 pathspec 目录扫描，遵循副本根及嵌套 `.gitignore`，随后按 path 限定范围。Git 管理目录、链接/junction 和非普通文件不进入执行列表；不继承原目录或用户全局 Git 忽略规则，也不使用 `.ignore`、`.rgignore`。单个候选大小沿用读取工具上限（工作副本 max_file_bytes 与 4 MiB 的较小值），超大文件计入 skipped_large_files；所选候选总大小超过 128 MiB 时要求缩小范围，扫描条目数沿用工作副本 max_files。

ripgrep 只接收服务筛选过的文件名，分批控制 Windows 命令行长度。禁用配置文件、忽略文件自动加载、链接跟随和递归遍历，不经过 Shell；表达式和文件名分别作为参数传递。解析原生 JSON Lines，返回前重新核对匹配文件的身份、UTF-8 内容及对应行，文件变化或后端返回不符时明确失败。UTF-8 BOM 与 CRLF 正常处理；非 UTF-8/NUL 内容不作为文本返回。skipped_non_text_matches 只统计后端读回过程中识别到的非文本文件，不是目录中全部二进制文件的数量。

进程输出写入受管理的临时文件，增量读取；未完成 JSON 记录超过 1 MiB、原始输出超过 16 MiB 或错误输出超过 64 KiB 时中止。达到结果上限时提前停止，超时/取消时终止并等待进程退出，再清理临时文件。所有阶段共用本次工具的截止时间。正常取消已接入现有工作线程收束；硬崩溃后的统一进程治理仍由 I11/I25 承接。

框架复用 [LangChain awrap_tool_call](https://reference.langchain.com/python/langchain/agents/middleware/types/AgentMiddleware/awrap_tool_call)，ripgrep 参数及 JSON 格式依据[官方指南](https://github.com/BurntSushi/ripgrep/blob/master/GUIDE.md)和当前安装版本的 `--help` 验证。该工具不提供写文件或命令预处理功能。

## I27a：依赖解析与后续打包

查找顺序为包内 vendor → PATH → 固定文本回退。PATH 只检查显式的绝对目录；Windows 只选择 rg.exe，不通过 PATHEXT 查找脚本，也不隐式搜索当前工作目录。包内位置为 `zeekagent/vendor/ripgrep/<platform>/`，平台目录使用 win32-x86_64、darwin-x86_64、darwin-arm64、linux-x86_64 等键；可执行文件为 rg.exe 或 rg，旁边的 manifest.json 必须提供 version 和 sha256。目前约定打包版本 15.2.0，并核对真实文件 SHA-256；已存在但损坏的包内资产报错，不静默改用其他程序。wheel 的资源包含规则已配置。

本批**没有附带 ripgrep 二进制文件**。当前 Windows 测试实际使用 PATH 中的 ripgrep 15.2.0；各平台二进制、真实摘要清单、许可证/来源材料及跨平台安装验收仍在 I27 未完成项中。

无 ripgrep 时，默认固定文本搜索可用，并返回 literal_fallback 和可见诊断。回退不支持正则或忽略大小写；请求这些能力时明确报依赖缺失，不用另一套正则引擎假装行为相同。存在 ripgrep 但执行失败时保留错误，不切换回退来隐藏失败。

搜索不是整个目录的原子快照。本机非合作进程可能在扫描期间编辑文件；服务验证实际返回的匹配内容，但不承诺未匹配文件在整个搜索期间保持不变。隔离模式继续不回退为本机工具执行。
