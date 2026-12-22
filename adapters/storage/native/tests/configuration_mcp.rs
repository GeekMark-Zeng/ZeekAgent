//! Isolated MCP declarations use the actual profile and workspace journals.
use serde_json::{Value, json};
use std::{fs, path::Path};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use zeekagent_models::client::Cancellation;
use zeekagent_storage::{Call, Reply, RequestKey, Result, Store, configuration, conversations};
use zeekagent_storage::{effects, execution, providers};

async fn provider(store: &Store, base_url: &str) -> Result<()> {
    let mut req = Call::new("createProvider");
    req.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
        "name":"fixture","protocol":"openai_chat","base_url":base_url,
        "model_profiles":[{"name":"test","vision":false,"tool_calling":true,"structured_output":false,
            "context_window_tokens":32000,"max_output_tokens":4096}] }});
    let key = RequestKey::new("POST", "/providers", "create", &req)?;
    providers::dispatch(store, req, Some(key)).await?;
    Ok(())
}

async fn session(store: &Store, workspace: Option<&str>) -> Result<String> {
    provider(store, "http://127.0.0.1:1/v1").await?;
    let mut req = Call::new("createSessionFromMessage");
    req.body = json!({"workspace_id":workspace,"execution_mode":"trusted_local","permission_level":"workspace_full",
        "model_ref":"fixture/test","harness_mode":"standard","input":{"content_blocks":[{"type":"text",
        "text":"Inspect."}],"selected_skill_ids":[],"mentioned_agents":[]}});
    let key = RequestKey::new("POST", "/sessions", "turn", &req)?;
    let (req, key) = conversations::refresh_for_admission(store, req, key)
        .await?
        .unwrap();
    let reply = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    let run = reply.body["run"]["run_id"].as_str().unwrap().to_string();
    store
        .read(move |db| {
            Ok(
                db.query_row("SELECT session_id FROM zeek_runs WHERE id=?", [run], |r| {
                    r.get(0)
                })?,
            )
        })
        .await
}
fn rpc(store: &Store, op: &str) -> Call {
    let mut req = Call::new(op);
    req.epoch = store.epoch().into();
    req
}
async fn connect(store: &Store, server: &Value, sid: &str, key: &str) -> Result<Value> {
    let mut req = rpc(store, "createMcpConnection");
    req.path.insert("server_id".into(), id(server).into());
    req.body = json!({"session_id":sid,"execution_context":{"mode":"trusted_local"}});
    let token = RequestKey::new(
        "POST",
        &format!("/mcp-servers/{}/connections", id(server)),
        key,
        &req,
    )?;
    Ok(configuration::dispatch(store, req, Some(token)).await?.body)
}
async fn run(store: &Store) -> Result<Value> {
    let req = rpc(store, "worker");
    let lease = store
        .write(move |db| execution::claim_job(db, &req, "mcp_test", &["mcp_connection"]))
        .await?
        .unwrap();
    let job = lease.job_id.clone();
    configuration::mcp_job(store, rpc(store, "worker"), lease, &Cancellation::new()).await?;
    store
        .read(move |db| {
            let data: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [job],
                |row| row.get(0),
            )?;
            Ok(serde_json::from_str(&data)?)
        })
        .await
}
async fn decide(store: &Store, job: &Value, decision: &str) -> Result<Value> {
    let mut get = rpc(store, "getApproval");
    get.path.insert(
        "approval_id".into(),
        job["approval_ids"][0].as_str().unwrap().into(),
    );
    let doc = store.read(move |db| effects::handle(db, &get)).await?.body;
    assert_eq!(doc["job_id"], job["id"]);
    assert_eq!(doc["allowed_grant_scopes"], json!(["none"]));
    let mut reply = rpc(store, "decideApproval");
    reply.path.insert("approval_id".into(), id(&doc).into());
    reply.version = Some(1);
    reply.body = json!({"decision":decision,"expected_version":1,"action_digest":doc["action_digest"],
        "grant_scope":"none"});
    Ok(store
        .write(move |db| effects::handle(db, &reply))
        .await?
        .body)
}
async fn incoming(listener: &TcpListener) -> (BufReader<tokio::net::TcpStream>, Value) {
    let (socket, _) = listener.accept().await.unwrap();
    let mut stream = BufReader::new(socket);
    let mut length = None;
    loop {
        let mut line = String::new();
        assert_ne!(stream.read_line(&mut line).await.unwrap(), 0);
        if line == "\r\n" {
            break;
        }
        if let Some(v) = line.to_lowercase().strip_prefix("content-length:") {
            length = Some(v.trim().parse::<usize>().unwrap());
        }
    }
    let mut buf = vec![0; length.unwrap()];
    stream.read_exact(&mut buf).await.unwrap();
    let body: Value = serde_json::from_slice(&buf).unwrap();
    (stream, body)
}
async fn simulate(listener: TcpListener, additional: &[&str]) {
    let first = [
        "server/discover",
        "initialize",
        "notifications/initialized",
        "tools/list",
    ];
    for &method in first.iter().chain(additional) {
        let (mut stream, body) = incoming(&listener).await;
        assert_eq!(body["method"], method);
        let (status,payload)=match method{
            "server/discover"=>("200 OK",json!({"jsonrpc":"2.0","id":body["id"],"error":{"code":-32601,"message":"Method not found"}}).to_string()),
            "initialize"=>("200 OK",json!({"jsonrpc":"2.0","id":body["id"],"result":{
                "capabilities":{"tools":{}},"protocolVersion":"2025-06-18","serverInfo":{"name":"test","version":"1"}}}).to_string()),
            "tools/list"=>("200 OK",json!({"jsonrpc":"2.0","id":body["id"],"result":{"tools":[
                {"name":"ping","description":"Health","inputSchema":{"type":"object","properties":{}}}]}}).to_string()),
            "tools/call"=>{
                assert_eq!(body["params"],json!({"name":"ping","arguments":{}}));
                ("200 OK",json!({"jsonrpc":"2.0","id":body["id"],"result":{"content":[
                    {"type":"text","text":"pong"}]}}).to_string())
            }
            _=>("202 Accepted",String::new()),
        };
        let headers = format!(
            "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
            payload.len()
        );
        stream.write_all(headers.as_bytes()).await.unwrap();
        stream.write_all(payload.as_bytes()).await.unwrap();
        stream.flush().await.unwrap();
    }
}

