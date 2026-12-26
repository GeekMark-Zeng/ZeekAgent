use super::*;
use sha2::{Digest, Sha256};

pub(super) async fn populate(
    stream: &mut Stream,
    inputs: &Inputs,
    access: &dyn Access,
) -> Result<()> {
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
    if stream.read().await? != json!({"ready":true}) {
        return Err(Error::Protocol);
    }
    Ok(())
}

pub(super) async fn renew(
    mut control: Stream,
    settings: Settings,
    access: Arc<dyn Access>,
) -> Result<()> {
    let interval = settings.heartbeat();
    loop {
        tokio::time::sleep(interval).await;
        tokio::time::timeout(interval, async {
            access.check().await?;
            control.control("PING").await?;
            if control.read().await? != json!({"alive":true}) {
                return Err(Error::Protocol);
            }
            Ok(())
        })
        .await
        .map_err(|_| Error::Timeout)??;
    }
}
