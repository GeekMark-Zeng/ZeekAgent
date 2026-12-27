use super::*;
use zeekagent_browser::{Artifact, BrowserJournal};
use zeekagent_model_api::{Content, Message, ModelRequest, ToolCall};
use zeekagent_storage::inference::run;

fn call_result(tool: &str, args: Value, value: &Value) -> ModelRequest {
    ModelRequest::chat(vec![
        Message::user("Inspect the page."),
        Message::Assistant {
            text: String::new(),
            calls: vec![ToolCall {
                call_id: "image_check".into(),
                name: tool.into(),
                arguments: args.as_object().unwrap().clone(),
            }],
        },
        Message::Tool {
            call_id: "image_check".into(),
            content: vec![Content::Text(value.to_string())],
            failed: false,
        },
    ])
}

fn picture(request: &ModelRequest) -> Option<&[u8]> {
    let Message::Tool { content, .. } = request.messages.last()? else {
        return None;
    };
    content.iter().find_map(|p| match p {
        Content::Image { bytes, .. } => Some(bytes.as_slice()),
        _ => None,
    })
}

#[tokio::test]
async fn only_the_settled_browser_owner_can_project_a_screenshot() {
    crate::review::tests::visual_workspace(async |host, owner, actor| {
        let (live, attempt, launch) = running(host, owner.clone(), actor, "run_browser").await?;
        let data = b"\x89PNG\r\n\x1a\nscreenshot";
        let digest = zeekagent_verification::bytes_digest(data);
        let item = Artifact {
            execution_id: EXEC.into(),
            filename: "image-1-screen.png".into(),
            media_type: "image/png".into(),
            digest: digest.strip_prefix("sha256:").unwrap().into(),
            data: data.to_vec(),
        };
        let file = live.publish(item).await.unwrap();
        // A browser download can have exactly the same MIME type as a
        // screenshot. Only an issued screenshot is an automatic model input.
        let downloaded = b"\x89PNG\r\n\x1a\ndownload";
        let hash = zeekagent_verification::bytes_digest(downloaded);
        let other = live.publish(Artifact {
            execution_id: EXEC.into(),
            filename: "download-2-page.bin".into(),
            media_type: "image/png".into(),
            digest: hash.strip_prefix("sha256:").unwrap().into(),
            data: downloaded.to_vec(),
        }).await.unwrap();
        let result = json!({"operation_id":live.operation,"process_id":PID,"artifacts":[other,file],
            "report":{"steps":[
                {"tool":"browser_navigate","status":"success","artifacts":[]},
                {"tool":"browser_take_screenshot","status":"success","artifacts":[
                    {"artifact_id":file,"media_type":"image/png","digest":digest.strip_prefix("sha256:").unwrap()}]},
                {"tool":"browser_download","status":"success","artifacts":[
                    {"artifact_id":other,"media_type":"image/png","digest":hash.strip_prefix("sha256:").unwrap()}]}
            ]},
            "termination":"completed","exit_code":0,"passed":true});
        let request = call_result("run_browser", json!({}), &result);
        let (before, _) =
            run::project_tool_images(&host.store, &owner, actor, &request, None, None).await?;
        assert!(picture(&before).is_none());
        let req = call(&host.store, "completeBrowser");
        let receipt = result.clone();
        let lease = owner.clone();
        let op = live.operation;
        host.store
            .write(move |db| {
                effects::processes::exit(
                    db,
                    &req,
                    &lease,
                    &op,
                    &receipt,
                    json!({"launch":launch,"termination":"completed","exit_code":0}),
                )?;
                effects::settle(
                    db,
                    &req,
                    Owner::Run(&lease),
                    &op,
                    effects::Outcome::Succeeded,
                    receipt,
                )?;
                execution::finish_attempt(db, &req, &lease, &attempt, "succeeded", None, None)?;
                Ok(())
            })
            .await?;
        let (resolved, _) =
            run::project_tool_images(&host.store, &owner, actor, &request, None, None).await?;
        assert_eq!(picture(&resolved), Some(data.as_slice()));
        assert!(picture(&request).is_none());
        let mut forged = result.clone();
        forged["artifacts"] = json!([other]);
        forged["report"]["steps"][2]["tool"] = json!("browser_take_screenshot");
        let altered = call_result("run_browser", json!({}), &forged);
        let (withheld, _) =
            run::project_tool_images(&host.store, &owner, actor, &altered, None, None).await?;
        assert!(picture(&withheld).is_none());
        for key in ["process_id", "operation_id"] {
            let mut forged = result.clone();
            forged[key] = json!("other");
            let altered = call_result("run_browser", json!({}), &forged);
            let (revoked, _) =
                run::project_tool_images(&host.store, &owner, actor, &altered, None, None).await?;
            assert!(picture(&revoked).is_none());
        }
        let permission =
            zeekagent_storage::delegations::read_artifact(&host.store, &owner, actor, &file)
                .await?;
        assert_eq!(permission.1, data);
        let worker = Runs::new(
            host.store.clone(),
            Arc::new(Semaphore::new(1)),
            1,
            watch::channel(0).1,
            BrowserHost::new(None),
        )?;
        let args = json!({"artifact_id":other});
        let receipt = worker.artifact(&owner, actor, &args).await?;
        let requested = call_result("read_artifact", args, &receipt.value);
        let (explicit, _) =
            run::project_tool_images(&host.store, &owner, actor, &requested, None, None).await?;
        assert_eq!(picture(&explicit), Some(downloaded.as_slice()));
        let args = json!({"artifact_id":file});
        let receipt = worker.artifact(&owner, actor, &args).await?;
        assert!(!receipt.failed);
        assert!(receipt.value.get("content").is_none());
        assert_eq!(receipt.value["encoding"], "image_reference");
        assert!(!receipt.value.to_string().contains("iVBOR"));
        let request = call_result("read_artifact", args, &receipt.value);
        let (resolved, _) =
            run::project_tool_images(&host.store, &owner, actor, &request, None, None).await?;
        assert_eq!(picture(&resolved), Some(data.as_slice()));
        let args = json!({"artifact_id":file,"offset":2,"max_bytes":3});
        let page = worker.artifact(&owner, actor, &args).await?;
        assert!(!page.failed);
        assert!(page.value.get("content").is_none());
        assert_eq!(page.value["next_offset"], 5);
        let request = call_result("read_artifact", args, &page.value);
        let (resolved, _) =
            run::project_tool_images(&host.store, &owner, actor, &request, None, None).await?;
        assert!(picture(&resolved).is_none());
        let Message::Tool { content, .. } = &resolved.messages[2] else {
            panic!()
        };
        let Content::Text(text) = &content[0] else {
            panic!()
        };
        let value: Value = serde_json::from_str(text)?;
        assert_eq!(value["content"], "TkcN");
        assert_eq!(value["encoding"], "base64");
        Ok(())
    })
    .await
}
