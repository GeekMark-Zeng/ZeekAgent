//! A synthetic vault lives only in each test process. These tests never call
//! the OS keyring or send a request to a real authorization endpoint.
use super::*;
use crate::configuration;
use zeekagent_credentials::Master;

fn vault() -> OAuthVault {
    let key = base64::engine::general_purpose::URL_SAFE.encode([4u8; 32]);
    OAuthVault::synthetic("isolated-example", Master::from_encoded(&key).unwrap())
}

fn config() -> Value {
    json!({"transport":"streamable_http","url":"https://mcp.example.test/resource",
        "auth":{"type":"oauth2","client_id":"public-client","authorization_url":"https://auth.example.test/connect?audience=docs",
            "token_url":"https://auth.example.test/token","scopes":["read"]}})
}

async fn setup(f: impl AsyncFnOnce(&Store, Value, String, String) -> Result<()>) {
    with_limits(json!({}), f).await
}

async fn with_limits(
    limits: Value,
    f: impl AsyncFnOnce(&Store, Value, String, String) -> Result<()>,
) {
    let dir = tempfile::tempdir().unwrap();
    let store = Store::open(dir.path().join("data")).await.unwrap();
    std::fs::write(
        store.directory().join("config.yaml"),
        json!({"settings":{"oauth":limits}}).to_string(),
    )
    .unwrap();
    configuration::startup(&store).await.unwrap();
    configuration::install_address(&store, "127.0.0.1:9911".parse().unwrap()).unwrap();
    let mut req = Call::new("createMcpServer");
    req.body =
        json!({"enabled":true,"name":"test","connection":config(),"write_scope":{"scope":"user"}});
    let key = RequestKey::new("POST", "/server", "mock", &req).unwrap();
    let server = configuration::dispatch(&store, req, Some(key))
        .await
        .unwrap()
        .body;
    let alias = callback(field(&server, "id").unwrap()).unwrap();
    let uri = url(&store, &alias).unwrap();
    let route = Route::discover(&server["connection"], vec!["write".into()], &uri)
        .await
        .unwrap();
    let entry = Start {
        server: server.clone(),
        scope: None,
        session: None,
        revision: None,
        alias: alias.clone(),
        callback: uri.clone(),
    };
    let state = token().unwrap();
    let proof = token().unwrap();
    let target = route.consent(&uri, &state, &proof).unwrap();
    assert!(!target.contains(proof.as_str()));
    assert!(target.contains("code_challenge_method=S256") && target.contains("audience=docs"));
    let request = runtime::request(&store);
    let nonce = digest(&json!(*state)).unwrap();
    store.write(move|db|{
        db.execute("INSERT INTO zeek_credential_vault(id,key_id,initialized) VALUES(1,'isolated-example',1)",[])?;
        start(db,&request,entry,&state,&vault(),&proof,"auth")?;
        prompt(db,&request,"auth",&route,&target)?;
        let protected=Transaction::load(db,"auth")?.challenge.unwrap();
        assert_eq!(*vault().open("auth",None,&protected)?,*proof);
        assert!(vault().open("auth",Some("other"),&protected).is_err());
        Ok(())
    }).await.unwrap();
    let result = f(&store, server, alias, nonce).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

#[tokio::test]
async fn invalid_oauth_budgets_are_rejected_before_a_vault_or_endpoint_is_needed() {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("profile")).await.unwrap();
    for bad in [
        json!({"pending_authorizations":0}),
        json!({"pending_authorizations":1001}),
        json!({"authorization_ttl_seconds":0}),
        json!({"authorization_ttl_seconds":86401}),
        json!({"authorization_ttl_seconds":false}),
    ] {
        std::fs::write(
            store.directory().join("config.yaml"),
            json!({"settings":{"oauth":bad}}).to_string(),
        )
        .unwrap();
        assert_eq!(
            configuration::refresh(&store, None)
                .await
                .unwrap_err()
                .status,
            422
        );
    }
    store.shutdown().await.unwrap();
}

