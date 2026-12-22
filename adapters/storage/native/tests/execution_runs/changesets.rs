use super::*;
use sha2::{Digest, Sha256};
use std::fs;
use zeekagent_models::client::Cancellation;
use zeekagent_storage::artifacts;

fn hash(data: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(data)))
}

async fn original(svc: &Fixture<'_>) -> Result<Value> {
    copies::register(svc, "Catalog").await?;
    let (lease, target) = copies::capture(svc).await?;
    let contents = b"moved";
    let index = json!({"schema_version":1,"directories":[],"files":[
        {"path":"first.txt","byte_length":contents.len(),"digest":hash(contents),"executable":false}
    ]});
    let id = hash(&serde_json::to_vec(&index)?);
    let mut sink = execution::prepare_copy(svc.store, target.clone(), index, &id)?;
    sink.file("first.txt", contents)?;
    copies::close(svc, lease, sink.finish()?).await?;
    let mut call = svc.command("getWorkingCopy");
    call.path.insert("copy_id".into(), target.working_copy_id);
    Ok(svc
        .store
        .read(move |db| conversations::handle(db, &call))
        .await?
        .body)
}

async fn enqueue(svc: &Fixture<'_>, source: &Value, refresh: bool) -> Result<execution::JobLease> {
    let mut call = svc.command("createChangeSet");
    call.body =
        json!({"base_snapshot_id":source["base_snapshot_id"],"refresh_target_base":refresh});
    call.path
        .insert("copy_id".into(), source["id"].as_str().unwrap().into());
    call.version = source["version"].as_i64();
    let result = svc.post(call, "capture").await?;
    let lease = svc
        .write(|db, req| Ok(execution::claim_job(db, req, "capture", &["changeset"])?.unwrap()))
        .await?;
    assert_eq!(lease.job_id, result.body["job_id"]);
    assert!(svc.take(24).await?.is_none());
    Ok(lease)
}

async fn settle(svc: &Fixture<'_>, lease: execution::JobLease) -> Result<Value> {
    let key = lease.job_id.clone();
    conversations::run_job(
        svc.store,
        svc.command("runChangeSet"),
        lease,
        &Cancellation::new(),
    )
    .await?;
    svc.store
        .read(move |db| {
            let document: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [key],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&document)?)
        })
        .await
}

#[tokio::test]
async fn a_workspace_capture_keeps_unique_renames_and_real_before_after_bytes() {
    setup(async |svc| {
        let baseline = original(svc).await?;
        let root = Path::new(baseline["root_path"].as_str().unwrap());
        fs::create_dir(root.join("docs")).unwrap();
        fs::write(root.join("docs/new.txt"), b"moved").unwrap();
        fs::write(root.join("docs/hello.md"), b"hello\n").unwrap();
        fs::write(root.join("payload.bin"), b"a\0b").unwrap();
        let done = settle(svc, enqueue(svc, &baseline, false).await?).await?;
        assert_eq!(done["status"], "succeeded", "{done}");
        let key = done["result"]["changeset_id"].as_str().unwrap();
        let mut one = svc.command("getChangeSet");
        one.path.insert("changeset_id".into(), key.into());
        let summary = svc
            .store
            .read(move |db| execution::handle(db, &one))
            .await?
            .body;
        assert_eq!(summary["file_count"], 4);
        assert_eq!(summary["base_snapshot_id"], baseline["base_snapshot_id"]);
        let mut list = svc.command("listChangeSets");
        list.path.insert(
            "copy_id".into(),
            baseline["id"].as_str().unwrap().to_owned(),
        );
        let group = svc
            .store
            .read(move |db| execution::handle(db, &list))
            .await?
            .body;
        assert_eq!(group["items"][0], summary);
        let mut records = vec![];
        let mut cursor = None;
        loop {
            let mut page = svc.command("listChangeFiles");
            page.path.insert("changeset_id".into(), key.into());
            page.query.insert("limit".into(), "2".into());
            if let Some(token) = cursor {
                page.query.insert("cursor".into(), token);
            }
            let data = svc
                .store
                .read(move |db| execution::handle(db, &page))
                .await?
                .body;
            records.extend(data["items"].as_array().unwrap().iter().cloned());
            cursor = data["next_cursor"].as_str().map(str::to_owned);
            if cursor.is_none() {
                break;
            }
        }
        assert_eq!(records.len(), 4);
        assert_eq!(records[0]["path"], "docs");
        assert_eq!(records[1]["dependency_file_ids"], json!([records[0]["id"]]));
        assert_eq!(records[2]["kind"], "rename");
        assert_eq!(records[2]["old_path"], "first.txt");
        assert_eq!(records[3]["diff_omitted_reason"], "binary");
        for key in ["before_artifact_id", "after_artifact_id"] {
            let (_, data) =
                artifacts::download(svc.store, records[2][key].as_str().unwrap().to_owned())
                    .await?;
            assert_eq!(data, b"moved");
        }
        let (_, diff) = artifacts::download(
            svc.store,
            records[1]["diff_artifact_id"].as_str().unwrap().into(),
        )
        .await?;
        assert!(String::from_utf8(diff).unwrap().contains("+hello"));
        assert!(svc.take(1).await?.is_some());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn refreshing_a_baseline_cannot_overwrite_the_initial_snapshot() {
    setup(async |svc| {
        let original = original(svc).await?;
        let lease = enqueue(svc, &original, true).await?;
        let new_id = lease.payload["refreshed_snapshot_id"].clone();
        let done = settle(svc, lease).await?;
        assert_eq!(done["status"], "succeeded", "{done}");
        let mut fresh = svc.command("getWorkingCopy");
        fresh
            .path
            .insert("copy_id".into(), original["id"].as_str().unwrap().into());
        let now = svc
            .store
            .read(move |db| conversations::handle(db, &fresh))
            .await?
            .body;
        assert_eq!(now["base_snapshot_id"], new_id);
        assert_eq!(now["initial_snapshot_id"], original["base_snapshot_id"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn capture_loses_its_authority_if_permissions_were_temporarily_revoked() {
    setup(async |svc| {
        let original = original(svc).await?;
        let pending = enqueue(svc, &original, false).await?;
        svc.write(|db, _| {
            db.execute(
                "UPDATE zeek_sessions SET permission_level='workspace_readonly',version=version+1",
                [],
            )?;
            db.execute(
                "UPDATE zeek_sessions SET permission_level='workspace_full',version=version+1",
                [],
            )?;
            Ok(())
        })
        .await?;
        let done = settle(svc, pending).await?;
        assert_eq!(done["status"], "failed");
        assert!(
            !svc.store
                .read(|db| Ok(db.prepare("SELECT 1 FROM zeek_changesets")?.exists([])?))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn refreshing_a_comparison_leaves_the_fork_cursor_on_the_last_observed_tree() {
    setup(async |svc| {
        let source = original(svc).await?;
        let lease = enqueue(svc, &source, true).await?;
        let latest = lease.payload["proposal_snapshot_id"].clone();
        let recorded = settle(svc, lease).await?;
        assert_eq!(recorded["status"], "succeeded");
        let cursor = svc
            .store
            .read(move |db| {
                let id: String = db.query_row(
                    "SELECT snapshot_id FROM zeek_copy_snapshot_cursors
                 WHERE working_copy_id=? AND snapshot_epoch=effect_epoch",
                    [source["id"].as_str().unwrap()],
                    |r| r.get(0),
                )?;
                Ok(id)
            })
            .await?;
        assert_eq!(latest, cursor);
        Ok(())
    })
    .await
}
