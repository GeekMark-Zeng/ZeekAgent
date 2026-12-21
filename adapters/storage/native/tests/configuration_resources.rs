//! Isolated user and project layers. No ambient user account is scanned.
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
};
use zeekagent_storage::{Call, Reply, RequestKey, Result, Store, configuration, conversations};

async fn isolated(f: impl AsyncFnOnce(&Store, &Path) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    configuration::startup(&store).await.unwrap();
    let result = f(&store, temp.path()).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}
async fn workspace(store: &Store, path: &Path) -> Result<String> {
    fs::create_dir_all(path.join(".zeek/agents")).unwrap();
    let mut req = Call::new("createWorkspace");
    req.body = json!({"root_path":path});
    let key = RequestKey::new("POST", "/workspaces", "workspace", &req)?;
    let created = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    Ok(id(&created.body).to_owned())
}
fn id(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}
fn file(value: &Value) -> PathBuf {
    value["source"]["path"].as_str().unwrap().into()
}
async fn list(store: &Store, kind: &str, owner: Option<&str>) -> Result<Vec<Value>> {
    let mut req = Call::new(kind);
    if let Some(owner) = owner {
        req.query.insert("workspace_id".into(), owner.to_string());
    }
    let page = configuration::dispatch(store, req, None).await?;
    Ok(page.body["items"].as_array().unwrap().clone())
}
async fn create(store: &Store, kind: &str, key: &str, definition: Value) -> Result<Reply> {
    let mut req = Call::new(kind);
    req.body = json!({"definition":definition,"write_scope":{"scope":"user"}});
    let token = RequestKey::new("POST", kind, key, &req)?;
    configuration::dispatch(store, req, Some(token)).await
}
async fn mutate(store: &Store, kind: &str, old: &Value, body: Value) -> Result<Reply> {
    let mut req = Call::new(kind);
    req.path.insert(
        if kind.ends_with("Agent") {
            "agent_id"
        } else {
            "skill_id"
        }
        .into(),
        id(old).into(),
    );
    req.version = old["version"].as_i64();
    req.body = body;
    configuration::dispatch(store, req, None).await
}
fn agent() -> Value {
    json!({"type":"sub","name":"inspect","description":"Inspect.","system_prompt":"Read only.",
        "permission":"workspace_readonly","tools":["read_file","not_available"]})
}
fn skill() -> Value {
    json!({"name":"inspect","description":"Inspect.","body":"\nKeep verbatim.\n",
        "allowed_tools":["read_file","Bash(git status:*)",r"Read(C:\docs)"]})
}

