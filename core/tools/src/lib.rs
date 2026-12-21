//! Pure tool catalog. Discovery is a projection of currently eligible tools.
//! Neither names, aliases nor successful argument validation grant authority.
#![forbid(unsafe_code)]

mod definitions;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;
use zeekagent_model_api::{Parameter, ToolCall, ToolDefinition};

#[derive(thiserror::Error, Debug, Eq, PartialEq)]
pub enum Invalid {
    #[error("This tool is unavailable in the current scope.")]
    Unavailable,
    #[error("The arguments do not satisfy this tool's schema.")]
    Arguments,
    #[error("Choose exactly one selector for this operation.")]
    Selector,
    #[error("Use an exact authorized tool name to load its schema.")]
    Ambiguous,
}

pub struct Entry {
    name: String,
    description: String,
    parameters: Value,
    validator: jsonschema::Validator,
}
impl Entry {
    fn new(name: &str, description: &str, properties: Value, required: &[&str]) -> Self {
        let parameters = json!({"type":"object","properties":properties,"required":required,"additionalProperties":false});
        let validator = jsonschema::options()
            .with_draft(jsonschema::Draft::Draft202012)
            .build(&parameters)
            .expect("invalid built-in tool definition");
        Self {
            name: name.to_string(),
            description: description.to_string(),
            parameters,
            validator,
        }
    }
    fn to_model(&self, name: &str) -> ToolDefinition {
        ToolDefinition {
            name: name.to_owned(),
            description: self.description.clone(),
            parameters: self
                .parameters
                .as_object()
                .expect("built-in parameters")
                .clone(),
            strict: Parameter::Omitted,
        }
    }
}

static CATALOG: LazyLock<BTreeMap<String, Entry>> = LazyLock::new(|| {
    definitions::catalog()
        .into_iter()
        .map(|item| (item.name.clone(), item))
        .collect()
});

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Single,
    Standard,
}

pub struct Surface {
    mode: Mode,
    available: BTreeSet<String>,
    selected: BTreeSet<String>,
}

pub struct Request {
    pub name: String,
    pub arguments: Value,
}

fn alias(name: &str) -> &str {
    match name {
        "read_file" | "list_directory" | "read_artifact" => "read",
        "write_file" => "write",
        "edit_file" => "edit",
        "run_validation" | "run_shell" => "run",
        other => other,
    }
}
impl Surface {
    pub fn reserved(name: &str) -> bool {
        CATALOG.contains_key(name) || CATALOG.keys().any(|canonical| alias(canonical) == name)
    }

