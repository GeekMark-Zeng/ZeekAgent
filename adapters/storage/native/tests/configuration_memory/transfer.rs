use super::*;
use zeekagent_models::client::Cancellation;
use zeekagent_storage::artifacts;

async fn submit(
    store: &Arc<Store>,
    ws: &Value,
    key: &str,
    selection: &[&str],
    artifact: Option<&str>,
    rename: bool,
) -> Result<String> {
    let mut req = call(
        store,
        if artifact.is_none() {
            "exportWorkspace"
        } else {
            "importWorkspace"
        },
    );
    req.path.insert("workspace_id".into(), id(ws).into());
    req.body = json!({"selection":selection});
    if let Some(id) = artifact {
        req.body["source_ref"] = json!({"kind":"artifact","artifact_id":id});
        req.body["conflict_policy"] = json!(if rename { "rename" } else { "reject" });
    }
    let key = RequestKey::new("POST", &req.operation, key, &req)?;
    let item = conversations::transfer(store, req, key).await?.body;
    Ok(item["job_id"].as_str().unwrap().into())
}

async fn process(store: &Arc<Store>, id: String) -> Result<Value> {
    let req = call(store, "claim");
    let lease = store
        .write(move |db| {
            execution::claim_job(
                db,
                &req,
                "transfer",
                &["workspace_export", "workspace_import"],
            )
        })
        .await?
        .unwrap();
    assert_eq!(lease.job_id, id);
    conversations::run_job(store, call(store, "apply"), lease, &Cancellation::new()).await?;
    store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [id],
                |row| row.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        })
        .await
}

async fn backup(store: &Arc<Store>, ws: &Value, selection: &[&str]) -> Result<String> {
    let job = submit(store, ws, "export", selection, None, false).await?;
    let result = process(store, job).await?;
    assert_eq!(result["status"], "succeeded", "{result}");
    Ok(result["result"]["artifact_id"].as_str().unwrap().into())
}

async fn items(store: &Arc<Store>, ws: &Value, key: &str) -> Result<Vec<Value>> {
    let mut req = call(store, key);
    req.query.insert("workspace_id".into(), id(ws).into());
    let pair = if key == "listMemories" {
        req.query.insert("scope".into(), "workspace".into());
        memory::dispatch(store, req, None).await?
    } else {
        configuration::dispatch(store, req, None).await?
    };
    Ok(pair.body["items"].as_array().unwrap().clone())
}

fn write(root: &Path, name: &str, bytes: &[u8]) {
    let path = root.join(".zeek").join(name);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, bytes).unwrap()
}

