//! Normalize omitted V1 defaults while preserving explicit null semantics.
use super::*;
use zeekagent_security::{FileScope, PermissionLevel};

fn profile(root: &mut Value) -> Result<()> {
    fields(
        root,
        &[
            "schema_version",
            "id",
            "version",
            "input_schema",
            "output_schema",
            "state_schema",
            "nodes",
            "edges",
            "entry",
            "output_bindings",
        ],
        &["$defs", "initial_state", "reducers", "loops", "display"],
    )?;
    if root["schema_version"] != "zeek.workflow/1" {
        return Err(Error::Document);
    }
    for key in ["id", "version", "entry"] {
        text(root, key)?;
    }
    for key in ["$defs", "initial_state", "reducers", "display"] {
        if root.get(key).is_none() {
            root[key] = json!({})
        }
        object(&root[key])?;
    }
    if root.get("loops").is_none() {
        root["loops"] = json!([])
    }
    if object(&root["nodes"])?.is_empty() {
        return Err(Error::Document);
    }
    for edge in array(&root["edges"])? {
        endpoints(edge)?;
    }
    let loops = root["loops"].as_array_mut().ok_or(Error::Document)?;
    let mut names = BTreeSet::new();
    let mut counters = BTreeSet::new();
    for spec in loops {
        fields(
            spec,
            &["id", "entry", "counter", "back_edge", "max_iterations"],
            &["on_exhausted", "initial"],
        )?;
        endpoints(&spec["back_edge"])?;
        let entry = text(spec, "entry")?;
        if entry != text(&spec["back_edge"], "to")?
            || !names.insert(text(spec, "id")?.to_owned())
            || !counters.insert(text(spec, "counter")?.to_owned())
        {
            return Err(Error::Loop);
        }
        positive(&spec["max_iterations"])?;
        if spec.get("initial").is_none() {
            spec["initial"] = json!(0)
        }
        if spec.get("on_exhausted").is_none() {
            spec["on_exhausted"] = json!("pause")
        }
        if spec["initial"].as_u64() != Some(0) || spec["on_exhausted"] != "pause" {
            return Err(Error::Loop);
        }
    }
    for spec in root["reducers"].as_object_mut().unwrap().values_mut() {
        fields(spec, &["kind"], &["id_field"])?;
        if !matches!(
            text(spec, "kind")?,
            "replace" | "merge_disjoint" | "unique_by_id"
        ) {
            return Err(Error::Document);
        }
        if spec.get("id_field").is_none() {
            spec["id_field"] = json!("id")
        }
        text(spec, "id_field")?;
    }
    for (name, spec) in root["nodes"].as_object_mut().unwrap() {
        if name.trim().is_empty()
            || name.len() > 4096
            || matches!(name.as_str(), "START" | "END" | "__start__" | "__end__")
        {
            return Err(Error::Route);
        }
        normalize_node(spec)?;
        if object(&spec["state_writes"])?
            .keys()
            .any(|k| counters.contains(k))
        {
            return Err(Error::Loop);
        }
    }
    Ok(())
}

pub(super) fn endpoints(edge: &Value) -> Result<(String, String)> {
    fields(edge, &["from", "to"], &[])?;
    Ok((text(edge, "from")?.into(), text(edge, "to")?.into()))
}

