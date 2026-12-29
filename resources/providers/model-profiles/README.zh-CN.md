# 离线模型能力数据

[English](README.md) · [模型设置](../../../docs/guides/providers-and-models.zh-CN.md)

[模型发现适配器](../../../adapters/models/native/src/client/discovery/reference.rs)内置两份 JSON 目录，用于 OpenAI 和 Anthropic 协议。服务只在符合条件的接入方式下匹配完整模型标识。保存了自定义运行时引用的配置不会使用这项回退。目录数据不会自动启用服务商或授权请求。

## 先区分两个数据来源

[客户端](../../../packages/client-core/providers/model-defaults.ts)为配置表单合并多家服务商的资料。这里的两个文件只服务于原生发现适配器的特定回退路径。排查错填时，先查看服务商返回了哪些字段，再对照表单上该字段的来源。

| 编辑模型配置时 | 预期行为 |
| --- | --- |
| 服务商已返回限制或能力 | 保留原值，包括明确不支持的能力。 |
| 部分字段缺失 | 优先使用精确匹配的官方资料，在符合条件时用离线目录补缺。 |
| 没有可靠值 | 保持未知，等待有效配置。 |

## 更新与核对

每份文件都记录原始来源、版本和摘要。上游资料注明数据来自 [models.dev](https://github.com/sst/models.dev)。保留原始 [MIT 许可证](LICENSE)，分发时随 `RUST-NOTICES.txt` 给出声明。

更新资料后，核对型号与来源，逐项比较受影响字段和服务商响应，执行 `cargo test --locked -p zeekagent-models` 与 `node --test tests/client/model-profile-notices.test.mjs`，然后重新构建内置服务。本地更新目录不发起外部请求。
