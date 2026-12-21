//! Versioned deliveries never confer permissions. Candidate changes go
//! through the same file broker as non-modular assignments.
use super::*;
use crate::{Store, configuration};
use core_task::{
    CheckScope, ModulePlan,
    deliveries::{Check, CheckStatus, File, Files, Image, Pipeline, Versions},
};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
use zeekagent_security::{FileEffect, FileScope, PermissionLevel};

pub(crate) const REVIEWER: &str = "zeekagent:module-review";
mod admission;
pub(crate) use admission::review_identity;
pub(super) use admission::{access, limit};
mod release;
mod review;
pub use release::prepare_merge;
pub(super) use release::{Bound, release};
mod state;
pub use review::{Review, material, next, settle};
mod view;
pub(super) use state::{bind, incomplete, input_versions, require_versions, reserved};
pub use view::{Capture, View, inspect};

pub(super) fn assignment(db: &Connection, lease: &Lease, task: &Value) -> Result<Value> {
    let Some(owner) = task["contract"]["owner_key"].as_str() else {
        return Ok(Value::Null);
    };
    let state = state::current(db, lease)?.ok_or_else(conflict)?;
    if state.owners.get(owner).map(String::as_str) != task["id"].as_str() {
        return Err(forbidden());
    }
    let modules = state
        .plan
        .modules
        .iter()
        .filter(|m| m.owner_key == owner)
        .collect::<Vec<_>>();
    Ok(json!({"modules":modules,"accepted_inputs":task["module_inputs"]}))
}

fn configured(
    db: &Connection,
    lease: &Lease,
    view: &View,
    args: &Value,
    previous: Option<Pipeline>,
) -> Result<Pipeline> {
    configuration::validate_api("ModulePipelinePlan", &args["plan"])?;
    let mut plan: ModulePlan =
        serde_json::from_value(args["plan"].clone()).map_err(|_| conflict())?;
    plan.validate().map_err(translate)?;
    let current = crate::settings::read(db)?;
    let mut limit = 3;
    for source in [&lease.configuration["pipeline"], &current["pipeline"]] {
        let checks = &source["verification"];
        limit = limit.min(checks["max_repairs"].as_u64().unwrap_or(3).min(3) as usize);
        if checks["enabled"] == false {
            continue;
        }
        for required in checks["checks"].as_array().into_iter().flatten() {
            if required["enabled"] == false
                || required["required"] == false
                || plan.scopes.iter().any(|scope| {
                    scope.required()
                        && scope.level != "module"
                        && scope.check == *required
                        && scope.module_ids.len() == plan.modules.len()
                })
            {
                continue;
            }
            let id = format!("required_{}", &digest(required)[7..31]);
            plan.scopes.push(CheckScope {
                id,
                level: "overall".into(),
                module_ids: plan.modules.iter().map(|m| m.id.clone()).collect(),
                requirement_ids: vec![],
                relationship_ids: vec![],
                input_paths: vec![],
                check: required.clone(),
            });
        }
    }
    plan.validate().map_err(translate)?;
    let files = authority::constraints(db, lease)?
        .restrict(FileScope::default())
        .map_err(translate)?;
    for module in &plan.modules {
        for path in &module.files {
            if !files.readable(path)
                || ![FileEffect::Create, FileEffect::Write]
                    .into_iter()
                    .any(|effect| files.writable(path, effect, false))
            {
                return Err(forbidden());
            }
        }
    }
    for scope in &plan.scopes {
        if scope.input_paths.iter().any(|p| !files.readable(p)) {
            return Err(forbidden());
        }
    }
    let tasks = queue::rows(db, &authority::identity(lease))?;
    let mut state = if let Some(mut state) = previous {
        state
            .extend(plan, args["expected_revision"].as_u64().ok_or_else(stale)?)
            .map_err(translate)?;
        state
    } else {
        if !args["expected_revision"].is_null() {
            return Err(stale());
        }
        let baseline = json!({"snapshot_id":view.capture.snapshot_id,"capture_config_digest":view.capture.capture_digest,
            "digest":digest(&json!(view.published))});
        let goal = crate::verification::live_policy(db, lease)?["strategy"] == "goal";
        Pipeline::configure(plan, baseline, (!(limit == 3 && goal)).then_some(limit))
            .map_err(translate)?
    };
    for task in tasks {
        let spec = serde_json::from_value(task["contract"].clone())?;
        state.bind(field(&task, "id")?, &spec).map_err(translate)?;
    }
    Ok(state)
}

