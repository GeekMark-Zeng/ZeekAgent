//! Admission reads the user sandbox selection outside the writer. A
//! workspace, server or tool cannot provide a runtime or a mount path.
use super::*;
use crate::{artifacts, configuration, configuration::document, execution};
use zeekagent_containers::{Inputs, Settings};

async fn source(store: &Store, mode: &Value) -> Result<Value> {
    if mode != "isolated" {
        return Ok(Value::Null);
    }
    let source = document::refresh(store, BTreeSet::from([String::new()]), true)
        .await?
        .remove("")
        .ok_or_else(conflict)?;
    Ok(json!({"digest":source.digest,"sandbox":source.doc["settings"]["sandbox"]}))
}

pub(super) async fn inputs(store: &Store, snapshot: &Value) -> Result<Inputs> {
    if snapshot.is_null() {
        return Ok(Inputs {
            schema_version: 1,
            ..Default::default()
        });
    }
    let root = store.directory().to_owned();
    let manifest = snapshot["manifest"].clone();
    tokio::task::spawn_blocking(move || {
        let digest = field(&manifest, "digest")?;
        let size = manifest["byte_length"].as_u64().ok_or_else(forbidden)?;
        let bytes = artifacts::load_blob(&root, digest, size, 64 * 1024 * 1024)?;
        let mut inputs: Inputs = serde_json::from_slice(&bytes)?;
        inputs.directories.sort();
        Ok(inputs)
    })
    .await
    .map_err(|_| Error::unavailable())?
}

/// Directory existence belongs to the approved input snapshot. A live
/// directory created after that snapshot must not satisfy a startup request.
pub(in super::super) async fn selection(
    store: &Store,
    mode: &Value,
    session: &str,
    server: &str,
) -> Result<Value> {
    let mut selected = source(store, mode).await?;
    if selected["sandbox"]["enabled"] != true {
        return Ok(selected);
    }
    let session = session.to_owned();
    let server = server.to_owned();
    let scope = store
        .read(move |db| {
            let workspace = connections::session_workspace(db, &session, true)?;
            let server = active(db, workspace.as_deref(), &server)?;
            let config = &server["connection"];
            if config["transport"] != "stdio" || config["execution_mode"] != "isolated" {
                return Ok(None);
            }
            let cwd = cwd(config)?;
            if cwd == "/workspace" {
                return Ok(Some((workspace, None)));
            }
            let ctx = connections::context(db, &server, &session, &json!({"mode":"isolated"}))?;
            let snapshot = copy(db, &session, workspace.as_deref(), &ctx)?;
            Ok(Some((workspace, Some((cwd, snapshot)))))
        })
        .await?;
    let Some((workspace, directory)) = scope else {
        return Ok(selected);
    };
    refresh(store, workspace.as_deref(), None, "agent").await?;
    if let Some((cwd, snapshot)) = directory {
        let manifest = inputs(store, &snapshot).await?;
        let relative = cwd.strip_prefix("/workspace/").ok_or_else(forbidden)?;
        if !manifest.directories.iter().any(|path| path == relative) {
            return Err(invalid(
                "Choose an existing directory in the isolated MCP snapshot.",
            ));
        }
        selected["directory"] = json!({"cwd":cwd,"snapshot":snapshot});
    }
    Ok(selected)
}

