//! Stop and replace is a durable two-step transition. A replacement cannot
//! inherit an unknown effect, an approval, or the previous worker's lease.
use super::*;

/// A recovery action may settle the last outstanding side effect. Resume
/// only a replacement the user already authorized for that exact run.
pub(crate) fn after_resolution(db: &Connection, req: &Call, run: &str) -> Result<()> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_hyper_work_items w JOIN zeek_runs r ON r.id=w.run_id
        WHERE w.run_id=? AND w.management_state='managed' AND w.intent='active'
        AND json_extract(w.detail_json,'$.model_change_status')='pending'
        AND json_extract(w.detail_json,'$.restart_run_id')=r.id
        AND r.status='recovery_required' AND r.worker_owner IS NULL",
        )?
        .exists([run])?
        && crate::effects::ensure_settled(db, Some(run), None).is_ok()
    {
        objectives::stop_run(db, req, run)?;
    }
    Ok(())
}
use crate::{Store, configuration, conversations as sessions};

#[derive(Clone, PartialEq)]
pub(super) struct Replacement {
    id: String,
    version: i64,
    workspace: String,
    run: String,
    turn: String,
    model: Option<String>,
}

pub(super) fn pending(db: &Connection) -> Result<Option<Replacement>> {
    Ok(db.prepare_cached(
       "SELECT t.id,t.version,t.workspace_id,r.id,r.turn_id,json_extract(t.detail_json,'$.requested_settings.model_ref')
          FROM zeek_hyper_work_items t JOIN zeek_hyper_config f ON f.id=1
          JOIN zeek_runs r ON r.id=t.run_id JOIN zeek_sessions s ON s.id=r.session_id AND s.id=t.session_id
          JOIN zeek_hyper_objectives g ON g.id=t.objective_id
          JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
         WHERE json_extract(t.detail_json,'$.model_change_status')='pending'
           AND json_extract(t.detail_json,'$.restart_run_id')=r.id
           AND f.enabled AND f.dispatch_enabled AND g.intent='active' AND g.review_required=0
           AND t.intent='active' AND t.management_state='managed' AND t.state='dispatched'
           AND r.status='cancelled' AND s.active_run_id IS NULL AND r.worker_owner IS NULL
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=t.workspace_id AND intake='paused')
           AND NOT EXISTS(SELECT 1 FROM zeek_operations WHERE run_id=r.id AND status IN ('unknown','running'))
           AND NOT EXISTS(SELECT 1 FROM zeek_processes WHERE run_id=r.id AND status NOT IN ('exited','failed'))
         ORDER BY t.ordinal LIMIT 1")?.query_row([],|row|Ok(Replacement{id:row.get(0)?,version:row.get(1)?,
            workspace:row.get(2)?,run:row.get(3)?,turn:row.get(4)?,model:row.get(5)?})).optional()?)
}

async fn swap(store: &Store, item: &Replacement) -> Result<()> {
    configuration::refresh_resources(store, Some(&item.workspace), None).await?;
    let mut req = Call::new("retryTurn");
    req.epoch = store.epoch().into();
    req.path.insert("turn_id".into(), item.turn.clone());
    req.body = json!({"retry_of_run_id":item.run});
    if let Some(model) = item.model.as_deref() {
        req.body["model_ref"] = json!(model)
    }
    let mut req = store
        .read(move |db| {
            sessions::prepare(db, &mut req)?;
            Ok(req)
        })
        .await?;
    let expected = item.clone();
    store.schedule(crate::Priority::Ready,move|db|{
        if pending(db)?.as_ref()!=Some(&expected){return Ok(())}
        req.now=crate::utc_now();
        execution::replay::retry(db,&req)?;
        db.execute("UPDATE zeek_hyper_work_items SET detail_json=json_remove(detail_json,'$.restart_run_id',
             '$.model_change_status') WHERE id=?",[expected.id])?;
        Ok(())
    }).await
}

pub(super) async fn apply(store: &Store, item: Replacement) -> Result<()> {
    if let Err(e) = swap(store, &item).await {
        let mut req = Call::new("holdReplacement");
        req.epoch = store.epoch().into();
        store.write(move |db|{
            if pending(db)?.as_ref()==Some(&item){
                let goal:String=db.query_row("UPDATE zeek_hyper_work_items SET version=version+1,
                    detail_json=json_set(detail_json,'$.model_change_status','held','$.dispatch_reason',?)
                    WHERE id=? RETURNING objective_id",params![e.details["reason"].as_str().unwrap_or(&e.code),item.id],
                    |r|r.get(0))?;
                controls::changed(db,&req,&item.id,&goal)?;
            }
            Ok(())
        }).await?;
    }
    Ok(())
}
