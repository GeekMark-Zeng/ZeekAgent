//! Recover the precise environment from a registered launch. A confirmed
//! removal is a cleanup observation only. The original result stays unknown.
use super::*;
use crate::Store;
use rusqlite::params;
use zeekagent_containers::Engine;

struct Interrupted {
    process: String,
    operation: String,
    identity: Identity,
    raw: String,
}

fn interrupted(db: &Connection, epoch: &str) -> Result<Vec<Interrupted>> {
    let mut query=db.prepare_cached(
        "SELECT p.id,o.id,o.run_id,o.generation,o.logical_key,r.session_id,p.snapshot_json,
            o.snapshot_json,l.identity_json
         FROM zeek_processes p
         JOIN zeek_launches l ON l.process_id=p.id
         JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id
         JOIN zeek_runs r ON r.id=o.run_id
         WHERE p.status='recovery_required' AND l.receipt_json IS NULL
          AND o.status IN ('running','unknown') AND json_extract(o.snapshot_json,'$.normalized_action.kind')
            ='container_command'"
    )?;
    let mut rows = query.query([])?;
    let mut pending = Vec::new();
    while let Some(row) = rows.next()? {
        let process: String = row.get(0)?;
        let operation: String = row.get(1)?;
        let run: String = row.get(2)?;
        let generation: i64 = row.get(3)?;
        let key: String = row.get(4)?;
        let session: String = row.get(5)?;
        let doc: Value = serde_json::from_str(&row.get::<_, String>(6)?)?;
        let op: Value = serde_json::from_str(&row.get::<_, String>(7)?)?;
        let raw: String = row.get(8)?;
        let launch: Value = serde_json::from_str(&raw)?;
        let guard = &launch["container"];
        let Some(actor) = op["invocation_id"].as_str() else {
            continue;
        };
        let Some(image) = op["target"]["image"].as_str() else {
            continue;
        };
        let owner = owner_id(epoch, &session)?;
        let environment = environment_id(epoch, &run, generation, actor, &key)?;
        let context = &op["execution_context"];
        let action = &op["normalized_action"];
        // Never derive authority from a name or an imported container id.
        if doc["id"] != process
            || doc["status"] != "recovery_required"
            || doc["operation_id"] != operation
            || doc["generation"] != generation
            || doc["termination_reason"] != "unknown"
            || doc["run_id"] != run
            || doc["invocation_id"] != actor
            || doc["execution_context"] != *context
            || op["id"] != operation
            || op["generation"] != generation
            || op["run_id"] != run
            || op["action_digest"] != doc["command_digest"]
            || op["action_digest"]
                != digest(
                    &json!({"action":action,"target":op["target"],"execution_context":context}),
                )?
            || action["execution_scope"] != "container"
            || context["mode"] != "isolated"
            || launch["run_id"] != run
            || launch["session_id"] != session
            || launch["operation_id"] != operation
            || launch["workspace_id"] != op["target"]["workspace_id"]
            || launch["database_generation"] != crate::effects::database_generation(epoch)?
            || launch["run_generation"] != generation
            || launch["input_digest"] != context["manifest_digest"]
            || context["environment_id"] != environment
            || guard
                != &json!({"owner":owner,"image":image,"operation":operation,"environment":environment})
        {
            continue;
        }
        let identity = Identity {
            owner,
            operation: operation.clone(),
            environment,
            image: image.to_owned(),
        };
        pending.push(Interrupted {
            process,
            operation,
            identity,
            raw,
        });
    }
    Ok(pending)
}

/// Only interrupted, unconfirmed launches are considered. A different owner,
/// a restored epoch, an inaccessible daemon or missing evidence cannot turn
/// an ambiguous launch into a success, a failure or permission to resubmit.
pub async fn reclaim(store: &Store, engine: &Engine) -> Result<usize> {
    let epoch = store.epoch().to_owned();
    let pending = store.read(move |db| interrupted(db, &epoch)).await?;
    let mut remaining = 0;
    for item in pending {
        if engine.remove(&item.identity).await.is_err() {
            remaining += 1;
            continue;
        }
        store
            .write(move |db| {
                let observed = json!({"kind":"container_removed","operation_id":item.operation,
                "process_id":item.process,"environment":item.identity.environment});
                db.execute(
                    "UPDATE zeek_launches SET receipt_json=?1
                WHERE process_id=?2 AND identity_json=?3 AND receipt_json IS NULL
                 AND EXISTS(SELECT 1 FROM zeek_processes
                    WHERE id=?2 AND operation_id=?4 AND status='recovery_required')",
                    params![observed.to_string(), item.process, item.raw, item.operation],
                )?;
                Ok(())
            })
            .await?;
    }
    Ok(remaining)
}
