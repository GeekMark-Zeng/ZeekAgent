use super::{schemas::*, *};

#[derive(Default)]
pub(super) struct References {
    pub nodes: BTreeMap<String, BTreeSet<String>>,
    pub finalize: BTreeSet<String>,
}

fn tree(
    graph: &Graph,
    value: &Value,
    current: Option<&Value>,
    refs: &mut BTreeSet<String>,
) -> Result<Value> {
    let mut properties = Object::new();
    for (key, binding) in object(value)? {
        let map = object(binding)?;
        let schema = if let Some(literal) = map.get("value") {
            if map.len() != 1 {
                return Err(Error::Binding);
            }
            json!({"const":literal})
        } else if let Some(target) = map.get("from") {
            if map.len() != 1 {
                return Err(Error::Binding);
            }
            let parts = pointer(target.as_str().ok_or(Error::Binding)?)?;
            match parts[0].as_str() {
                "input" => select(&graph.input, &parts[1..])?,
                "state" => select(&graph.state, &parts[1..])?,
                "output" => select(current.ok_or(Error::Binding)?, &parts[1..])?,
                "nodes" if parts.len() >= 3 && parts[2] == "output" => {
                    refs.insert(parts[1].clone());
                    select(
                        graph.outputs.get(&parts[1]).ok_or(Error::Binding)?,
                        &parts[3..],
                    )?
                }
                _ => return Err(Error::Binding),
            }
            .clone()
        } else if current.is_some() && !map.is_empty() {
            tree(graph, binding, current, refs)?
        } else {
            return Err(Error::Binding);
        };
        properties.insert(key.clone(), schema);
    }
    Ok(json!({"type":"object","properties":properties,
        "required":properties.keys().collect::<Vec<_>>(),"additionalProperties":false}))
}

fn mandatory(parent: &Value, key: &str) -> bool {
    parent["required"]
        .as_array()
        .is_some_and(|keys| keys.iter().any(|s| s == key))
}

pub(super) fn check(graph: &Graph) -> Result<References> {
    let root = &graph.document;
    if [&graph.input, &graph.output, &graph.state]
        .into_iter()
        .any(|v| kinds(v) != OBJECT)
    {
        return Err(Error::Binding);
    }
    let state = &graph.state["properties"];
    validate(&graph.state, &root["initial_state"])?;
    if object(&root["initial_state"])?
        .keys()
        .any(|key| state.get(key).is_none())
    {
        return Err(Error::Binding);
    }
    for (key, spec) in object(&root["reducers"])? {
        let value = state.get(key).ok_or(Error::Binding)?;
        match text(spec, "kind")? {
            "replace" => {}
            "merge_disjoint" if kinds(value) == OBJECT => {}
            "unique_by_id" if kinds(value) == ARRAY => {
                let field = text(spec, "id_field")?;
                let item = &value["items"];
                if kinds(item) != OBJECT
                    || !mandatory(item, field)
                    || kinds(select(item, &[field.into()])?) & !(STRING | NUMBER) != 0
                {
                    return Err(Error::Binding);
                }
            }
            _ => return Err(Error::Binding),
        }
    }
    let mut references = References::default();
    for (name, spec) in graph.scopes() {
        let refs = references.nodes.entry(name.to_owned()).or_default();
        let actual = tree(graph, &spec["bindings"], None, refs)?;
        let schema = &graph.inputs[name];
        if kinds(schema) != OBJECT || !accepts(&actual, schema) {
            return Err(Error::Binding);
        }
        let output = &graph.outputs[name];
        if spec["type"] == "branch" && !accepts(&document::branch_output(), output) {
            return Err(Error::Binding);
        }
        if spec["type"] == "approval" {
            let key = text(spec, "decision_field")?;
            if !mandatory(output, key) || kinds(select(output, &[key.into()])?) != BOOLEAN {
                return Err(Error::Binding);
            }
        }
        let writes = tree(graph, &spec["state_writes"], Some(output), refs)?;
        for (key, schema) in object(&writes["properties"])? {
            if !accepts(schema, state.get(key).ok_or(Error::Binding)?) {
                return Err(Error::Binding);
            }
        }
    }
    let final_output = tree(
        graph,
        &root["output_bindings"],
        None,
        &mut references.finalize,
    )?;
    if !accepts(&final_output, &graph.output) {
        return Err(Error::Binding);
    }
    Ok(references)
}

pub(super) fn resolve(tree: &Value, root: &Value) -> Result<Value> {
    let mut object_out = Object::new();
    for (key, item) in object(tree)? {
        let value = if let Some(plain) = item.get("value") {
            plain.clone()
        } else if let Some(path) = item["from"].as_str() {
            root.pointer(path).cloned().ok_or(Error::Binding)?
        } else {
            resolve(item, root)?
        };
        object_out.insert(key.clone(), value);
    }
    Ok(Value::Object(object_out))
}