    /// Only a registered executor may supply a capability. A checkpoint
    /// can request a prior selection but cannot restore a revoked permission.
    pub fn new(mode: Mode, available: BTreeSet<String>, selected: BTreeSet<String>) -> Self {
        let mut available = available;
        available.retain(|name| {
            CATALOG.contains_key(name)
                && !(mode == Mode::Single
                    && matches!(name.as_str(), "delegate" | "spawn_agent" | "wait_agent"))
        });
        let selected = available.intersection(&selected).cloned().collect();
        Self {
            mode,
            available,
            selected,
        }
    }
    fn public<'a>(&self, name: &'a str) -> &'a str {
        if self.mode == Mode::Single {
            alias(name)
        } else {
            name
        }
    }

    pub fn offered(&self) -> Vec<ToolDefinition> {
        let mut tools = BTreeMap::<&str, ToolDefinition>::new();
        for name in &self.selected {
            let public = self.public(name);
            let mut tool = CATALOG[name].to_model(public);
            if public == "read" {
                tool.description="Select a file by path, folder by directory, or authorized artifact by artifact_id. Use only one available selector.".into();
                if name == "list_directory" {
                    let field = tool.parameters["properties"]
                        .as_object_mut()
                        .unwrap()
                        .remove("path")
                        .unwrap();
                    tool.parameters["properties"]["directory"] = field;
                }
                tool.parameters["required"] = json!([]);
            }
            if public == "run" {
                let modes: Vec<_> = [("run_validation", "validation"), ("run_shell", "workspace")]
                    .into_iter()
                    .filter_map(|(k, v)| self.selected.contains(k).then_some(v))
                    .collect();
                tool.description="Choose validation for an offline frozen test with input_paths. Workspace commands require explicit target workspace.".into();
                tool.parameters["properties"]["target"] = json!({"type":"string","enum":modes});
                tool.parameters["required"] = json!(["program", "argv"]);
            }
            if let Some(prior) = tools.get_mut(public) {
                prior.parameters["properties"]
                    .as_object_mut()
                    .unwrap()
                    .extend(tool.parameters["properties"].as_object().unwrap().clone());
            } else {
                tools.insert(public, tool);
            }
        }
        tools.into_values().collect()
    }

    pub fn resolve(&self, call: &ToolCall) -> Result<Request, Invalid> {
        let mut args = Value::Object(call.arguments.clone());
        let name = if self.mode == Mode::Single {
            match call.name.as_str() {
                "read" => {
                    let names: Vec<_> = ["directory", "path", "artifact_id"]
                        .into_iter()
                        .filter(|key| args.get(key).is_some())
                        .collect();
                    match names.as_slice() {
                        ["directory"] => {
                            args["path"] =
                                args.as_object_mut().unwrap().remove("directory").unwrap();
                            "list_directory"
                        }
                        ["path"] => "read_file",
                        ["artifact_id"] => "read_artifact",
                        _ => return Err(Invalid::Selector),
                    }
                }
                "write" => "write_file",
                "edit" => "edit_file",
                "run" => {
                    let target = args
                        .as_object_mut()
                        .unwrap()
                        .remove("target")
                        .unwrap_or_else(|| json!("validation"));
                    if target == "validation" {
                        if args["write_paths"] == json!([])
                            && args["input_paths"]
                                .as_array()
                                .is_some_and(|a| !a.is_empty())
                        {
                            args.as_object_mut().unwrap().remove("write_paths");
                        }
                        "run_validation"
                    } else if target == "workspace" {
                        "run_shell"
                    } else {
                        return Err(Invalid::Selector);
                    }
                }
                name if alias(name) != name => return Err(Invalid::Unavailable),
                name => name,
            }
        } else {
            call.name.as_str()
        };
        if !self.selected.contains(name) {
            return Err(Invalid::Unavailable);
        }
        if !CATALOG[name].validator.is_valid(&args) {
            return Err(Invalid::Arguments);
        }
        Ok(Request {
            name: name.to_string(),
            arguments: args,
        })
    }

    pub fn search(&self, args: &Value) -> Result<(Value, Option<String>), Invalid> {
        if !self.selected.contains("search_tools")
            || !CATALOG["search_tools"].validator.is_valid(args)
        {
            return Err(Invalid::Arguments);
        }
        let term = args["query"]
            .as_str()
            .ok_or(Invalid::Arguments)?
            .trim()
            .to_ascii_lowercase();
        if term.is_empty() {
            return Err(Invalid::Arguments);
        }
        let mut matches: Vec<_> = self
            .available
            .iter()
            .filter(|name| {
                let item = &CATALOG[*name];
                let haystack = format!(
                    "{} {} {}",
                    name,
                    self.public(name),
                    item.description.to_ascii_lowercase()
                );
                term.split_whitespace().all(|p| haystack.contains(p))
            })
            .collect();
        matches.sort_by_key(|name| (*name != &term, !name.starts_with(&term), *name));
        let exact = matches.first().copied().filter(|v| *v == &term);
        let loaded = if args["load"] == true {
            Some(
                exact
                    .or_else(|| (matches.len() == 1).then(|| matches[0]))
                    .ok_or(Invalid::Ambiguous)?
                    .clone(),
            )
        } else {
            None
        };
        if args["include_schema"] == true && exact.is_none() {
            return Err(Invalid::Ambiguous);
        }
        let mut items = Vec::new();
        for name in matches
            .into_iter()
            .take(args["limit"].as_u64().unwrap_or(3) as usize)
        {
            let entry = &CATALOG[name];
            let mut item =
                json!({"name":name,"call_as":self.public(name),"description":entry.description});
            if args["include_schema"] == true && Some(name) == exact {
                let mut selected = self.selected.clone();
                selected.insert(name.clone());
                let offered = Self::new(self.mode, self.available.clone(), selected).offered();
                let schema = offered
                    .into_iter()
                    .find(|x| x.name == self.public(name))
                    .ok_or(Invalid::Unavailable)?;
                item["parameters"] = Value::Object(schema.parameters);
            }
            items.push(item);
        }
        Ok((json!({"items":items,"loaded_next_turn":loaded}), loaded))
    }
}
