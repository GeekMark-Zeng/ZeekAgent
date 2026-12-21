//! Loopback-only tests. No provider account or environment credential is consulted.
use serde_json::json;
use std::time::{Duration, SystemTime};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use zeekagent_network::{Error, Limits, Prepared, Response, normalize};
use zeekagent_security::{Authority, AuthorizedAction, Binding, Decision, PermissionLevel};

fn auth() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "project".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "operation".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
            lease_token: "lease".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(60),
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: Vec::new(),
    }
}
fn permit(plan: &Prepared, authority: &Authority) -> AuthorizedAction {
    let Decision::Ask(challenge) = authority.decide(plan.action()) else {
        panic!("Expected explicit approval")
    };
    challenge
        .approve_once(&authority.binding, plan.action().fingerprint)
        .unwrap()
}
fn fetch(target: &str, private: bool) -> Prepared {
    Prepared::new(
        "project",
        "web_fetch",
        &json!({"url":target,"allow_private":private}),
        Limits {
            max_response_bytes: 500,
            preview_chars: 8,
            ..Default::default()
        },
        None,
    )
    .unwrap()
}

#[test]
fn rejects_credentials_backslashes_and_non_http_schemes() {
    for input in [
        "file:///dev/null",
        "http://some:user@example.test",
        "http://@example.test",
        "http://foo:0",
        "http://e.test\\a",
        "http://example.test/\nfoo",
        "http://%31%32%37.0.0.1",
        "https://[::1%25z]/",
    ] {
        assert!(normalize(input).is_err(), "{input}")
    }
    assert_eq!(
        normalize("https://example.test/abc#section")
            .unwrap()
            .as_str(),
        "https://example.test/abc"
    )
}

#[tokio::test]
async fn a_public_approval_cannot_authorize_private_or_ambiguous_addresses() {
    let a = auth();
    for url in [
        "http://127.0.0.1",
        "http://localhost",
        "http://2130706433",
        "http://[::1]",
        "http://[::ffff:127.0.0.1]",
        "http://[64:ff9b::7f00:1]",
        "http://[2002:7f00:1::]",
        "http://192.0.2.3",
        "http://10.0.3.4",
        "http://100.64.0.5",
    ] {
        let plan = fetch(url, false);
        let allowed = permit(&plan, &a);
        assert!(
            matches!(plan.resolve(allowed, &a, None).await, Err(Error::Denied)),
            "{url}"
        );
    }
}

#[tokio::test]
async fn private_approval_still_excludes_link_local_multicast_and_unspecified_hosts() {
    let a = auth();
    for target in [
        "http://0.0.0.0",
        "http://169.254.1.2",
        "http://224.0.0.1",
        "http://[fe80::1]",
        "http://[ff01::1]",
    ] {
        let p = fetch(target, true);
        let approval = permit(&p, &a);
        assert!(matches!(
            p.resolve(approval, &a, None).await,
            Err(Error::Denied)
        ));
    }
}

#[tokio::test]
async fn permission_change_after_resolution_prevents_opening_the_socket() {
    let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut a = auth();
    let plan = fetch(
        &format!("http://{}/test", server.local_addr().unwrap()),
        true,
    );
    assert!(plan.action().high_risk);
    let allowed = permit(&plan, &a);
    let connected = plan.resolve(allowed, &a, None).await.unwrap();
    a.binding.permission_revision += 1;
    assert!(matches!(connected.send(&a).await, Err(Error::Denied)));
    assert!(
        tokio::time::timeout(Duration::from_millis(40), server.accept())
            .await
            .is_err()
    )
}

async fn mirror(response: &'static str) -> Result<Response, Error> {
    let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let a = auth();
    let plan = fetch(
        &format!("http://{}/page", server.local_addr().unwrap()),
        true,
    );
    let permission = permit(&plan, &a);
    let prepared = plan.resolve(permission, &a, None).await?;
    let responder = tokio::spawn(async move {
        let (socket, _) = server.accept().await.unwrap();
        let mut input = BufReader::new(socket);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert!(input.read_line(&mut headers).await.unwrap() > 0);
        }
        let headers = headers.to_ascii_lowercase();
        assert!(headers.starts_with("get /page http/1.1\r\n"));
        assert!(headers.contains("\r\naccept-encoding: identity\r\n"));
        for private in ["authorization:", "cookie:", "proxy-authorization:"] {
            assert!(!headers.contains(private));
        }
        input.write_all(response.as_bytes()).await.unwrap();
    });
    let result = prepared.send(&a).await;
    responder.await.unwrap();
    result
}

#[tokio::test]
async fn redirects_are_returned_as_new_targets_without_any_automatic_request() {
    let r =
        mirror("HTTP/1.1 302 Found\r\nLocation: ../next?a=2#fragment\r\nContent-Length: 0\r\n\r\n")
            .await
            .unwrap();
    assert_eq!(r.value["status_code"], 302);
    assert!(r.value["location"].as_str().unwrap().ends_with("/next?a=2"));
    assert!(r.file.is_none());
}

#[tokio::test]
async fn fetch_extracts_readable_content_without_running_or_returning_hidden_code() {
    let result=mirror("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n<h1>Zeek &amp; Co</h1><style>css</style><script>doBad();</script><template>future</template><p>Hello</p>").await.unwrap();
    assert_eq!(result.value["text"], "Zeek & C");
    assert_eq!(result.value["truncated"], true);
    let artifact = result.file.unwrap();
    assert_eq!(artifact.media, "text/plain");
    assert_eq!(artifact.bytes, b"Zeek & Co\nHello");
}

#[tokio::test]
async fn binary_input_is_not_lossily_decoded() {
    let reply=mirror("HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nConnection: close\r\n\r\na\0b").await.unwrap();
    assert!(reply.value["text"].is_null());
    assert_eq!(reply.file.unwrap().bytes, b"a\0b");
}

#[tokio::test]
async fn compressed_bodies_are_rejected_before_decompression() {
    assert!(matches!(
        mirror("HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 0\r\n\r\n").await,
        Err(Error::Protocol)
    ));
}

#[tokio::test]
async fn response_size_limit_is_checked_before_buffering() {
    assert!(matches!(
        mirror("HTTP/1.1 200 OK\r\nContent-Length: 4096\r\n\r\n").await,
        Err(Error::Limit)
    ));
}

#[tokio::test]
async fn duplicate_location_headers_are_invalid() {
    assert!(matches!(
        mirror("HTTP/1.1 302 Found\r\nLocation: /a\r\nLocation: /b\r\nContent-Length: 0\r\n\r\n")
            .await,
        Err(Error::Protocol)
    ));
}
