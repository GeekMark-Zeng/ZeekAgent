//! Freeze resource identities, never resolved credentials, callable handles,
//! untrusted environment values or live MCP connections.
use super::*;
use zeekagent_security::{FileScope, PermissionLevel};

fn model(db: &Connection, owner: Option<&str>, reference: Option<&str>) -> Result<Value> {
    let name =
        crate::settings::resolve_model(db, owner, reference.filter(|s| *s != "provider:default"))?;
    let selected = crate::providers::load_binding(db, owner, &name)?;
    let provider = selected.source();
    let profile = selected.model().ok_or_else(invalid)?;
    Ok(
        json!({"model_ref":name,"model_revision":provider.version,"model_source_id":provider.id,
        "model_scope":provider.workspace_id.as_deref().unwrap_or(""),
        "tool_calling":profile.tool_calling,"structured_output":profile.structured_output,
        "model_binding_digest":format!("sha256:{}",hex::encode(selected.fingerprint()))}),
    )
}

fn skills(db: &Connection, owner: Option<&str>, agent: &Value) -> Result<Vec<Value>> {
    let refs = agent["definition"]["skills"]
        .as_array()
        .ok_or_else(conflict)?;
    if refs.is_empty() {
        return Ok(vec![]);
    }
    let all = configuration::skills(db, owner)?;
    let mut allowed = vec![];
    for item in all {
        if refs.iter().any(|key| {
            key == "*"
                || *key == item["id"]
                || *key == item["source"]["qualified_name"]
                || *key == item["definition"]["name"]
        }) {
            allowed.push(json!({"id":item["id"],"version":item["version"],"digest":item["source"]["digest"]}));
        }
    }
    Ok(allowed)
}

fn subgraph(db: &Connection, owner: Option<&str>, parent: &str, node: &Value) -> Result<Value> {
    let key = field(node, "workflow_ref")?;
    let identity = field(node, "workflow_digest")?;
    let mut matches = vec![];
    let mut stmt = db.prepare_cached(
        "SELECT r.snapshot_json,v.snapshot_json FROM zeek_workflow_versions v
         JOIN zeek_workflows r ON v.workflow_id=r.id
         WHERE (v.document_digest=?1 OR v.graph_digest=?1) AND r.deleted=0
           AND r.owner IN ('',?2) AND json_extract(r.snapshot_json,'$.enabled')=1",
    )?;
    let mut rows = stmt.query(params![identity, owner])?;
    while let Some(row) = rows.next()? {
        let resource: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        let version: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        let tag = field(&version["document"], "version")?;
        if [
            field(&resource, "id")?,
            field(&resource["source"], "qualified_name")?,
            field(&version["document"], "id")?,
            field(&version, "id")?,
        ]
        .iter()
        .any(|reference| *reference == key || format!("{reference}@{tag}") == key)
        {
            matches.push(version)
        }
    }
    let [version] = matches.as_slice() else {
        return Err(if matches.is_empty() {
            Error::missing()
        } else {
            conflict()
        });
    };
    if version["workflow_id"] == parent {
        return Err(conflict());
    }
    let child = compile(&version["document"])?;
    if child.document_digest() != version["document_digest"] {
        return Err(conflict());
    }
    Ok(
        json!({"version_id":version["id"],"workflow_id":version["workflow_id"],"input_schema":child.input_schema(),
        "output_schema":child.output_schema(),"graph_digest":version["compiled_graph_digest"]}),
    )
}