fn normalize_node(spec: &mut Value) -> Result<()> {
    let kind = text(spec, "type")?.to_owned();
    let mut required = vec!["type", "bindings", "input_schema"];
    let mut optional = vec![
        "join",
        "permission",
        "timeout_seconds",
        "on_error",
        "state_writes",
    ];
    if kind != "branch" {
        required.push("output_schema")
    }
    match kind.as_str() {
        "agent" => {
            required.extend(["agent_ref", "model_ref", "tools"]);
            optional.extend(["prompt", "write_scope"]);
            text(spec, "agent_ref")?;
            if !spec["model_ref"].is_null() {
                text(spec, "model_ref")?;
            }
            let mut ids = BTreeSet::new();
            for tool in array(&spec["tools"])? {
                let tool = tool
                    .as_str()
                    .filter(|v| !v.trim().is_empty())
                    .ok_or(Error::Document)?;
                if !ids.insert(tool) {
                    return Err(Error::Document);
                }
            }
            if spec.get("prompt").is_none() {
                spec["prompt"] = json!("")
            }
            if !spec["prompt"].is_string() {
                return Err(Error::Document);
            }
            if let Some(scope) = spec.get("write_scope") {
                let boundary: zeekagent_delegation::WriteScope =
                    serde_json::from_value(scope.clone()).map_err(|_| Error::Permission)?;
                boundary
                    .restrict(FileScope::default())
                    .map_err(|_| Error::Permission)?;
            }
        }
        "mcp_tool" => {
            required.extend(["server_ref", "tool_name"]);
            text(spec, "server_ref")?;
            text(spec, "tool_name")?;
        }
        "subgraph" => {
            required.extend(["workflow_ref", "workflow_digest"]);
            text(spec, "workflow_ref")?;
            if !text(spec, "workflow_digest")?
                .strip_prefix("sha256:")
                .is_some_and(|d| {
                    d.len() == 64
                        && d.bytes()
                            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
                })
            {
                return Err(Error::Document);
            }
        }
        "branch" => {
            optional.push("output_schema");
            required.extend(["rules", "default_to"]);
            text(spec, "default_to")?;
            let rules = array(&spec["rules"])?;
            if rules.is_empty() {
                return Err(Error::Condition);
            }
            for rule in rules {
                fields(rule, &["when", "to"], &[])?;
                text(rule, "to")?;
                object(&rule["when"])?;
            }
        }
        "approval" => {
            required.extend(["prompt", "decision_field"]);
            optional.push("on_reject");
            text(spec, "prompt")?;
            text(spec, "decision_field")?;
            if spec.get("on_reject").is_none() {
                spec["on_reject"] = json!("terminate")
            }
            if !matches!(text(spec, "on_reject")?, "terminate" | "pause") {
                return Err(Error::Document);
            }
        }
        "code" => return Err(Error::UnsupportedCode),
        _ => return Err(Error::Document),
    }
    fields(spec, &required, &optional)?;
    if let Some(permission) = spec.get("permission") {
        serde_json::from_value::<PermissionLevel>(permission.clone())
            .map_err(|_| Error::Permission)?;
    }
    if let Some(timeout) = spec.get("timeout_seconds") {
        positive(timeout)?;
    }
    if spec.get("join").is_some_and(|v| v != "all" && v != "any") {
        return Err(Error::Route);
    }
    if let Some(policy) = spec.get("on_error") {
        match text(policy, "mode")? {
            "skip" => fields(policy, &["mode", "replacement_output"], &[])?,
            "pause" | "terminate" => fields(policy, &["mode"], &[])?,
            _ => return Err(Error::Document),
        }
    }
    if spec.get("state_writes").is_none() {
        spec["state_writes"] = json!({})
    }
    Ok(())
}

pub(super) fn branch_output() -> Value {
    json!({"type":"object","required":["matched","route"],"additionalProperties":false,
        "properties":{"matched":{"type":"boolean"},"route":{"type":"string"}}})
}

/// Compile the complete value and every branch before any callback or tool can
/// run. External references are resolved by the host and then pinned by digest.
pub fn compile(input: &Value) -> Result<Graph> {
    bounded(input)?;
    let mut document = input.clone();
    profile(&mut document)?;
    let mut resolve = schemas::Profile {
        defs: object(&document["$defs"])?,
        remaining: MAX_STEPS,
    };
    let input = resolve.resolve(&document["input_schema"])?;
    let output = resolve.resolve(&document["output_schema"])?;
    let state = resolve.resolve(&document["state_schema"])?;
    let mut inputs = BTreeMap::new();
    let mut outputs = BTreeMap::new();
    for (name, spec) in object(&document["nodes"])? {
        let incoming = resolve.resolve(&spec["input_schema"])?;
        let outgoing = if let Some(schema) = spec.get("output_schema") {
            resolve.resolve(schema)?
        } else {
            branch_output()
        };
        if spec["on_error"]["mode"] == "skip" {
            schemas::validate(&outgoing, &spec["on_error"]["replacement_output"])?;
        }
        if spec["type"] == "branch" {
            for rule in array(&spec["rules"])? {
                conditions::check(&rule["when"], &incoming, &state)?;
            }
        }
        inputs.insert(name.clone(), incoming);
        outputs.insert(name.clone(), outgoing);
    }
    let mut graph = Graph {
        document,
        input,
        state,
        output,
        inputs,
        outputs,
        edges: BTreeSet::new(),
        parents: BTreeMap::new(),
        loops: BTreeMap::new(),
        bodies: BTreeMap::new(),
    };
    let refs = bindings::check(&graph)?;
    flow::check(&mut graph, &refs)?;
    Ok(graph)
}