#[tokio::test]
async fn builtin_agent_may_be_disabled_but_not_rewritten() {
    isolated(async |store, _| {
        let items = list(store, "listAgents", None).await?;
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["definition"]["name"], "zeekagent");
        assert_eq!(
            mutate(store, "deleteAgent", &items[0], Value::Null)
                .await
                .unwrap_err()
                .status,
            403
        );
        let disabled = mutate(store, "patchAgent", &items[0], json!({"enabled":false})).await?;
        assert_eq!(disabled.body["enabled"], false);
        assert_eq!(
            store
                .read(|db| configuration::bind_agent(db, None, "zeekagent"))
                .await
                .unwrap_err()
                .status,
            403
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn declared_omission_and_explicit_empty_agent_tool_list_are_distinct() {
    isolated(async |store, _| {
        let mut value = json!({"type":"main","name":"zeekagent","extends":"builtin"});
        let first = create(store, "createAgent", "agent", value.clone()).await?;
        assert!(
            first.body["effective_tools"]
                .as_array()
                .unwrap()
                .iter()
                .any(|t| t == "read_file")
        );
        assert!(first.body["definition"].get("tools").is_none());
        value["tools"] = json!([]);
        let changed = mutate(
            store,
            "patchAgent",
            &first.body,
            json!({"definition":value}),
        )
        .await?;
        assert_eq!(changed.body["effective_tools"], json!([]));
        let active = store
            .read(|db| configuration::bind_agent(db, None, "zeekagent"))
            .await?;
        assert_eq!(active["sources"].as_array().unwrap().len(), 2);
        assert_eq!(active["definition"]["tools"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn workspace_template_replaces_lower_tools_and_delete_reveals_the_user_source() {
    isolated(async |store, root| {
        let project = root.join("ws");
        let owner = workspace(store, &project).await?;
        let first = create(store, "createAgent", "agent", agent()).await?;
        assert_eq!(first.body["effective_tools"], json!(["read_file"]));
        assert_eq!(
            first.body["diagnostics"][0]["details"]["tools"],
            json!(["not_available"])
        );
        let mut local = agent();
        local["tools"] = json!([]);
        fs::write(project.join(".zeek/agents/custom.yaml"), local.to_string()).unwrap();
        let page = list(store, "listAgents", Some(&owner)).await?;
        let target = page
            .iter()
            .find(|x| x["definition"]["name"] == "inspect")
            .unwrap();
        assert_eq!(target["effective_tools"], json!([]));
        assert_eq!(target["source"]["scope_id"], owner);
        assert_eq!(
            mutate(store, "deleteAgent", target, Value::Null)
                .await?
                .status,
            204
        );
        let available = list(store, "listAgents", Some(&owner)).await?;
        assert!(available.contains(&first.body));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_disabled_agent_stays_disabled_after_an_invalid_external_source_is_repaired() {
    isolated(async |store, _| {
        let original = create(store, "createAgent", "agent", agent()).await?;
        let path = file(&original.body);
        let bytes = fs::read(&path).unwrap();
        let toggled = mutate(
            store,
            "patchAgent",
            &original.body,
            json!({"enabled":false}),
        )
        .await?;
        assert_eq!(fs::read(&path).unwrap(), bytes);
        fs::write(&path, "invalid: document").unwrap();
        let broken = mutate(store, "getAgent", &original.body, Value::Null).await?;
        assert_eq!(
            broken.body["diagnostics"][0]["code"],
            "invalid_agent_source"
        );
        assert!(broken.version > toggled.version);
        let repaired = mutate(
            store,
            "patchAgent",
            &broken.body,
            json!({"definition":agent()}),
        )
        .await?;
        assert_eq!(repaired.body["enabled"], false);
        assert_eq!(
            create(store, "createAgent", "agent", agent()).await?,
            original
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_sub_template_cannot_gain_delegation_through_configuration() {
    isolated(async |store, _| {
        let mut value = agent();
        value["delegation"] = json!({"enabled":true});
        assert_eq!(
            create(store, "createAgent", "blocked", value)
                .await
                .unwrap_err()
                .status,
            422
        );
        assert!(!store.directory().join("agents").exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn standard_skill_frontmatter_roundtrips_and_deletion_preserves_assets() {
    isolated(async |store, _| {
        let created = create(store, "createSkill", "skill", skill()).await?;
        let path = file(&created.body);
        let raw = fs::read_to_string(&path).unwrap();
        assert!(raw.contains("allowed-tools:"));
        assert!(raw.ends_with("\nKeep verbatim.\n"));
        assert_eq!(
            created.body["diagnostics"][0]["code"],
            "skill_tools_are_not_grants"
        );
        let fetched = mutate(store, "getSkill", &created.body, Value::Null).await?;
        assert_eq!(fetched.body, created.body);
        let folder = path.parent().unwrap();
        fs::write(folder.join("asset.bin"), [255u8, 2, 3]).unwrap();
        let latest = mutate(store, "getSkill", &created.body, Value::Null).await?;
        assert_eq!(latest.body["resource_paths"], json!(["asset.bin"]));
        assert_eq!(
            mutate(store, "deleteSkill", &created.body, Value::Null)
                .await
                .unwrap_err()
                .status,
            412
        );
        assert_eq!(
            mutate(store, "deleteSkill", &latest.body, Value::Null)
                .await?
                .status,
            204
        );
        assert!(!folder.exists());
        let archive = store
            .directory()
            .join("skills/.trash")
            .read_dir()
            .unwrap()
            .next()
            .unwrap()
            .unwrap()
            .path();
        assert_eq!(fs::read(archive.join("asset.bin")).unwrap(), [255u8, 2, 3]);
        assert_eq!(
            mutate(store, "getSkill", &created.body, Value::Null)
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn invalid_workspace_skill_reserves_its_name_only_for_that_workspace() {
    isolated(async |store, root| {
        let personal = create(store, "createSkill", "skill", skill()).await?;
        let project = root.join("ws");
        let owner = workspace(store, &project).await?;
        let folder = project.join(".zeek/skills/inspect");
        fs::create_dir_all(&folder).unwrap();
        fs::write(folder.join("SKILL.md"), "not frontmatter").unwrap();
        let blocked = list(store, "listSkills", Some(&owner)).await?;
        assert!(!blocked.iter().any(|r| r["definition"]["name"] == "inspect"));
        assert_eq!(
            mutate(store, "getSkill", &personal.body, Value::Null)
                .await?
                .body,
            personal.body
        );
        let other = list(store, "listSkills", None).await?;
        assert!(other.contains(&personal.body));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn shared_skill_content_is_read_only_and_managed_overrides_are_explicit() {
    isolated(async |store, _| {
        let folder = store.directory().join("home/.agents/skills/inspect");
        fs::create_dir_all(&folder).unwrap();
        let content = "---\nname: inspect\ndescription: Common\n---\nRead only.\n";
        fs::write(folder.join("SKILL.md"), content).unwrap();
        let items = list(store, "listSkills", None).await?;
        let shared = items
            .iter()
            .find(|v| v["definition"]["name"] == "inspect")
            .unwrap();
        assert_eq!(shared["source"]["scope"], "user_common");
        assert_eq!(
            mutate(store, "patchSkill", shared, json!({"definition":skill()}))
                .await
                .unwrap_err()
                .status,
            403
        );
        create(store, "createSkill", "skill", skill()).await?;
        let selected = list(store, "listSkills", None).await?;
        let item = selected
            .iter()
            .find(|v| v["definition"]["name"] == "inspect")
            .unwrap();
        assert_eq!(item["source"]["scope"], "user_zeek");
        assert_eq!(item["overridden_sources"][0], shared["source"]);
        assert_eq!(
            fs::read_to_string(folder.join("SKILL.md")).unwrap(),
            content
        );
        Ok(())
    })
    .await
}

async fn catalog(store: &Store, kind: &str, cursor: Option<&str>) -> Result<Value> {
    let mut req = Call::new("getCatalog");
    req.path.insert("kind".into(), kind.into());
    req.query.insert("limit".into(), "1".into());
    if let Some(value) = cursor {
        req.query.insert("cursor".into(), value.into());
    }
    Ok(configuration::dispatch(store, req, None).await?.body)
}

#[tokio::test]
async fn catalog_pages_pin_resource_revisions_and_do_not_expose_another_kind() {
    isolated(async |store, _| {
        create(store, "createSkill", "first", skill()).await?;
        let mut second = skill();
        second["name"] = json!("zebra");
        let row = create(store, "createSkill", "second", second).await?.body;
        let first = catalog(store, "skills", None).await?;
        assert_eq!(first["items"][0]["name"], "inspect");
        assert_eq!(first["items"][0]["available"], true);
        let next = first["next_cursor"].as_str().unwrap();
        mutate(store, "patchSkill", &row, json!({"enabled":false})).await?;
        let pinned = catalog(store, "skills", Some(next)).await?;
        assert_eq!(pinned["items"][0]["name"], "zebra");
        assert_eq!(pinned["items"][0]["available"], true);
        assert!(catalog(store, "agents", Some(next)).await.is_err());
        let live = catalog(store, "skills", None).await?;
        let latest = catalog(store, "skills", live["next_cursor"].as_str()).await?;
        assert_eq!(latest["items"][0]["available"], false);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn command_catalog_is_available_without_a_model_and_cannot_be_used_for_a_missing_session() {
    isolated(async |store, _| {
        let result = catalog(store, "commands", None).await?;
        assert!(id(&result["items"][0]).starts_with("command:"));
        let mut req = Call::new("getCatalog");
        req.path.insert("kind".into(), "commands".into());
        req.query.insert("session_id".into(), "gone".into());
        assert_eq!(
            configuration::dispatch(store, req, None)
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await
}
