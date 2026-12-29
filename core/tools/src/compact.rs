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
        tool.description = format!("Select exactly one: {}.", selectors.join(", "));
        if selectors.len() == 1 {
            tool.parameters.insert("required".into(), json!(selectors));
        } else {
            tool.parameters.remove("required");
            tool.parameters.insert("anyOf".into(), json!(choices));
        }
    }

    /// Apply the command contract once, after merging the available fields.
    /// Omitted targets are always validation. A named suite gets its own
    /// input directory and cannot be used for an empty-environment probe.
    pub(super) fn run_contract(&self, tool: &mut ToolDefinition) {
        let modes: Vec<_> = [("run_validation", "validation"), ("run_shell", "workspace")]
            .into_iter()
            .filter_map(|(op, mode)| self.selected.contains(op).then_some(mode))
            .collect();
        let schema = &mut tool.parameters;
        schema["properties"]["target"] = json!({"type":"string","enum":modes});
        if !self.selected.contains("run_validation") {
            tool.description = self.description("run_shell").into();
            schema.insert("required".into(), json!(["program", "argv", "target"]));
            return;
        }

        tool.description = definitions::VALIDATION.into();
        let mut validation = json!({
            "if":{"required":["input_paths"],"properties":{"input_paths":{"maxItems":0}}},
            "then":{"properties":{"cwd":{"const":"."}},"not":{"required":["remeasure_process_id"]}}
        });
        if self.python {
            tool.description
                .push_str(" Verbose unittest may use relative cwd as its only input.");
            let mut direct = json!({"required":["program","argv"],"anyOf":[
                {"required":["input_paths"]},
                {"required":["cwd"],"properties":{"program":{"enum":["python","python3"]}}}
            ]});
            if self.test_selections() {
                direct["not"] = json!({"required":["test_set"]});
                validation["anyOf"] = json!([direct, {
                    "required":["test_set"],"not":{"required":["argv"]},
                    "properties":{"program":{"const":"python"},"input_paths":{"minItems":1}}
                }]);
                schema["properties"]["test_set"] = json!({
                    "type":"string","pattern":"^(quick|benchmark):[a-f0-9]{16}$",
                    "description":concat!("Offered test_sets key instead of argv. Quick skips benchmarks. ",
                        "Default input: test directory. Declare other inputs.")
                });
            } else {
                validation
                    .as_object_mut()
                    .unwrap()
                    .append(direct.as_object_mut().unwrap());
            }
        } else {
            validation["required"] = json!(["program", "argv", "input_paths"]);
        }

        schema.remove("required");
        if !self.selected.contains("run_shell") {
            schema.append(validation.as_object_mut().unwrap());
            return;
        }
        tool.description
            .push_str(" Set target=workspace for workspace commands.");
        validation["properties"] = json!({"target":{"const":"validation"}});
        let inputs = &self.entry("run_validation").parameters["properties"];
        for key in schema["properties"].as_object().unwrap().keys() {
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
            if let Some(condition) = schema.remove(field) {
                command[field] = condition;
            }
        }
        schema.insert("anyOf".into(), json!([validation, command]));
    }
}
