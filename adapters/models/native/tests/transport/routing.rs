//! A network route is checked for the actual destination before each page.
use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};
use url::Url;
use zeekagent_models::client::{Access, Authority, Material};

struct Operator {
    proxy: Url,
    pages: AtomicUsize,
}

impl Authority for Operator {
    fn proxy_for(&self, target: &Url) -> Result<Option<Url>, Denied> {
        assert_eq!(target.host_str(), Some("catalog.invalid"));
        Ok((self.pages.load(Ordering::SeqCst) == 0).then(|| self.proxy.clone()))
    }

    async fn resolve(&self, access: &Access<'_>) -> Result<Material, Denied> {
        assert_eq!(access.proxy, Some(&self.proxy));
        assert_eq!(access.endpoint.host_str(), Some("catalog.invalid"));
        assert_eq!(access.purpose, Purpose::Discovery);
        Ok(Material::credential("synthetic".into(), 1))
    }

    async fn admit(&self, access: &Access<'_>, rev: u64) -> Result<(), Denied> {
        assert_eq!(rev, 1);
        assert_eq!(access.ordinal, 0);
        assert_eq!(access.proxy, Some(&self.proxy));
        self.pages.fetch_add(1, Ordering::SeqCst);
        Ok(())
    }
}

#[tokio::test]
async fn a_page_cannot_reuse_the_first_connection_after_a_route_change() {
    let stub = Stub::serve(vec![document(json!({
        "data":[{"id":"first"}],"has_more":true,"last_id":"next"
    }))])
    .await;
    let gate = Operator {
        proxy: Url::parse(&stub.url).unwrap(),
        pages: AtomicUsize::new(0),
    };
    let service = Client::open(
        binding(&openai("http://catalog.invalid/v1")),
        &gate,
        ClientOptions::default(),
    )
    .unwrap();
    let error = service
        .discover(&invocation("catalog"), &Cancellation::new())
        .await
        .err()
        .unwrap();
    assert_eq!(error.outcome, Outcome::NotSent);
    assert_eq!(error.reason, Failure::Authority(Denied::Changed));
    let sent = stub.done().await;
    assert_eq!(sent.len(), 1);
    assert!(
        sent[0]
            .header
            .starts_with("get http://catalog.invalid/v1/models ")
    );
    assert_eq!(gate.pages.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn invalid_routes_are_rejected_before_resolving_credentials_or_attempting_io() {
    for invalid in [
        "http://name:password@127.0.0.1",
        "http://127.0.0.1/route",
        "http://127.0.0.1/?target=other",
    ] {
        let gate = Operator {
            proxy: Url::parse(invalid).unwrap(),
            pages: AtomicUsize::new(0),
        };
        let service = Client::open(
            binding(&openai("http://catalog.invalid/v1")),
            &gate,
            ClientOptions::default(),
        )
        .unwrap();
        let error = service
            .discover(&invocation("catalog"), &Cancellation::new())
            .await
            .err()
            .unwrap();
        assert_eq!(error.outcome, Outcome::NotSent);
        assert_eq!(error.reason, Failure::Config(ConfigError::Endpoint));
        assert_eq!(gate.pages.load(Ordering::SeqCst), 0);
    }
}