pub(super) fn freeze(
    db: &Connection,
    graph: &Graph,
    owner: Option<&str>,
    parent: &str,
) -> Result<Value> {
    let mut bindings = json!({});
    let mut hashes = json!({});
    let mut uses = BTreeSet::<(String, String)>::new();
    let mut first_model = Value::Null;
    for (name, node) in graph.scopes() {
        let kind = field(node, "type")?;
        let mut binding = match kind {
            "agent" => {
                let reference = field(node, "agent_ref")?;
                let agent = configuration::bind_agent(db, owner, reference).or_else(|e| {
                    if e.status == 422 {
                        configuration::bind_template(db, owner, reference)
                    } else {
                        Err(e)
                    }
                })?;
                let mut selected = model(
                    db,
                    owner,
                    node["model_ref"]
                        .as_str()
                        .or_else(|| agent["definition"]["model_ref"].as_str()),
                )?;
                if first_model.is_null() {
                    first_model = selected.clone()
                }
                let allowed = agent["effective_tools"].as_array().ok_or_else(forbidden)?;
                let selected_tools = node["tools"].as_array().ok_or_else(invalid)?;
                if !selected_tools.iter().all(|tool| allowed.contains(tool)) {
                    return Err(forbidden());
                }
                for item in agent["sources"].as_array().ok_or_else(conflict)? {
                    uses.insert(("agent".into(), field(item, "id")?.to_owned()));
                }
                uses.insert((
                    "provider".into(),
                    field(&selected, "model_source_id")?.into(),
                ));
                let supplied = if selected_tools.iter().any(|v| v == "use_skill") {
                    skills(db, owner, &agent)?
                } else {
                    vec![]
                };
                for item in &supplied {
                    uses.insert(("skill".into(), field(item, "id")?.into()));
                }
                selected["skills"] = json!(supplied);
                selected["agent"] = json!({"id":agent["id"],"version":agent["version"],"sources":agent["sources"],
                    "definition_digest":digest(&agent["definition"]),"permission":agent["definition"]["permission"]});
                selected["tools"] = node["tools"].clone();
                selected
            }
            "mcp_tool" => {
                let bound = configuration::bind_mcp(
                    db,
                    owner,
                    field(node, "server_ref")?,
                    field(node, "tool_name")?,
                )?;
                let tool = &bound["tool"];
                if !bound["input_schema"].is_object()
                    || !bound["output_schema"].is_object()
                    || !kernel::accepts(
                        graph.node_input(name).ok_or_else(invalid)?,
                        &bound["input_schema"],
                    )
                    || !kernel::accepts(
                        &bound["output_schema"],
                        graph.node_output(name).ok_or_else(invalid)?,
                    )
                {
                    return Err(invalid());
                }
                uses.insert(("mcp".into(), field(&bound["server"], "id")?.to_owned()));
                uses.insert(("mcp_tool".into(), field(tool, "id")?.to_owned()));
                json!({"name":tool["id"],"server_id":bound["server"]["id"],
                    "version":bound["server"]["version"],"catalog_digest":tool["catalog_digest"],
                    "input_digest":digest(&bound["input_schema"]),"output_digest":digest(&bound["output_schema"])})
            }
            "subgraph" => {
                let mut child = subgraph(db, owner, parent, node)?;
                if !kernel::accepts(
                    graph.node_input(name).ok_or_else(invalid)?,
                    &child["input_schema"],
                ) || !kernel::accepts(
                    &child["output_schema"],
                    graph.node_output(name).ok_or_else(invalid)?,
                ) {
                    return Err(invalid());
                }
                uses.insert(("workflow".into(), field(&child, "workflow_id")?.to_owned()));
                child.as_object_mut().unwrap().remove("input_schema");
                child.as_object_mut().unwrap().remove("output_schema");
                child
            }
            _ => continue,
        };
        binding["node_type"] = json!(kind);
        hashes[name] = json!(digest(&binding));
        bindings[name] = binding;
    }
    Ok(json!({"bindings":bindings,"uses":uses,"digests":hashes,"primary_model":first_model}))
}