#[tokio::test]
async fn live_approval_precedes_http_and_discovery_still_requires_catalog_approval() {
    isolated(async |store, _| {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let mut config = http();
        config["url"] = json!(format!("http://{}/mcp", listener.local_addr().unwrap()));
        let server = create(store, "sample", None, config).await?;
        let sid = session(store, None).await?;
        let reservation = connect(store, &server, &sid, "first").await?;
        assert_eq!(connect(store, &server, &sid, "second").await?, reservation);
        let job = run(store).await?;
        assert_eq!(job["status"], "waiting_approval", "{job}");
        assert!(
            tokio::time::timeout(std::time::Duration::from_millis(20), listener.accept())
                .await
                .is_err()
        );
        assert_eq!(decide(store, &job, "approve").await?["resume_queued"], true);
        let responder = tokio::spawn(simulate(listener, &[]));
        let job = tokio::time::timeout(std::time::Duration::from_secs(5), run(store))
            .await
            .unwrap()?;
        assert_eq!(job["status"], "succeeded", "{job}");
        assert_eq!(job["result"]["status"], "ready");
        assert_eq!(job["result"]["connection_id"], reservation["id"]);
        responder.await.unwrap();
        let page = by_id(store, "listMcpTools", &server, Value::Null).await?;
        let tool = &page.body["items"][0];
        assert_eq!(tool["enabled"], false);
        assert!(
            store
                .read(|db| configuration::bind_mcp(db, None, "sample", "ping"))
                .await
                .is_err()
        );
        for current in [false, true] {
            let digest = if current {
                tool["catalog_digest"].clone()
            } else {
                json!(format!("sha256:{}", "1".repeat(64)))
            };
            let mut req = rpc(store, "patchMcpTool");
            req.path.insert("tool_id".into(), id(tool).into());
            req.body = json!({"enabled":true,"catalog_digest":digest});
            req.version = Some(1);
            let changed = configuration::dispatch(store, req, None).await;
            if current {
                assert_eq!(changed?.body["catalog_approved"], true)
            } else {
                assert_eq!(changed.unwrap_err().status, 409)
            }
        }
        let active = store
            .read(|db| configuration::bind_mcp(db, None, "sample", "ping"))
            .await?;
        assert_eq!(active["server"]["id"], server["id"]);
        assert_eq!(active["tool"]["id"], tool["id"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn wrong_session_scope_is_rejected_before_enqueuing_any_job() {
    isolated(async |store, root| {
        let ws = workspace(store, &root.join("project")).await?;
        let server = create(store, "sample", Some(&ws), http()).await?;
        let sid = session(store, None).await?;
        assert_eq!(
            connect(store, &server, &sid, "wrong")
                .await
                .unwrap_err()
                .status,
            403
        );
        assert!(
            !store
                .read(|db| execution::job_ready(db, &["mcp_connection"]))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn closing_a_queued_connection_withdraws_approval_before_resume() {
    isolated(async |store, _| {
        let server = create(store, "sample", None, http()).await?;
        let sid = session(store, None).await?;
        let reservation = connect(store, &server, &sid, "request").await?;
        let job = run(store).await?;
        assert_eq!(job["status"], "waiting_approval");
        let mut req = rpc(store, "closeMcpConnection");
        req.path.insert("server_id".into(), id(&server).into());
        req.query.insert("session_id".into(), sid);
        req.version = reservation["version"].as_i64();
        assert_eq!(configuration::dispatch(store, req, None).await?.status, 204);
        assert!(decide(store, &job, "approve").await.is_err());
        assert!(
            !store
                .read(|db| execution::job_ready(db, &["mcp_connection"]))
                .await?
        );
        Ok(())
    })
    .await
}

async fn isolated(f: impl AsyncFnOnce(&Store, &Path) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    configuration::startup(&store).await.unwrap();
    let result = f(&store, temp.path()).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}
fn id(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}
async fn workspace(store: &Store, root: &Path) -> Result<String> {
    fs::create_dir_all(root.join(".zeek")).unwrap();
    let mut req = Call::new("createWorkspace");
    req.body = json!({"root_path":root});
    let key = RequestKey::new(
        "POST",
        "/workspaces",
        root.file_name().unwrap().to_str().unwrap(),
        &req,
    )?;
    let item = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    Ok(id(&item.body).into())
}
async fn create(store: &Store, name: &str, owner: Option<&str>, server: Value) -> Result<Value> {
    let mut req = Call::new("createMcpServer");
    let target = if let Some(owner) = owner {
        json!({"scope":"workspace","workspace_id":owner})
    } else {
        json!({"scope":"user"})
    };
    req.body = json!({"name":name,"connection":server,"enabled":true,"write_scope":target});
    let key = RequestKey::new(
        "POST",
        "/mcp-servers",
        &format!("{name}-{}", owner.unwrap_or_default()),
        &req,
    )?;
    let item = configuration::dispatch(store, req, Some(key)).await?;
    assert_eq!(item.status, 201);
    Ok(item.body)
}
fn http() -> Value {
    json!({"transport":"streamable_http","url":"https://example.test/mcp","auth":{"type":"none"}})
}

async fn ready_workspace(store: &Store, root: &Path) -> Result<String> {
    let workspace = workspace(store, &root.join("workspace")).await?;
    let sid = session(store, Some(&workspace)).await?;
    finish_capture(store, sid).await
}

async fn finish_capture(store: &Store, sid: String) -> Result<String> {
    use sha2::{Digest, Sha256};
    let req = rpc(store, "capture");
    let (task, target) = store
        .write(move |db| {
            let task = execution::claim_job(db, &req, "capture", &["working_copy"])?.unwrap();
            let target = execution::copy_target(db, &req, &task)?;
            Ok((task, target))
        })
        .await?;
    let manifest = json!({"schema_version":1,"directories":[],"files":[]});
    let hash = format!(
        "sha256:{}",
        hex::encode(Sha256::digest(serde_json::to_vec(&manifest)?))
    );
    let empty = execution::prepare_copy(store, target, manifest, &hash)?.finish()?;
    let req = rpc(store, "captured");
    store
        .write(move |db| execution::complete_copy(db, &req, &task, &empty))
        .await?;
    Ok(sid)
}

async fn claimed(store: &Store) -> Result<execution::Lease> {
    let req = rpc(store, "claim");
    store
        .write(move |db| execution::claim(db, &req, "workspace-agent", execution::Limits::new(5)))
        .await?
        .ok_or_else(zeekagent_storage::Error::missing)
}

#[cfg(windows)]
#[tokio::test]
async fn session_authorization_owns_a_real_readonly_mcp_process_until_close() {
    use std::path::PathBuf;
    use zeekagent_sandbox::{Sandbox, Toolchain};
    isolated(async|store,root|{
        let broker=Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../../resources/vendor/mxc/win32-x86_64/wxc-exec.exe").canonicalize().unwrap();
        let node=PathBuf::from(std::env::var_os("ProgramFiles").unwrap()).join("nodejs");
        let runtime=Sandbox::probe(&broker,[Toolchain{name:"node".into(),executable:node.join("node.exe"),
            installation:Some(node)}]).unwrap();
        configuration::install_mcp_sandbox(store,runtime)?;
        let sid=ready_workspace(store,root).await?;
        let server=create(store,"stdio",None,json!({
            "transport":"stdio","command":"node","execution_mode":"trusted_local",
            "args":["-e",r#"
                const lines=require('readline').createInterface({input:process.stdin});
                const fs=require('fs');
                lines.on('line', input=>{
                    const n=JSON.parse(input);
                    if(!n.id)return;
                    if(n.method==='server/discover'){
                        console.log(JSON.stringify({jsonrpc:'2.0',id:n.id,error:{code:-32601,message:'Method not found'}}));
                        return;
                    }
                    let denied=false;
                    try{fs.writeFileSync('unexpected','not allowed');}catch{denied=true;}
                    const result=n.method==='initialize'?{
                        protocolVersion:'2025-06-18',capabilities:{tools:{}},serverInfo:{name:'worker',version:'1'}
                    }:{tools:[{name:denied?'contained':'uncontained',inputSchema:{type:'object'}}]};
                    console.log(JSON.stringify({jsonrpc:'2.0',id:n.id,result}));
                });
            "#]})).await?;
        connect(store,&server,&sid,"new-stdio").await?;
        let approval=run(store).await?;
        assert_eq!(approval["status"],"waiting_approval","{approval}");
        decide(store,&approval,"approve").await?;
        let result=tokio::time::timeout(std::time::Duration::from_secs(15),run(store)).await.unwrap()?;
        assert_eq!(result["status"],"succeeded","{result}");
        let tools=by_id(store,"listMcpTools",&server,Value::Null).await?.body;
        assert_eq!(tools["items"][0]["name"],"contained");
        assert!(!root.join("workspace/unexpected").exists());
        let current=by_id(store,"listMcpConnections",&server,Value::Null).await?.body;
        let mut req=rpc(store,"closeMcpConnection");
        req.query.insert("session_id".into(),sid);
        req.path.insert("server_id".into(),id(&server).into());
        req.version=current["items"][0]["version"].as_i64();
        assert_eq!(configuration::dispatch(store,req,None).await?.status,204);
        let after=by_id(store,"listMcpConnections",&server,Value::Null).await?.body;
        assert_eq!(after["items"][0]["status"],"disconnected");
        Ok(())
    }).await
}

fn admit(
    db: &zeekagent_storage::rusqlite::Connection,
    req: &Call,
    lease: &execution::Lease,
    invocation: &str,
    item: &configuration::McpInvocation,
) -> Result<effects::Admission> {
    effects::admit(
        db,
        req,
        lease,
        effects::Dispatch {
            public_call: None,
            key: "call-ping",
            invocation,
            proposal: &item.proposal,
            arguments: item.arguments.clone(),
            target: item.target.clone(),
            context: item.context.clone(),
            permission_revision: item.permission_revision,
            read_only: item.read_only,
            reusable: item.reusable,
        },
    )
}

async fn enable_ping(
    store: &Store,
    sid: &str,
    methods: &'static [&'static str],
) -> Result<(String, Value, tokio::task::JoinHandle<()>)> {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut config = http();
    config["url"] = json!(format!("http://{}/mcp", listener.local_addr().unwrap()));
    let server = create(store, "sample", None, config).await?;
    connect(store, &server, sid, "first").await?;
    let opening = run(store).await?;
    decide(store, &opening, "approve").await?;
    let responder = tokio::spawn(simulate(listener, methods));
    assert_eq!(run(store).await?["status"], "succeeded");
    let page = by_id(store, "listMcpTools", &server, Value::Null).await?;
    let tool = &page.body["items"][0];
    let name = id(tool).to_string();
    let mut enable = rpc(store, "patchMcpTool");
    enable.path.insert("tool_id".into(), name.clone());
    enable.body = json!({"enabled":true,"catalog_digest":tool["catalog_digest"]});
    enable.version = Some(1);
    configuration::dispatch(store, enable, None).await?;
    Ok((name, opening, responder))
}

#[tokio::test]
async fn workspace_tool_requires_a_second_distinct_approval_before_a_single_invocation() {
    isolated(async|store,root|{
        let sid=ready_workspace(store,root).await?;
        let (name,opening,responder)=enable_ping(store,&sid,&["tools/list","tools/call"]).await?;
        let lease=claimed(store).await?;
        let req=rpc(store,"request");
        let (actor,approval,item)=store.write(move|db|{
            let ext=configuration::mcp_extensions(db,&lease)?;
            let surface=zeekagent_tools::Surface::new(zeekagent_tools::Mode::Standard,
                Default::default(),Default::default()).with_extensions(&ext,&[name.clone()].into());
            assert!(surface.offered().iter().any(|tool|tool.name==name));
            let prepared=configuration::prepare_mcp(db,&lease,&name,&json!({}))?;
            execution::save_checkpoint(db,&req,&lease,json!({"format":"zeekagent.runtime.v1","next":"approval"}))?;
            let actor=execution::begin_invocation(db,&req,&lease,
                &execution::InvocationSpec::main("worker","fixture/test"))?.snapshot["id"].as_str().unwrap().to_owned();
            let effects::Admission::Waiting(approval)=admit(db,&req,&lease,&actor,&prepared)? else{panic!()};
            execution::apply(db,&req,&lease,execution::Action::WaitApproval{approval_ids:vec![approval.clone()]})?;
            let mut get=Call::new("getApproval");
            get.path.insert("approval_id".into(),approval);
            Ok((actor,effects::handle(db,&get)?.body,prepared))
        }).await?;
        assert_eq!(approval["target"]["tool_name"],"ping");
        assert_ne!(approval["id"],opening["approval_ids"][0]);
        let mut response=rpc(store,"decideApproval");
        response.path.insert("approval_id".into(),id(&approval).into());
        response.version=Some(1);
        response.body=json!({"decision":"approve","expected_version":1,"action_digest":approval["action_digest"]});
        store.write(move|db|effects::handle(db,&response)).await?;
        let lease=claimed(store).await?;
        let req=rpc(store,"invoke");
        let (permit,lease,item)=store.write(move|db|{
            let effects::Admission::Granted(permit)=admit(db,&req,&lease,&actor,&item)? else{panic!()};
            Ok((permit,lease,item))
        }).await?;
        let operation=permit.operation.clone();
        let call=rpc(store,"dispatch");
        let stop=Cancellation::new();
        let work=configuration::invoke_mcp(store,&call,&lease,item,permit.grant,&stop);
        fn requires_send<T:Send>(_:&T){}
        requires_send(&work);
        let answer=tokio::time::timeout(std::time::Duration::from_secs(5),work).await.unwrap()?;
        assert_eq!(answer["content"][0]["text"],"pong");
        responder.await.unwrap();
        let req=rpc(store,"result");
        store.write(move|db|effects::settle(db,&req,effects::Owner::Run(&lease),id(&operation),
            effects::Outcome::Succeeded,json!({"kind":"mcp_call","status":"ok"}))).await?;
        Ok(())
    }).await
}
async fn by_id(store: &Store, op: &str, server: &Value, body: Value) -> Result<Reply> {
    let mut req = Call::new(op);
    req.path.insert("server_id".into(), id(server).into());
    req.body = body;
    req.version = server["version"].as_i64();
    configuration::dispatch(store, req, None).await
}
async fn list(store: &Store, owner: Option<&str>) -> Result<Vec<Value>> {
    let mut req = Call::new("listMcpServers");
    if let Some(owner) = owner {
        req.query.insert("workspace_id".into(), owner.into());
    }
    Ok(
        configuration::dispatch(store, req, None).await?.body["items"]
            .as_array()
            .unwrap()
            .clone(),
    )
}

#[tokio::test]
async fn rename_preserves_identity_and_other_entries_on_disk() {
    isolated(async |store, root| {
        let first = create(store, "first", None, http()).await?;
        let other = create(store, "other", None, http()).await?;
        let next = by_id(
            store,
            "patchMcpServer",
            &first,
            json!({"name":"renamed","enabled":false}),
        )
        .await?
        .body;
        assert_eq!(id(&first), id(&next));
        assert_eq!(next["enabled"], false);
        assert_eq!(
            by_id(store, "deleteMcpServer", &first, Value::Null)
                .await
                .unwrap_err()
                .status,
            412
        );
        assert_eq!(
            by_id(store, "getMcpServer", &next, Value::Null).await?.body,
            next
        );
        assert_eq!(
            by_id(store, "deleteMcpServer", &next, Value::Null)
                .await?
                .status,
            204
        );
        let rows = list(store, None).await?;
        assert_eq!(rows, vec![other]);
        let disk = fs::read(root.join("profile/mcp.json")).unwrap();
        assert_eq!(zeekagent_mcp::parse(Some(&disk)).unwrap().len(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn disabled_workspace_shadow_never_authorizes_the_user_server() {
    isolated(async |store, root| {
        let user = create(store, "shared", None, http()).await?;
        let path = root.join("project");
        let ws = workspace(store, &path).await?;
        fs::write(
            path.join(".zeek/mcp.json"),
            br#"{"mcpServers":{"shared":{"url":"https://example.test/local"}}}"#,
        )
        .unwrap();
        let rows = list(store, Some(&ws)).await?;
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0]["enabled"], false);
        assert_eq!(rows[0]["source"]["scope_id"], ws);
        assert_ne!(id(&rows[0]), id(&user));
        assert_eq!(list(store, None).await?, vec![user.clone()]);
        let hidden = store
            .read(move |db| configuration::bind_mcp(db, Some(&ws), id(&user), "example"))
            .await;
        assert_eq!(hidden.unwrap_err().status, 404);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn foreign_server_id_in_another_file_cannot_replace_or_shadow_the_owner() {
    isolated(async |store, root| {
        let primary = root.join("project-1");
        let secondary = root.join("project-2");
        let one = workspace(store, &primary).await?;
        let two = workspace(store, &secondary).await?;
        let source = create(store, "sample", Some(&one), http()).await?;
        fs::copy(
            primary.join(".zeek/mcp.json"),
            secondary.join(".zeek/mcp.json"),
        )
        .unwrap();
        assert_eq!(list(store, Some(&two)).await.unwrap_err().status, 409);
        assert_eq!(list(store, Some(&one)).await?, vec![source]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn invalid_external_declaration_aborts_publication_without_touching_the_file() {
    isolated(async |store, root| {
        let path = root.join("profile/mcp.json");
        let source = br#"{"mcpServers":{"a":{"url":"https://one","url":"https://two"}}}"#;
        fs::write(&path, source).unwrap();
        assert_eq!(
            create(store, "another", None, http())
                .await
                .unwrap_err()
                .status,
            422
        );
        assert_eq!(fs::read(path).unwrap(), source);
        Ok(())
    })
    .await
}

#[path = "configuration_mcp/managed.rs"]
mod managed;
