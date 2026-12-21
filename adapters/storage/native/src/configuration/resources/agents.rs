use super::*;

const MAIN: &str = "zeekagent";
const BUILTIN: &str = include_str!("../../../../../../resources/prompts/standard-system.txt");

fn main_definition() -> Value {
    json!({
        "name":MAIN,"permission":"full","type":"main",
        "description":"Deliver verified changes with adaptive parallel tasks and controlled integration.",
        "system_prompt":BUILTIN.trim_ascii_end(),
        "tools":[
            "search_tools","manage_context","read_file","list_directory","search_files","search_content",
            "git_status","git_diff","git_log","web_search","web_fetch","read_artifact","list_handoffs","read_handoff",
            "write_file","edit_file","delete_file","delete_directory","git_commit","git_push","git_pull",
            "run_shell","get_process","stop_process","ask_user","use_skill","run_workflow","remember_memory","mcp:*",
            "run_validation","run_browser","submit_verification","report_agent_blocked","report_to_coordinator",
            "start_agent_task","get_agent_tasks","wait_agent_tasks","reply_agent_task","cancel_agent_task",
            "send_agent_task_message","configure_module_pipeline","get_module_pipeline","publish_module_delivery",
            "accept_module_delivery","repair_module_deliveries","delegate"
        ],
        "skills":["*"],"model_ref":null,"delegation":{"enabled":true,"template_refs":[]},
    })
}

fn delegation(tool: &str) -> bool {
    matches!(
        tool,
        "delegate"
            | "start_agent_task"
            | "reply_agent_task"
            | "cancel_agent_task"
            | "wait_agent_tasks"
            | "get_agent_tasks"
            | "send_agent_task_message"
            | "configure_module_pipeline"
            | "accept_module_delivery"
            | "repair_module_deliveries"
            | "spawn_agent"
            | "wait_agent"
    )
}

pub(super) fn normalized(mut value: Value) -> Result<Value> {
    validation::check("AgentDefinition", &value)?;
    let name = field(&value, "name")?;
    if value.get("extends").is_some() && (name != MAIN || value["extends"] != "builtin")
        || name == MAIN && value["type"] != "main"
    {
        return Err(invalid(
            "Only the same-name main agent may extend the built-in definition.",
        ));
    }
    if let Some(policy) = value.get_mut("delegation") {
        let fields = policy.as_object_mut().ok_or_else(conflict)?;
        fields.entry("enabled").or_insert(json!(false));
        fields.entry("template_refs").or_insert(json!([]));
        let refs = policy["template_refs"].as_array().ok_or_else(conflict)?;
        let mut seen = BTreeSet::new();
        if refs.iter().any(|v| {
            !v.as_str()
                .is_some_and(|s| !s.trim().is_empty() && seen.insert(s))
        }) {
            return Err(invalid("Template references must be unique and nonempty."));
        }
    }
    for name in ["tools", "skills"] {
        if let Some(items) = value[name].as_array() {
            let mut seen = BTreeSet::new();
            if items.iter().any(|v| {
                !v.as_str()
                    .is_some_and(|s| !s.trim().is_empty() && seen.insert(s))
            }) {
                return Err(invalid("Use unique nonempty tool and skill references."));
            }
        }
    }
    if value["type"] == "sub"
        && (value["delegation"]["enabled"] == true
            || value["delegation"]["template_refs"]
                .as_array()
                .is_some_and(|l| !l.is_empty())
            || value["tools"]
                .as_array()
                .is_some_and(|l| l.iter().any(|v| v.as_str().is_some_and(delegation))))
    {
        return Err(invalid("A sub task template cannot delegate."));
    }
    if value.get("extends").is_none() {
        let obj = value.as_object_mut().ok_or_else(conflict)?;
        obj.entry("model_ref").or_insert(Value::Null);
        obj.entry("tools").or_insert(json!([]));
        obj.entry("skills").or_insert(json!([]));
        obj.entry("permission").or_insert(json!("workspace_full"));
        obj.entry("delegation")
            .or_insert(json!({"enabled":false,"template_refs":[]}));
    }
    Ok(value)
}

pub(super) fn resolve(value: &Value) -> Result<Value> {
    if value.get("extends").is_none() {
        return Ok(value.clone());
    }
    let mut result = main_definition();
    for (key, item) in value.as_object().ok_or_else(conflict)? {
        if key != "extends" {
            result[key] = item.clone();
        }
    }
    normalized(result)
}

pub(in crate::configuration) fn identity(
    name: &str,
    layer: &str,
    owner: Option<&str>,
) -> Result<String> {
    let digest = digest(&json!({"name":name,"scope":layer,"workspace_id":owner}))?;
    Ok(format!("agent_{}", &digest[7..39]))
}

