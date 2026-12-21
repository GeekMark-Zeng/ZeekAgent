use super::*;

fn owner(req: &Call, op: &str, session: &str) -> Call {
    let mut resource = Call::new(op);
    resource.epoch = req.epoch.clone();
    resource
        .path
        .insert("session_id".into(), session.to_string());
    resource
}

fn stop(db: &Connection, req: &Call, session: &str) -> Result<Value> {
    let mut cmd = owner(req, "stopSession", session);
    cmd.version =
        conversations::handle(db, &owner(req, "getSession", session))?.body["version"].as_i64();
    cmd.body = json!({"expected_version":cmd.version});
    Ok(conversations::handle(db, &cmd)?.body)
}

#[tokio::test]
async fn stopping_queued_work_only_cancels_the_owned_session() {
    setup(async |svc| {
        let first = svc.start("Stop this", None, false).await?;
        let other = svc.start("Keep this", None, false).await?;
        svc.write(move |db, req| {
            let id = first["session"]["id"].as_str().unwrap();
            let before = conversations::handle(db, &owner(req, "getSessionActivity", id))?.body;
            assert_eq!(before["can_delete"], false);
            let after = stop(db, req, id)?;
            assert_eq!(after["can_delete"], true, "{after}");
            assert_eq!(after["resources"], json!([]));
            Ok(())
        })
        .await?;
        assert_eq!(svc.lease().await?.session_id, other["session"]["id"]);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn running_work_remains_a_blocker_until_its_worker_settles() {
    setup(async |svc| {
        svc.start("Still running", None, false).await?;
        let lease = svc.lease().await?;
        let key = lease.session_id.clone();
        let report = svc.write(move |db, req| stop(db, req, &key)).await?;
        assert_eq!(report["can_delete"], false);
        assert!(
            report["resources"]
                .as_array()
                .unwrap()
                .iter()
                .any(|r| r["kind"] == "run"
                    && r["id"] == lease.run_id
                    && r["status"] == "cancelling")
        );
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn stopping_with_a_stale_version_cannot_interrupt_newer_work() {
    setup(async |svc| {
        let first = svc.start("Still active", None, false).await?;
        let mut cmd = owner(
            &svc.command("stop"),
            "stopSession",
            first["session"]["id"].as_str().unwrap(),
        );
        cmd.version = Some(999);
        cmd.body = json!({"expected_version":999});
        assert_eq!(svc.post(cmd, "wrongVersion").await.unwrap_err().status, 412);
        assert_eq!(svc.lease().await?.session_id, first["session"]["id"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn session_tree_returns_only_its_branch_and_a_snapshot_cursor() {
    setup(async |svc| {
        let first = svc.start("Tree", None, false).await?;
        svc.start("Outside", None, false).await?;
        svc.write(move |db, req| {
            let id = first["session"]["id"].as_str().unwrap();
            let tree = conversations::handle(db, &owner(req, "getSessionTree", id))?.body;
            assert_eq!(tree["root_session_id"], id);
            assert_eq!(tree["sessions"].as_array().unwrap().len(), 1);
            assert!(tree["snapshot_cursor"].is_string());
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn abandonment_requires_a_settled_development() {
    setup(async |svc| {
        svc.start("Hold", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let mut drop = Call::new("abandonDevelopment");
            drop.epoch = req.epoch.clone();
            let (id, revision): (String, i64) = db.query_row(
                "SELECT id,revision FROM zeek_developments WHERE session_id=?",
                [&lease.session_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )?;
            drop.path.insert("development_id".into(), id);
            drop.version = Some(revision);
            assert_eq!(conversations::handle(db, &drop).unwrap_err().status, 409);
            Ok(())
        })
        .await
    })
    .await
}

async fn remove(svc: &Fixture<'_>, mut req: Call, key: &str) -> Result<Reply> {
    let token = RequestKey::new("DELETE", &req.operation, key, &req)?;
    req.body = Value::Null;
    svc.store
        .mutate(req, token, conversations::prepare, conversations::handle)
        .await
}

async fn delete_call(svc: &Fixture<'_>, session: &str) -> Result<Call> {
    let get = owner(&svc.command("lookup"), "getSession", session);
    let mut delete = owner(&get, "deleteSession", session);
    delete.version = svc
        .store
        .read(move |db| Ok(conversations::handle(db, &get)?.body["version"].as_i64()))
        .await?;
    Ok(delete)
}

async fn make_workspace(svc: &Fixture<'_>, name: &str) -> Result<Value> {
    let folder = svc.projects.join(name);
    std::fs::create_dir(&folder).unwrap();
    let mut create = svc.command("createWorkspace");
    create.body = json!({"root_path":folder,"description":"Old authority","aliases":[name]});
    Ok(svc.post(create, name).await?.body)
}

#[tokio::test]
async fn deletion_is_denied_until_execution_is_idle() {
    setup(async |svc| {
        let first = svc.start("Live", None, false).await?;
        let id = first["session"]["id"].as_str().unwrap();
        let erase = delete_call(svc, id).await?;
        assert_eq!(remove(svc, erase, "tooSoon").await.unwrap_err().status, 409);
        assert_eq!(svc.lease().await?.session_id, id);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_tombstone_retires_old_creations_but_allows_only_its_own_cleanup() {
    setup(async |svc| {
        let first = svc.start("Retire", None, false).await?;
        let id = first["session"]["id"].as_str().unwrap().to_owned();
        let tmp = id.clone();
        svc.write(move |db, req| stop(db, req, &tmp)).await?;
        let erase = delete_call(svc, &id).await?;
        let answer = remove(svc, erase, "once").await?;
        assert_eq!(answer.status, 202);
        assert_eq!(
            svc.start("Retire", None, false).await.unwrap_err().status,
            410
        );
        svc.write(move |db, req| {
            assert_eq!(
                conversations::handle(db, &owner(req, "getSession", &id))
                    .unwrap_err()
                    .status,
                404
            );
            let lease = execution::claim_job(db, req, "cleaner", &["session_delete"])?.unwrap();
            assert_eq!(lease.session_id.as_deref(), Some(id.as_str()));
            assert_eq!(lease.job_id, answer.body["job_id"]);
            assert!(!execution::job_ready(db, &["session_delete"])?);
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn workspace_retirement_preserves_files_and_releases_only_its_catalog_alias() {
    setup(async |svc| {
        let workspace = make_workspace(svc, "Archive").await?;
        let file = svc.projects.join("Archive").join("user.md");
        std::fs::write(&file, "Not managed by the service").unwrap();
        let mut cmd = svc.command("deleteWorkspace");
        cmd.path.insert(
            "workspace_id".into(),
            workspace["id"].as_str().unwrap().into(),
        );
        cmd.version = workspace["version"].as_i64();
        let receipt = remove(svc, cmd, "removeWorkspace").await?;
        assert_eq!(receipt.status, 204);
        assert_eq!(
            std::fs::read_to_string(&file).unwrap(),
            "Not managed by the service"
        );
        let mut create = svc.command("createWorkspace");
        create.body = json!({"root_path":file.parent().unwrap(),"aliases":["Archive"]});
        let fresh = svc.post(create, "newOwner").await?.body;
        assert_ne!(fresh["id"], workspace["id"]);
        Ok(())
    })
    .await
}

fn relocate(svc: &Fixture<'_>, ws: &Value, path: &Path) -> Call {
    let mut req = svc.command("reassociateWorkspace");
    req.path
        .insert("workspace_id".into(), ws["id"].as_str().unwrap().into());
    req.body = json!({"root_path":path});
    req.version = ws["version"].as_i64();
    req
}

#[tokio::test]
async fn relocation_resets_the_old_profile_and_invalidates_its_directory_epoch() {
    setup(async |svc| {
        let ws = make_workspace(svc, "From").await?;
        let to = svc.projects.join("To");
        std::fs::create_dir(&to).unwrap();
        let request = relocate(svc, &ws, &to);
        let receipt = svc.post(request, "move").await?;
        assert_eq!(receipt.body["id"], ws["id"]);
        assert_eq!(
            std::fs::canonicalize(receipt.body["root_path"].as_str().unwrap()).unwrap(),
            to.canonicalize().unwrap()
        );
        assert!(receipt.body["aliases"].as_array().is_none_or(Vec::is_empty));
        assert!(receipt.body["description"].is_null() || receipt.body["description"] == "");
        assert_eq!(receipt.body["configuration_version"], 2);
        let name = ws["id"].as_str().unwrap().to_string();
        svc.write(move |db, _| {
            let latest: i64 = db.query_row(
                "SELECT location_epoch FROM zeek_workspaces WHERE id=?",
                [name],
                |r| r.get(0),
            )?;
            assert_eq!(latest, 2);
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn relocation_does_not_transfer_a_live_session_to_another_directory() {
    setup(async |svc| {
        let old = make_workspace(svc, "Busy").await?;
        svc.start("Do not change the root", old["id"].as_str(), false)
            .await?;
        let fresh = svc.projects.join("Fresh");
        std::fs::create_dir(&fresh).unwrap();
        let req = relocate(svc, &old, &fresh);
        assert_eq!(svc.post(req, "live").await.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn relocation_cannot_claim_an_already_registered_directory() {
    setup(async |svc| {
        let a = make_workspace(svc, "First").await?;
        make_workspace(svc, "Taken").await?;
        let req = relocate(svc, &a, &svc.projects.join("Taken"));
        assert_eq!(svc.post(req, "collide").await.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

async fn clean(svc: &Fixture<'_>, id: &str) -> Result<Value> {
    let tmp = id.to_owned();
    svc.write(move |db, req| stop(db, req, &tmp)).await?;
    let erase = delete_call(svc, id).await?;
    let receipt = remove(svc, erase, &format!("erase-{id}")).await?;
    let job = receipt.body["job_id"].as_str().unwrap().to_owned();
    let lease = svc
        .write(|db, req| {
            Ok(execution::claim_job(db, req, "cleanup", &["session_delete"])?.unwrap())
        })
        .await?;
    assert_eq!(lease.job_id, job);
    conversations::run_job(
        svc.store,
        svc.command("cleanup"),
        lease,
        &zeekagent_models::client::Cancellation::new(),
    )
    .await?;
    svc.write(move |db, _| {
        let text: String = db.query_row(
            "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
            [job],
            |r| r.get(0),
        )?;
        let result: Value = serde_json::from_str(&text)?;
        let progress: Option<i64> =
            db.query_row("SELECT max(phase) FROM zeek_reclamations", [], |r| r.get(0))?;
        assert_eq!(
            result["status"], "succeeded",
            "cleanup stopped at {progress:?}, {result}"
        );
        assert!(!db.prepare("PRAGMA foreign_key_check")?.exists([])?);
        Ok(result["result"].clone())
    })
    .await
}

#[tokio::test]
async fn cleanup_reclaims_a_private_message_and_its_attachment() {
    setup(async |svc| {
        let first = svc.start("Private", None, false).await?;
        let id = first["session"]["id"].as_str().unwrap();
        let result = zeekagent_storage::artifacts::upload(
            svc.store,
            json!({"session_id":id,"filename":"private.md"}),
            "private",
            b"Private attachment".to_vec(),
            "text/plain".into(),
        )
        .await?;
        let file = svc.store.directory().join("blobs").join(
            result.body["digest"]
                .as_str()
                .unwrap()
                .trim_start_matches("sha256:"),
        );
        assert!(file.is_file());
        let summary = clean(svc, id).await?;
        assert_eq!(summary["deleted_messages"], 1);
        assert_eq!(summary["deleted_artifacts"], 1);
        assert_eq!(summary["deleted_blobs"], 1);
        assert!(!file.exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cleanup_never_removes_an_identical_blob_owned_by_another_session() {
    setup(async |svc| {
        let first = svc.start("Duplicate file", None, false).await?;
        let second = svc.start("Survivor", None, false).await?;
        let raw = b"identical";
        let mut artifact = String::new();
        for owner in [&first, &second] {
            let id = owner["session"]["id"].as_str().unwrap();
            let resource = zeekagent_storage::artifacts::upload(
                svc.store,
                json!({"session_id":id,"filename":"file.txt"}),
                &format!("upload-{id}"),
                raw.to_vec(),
                "text/plain".into(),
            )
            .await?;
            artifact = resource.body["id"].as_str().unwrap().to_owned();
        }
        let summary = clean(svc, first["session"]["id"].as_str().unwrap()).await?;
        assert_eq!(summary["deleted_blobs"], 0);
        assert_eq!(
            zeekagent_storage::artifacts::download(svc.store, artifact)
                .await?
                .1,
            raw
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cleanup_with_an_unclaimed_copy_preserves_the_actual_working_directory() {
    setup(async |svc| {
        let workspace = make_workspace(svc, "Unclaimed").await?;
        let file = svc.projects.join("Unclaimed").join("source.rs");
        std::fs::write(&file, "fn main(){}").unwrap();
        let session = svc
            .start("Do not change files", workspace["id"].as_str(), false)
            .await?;
        let report = clean(svc, session["session"]["id"].as_str().unwrap()).await?;
        assert_eq!(report["deleted_working_copies"], 1);
        assert_eq!(std::fs::read_to_string(file).unwrap(), "fn main(){}");
        Ok(())
    })
    .await
}

async fn preview(svc: &Fixture<'_>, parent: &str, msg: &str) -> Result<Value> {
    let mut call = owner(&svc.command("preview"), "previewFork", parent);
    call.body = json!({"message_id":msg,"expected_message_version":1});
    Ok(svc.post(call, &format!("preview-{msg}")).await?.body)
}

async fn fork(svc: &Fixture<'_>, parent: &str, preview: &Value) -> Result<execution::JobLease> {
    let mut call = owner(&svc.command("fork"), "createFork", parent);
    call.body = json!({"preview_id":preview["preview_id"],"history_prefix_hash":preview["history_prefix_hash"]});
    let answer = svc.post(call, "forkOnce").await?;
    let job = svc
        .write(|db, req| Ok(execution::claim_job(db, req, "fork", &["fork"])?.unwrap()))
        .await?;
    assert_eq!(answer.body["job_id"], job.job_id);
    Ok(job)
}

async fn selected(svc: &Fixture<'_>, parent: &str) -> Result<String> {
    let lookup = parent.to_owned();
    svc.store.read(move|db|Ok(db.query_row(
        "SELECT message_id FROM zeek_session_messages WHERE session_id=? ORDER BY ordinal DESC LIMIT 1",
        [lookup],|r|r.get(0))?)).await
}

#[tokio::test]
async fn fork_retains_an_exact_version_when_its_parent_is_purged() {
    setup(async |svc| {
        let session = svc.start("Preserve the original", None, false).await?;
        let id = session["session"]["id"].as_str().unwrap();
        let msg = selected(svc, id).await?;
        let cut = preview(svc, id, &msg).await?;
        assert_eq!(cut["projection_boundary"], msg);
        let lease = fork(svc, id, &cut).await?;
        let child = lease.session_id.clone().unwrap();
        conversations::run_job(
            svc.store,
            svc.command("fork"),
            lease,
            &zeekagent_models::client::Cancellation::new(),
        )
        .await?;
        assert_eq!(clean(svc, id).await?["retained_shared_messages"], 1);
        assert_eq!(selected(svc, &child).await?, msg);
        let req = owner(&svc.command("read"), "listMessages", &child);
        let messages = svc
            .store
            .read(move |db| conversations::handle(db, &req))
            .await?
            .body;
        assert_eq!(
            messages["items"][0]["content_blocks"][0]["text"],
            "Preserve the original"
        );
        assert_eq!(clean(svc, &child).await?["deleted_messages"], 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn fork_rejects_a_changed_prefix_and_a_different_source() {
    setup(async |svc| {
        let left = svc.start("Left", None, false).await?;
        let right = svc.start("Right", None, false).await?;
        let id = left["session"]["id"].as_str().unwrap();
        let msg = selected(svc, id).await?;
        let mut cut = preview(svc, id, &msg).await?;
        for (source, key, status) in [
            (right["session"]["id"].as_str().unwrap(), "cross", 404),
            (id, "changed", 409),
        ] {
            let mut cmd = owner(&svc.command("fork"), "createFork", source);
            cmd.body =
                json!({"preview_id":cut["id"],"history_prefix_hash":cut["history_prefix_hash"]});
            assert_eq!(svc.post(cmd, key).await.unwrap_err().status, status);
            cut["history_prefix_hash"] = json!("invalid");
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn fork_keeps_the_timeline_but_never_projects_an_open_tool_group() {
    setup(async|svc|{
        let source=svc.start("History",None,false).await?;
        let id=source["session"]["id"].as_str().unwrap();
        let earlier=selected(svc,id).await?;
        let parent=id.to_owned();
        let call=svc.write(move|db,req|conversations::append_message(db,req,conversations::NewMessage{
            session_id:&parent,turn_id:None,invocation_id:None,attempt_id:None,role:"assistant",agent_name:None,
            status:"completed",source_ids:vec![],blocks:vec![json!({"type":"tool_call",
                "tool_name":"read_file","tool_call_id":"call","text":"{}"})]
        })).await?;
        let msg=call["id"].as_str().unwrap();
        let cut=preview(svc,id,msg).await?;
        assert_eq!(cut["projection_boundary"],earlier);
        assert_eq!(cut["omitted_open_group_ids"],json!([msg]));
        let lease=fork(svc,id,&cut).await?;
        let flags=svc.store.read(move|db|{
            let mut stmt=db.prepare("SELECT context_visible FROM zeek_session_messages WHERE session_id=? ORDER BY ordinal")?;
            Ok(stmt.query_map([lease.session_id.unwrap()],|r|r.get::<_,bool>(0))?.collect::<rusqlite::Result<Vec<_>>>()?)
        }).await?;
        assert_eq!(flags,vec![true,false]);
        Ok(())
    }).await
}

#[tokio::test]
async fn fork_uses_a_new_fenced_copy_without_substituting_the_earlier_file_boundary() {
    setup(async |svc| {
        super::copies::register(svc, "Forkable").await?;
        let (original, target) = super::copies::capture(svc).await?;
        let parent = target.session_id.clone();
        let previous = target.working_copy_id.clone();
        let initial = target.snapshot_id.clone();
        super::copies::close(svc, original, super::copies::empty(svc, target).await?).await?;
        let msg = selected(svc, &parent).await?;
        let cut = preview(svc, &parent, &msg).await?;
        assert!(cut["file_snapshot_ref"].is_null());
        assert_eq!(cut["available_snapshot_ids"], json!([initial]));
        let lease = fork(svc, &parent, &cut).await?;
        let work = lease.clone();
        let expected = svc
            .write(move |db, req| execution::copy_target(db, req, &work))
            .await?;
        assert_ne!(expected.working_copy_id, previous);
        let copy = super::copies::empty(svc, expected).await?;
        let result = super::copies::close(svc, lease, copy).await?;
        assert_eq!(result["result"]["kind"], "fork");
        assert_eq!(result["result"]["projection_boundary"], msg);
        Ok(())
    })
    .await
}
