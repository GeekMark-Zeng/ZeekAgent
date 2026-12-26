//! Freeze a projected input tree and bind the exact invocation, source
//! identity and intended outputs before asking for a dispatch permit.
use super::*;
use std::collections::BTreeSet;

pub(super) struct Plan {
    pub command: native::ScopedCommand,
    pub target: Target,
    pub reviewed: Option<effects::ReviewedCall>,
    pub arguments: Value,
    pub context: Value,
    pub location: Value,
}

fn require_inputs(
    manifest: &native::SnapshotManifest,
    args: &Value,
    view: &command_snapshot::View,
) -> Result<()> {
    let mut available = manifest
        .files
        .iter()
        .map(|f| f.path.to_lowercase())
        .chain(manifest.directories.iter().map(|s| s.to_lowercase()))
        .collect::<BTreeSet<_>>();
    available.insert(".".into());
    let mut required: Vec<String> = args
        .get("input_paths")
        .map(|value| serde_json::from_value(value.clone()))
        .transpose()?
        .unwrap_or_default();
    let argv: Vec<String> = args
        .get("argv")
        .map(|value| serde_json::from_value(value.clone()))
        .transpose()?
        .unwrap_or_default();
    let program = args["program"].as_str().unwrap_or_default();
    let suite = program == "node" && argv.iter().any(|s| s == "--test")
        || matches!(program, "python" | "python3")
            && argv.starts_with(&["-m".into(), "pytest".into()]);
    let incomplete = !view.excluded.is_empty() || !view.files.unrestricted_reads();
    let missed =
        || denied("The requested inputs are unavailable in this isolated command snapshot.");
    if incomplete && suite && required.is_empty() {
        return Err(missed());
    }
    if matches!(program, "node" | "python" | "python3") {
        let index = usize::from(
            program == "node" && matches!(argv.first().map(String::as_str), Some("--check" | "-c")),
        );
        if let Some(script) = argv.get(index).filter(|s| {
            !s.starts_with('-')
                && [".js", ".cjs", ".mjs", ".py"]
                    .iter()
                    .any(|ext| s.ends_with(ext))
        }) {
            let cwd = args["cwd"].as_str().unwrap_or(".");
            let script = std::path::Path::new(cwd).join(script);
            let mut parts = Vec::new();
            for part in script.components() {
                match part {
                    std::path::Component::Normal(name) => {
                        parts.push(name.to_str().ok_or_else(missed)?)
                    }
                    std::path::Component::CurDir => (),
                    std::path::Component::ParentDir if parts.pop().is_some() => (),
                    _ => return Err(missed()),
                }
            }
            required.push(parts.join("/"));
        }
    }
    for path in required {
        let path = path.to_lowercase();
        if !available.contains(&path)
            || path == "." && incomplete
            || view
                .excluded
                .iter()
                .any(|p| p == &path || p.starts_with(&format!("{path}/")))
        {
            return Err(missed());
        }
    }
    Ok(())
}

