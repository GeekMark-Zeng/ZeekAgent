# Offline model profile references

[简体中文](README.zh-CN.md)

These files contain optional form defaults for models discovered under the [host SDK routes](../core-sdk-routes.json) or their direct OpenAI and Anthropic protocols. The native service matches an exact model ID within the applicable package, keeps values returned by the provider and records which fields came from the package. The data cannot activate a model or replace an execution profile. A custom legacy SDK runtime has no packaged fallback.

| Local source | Locked version | Reference |
| --- | --- | --- |
| `langchain_openai/data/_profiles.py` | `langchain-openai==1.8.9` | [OpenAI](langchain-openai.json) |
| `langchain_anthropic/data/_profiles.py` | `langchain-anthropic==1.9.1` | [Anthropic](langchain-anthropic.json) |

Both packages attribute their generated data to [models.dev](https://github.com/sst/models.dev) under the MIT license. The two distributions supply the same [license notice](LICENSE), also included in the native release's `RUST-NOTICES.txt`. Each JSON file records the source file's SHA-256 digest, package name and package version.

## Reproduce or update

Use an existing development environment with the package versions in [uv.lock](../../../uv.lock). From the repository root, verify the checked-in data offline.

~~~powershell
.venv/Scripts/python.exe tooling/codegen/model-profile-reference.py --check
~~~

To update the reference after an approved dependency change, verify the two packages and their notices, then run the same command without `--check`. The [generator](../../../tooling/codegen/model-profile-reference.py) reads the literal `_PROFILES` assignment via the Python standard library, retains only the listed capability fields and writes the common license unchanged. It neither imports package code nor fetches data. Review the JSON changes, update both language guides and run the [discovery](../../../tests/compatibility/test_native_model_metadata.py) and [release notice](../../../tests/client/model-profile-notices.test.mjs) tests.

Rust embeds the checked-in JSON. Desktop setup, packaging, discovery and inference have no dependency on the generator or on an installed Python SDK.