#[tokio::test]
async fn pending_authorization_deadlines_use_the_user_profile_lifetime() {
    with_limits(
        json!({"authorization_ttl_seconds":75}),
        async |store, _, _, _| {
            let auth = store.read(|db| Transaction::load(db, "auth")).await?;
            let started =
                OffsetDateTime::parse(field(&auth.snapshot, "created_at")?, &Rfc3339).unwrap();
            assert_eq!((auth.expiry()? - started).whole_seconds(), 75);
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
async fn the_pending_authorization_budget_is_shared_across_distinct_servers() {
    with_limits(json!({"pending_authorizations":1}),async|store,_,_,_| {
        let mut req=Call::new("createMcpServer");
        req.body=json!({"enabled":true,"name":"second","connection":config(),"write_scope":{"scope":"user"}});
        let key=RequestKey::new("POST","/server","second",&req)?;
        let server=configuration::dispatch(store,req,Some(key)).await?.body;
        let alias=callback(field(&server,"id")?)?;
        let callback=url(store,&alias)?;
        let entry=Start{server,scope:None,session:None,revision:None,alias,callback};
        let req=runtime::request(store);
        let result=store.write(move|db|start(db,&req,entry,&token()?,&vault(),&token()?,"second-auth")).await;
        assert_eq!(result.err().unwrap().status,429);
        assert_eq!(store.read(|db|pending(db,None)).await?,["auth"]);
        Ok(())
    }).await;
}

#[tokio::test]
async fn authorization_requires_matching_state_and_uses_the_grant_for_only_one_server() {
    setup(async |store, server, alias, nonce| {
        let req = runtime::request(store);
        let data = store
            .write(move |db| {
                assert_eq!(
                    grants::consume(db, &req, "auth", &alias, "wrong", None, false)
                        .err()
                        .unwrap()
                        .status,
                    403
                );
                let tx = grants::consume(db, &req, "auth", &alias, &nonce, None, false)?;
                assert_eq!(tx.phase, "exchanging");
                let secret = Secret::new(
                    json!({"access_token":"example-access","refresh_token":"example-refresh",
                "scopes":["read","write"]}),
                )
                .unwrap();
                let result = grants::publish(db, &req, "auth", Some(&vault()), Some(&secret))?;
                assert!(!result.body.to_string().contains("example-access"));
                assert_eq!(
                    grants::consume(db, &req, "auth", &alias, &nonce, None, false)
                        .err()
                        .unwrap()
                        .status,
                    409
                );
                let reference = credential_id(db, &server)?.unwrap();
                let mut other = server;
                other["connection"]["url"] = json!("https://other.example.test/resource");
                other["connection"]["auth"]["credential_ref"] = json!(reference);
                assert!(credential_id(db, &other).is_err());
                let row: String = db.query_row(
                    "SELECT snapshot_json FROM zeek_mcp_authorizations",
                    [],
                    |r| r.get(0),
                )?;
                Ok(serde_json::from_str::<Value>(&row)?)
            })
            .await?;
        assert_eq!(data["status"], "authorized");
        assert!(data["credential_ref"].is_string());
        assert!(data["authorization_url"].is_null());
        assert!(!data.to_string().contains("example-refresh"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn changing_a_server_endpoint_invalidates_an_issued_callback_even_after_name_changes() {
    setup(async |store, server, alias, nonce| {
        let patch = async |current: Value, body: Value| {
            let mut req = runtime::request(store);
            req.operation = "patchMcpServer".into();
            req.path
                .insert("server_id".into(), field(&current, "id")?.into());
            req.version = Some(connections::version(&current)?);
            req.body = body;
            configuration::dispatch(store, req, None).await
        };
        let renamed = patch(server, json!({"name":"new-name"})).await?.body;
        let prior = store.read(|db| Transaction::load(db, "auth")).await?;
        assert_eq!(prior.phase, "pending");
        let mut changed = config();
        changed["url"] = json!("https://mcp.example.test/different");
        patch(renamed, json!({"connection":changed})).await?;
        let req = runtime::request(store);
        store
            .write(move |db| {
                assert_eq!(Transaction::load(db, "auth")?.phase, "failed");
                assert_eq!(
                    grants::consume(db, &req, "auth", &alias, &nonce, None, false)
                        .err()
                        .unwrap()
                        .status,
                    409
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_declined_callback_has_no_exchange_and_does_not_reflect_untrusted_content() {
    setup(async |store, _, alias, _| {
        let current = store.read(|db| Transaction::load(db, "auth")).await?;
        let target = url::Url::parse(field(&current.snapshot, "authorization_url")?).unwrap();
        let state = target
            .query_pairs()
            .find(|(k, _)| k == "state")
            .unwrap()
            .1
            .into_owned();
        let send = async |ambiguous: bool| {
            let mut req = Call::new("completeAuthorizationCallback");
            req.path.insert("authorization_id".into(), alias.clone());
            req.query.insert("state".into(), state.clone());
            req.query.insert("error".into(), "denied".into());
            req.query
                .insert("error_description".into(), "secret echo".into());
            if ambiguous {
                req.query.insert("code".into(), "code".into());
            }
            configuration::dispatch(store, req, None).await
        };
        assert_eq!(send(true).await.unwrap_err().status, 422);
        let result = send(false).await?.body;
        assert_eq!(result["status"], "denied");
        assert!(!result.to_string().contains("secret echo"));
        assert_eq!(send(false).await.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn pending_callbacks_cannot_cross_a_service_restart_or_listener_change() {
    setup(async |store, _, _, _| {
        assert!(configuration::install_address(store, "127.0.0.1:9912".parse().unwrap()).is_err());
        recover(store).await?;
        let tx = store.read(|db| Transaction::load(db, "auth")).await?;
        assert_eq!(tx.phase, "failed");
        assert!(tx.challenge.is_none());
        Ok(())
    })
    .await
}
