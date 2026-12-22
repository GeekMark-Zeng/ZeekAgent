//! A mkdir is an effect. The operation receipt precedes registration, so a
//! crash can resume only from an authenticated observation of the same leaf.
use super::*;
use crate::{
    Store,
    conversations::workspaces,
    effects::{self, Owner},
};
use host::Guard;
use zeekagent_kernel::JobLease;
use zeekagent_models::client::Cancellation;

const CREATE: &str = "workspace-directory";
fn verify(db: &Connection, req: &Call, job: &JobLease) -> Result<()> {
    execution::validate_job_lease(db, req, job)?;
    let data = &job.payload;
    let input = field(&data["scope"], "source_input_id")?;
    if source(db, &req.epoch, input, &data["request"])? != data["scope"] {
        return Err(conflict("source_changed"));
    }
    project::valid(db, job)?;
    Ok(())
}

fn confirmed(db: &Connection, job: &JobLease) -> Result<Value> {
    let data = &job.payload;
    let binding = &data["binding"];
    if !binding["directory"].is_null() {
        return Ok(binding.clone());
    }
    let receipt =
        effects::registered(db, Owner::Job(job), CREATE)?.ok_or_else(Error::outstanding)?;
    let observed = &receipt["result"];
    if receipt["status"] != "succeeded"
        || receipt["target"] != *binding
        || observed["path"] != binding["path"]
        || observed["parent"] != binding["parent"]
        || !observed["directory"].is_object()
    {
        return Err(Error::outstanding());
    }
    Ok(observed.clone())
}

pub(crate) fn published(db: &Connection, job: &JobLease, result: &Value) -> Result<bool> {
    let binding = confirmed(db, job)?;
    let identity = &binding["directory"]["identity"];
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_workspaces WHERE id=? AND canonical_root=?
        AND json_extract(root_identity,'$.device')=? AND json_extract(root_identity,'$.inode')=?
        AND deleted_at IS NULL AND archived_at IS NULL",
        )?
        .exists(params![
            field(result, "workspace_id")?,
            field(result, "root_path")?,
            identity["volume"].as_i64(),
            identity["index"].as_i64()
        ])?)
}

fn claim(db: &Connection, req: &Call, job: &JobLease, guard: &Guard) -> Result<Option<String>> {
    verify(db, req, job)?;
    let observed = guard.snapshot();
    let expected = &job.payload["binding"];
    if expected["directory"].is_object() {
        if *expected != observed {
            return Err(conflict("directory_changed"));
        }
        crate::history::cutover::check_workspace(db, guard.path())?;
        return Ok(None);
    }
    if job.payload["request"]["create_directory"] != true {
        return Err(denied());
    }
    let owner = Owner::Job(job);
    if let Some(receipt) = effects::registered(db, owner, CREATE)?
        && receipt["status"] == "succeeded"
    {
        if confirmed(db, job)? != observed {
            return Err(conflict("directory_changed"));
        }
        crate::history::cutover::check_workspace(db, guard.path())?;
        return Ok(None);
    }
    if *expected != observed || !observed["directory"].is_null() {
        return Err(conflict("directory_changed"));
    }
    crate::history::cutover::check_workspace_creation(db, guard.path())?;
    let op = effects::register(
        db,
        req,
        owner,
        effects::Plan {
            key: CREATE,
            invocation: None,
            action: json!({"tool":"create_workspace_directory",
        "source_input_id":job.payload["scope"]["source_input_id"]}),
            target: expected.clone(),
            context: json!({"mode":"trusted_local","working_copy_id":null}),
            permission_epoch: job.payload["scope"]["control_epoch"]
                .as_u64()
                .ok_or_else(denied)?,
        },
    )?;
    effects::start(db, req, owner, &op)?;
    Ok(Some(field(&op, "id")?.to_owned()))
}

