use super::*;
use sha2::{Digest, Sha256};

pub(super) async fn populate(
    stream: &mut Stream,
    inputs: &Inputs,
    access: &dyn Access,
    routed: bool,
) -> Result<Option<u16>> {
    if stream.read().await? != json!({"guard":1}) {
        return Err(Error::Unsupported);
    }
    for dir in &inputs.directories {
        stream.control(&format!("D {}", hex::encode(dir))).await?;
    }
    for file in &inputs.files {
        access.check().await?;
        let bytes = access.read(file).await?;
        if bytes.len() as u64 != file.byte_length
            || format!("sha256:{}", hex::encode(Sha256::digest(&bytes))) != file.digest
        {
            return Err(Error::Authority);
        }
        stream
            .control(&format!(
                "F {} {} {}",
                file.executable,
                file.byte_length,
                hex::encode(&file.path)
            ))
            .await?;
        for block in bytes.chunks(30 * 1024) {
            stream.control(&format!("B {}", hex::encode(block))).await?;
        }
    }
    stream.control("READY").await?;
    let ready = stream.read().await?;
    if routed {
        let port = ready["port"]
            .as_u64()
            .and_then(|n| u16::try_from(n).ok())
            .filter(|n| *n >= 1024)
            .ok_or(Error::Protocol)?;
        if ready != json!({"ready":true, "port":port}) {
            return Err(Error::Protocol);
        }
        return Ok(Some(port));
    }
    if ready != json!({"ready":true}) {
        return Err(Error::Protocol);
    }
    Ok(None)
}

pub(super) async fn renew(
    control: Stream,
    settings: Settings,
    targets: Vec<Target>,
    access: Arc<dyn Access>,
) -> Result<()> {
    supervise(
        control,
        settings,
        targets,
        access,
        std::future::pending::<Result<()>>(),
    )
    .await
    .map(|_| ())
}

pub(super) async fn supervise<T>(
    mut control: Stream,
    settings: Settings,
    targets: Vec<Target>,
    access: Arc<dyn Access>,
    receive: impl Future<Output = Result<T>>,
) -> Result<(Stream, T)> {
    tokio::pin!(receive);
    let interval = settings.heartbeat();
    let mut proxy = (!targets.is_empty())
        .then(|| proxy::Proxy::new(targets, &settings.network_limits, access.clone()));
    let tick = if proxy.is_some() {
        Duration::from_millis(20)
    } else {
        interval
    };
    let mut last = tokio::time::Instant::now();
    loop {
        // Hand the control stream back only between complete heartbeat
        // exchanges. An output frame can arrive in the middle of a renewal.
        tokio::select! {
            result = &mut receive => return Ok((control, result?)),
            _ = tokio::time::sleep(tick) => {}
        }
        tokio::time::timeout(interval, async {
            if last.elapsed() >= interval {
                access.check().await?;
                last = tokio::time::Instant::now();
            }
            control.control("PING").await?;
            let reply = control.read().await?;
            if let Some(owner) = &mut proxy {
                for command in owner.tick(reply)? {
                    control.control(&command).await?;
                }
            } else if reply != json!({"alive":true}) {
                return Err(Error::Protocol);
            }
            Ok(())
        })
        .await
        .map_err(|_| Error::Timeout)??;
    }
}
