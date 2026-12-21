use super::*;
use effects::processes;
use std::time::Instant;
use zeekagent_browser::{Artifact, BrowserJournal, Entry, JournalResult};

impl BrowserJournal for Live {
    fn authority(&self) -> JournalResult<'_, Authority> {
        Box::pin(async move {
            let owner = self.owner.clone();
            let op = self.operation.clone();
            let req = call(&self.store, "confirmBrowserOwner");
            self.store
                .read(move |db| {
                    if processes::stopping(db, &owner, &op)? {
                        return Err(invalid());
                    }
                    effects::authority(db, &req, &owner, &op)
                })
                .await
                .map_err(io::Error::other)
        })
    }

    fn persist(&self, entry: Entry) -> JournalResult<'_, ()> {
        Box::pin(async move {
            let owner = self.owner.clone();
            let op = self.operation.clone();
            let process = self.process.clone();
            let mut data = serde_json::to_value(entry).map_err(io::Error::other)?;
            let report = if data["state"] == "finished" {
                let body = data["report"].take();
                let current = self.clone();
                let artifact = tokio::task::spawn_blocking(move || {
                    let bytes = serde_json::to_vec(&body)?;
                    artifacts::prepare_output(
                        &current.store,
                        Owner::Run(&current.owner),
                        &current.operation,
                        "report.json",
                        "application/json",
                        &bytes,
                        16 * 1024 * 1024,
                    )
                })
                .await
                .map_err(io::Error::other)?
                .map_err(io::Error::other)?;
                data["report_artifact_id"] = json!(artifact.id());
                data["report_digest"] = json!(artifact.digest());
                Some(artifact)
            } else {
                None
            };
            let req = call(&self.store, "recordBrowserStep");
            self.store.write(move|db|{
                let state=data["state"].as_str().ok_or_else(invalid)?;
                let execution=data["execution_id"].as_str().ok_or_else(invalid)?;
                if matches!(state,"unknown"|"not_started"){
                    Owner::Run(&owner).validate(db,&req,true)?;
                }else{
                    effects::authority(db,&req,&owner,&op)?;
                }
                if state=="started"{
                    let hash=hex::decode(data["action_fingerprint"].as_str().ok_or_else(invalid)?).map_err(|_|invalid())?;
                    let mut native=data["owner"].clone();
                    native["run_generation"]=data["owner"]["generation"].clone();
                    native["action_fingerprint"]=json!(hash);
                    for k in ["database_generation","permission_revision","workspace_id","input_digest","execution_id","host"]{
                        native[k]=data[k].clone();
                    }
                    processes::launch(db,&req,&owner,&op,&process,&native)?;
                }else if !owned(db,&owner,&op,&process,execution)?{return Err(invalid());}
                if let Some(bytes)=report{
                    artifacts::attach(db,&req,Owner::Run(&owner),&bytes,
                        json!({"process_id":process,"execution_id":execution,"kind":"browser","role":"report"}))?;
                }
                db.execute("INSERT INTO zeek_browser_checkpoints(process_id,state,payload) VALUES(?,?,?)",
                    rusqlite::params![process,state,data.to_string()])?;
                Ok(())
            }).await.map_err(io::Error::other)
        })
    }

    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String> {
        Box::pin(async move {
            let current = self.clone();
            let exec = artifact.execution_id.clone();
            let prepared = tokio::task::spawn_blocking(move || {
                let file = artifacts::prepare_output(
                    &current.store,
                    Owner::Run(&current.owner),
                    &current.operation,
                    &artifact.filename,
                    &artifact.media_type,
                    &artifact.data,
                    16 * 1024 * 1024,
                )?;
                if file.digest() != format!("sha256:{}", artifact.digest) {
                    return Err(invalid());
                }
                Ok(file)
            })
            .await
            .map_err(io::Error::other)?
            .map_err(io::Error::other)?;
            let owner = self.owner.clone();
            let op = self.operation.clone();
            let process = self.process.clone();
            let req = call(&self.store, "publishBrowserArtifact");
            self.store
                .write(move |db| {
                    effects::authority(db, &req, &owner, &op)?;
                    if !owned(db, &owner, &op, &process, &exec)? {
                        return Err(invalid());
                    }
                    artifacts::attach(
                        db,
                        &req,
                        Owner::Run(&owner),
                        &prepared,
                        json!({"kind":"browser","process_id":process,"execution_id":exec}),
                    )?;
                    Ok(prepared.id().to_owned())
                })
                .await
                .map_err(io::Error::other)
        })
    }
}