/// Check immutable fingerprints on every run and again before each external
/// node. Cross-workspace references cannot be resolved from a display name.
pub(super) fn verified(
    db: &Connection,
    allowed_owner: Option<&str>,
    id: &str,
) -> Result<(Graph, Value)> {
    let (workflow,raw,saved,expected,root):(String,String,String,Option<String>,String)=db.prepare_cached(
       "SELECT w.id,v.snapshot_json,v.dependency_json,v.native_digest,w.owner FROM zeek_workflow_versions v
        JOIN zeek_workflows w ON w.id=v.workflow_id WHERE v.id=?1 AND w.owner IN ('',?2) AND w.deleted=0
          AND json_extract(w.snapshot_json,'$.enabled')=1"
    )?.query_row(params![id,allowed_owner],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))
      .optional()?.ok_or_else(forbidden)?;
    let version: Value = serde_json::from_str(&raw)?;
    let graph = compile(&version["document"])?;
    let stored: Value = serde_json::from_str(&saved)?;
    let scope = (!root.is_empty()).then_some(root.as_str());
    let current = freeze(db, &graph, scope, &workflow)?;
    if version["id"] != id
        || version["workflow_id"] != workflow
        || stored != current
        || expected.as_deref() != Some(graph.fingerprint(&current["digests"]).as_str())
    {
        return Err(conflict());
    }
    Ok((graph, current))
}

pub(super) fn node(db: &Connection, owner: &Lease, actor: &str) -> Result<(Value, Value)> {
    if !owner.configuration["workflow"].is_object() {
        inline::checked(db, owner)?;
    }
    let (version,name):(String,String)=db.prepare_cached(
        "SELECT n.version_id,n.node_id FROM zeek_workflow_nodes n
         JOIN zeek_invocations i ON n.invocation_id=i.id AND i.generation=n.generation AND i.run_id=n.run_id
         WHERE n.run_id=? AND n.generation=? AND i.id=? AND i.status='running' AND n.resolution_json IS NULL"
    )?.query_row(params![owner.run_id,owner.generation,actor],|r|Ok((r.get(0)?,r.get(1)?)))
      .optional()?.ok_or_else(forbidden)?;
    let (graph, bindings) = verified(db, owner.workspace_id.as_deref(), &version)?;
    Ok((
        graph.document()["nodes"][&name].clone(),
        bindings["bindings"][&name].clone(),
    ))
}

pub fn actor_binding(db: &Connection, owner: &Lease, actor: &str) -> Result<Option<Value>> {
    let invocation = execution::get_invocation(db, actor)?;
    if crate::verification::workflow::is_reviewer(&invocation) {
        return crate::verification::workflow::identity(db, owner, actor).map(Some);
    }
    if invocation["kind"] == "subagent" {
        let parent = field(&invocation, "parent_id")?;
        if execution::get_invocation(db, parent)?["kind"] == "workflow" {
            crate::delegations::verify_model(db, owner, actor)?;
            let (_, selected) = node(db, owner, parent)?;
            if selected["model_ref"] != invocation["model_ref"] {
                return Err(forbidden());
            }
            return Ok(Some(selected));
        }
    }
    if invocation["kind"] != "workflow" || invocation["parent_id"].is_null() {
        return Ok(None);
    }
    let (spec, binding) = node(db, owner, actor)?;
    if spec["type"] != "agent" || binding["model_ref"] != invocation["model_ref"] {
        return Err(forbidden());
    }
    Ok(Some(binding))
}

fn level(db: &Connection, owner: &Lease, spec: &Value, binding: &Value) -> Result<PermissionLevel> {
    let mut level = crate::execution::live_permission(db, owner)?;
    if let Some(limit) = spec.get("permission") {
        level = level.min(serde_json::from_value(limit.clone())?);
    }
    if spec["type"] == "agent" {
        if spec["write_scope"]["allow"]
            .as_array()
            .is_none_or(Vec::is_empty)
        {
            return Ok(PermissionLevel::WorkspaceReadonly);
        }
        level = level.min(serde_json::from_value(
            binding["agent"]["permission"].clone(),
        )?);
    }
    Ok(level)
}

pub fn agent_read_only(db: &Connection, owner: &Lease, actor: &str) -> Result<bool> {
    let (spec, binding) = node(db, owner, actor)?;
    if spec["type"] != "agent" {
        return Err(forbidden());
    }
    Ok(level(db, owner, &spec, &binding)? == PermissionLevel::WorkspaceReadonly)
}

