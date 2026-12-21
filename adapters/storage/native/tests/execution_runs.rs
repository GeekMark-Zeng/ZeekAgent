//! Contract checks against the same single writer, immutable bindings and
//! durable projections as the candidate service. Endpoints are offline.
#[path = "execution_runs/artifacts.rs"]
mod artifacts;
#[path = "execution_runs/changes.rs"]
mod changes;
#[cfg(windows)]
#[path = "execution_runs/changesets.rs"]
mod changesets;
#[path = "execution_runs/copies.rs"]
mod copies;
#[path = "execution_runs/exports.rs"]
mod exports;
#[cfg(windows)]
#[path = "execution_runs/git_jobs.rs"]
mod git_jobs;
#[path = "execution_runs/inputs.rs"]
mod inputs;
#[path = "execution_runs/journal.rs"]
mod journal;
#[path = "execution_runs/lifecycle.rs"]
mod lifecycle;
#[path = "execution_runs/metrics.rs"]
mod metrics;
#[path = "execution_runs/permissions.rs"]
mod permissions;
#[path = "execution_runs/replay.rs"]
mod replay;
#[path = "execution_runs/streams.rs"]
mod streams;
#[path = "execution_runs/titles.rs"]
mod titles;
#[path = "execution_runs/transfers.rs"]
mod transfers;
#[cfg(windows)]
#[path = "execution_runs/workspace.rs"]
mod workspace;
use serde_json::{Value, json};
use std::path::Path;
use zeekagent_storage::{
    Call, Error, Reply, RequestKey, Result, Store, conversations,
    execution::{self, Action, Lease, Limits, Outcome},
    providers,
    rusqlite::Connection,
};

struct Fixture<'a> {
    store: &'a Store,
    projects: &'a Path,
}

async fn setup(check: impl AsyncFnOnce(&Fixture<'_>) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    let projects = temp.path().join("projects");
    std::fs::create_dir(&projects).unwrap();
    let svc = Fixture {
        store: &store,
        projects: &projects,
    };
    svc.write(|db,req|{
        let mut provider=Call::new("createProvider");
        provider.epoch=req.epoch.clone();
        provider.body=json!({
            "write_scope":{"scope":"user"},"enabled":true,
            "definition":{"name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
                  "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
                    "context_window_tokens":32000,"max_output_tokens":4096}]}
        });
        providers::handle(db,&provider)?;
        db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','fixture/model')",[])?;
        Ok(())
    }).await.unwrap();
    let result = check(&svc).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

impl Fixture<'_> {
    fn command(&self, op: &str) -> Call {
        let mut req = Call::new(op);
        req.epoch = self.store.epoch().to_owned();
        req
    }

    async fn write<T: Send + 'static>(
        &self,
        f: impl FnOnce(&Connection, &Call) -> Result<T> + Send + 'static,
    ) -> Result<T> {
        let req = self.command("worker");
        self.store.write(move |db| f(db, &req)).await
    }

    async fn start(&self, name: &str, workspace: Option<&str>, goal: bool) -> Result<Value> {
        let mut req = self.command("createSessionFromMessage");
        req.body = json!({
            "workspace_id":workspace,"execution_mode":"trusted_local","permission_level":"workspace_full",
            "harness_mode":"sim","verification_strategy":if goal{"goal"}else{"standard"},
            "input":{"content_blocks":[{"type":"text","text":name}]}
        });
        self.post(req, name).await.map(|s| s.body)
    }

    async fn post(&self, req: Call, key: &str) -> Result<Reply> {
        let token = RequestKey::new("POST", &req.operation, key, &req)?;
        if execution::OPERATIONS.contains(&req.operation.as_str()) {
            self.store
                .mutate(req, token, |_, _| Ok(()), execution::handle)
                .await
        } else {
            self.store
                .mutate(req, token, conversations::prepare, conversations::handle)
                .await
        }
    }

    async fn get_run(&self, id: &str) -> Result<Value> {
        let name = id.to_owned();
        self.store
            .read(move |db| {
                let json: String = db.query_row(
                    "SELECT snapshot_json FROM zeek_runs WHERE id=?",
                    [name],
                    |r| r.get(0),
                )?;
                Ok(serde_json::from_str(&json)?)
            })
            .await
    }

    async fn take(&self, cap: u32) -> Result<Option<Lease>> {
        self.write(move |db, req| execution::claim(db, req, "worker", Limits::new(cap)))
            .await
    }

    async fn lease(&self) -> Result<Lease> {
        self.take(5)
            .await?
            .ok_or_else(|| Error::invalid("Expected an eligible run."))
    }

    async fn apply(&self, lease: &Lease, action: Action) -> Result<Value> {
        let own = lease.clone();
        self.write(move |db, req| execution::apply(db, req, &own, action))
            .await
    }

    async fn checkpoint(&self, lease: &Lease, step: &str) -> Result<Value> {
        let own = lease.clone();
        let state =
            json!({"format":"zeekagent.runtime.v1","next":step,"generated_text":"A result"});
        self.write(move |db, req| execution::save_checkpoint(db, req, &own, state))
            .await
    }

    fn command_for(&self, run: &Value, operation: &str, mut body: Value) -> Call {
        let mut req = self.command(operation);
        req.version = run["version"].as_i64();
        req.path
            .insert("run_id".into(), run["id"].as_str().unwrap().into());
        body["expected_generation"] = run["generation"].clone();
        if operation != "submitRunInput" {
            body["expected_version"] = run["version"].clone();
        }
        req.body = body;
        req
    }
}