/// A live connection has a read view only. Apply on-disk deltas in memory
/// so an agent override can revoke access without another API request.
pub(super) fn verify_sources(db: &Connection, profile: &Path, body: &Value) -> Result<()> {
    let server = &body["server"];
    let workspace = body["workspace_id"].as_str();
    let mut user = Scope::load(db, profile, None, false)?;
    user.pin_identity()?;
    let raw = user.read("config.yaml")?.ok_or_else(forbidden)?;
    let doc = yaml::parse(&raw)?;
    if json!(Settings::parse(&doc["settings"]["sandbox"]).map_err(|e| failure(e.into()))?)
        != body["container"]["settings"]
    {
        return Err(forbidden());
    }
    let mut scopes = vec![user.clone()];
    let mut source = user;
    let name = field(server, "name")?;
    if let Some(workspace) = workspace {
        let project = Scope::load(db, profile, Some(workspace), true)?;
        scopes.push(project.clone());
        if server["source"]["scope_id"] == workspace {
            source = project;
        } else if super::super::read(&project)?.1.contains_key(name) {
            return Err(forbidden());
        }
    }
    let entry = super::super::read(&source)?
        .1
        .remove(name)
        .ok_or_else(forbidden)?;
    if !entry.enabled || entry.digest(name).map_err(failure)? != server["source"]["digest"] {
        return Err(forbidden());
    }
    let mut current = catalog::load(db, "agent", workspace)?;
    for change in discover(&mut scopes, None, "agent", current.clone())? {
        current.insert(change.id().to_owned(), change);
    }
    let agent = agents::bind(&current, "zeekagent", "main")?;
    if digest(&agent)? != body["container"]["agent"]["digest"] {
        return Err(forbidden());
    }
    Ok(())
}

fn settings(source: &Value) -> Result<Option<Settings>> {
    let value = &source["sandbox"];
    if value.is_null() {
        return Ok(None);
    }
    let selection = Settings::parse(value).map_err(|e| failure(e.into()))?;
    if !selection.enabled {
        return Ok(None);
    }
    selection.image().map_err(|_| unavailable())?;
    Ok(Some(selection))
}

fn copy(db: &Connection, session: &str, workspace: Option<&str>, ctx: &Value) -> Result<Value> {
    let Some(workspace) = workspace else {
        if !ctx["working_copy_id"].is_null() {
            return Err(forbidden());
        }
        return Ok(Value::Null);
    };
    let (id,raw,identity):(String,String,String)=db.prepare_cached(
        "SELECT n.id,n.snapshot_json,w.root_identity FROM zeek_working_copies c
         JOIN zeek_workspaces w ON w.id=c.workspace_id
         JOIN zeek_snapshots n ON n.id=json_extract(c.snapshot_json,'$.base_snapshot_id')
             AND n.workspace_id=w.id
         WHERE c.id=? AND c.session_id=? AND w.id=? AND w.archived_at IS NULL
           AND w.deleted_at IS NULL AND c.status='ready' AND c.capture_job_id IS NULL
           AND w.canonical_root=json_extract(c.snapshot_json,'$.root_path')
           AND EXISTS(SELECT 1 FROM zeek_artifacts a WHERE json_extract(a.snapshot_json,'$.status')='ready'
              AND json_extract(a.snapshot_json,'$.origin.session_id')=c.session_id
              AND json_extract(a.snapshot_json,'$.origin.snapshot_id')=n.id
              AND json_extract(a.snapshot_json,'$.origin.snapshot_role')='manifest'
              AND json_extract(a.snapshot_json,'$.digest')=json_extract(n.snapshot_json,'$.manifest.digest'))",
    )?.query_row(params![ctx["working_copy_id"].as_str(),session,workspace],
        |row|Ok((row.get(0)?,row.get(1)?,row.get(2)?))).optional()?.ok_or_else(conflict)?;
    let snapshot: Value = serde_json::from_str(&raw)?;
    if snapshot["root_identity"] != serde_json::from_str::<Value>(&identity)? {
        return Err(conflict());
    }
    Ok(
        json!({"id":id,"manifest":snapshot["manifest"],"identity":digest(&snapshot["root_identity"])?}),
    )
}

