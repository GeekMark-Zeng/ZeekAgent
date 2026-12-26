# 离线模型能力参考

[English](README.md)

这些文件为[内置 SDK 路由](../core-sdk-routes.json)及直接使用 OpenAI、Anthropic 协议发现的模型提供可选的表单初值。原生服务按适用包和完整模型 ID 精确匹配，保留服务商返回的字段，并记录哪些字段来自参考包。参考数据不能启用模型，也不能替代执行配置。自定义旧版 SDK 运行环境不使用这些内置参考值。

| 本地来源 | 锁定版本 | 参考文件 |
| --- | --- | --- |
| `langchain_openai/data/_profiles.py` | `langchain-openai==1.8.9` | [OpenAI](langchain-openai.json) |
| `langchain_anthropic/data/_profiles.py` | `langchain-anthropic==1.9.1` | [Anthropic](langchain-anthropic.json) |

两个包均注明生成的数据源自 [models.dev](https://github.com/sst/models.dev)，适用 MIT 许可。两份发行包中的[许可声明](LICENSE)相同，原生发布包的 `RUST-NOTICES.txt` 也会收录该声明。每份 JSON 均记录来源文件的 SHA-256 摘要、包名和版本。

## 复现与更新

使用已有开发环境，确保包版本与 [uv.lock](../../../uv.lock) 一致。在仓库根目录运行以下命令，离线校验已提交的数据。

~~~powershell
.venv/Scripts/python.exe tooling/codegen/model-profile-reference.py --check
~~~

经批准调整依赖后，如需更新参考数据，请先核对两个包及许可，再去掉 `--check` 运行同一命令。[生成脚本](../../../tooling/codegen/model-profile-reference.py)使用 Python 标准库读取 `_PROFILES` 字面量赋值，只保留指定的能力字段，并原样保存共同的许可声明。它不会导入包代码或联网获取数据。请核对 JSON 差异，同步更新中英文说明，并运行[模型发现测试](../../../tests/compatibility/test_native_model_metadata.py)和[发布许可测试](../../../tests/client/model-profile-notices.test.mjs)。

Rust 在编译时嵌入已提交的 JSON。桌面应用开发、打包、模型发现及推理均无需运行生成脚本或安装 Python SDK。
