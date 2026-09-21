mod support;
use serde_json::{Value, json};
use std::time::Duration;
use support::CoreFixture;

async fn approve(core: &CoreFixture, ids: &Value) {
    for id in ids.as_array().into_iter().flatten() {
        let approval = core
            .call(
                "getApproval",
                vec![("approval_id", id.as_str().unwrap().into())],
                None,
                None,
            )
            .await;
        if approval["status"] != "pending" {
            continue;
        }
        assert!(
            approval["allowed_decisions"]
                .as_array()
                .unwrap()
                .contains(&json!("approve"))
        );
        core.call("decideApproval",vec![("approval_id",id.as_str().unwrap().into())],Some(json!({"expected_version":approval["version"],"decision":"approve","action_digest":approval["action_digest"],"grant_scope":"none"})),approval["version"].as_u64()).await;
    }
}
async fn complete(core: &CoreFixture, id: &str) -> Value {
    tokio::time::timeout(Duration::from_secs(45), async {
        loop {
            let job = core
                .call("getJob", vec![("job_id", id.into())], None, None)
                .await;
            match job["status"].as_str().unwrap() {
                "succeeded" => break job["result"].clone(),
                "waiting_approval" => approve(core, &job["approval_ids"]).await,
                "failed" | "cancelled" | "recovery_required" => {
                    panic!("Job did not succeed: {job}")
                }
                _ => {}
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
    })
    .await
    .expect("Job completion")
}
#[tokio::test]
#[ignore = "Starts an isolated installed CoreService and temporary source folders"]
async fn installation_memory_and_workspace_export_are_reviewable_jobs() {
    let core = CoreFixture::start().await;
    let source = tempfile::tempdir().unwrap();
    let skill = source.path().join("studio-skill");
    std::fs::create_dir(&skill).unwrap();
    std::fs::write(skill.join("SKILL.md"),"---\nname: studio-skill\ndescription: A local Studio integration skill.\n---\n\n# Studio verification\n\nRead project context before editing.\n").unwrap();
    let plan=core.call("planSkillImport",vec![],Some(json!({"source_ref":{"kind":"local","path":skill},"write_scope":{"scope":"user"},"conflict_policy":"reject"})),None).await;
    assert!(plan["components"].as_array().unwrap().len() > 0);
    approve(&core, &plan["approval_ids"]).await;
    let ready = core
        .call(
            "getInstallationPlan",
            vec![("plan_id", plan["id"].as_str().unwrap().into())],
            None,
            None,
        )
        .await;
    let accepted = core
        .call(
            "executeInstallationPlan",
            vec![("plan_id", plan["id"].as_str().unwrap().into())],
            Some(json!({"expected_version":ready["version"],"plan_digest":ready["digest"]})),
            ready["version"].as_u64(),
        )
        .await;
    let installed = complete(&core, accepted["job_id"].as_str().unwrap()).await;
    let resource = core
        .call(
            "getSkill",
            vec![(
                "skill_id",
                installed["installed_resource_id"].as_str().unwrap().into(),
            )],
            None,
            None,
        )
        .await;
    assert_eq!(resource["definition"]["name"], "studio-skill");
    let memory=core.call("createMemory",vec![],Some(json!({"scope":"user","content":"Studio uses Rust channels for service transport.","category":"constraint","never_forget":true})),None).await;
    let search = core
        .call(
            "searchMemories",
            vec![],
            Some(json!({"query":"Rust channels","scope":"user","mode":"keyword","limit":10})),
            None,
        )
        .await;
    assert!(search.to_string().contains(memory["id"].as_str().unwrap()));
    let root = source.path().join("workspace");
    std::fs::create_dir(&root).unwrap();
    let workspace = core
        .call(
            "createWorkspace",
            vec![],
            Some(json!({"root_path":root,"name":"Export verification"})),
            None,
        )
        .await;
    let export = core
        .call(
            "exportWorkspace",
            vec![("workspace_id", workspace["id"].as_str().unwrap().into())],
            Some(json!({"selection":["configuration","agents","skills","workflows","memories"]})),
            None,
        )
        .await;
    let result = complete(&core, export["job_id"].as_str().unwrap()).await;
    let artifact = core
        .call(
            "getArtifact",
            vec![(
                "artifact_id",
                result["artifact_id"].as_str().unwrap().into(),
            )],
            None,
            None,
        )
        .await;
    assert_eq!(artifact["status"], "ready");
    assert!(artifact["byte_length"].as_u64().unwrap() > 0);
}

#[tokio::test]
#[ignore = "Starts an isolated installed CoreService and temporary workspace"]
async fn direct_workspace_review_never_reapplies_a_frozen_snapshot() {
    let mut core = CoreFixture::start().await;
    let root = tempfile::tempdir().unwrap();
    std::fs::write(root.path().join("note.txt"), "before\n").unwrap();
    let workspace = core
        .call(
            "createWorkspace",
            vec![],
            Some(json!({"root_path":root.path(),"name":"Change verification"})),
            None,
        )
        .await;
    let session = core
        .start_session(workspace["id"].clone(), "Review files")
        .await;
    let copy_id = session["working_copy_id"].as_str().unwrap();
    let copy = core
        .call(
            "getWorkingCopy",
            vec![("copy_id", copy_id.into())],
            None,
            None,
        )
        .await;
    complete(&core, copy["job_id"].as_str().unwrap()).await;
    let copy = core
        .call(
            "getWorkingCopy",
            vec![("copy_id", copy_id.into())],
            None,
            None,
        )
        .await;
    assert_eq!(copy["status"], "ready");
    assert_eq!(copy["storage_mode"], "workspace");
    let copy_root = std::path::PathBuf::from(copy["root_path"].as_str().unwrap());
    assert_eq!(
        std::fs::canonicalize(&copy_root).unwrap(),
        std::fs::canonicalize(root.path()).unwrap(),
    );
    std::fs::write(copy_root.join("note.txt"), "after\n").unwrap();
    let capture = core
        .call(
            "createChangeSet",
            vec![("copy_id", copy_id.into())],
            Some(json!({})),
            copy["version"].as_u64(),
        )
        .await;
    let result = complete(&core, capture["job_id"].as_str().unwrap()).await;
    let id = result["changeset_id"].as_str().unwrap();
    let proposal = core
        .call(
            "getChangeSet",
            vec![("changeset_id", id.into())],
            None,
            None,
        )
        .await;
    let files = core
        .call(
            "listChangeFiles",
            vec![("changeset_id", id.into())],
            None,
            None,
        )
        .await;
    assert_eq!(files["items"].as_array().unwrap().len(), 1);
    let file = &files["items"][0];
    let reviewed=core.call("decideChanges",vec![("changeset_id",id.into())],Some(json!({"expected_version":proposal["version"],"changeset_digest":proposal["digest"],"decision":"accept","selection":{"file_ids":[file["id"]]}})),proposal["version"].as_u64()).await;
    assert_eq!(
        std::fs::read_to_string(root.path().join("note.txt")).unwrap(),
        "after\n"
    );
    std::fs::write(root.path().join("note.txt"), "newer edit\n").unwrap();
    let apply = support::request(
        "applyChanges",
        vec![("changeset_id", id.into())],
        Some(
            json!({"expected_version":reviewed["version"],"changeset_digest":reviewed["digest"],"selection":{"file_ids":[file["id"]]},"expected_target_states":{"note.txt":file["before_state"]}}),
        ),
        reviewed["version"].as_u64(),
    );
    let error = core
        .client
        .request(&apply, &tokio_util::sync::CancellationToken::new())
        .await
        .unwrap_err();
    assert_eq!(error.status, Some(409));
    assert_eq!(error.code, "dependency_conflict");
    assert_eq!(
        std::fs::read_to_string(root.path().join("note.txt")).unwrap(),
        "newer edit\n"
    );
}
