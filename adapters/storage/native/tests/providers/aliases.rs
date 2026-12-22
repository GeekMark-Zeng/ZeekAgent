use super::*;
use zeekagent_storage::configuration;

async fn pin(store: &Store, owner: Option<&str>, patch: Value) -> Result<()> {
    let invoke = async |operation: &str, body: Value, version: Option<i64>| {
        let mut req = Call::new(operation);
        req.body = body;
        req.version = version;
        if let Some(ws) = owner {
            req.path.insert("workspace_id".into(), ws.to_string());
        }
        let key = version
            .map(|v| RequestKey::new("PATCH", operation, &format!("ref-{v}"), &req))
            .transpose()?;
        configuration::dispatch(store, req, key).await
    };
    let (get, set) = if owner.is_some() {
        ("getWorkspaceConfiguration", "patchWorkspaceConfiguration")
    } else {
        ("getServiceSettings", "patchServiceSettings")
    };
    let current = invoke(get, Value::Null, None).await?;
    invoke(set, patch, current.version).await?;
    Ok(())
}

#[tokio::test]
async fn deleting_a_literal_alias_cannot_silently_resolve_an_ambiguous_reference() {
    isolated(async |store, _| {
        provider(store, None, "North lab", "plain").await?;
        let literal = provider(store, None, "North%20lab", "literal").await?;
        pin(
            store,
            None,
            json!({"memory":{"embedding_provider_ref":"North%20lab"}}),
        )
        .await?;
        let before = std::fs::read(store.directory().join("config.yaml")).unwrap();
        let reply = versioned(store, "deleteProvider", &literal, Value::Null, None)
            .await
            .unwrap_err();
        assert_eq!(reply.status, 409);
        assert_eq!(
            std::fs::read(store.directory().join("config.yaml")).unwrap(),
            before
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_migration_cannot_rewrite_an_ambiguous_workspace_alias() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        provider(store, None, "North%20lab", "literal").await?;
        let local = provider(store, Some(&ws), "North lab", "plain").await?;
        pin(store, Some(&ws), json!({"model_ref":"North%20lab/model"})).await?;
        let before = std::fs::read(root.join("team/.zeek/config.yaml")).unwrap();
        let plan = preview(store, &local, None).await?;
        assert!(!plan["blockers"].as_array().unwrap().is_empty());
        let denied = migrate(store, &local, &plan, false, "move")
            .await
            .unwrap_err();
        assert_eq!(denied.status, 409);
        assert_eq!(
            std::fs::read(root.join("team/.zeek/config.yaml")).unwrap(),
            before
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_scope_move_cannot_make_a_valid_user_reference_ambiguous() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "private").await?;
        provider(store, None, "North lab", "plain").await?;
        let local = provider(store, Some(&ws), "North%20lab", "literal").await?;
        pin(
            store,
            None,
            json!({"default_model_ref":"North%20lab/model"}),
        )
        .await?;
        let plan = preview(store, &local, None).await?;
        assert!(!plan["blockers"].as_array().unwrap().is_empty());
        assert_eq!(
            migrate(store, &local, &plan, false, "move")
                .await
                .unwrap_err()
                .status,
            409
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_explicit_id_cannot_be_shadowed_by_a_workspace_name() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        let global = provider(store, None, "global", "global").await?;
        let local = provider(store, Some(&ws), id(&global), "local").await?;
        store
            .read(move |db| {
                let name = format!("{}/model", id(&global));
                assert_eq!(
                    providers::load_binding(db, None, &name)?.source().id,
                    id(&global)
                );
                assert_eq!(
                    providers::load_binding(db, Some(&ws), &name)
                        .err()
                        .unwrap()
                        .status,
                    409
                );
                let exact = format!("{}/model", id(&local));
                assert_eq!(
                    providers::load_binding(db, Some(&ws), &exact)?.source().id,
                    id(&local)
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn rename_cannot_unmask_another_providers_alias() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        provider(store, None, "North lab", "global").await?;
        let local = provider(store, Some(&ws), "North lab", "local").await?;
        pin(store, Some(&ws), json!({"model_ref":"North%20lab/model"})).await?;
        let denied = versioned(
            store,
            "patchProvider",
            &local,
            json!({"definition":definition("other")}),
            None,
        )
        .await
        .unwrap_err();
        assert_eq!(denied.status, 409);
        store
            .read(move |db| {
                let binding = providers::load_binding(db, Some(&ws), "North%20lab/model")?;
                assert_eq!(binding.source().id, id(&local));
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_workspace_sourced_literal_cannot_capture_a_user_receipt_on_rename() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        let global = provider(store, None, "North lab", "global").await?;
        let local = provider(store, Some(&ws), "other", "local").await?;
        pin(
            store,
            Some(&ws),
            json!({"model_ref":format!("{}/model",id(&global))}),
        )
        .await?;
        let denied = versioned(
            store,
            "patchProvider",
            &local,
            json!({"definition":definition(id(&global))}),
            None,
        )
        .await
        .unwrap_err();
        assert_eq!(denied.status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_literal_name_does_not_block_references_stored_by_real_id() {
    isolated(async |store, _| {
        let global = provider(store, None, "North lab", "global").await?;
        let literal = provider(store, None, "North%20lab", "literal").await?;
        pin(
            store,
            None,
            json!({"default_model_ref":format!("{}/model",id(&global))}),
        )
        .await?;
        versioned(store, "deleteProvider", &literal, Value::Null, None).await?;
        let renamed = versioned(
            store,
            "patchProvider",
            &global,
            json!({"definition":definition("central")}),
            None,
        )
        .await?;
        assert_eq!(id(&renamed.body), id(&global));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn removing_a_user_literal_checks_an_unopened_workspace_settings_file() {
    isolated(async |store, root| {
        workspace(store, root, "project").await?;
        provider(store, None, "North lab", "global").await?;
        let literal = provider(store, None, "North%20lab", "literal").await?;
        let config = root.join("project/.zeek");
        std::fs::create_dir_all(&config).unwrap();
        std::fs::write(
            config.join("config.yaml"),
            "settings: {model_ref: 'North%20lab/model'}\n",
        )
        .unwrap();
        let denied = versioned(store, "deleteProvider", &literal, Value::Null, None)
            .await
            .unwrap_err();
        assert_eq!(denied.status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn moving_an_unambiguous_alias_keeps_the_exact_model_name() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        let mut data = definition("North lab");
        data["model_profiles"][0]["name"] = json!("family/model%2Fopaque");
        let local = post(store, registration(Some(&ws), data), "local").await?;
        pin(
            store,
            Some(&ws),
            json!({"model_ref":"North%20lab/family/model%2Fopaque"}),
        )
        .await?;
        let plan = preview(store, &local, None).await?;
        assert_eq!(plan["blockers"], json!([]));
        let moved = migrate(store, &local, &plan, false, "move").await?;
        let expected = format!("{}/family/model%2Fopaque", id(&moved["provider"]));
        let mut req = Call::new("getWorkspaceConfiguration");
        req.path.insert("workspace_id".into(), ws);
        let current = configuration::dispatch(store, req, None).await?;
        assert_eq!(current.body["overrides"]["model_ref"], expected);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_migration_cannot_silently_switch_a_local_fallback_to_its_namesake() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        provider(store, None, "North lab", "user").await?;
        provider(store, Some(&ws), "North lab", "local").await?;
        let mut primary = definition("primary");
        primary["fallback_model_refs"] = json!(["North%20lab/model"]);
        let source = post(store, registration(Some(&ws), primary), "primary").await?;
        let plan = preview(store, &source, None).await?;
        assert_eq!(
            plan["blockers"],
            json!(["target_model_dependency:North%20lab/model"])
        );
        assert_eq!(
            migrate(store, &source, &plan, false, "move")
                .await
                .unwrap_err()
                .status,
            409
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_migration_preserves_a_user_fallback_bound_by_real_id() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        let global = provider(store, None, "North lab", "user").await?;
        provider(store, Some(&ws), "North lab", "local").await?;
        let mut primary = definition("primary");
        let reference = format!("{}/model", id(&global));
        primary["fallback_model_refs"] = json!([reference]);
        let source = post(store, registration(Some(&ws), primary), "primary").await?;
        let plan = preview(store, &source, None).await?;
        assert_eq!(plan["blockers"], json!([]));
        let moved = migrate(store, &source, &plan, false, "move").await?;
        assert_eq!(
            moved["provider"]["definition"]["fallback_model_refs"],
            json!([reference])
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn removing_a_workspace_alias_cannot_retarget_an_unopened_agent_definition() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        provider(store, None, "North lab", "user").await?;
        let local = provider(store, Some(&ws), "North lab", "local").await?;
        let directory = root.join("team/.zeek/agents");
        std::fs::create_dir_all(&directory).unwrap();
        std::fs::write(
            directory.join("inspect.yaml"),
            "name: inspect\ntype: main\ndescription: Inspect\nsystem_prompt: Read only\nmodel_ref: 'North%20lab/model'\n",
        )
        .unwrap();
        let denied = versioned(store, "deleteProvider", &local, Value::Null, None)
            .await
            .unwrap_err();
        assert_eq!(denied.status, 409);
        let mut req = Call::new("listAgents");
        req.query.insert("workspace_id".into(),ws);
        let agents = configuration::dispatch(store, req, None).await?;
        let agent = agents.body["items"].as_array().unwrap().iter()
            .find(|a| a["definition"]["name"] == "inspect").unwrap();
        assert_eq!(agent["enabled"],true);
        assert_eq!(denied.details["dependencies"], json!([format!("agent:{}",id(agent))]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_migration_waits_for_an_agent_with_a_pinned_provider() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        let local = provider(store, Some(&ws), "private", "local").await?;
        let mut req = Call::new("createAgent");
        req.body = json!({"write_scope":scope(Some(&ws)), "definition":{
          "type":"main","name":"inspect","description":"Inspect","system_prompt":"Read only",
          "model_ref":format!("{}/model",id(&local))}});
        let key = RequestKey::new("POST", "createAgent", "agent", &req)?;
        let created = configuration::dispatch(store, req, Some(key)).await?;
        let plan = preview(store, &local, None).await?;
        assert_eq!(
            plan["blockers"],
            json!([format!("agent:{}", id(&created.body))])
        );
        let mut req = Call::new("patchAgent");
        req.path.insert("agent_id".into(), id(&created.body).into());
        req.version = created.version;
        req.body = json!({"enabled":false});
        configuration::dispatch(store, req, None).await?;
        assert_eq!(preview(store, &local, None).await?["blockers"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn deleting_a_workspace_override_must_not_redirect_an_inherited_default() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        let global = provider(store, None, "North lab", "user").await?;
        let local = provider(store, Some(&ws), "North lab", "local").await?;
        pin(
            store,
            None,
            json!({"default_model_ref":"North%20lab/model"}),
        )
        .await?;
        let denied = versioned(store, "deleteProvider", &local, Value::Null, None)
            .await
            .unwrap_err();
        assert_eq!(denied.status, 409);
        pin(
            store,
            Some(&ws),
            json!({"model_ref":format!("{}/model",id(&global))}),
        )
        .await?;
        versioned(store, "deleteProvider", &local, Value::Null, None).await?;
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_compiled_workflow_keeps_its_pinned_provider_until_retired() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        let source = provider(store, None, "primary", "main").await?;
        let io = json!({"type":"object"});
        let output = json!({"type":"object","required":["answer"],"properties":{"answer":{"type":"string"}}});
        let definition = json!({"schema_version":"zeek.workflow/1","id":"summary","version":"1",
            "state_schema":io,"initial_state":{},"input_schema":io,"output_schema":output,
            "entry":"run","nodes":{"run":{"type":"agent","agent_ref":"zeekagent","tools":[],
                "model_ref":"primary/model","bindings":{},"input_schema":io,"output_schema":output}},
            "edges":[{"from":"run","to":"END"}],"output_bindings":{"answer":{"from":"/nodes/run/output/answer"}}});
        let mut req = Call::new("createWorkflow");
        req.body = json!({"write_scope":scope(None),"name":"Summary","enabled":true,"document":definition});
        let key = RequestKey::new("POST","createWorkflow","workflow",&req)?;
        let flow = zeekagent_storage::workflows::dispatch(store,req,Some(key)).await?;
        let pinned = flow.body["current_version_id"].as_str().unwrap();
        let blockers = preview(store,&source,Some(&ws)).await?["blockers"].clone();
        assert_eq!(blockers,json!([format!("workflow:{pinned}")]));
        let mut remove = Call::new("deleteWorkflow");
        remove.path.insert("workflow_id".into(),id(&flow.body).into());
        remove.version = flow.version;
        zeekagent_storage::workflows::dispatch(store, remove, None).await?;
        assert_eq!(preview(store,&source,Some(&ws)).await?["blockers"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn deleting_a_user_alias_checks_agents_in_every_project_batch() {
    isolated(async |store, root| {
        let global = provider(store,None,"global","global").await?;
        for index in 0..10 {
            let name = format!("project-{index}");
            workspace(store, root, &name).await?;
            let dir = root.join(name).join(".zeek/agents");
            std::fs::create_dir_all(&dir).unwrap();
            std::fs::write(
                dir.join("check.yaml"),
                "name: check\ntype: main\ndescription: Check\nsystem_prompt: Read only\nmodel_ref: global/model\n",
            ).unwrap();
        }
        let denied = versioned(store,"deleteProvider",&global,Value::Null,None).await.unwrap_err();
        let agents = denied.details["dependencies"].as_array().unwrap();
        assert_eq!(agents.len(),10);
        assert!(agents.iter().all(|id| id.as_str().is_some_and(|s|s.starts_with("agent:agent_"))));
        Ok(())
    })
    .await
}
