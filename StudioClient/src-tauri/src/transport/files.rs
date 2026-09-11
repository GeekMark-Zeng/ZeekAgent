use super::{BridgeEvent, ClientError, CoreClient, EventSink, ServiceRequest, ServiceResponse};
use futures_util::{StreamExt, TryStreamExt};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
    },
};
use tokio::io::AsyncWriteExt;
use tokio_util::{io::ReaderStream, sync::CancellationToken};

impl CoreClient {
    pub async fn upload(
        &self,
        request_id: &str,
        path: &Path,
        purpose: &str,
        session_id: Option<&str>,
        cancel: &CancellationToken,
        sink: EventSink,
    ) -> Result<ServiceResponse, ClientError> {
        if !["message", "import", "evidence"].contains(&purpose) {
            return Err(ClientError::new(
                "invalid_purpose",
                "Invalid artifact purpose.",
            ));
        }
        let file = tokio::fs::File::open(path).await?;
        let metadata = file.metadata().await?;
        if !metadata.is_file() {
            return Err(ClientError::new("invalid_file", "Select a regular file."));
        }
        let total = metadata.len();
        let filename = path
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(|| ClientError::new("invalid_filename", "Unsupported filename."))?
            .to_owned();
        let mime = mime_guess::from_path(path)
            .first_or_octet_stream()
            .to_string();
        let progress = Arc::new(AtomicU64::new(0));
        let id = request_id.to_owned();
        let reader = ReaderStream::new(file).inspect_ok(move |chunk| {
            let bytes =
                progress.fetch_add(chunk.len() as u64, Ordering::Relaxed) + chunk.len() as u64;
            sink(BridgeEvent::TransferProgress {
                request_id: id.clone(),
                bytes,
                total: Some(total),
            });
        });
        let part =
            reqwest::multipart::Part::stream_with_length(reqwest::Body::wrap_stream(reader), total)
                .file_name(filename)
                .mime_str(&mime)
                .map_err(ClientError::network)?;
        let mut form = reqwest::multipart::Form::new()
            .part("file", part)
            .text("purpose", purpose.to_owned());
        if let Some(id) = session_id {
            form = form.text("session_id", id.to_owned());
        }
        let request = self
            .http
            .post(
                self.endpoint
                    .join("/api/v1/artifacts")
                    .expect("Static path"),
            )
            .header("Idempotency-Key", request_id)
            .multipart(form);
        tokio::select! {
            _=cancel.cancelled()=>Err(ClientError::cancelled()),
            result=async{self.decode(request.send().await.map_err(ClientError::network)?).await}=>result,
        }
    }
    pub async fn download(
        &self,
        request_id: &str,
        artifact_id: &str,
        destination: &Path,
        cancel: &CancellationToken,
        sink: EventSink,
    ) -> Result<u64, ClientError> {
        let metadata = self
            .request(
                &ServiceRequest {
                    request_id: request_id.into(),
                    operation: "getArtifact".into(),
                    path: BTreeMap::from([("artifact_id".into(), artifact_id.into())]),
                    query: BTreeMap::new(),
                    headers: BTreeMap::new(),
                    body: None,
                },
                cancel,
            )
            .await?
            .data;
        let expected = metadata
            .get("digest")
            .and_then(Value::as_str)
            .ok_or_else(|| {
                ClientError::new("invalid_artifact", "Artifact metadata has no digest.")
            })?;
        let length = metadata
            .get("byte_length")
            .and_then(Value::as_u64)
            .ok_or_else(|| {
                ClientError::new("invalid_artifact", "Artifact metadata has no length.")
            })?;
        if metadata.get("status").and_then(Value::as_str) != Some("ready") {
            return Err(ClientError::new(
                "artifact_not_ready",
                "This artifact is not ready for download.",
            ));
        }
        let parent = destination
            .parent()
            .ok_or_else(|| ClientError::new("invalid_destination", "Select a file destination."))?;
        let temporary = tempfile::NamedTempFile::new_in(parent)?;
        let mut output = tokio::fs::File::from_std(temporary.reopen()?);
        let mut url = self.endpoint.clone();
        url.path_segments_mut().expect("HTTP URL").clear().extend([
            "api",
            "v1",
            "artifacts",
            artifact_id,
            "content",
        ]);
        let result = tokio::select! {
            _=cancel.cancelled()=>Err(ClientError::cancelled()),
            result=async{
                let response=self.http.get(url).send().await.map_err(ClientError::network)?;
                if !response.status().is_success(){return self.decode(response).await.map(|_|0);}
                let mut stream=response.bytes_stream();
                let mut hasher=Sha256::new();
                let mut bytes=0u64;
                while let Some(chunk)=stream.next().await {
                    let chunk=chunk.map_err(ClientError::network)?;
                    bytes+=chunk.len() as u64;
                    if bytes>length {return Err(ClientError::new("artifact_integrity", "Download exceeds the declared artifact length."));}
                    hasher.update(&chunk);
                    output.write_all(&chunk).await?;
                    if !sink(BridgeEvent::TransferProgress{request_id:request_id.into(),bytes,total:Some(length)}) {return Err(ClientError::cancelled());}
                }
                if bytes!=length || format!("sha256:{:x}",hasher.finalize())!=expected {return Err(ClientError::new("artifact_integrity", "Artifact length or digest verification failed. Destination was not changed."));}
                output.flush().await?;
                output.sync_all().await?;
                Ok(bytes)
            }=>result,
        };
        drop(output);
        let bytes = result?;
        temporary
            .persist(destination)
            .map_err(|error| ClientError::from(error.error))?;
        Ok(bytes)
    }
}
