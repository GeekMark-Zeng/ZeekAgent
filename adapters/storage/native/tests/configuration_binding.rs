//! Exercise the same pre-admission resource projection called by Studio.
use serde_json::{Value, json};
use zeekagent_storage::{Call, RequestKey, Result, Store, configuration, conversations, providers};

async fn setup(f: impl AsyncFnOnce(&Store) -> Result<()>) {
    let data = tempfile::tempdir().unwrap();
    let store = Store::open(data.path().to_path_buf()).await.unwrap();
    let mut req = Call::new("createProvider");
    req.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
        "name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
        "model_profiles":[{"name":"test","vision":false,"tool_calling":true,
            "structured_output":false,"context_window_tokens":32000,"max_output_tokens":4096}]}});
    let key = RequestKey::new("POST", "/providers", "create", &req).unwrap();
    providers::dispatch(&store, req, Some(key)).await.unwrap();
    let result = f(&store).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

async fn create(store: &Store, kind: &str, body: Value, key: &str) -> Result<Value> {
    let mut req = Call::new(kind);
    req.body = json!({"write_scope":{"scope":"user"},"definition":body});
    let key = RequestKey::new("POST", kind, key, &req)?;
    Ok(configuration::dispatch(store, req, Some(key)).await?.body)
}

async fn turn(
    store: &Store,
    text: &str,
    skills: Value,
    agents: Value,
    mode: &str,
) -> Result<Value> {
    let mut req = Call::new("createSessionFromMessage");
    req.body = json!({"workspace_id":null,"execution_mode":"trusted_local","permission_level":"full",
        "model_ref":"fixture/test","harness_mode":mode,
        "input":{"content_blocks":[{"type":"text","text":text}],"selected_skill_ids":skills,"mentioned_agents":agents}});
    let key = RequestKey::new("POST", "/sessions", "turn", &req)?;
    let (req, key) = conversations::refresh_for_admission(store, req, key)
        .await?
        .unwrap();
    let reply = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    let run = reply.body["run"]["run_id"].as_str().unwrap().to_owned();
    store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT c.snapshot_json FROM zeek_config_snapshots c
            JOIN zeek_runs r ON c.id=r.config_snapshot_id WHERE r.id=?",
                [run],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        })
        .await
}

#[tokio::test]
async fn skill_selection_is_pinned_and_never_expands_agent_authority() {
    setup(async |store| {
        let custom = create(
            store,
            "createSkill",
            json!({"name":"sample","description":"Read the sample.",
            "body":"Read index.txt only.","allowed_tools":["write_file"]}),
            "skill",
        )
        .await?;
        create(
            store,
            "createAgent",
            json!({"name":"zeekagent","type":"main","extends":"builtin",
            "permission":"workspace_readonly","tools":["read_file"],"skills":["sample"]}),
            "main",
        )
        .await?;
        let frozen = turn(
            store,
            "Inspect.",
            json!([custom["id"]]),
            json!([]),
            "standard",
        )
        .await?;
        assert_eq!(frozen["permission_level"], "workspace_readonly");
        assert_eq!(
            frozen["selected_skills"][0]["digest"],
            custom["source"]["digest"]
        );
        assert!(!frozen.to_string().contains("Read index.txt only."));
        let initial = frozen.clone();
        store
            .read(move |db| {
                let selected = configuration::selected_skills(db, &initial)?;
                assert_eq!(selected[0]["definition"]["body"], "Read index.txt only.");
                assert_eq!(
                    configuration::allowed_tools(db, &initial)?
                        .into_iter()
                        .collect::<Vec<_>>(),
                    ["read_file"]
                );
                Ok(())
            })
            .await?;
        let mut disable = Call::new("patchSkill");
        disable
            .path
            .insert("skill_id".into(), custom["id"].as_str().unwrap().into());
        disable.version = custom["version"].as_i64();
        disable.body = json!({"enabled":false});
        configuration::dispatch(store, disable, None).await?;
        assert!(
            store
                .read(move |db| configuration::verify_selection(db, &frozen))
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_agent_cannot_admit_an_explicit_skill_excluded_by_its_definition() {
    setup(async |store| {
        create(
            store,
            "createAgent",
            json!({"name":"zeekagent","type":"main","extends":"builtin",
            "skills":[]}),
            "main",
        )
        .await?;
        let skill = store
            .read(|db| configuration::skills(db, None))
            .await?
            .remove(0);
        assert_eq!(
            turn(
                store,
                "Use this.",
                json!([skill["id"]]),
                json!([]),
                "standard"
            )
            .await
            .unwrap_err()
            .status,
            403
        );
        Ok(())
    })
    .await
}

async fn templates(store: &Store) -> Result<()> {
    create(
        store,
        "createAgent",
        json!({"name":"zeekagent","type":"main","extends":"builtin",
        "delegation":{"enabled":true,"template_refs":["user:review","user:helper"]}}),
        "main",
    )
    .await?;
    for name in ["review", "helper"] {
        create(
            store,
            "createAgent",
            json!({"name":name,"type":"sub","description":"Inspect.",
            "system_prompt":"Observe only.","permission":"workspace_readonly"}),
            name,
        )
        .await?;
    }
    Ok(())
}

#[tokio::test]
async fn visible_template_selection_excludes_quotes_examples_and_urls() {
    setup(async|store|{
        templates(store).await?;
        let prompt="Hello @review. Read `@helper` and 'more @helper' https://a.invalid/@helper joe@helper.\n> @helper\n~~~\n@helper\n~~~";
        let frozen=turn(store,prompt,json!([]),json!(["review"]),"standard").await?;
        assert_eq!(frozen["template_bindings"].as_array().unwrap().len(),1);
        assert_eq!(frozen["template_bindings"][0]["reference"],"user:review");
        Ok(())
    }).await
}

#[tokio::test]
async fn sim_rejects_templates_even_when_they_are_available_and_mentioned_in_text() {
    setup(async |store| {
        templates(store).await?;
        let err = turn(store, "Please use @review.", json!([]), json!([]), "sim")
            .await
            .unwrap_err();
        assert_eq!(err.details["reason"], "sim_single_agent");
        Ok(())
    })
    .await
}