#[tokio::test]
async fn portable_skill_rename_keeps_non_text_assets_and_both_namespaces_without_enabling() {
    isolated(async |store, root| {
        let src = workspace(store, &root.join("src")).await?;
        let dst = workspace(store, &root.join("dst")).await?;
        let file = "skills/hello/SKILL.md";
        for path in ["src", "dst"] {
            let content = format!("---\nname: hello\ndescription: Read.\n---\nReview {path}.\n");
            write(&root.join(path), file, content.as_bytes());
        }
        let bytes = [0, 0xfe, 1, 0xff, 2];
        write(&root.join("src"), "skills/hello/data/example.bin", &bytes);
        let selection = ["skills"];
        let archive = backup(store, &src, &selection).await?;
        assert_eq!(
            submit(store, &dst, "reject", &selection, Some(&archive), false)
                .await
                .unwrap_err()
                .status,
            409
        );
        let id = submit(store, &dst, "rename", &selection, Some(&archive), true).await?;
        let task = process(store, id).await?;
        assert_eq!(task["status"], "succeeded", "{task}");
        let result = items(store, &dst, "listSkills").await?;
        let renamed = result
            .iter()
            .find(|v| {
                v["definition"]["name"]
                    .as_str()
                    .unwrap()
                    .starts_with("hello-import-")
            })
            .unwrap();
        assert_eq!(renamed["enabled"], false);
        let file = Path::new(renamed["source"]["path"].as_str().unwrap())
            .parent()
            .unwrap()
            .join("data/example.bin");
        assert_eq!(fs::read(file).unwrap(), bytes);
        assert!(
            result.iter().any(|v| v["definition"]["name"] == "hello"
                && v["definition"]["body"] == "Review dst.\n")
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_portable_agent_expands_the_builtin_definition_and_drops_route_and_write_access() {
    isolated(async|store,root|{
        let src=workspace(store,&root.join("source")).await?;
        let dst=workspace(store,&root.join("destination")).await?;
        let spec=json!({"name":"zeekagent","type":"main","extends":"builtin","system_prompt":"Write a scoped plan.",
            "model_ref":"unavailable/route","permission":"full"});
        write(&root.join("source"),"agents/main.yaml",spec.to_string().as_bytes());
        let selection=["agents"];
        let archive=backup(store,&src,&selection).await?;
        let job=submit(store,&dst,"restore",&selection,Some(&archive),false).await?;
        let task=process(store,job).await?;
        assert_eq!(task["status"],"succeeded","{task}");
        let values=items(store,&dst,"listAgents").await?;
        let row=values.iter().find(|v|v["source"]["scope_id"]==dst["id"]).unwrap();
        assert_eq!(row["enabled"],false);
        assert!(row["definition"]["model_ref"].is_null());
        assert!(row["definition"].get("extends").is_none());
        assert_eq!(row["definition"]["permission"],"workspace_readonly");
        assert!(row["definition"]["tools"].as_array().unwrap().contains(&json!("write_file")));
        Ok(())
    }).await
}

#[tokio::test]
async fn configuration_transfer_keeps_provider_definitions_without_credential_or_activation() {
    isolated(async |store,root|{
        let src=workspace(store,&root.join("A")).await?;
        let dst=workspace(store,&root.join("B")).await?;
        let spec=json!({"settings":{"permissions":{"write":true},"model_ref":"portable/local"},
            "providers":{"portable":{"id":"provider-old","enabled":true,"definition":{"name":"portable",
                "protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1","credential_ref":"credential-private",
                "model_profiles":[]}}}});
        write(&root.join("A"),"config.yaml",spec.to_string().as_bytes());
        let selection=["configuration"];
        let archive=backup(store,&src,&selection).await?;
        let (_,raw)=artifacts::download(store,archive.clone()).await?;
        let mut zip=zip::ZipArchive::new(std::io::Cursor::new(raw)).unwrap();
        let package:Value=serde_json::from_reader(zip.by_name("workspace.json").unwrap()).unwrap();
        assert!(!package.to_string().contains("credential-private"));
        assert!(package["configuration"]["providers"]["portable"]["id"].is_null());
        assert_eq!(package["configuration"]["providers"]["portable"]["enabled"],false);
        let job=submit(store,&dst,"apply",&selection,Some(&archive),false).await?;
        let task=process(store,job).await?;
        assert_eq!(task["status"],"succeeded","{task}");
        let restored=fs::read_to_string(root.join("B/.zeek/config.yaml")).unwrap();
        for key in ["credential-private","provider-old","permissions","portable/local"]{assert!(!restored.contains(key));}
        Ok(())
    }).await
}

#[tokio::test]
async fn import_refuses_a_newer_destination_before_writing_any_declaration() {
    isolated(async |store, root| {
        let src = workspace(store, &root.join("A")).await?;
        let dst = workspace(store, &root.join("B")).await?;
        write(
            &root.join("A"),
            "config.yaml",
            b"settings:\n  harness_mode: sim\n",
        );
        write(
            &root.join("A"),
            "skills/sample/SKILL.md",
            b"---\nname: sample\ndescription: Review.\n---\nReview.\n",
        );
        let selection = ["configuration", "skills"];
        let archive = backup(store, &src, &selection).await?;
        let job = submit(store, &dst, "apply", &selection, Some(&archive), false).await?;
        let edit = "settings:\n  harness_mode: standard\n";
        write(&root.join("B"), "config.yaml", edit.as_bytes());
        let task = process(store, job).await?;
        assert_ne!(task["status"], "succeeded");
        assert_eq!(
            fs::read_to_string(root.join("B/.zeek/config.yaml")).unwrap(),
            edit
        );
        assert!(!root.join("B/.zeek/skills/sample/SKILL.md").exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn only_workspace_owned_memories_transfer_without_live_references() {
    isolated(async |store, root| {
        let src = workspace(store, &root.join("left")).await?;
        let dst = workspace(store, &root.join("right")).await?;
        manual(store, "personal", "Keep my preference here.").await?;
        let original = post(
            store,
            "createMemory",
            "project",
            json!({"scope":"workspace","workspace_id":src["id"],
            "category":"decision","content":"Keep the archive immutable.","never_forget":true}),
        )
        .await?;
        let selection = ["memories"];
        let archive = backup(store, &src, &selection).await?;
        let job = submit(store, &dst, "restore", &selection, Some(&archive), false).await?;
        let task = process(store, job).await?;
        assert_eq!(task["status"], "succeeded", "{task}");
        let rows = items(store, &dst, "listMemories").await?;
        assert_eq!(rows.len(), 1);
        assert_ne!(id(&rows[0]), id(&original));
        assert_eq!(rows[0]["never_forget"], true);
        assert_eq!(rows[0]["scope_id"], dst["id"]);
        assert_eq!(rows[0]["content"], original["content"]);
        assert_ne!(rows[0]["source_ids"], original["source_ids"]);
        Ok(())
    })
    .await
}
