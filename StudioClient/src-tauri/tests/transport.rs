use serde_json::json;
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex},
    time::Duration,
};
use studio_client::transport::*;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};
use tokio_util::sync::CancellationToken;

fn request(operation: &str) -> ServiceRequest {
    ServiceRequest {
        request_id: uuid::Uuid::new_v4().to_string(),
        operation: operation.into(),
        path: BTreeMap::new(),
        query: BTreeMap::new(),
        headers: BTreeMap::new(),
        body: None,
    }
}

#[tokio::test]
async fn unreachable_service_has_a_product_message_without_internal_names() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let client = CoreClient::new(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
    drop(listener);
    let error = client
        .request(&request("getHealth"), &CancellationToken::new())
        .await
        .unwrap_err();
    assert_eq!(error.code, "connection_failed");
    assert_eq!(
        error.message,
        "Connection to the background service was interrupted. Reconnecting may restore updates."
    );
    assert!(error.retryable);
}
fn response(status: u16, content_type: &str, body: &str) -> String {
    format!(
        "HTTP/1.1 {status} Response\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\nETag: \"7\"\r\nX-Request-ID: req_server\r\n\r\n{body}",
        body.len()
    )
}
async fn server(responses: Vec<String>) -> (CoreClient, tokio::task::JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let endpoint = format!("http://{}", listener.local_addr().unwrap());
    let task = tokio::spawn(async move {
        let mut captured = Vec::new();
        for reply in responses {
            let (mut stream, _) = listener.accept().await.unwrap();
            let mut buffer = Vec::new();
            loop {
                let mut chunk = [0u8; 4096];
                let count = stream.read(&mut chunk).await.unwrap();
                if count == 0 {
                    break;
                }
                buffer.extend_from_slice(&chunk[..count]);
                if let Some(end) = buffer.windows(4).position(|p| p == b"\r\n\r\n") {
                    let headers = String::from_utf8_lossy(&buffer[..end]).to_lowercase();
                    let length = headers
                        .lines()
                        .find_map(|line| {
                            line.strip_prefix("content-length:")
                                .and_then(|v| v.trim().parse::<usize>().ok())
                        })
                        .unwrap_or(0);
                    if buffer.len() >= end + 4 + length {
                        break;
                    }
                }
            }
            captured.push(String::from_utf8_lossy(&buffer).into_owned());
            stream.write_all(reply.as_bytes()).await.unwrap();
        }
        captured
    });
    (CoreClient::new(&endpoint).unwrap(), task)
}
#[test]
fn rejects_remote_endpoints_and_embedded_credentials() {
    for endpoint in [
        "https://example.com",
        "http://127.0.0.1.evil.test",
        "http://user@localhost:8765",
        "file:///tmp/core",
        "http://localhost:8765/redirect",
        "http://localhost:8765?key=secret",
    ] {
        assert!(validate_endpoint(endpoint).is_err(), "{endpoint}");
    }
    for endpoint in [
        "http://127.0.0.1:8765",
        "http://[::1]:8765",
        "https://localhost:8765",
    ] {
        assert!(validate_endpoint(endpoint).is_ok(), "{endpoint}");
    }
}

