//! Group exact output mutations beneath a confirmed process exit. A
//! partially applied group remains uncertain until manually reconciled.
use super::*;
#[cfg(windows)]
use crate::effects::Plan;
use crate::effects::{self, Admission, Admitted, Outcome};
#[cfg(windows)]
use rusqlite::OptionalExtension;

fn value<'a>(v: &'a Value, name: &str) -> Result<&'a str> {
    v[name].as_str().ok_or_else(changed)
}

fn source(db: &Connection, req: &Call, lease: &Lease, id: &str) -> Result<Value> {
    let op = effects::get(db, id)?;
    if op["normalized_action"]["kind"] == "container_command" {
        super::container::source(db, req, lease, &op)?;
        return Ok(op);
    }
    if op["normalized_action"]["execution_scope"] != "command_snapshot"
        || !op["target"]["command_publication_id"].is_null()
        || op["normalized_action"]["adapter"] != "run_shell"
        || op["run_id"] != lease.run_id
        || op["generation"] != lease.generation
        || op["status"] != "running"
        || op["execution_context"]["working_copy_id"] != json!(lease.working_copy_id)
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_processes p JOIN zeek_launches l ON p.id=l.process_id
             WHERE p.operation_id=? AND p.run_id=? AND p.status='exited'
               AND json_extract(p.snapshot_json,'$.termination_reason')='completed'
               AND json_extract(p.snapshot_json,'$.exit_code')=0
               AND json_extract(l.receipt_json,'$.launch.operation_id')=p.operation_id
               AND json_extract(l.receipt_json,'$.termination')='completed'
               AND json_extract(l.receipt_json,'$.exit_code')=0",
            )?
            .exists(params![id, lease.run_id])?
    {
        return Err(changed());
    }
    effects::authority(db, req, lease, id)?;
    Ok(op)
}

pub struct Publication {
    id: String,
    actor: String,
    context: Value,
    plan: Vec<Value>,
}

#[cfg(windows)]
pub fn begin(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    operation: &str,
    output_digest: &str,
    files: &[zeekagent_processes::PublishedFile],
) -> Result<Publication> {
    let parent = source(db, req, lease, operation)?;
    let actor = value(&parent, "invocation_id")?;
    let action = &parent["normalized_action"];
    let owner = effects::authority(db, req, lease, operation)?.binding;
    let isolated = action["kind"] == "container_command";
    let (before, after) = if isolated {
        let (before, expected) = super::container::source(db, req, lease, &parent)?;
        if expected != output_digest {
            return Err(changed());
        }
        let after:String=db.prepare_cached(
            "SELECT p.target_id FROM zeek_retention_pins p JOIN zeek_snapshots s ON s.id=p.target_id
             WHERE p.owner_kind='operation' AND p.owner_id=? AND p.target_kind='snapshot'
               AND p.reason='Isolated command tree' AND json_extract(s.snapshot_json,'$.manifest.digest')=?
             GROUP BY p.owner_id HAVING count(*)=1"
        )?.query_row(params![operation,output_digest],|r|r.get(0)).optional()?.ok_or_else(changed)?;
        (before, after)
    } else {
        (
            value(action, "before_snapshot_id")?.to_owned(),
            value(action, "after_snapshot_id")?.to_owned(),
        )
    };
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_retention_pins p JOIN zeek_snapshots s ON s.id=p.target_id
         JOIN zeek_capture_links c ON c.snapshot_id=s.id
         WHERE p.owner_kind='operation' AND p.owner_id=? AND p.target_kind='snapshot' AND p.target_id=?
           AND s.workspace_id=? AND c.run_id=? AND c.generation=? AND c.stage='current'
           AND json_extract(s.snapshot_json,'$.manifest.digest')=?"
    )?.exists(params![
        operation,after,lease.workspace_id,lease.run_id,lease.generation,output_digest,
    ])? {
        return Err(changed());
    }
    let context = json!({"mode":parent["execution_context"]["mode"],"working_copy_id":lease.working_copy_id,
        "candidate_task_id":parent["execution_context"]["candidate_task_id"]});
    let mut plan = Vec::new();
    for item in files {
        let path = item.path();
        let before = item.before();
        let after = item.after();
        let tool = if after.is_none() {
            "delete_file"
        } else {
            "write_file"
        };
        if !item.belongs_to(&owner)
            || !isolated
                && !action["write_paths"]
                    .as_array()
                    .is_some_and(|a| a.contains(&json!(path)))
        {
            return Err(denied());
        }
        let target = json!({"workspace_id":lease.workspace_id,"path":path,"before_digest":before,"after_digest":after});
        delegations::check_action(
            db,
            lease,
            actor,
            tool,
            &json!({"path":path,"expected_digest":before}),
            &target,
            "command-publication",
        )?;
        plan.push(target);
    }
    let key = format!("command-publication/{operation}");
    let declared = if isolated {
        json!(plan.iter().map(|f| &f["path"]).collect::<Vec<_>>())
    } else {
        action["write_paths"].clone()
    };
    let barrier = effects::register(
        db,
        req,
        Owner::Run(lease),
        Plan {
            key: &key,
            invocation: Some(actor),
            action: json!({"kind":"command_publication","tool":"apply_command_changes",
            "source_operation_id":operation,"source_digest":parent["action_digest"],
            "before_snapshot_id":before,"after_snapshot_id":after,
            "output_digest":output_digest,"write_paths":declared,"outputs":plan}),
            target: json!({"workspace_id":lease.workspace_id}),
            context: context.clone(),
            permission_epoch: execution::permission_revision(db, &lease.session_id)?,
        },
    )?;
    let barrier = effects::start(db, req, Owner::Run(lease), &barrier)?;
    Ok(Publication {
        id: value(&barrier, "id")?.to_owned(),
        actor: actor.to_owned(),
        context,
        plan,
    })
}

