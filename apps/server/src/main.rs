//! Standalone local service entry.
#![forbid(unsafe_code)]
// Deep tool and review chains share the runtime's normal worker stacks.
#![warn(clippy::large_futures, clippy::large_stack_frames)]

#[cfg(windows)]
mod copies;
mod options;
mod review;
mod runtime;
mod tasks;
mod workers;

use std::{
    io::{BufRead, Read, Write},
    net::{IpAddr, SocketAddr},
    process::ExitCode,
};

use clap::Parser;
use serde_json::json;
use zeekagent_api::{BrowserHost, Server};
use zeekagent_storage::{Error, Result};
use zeroize::Zeroizing;

use options::Options;

fn pair() -> Result<BrowserHost> {
    let mut input = Zeroizing::new(Vec::with_capacity(256));
    std::io::stdin()
        .lock()
        .take(256)
        .read_until(b'\n', &mut input)
        .map_err(|_| Error::unavailable())?;
    let mut key = Zeroizing::new([0u8; 32]);
    let valid = input
        .strip_suffix(b"\n")
        .and_then(|line| {
            line.strip_suffix(b"\r")
                .unwrap_or(line)
                .strip_prefix(b"browser_pair ")
        })
        .is_some_and(|secret| {
            secret.len() == 64
                && secret
                    .iter()
                    .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
                && hex::decode_to_slice(secret, &mut *key).is_ok()
        });
    if valid {
        Ok(BrowserHost::new(Some(*key)))
    } else {
        Err(Error::invalid("Missing private pairing."))
    }
}

fn control(
    metrics: Option<std::sync::Arc<zeekagent_storage::WriteSample>>,
) -> Result<tokio::sync::oneshot::Receiver<()>> {
    let (tx, rx) = tokio::sync::oneshot::channel();
    std::thread::Builder::new()
        .name("zeekagent-control".into())
        .spawn(move || {
            // EOF, malformed commands and an explicit shutdown all close admission.
            let mut stdin=std::io::stdin().lock();
            loop{
                let mut cmd=Vec::new();
                let n=(&mut stdin).take(256).read_until(b'\n',&mut cmd);
                if !matches!(n,Ok(1..=255))||!matches!(cmd.as_slice(),b"sample\n"|b"sample\r\n"){break;}
                let Some(counters)=&metrics else{break};
                let value=json!({"writes":counters.take(),"memory":zeekagent_diagnostics::resident_allocations()});
                if announce("STUDIO_CORE_SAMPLE",value).is_err(){break;}
            }
            let _ = tx.send(());
        })
        .map_err(|_| Error::unavailable())?;
    Ok(rx)
}

fn announce(prefix: &str, value: serde_json::Value) -> Result<()> {
    let mut out = std::io::stdout().lock();
    writeln!(out, "{prefix} {value}")
        .and_then(|_| out.flush())
        .map_err(|_| Error::unavailable())
}

async fn start(mut options: Options) -> Result<()> {
    if options.surface {
        println!("{}", zeekagent_api::registered_surface()?);
        return Ok(());
    }
    if let Some(review) = &options.review_sha256 {
        let directory = options
            .data_dir
            .ok_or_else(|| Error::invalid("A candidate directory is required."))?;
        let check = zeekagent_api::InspectionServer::bind(
            SocketAddr::from(([127, 0, 0, 1], options.port.unwrap_or(0))),
            directory,
            review,
        )
        .await?;
        announce(
            "STUDIO_CORE_READY",
            json!({
                "pid":std::process::id(),"nonce":null,"endpoint":format!("http://{}",check.address()),"read_only":true
            }),
        )?;
        return check
            .serve(async {
                let _ = tokio::signal::ctrl_c().await;
            })
            .await;
    }
    let documents = options.configure()?;
    let host = options.host.as_deref().unwrap_or("127.0.0.1");
    let ip = if host.eq_ignore_ascii_case("localhost") {
        IpAddr::from([127, 0, 0, 1])
    } else {
        host.parse()
            .map_err(|_| Error::invalid("Invalid loopback host."))?
    };
    let (browser, managed) = if let Some(nonce) = &options.nonce {
        if nonce.is_empty()
            || nonce.len() > 128
            || !nonce
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"-_.".contains(&c))
        {
            return Err(Error::invalid("Invalid managed startup."));
        }
        (pair()?, true)
    } else {
        (BrowserHost::new(None), false)
    };
    let server = Server::bind_with_limits(
        SocketAddr::new(ip, options.port.unwrap_or(8765)),
        options
            .data_dir
            .ok_or_else(|| Error::invalid("A data directory is required."))?,
        options.origins,
        browser,
        documents,
    )
    .await?;
    let workers = workers::open(server.resources()).await?;
    let managed = if managed {
        Some(control(
            options
                .measure
                .then(|| server.resources().store.observe_writes()),
        )?)
    } else {
        None
    };
    let mut ready = json!({
        "nonce":options.nonce, "pid":std::process::id(), "endpoint":format!("http://{}",server.address())
    });
    if server.resources().store.paired_profile() {
        ready["paired_profile"] = json!(true);
    }
    announce("STUDIO_CORE_READY", ready)?;
    server
        .serve_with(
            async move {
                if let Some(rx) = managed {
                    let _ = rx.await;
                } else {
                    let _ = tokio::signal::ctrl_c().await;
                }
            },
            workers,
        )
        .await
}

#[tokio::main]
async fn main() -> ExitCode {
    let options = Options::parse();
    let nonce = options.nonce.clone();
    match start(options).await {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            let reason = err
                .details
                .get("reason")
                .and_then(serde_json::Value::as_str)
                .filter(|value| matches!(*value, "database_incompatible" | "data_directory_busy"))
                .unwrap_or("startup_failed");
            if let Some(nonce) = nonce {
                let _ = announce("STUDIO_CORE_ERROR", json!({"nonce":nonce,"reason":reason}));
            } else {
                eprintln!("{reason}: {err}");
            }
            ExitCode::FAILURE
        }
    }
}