fn summary(state: &Pipeline) -> Result<Value> {
    let mut modules = vec![];
    for module in &state.plan.modules {
        let delivery = state.deliveries.get(&module.id);
        let status = delivery
            .map(|d| json!(d.status))
            .unwrap_or_else(|| json!("pending"));
        let prerequisites = state
            .plan
            .prerequisites(std::slice::from_ref(&module.id))
            .map_err(translate)?;
        modules.push(json!({"id":module.id,"owner_key":module.owner_key,
            "owner":state.owners.get(&module.owner_key),"status":status,"depends_on":prerequisites,
            "version":delivery.map(|v|v.version),"summary":delivery.map(|v|v.summary.chars().take(512).collect::<String>())}));
    }
    let mut checks = vec![];
    for scope in &state.plan.scopes {
        let record = state.checks.get(&scope.id);
        let status = if !scope.enabled() {
            json!("disabled")
        } else {
            record
                .map(|r| json!(r.status))
                .unwrap_or_else(|| json!("pending"))
        };
        checks.push(json!({"id":scope.id,"level":scope.level,"status":status,
            "required":scope.required(),"module_ids":scope.module_ids,
            "attempts":record.map(|r|r.attempts).unwrap_or(0),
            "summary":record.and_then(|r|r.report.as_ref()).and_then(|r|r["summary"].as_str())
                .map(|s|s.chars().take(512).collect::<String>()),
            "input_blocker":if state.scope_versions(scope).map_err(translate)?.is_none(){
                Some("Publish the assigned module and accept its prerequisites first.")
            }else{None}}));
    }
    Ok(
        json!({"revision":state.revision,"modules":modules,"checks":checks,"coverage_gaps":state.plan.coverage(),
        "repair_limit":state.repair_limit,"repair_batches":state.repair_batches.len(),
        "complete":state.complete().map_err(translate)?}),
    )
}

fn publication(
    db: &Connection,
    lease: &Lease,
    view: &View,
    state: &mut Pipeline,
    id: &str,
    summary: &str,
    key: &str,
) -> Result<Value> {
    let module = state.plan.module(id).map_err(translate)?;
    let registered = state.owners.get(&module.owner_key).ok_or_else(forbidden)?;
    let epoch = if let Some(child) = &view.child {
        if child["id"] != *registered || child["contract"]["owner_key"] != module.owner_key {
            return Err(forbidden());
        }
        let spec: TaskContract = serde_json::from_value(child["contract"].clone())?;
        state::require_versions(db, lease, child, &spec)?;
        Some(child["execution_epoch"].as_u64().ok_or_else(conflict)?)
    } else {
        if registered != "main" && get(db, registered)?["result"]["main_takeover"] != true {
            return Err(forbidden());
        }
        None
    };
    let selected = state.delivery_inputs(id).map_err(translate)?;
    let image = view.image(&selected)?;
    let owner = registered.clone();
    let delivery = state
        .publish(id, summary, image, key, &owner, epoch)
        .map_err(translate)?;
    Ok(json!(delivery))
}

