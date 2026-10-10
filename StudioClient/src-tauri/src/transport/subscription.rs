use super::{BridgeEvent, ClientError, CoreClient, EventSink, SseDecoder, Subscription};
use futures_util::StreamExt;
use std::time::Duration;
use tokio_util::sync::CancellationToken;

impl CoreClient {
    pub async fn subscribe(
        &self,
        subscription: Subscription,
        cancel: CancellationToken,
        sink: EventSink,
    ) {
        let id = subscription.subscription_id;
        let mut cursor = subscription.after;
        let mut delay = 500_u64;
        loop {
            if cancel.is_cancelled() {
                break;
            }
            let mut url = self
                .endpoint
                .join("/api/v1/events")
                .expect("Static service path");
            {
                let mut query = url.query_pairs_mut();
                if let Some(value) = &subscription.session_id {
                    query.append_pair("session_id", value);
                }
                if let Some(value) = &subscription.run_id {
                    query.append_pair("run_id", value);
                }
            }
            let mut request = self.http.get(url).header("Accept", "text/event-stream");
            if let Some(value) = &cursor {
                request = request.header("Last-Event-ID", value);
            }
            let response =
                tokio::select! { _=cancel.cancelled()=>break, value=request.send()=>value };
            let mut failure = None;
            match response {
                Ok(response) if response.status().is_success() => {
                    if !response
                        .headers()
                        .get("content-type")
                        .and_then(|v| v.to_str().ok())
                        .is_some_and(|v| v.starts_with("text/event-stream"))
                    {
                        failure = Some(ClientError::new(
                            "invalid_sse",
                            "The background service did not return live updates.",
                        ));
                    } else {
                        if !sink(BridgeEvent::StreamState {
                            subscription_id: id.clone(),
                            state: "connected".into(),
                            error: None,
                        }) {
                            return;
                        }
                        let mut decoder = SseDecoder::default();
                        let mut stream = response.bytes_stream();
                        loop {
                            let next = tokio::select! {_=cancel.cancelled()=>return, next=stream.next()=>next};
                            let bytes = match next {
                                Some(Ok(bytes)) => bytes,
                                Some(Err(error)) => {
                                    failure = Some(ClientError::network(error));
                                    break;
                                }
                                None => break,
                            };
                            let frames = match decoder.push(&bytes) {
                                Ok(frames) => frames,
                                Err(error) => {
                                    failure = Some(error);
                                    break;
                                }
                            };
                            for frame in frames {
                                let event: serde_json::Value =
                                    match serde_json::from_str(&frame.data) {
                                        Ok(event) => event,
                                        Err(_) => {
                                            failure = Some(ClientError::new(
                                                "invalid_sse",
                                                "Service event data was not JSON.",
                                            ));
                                            break;
                                        }
                                    };
                                let Some(next_cursor) = frame.id.filter(|value| !value.is_empty())
                                else {
                                    failure = Some(ClientError::new(
                                        "invalid_sse",
                                        "A persistent service event is missing its cursor.",
                                    ));
                                    break;
                                };
                                if let Some(kind) =
                                    event.get("type").and_then(serde_json::Value::as_str)
                                {
                                    // The inventory stream has no transcript consumer. Preserve
                                    // resume continuity without duplicating every token over IPC.
                                    if subscription.exclude_deltas && kind.ends_with(".delta") {
                                        cursor = Some(next_cursor);
                                        delay = frame.retry_ms.unwrap_or(500).clamp(250, 10000);
                                        continue;
                                    }
                                    if matches!(
                                        kind,
                                        "run.status"
                                            | "run.finished"
                                            | "phase.change"
                                            | "recovery.required"
                                    ) {
                                        crate::diagnostics::record(
                                            "run_event",
                                            serde_json::json!({
                                                "type": kind, "run_id": event.get("run_id"), "generation": event.get("generation"),
                                                "status": event.pointer("/payload/status"), "phase": event.pointer("/payload/phase"),
                                            }),
                                        );
                                    }
                                }
                                if !sink(BridgeEvent::StreamEvent {
                                    subscription_id: id.clone(),
                                    cursor: next_cursor.clone(),
                                    event,
                                }) {
                                    return;
                                }
                                cursor = Some(next_cursor);
                                delay = frame.retry_ms.unwrap_or(500).clamp(250, 10000);
                            }
                            if failure.is_some() {
                                break;
                            }
                        }
                    }
                }
                Ok(response) => {
                    failure = self.decode(response).await.err();
                }
                Err(error) => {
                    failure = Some(ClientError::network(error));
                }
            }
            if let Some(error) = failure.as_ref() {
                crate::diagnostics::record(
                    "stream_interrupted",
                    serde_json::json!({
                        "subscription_id": id, "run_id": subscription.run_id,
                        "code": error.code, "status": error.status,
                    }),
                );
                if error.status == Some(410) || (!error.retryable && error.status != Some(429)) {
                    let state = if error.status == Some(410) {
                        "reset_required"
                    } else {
                        "failed"
                    };
                    sink(BridgeEvent::StreamState {
                        subscription_id: id.clone(),
                        state: state.into(),
                        error: failure,
                    });
                    return;
                }
            }
            if !sink(BridgeEvent::StreamState {
                subscription_id: id.clone(),
                state: "reconnecting".into(),
                error: failure,
            }) {
                return;
            }
            tokio::select! {_=cancel.cancelled()=>break,_=tokio::time::sleep(Duration::from_millis(delay))=>{}}
            delay = (delay * 2).min(10000);
        }
        sink(BridgeEvent::StreamState {
            subscription_id: id,
            state: "closed".into(),
            error: None,
        });
    }
}