pub(crate) struct Delegation {
    pub binding: Value,
    pub definition: Value,
    pub permission: PermissionLevel,
}

pub(crate) fn delegation(db: &Connection, owner: &Lease, actor: &str) -> Result<Delegation> {
    let (spec, binding) = node(db, owner, actor)?;
    if spec["type"] != "agent" || !db.prepare_cached(
        "SELECT 1 FROM zeek_workflow_nodes n JOIN zeek_workflow_runs w ON w.run_id=n.run_id
         AND w.generation=n.generation JOIN zeek_invocations i ON i.id=n.invocation_id
         AND i.parent_id=json_extract(w.control_json,'$.root') WHERE i.id=? AND i.execution_key=n.actor_key
         AND n.request_digest=json_extract(w.control_json,'$.pending.digest')
         AND n.actor_key=json_extract(w.control_json,'$.pending.key')"
    )?.exists([actor])? {return Err(forbidden());}
    let current = configuration::bind_agent(
        db,
        owner.workspace_id.as_deref(),
        field(&spec, "agent_ref")?,
    )?;
    let definition = &current["definition"];
    if current["id"] != binding["agent"]["id"]
        || digest(definition) != binding["agent"]["definition_digest"]
        || definition["delegation"]["enabled"] != true
    {
        return Err(forbidden());
    }
    let permission = level(db, owner, &spec, &binding)?;
    Ok(Delegation {
        binding,
        definition: definition.clone(),
        permission,
    })
}

pub(crate) fn guard(
    db: &Connection,
    owner: &Lease,
    actor: &str,
    tool: &str,
    base: FileScope,
) -> Result<FileScope> {
    let (spec, binding) = node(db, owner, actor)?;
    let level = level(db, owner, &spec, &binding)?;
    match field(&spec, "type")? {
        "agent" => {
            if !spec["tools"]
                .as_array()
                .is_some_and(|v| v.iter().any(|v| v == tool))
            {
                return Err(forbidden());
            }
        }
        "mcp_tool" if binding["name"] == tool => {}
        _ => return Err(forbidden()),
    }
    let opaque = matches!(tool, "run_shell" | "git_push" | "git_commit" | "git_pull")
        || tool.starts_with("mcp_tool_");
    if opaque && (level < PermissionLevel::WorkspaceFull || spec.get("write_scope").is_some()) {
        return Err(forbidden());
    }
    if level == PermissionLevel::WorkspaceReadonly {
        return Ok(base.restrict_write(vec![], vec![]));
    }
    if let Some(boundary) = spec.get("write_scope") {
        let scope: zeekagent_delegation::WriteScope = serde_json::from_value(boundary.clone())?;
        return scope.restrict(base).map_err(|_| forbidden());
    }
    Ok(base)
}

pub fn expected_model(db: &Connection, lease: &Lease, key: &str) -> Result<Option<String>> {
    let root = if lease.configuration["workflow"].is_object() {
        field(&lease.run, "workflow_version_id")?.to_owned()
    } else {
        let state = inline::checked(db, lease)?;
        if state["root"].is_null() && state["inline"]["root_key"] == key {
            return Ok(None);
        }
        field(&state["inline"], "version_id")?.to_owned()
    };
    let (version,name):(String,String)=db.prepare_cached(
        "SELECT json_extract(control_json,'$.pending.version_id'),json_extract(control_json,'$.pending.node_id')
           FROM zeek_workflow_runs WHERE run_id=? AND generation=? AND version_id=?
             AND json_extract(control_json,'$.pending.key')=?"
    )?.query_row(params![lease.run_id,lease.generation,root,key],
        |r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(forbidden)?;
    let (graph, binding) = verified(db, lease.workspace_id.as_deref(), &version)?;
    if graph.document()["nodes"][&name]["type"] != "agent" {
        return Ok(None);
    }
    Ok(Some(
        field(&binding["bindings"][&name], "model_ref")?.into(),
    ))
}
