use super::*;
use zeekagent_storage::{configuration, verification};
use zeekagent_verification::Status;

async fn settings(store: &Store, ref_name: Option<&str>) -> Result<()> {
    for (key, value) in [
        (
            "review",
            json!({"name":"review","type":"sub","description":"Inspect.",
            "system_prompt":"Check the exact article.","permission":"workspace_readonly","tools":["read_file"]}),
        ),
        (
            "main",
            json!({"name":"zeekagent","type":"main","extends":"builtin",
             "delegation":{"enabled":true,"template_refs":["user:review"]}}),
        ),
    ] {
        let mut request = Call::new("createAgent");
        request.body = json!({"write_scope":{"scope":"user"},"definition":value});
        let key = RequestKey::new("POST", "createAgent", key, &request)?;
        configuration::dispatch(store, request, Some(key)).await?;
    }
    let spec = json!({"enabled":true,"automatic":false,"max_repairs":1,"checks":[{
        "name":"editorial","executor":"worker","stage":"review","template_ref":ref_name,
        "instructions":"Confirm the renewal policy.","required":true,"paths":["**"]}]});
    store
        .write(move |db| {
            db.execute(
                "UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification',json(?))",
                [spec.to_string()],
            )?;
            Ok(())
        })
        .await
}

#[tokio::test]
async fn a_configured_template_is_frozen_without_adding_a_delegated_task() {
    configured_workspace(
        false,
        "standard",
        "workspace_readonly",
        &[],
        async |store| settings(store, Some("user:review")).await,
        async |trial| {
            assert!(
                trial.lease.configuration["template_bindings"]
                    .as_array()
                    .unwrap()
                    .is_empty()
            );
            let frozen = trial
                .frozen(&trial.parent)
                .await?
                .inspect(&trial.store)
                .await?;
            assert!(!frozen.blocked_project_review());
            assert_eq!(
                frozen.project_tools(),
                Some(&["read_file".to_string()].into())
            );
            assert!(
                frozen
                    .project_prompts()
                    .contains("Check the exact article.")
            );
            assert_eq!(frozen.plan().passages.len(), 2);
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn unapproved_template_is_not_silently_replaced_by_the_default_reviewer() {
    configured_workspace(
        false,
        "standard",
        "workspace_readonly",
        &[],
        async |store| settings(store, Some("unapproved")).await,
        async |trial| {
            let frozen = trial
                .frozen(&trial.parent)
                .await?
                .inspect(&trial.store)
                .await?;
            assert!(frozen.blocked_project_review());
            assert!(frozen.project_prompts().is_empty());
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn a_worker_check_needs_its_own_bound_result_alongside_the_original_requirement() {
    configured_workspace(false,"standard","workspace_readonly",&[],async|store|settings(store,None).await,
        async|trial|{
            let event=trial.frozen(&trial.parent).await?.evaluate(&trial.store,
                json!({"status":"blocked","summary":"Review required.","findings":[],"dependency_paths":[],
                       "affected_paths":[],"process_ids":[],"acceptance_items":[]}))?;
            let parent=trial.parent.clone();
            let actor=trial.apply(move|db,req,lease|{
                verification::record(db,req,lease,&event)?;
                let worker=verification::review_admission(db,req,lease,&parent)?;
                Ok(worker.snapshot["id"].as_str().unwrap().to_string())
            }).await?;
            trial.read(&actor).await?;
            let view=trial.frozen(&actor).await?.inspect(&trial.store).await?;
            let ids=view.plan().passages.iter().map(|p|p.criterion_id()).collect::<Vec<_>>();
            assert_eq!(ids.len(),2);
            let first=json!({"criterion_id":ids[0],"finding":"It requires review.",
                "citations":[{"path":SOURCE,"quote":"A review is required."}]});
            let missing=view.evaluate(json!({"observations":[first]}))?;
            assert_ne!(missing.assessment().status,Status::Passed);
            let second=json!({"criterion_id":ids[1],"finding":"Renewal is not automatic.",
                "citations":[{"path":SOURCE,"quote":"No automatic renewal."}]});
            let complete=trial.frozen(&actor).await?.evaluate(&trial.store,json!({"observations":[first,second]}))?;
            assert_eq!(complete.assessment().status,Status::Passed);
            Ok(())
        }).await
}