fn publish(
    db: &Connection,
    req: &Call,
    job: &JobLease,
    guard: Guard,
    observed: Value,
) -> Result<Guard> {
    verify(db, req, job)?;
    let binding = confirmed(db, job)?;
    if guard.snapshot() != binding || observed["path"] != binding["path"] {
        return Err(conflict("directory_changed"));
    }
    crate::history::cutover::check_workspace(db, guard.path())?;
    let path = field(&binding, "path")?;
    let current: Option<String> = db
        .prepare_cached(
            "SELECT id FROM zeek_workspaces WHERE canonical_root=? COLLATE NOCASE
       AND deleted_at IS NULL AND archived_at IS NULL AND root_identity=?",
        )?
        .query_row([path, &observed["identity"].to_string()], |r| r.get(0))
        .optional()?;
    let (workspace, outcome) = if let Some(id) = current {
        (id, "reused")
    } else {
        let mut call = Call::new("createWorkspace");
        call.epoch = req.epoch.clone();
        call.now = req.now.clone();
        call.body = json!({"root_path":path});
        call.prepared = observed;
        let created = workspaces::create(db, &call)?;
        let outcome = if job.payload["binding"]["directory"].is_null() {
            "created"
        } else {
            "registered"
        };
        (field(&created.body, "id")?.to_owned(), outcome)
    };
    project::complete(db, req, job, &workspace)?;
    let receipt = json!({"kind":"workspace_registration","outcome":outcome,"root_path":path,
        "workspace_id":workspace,"source_input_id":job.payload["scope"]["source_input_id"]});
    execution::complete_job(db, req, job, "succeeded", receipt, vec![])?;
    Ok(guard)
}

async fn run(store: &Store, req: &Call, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    if stop.cancelled() {
        return Err(conflict("registration_cancelled"));
    }
    let fresh = || {
        let mut call = Call::new("registerWorkspace");
        call.epoch = req.epoch.clone();
        call
    };
    let request = lease.payload["request"].clone();
    let profile = store.directory().to_path_buf();
    let guard =
        tokio::task::spawn_blocking(move || Guard::open(&host::requested(&request)?, &profile))
            .await
            .map_err(|_| Error::unavailable())??;
    let (call, job) = (fresh(), lease.clone());
    let (mut guard, op) = store
        .write(move |db| {
            let operation = claim(db, &call, &job, &guard)?;
            Ok((guard, operation))
        })
        .await?;
    if let Some(id) = op {
        let (new, done) = tokio::task::spawn_blocking(move || {
            let result = guard.create();
            (guard, result)
        })
        .await
        .map_err(|_| Error::outstanding())?;
        guard = new;
        let (status, receipt) = match &done {
            Ok(()) => (effects::Outcome::Succeeded, guard.snapshot()),
            Err(e) if e.code == "operation_result_unknown" => {
                (effects::Outcome::Unknown, Value::Null)
            }
            Err(e) => (
                effects::Outcome::Failed,
                json!({"reason":e.details["reason"]}),
            ),
        };
        let (call, job) = (fresh(), lease.clone());
        store
            .write(move |db| effects::settle(db, &call, Owner::Job(&job), &id, status, receipt))
            .await
            .map_err(|_| Error::outstanding())?;
        done?;
    }
    if stop.cancelled() {
        return Err(conflict("registration_cancelled"));
    }
    let root = field(&lease.payload["binding"], "path")?.to_owned();
    let observed = store.read(move |db| workspaces::inspect(db, &root)).await?;
    let (mut call, job) = (fresh(), lease.clone());
    store
        .write(move |db| {
            call.now = crate::utc_now();
            publish(db, &call, &job, guard, observed)
        })
        .await
        .map(drop)
}

pub(crate) async fn execute(
    store: &Store,
    mut req: Call,
    job: JobLease,
    stop: &Cancellation,
) -> Result<()> {
    if let Err(error) = run(store, &req, &job, stop).await {
        store.write(move|db|{
            let status=if error.code=="operation_result_unknown" || effects::ensure_settled(db,None,Some(&job.job_id)).is_err(){
                "recovery_required"
            }else{"failed"};
            req.now=crate::utc_now();
            execution::complete_job(db,&req,&job,status,Value::Null,vec![json!({"severity":"error",
                "code":error.details["reason"].as_str().unwrap_or(&error.code),"message":error.message})])?;
            Ok(())
        }).await?;
    }
    Ok(())
}
