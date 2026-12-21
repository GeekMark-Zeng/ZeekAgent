//! Standalone local service entry.
#![forbid(unsafe_code)]

#[cfg(windows)]
mod copies;
mod review;
mod runtime;
mod tasks;
mod workers;

use std::{
    io::{BufRead, Read, Write},
    net::{IpAddr, SocketAddr},
    path::PathBuf,
    process::ExitCode,
};

use clap::Parser;
use serde_json::json;
use zeekagent_api::{BrowserHost, Server};
use zeekagent_storage::{Error, Result};
use zeroize::Zeroizing;

#[derive(Parser)]
#[command(
    version,
    about = "Run an isolated native ZeekAgent core service on loopback"
)]
struct Options {
    #[arg(long, default_value = "127.0.0.1")]
    host: String,
    #[arg(long, default_value_t = 8765)]
    port: u16,
    /// A separate absolute native directory. No startup migration is performed.
    #[arg(long, required_unless_present = "surface")]
    data_dir: Option<PathBuf>,
    #[arg(long = "allowed-origin")]
    origins: Vec<String>,
    #[arg(long, hide = true)]
    nonce: Option<String>,
    /// Print the registered operation inventory without opening a profile.
    #[arg(long)]
    surface: bool,
    /// Enable aggregate timing samples over a paired test supervisor pipe.
    #[arg(long, hide = true, requires = "nonce")]
    measure: bool,
}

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

async fn start(options: Options) -> Result<()> {
    if options.surface {
        println!("{}", zeekagent_api::registered_surface()?);
        return Ok(());
    }
    let ip = if options.host.eq_ignore_ascii_case("localhost") {
        IpAddr::from([127, 0, 0, 1])
    } else {
        options
            .host
            .parse()
            .map_err(|_| Error::invalid("Invalid loopback host."))?
    };
    let (browser, managed) = if let Some(nonce) = &options.nonce {
        if options.host != "127.0.0.1"
            || options.port != 0
            || !options.origins.is_empty()
            || nonce.is_empty()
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
    let server = Server::bind_paired(
        SocketAddr::new(ip, options.port),
        options
            .data_dir
            .ok_or_else(|| Error::invalid("A data directory is required."))?,
        options.origins,
        browser,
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
    announce(
        "STUDIO_CORE_READY",
        json!({
            "nonce":options.nonce, "pid":std::process::id(), "endpoint":format!("http://{}",server.address())
        }),
    )?;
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
