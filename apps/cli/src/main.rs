//! Command-line client for a running loopback service.
#![forbid(unsafe_code)]
mod provider_runtime;

use std::{
    io::{self, Write},
    net::SocketAddr,
    process::ExitCode,
    time::Duration,
};

use clap::{Parser, Subcommand};
use futures_util::StreamExt;
use reqwest::{Client, StatusCode, redirect::Policy};
use url::Url;

#[derive(Parser)]
#[command(version, about = "Inspect a local ZeekAgent service")]
struct Options {
    #[arg(long, default_value = "127.0.0.1:8765")]
    endpoint: SocketAddr,
    #[command(subcommand)]
    action: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Inspect the native provider adapter offline. Does not verify an account or issue a model request.
    ProviderRuntime {
        #[arg(long)]
        integration: String,
    },
    Health,
    Capabilities,
    Workspaces,
    Sessions {
        #[arg(long)]
        workspace: Option<String>,
        #[arg(long)]
        cursor: Option<String>,
    },
    Events {
        #[arg(long, conflicts_with = "run")]
        session: Option<String>,
        #[arg(long)]
        run: Option<String>,
        #[arg(long)]
        after: Option<String>,
        #[arg(long)]
        exclude_deltas: bool,
    },
}

fn target(options: &Options) -> Result<Url, &'static str> {
    if !options.endpoint.ip().is_loopback() || options.endpoint.port() == 0 {
        return Err("Use the service's loopback address and port.");
    }
    let route = match options.action {
        Command::ProviderRuntime { .. } => {
            return Err("This command does not use a service endpoint.");
        }
        Command::Health => "health",
        Command::Capabilities => "capabilities",
        Command::Workspaces => "workspaces",
        Command::Sessions { .. } => "sessions",
        Command::Events { .. } => "events",
    };
    let mut url = Url::parse(&format!("http://{}/api/v1/{route}", options.endpoint))
        .map_err(|_| "Invalid endpoint.")?;
    let mut pair = |name: &str, value: &Option<String>| {
        if let Some(raw) = value {
            url.query_pairs_mut().append_pair(name, raw);
        }
    };
    match &options.action {
        Command::Sessions { workspace, cursor } => {
            pair("workspace_id", workspace);
            pair("cursor", cursor);
        }
        Command::Events {
            session,
            run,
            after,
            exclude_deltas,
        } => {
            pair("session_id", session);
            pair("run_id", run);
            pair("after", after);
            if *exclude_deltas {
                url.query_pairs_mut().append_pair("exclude_deltas", "true");
            }
        }
        _ => (),
    }
    Ok(url)
}

async fn execute(options: Options) -> Result<(), &'static str> {
    if let Command::ProviderRuntime { integration } = &options.action {
        let report = provider_runtime::inspect(integration)?;
        if matches!(
            integration.as_str(),
            "azurechatopenai" | "azureaichatcompletionsmodel"
        ) {
            // Keep stdout compatible with the desktop's strict, machine-readable report.
            let _ = writeln!(
                io::stderr().lock(),
                "{}",
                zeekagent_models::catalog::Restriction::AzureCli.message()
            );
        }
        return writeln!(io::stdout().lock(), "{report}").map_err(|_| "Cannot write output.");
    }
    let url = target(&options)?;
    let events = matches!(options.action, Command::Events { .. });
    let transport = Client::builder()
        .no_proxy()
        .redirect(Policy::none())
        .connect_timeout(Duration::from_secs(5))
        .read_timeout(Duration::from_secs(30))
        .build()
        .map_err(|_| "Unable to initialize the local client.")?;
    let reply = transport
        .get(url)
        .send()
        .await
        .map_err(|_| "Cannot reach the local service.")?;
    let status = reply.status();
    if !status.is_success() {
        return Err(match status {
            StatusCode::GONE => "The cursor expired. Reload the scope snapshot.",
            StatusCode::FORBIDDEN => "Local access was denied.",
            _ => "The local service rejected the request.",
        });
    }
    let mut body = reply.bytes_stream();
    let mut buf = Vec::new();
    let mut stdout = io::stdout().lock();
    while let Some(item) = body.next().await {
        let chunk = item.map_err(|_| "Local response interrupted.")?;
        if events {
            if chunk.iter().any(|ch| *ch < 32 && !b"\r\n\t".contains(ch)) {
                return Err("Invalid event stream.");
            }
            stdout
                .write_all(&chunk)
                .and_then(|_| stdout.flush())
                .map_err(|_| "Cannot write output.")?;
        } else {
            if buf.len() + chunk.len() > 16 * 1024 * 1024 {
                return Err("Response too large.");
            }
            buf.extend_from_slice(&chunk);
        }
    }
    if !events {
        let value: serde_json::Value =
            serde_json::from_slice(&buf).map_err(|_| "Invalid response.")?;
        writeln!(stdout, "{value:#}").map_err(|_| "Cannot write output.")?;
    }
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    match execute(Options::parse()).await {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{err}");
            ExitCode::FAILURE
        }
    }
}
