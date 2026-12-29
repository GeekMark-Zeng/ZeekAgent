# Offline model capability data

[简体中文](README.zh-CN.md) · [Model settings](../../../docs/guides/providers-and-models.md)

The [discovery adapter](../../../adapters/models/native/src/client/discovery/reference.rs) embeds two JSON catalogs for OpenAI and Anthropic protocols. It matches the exact model identifier within an eligible route. A saved custom runtime reference prevents this fallback. Catalog data cannot enable a provider or authorize a request.

## Distinguish the two data sources

The [client](../../../packages/client-core/providers/model-defaults.ts) fills the editor from multiple providers. The two files here cover specific native discovery fallbacks. For an unexpected default, compare the fields actually returned by the provider with each field's source in the editor.

| When editing a profile | What to expect |
| --- | --- |
| The provider reports a limit or a capability | Retain it, including an explicit negative. |
| A value is absent | Use matching documented metadata and, when eligible, the offline reference for that field. |
| No trusted value exists | Leave it unresolved until a valid value is available. |

## Updating and verifying the data

Each file records the source identity, version and digest. The upstream data credits [models.dev](https://github.com/sst/models.dev). Keep the [MIT license](LICENSE) unchanged. The release process includes the notice in `RUST-NOTICES.txt`.

After a data update, check identifiers and provenance, compare each affected field with the provider response, run `cargo test --locked -p zeekagent-models` and `node --test tests/client/model-profile-notices.test.mjs`, then rebuild the embedded service. A local catalog update makes no external request.
