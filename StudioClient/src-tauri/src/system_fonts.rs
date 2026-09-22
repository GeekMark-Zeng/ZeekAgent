use crate::transport::{ClientError, ServiceResponse};
use font_kit::source::SystemSource;

/// Read the desktop's native font collection without depending on CoreService.
pub async fn list() -> Result<ServiceResponse, ClientError> {
    let families = tokio::task::spawn_blocking(|| {
        SystemSource::new().all_families().map_err(|error| {
            ClientError::new(
                "system_fonts_unavailable",
                format!("Unable to read installed fonts: {error}"),
            )
        })
    })
    .await
    .map_err(|_| {
        ClientError::new(
            "system_fonts_unavailable",
            "The installed font lookup could not be completed.",
        )
    })??;
    let mut families: Vec<_> = families
        .into_iter()
        .filter(|family| !family.trim().is_empty())
        .collect();
    families.sort_by_cached_key(|family| (family.to_lowercase(), family.clone()));
    families.dedup_by(|right, left| right.to_lowercase() == left.to_lowercase());
    if families.is_empty() {
        return Err(ClientError::new(
            "system_fonts_unavailable",
            "The system font collection did not return any installed fonts.",
        ));
    }
    Ok(ServiceResponse {
        status: 200,
        headers: Default::default(),
        data: serde_json::json!({ "families": families }),
        body_base64: None,
    })
}
