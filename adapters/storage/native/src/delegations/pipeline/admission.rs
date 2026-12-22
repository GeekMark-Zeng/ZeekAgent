use super::*;
use zeekagent_security::PathTarget;

pub(in crate::delegations) fn access(db: &Connection, lease: &Lease, actor: &str) -> Result<Value> {
    let (raw,policy):(String,String)=db.prepare_cached(
       "SELECT m.inputs_json,m.policy_digest FROM zeek_module_reviews m
          JOIN zeek_invocations i ON i.id=m.invocation_id AND i.parent_id=m.parent_id AND i.run_id=m.run_id
              AND i.generation=m.generation AND i.status='running'
          JOIN zeek_invocations p ON p.id=m.parent_id AND p.run_id=m.run_id AND p.status='running'
          JOIN zeek_sessions s ON s.id=? AND s.permission_revision=m.permission_revision
             AND s.working_copy_id=m.working_copy_id
         WHERE m.invocation_id=? AND m.run_id=? AND m.generation=? AND m.development_id=? AND m.input_revision=?
           AND m.status='queued' AND m.working_copy_id=? AND json_extract(i.snapshot_json,'$.kind')='command_check'
           AND json_extract(i.snapshot_json,'$.agent_ref')=? AND json_extract(m.inputs_json,'$.fingerprint')=m.fingerprint
           AND json_extract(m.inputs_json,'$.snapshot.source_task_id') IS m.candidate_id"
    )?.query_row(params![lease.session_id,actor,lease.run_id,lease.generation,authority::identity(lease),
          state::revision(db,&lease.run_id)?,lease.working_copy_id,REVIEWER],|r|Ok((r.get(0)?,r.get(1)?)))
      .optional()?.ok_or_else(forbidden)?;
    let body: Value = serde_json::from_str(&raw)?;
    if policy != state::policy(db, lease)? || body["scope_id"].as_str().is_none() {
        return Err(conflict());
    }
    let state = state::current(db, lease)?.ok_or_else(conflict)?;
    let rule = state
        .plan
        .scope(field(&body, "scope_id")?)
        .map_err(translate)?;
    let (tools, binding, system) = tools(db, lease, field(&body, "parent")?, rule)?;
    if body["tools"] != json!(tools)
        || body["template"] != json!(binding)
        || body["instructions"] != json!(system)
        || body["rule"] != rule.check
    {
        return Err(forbidden());
    }
    let record = state
        .checks
        .get(field(&body, "scope_id")?)
        .ok_or_else(forbidden)?;
    if record.task_id.as_deref() != Some(actor)
        || record.status != CheckStatus::Queued
        || record.fingerprint != body["fingerprint"]
        || json!(record.snapshot) != body["snapshot"]
    {
        return Err(conflict());
    }
    Ok(body)
}
pub(crate) fn review_identity(db: &Connection, lease: &Lease, actor: &str) -> Result<()> {
    access(db, lease, actor).map(|_| ())
}
pub(in crate::delegations) fn limit(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    tool: &str,
    base: FileScope,
) -> Result<FileScope> {
    let body = access(db, lease, actor)?;
    if !body["tools"]
        .as_array()
        .is_some_and(|v| v.iter().any(|s| s == tool))
    {
        return Err(forbidden());
    }
    let files = body["snapshot"]["files"].as_object().ok_or_else(conflict)?;
    let targets = files
        .keys()
        .map(|k| PathTarget::file(k).map_err(|_| forbidden()))
        .collect::<Result<Vec<_>>>()?;
    Ok(base.restrict_read(targets).restrict_write(vec![], vec![]))
}

type Binding = (BTreeSet<String>, Option<String>, Option<String>);

pub(super) fn tools(
    db: &Connection,
    lease: &Lease,
    parent: &str,
    s: &CheckScope,
) -> Result<Binding> {
    let mut allowed = authority::live_parent(db, lease, parent)?;
    crate::verification::configured::verify_module_rule(db, lease, &s.check)?;
    let command = s.check["executor"] == "command";
    allowed.retain(|name| match name.as_str() {
        "read_file" | "list_directory" | "search_content" | "search_files" => !command,
        "run_validation" => command || s.check["requires_process"] == true,
        "run_browser" => !command && s.check["requires_process"] == true,
        _ => false,
    });
    let Some(template) = s.check["template_ref"].as_str() else {
        return Ok((allowed, None, None));
    };
    let scope = lease.workspace_id.as_deref();
    let resource = configuration::bind_template(db, scope, template)?;
    let originals =
        &lease.configuration["agent_binding"]["definition"]["delegation"]["template_refs"];
    if !originals
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .any(|name| {
            configuration::bind_template(db, scope, name)
                .is_ok_and(|selected| selected["id"] == resource["id"])
        })
        || resource["definition"]["model_ref"]
            .as_str()
            .is_some_and(|v| lease.configuration["model_ref"] != v)
    {
        return Err(forbidden());
    }
    let selected: BTreeSet<String> = serde_json::from_value(resource["effective_tools"].clone())?;
    allowed.retain(|name| selected.contains(name));
    Ok((
        allowed,
        Some(digest(&resource)),
        resource["definition"]["system_prompt"]
            .as_str()
            .map(String::from),
    ))
}
