//! Project only the selected canonical operations. The runtime still validates
//! the resolved operation using its original, narrower validator.
use super::*;

pub(super) const READERS: [(&str, &str); 3] = [
    ("read_file", "path"),
    ("list_directory", "directory"),
    ("read_artifact", "artifact_id"),
];

pub(super) fn select_reader(args: &mut Value) -> Result<&'static str, Invalid> {
    let mut matches = READERS.iter().filter(|(_, key)| args.get(key).is_some());
    let &(name, selector) = matches.next().ok_or(Invalid::Selector)?;
    if matches.next().is_some() {
        return Err(Invalid::Selector);
    }
    if selector == "directory" {
        args["path"] = args.as_object_mut().unwrap().remove(selector).unwrap();
    }
    Ok(name)
}

impl Surface {
    pub(super) fn read_contract(&self, tool: &mut ToolDefinition) {
        let mut choices = Vec::new();
        let mut selectors = Vec::new();
        for (name, key) in READERS {
            if !self.selected.contains(name) {
                continue;
            }
            let entry = self.entry(name);
            let props = &entry.parameters["properties"];
            let mut fields = serde_json::Map::new();
            for field in tool.parameters["properties"].as_object().unwrap().keys() {
                let allowed = if name == "list_directory" {
                    field == key || field != "path" && props.get(field).is_some()
                } else {
                    props.get(field).is_some()
                };
                if !allowed {
                    fields.insert(field.clone(), json!({"not":{}}));
                }
            }
            choices.push(json!({"required":[key],"properties":fields}));
            selectors.push(key);
        }
        tool.description = format!(
            "Choose one of {}. Use only its fields.",
            selectors.join(", ")
        );
        if selectors.len() == 1 {
            tool.parameters.insert("required".into(), json!(selectors));
        } else {
            tool.parameters.insert("anyOf".into(), json!(choices));
        }
    }

    pub(super) fn run_contract(&self, tool: &mut ToolDefinition) {
        let validate = self.selected.contains("run_validation");
        let workspace = self.selected.contains("run_shell");
        if !validate {
            tool.parameters
                .insert("required".into(), json!(["program", "argv", "target"]));
            return;
        }
        let mut validation = json!({"properties":{"target":{"const":"validation"}},
            "if":{"required":["input_paths"],"properties":{"input_paths":{"maxItems":0}}},
            "then":{"properties":{"cwd":{"const":"."}},"not":{"required":["remeasure_process_id"]}}});
        if workspace {
            let inputs = &self.entry("run_validation").parameters["properties"];
            for key in tool.parameters["properties"].as_object().unwrap().keys() {
                if inputs.get(key).is_none() && !matches!(key.as_str(), "test_set" | "target") {
                    validation["properties"][key] = json!({"not":{}});
                }
            }
            let mut command = json!({"required":["target","program","argv"],
                "properties":{"target":{"const":"workspace"},"input_paths":{"minItems":1},
                "argv":{"maxItems":256},"remeasure_process_id":{"not":{}}}});
            if self.test_selections() {
                command["properties"]["test_set"] = json!({"not":{}});
            }
            for field in ["if", "then"] {
                if let Some(condition) = self.entry("run_shell").parameters.get(field) {
                    command[field] = condition.clone();
                }
            }
            tool.parameters
                .insert("allOf".into(), json!([{"anyOf":[validation,command]}]));
        } else {
            for field in ["if", "then"] {
                tool.parameters
                    .insert(field.into(), validation[field].take());
            }
        }
    }
}