#[tokio::test]
async fn waits_for_session_start_beyond_the_standard_request_deadline() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let client = CoreClient::new(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
    let server = tokio::spawn(async move {
        let (mut stream, _) = listener.accept().await.unwrap();
        let mut buffer = [0u8; 4096];
        stream.read(&mut buffer).await.unwrap();
        tokio::time::sleep(Duration::from_secs(61)).await;
        let body = r#"{"session":{"id":"s1","title":"Generated title"},"run":{"run_id":"r1"},"title_usage":{"total_tokens":null}}"#;
        stream
            .write_all(response(201, "application/json", body).as_bytes())
            .await
            .unwrap();
    });
    let mut input = request("createSessionFromMessage");
    input.body = Some(
        json!({"workspace_id":null,"execution_mode":"trusted_local","input":{"content_blocks":[{"type":"text","text":"Review the module"}]}}),
    );
    let result = client.request(&input, &CancellationToken::new()).await;
    server.abort();
    let result = result.expect(
        "The client must allow the server's 60-second title deadline plus response overhead",
    );
    assert_eq!(result.data["session"]["title"], "Generated title");
    assert_eq!(result.data["run"]["run_id"], "r1");
    assert!(result.data["title_usage"]["total_tokens"].is_null());
}
#[test]
fn encodes_resource_ids_and_repeats_array_queries() {
    let mut input = request("getDebugState");
    input.path.insert("run_id".into(), "run/with?query".into());
    input
        .query
        .insert("graph_path".into(), json!(["child one", "nested"]));
    let url =
        prepare_request(&validate_endpoint("http://localhost:8765").unwrap(), &input).unwrap();
    assert_eq!(url.path(), "/api/v1/runs/run%2Fwith%3Fquery/debug/state");
    assert_eq!(url.query(), Some("graph_path=child+one&graph_path=nested"));
}
#[test]
fn requires_versions_and_rejects_unlisted_headers() {
    let mut input = request("patchSession");
    input.path.insert("session_id".into(), "s1".into());
    let base = validate_endpoint("http://127.0.0.1").unwrap();
    assert_eq!(
        prepare_request(&base, &input).unwrap_err().code,
        "missing_parameter"
    );
    input.headers.insert("If-Match".into(), "\"2\"".into());
    input
        .headers
        .insert("Authorization".into(), "secret".into());
    assert_eq!(
        prepare_request(&base, &input).unwrap_err().code,
        "unknown_parameter"
    );
}
#[test]
fn decodes_fragmented_utf8_multiline_crlf_and_ignores_heartbeats() {
    let wire = "\u{feff}: heartbeat\r\n\r\nid: signed-cursor\r\nevent: message.delta\r\ndata: hello \u{4e16}\u{754c}\r\ndata: second line\r\n\r\n";
    let mut decoder = SseDecoder::default();
    let mut frames = Vec::new();
    for byte in wire.as_bytes() {
        frames.extend(decoder.push(&[*byte]).unwrap());
    }
    assert_eq!(frames.len(), 1);
    assert_eq!(frames[0].id.as_deref(), Some("signed-cursor"));
    assert_eq!(frames[0].data, "hello \u{4e16}\u{754c}\nsecond line");
}
#[test]
fn incomplete_sse_frames_never_become_events() {
    let mut decoder = SseDecoder::default();
    assert!(
        decoder
            .push(b"id: one\ndata: {\"partial\":")
            .unwrap()
            .is_empty()
    );
    assert!(decoder.push(b"true}\n").unwrap().is_empty());
    assert_eq!(decoder.push(b"\n").unwrap()[0].data, "{\"partial\":true}");
}
#[tokio::test]
async fn sends_mutation_identity_and_preserves_response_metadata() {
    let (client, captured) = server(vec![response(
        202,
        "application/json",
        "{\"run_id\":\"r1\"}",
    )])
    .await;
    let mut input = request("createTurn");
    input.path.insert("session_id".into(), "s1".into());
    input.body = Some(json!({"input":{"content_blocks":[{"type":"text","text":"Review"}]}}));
    let reply = client
        .request(&input, &CancellationToken::new())
        .await
        .unwrap();
    assert_eq!(reply.status, 202);
    assert_eq!(reply.data["run_id"], "r1");
    assert_eq!(reply.headers["etag"], "\"7\"");
    let wire = captured.await.unwrap().remove(0);
    assert!(wire.starts_with("POST /api/v1/sessions/s1/turns "));
    assert!(
        wire.to_lowercase()
            .contains(&format!("idempotency-key: {}", input.request_id))
    );
    assert!(wire.contains("Review"));
}
#[tokio::test]
async fn returns_service_conflicts_without_retrying_or_losing_request_identity() {
    let (client,captured)=server(vec![response(412,"application/json",r#"{"error":{"code":"version_conflict","message":"Changed","retryable":false,"request_id":"req_conflict","details":{"version":8}}}"#)]).await;
    let mut input = request("patchSession");
    input.path.insert("session_id".into(), "s1".into());
    input.headers.insert("If-Match".into(), "\"2\"".into());
    input.body = Some(json!({"title":"New"}));
    let error = client
        .request(&input, &CancellationToken::new())
        .await
        .unwrap_err();
    assert_eq!(error.code, "version_conflict");
    assert_eq!(error.request_id.as_deref(), Some("req_conflict"));
    assert_eq!(error.details["service"]["version"], 8);
    assert_eq!(captured.await.unwrap().len(), 1);
}
#[tokio::test]
async fn cancellation_does_not_issue_a_service_cancel_operation() {
    let client = CoreClient::new("http://127.0.0.1:1").unwrap();
    let token = CancellationToken::new();
    token.cancel();
    let error = client
        .request(&request("getHealth"), &token)
        .await
        .unwrap_err();
    assert_eq!(error.code, "client_cancelled");
}
#[tokio::test]
async fn reconnects_with_the_sse_cursor_instead_of_the_event_id() {
    let first = "id: cursor_one\ndata: {\"event_id\":\"evt_one\",\"sequence\":1}\n\n";
    let second = "id: cursor_two\ndata: {\"event_id\":\"evt_two\",\"sequence\":2}\n\n";
    let (client, captured) = server(vec![
        response(200, "text/event-stream", first),
        response(200, "text/event-stream", second),
    ])
    .await;
    let token = CancellationToken::new();
    let stop = token.clone();
    let events = Arc::new(Mutex::new(Vec::new()));
    let observed = events.clone();
    let sink: EventSink = Arc::new(move |event| {
        if matches!(&event,BridgeEvent::StreamEvent{cursor,..} if cursor=="cursor_two") {
            stop.cancel();
        }
        observed.lock().unwrap().push(event);
        true
    });
    tokio::time::timeout(
        Duration::from_secs(4),
        client.subscribe(
            Subscription {
                subscription_id: "sub".into(),
                session_id: None,
                run_id: Some("r1".into()),
                after: None,
                exclude_deltas: false,
            },
            token,
            sink,
        ),
    )
    .await
    .unwrap();
    let requests = captured.await.unwrap();
    assert!(
        requests[1]
            .to_lowercase()
            .contains("last-event-id: cursor_one")
    );
    assert!(!requests[1].contains("evt_one"));
    assert_eq!(
        events
            .lock()
            .unwrap()
            .iter()
            .filter(|e| matches!(e, BridgeEvent::StreamEvent { .. }))
            .count(),
        2
    );
}
#[tokio::test]
async fn expired_cursor_requests_snapshot_recovery_without_skipping_forward() {
    let (client,captured)=server(vec![response(410,"application/json",r#"{"error":{"code":"event_cursor_expired","message":"Expired","retryable":false,"details":{"snapshot_url":"/api/v1/runs/r1/snapshot"}}}"#)]).await;
    let events = Arc::new(Mutex::new(Vec::new()));
    let observed = events.clone();
    client
        .subscribe(
            Subscription {
                subscription_id: "sub".into(),
                session_id: None,
                run_id: Some("r1".into()),
                after: Some("expired".into()),
                exclude_deltas: false,
            },
            CancellationToken::new(),
            Arc::new(move |event| {
                observed.lock().unwrap().push(event);
                true
            }),
        )
        .await;
    assert!(
        matches!(&events.lock().unwrap()[0],BridgeEvent::StreamState{state,error:Some(error),..} if state=="reset_required" && error.status==Some(410))
    );
    assert_eq!(captured.await.unwrap().len(), 1);
}

#[tokio::test]
async fn metadata_subscription_skips_delta_delivery_but_resumes_after_its_cursor() {
    let first = "id: delta_cursor\ndata: {\"type\":\"reasoning.delta\",\"sequence\":1}\n\n";
    let second = "id: status_cursor\ndata: {\"type\":\"run.status\",\"sequence\":2}\n\n";
    let (client, captured) = server(vec![
        response(200, "text/event-stream", first),
        response(200, "text/event-stream", second),
    ])
    .await;
    let token = CancellationToken::new();
    let stop = token.clone();
    let events = Arc::new(Mutex::new(Vec::new()));
    let observed = events.clone();
    let subscription = serde_json::from_value(json!({
        "subscription_id": "global", "exclude_deltas": true,
    }))
    .unwrap();
    tokio::time::timeout(
        Duration::from_secs(4),
        client.subscribe(
            subscription,
            token,
            Arc::new(move |event| {
                if let BridgeEvent::StreamEvent { cursor, event, .. } = event {
                    observed.lock().unwrap().push(event);
                    if cursor == "status_cursor" {
                        stop.cancel();
                    }
                }
                true
            }),
        ),
    )
    .await
    .unwrap();
    let requests = captured.await.unwrap();
    assert!(
        requests[1]
            .to_lowercase()
            .contains("last-event-id: delta_cursor")
    );
    let events = events.lock().unwrap();
    assert_eq!(events.len(), 1);
    assert_eq!(events[0]["type"], "run.status");
}
#[tokio::test]
async fn failed_digest_never_overwrites_an_existing_download_destination() {
    let metadata =
        json!({"digest":format!("sha256:{}","0".repeat(64)),"byte_length":3,"status":"ready"})
            .to_string();
    let (client, captured) = server(vec![
        response(200, "application/json", &metadata),
        response(200, "application/octet-stream", "new"),
    ])
    .await;
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("existing.txt");
    tokio::fs::write(&path, b"original").await.unwrap();
    let error = client
        .download(
            &uuid::Uuid::new_v4().to_string(),
            "a1",
            &path,
            &CancellationToken::new(),
            Arc::new(|_| true),
        )
        .await
        .unwrap_err();
    assert_eq!(error.code, "artifact_integrity");
    assert_eq!(tokio::fs::read(&path).await.unwrap(), b"original");
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
    captured.await.unwrap();
}
#[tokio::test]
async fn upload_uses_real_file_bytes_and_multipart_metadata() {
    let (client, captured) =
        server(vec![response(201, "application/json", "{\"id\":\"a1\"}")]).await;
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("notes.txt");
    tokio::fs::write(&path, b"file contents").await.unwrap();
    let reply = client
        .upload(
            &uuid::Uuid::new_v4().to_string(),
            &path,
            "message",
            Some("s1"),
            &CancellationToken::new(),
            Arc::new(|_| true),
        )
        .await
        .unwrap();
    assert_eq!(reply.data["id"], "a1");
    let wire = captured.await.unwrap().remove(0);
    assert!(wire.contains("file contents"));
    assert!(wire.contains("multipart/form-data"));
    assert!(wire.contains("name=\"session_id\"\r\n\r\ns1"));
}