fn agent_limit(
    db: &Connection,
    session: &str,
    workspace: Option<&str>,
    writable: bool,
) -> Result<Value> {
    let agent = configuration::bind_agent(db, workspace, "zeekagent")?;
    if writable {
        let (permission, active): (String, Option<String>) = db.query_row(
            "SELECT permission_level,active_run_id FROM zeek_sessions WHERE id=?",
            [session],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        if permission == "workspace_readonly"
            || agent["definition"]["permission"] == "workspace_readonly"
        {
            return Err(forbidden());
        }
        if let Some(run) = active {
            let raw:String=db.query_row(
                "SELECT c.snapshot_json FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
                 WHERE r.id=? AND r.session_id=?",params![run,session],|row|row.get(0))?;
            let frozen: Value = serde_json::from_str(&raw)?;
            if frozen["agent_binding"] != agent
                || !matches!(
                    frozen["permission_level"].as_str(),
                    Some("workspace_full" | "full")
                )
                || frozen["execution_limit"]["permission_level"] == "workspace_readonly"
                || frozen["historical_boundary"].is_object()
            {
                return Err(forbidden());
            }
        }
    }
    Ok(json!({"id":agent["id"],"version":agent["version"],"digest":digest(&agent)?}))
}

fn plan(
    db: &Connection,
    server: &Value,
    session: &str,
    workspace: Option<&str>,
    ctx: &Value,
    settings: &Settings,
) -> Result<Value> {
    let config = &server["connection"];
    if config["transport"] != "stdio"
        || config["execution_mode"] != "isolated"
        || ctx["mode"] != "isolated"
        || ctx["trusted_host_mcp"] == true
    {
        return Err(forbidden());
    }
    let writable = config["workspace_access"] == "workspace_full";
    let targets = config
        .get("network_targets")
        .cloned()
        .unwrap_or_else(|| json!([]));
    Ok(json!({
        "settings":settings,"image":settings.image().map_err(|e| failure(e.into()))?,
        "agent":agent_limit(db,session,workspace,writable)?,
        "snapshot":copy(db,session,workspace,ctx)?,
        "cwd":cwd(config)?,"read_only":!writable,"network_targets":targets,
        "permission_revision":execution::permission_revision(db,session)?,
        "guard_version":1
    }))
}

pub(in super::super) fn admit(
    db: &Connection,
    server: &Value,
    session: &str,
    workspace: Option<&str>,
    ctx: &Value,
    selected: &Value,
) -> Result<Value> {
    let config = &server["connection"];
    if config["transport"] != "stdio" || config["execution_mode"] != "isolated" {
        return Ok(Value::Null);
    }
    if !db
        .prepare_cached("SELECT 1 FROM zeek_configuration_sources WHERE scope='' AND digest=?")?
        .exists([selected["digest"].as_str()])?
    {
        return Err(conflict());
    }
    if let Some(configured) = settings(selected)? {
        let proposed = plan(db, server, session, workspace, ctx, &configured)?;
        if proposed["cwd"] != "/workspace"
            && selected["directory"]
                != json!({"cwd":proposed["cwd"],"snapshot":proposed["snapshot"]})
        {
            return Err(conflict());
        }
        return Ok(proposed);
    }
    if required(config, workspace) {
        return Err(unavailable());
    }
    Ok(Value::Null)
}

pub(in super::super) fn verify(db: &Connection, payload: &Value) -> Result<()> {
    let target = &payload["container"];
    let config = &payload["server"]["connection"];
    let ctx = &payload["execution_context"];
    let workspace = payload["workspace_id"].as_str();
    if target.is_null() {
        if !ctx["environment_id"].is_null() || required(config, workspace) {
            return Err(forbidden());
        }
        return Ok(());
    }
    let settings = Settings::parse(&target["settings"]).map_err(|e| failure(e.into()))?;
    if !ctx["environment_id"]
        .as_str()
        .is_some_and(|v| v.starts_with("zeek-mcp-env_"))
        || plan(
            db,
            &payload["server"],
            field(payload, "session_id")?,
            workspace,
            ctx,
            &settings,
        )? != *target
    {
        return Err(forbidden());
    }
    Ok(())
}

pub(in super::super) async fn refresh_binding(store: &Store, payload: &Value) -> Result<()> {
    let server = &payload["server"];
    if server["connection"]["transport"] != "stdio"
        || server["connection"]["execution_mode"] != "isolated"
    {
        return Ok(());
    }
    let selected = source(store, &payload["execution_context"]["mode"]).await?;
    if json!(settings(&selected)?) != payload["container"]["settings"] {
        return Err(forbidden());
    }
    if payload["container"].is_object() {
        refresh(store, payload["workspace_id"].as_str(), None, "agent").await?;
    }
    Ok(())
}
