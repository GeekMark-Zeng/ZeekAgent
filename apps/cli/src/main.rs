//! Command-line client for a running loopback service.
#![forbid(unsafe_code)]
mod provider_runtime;
mod sandbox;

use std::{
    io::{self, Write},
    net::SocketAddr,
    process::ExitCode,
    time::Duration,
};

use clap::{Args, Parser, Subcommand};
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

#[derive(Args)]
struct Catalog {
    /// Page size from 1 to 200. A snapshot keeps the first page's size (default 50).
    #[arg(long, value_parser = clap::value_parser!(u16).range(1..=200))]
    limit: Option<u16>,
    /// Continue with next_cursor and the same filters.
    #[arg(long)]
    cursor: Option<String>,
    /// Reopen a snapshot's first page, or check that --cursor belongs to it.
    #[arg(long)]
    snapshot_cursor: Option<String>,
    /// Show only archived entries. Use false for active entries or omit to include both.
    #[arg(long, num_args = 0..=1, default_missing_value = "true")]
    archived: Option<bool>,
    /// Return only maintenance metadata for deleted entries.
    #[arg(long, num_args = 0..=1, default_missing_value = "true")]
    deleted: Option<bool>,
}

#[derive(Subcommand)]
enum Command {
    /// Check the local Linux container engine or prepare one explicitly selected image.
    Sandbox {
        #[command(subcommand)]
        action: sandbox::Action,
    },
    /// Inspect the native provider adapter offline. Does not verify an account or issue a model request.
    ProviderRuntime {
        #[arg(long)]
        integration: String,
    },
    Health,
    Capabilities,
    /// List one page of registered workspaces.
    Workspaces(Catalog),
    /// List one page of sessions, optionally filtered by workspace or parent.
    Sessions {
        #[command(flatten)]
        catalog: Catalog,
        /// Restrict results to one registered workspace.
        #[arg(long, visible_alias = "workspace-id", value_name = "ID")]
        workspace: Option<String>,
        /// Include only sessions forked directly from this parent.
        #[arg(long, visible_alias = "parent-session-id", value_name = "ID")]
        parent_session: Option<String>,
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

impl Command {
    fn catalog(&self) -> Option<&Catalog> {
        match self {
            Self::Workspaces(page) | Self::Sessions { catalog: page, .. } => Some(page),
            _ => None,
        }
    }
}

fn target(options: &Options) -> Result<Url, &'static str> {
    if !options.endpoint.ip().is_loopback() || options.endpoint.port() == 0 {
        return Err("Use the service's loopback address and port.");
    }
    let route = match options.action {
        Command::ProviderRuntime { .. } | Command::Sandbox { .. } => {
            return Err("This command does not use a service endpoint.");
        }
        Command::Health => "health",
        Command::Capabilities => "capabilities",
        Command::Workspaces(_) => "workspaces",
        Command::Sessions { .. } => "sessions",
        Command::Events { .. } => "events",
    };
    let mut url = Url::parse(&format!("http://{}/api/v1/{route}", options.endpoint))
        .map_err(|_| "Invalid endpoint.")?;
    let mut pair = |name: &str, value: Option<&str>| {
        if let Some(raw) = value {
            url.query_pairs_mut().append_pair(name, raw);
        }
    };
    if let Some(page) = options.action.catalog() {
        if let Some(limit) = page.limit {
            pair("limit", Some(&limit.to_string()));
        }
        pair("cursor", page.cursor.as_deref());
        pair("snapshot_cursor", page.snapshot_cursor.as_deref());
        for (name, flag) in [("archived", page.archived), ("deleted", page.deleted)] {
            pair(name, flag.map(|value| if value { "true" } else { "false" }));
        }
    }
    match &options.action {
        Command::Sessions {
            workspace,
            parent_session,
            ..
        } => {
            pair("workspace_id", workspace.as_deref());
            pair("parent_session_id", parent_session.as_deref());
        }
        Command::Events {
            session,
            run,
            after,
            exclude_deltas,
        } => {
            pair("session_id", session.as_deref());
            pair("run_id", run.as_deref());
            pair("after", after.as_deref());
            if *exclude_deltas {
                url.query_pairs_mut().append_pair("exclude_deltas", "true");
            }
        }
        _ => (),
    }
    Ok(url)
}

async fn execute(options: Options) -> Result<(), &'static str> {
    if let Command::Sandbox { action } = &options.action {
        let report = sandbox::run(action).await?;
        return writeln!(io::stdout().lock(), "{report}").map_err(|_| "Cannot write output.");
    }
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
        let paging = options
            .action
            .catalog()
            .is_some_and(|page| page.cursor.is_some() || page.snapshot_cursor.is_some());
        return Err(match status {
            StatusCode::BAD_REQUEST if paging => {
                "Use cursors from one snapshot with the same filters, or start again without cursors."
            }
            StatusCode::GONE if paging => "The list snapshot expired. Start again without cursors.",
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sandbox_status_is_a_first_class_local_command() {
        assert!(Options::try_parse_from(["zeekagent", "sandbox", "status"]).is_ok());
    }

    #[test]
    fn sandbox_prepare_needs_an_explicit_image() {
        for argv in [
            vec!["zeekagent", "sandbox", "prepare"],
            vec!["zeekagent", "sandbox", "prepare", "--pull"],
            vec!["zeekagent", "sandbox", "status", "--pull"],
        ] {
            assert!(Options::try_parse_from(argv).is_err());
        }
        assert!(
            Options::try_parse_from(["zeekagent", "sandbox", "prepare", "--image", "example:v2"])
                .is_ok()
        );
    }
}