fn repair(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    state: &mut Pipeline,
    command: &Command<'_>,
    key: &str,
) -> Result<Value> {
    let modules: Vec<String> = serde_json::from_value(command.arguments["module_ids"].clone())?;
    let feedback = field(command.arguments, "feedback")?;
    let batch = new_id("repair");
    let owners = state
        .repair(key, &batch, &modules, feedback)
        .map_err(translate)?;
    for owner in owners.into_iter().filter(|id| id != "main") {
        let mut task = get(db, &owner)?;
        if task["result"]["main_takeover"] == true {
            continue;
        }
        if task["run_id"] != lease.run_id
            || task["generation"] != lease.generation
            || task["result"]["steering_retired"] == true
            || !db
                .prepare_cached("SELECT 1 FROM zeek_delegations WHERE id=? AND parent_id=?")?
                .exists(params![owner, command.parent])?
        {
            return Err(forbidden());
        }
        let args = json!({"message":feedback,"task_id":owner,"action":"resume","expected_revision":task["revision"]});
        controls::resume(
            db,
            req,
            lease,
            &Command {
                parent: command.parent,
                name: "reply_agent_task",
                arguments: &args,
                key: &batch,
            },
            &mut task,
        )?;
    }
    Ok(json!({"batch_id":batch,"module_ids":modules}))
}

fn retry(state: &mut Pipeline, values: &Value) -> Result<()> {
    let Some(values) = values.as_array() else {
        return if values.is_null() {
            Ok(())
        } else {
            Err(conflict())
        };
    };
    if values.len() > 16 {
        return Err(conflict());
    }
    for id in values {
        let prior = state
            .checks
            .get_mut(id.as_str().ok_or_else(conflict)?)
            .ok_or_else(conflict)?;
        if !matches!(prior.status, CheckStatus::Failed | CheckStatus::Blocked)
            || prior.policy_blocked
        {
            return Err(conflict());
        }
        prior.status = CheckStatus::Stale;
    }
    if !values.is_empty() {
        state.changed().map_err(translate)?;
    }
    Ok(())
}

pub fn command(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    view: &View,
    cmd: &Command<'_>,
) -> Result<Value> {
    transaction(db, req)?;
    if !zeekagent_tools::MODULE_TOOLS.contains(&cmd.name) {
        return Err(forbidden());
    }
    if let Some(stored) = prior(db, req, lease, cmd)? {
        return Ok(stored);
    }
    view.verify(db, req, lease, cmd.parent)?;
    let maybe = state::current(db, lease)?;
    let before = maybe.as_ref().map(|s| s.revision);
    let args = cmd.arguments;
    let mut state = if cmd.name == "configure_module_pipeline" {
        configured(db, lease, view, args, maybe)?
    } else {
        maybe.ok_or_else(|| conflict().details(json!({"reason":"module_plan_required"})))?
    };
    if view.child.is_none() {
        state.reconcile(&view.files).map_err(translate)?;
    }
    let key = digest(&json!([
        lease.run_id,
        lease.generation,
        cmd.parent,
        cmd.key
    ]));
    let outcome = match cmd.name {
        "configure_module_pipeline" => summary(&state)?,
        "publish_module_delivery" => publication(
            db,
            lease,
            view,
            &mut state,
            field(args, "module_id")?,
            field(args, "summary")?,
            &key,
        )?,
        "get_module_pipeline" => {
            retry(&mut state, &args["retry_check_ids"])?;
            summary(&state)?
        }
        "accept_module_delivery" => {
            let id = field(args, "module_id")?;
            let version = args["version"].as_u64().ok_or_else(conflict)?;
            release::check(db, lease, &state, id, version)?;
            let delivered = state.accept(id, version).map_err(translate)?;
            if delivered
                .snapshot
                .files
                .iter()
                .any(|(path, file)| view.published.get(path) != Some(file))
            {
                return Err(conflict().details(json!({"reason":"candidate_integration_required"})));
            }
            json!(delivered)
        }
        "repair_module_deliveries" => repair(db, req, lease, &mut state, cmd, &key)?,
        _ => return Err(forbidden()),
    };
    if Some(state.revision) != before {
        state::save(db, req, lease, before, &state)?;
    }
    if view.child.is_none() {
        state::seal(db, lease, view, &state)?;
    }
    controls::record(db, lease, cmd, outcome)
}