fn finish(outcome: Outcome) -> Action {
    Action::Finish {
        outcome,
        reason: None,
    }
}

#[tokio::test]
async fn claim_is_serialized_per_session_and_steers_the_snapshot() {
    setup(async |svc| {
        let first = svc.start("First", None, false).await?;
        let session = first["session"]["id"].as_str().unwrap().to_owned();
        let mut extra = svc.command("createTurn");
        extra.path.insert("session_id".into(), session.clone());
        extra.body = json!({"input":{"content_blocks":[{"type":"text","text":"Next request"}]}});
        let second = svc.post(extra, "second").await?.body;
        let (a, b) = tokio::join!(svc.take(2), svc.take(2));
        let owned = a?.xor(b?).unwrap();
        assert_eq!(owned.run_id, first["run"]["run_id"]);
        assert_eq!(owned.session_id, session);
        let check = owned.clone();
        svc.write(move |db, req| {
            assert_eq!(
                execution::validate_lease(db, req, &check)?["status"],
                "running"
            );
            let owner: String = db.query_row(
                "SELECT active_run_id FROM zeek_sessions WHERE id=?",
                [&check.session_id],
                |r| r.get(0),
            )?;
            assert_eq!(owner, check.run_id);
            Ok(())
        })
        .await?;
        svc.apply(&owned, finish(Outcome::Failed)).await?;
        assert_eq!(svc.lease().await?.run_id, second["run_id"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn simultaneous_claimers_respect_the_shared_execution_limit() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        svc.start("Second", None, false).await?;
        let (a, b) = tokio::join!(svc.take(1), svc.take(1));
        let owns = a?.xor(b?).unwrap();
        assert!(svc.take(1).await?.is_none());
        svc.checkpoint(&owns, "continue").await?;
        svc.apply(
            &owns,
            Action::Pause {
                reason: "Pending inspection".into(),
            },
        )
        .await?;
        assert_ne!(owns.run_id, svc.lease().await?.run_id);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_registered_workspace_needs_its_own_confirmed_base_copy() {
    setup(async |svc| {
        let mut req = svc.command("createWorkspace");
        req.body = json!({"root_path":svc.projects});
        let project = svc.post(req, "workspace").await?.body;
        svc.start("First", project["id"].as_str(), false).await?;
        assert!(svc.take(1).await?.is_none());
        svc.write(|db, _| {
            db.execute("UPDATE zeek_working_copies SET status='ready'", [])?;
            Ok(())
        })
        .await?;
        assert!(svc.take(1).await?.is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_revoked_model_binding_cannot_be_claimed() {
    setup(async |svc|{
        let initial=svc.start("First",None,false).await?;
        svc.write(|db,_|{
            db.execute("UPDATE zeek_providers SET entry_json=json_set(entry_json,'$.enabled',json('false'))",[])?;
            Ok(())
        }).await?;
        assert!(svc.take(5).await?.is_none());
        let row=svc.get_run(initial["run"]["run_id"].as_str().unwrap()).await?;
        assert_eq!(row["status"],"recovery_required");
        Ok(())
    }).await
}

#[tokio::test]
async fn terminal_success_requires_a_verification_source_and_decision() {
    setup(async |svc| {
        svc.start("Build", None, true).await?;
        let lease = svc.lease().await?;
        let conflict = svc
            .apply(&lease, finish(Outcome::Succeeded))
            .await
            .unwrap_err();
        assert_eq!(conflict.status, 409);
        let run = lease.clone();
        svc.write(move |db, req| {
            assert!(
                execution::record_disposition(db, req, &run, "not_required", "intent", json!({}))
                    .is_err()
            );
            // A prior decision survived but its assessment is no longer current.
            db.execute(
                "INSERT INTO zeek_run_dispositions(run_id,generation,config_digest,input_revision,decision,
                    source_id,details_json,created_at) VALUES(?1,?2,?3,0,'verified','superseded','{}',?4)",
                zeekagent_storage::rusqlite::params![run.run_id,run.generation,run.run["config_digest"].as_str(),req.now]
            )?;
            Ok(())
        })
        .await?;
        assert!(svc.apply(&lease, finish(Outcome::Succeeded)).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn explicit_chat_disposition_can_finish_without_a_formal_review() {
    setup(async |svc| {
        svc.start("Hello", None, false).await?;
        let lease = svc.lease().await?;
        let run = lease.clone();
        svc.write(move |db, req| {
            execution::record_disposition(
                db,
                req,
                &run,
                "not_required",
                "intent:chat",
                json!({"kind":"question"}),
            )
        })
        .await?;
        assert_eq!(
            svc.apply(&lease, finish(Outcome::Succeeded)).await?["status"],
            "succeeded"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn stale_cancellation_within_a_generation_wins_over_normal_progress() {
    setup(async |svc| {
        svc.start("Work", None, false).await?;
        let owned = svc.lease().await?;
        let request = svc.command_for(&owned.run, "cancelRun", json!({}));
        svc.checkpoint(&owned, "during_work").await?;
        let cancelled = svc.post(request, "stop").await?.body;
        assert_eq!(cancelled["status"], "cancelling");
        assert!(svc.apply(&owned, finish(Outcome::Succeeded)).await.is_err());
        assert_eq!(
            svc.apply(&owned, finish(Outcome::Cancelled)).await?["status"],
            "cancelled"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn confirmed_checkpoint_binds_and_verifies_the_full_history() {
    setup(async |svc|{
        svc.start("First",None,false).await?;
        let lease=svc.lease().await?;
        let first=svc.checkpoint(&lease,"first").await?;
        let second=svc.checkpoint(&lease,"second").await?;
        assert_eq!(second["parent"]["reference"],first["reference"]);
        assert_eq!(svc.checkpoint(&lease,"second").await?,second);
        let pending=svc.apply(&lease,Action::Pause{reason:"Review".into()}).await?;
        let resume=||svc.command_for(&pending,"resumeRun",json!({"action":"continue",
            "checkpoint_ref":pending["checkpoint_ref"]}));
        let original=first["reference"]["checkpoint_id"].as_str().unwrap().to_owned();
        svc.write(move |db,_|{
            db.execute("UPDATE zeek_run_checkpoints SET snapshot_json=json_set(snapshot_json,'$.state.next','lost')
                WHERE checkpoint_id=?",[original])?;
            Ok(())
        }).await?;
        assert_eq!(svc.post(resume(),"resume").await.unwrap_err().status,409);
        assert!(svc.take(1).await?.is_none());
        Ok(())
    }).await
}

#[tokio::test]
async fn paused_runs_do_not_restart_until_explicitly_queued() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        let verified = svc.checkpoint(&lease, "next").await?;
        let paused = svc
            .apply(
                &lease,
                Action::Pause {
                    reason: "Review".into(),
                },
            )
            .await?;
        let recovered = svc.write(execution::recover).await?;
        assert!(recovered.is_empty());
        assert!(svc.take(5).await?.is_none());
        let resume = svc.command_for(
            &paused,
            "resumeRun",
            json!({"action":"continue",
            "checkpoint_ref":paused["checkpoint_ref"]}),
        );
        let saved = svc.post(resume, "resume").await?.body;
        assert_eq!(saved["status"], "paused");
        let next = svc.lease().await?;
        assert_eq!(lease.run_id, next.run_id);
        assert_ne!(lease.token, next.token);
        assert!(svc.apply(&lease, finish(Outcome::Failed)).await.is_err());
        svc.store
            .read(move |db| {
                assert_eq!(execution::checkpoint(db, &next)?.unwrap(), verified);
                Ok(())
            })
            .await
    })
    .await
}
