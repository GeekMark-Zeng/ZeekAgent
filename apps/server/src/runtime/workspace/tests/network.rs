use super::*;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
async fn isolated(test: impl AsyncFnOnce(&Runs, Arc<Lease>, &str) -> Result<()>) {
    fixture::run(None, "workspace_readonly", test).await
}

async fn approve(store: &Store, suffix: &'static str, private: bool) -> Result<Arc<Lease>> {
    let mut req = call(store, "decideApproval");
    store
        .write(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_approvals WHERE status='pending'",
                [],
                |row| row.get(0),
            )?;
            let item: Value = serde_json::from_str(&raw)?;
            assert!(item["target"]["url"].as_str().unwrap().ends_with(suffix));
            assert_eq!(
                item["allowed_grant_scopes"],
                if private {
                    json!(["none"])
                } else {
                    json!(["none", "session", "user"])
                }
            );
            assert_eq!(item["high_risk"], private);
            assert!(item["target"]["workspace_id"].is_null());
            req.path.insert("approval_id".into(), id(&item)?.into());
            req.version = Some(1);
            req.body = json!({"decision":"approve","expected_version":1,
            "action_digest":item["action_digest"],"grant_scope":"none"});
            effects::handle(db, &req)?;
            Ok(Arc::new(
                execution::claim(db, &req, "owner", Limits::new(1))?.ok_or_else(invalid)?,
            ))
        })
        .await
}

async fn page(
    host: &Runs,
    lease: Arc<Lease>,
    actor: &str,
    url: &str,
    private: bool,
) -> Result<Progress> {
    host.dispatch(
        Job {
            owner: lease,
            invocation: actor.into(),
            key: "web/one".into(),
            public_call: None,
            suite_source: None,
            read_only: false,
        },
        Request {
            name: "web_fetch".into(),
            arguments: json!({"url":url,"allow_private":private}),
        },
        &Cancellation::new(),
    )
    .await
}

#[tokio::test]
async fn a_redirect_waits_for_its_own_approval_and_does_not_replay_the_previous_hop() {
    isolated(async|host,owner,actor|{
        let socket=TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url=format!("http://{}/start",socket.local_addr().unwrap());
        let server=tokio::spawn(async move{
            for (path,response) in [
                ("/start","HTTP/1.1 302 Found\r\nLocation: /end\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"),
                ("/end","HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 7\r\nConnection: close\r\n\r\nWelcome")
            ]{
                let (peer,_)=socket.accept().await.unwrap();
                let mut request=BufReader::new(peer);
                let mut headers=String::new();
                while !headers.ends_with("\r\n\r\n"){assert_ne!(request.read_line(&mut headers).await.unwrap(),0)}
                assert!(headers.starts_with(&format!("GET {path} HTTP/1.1\r\n")),"{headers}");
                request.write_all(response.as_bytes()).await.unwrap();
            }
        });
        assert!(matches!(page(host,owner,actor,&url,true).await?, Progress::Pending));
        let lease=approve(&host.store,"/start",true).await?;
        let redirect=page(host,lease,actor,&url,true).await?;
        if let Progress::Skip(obs)=&redirect{panic!("Redirect skipped: {}",obs.value)}
        assert!(matches!(redirect,Progress::Pending));
        let lease=approve(&host.store,"/end",true).await?;
        let next=page(host,lease.clone(),actor,&url,true).await?;
        if let Progress::Skip(obs)=&next{panic!("Next hop skipped: {}",obs.value)}
        let Progress::Finished(receipt)=next else{panic!("Missing response")};
        server.await.unwrap();
        let req=call(&host.store,"settle");
        let active=lease.clone();
        let file=host.store.write(move|db|{
            let observation=receipt.settle(db,&req,&active)?.ok_or_else(invalid)?;
            assert_eq!(observation.value["text"],"Welcome","{}",observation.value);
            assert_eq!(db.query_row("SELECT count(*) FROM zeek_operations WHERE status='succeeded'",[],
                |r|r.get::<_,u64>(0))?,2);
            Ok(observation.value["artifact_id"].as_str().unwrap().to_owned())
        }).await?;
        let (_,bytes)=delegations::read_artifact(&host.store,&lease,actor,&file).await?;
        assert_eq!(bytes,b"Welcome");
        Ok(())
    }).await
}

#[tokio::test]
async fn a_public_grant_never_allows_a_loopback_connection() {
    isolated(async |host, owner, actor| {
        let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/test", server.local_addr().unwrap());
        assert!(matches!(
            page(host, owner, actor, &url, false).await?,
            Progress::Pending
        ));
        let lease = approve(&host.store, "/test", false).await?;
        let Progress::Finished(receipt) = page(host, lease.clone(), actor, &url, false).await?
        else {
            panic!()
        };
        let req = call(&host.store, "settle");
        let failed = host
            .store
            .write(move |db| {
                Ok(receipt
                    .settle(db, &req, &lease)?
                    .ok_or_else(invalid)?
                    .failed)
            })
            .await?;
        assert!(failed);
        assert!(
            tokio::time::timeout(std::time::Duration::from_millis(20), server.accept())
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_conversation_subject_cannot_impersonate_a_workspace_for_other_effects() {
    isolated(async |host, owner, actor| {
        let req = call(&host.store, "reject");
        let actor = actor.to_owned();
        host.store
            .write(move |db| {
                let fake = ProposedAction {
                    workspace_id: format!("session:{}", owner.session_id),
                    tool: "write_file".into(),
                    effect: Effect::FileWrite,
                    targets: Targets::AllInside,
                    high_risk: false,
                    fingerprint: [0; 32],
                };
                let dispatch = Dispatch {
                    public_call: None,
                    key: "unrelated",
                    invocation: &actor,
                    proposal: &fake,
                    arguments: json!({"path":"x"}),
                    target: json!({"workspace_id":null,"path":"x"}),
                    context: json!({"mode":"trusted_local"}),
                    permission_revision: 1,
                    read_only: false,
                    reusable: false,
                };
                assert!(effects::admit(db, &req, &owner, dispatch).is_err());
                assert!(
                    !db.prepare_cached("SELECT 1 FROM zeek_operations")?
                        .exists([])?
                );
                Ok(())
            })
            .await
    })
    .await
}