pub(super) async fn prepare(
    runs: &Runs,
    job: &Job,
    request: Request,
    cancel: &Cancellation,
) -> Result<Plan> {
    let req = call(&runs.store, "prepareScopedCommand");
    let owner = job.owner.clone();
    let actor = job.invocation.clone();
    let key = job.key.clone();
    let (reviewed, view, config, policy, mut actor, mut current) = runs
        .store
        .read(move |db| {
            let (reviewed, view) =
                command_snapshot::preflight(db, &req, &owner, &actor, &key, &request)?;
            let current = reviewed.as_ref().map_or(request, |c| c.request().clone());
            let actor = Actor {
                candidate: delegations::candidate_task_id(db, &actor)?,
                invocation: actor,
                key: reviewed.as_ref().map_or(key, |c| c.key().to_owned()),
                tool: "run_shell".into(),
                private: None,
            };
            let config =
                execution::capture_target(db, &req, Owner::Run(&owner), CaptureStage::Current)?;
            Ok((reviewed, view, config, mandate(db, &owner)?, actor, current))
        })
        .await?;
    let max = job.owner.configuration["limits"]["tool_timeout_seconds"]
        .as_u64()
        .ok_or_else(invalid)?;
    let timeout = current.arguments["timeout_seconds"].as_u64().unwrap_or(max);
    if timeout == 0 || timeout > max {
        return Err(denied("The deadline exceeds the configured tool timeout."));
    }
    current.arguments["timeout_seconds"] = json!(timeout);
    if actor.candidate.is_some() {
        actor.private =
            delegations::private_tree(&runs.store, job.owner.clone(), &actor.invocation)
                .await?
                .map(Arc::new);
    }
    let actor = Arc::new(actor);
    let view = Arc::new(view);
    let target = Target::open(
        &runs.store,
        config,
        view.files.clone(),
        policy,
        Some(actor.clone()),
    )?;
    let stage = inputs::Stage::Command(
        actor.clone(),
        Arc::new(current.arguments.clone()),
        view.clone(),
    );
    let capture = runs
        .capture(job.owner.clone(), stage, None, false, cancel)
        .await?;
    if capture.scope.capture_digest != inputs::capture_digest(&target)
        || capture.scope.policy_digest != inputs::policy_digest(&target, &job.owner)
    {
        return Err(invalid());
    }
    require_inputs(capture.files.manifest(), &current.arguments, &view)?;
    let owner = job.owner.clone();
    let key = actor.key.clone();
    let digest = capture.files.digest().to_owned();
    let (input, output) = runs
        .store
        .read(move |db| command_snapshot::identities(db, &owner, &key, &capture.id, &digest))
        .await?;
    let context = json!({
        "mode":"trusted_local","working_copy_id":job.owner.working_copy_id,
        "candidate_task_id":actor.candidate,"snapshot_id":input,"manifest_digest":capture.files.digest(),
        "capture_digest":capture.scope.capture_digest, "policy_digest":capture.scope.policy_digest,
        "environment_digest":capture.scope.environment_digest,
    });
    let location = json!({
        "workspace_id":target.config.workspace_id, "command_view":view.digest()?,
        "input_snapshot_id":input,"input_digest":capture.files.digest(),"output_snapshot_id":output,
        "integrated_input":view.excluded.is_empty() && view.files.unrestricted_reads(),
        "excluded_task_ids":view.tasks,"path":current.arguments["cwd"].as_str().unwrap_or("."),
    });
    let sandbox = runs.programs().await?.sandbox.clone().ok_or_else(invalid)?;
    let cmd = process::command(&current, native::Access::WorkspaceWrite).map_err(adapter_error)?;
    let script = current.arguments["command"].is_string();
    let command =
        tokio::task::spawn_blocking(move || capture.files.prepare_scoped(&sandbox, cmd, script))
            .await
            .map_err(|_| invalid())?
            .map_err(adapter_error)?;
    Ok(Plan {
        command,
        target,
        reviewed,
        arguments: current.arguments,
        context,
        location,
    })
}

pub(super) async fn admit(
    runs: &Runs,
    job: Job,
    plan: Plan,
) -> Result<(Admission, native::ScopedCommand, Target)> {
    let req = call(&runs.store, "admitScopedCommand");
    runs.store
        .write(move |db| {
            let dispatch = Dispatch {
                invocation: &job.invocation,
                key: plan
                    .reviewed
                    .as_ref()
                    .map_or(&job.key, effects::ReviewedCall::key),
                public_call: job
                    .public_call
                    .as_ref()
                    .map(|(id, name)| (id.as_str(), name.as_str())),
                proposal: plan.command.action(),
                arguments: plan.arguments,
                target: plan.location,
                context: plan.context,
                permission_revision: plan.target.config.permission_revision,
                read_only: false,
                reusable: false,
            };
            let admitted = match plan.reviewed {
                Some(ref reviewed) => {
                    effects::admit_reviewed(db, &req, &job.owner, dispatch, reviewed)?
                }
                None => effects::admit(db, &req, &job.owner, dispatch)?,
            };
            if let Admission::Waiting(ref approval) = admitted {
                if plan.reviewed.is_none() {
                    return Err(denied(
                        "A delegated command cannot request extra authority.",
                    ));
                }
                execution::apply(
                    db,
                    &req,
                    &job.owner,
                    Action::WaitApproval {
                        approval_ids: vec![approval.clone()],
                    },
                )?;
            }
            Ok((admitted, plan.command, plan.target))
        })
        .await
}
