//! Explicit maintenance only. The CLI never starts an engine or edits Studio settings.
use clap::Subcommand;
use serde_json::Value;
use zeekagent_containers::{Engine, Error, ImageSelection};

#[derive(Subcommand)]
pub enum Action {
    /// Check the pinned local Linux Engine without downloading an image.
    Status {
        /// Optional platform default socket or named pipe. Remote endpoints are not supported.
        #[arg(long)]
        endpoint: Option<String>,
    },
    /// Validate an installed image and print its immutable configuration fragment.
    Prepare {
        /// Local sha256 ID or repository name. Download requires an explicit tag or digest.
        #[arg(long)]
        image: String,
        /// Ask the selected local engine to download this one image from its registry.
        #[arg(long)]
        pull: bool,
        /// Require the workspace command guard in addition to the MCP guard.
        #[arg(long)]
        command: bool,
        /// Require a guard declaring support for controlled forwarding.
        #[arg(long)]
        routed: bool,
        /// Optional platform default socket or named pipe. Remote endpoints are not supported.
        #[arg(long)]
        endpoint: Option<String>,
    },
}

pub async fn run(action: &Action) -> Result<Value, &'static str> {
    let engine = Engine::local();
    let result = match action {
        Action::Status { endpoint } => engine.sandbox_status(endpoint.as_deref()).await,
        Action::Prepare {
            endpoint,
            image,
            pull,
            command,
            routed,
        } => {
            engine
                .prepare_image(&ImageSelection {
                    reference: image,
                    endpoint: endpoint.as_deref(),
                    pull: *pull,
                    command: *command,
                    routed: *routed,
                })
                .await
        }
    };
    result.map_err(|error| match error {
        Error::Definition => "Use the platform's local engine and an exact image reference. A pull requires a tag or digest.",
        Error::Unsupported => "Verify that the engine and image are Linux, with the required guard labels and no volumes.",
        Error::Authority => "The selected image did not match its expected immutable identity.",
        Error::Protocol | Error::Limit => "The engine did not return a bounded, verifiable result. Inspect its local state.",
        Error::Timeout | Error::Transport => "The local engine request did not complete. Check the engine and image before retrying.",
    })
}
