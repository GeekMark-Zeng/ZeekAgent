//! Execution capabilities describe the mounted dispatcher, not the current
//! user's permissions. Every command still passes its normal admission checks.
use super::*;
use tokio::{
    sync::Mutex,
    time::{Duration, Instant, timeout},
};
use zeekagent_storage::configuration::CommandImage;

const WORKFLOW_NODES: &[&str] = &["agent", "branch", "approval", "mcp_tool", "subgraph"];

#[derive(Default)]
pub(super) struct Executor {
    image: Mutex<Option<Checked>>,
}

struct Checked {
    image: CommandImage,
    time: Instant,
    available: bool,
}

impl Executor {
    // Health and capabilities are usually read together. Share a bounded
    // read-only probe without keeping a database transaction across an await.
    async fn isolated(&self, image: CommandImage) -> bool {
        let mut last = self.image.lock().await;
        if let Some(previous) = last.as_ref()
            && previous.image == image
            && previous.time.elapsed() < Duration::from_secs(5)
        {
            let available = previous.available;
            drop(last);
            return available
                && timeout(Duration::from_millis(750), image.current())
                    .await
                    .unwrap_or(false);
        }
        let available = timeout(Duration::from_millis(750), image.available())
            .await
            .unwrap_or(false);
        *last = Some(Checked {
            image,
            time: Instant::now(),
            available,
        });
        available
    }
}

impl App {
    pub(super) async fn status(&self, operation: &str) -> Result<Reply> {
        let mut diagnostics = Vec::new();
        let mut backends = Vec::new();
        let nodes = if let Some(executor) = &self.executor {
            backends.push("trusted_local");
            if let Some(image) = CommandImage::selected(&self.store).await? {
                if executor.isolated(image).await {
                    backends.push("isolated");
                } else {
                    diagnostics.push(json!({
                        "code":"sandbox_unavailable","severity":"warning","path":null,"details":{},
                        "message":"The configured local container engine or command image is unavailable."
                    }));
                }
            }
            WORKFLOW_NODES
        } else {
            self.store.read(|_| Ok(())).await?;
            &[]
        };
        let body = match operation {
            "getHealth" => json!({
                "status":if diagnostics.is_empty() { "ok" } else { "degraded" },
                "service_version":env!("CARGO_PKG_VERSION"),"storage":"ready","diagnostics":diagnostics
            }),
            "getCapabilities" => json!({
                "api_version":"v1","openapi_version":"3.1.0","workflow_node_types":nodes,
                "execution_backends":backends,"pty":false,"client_authentication":"none",
                "limits":self.running["limits"],"implemented_operations":self.catalog.implemented,
                "diagnostics":diagnostics
            }),
            _ => return Err(Error::missing()),
        };
        Ok(Reply::json(200, body))
    }
}

#[cfg(test)]
#[tokio::test]
async fn a_cached_image_is_not_advertised_after_an_unpublished_profile_edit() -> Result<()> {
    let root = tempfile::tempdir().unwrap();
    let profile = root.path().join("profile");
    Store::open(profile.clone()).await?.shutdown().await?;
    let path = profile.join("config.yaml");
    let image = format!("sha256:{}", "a".repeat(64));
    std::fs::write(
        &path,
        json!({"settings":{"sandbox":{"enabled":true,"image":image}}}).to_string(),
    )
    .unwrap();
    let mut server = Server::bind("127.0.0.1:0".parse().unwrap(), profile, vec![]).await?;
    let app = Arc::get_mut(&mut server.app).unwrap();
    let selected = CommandImage::selected(&app.store).await?.unwrap();
    // Model an engine success still within the cache window.
    app.executor = Some(Executor {
        image: Mutex::new(Some(Checked {
            image: selected,
            time: Instant::now(),
            available: true,
        })),
    });
    let before = app.status("getCapabilities").await?;
    std::fs::write(path, "settings:\n  sandbox:\n    enabled: false\n").unwrap();
    let after = app.status("getCapabilities").await?;
    server.serve(async {}).await?;
    assert_eq!(
        before.body["execution_backends"],
        json!(["trusted_local", "isolated"])
    );
    assert_eq!(after.body["execution_backends"], json!(["trusted_local"]));
    assert_eq!(after.body["diagnostics"][0]["code"], "sandbox_unavailable");
    Ok(())
}
