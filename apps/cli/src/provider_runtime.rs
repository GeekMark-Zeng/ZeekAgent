//! Report built-in protocol availability without opening a service profile,
//! consulting credentials, installing dependencies or contacting a provider.
use serde_json::{Value, json};
use zeekagent_models::catalog::Catalog;

pub(super) fn inspect(integration: &str) -> Result<Value, &'static str> {
    let catalog = Catalog::builtin().map_err(|_| "Provider catalog unavailable.")?;
    let definitions = catalog.definitions();
    let item = definitions
        .items
        .iter()
        .find(|entry| entry.id == integration)
        .ok_or("Unknown provider integration.")?;
    let mut routes = Vec::new();
    for &protocol in &item.supported_protocols {
        let route = catalog
            .resolve(Some(integration), protocol)
            .map_err(|_| "Unknown provider protocol.")?;
        let reason = route.restriction();
        routes.push(json!({"protocol":protocol,
            "available":item.implementation_status=="available"&&reason.is_none(),
            "restriction":reason}));
    }
    Ok(
        json!({"format":"zeek.provider-runtime/1","integration_id":item.id,"adapter":"native",
         "version":env!("CARGO_PKG_VERSION"),"catalog_revision":definitions.revision,"protocols":routes,
         "restricted_identities":["azure_cli"]}),
    )
}