fn owned(db: &Connection, owner: &Lease, op: &str, pid: &str, execution: &str) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_processes p JOIN zeek_launches l ON p.id=l.process_id
          WHERE p.id=?1 AND p.operation_id=?2 AND p.run_id=?3 AND json_extract(l.identity_json,'$.execution_id')=?4
            AND l.receipt_json IS NULL AND NOT EXISTS(SELECT 1 FROM zeek_browser_checkpoints c
                WHERE c.process_id=?1 AND c.state IN ('unknown','not_started','finished'))"
    )?.exists([pid,op,&owner.run_id,execution])?)
}

impl Runs {
    pub(super) async fn browser_task(
        &self,
        live: Live,
        active: zeekagent_browser::Prepared,
        permit: effects::Admitted,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let (signal, stop) = watch::channel(cancel.cancelled());
        let started = Instant::now();
        let work = active.run(permit.grant, Arc::new(live.clone()), stop);
        tokio::pin!(work);
        let outcome = tokio::select! {
            reply=&mut work=>reply,
            _=cancel.wait()=>{signal.send_replace(true);work.await},
            _=self.watch_process(live.owner.clone(),live.operation.clone())=>{
                signal.send_replace(true);work.await
            }
        };
        let elapsed = started.elapsed().as_millis().max(1) as u64;
        let verdict = match outcome {
            Err(zeekagent_browser::Error::Unknown) => return Ok(ResultKind::Unknown),
            Err(e) => return Ok(ResultKind::Error(e.to_string())),
            Ok(v) => v,
        };
        let context = &permit.operation["execution_context"];
        let digest = zeekagent_verification::digest(&verdict.report);
        let pid = live.process.clone();
        let op = live.operation.clone();
        let (identity,summary,ids)=self.store.read(move|db|{
            let (launch,record):(String,String)=db.prepare_cached(
                "SELECT l.identity_json,c.payload FROM zeek_launches l JOIN zeek_browser_checkpoints c
                    ON l.process_id=c.process_id WHERE c.process_id=? AND c.state='finished'"
            )?.query_row([&pid],|r|Ok((r.get(0)?,r.get(1)?)))?;
            let data:Value=serde_json::from_str(&record)?;
            if data["report_digest"]!=digest || data["passed"]!=verdict.passed{return Err(invalid());}
            let mut query=db.prepare_cached(
                "SELECT id FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.origin.process_id')=?1
                AND json_extract(snapshot_json,'$.origin.operation_id')=?2 AND id<>?3 ORDER BY rowid")?;
            let ids=query.query_map(rusqlite::params![pid,op,data["report_artifact_id"].as_str()],|r|r.get::<_,String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            Ok((serde_json::from_str::<Value>(&launch)?,data,ids))
        }).await?;
        let code = if verdict.passed { 0 } else { 1 };
        let result = json!({"process_id":live.process,"termination":"completed","exit_code":code,"elapsed_ms":elapsed,
            "before_snapshot_id":context["snapshot_id"],"after_snapshot_id":context["snapshot_id"],
            "manifest_digest":context["manifest_digest"],"report_artifact_id":summary["report_artifact_id"],
            "artifacts":ids,"report":verdict.report,"passed":verdict.passed});
        let receipt = json!({"launch":identity,"termination":"completed","exit_code":code,
            "report_digest":summary["report_digest"],"elapsed_ms":elapsed});
        Ok(ResultKind::Process(Box::new(process::Finished {
            receipt,
            result,
            outputs: Vec::new(),
        })))
    }
}