pub(super) fn build(source: Source<'_>, definition: Value) -> Result<Entry> {
    let definition = normalized(definition)?;
    let effective = resolve(&definition)?;
    let mut tools = Vec::new();
    let mut absent = Vec::new();
    for name in effective["tools"]
        .as_array()
        .ok_or_else(conflict)?
        .iter()
        .filter_map(Value::as_str)
    {
        if zeekagent_tools::registered(name)
            || name.starts_with("mcp:")
            || name.starts_with("mcp_tool_")
        {
            tools.push(name.to_string());
        } else {
            absent.push(name.to_string());
        }
    }
    let id = identity(field(&definition, "name")?, source.layer, source.owner())?;
    let mut entry = source.entry("agent", &id, definition)?;
    entry.value["effective_tools"] = json!(tools);
    if !absent.is_empty() {
        absent.sort();
        entry.value["diagnostics"] = json!([diagnostic(
            "unavailable_agent_tools",
            "warning",
            "Some declared tools are not registered in this service.",
            json!({"tools":absent})
        )]);
    }
    Ok(entry)
}

pub(super) fn builtin() -> Result<Entry> {
    let value = main_definition();
    build(
        Source {
            scope: None,
            layer: "builtin",
            path: None,
            digest: digest(&value)?,
        },
        value,
    )
}

pub(super) fn scan(scope: &Scope, prior: &Entries, target: &mut Entries) -> Result<()> {
    let root = scope.file("agents");
    let layer = managed(scope.id.as_deref());
    let paths = scope
        .list(&root)?
        .into_iter()
        .filter(|path| {
            let lower = path.to_ascii_lowercase();
            lower.ends_with(".yaml") || lower.ends_with(".yml")
        })
        .collect::<Vec<_>>();
    if paths.len() > 256 {
        return Err(Error::new(
            409,
            "capacity_exceeded",
            "The agent directory exceeds 256 definitions.",
        ));
    }
    let mut total = 0;
    for path in paths {
        let relative = format!("{root}/{path}");
        let raw = scope.read(&relative)?;
        let Some(bytes) = raw.as_deref() else {
            continue;
        };
        total += bytes.len();
        if total > 8 * 1024 * 1024 {
            return Err(too_large());
        }
        let checksum = files::hash(Some(bytes));
        let source = Source {
            scope: Some(scope),
            layer,
            path: Some(relative.clone()),
            digest: checksum.clone(),
        };
        let item = match super::super::decode_yaml(bytes).and_then(|v| build(source, v)) {
            Ok(entry) => entry,
            Err(_) => {
                let Some(previous) = prior.values().find(|row| {
                    row.layer == layer
                        && row.owner == scope.key()
                        && row.exists()
                        && row.relative_path.as_deref() == Some(&relative)
                }) else {
                    return Err(invalid(
                        "An invalid agent declaration prevents resolving this scope safely.",
                    ));
                };
                let mut entry = previous.clone();
                entry.value["source"]["digest"] = json!(checksum);
                entry.value["diagnostics"] = json!([diagnostic(
                    "invalid_agent_source",
                    "error",
                    "Repair this definition before using the agent.",
                    json!({})
                )]);
                entry
            }
        };
        if let Some(same) = target.get_mut(item.id()) {
            same.value["diagnostics"] = json!([diagnostic(
                "duplicate_agent_source",
                "error",
                "Multiple files define the same agent in this source.",
                json!({})
            )]);
        } else {
            target.insert(item.id().to_owned(), item);
        }
    }
    Ok(())
}

pub(super) fn bind(entries: &Entries, reference: &str, role: &str) -> Result<Value> {
    let agents = || entries.values().filter(|row| row.exists());
    let selected = agents()
        .find(|row| row.id() == reference)
        .or_else(|| agents().find(|row| row.value["source"]["qualified_name"] == reference))
        .or_else(|| {
            agents()
                .filter(|row| row.name == reference)
                .max_by_key(|row| catalog::rank(&row.layer))
        })
        .ok_or_else(Error::missing)?;
    if !selected.active() {
        return Err(forbidden());
    }
    let definition = resolve(&selected.value["definition"])?;
    if definition["type"] != role {
        return Err(invalid("The selected agent has the wrong role."));
    }
    let describe =
        |row: &Entry| json!({"id":row.id(),"version":row.version(),"digest":row.digest()});
    let mut refs = vec![describe(selected)];
    if selected.value["definition"]["extends"] == "builtin" {
        let parent = agents()
            .find(|r| r.layer == "builtin" && r.name == selected.name)
            .ok_or_else(conflict)?;
        refs.push(describe(parent));
    }
    Ok(
        json!({"id":selected.id(),"version":selected.version(),"definition":definition,
        "source":selected.value["source"],"sources":refs,"effective_tools":selected.value["effective_tools"]}),
    )
}
