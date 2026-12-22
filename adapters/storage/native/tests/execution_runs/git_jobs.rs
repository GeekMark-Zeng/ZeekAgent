use super::*;
use std::{fs, os::windows::process::CommandExt, process::Command};

fn git(root: &Path, args: &[&str]) -> String {
    let run = Command::new(r"C:\Program Files\Git\mingw64\bin\git.exe")
        .env_clear()
        .env("SystemRoot", r"C:\Windows")
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_CONFIG_GLOBAL", "NUL")
        .current_dir(root)
        .creation_flags(0x08000000)
        .args([
            "-c",
            "core.hooksPath=NUL",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@localhost",
        ])
        .args(args)
        .output()
        .unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    String::from_utf8(run.stdout).unwrap().trim_end().into()
}

fn repo(path: &Path) -> String {
    git(path, &["init", "-q", "-b", "main"]);
    git(path, &["commit", "--allow-empty", "-qm", "seed"]);
    git(path, &["rev-parse", "HEAD"])
}

#[tokio::test]
async fn only_a_verified_repository_root_becomes_a_worktree() {
    setup(async |svc| {
        copies::register(svc, "git-root").await?;
        let root = svc.projects.join("git-root");
        let head = repo(&root);
        let (job, target) = copies::capture(svc).await?;
        let copy = target.working_copy_id.clone();
        let baseline = copies::empty(svc, target).await?;
        copies::close(svc, job, baseline).await?;
        let mut query = svc.command("getWorkingCopy");
        query.path.insert("copy_id".into(), copy);
        let result = svc
            .store
            .read(move |db| conversations::handle(db, &query))
            .await?
            .body;
        assert_eq!(result["kind"], "worktree");
        assert_eq!(result["base_head"], head);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_subdirectory_never_gains_git_write_access_over_its_siblings() {
    setup(async |svc| {
        let parent = repo(svc.projects);
        copies::register(svc, "project").await?;
        fs::write(svc.projects.join("outside"), b"private").unwrap();
        let (job, target) = copies::capture(svc).await?;
        let copy = target.working_copy_id.clone();
        let baseline = copies::empty(svc, target).await?;
        copies::close(svc, job, baseline).await?;
        let mut query = svc.command("getWorkingCopy");
        query.path.insert("copy_id".into(), copy);
        let result = svc
            .store
            .read(move |db| conversations::handle(db, &query))
            .await?
            .body;
        assert_eq!(result["kind"], "snapshot");
        assert_eq!(result["base_head"], parent);
        Ok(())
    })
    .await
}

use zeekagent_models::client::Cancellation;
use zeekagent_storage::execution::JobLease;

async fn fixture(svc: &Fixture<'_>) -> Result<(std::path::PathBuf, String, String)> {
    let path = svc.projects.join("project");
    fs::create_dir(&path).unwrap();
    let head = repo(&path);
    let mut req = svc.command("createWorkspace");
    req.body = json!({"root_path":path});
    let row = svc.post(req, "git-workspace").await?.body;
    Ok((path, row["id"].as_str().unwrap().into(), head))
}

async fn queue(svc: &Fixture<'_>, workspace: &str, key: &str, args: Value) -> Result<String> {
    let mut req = svc.command("createGitOperation");
    req.path.insert("workspace_id".into(), workspace.into());
    req.body = args;
    let token = RequestKey::new("POST", &req.operation, key, &req)?;
    let response = conversations::transfer(svc.store, req, token).await?;
    assert_eq!(response.status, 202);
    Ok(response.body["job_id"].as_str().unwrap().to_owned())
}

async fn claim(svc: &Fixture<'_>) -> Result<JobLease> {
    svc.write(|db, req| {
        execution::claim_job(db, req, "git-worker", &["git"])?.ok_or_else(Error::missing)
    })
    .await
}

async fn status(svc: &Fixture<'_>, id: &str) -> Result<Value> {
    let id = id.to_owned();
    svc.store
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

async fn finish(svc: &Fixture<'_>, id: &str) -> Result<Value> {
    let work = claim(svc).await?;
    assert_eq!(work.job_id, id);
    conversations::run_job(
        svc.store,
        svc.command("git"),
        work,
        &Cancellation::default(),
    )
    .await?;
    status(svc, id).await
}

fn commit(target: &str, head: &str) -> Value {
    json!({"action":"commit","target":target,"branch":"main","expected_head":head,"message":"Reviewed commit"})
}

#[tokio::test]
async fn workspace_commit_preserves_unselected_files_and_publishes_one_receipt() {
    setup(async |svc| {
        let (path, ws, head) = fixture(svc).await?;
        fs::write(path.join("tracked.txt"), b"Staged change\n").unwrap();
        git(&path, &["add", "tracked.txt"]);
        fs::write(path.join("untracked.txt"), b"Untracked\n").unwrap();
        let command = commit(&ws, &head);
        let id = queue(svc, &ws, "submit", command.clone()).await?;
        let job = finish(svc, &id).await?;
        assert_eq!(job["status"], "succeeded", "{job}");
        assert_eq!(git(&path, &["log", "-1", "--format=%s"]), "Reviewed commit");
        assert_eq!(git(&path, &["show", "HEAD:tracked.txt"]), "Staged change");
        assert_eq!(git(&path, &["status", "--porcelain"]), "?? untracked.txt");
        assert_eq!(job["result"]["head"], git(&path, &["rev-parse", "HEAD"]));
        assert_eq!(id, queue(svc, &ws, "submit", command).await?);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn stale_head_does_not_admit_a_job() {
    setup(async |svc| {
        let (path, ws, head) = fixture(svc).await?;
        let response = queue(svc, &ws, "stale", commit(&ws, &"0".repeat(40)))
            .await
            .unwrap_err();
        assert_eq!(response.status, 412);
        assert_eq!(git(&path, &["rev-parse", "HEAD"]), head);
        assert!(claim(svc).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn changing_the_index_while_the_job_waits_does_not_commit_the_replacement() {
    setup(async |svc| {
        let (path, ws, head) = fixture(svc).await?;
        fs::write(path.join("tracked.txt"), b"Approved\n").unwrap();
        git(&path, &["add", "tracked.txt"]);
        let id = queue(svc, &ws, "submit", commit(&ws, &head)).await?;
        fs::write(path.join("tracked.txt"), b"Replacement\n").unwrap();
        git(&path, &["add", "tracked.txt"]);
        assert_eq!(finish(svc, &id).await?["status"], "failed");
        assert_eq!(git(&path, &["rev-parse", "HEAD"]), head);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_new_git_job_is_exclusive_with_running_work_even_in_another_session() {
    setup(async |svc| {
        let (path, ws, head) = fixture(svc).await?;
        let id = queue(svc, &ws, "submit", commit(&ws, &head)).await?;
        let lease = claim(svc).await?;
        svc.start("other", Some(&ws), false).await?;
        assert!(copies::capture(svc).await.is_err());
        conversations::run_job(
            svc.store,
            svc.command("git"),
            lease,
            &Cancellation::default(),
        )
        .await?;
        assert_eq!(status(svc, &id).await?["status"], "failed");
        assert_eq!(git(&path, &["rev-parse", "HEAD"]), head);
        copies::capture(svc).await?;
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_protected_force_push_waits_for_an_approval_bound_to_the_exact_remote_head() {
    setup(async |svc|{
        let (path,ws,head)=fixture(svc).await?;
        let remote=svc.projects.join("target.git");
        git(svc.projects,&["init","--bare","-q",remote.to_str().unwrap()]);
        git(&path,&["remote","add","origin",remote.to_str().unwrap()]);
        let id=queue(svc,&ws,"force",json!({"target":ws,"action":"push","branch":"main",
            "remote":"origin","force":true,"expected_head":head})).await?;
        let job=finish(svc,&id).await?;
        assert_eq!(job["status"],"waiting_approval","{job}");
        let approval=job["approval_ids"][0].as_str().unwrap().to_owned();
        let head:String=svc.store.read(move|db|Ok(db.query_row(
            "SELECT json_extract(o.snapshot_json,'$.target.remote_head') FROM zeek_approvals a
             JOIN zeek_operations o ON o.id=a.operation_id AND o.job_id=a.job_id
             WHERE a.id=? AND a.status='pending' AND o.status='not_started' AND o.logical_key='git-write'",
            [approval],|r|r.get(0))?)).await?;
        assert_eq!(head,"absent");
        assert!(!remote.join("refs/heads/main").exists());
        Ok(())
    }).await
}

#[tokio::test]
async fn worktree_commit_uses_the_union_of_the_frozen_project_and_current_selected_files() {
    setup(async |svc| {
        let (path, ws, _) = fixture(svc).await?;
        fs::write(path.join(".env"), b"excluded").unwrap();
        git(&path, &["add", "-f", ".env"]);
        git(&path, &["commit", "-qm", "test"]);
        let head = git(&path, &["rev-parse", "HEAD"]);
        svc.start("worktree", Some(&ws), false).await?;
        let (job, target) = copies::capture(svc).await?;
        let copy = target.working_copy_id.clone();
        let baseline = copies::empty(svc, target).await?;
        copies::close(svc, job, baseline).await?;
        fs::write(path.join("new.txt"), b"new\n").unwrap();
        fs::write(path.join(".env"), b"changed").unwrap();
        let id = queue(svc, &ws, "copy", commit(&copy, &head)).await?;
        let job = finish(svc, &id).await?;
        assert_eq!(job["status"], "succeeded", "{job}");
        assert_eq!(git(&path, &["show", "HEAD:new.txt"]), "new");
        assert_eq!(git(&path, &["show", "HEAD:.env"]), "excluded");
        assert_eq!(git(&path, &["diff", "--cached", "--name-only"]), "");
        Ok(())
    })
    .await
}

async fn lost_receipt(abort: bool) {
    use zeekagent_storage::{artifacts, effects};
    setup(async |svc|{
        let (path,ws,head)=fixture(svc).await?;
        fs::write(path.join("tracked.txt"),b"one\n").unwrap();
        git(&path,&["add","tracked.txt"]);
        let id=queue(svc,&ws,"lost",commit(&ws,&head)).await?;
        svc.write(|db,_|{
            db.execute_batch("CREATE TEMP TRIGGER lose_receipt BEFORE UPDATE OF status ON zeek_operations
                WHEN old.status='running' AND new.status='succeeded'
                BEGIN SELECT raise(ABORT,'interrupted'); END;")?;
            Ok(())
        }).await?;
        let job=finish(svc,&id).await?;
        assert_eq!(job["status"],"recovery_required","{job}");
        let observed=git(&path,&["rev-parse","HEAD"]);
        assert_ne!(observed,head);
        let op=svc.write(|db,req|{
            db.execute_batch("DROP TRIGGER lose_receipt")?;
            assert_eq!(effects::recover(db,req)?,1);
            let operation:String=db.query_row("SELECT id FROM zeek_operations WHERE status='unknown'",[],|r|r.get(0))?;
            effects::get(db,&operation)
        }).await?;
        let mut resume=svc.command("resumeJob");
        resume.path.insert("job_id".into(),id.clone());
        resume.version=job["version"].as_i64();
        resume.body=json!({"expected_version":job["version"]});
        let resume=svc.write(move|db,_|{
            assert_eq!(execution::handle(db,&resume).err().unwrap().status,409);
            Ok(resume)
        }).await?;
        let evidence=artifacts::upload(svc.store,json!({"purpose":"evidence","filename":"verified.txt"}),
            "evidence",observed.as_bytes().to_vec(),"text/plain".into()).await?.body;
        let mut req=svc.command("resolveOperation");
        req.path.insert("operation_id".into(),op["id"].as_str().unwrap().into());
        req.version=op["version"].as_i64();
        req.body=json!({"expected_version":op["version"],"action_digest":op["action_digest"],"outcome":"confirmed_succeeded",
            "note":"Verified the branch.","evidence_artifact_ids":[evidence["id"]],
            "result":{"kind":"git","operation_id":op["id"],"branch":"main","head":head,"diagnostics":[]}});
        if abort {
            req.body["outcome"]=json!("abort");
            req.body.as_object_mut().unwrap().remove("result");
        }
        let profile=svc.store.directory().to_owned();
        let prepared=svc.store.read(move |db|{
            effects::prepare_resolution(db,&mut req,&profile)?;
            Ok(req)
        }).await?;
        if abort {
            svc.write(move|db,_| effects::handle(db,&prepared)).await?;
            let closed=status(svc,&id).await?;
            assert_eq!(closed["status"],"failed");
            assert!(closed["result"].is_null());
            svc.start("Check independent work",Some(&ws),false).await?;
            copies::capture(svc).await?;
            assert_eq!(git(&path,&["rev-list","--count","HEAD"]),"2");
            return Ok(());
        }
        let mut prepared=svc.write(move|db,_|{
            assert_eq!(effects::handle(db,&prepared).err().unwrap().status,422);
            Ok(prepared)
        }).await?;
        prepared.body["result"]["head"]=json!(observed);
        svc.write(move|db,_|effects::handle(db,&prepared)).await?;
        svc.write(move|db,_|execution::handle(db,&resume)).await?;
        assert_eq!(finish(svc,&id).await?["result"]["head"],observed);
        assert_eq!(git(&path,&["rev-list","--count","HEAD"]),"2");
        Ok(())
    }).await
}

#[tokio::test]
async fn a_lost_git_receipt_requires_the_exact_prepared_head_and_never_repeats_the_commit() {
    lost_receipt(false).await;
}

#[tokio::test]
async fn aborting_an_interrupted_git_job_keeps_the_outcome_unclaimed_and_frees_the_workspace() {
    lost_receipt(true).await;
}