pub(in crate::effects) fn validate_file(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
) -> Result<()> {
    let target = &op["target"];
    let Some(id) = target["command_publication_id"].as_str() else {
        return Ok(());
    };
    let barrier = effects::get(db, id)?;
    let action = &barrier["normalized_action"];
    let index = target["output_index"].as_u64().ok_or_else(changed)? as usize;
    let expected = &action["outputs"][index];
    if barrier["status"] != "running"
        || barrier["run_id"] != lease.run_id
        || barrier["generation"] != lease.generation
        || barrier["invocation_id"] != op["invocation_id"]
        || action["kind"] != "command_publication"
        || expected["path"] != target["path"]
        || expected["workspace_id"] != target["workspace_id"]
        || expected["before_digest"] != target["before_digest"]
        || expected["after_digest"] != target["after_digest"]
        || op["normalized_action"]["arguments"]["expected_digest"] != expected["before_digest"]
        || op["normalized_action"]["tool"]
            != if expected["after_digest"].is_null() {
                "delete_file"
            } else {
                "write_file"
            }
        || !db
            .prepare_cached("SELECT 1 FROM zeek_operations WHERE id=? AND claim_token=?")?
            .exists(params![id, lease.token])?
    {
        return Err(changed());
    }
    let original = source(db, req, lease, value(action, "source_operation_id")?)?;
    if original["action_digest"] != action["source_digest"]
        || original["invocation_id"] != op["invocation_id"]
    {
        return Err(changed());
    }
    Ok(())
}

impl Publication {
    pub fn id(&self) -> &str {
        &self.id
    }
    pub fn admit(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        index: usize,
        proposal: &zeekagent_security::ProposedAction,
    ) -> Result<Admitted> {
        let mut target = self.plan.get(index).ok_or_else(changed)?.clone();
        target["command_publication_id"] = json!(self.id);
        target["output_index"] = json!(index);
        let args = json!({"path":target["path"],"expected_digest":target["before_digest"]});
        let key = format!("command-file/{}/{index}", self.id);
        let result = effects::admit(
            db,
            req,
            lease,
            Dispatch {
                key: &key,
                invocation: &self.actor,
                public_call: None,
                proposal,
                arguments: args,
                target,
                context: self.context.clone(),
                permission_revision: execution::permission_revision(db, &lease.session_id)?,
                read_only: false,
                reusable: false,
            },
        )?;
        let Admission::Granted(permit) = result else {
            return Err(denied());
        };
        validate_file(db, req, lease, &permit.operation)?;
        Ok(*permit)
    }

    pub fn finish(
        self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        outcome: Outcome,
    ) -> Result<Value> {
        let mut paths = Vec::new();
        if matches!(outcome, Outcome::Succeeded) {
            for (index, expected) in self.plan.iter().enumerate() {
                let key = format!("command-file/{}/{index}", self.id);
                let file = effects::registered(db, Owner::Run(lease), &key)?.ok_or_else(changed)?;
                let result = &file["result"];
                if file["status"] != "succeeded"
                    || file["target"]["command_publication_id"] != self.id
                    || result["path"] != expected["path"]
                    || result["digest"] != expected["after_digest"]
                    || result["before_digest"] != expected["before_digest"]
                    || result != &effects::file_result(db, value(&file, "id")?)?
                {
                    return Err(changed());
                }
                paths.push(expected["path"].clone());
            }
        }
        let result = json!({"published_paths":paths,"publication_operation_id":self.id});
        effects::settle(
            db,
            req,
            Owner::Run(lease),
            &self.id,
            outcome,
            result.clone(),
        )?;
        Ok(result)
    }
}
