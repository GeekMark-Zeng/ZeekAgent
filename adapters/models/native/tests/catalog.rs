use std::collections::BTreeSet;

use zeekagent_models::Protocol;
use zeekagent_models::catalog::{AuthScheme, Catalog, CatalogError, Discovery, IntegrationKind};

#[test]
fn every_original_registry_entry_round_trips_including_aliases_and_constraints() {
    let source = include_str!("../../../../resources/providers/provider_integrations.json");
    let original: serde_json::Value = serde_json::from_str(source).unwrap();
    let catalog = Catalog::builtin().unwrap();
    assert_eq!(
        serde_json::to_value(catalog.definitions()).unwrap(),
        original
    );
    let rows = catalog.routes().collect::<Vec<_>>();
    assert_eq!(catalog.definitions().items.len(), 83);
    assert_eq!(rows.len(), 86);
    assert_eq!(
        rows.iter()
            .map(|r| r.protocol)
            .collect::<BTreeSet<_>>()
            .len(),
        18
    );
    assert_eq!(
        rows.iter()
            .filter(|r| r.bundled)
            .map(|r| r.id)
            .collect::<BTreeSet<_>>()
            .len(),
        15
    );
    let chat = rows.iter().filter(|r| r.protocol == Protocol::OpenaiChat);
    assert_eq!(chat.clone().count(), 66);
    assert_eq!(
        chat.filter(|r| r.kind == Some(IntegrationKind::NativeSdk))
            .count(),
        57
    );
}

#[test]
fn the_selected_protocol_is_bound_to_the_specific_integration() {
    let catalog = Catalog::builtin().unwrap();
    let valid = catalog
        .resolve(Some("chatanthropictools"), Protocol::AnthropicMessages)
        .unwrap();
    assert_eq!(valid.alias_of, Some("chatanthropic"));
    assert!(valid.native_schema);
    assert_eq!(
        catalog
            .resolve(Some("chatanthropic"), Protocol::OpenaiChat)
            .unwrap_err(),
        CatalogError::Unsupported
    );
    assert_eq!(
        catalog
            .resolve(Some("unknown"), Protocol::OpenaiChat)
            .unwrap_err(),
        CatalogError::Unsupported
    );
    assert_eq!(
        catalog.resolve(None, Protocol::GoogleGenai).unwrap_err(),
        CatalogError::Unsupported
    );
}

#[test]
fn sdk_ownership_is_checked_before_converting_legacy_bindings() {
    let catalog = Catalog::builtin().unwrap();
    let sdk = format!("sdk_{}", "f".repeat(64));
    let groq = catalog
        .resolve(Some("chatgroq"), Protocol::OpenaiChat)
        .unwrap();
    assert_eq!(
        groq.validate_legacy_runtime(None),
        Err(CatalogError::Runtime)
    );
    assert_eq!(
        groq.validate_legacy_runtime(Some("sdk_fake")),
        Err(CatalogError::Runtime)
    );
    assert!(groq.validate_legacy_runtime(Some(&sdk)).is_ok());
    let custom = catalog.resolve(None, Protocol::OpenaiResponses).unwrap();
    assert_eq!(
        custom.validate_legacy_runtime(Some(&sdk)),
        Err(CatalogError::Runtime)
    );
}

#[test]
fn shared_protocol_names_do_not_imply_shared_authentication_or_listing_routes() {
    let catalog = Catalog::builtin().unwrap();
    let chat = |id| catalog.resolve(Some(id), Protocol::OpenaiChat).unwrap();
    assert_eq!(chat("azurechatopenai").discovery, Discovery::ExplicitOnly);
    assert_eq!(chat("azurechatopenai").auth, AuthScheme::ApiKey);
    assert_eq!(chat("chatseekrflow").auth, AuthScheme::AuthorizationRaw);
    assert_eq!(chat("chatsarvam").auth, AuthScheme::SubscriptionKey);
    assert_eq!(chat("1claw").auth, AuthScheme::ShroudAgent);
    assert_eq!(chat("chatopenai").auth, AuthScheme::AuthorizationBearer);
}
