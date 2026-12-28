//! Pure tool catalog. Discovery is a projection of currently eligible tools.
//! Neither names, aliases nor successful argument validation grant authority.
#![forbid(unsafe_code)]

mod definitions;
mod repository;
pub use repository::{GIT_PROPOSALS, GIT_READS};
mod pipeline;
mod tasks;
mod validation;
pub use pipeline::MODULE_TOOLS;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, LazyLock};
pub use tasks::COORDINATION;
pub use validation::inferred_unittest_root;
use zeekagent_model_api::{Parameter, ToolCall, ToolDefinition};

#[derive(thiserror::Error, Debug, Eq, PartialEq)]
pub enum Invalid {
    #[error("This tool is unavailable in the current scope.")]
    Unavailable,
    #[error("The arguments do not satisfy this tool's schema.")]
    Arguments,
    #[error(
        "Invalid expected_digest. Copy the exact whole-file revision from the latest write or read of this path."
    )]
    FileRevision,
    #[error(
        "Invalid edits. Supply a nonempty array of objects with only old_text, new_text and optional boolean replace_all."
    )]
    EditFields,
    #[error(
        "Validation needs explicit input_paths. List only the required files or directories. Use [\".\"] only if the entire allowed tree is intended."
    )]
    MissingValidationInputs,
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
        Self::from_schema(name, description, parameters)
    }

    fn from_schema(name: &str, description: &str, parameters: Value) -> Self {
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

pub const FILE_READS: &[&str] = &[
    "read_file",
    "list_directory",
    "search_files",
    "search_content",
];

// Keep the ordinary validators and approval contracts. There is no relative
// root in an unbound session, including when discovery returns full help.
static EXTERNAL_READS: LazyLock<BTreeMap<&str, Entry>> = LazyLock::new(|| {
    FILE_READS
        .iter()
        .map(|&name| {
            let original = &CATALOG[name];
            let mut schema = original.parameters.clone();
            let scope = "Use an absolute local path. Access may require separate approval.";
            schema["properties"]["path"]["description"] = json!(scope);
            let description = if name == "list_directory" {
                "List direct directory entries."
            } else {
                &original.description
            };
            (
                name,
                Entry::from_schema(name, &format!("{description} {scope}"), schema),
            )
        })
        .collect()
});

/// Public definitions in this build. Availability for a particular turn
/// still depends on the installed executor, owner and current authority.
pub fn registered(name: &str) -> bool {
    CATALOG.contains_key(name) || name == "run_workflow"
}

/// Only replace arguments of an already materialized single-effect action.
/// This is not discovery: it cannot select a new tool or grant permission.
pub fn review_schema(name: &str) -> Option<&'static Value> {
    match name {
        "read_file" | "list_directory" | "search_files" | "search_content" | "write_file"
        | "edit_file" | "delete_file" | "delete_directory" | "run_shell" => {
            CATALOG.get(name).map(|entry| &entry.parameters)
        }
        _ => None,
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Single,
    Standard,
}

static EXPLICIT_VERIFICATION: LazyLock<Entry> = LazyLock::new(|| definitions::verification(false));
static CONTENT_WRITE: LazyLock<Entry> = LazyLock::new(|| definitions::writer(false));

static ISOLATED_COMMAND: LazyLock<Entry> = LazyLock::new(|| {
    let mut parameters = CATALOG["run_shell"].parameters.clone();
    let props = parameters["properties"].as_object_mut().unwrap();
    for key in [
        "write_paths",
        "input_paths",
        "justification",
        "sandbox_permissions",
    ] {
        props.remove(key);
    }
    props.insert(
        "shell".into(),
        json!({"type":"string","enum":["default","sh","bash"]}),
    );
    props.insert("network_targets".into(),json!({"type":"array","maxItems":64,
        "description":"Optional exact destinations. Each needs approval. Egress is denied otherwise.",
        "items":{"type":"object","required":["host","port"],"additionalProperties":false,"properties":{
            "host":{"type":"string","minLength":1,"maxLength":253},
            "port":{"type":"integer","minimum":1,"maximum":65535},
            "allow_private":{"type":"boolean"}
        }}
    }));
    parameters.as_object_mut().unwrap().remove("if");
    parameters.as_object_mut().unwrap().remove("then");
    Entry::from_schema(
        "run_shell",
        "Use a program installed in the selected Linux image, or a literal sh or bash command. Use a relative cwd in the disposable workspace snapshot. Network destinations require approval.",
        parameters,
    )
});

#[derive(Clone, Default)]
pub struct LocalPrograms {
    pub programs: Vec<String>,
    pub pwsh: bool,
}

#[derive(Clone)]
pub struct Surface {
    mode: Mode,
    external_reads_only: bool,
    abbreviate: bool,
    python: bool,
    container: bool,
    local: Option<LocalPrograms>,
    tool_timeout_seconds: Option<u64>,
    available: BTreeSet<String>,
    selected: BTreeSet<String>,
    extensions: Extensions,
}

/// Only schemas returned by the currently authorized executor are registered.
/// A checkpoint may remember names, but never contains the definitions.
#[derive(Clone, Default)]
pub struct Extensions(BTreeMap<String, Arc<Entry>>);

fn local_schema(value: &Value, depth: u16) -> bool {
    if depth > 48 {
        return false;
    }
    match value {
        Value::Object(map) => map.iter().all(|(name, item)| match name.as_str() {
            "$id" | "$schema" | "$dynamicRef" | "$recursiveRef" => false,
            "$ref" => item.as_str().is_some_and(|uri| uri.starts_with("#/")),
            _ => local_schema(item, depth + 1),
        }),
        Value::Array(items) => items.iter().all(|item| local_schema(item, depth + 1)),
        _ => true,
    }
}

impl Extensions {
    /// The runtime supplies only frozen, currently dispatchable versions.
    /// A catalog is metadata. The workflow service checks the full graph
    /// before starting a call and before each external effect.
    pub fn add_workflows(&mut self, catalog: &[Value]) -> Result<(), Invalid> {
        if catalog.is_empty() {
            return Ok(());
        }
        let data = serde_json::to_string(catalog).map_err(|_| Invalid::Arguments)?;
        let name = "run_workflow";
        if data.len() > 16 * 1024 * 1024 || self.0.contains_key(name) {
            return Err(Invalid::Arguments);
        }
        let entry = Entry::new(
            name,
            &format!(
                "Run an authorized workflow and return its output artifact. Select the exact workflow_id. Frozen catalog: {data}"
            ),
            json!({"workflow_id":{"type":"string","minLength":1},"input":{"type":"object"}}),
            &["workflow_id", "input"],
        );
        self.0.insert(name.into(), Arc::new(entry));
        Ok(())
    }

    pub fn add(&mut self, tool: ToolDefinition) -> Result<(), Invalid> {
        let name = tool.name;
        if name.is_empty()
            || name.len() > 64
            || Surface::reserved(&name)
            || self.0.contains_key(&name)
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
        {
            return Err(Invalid::Unavailable);
        }
        let parameters = Value::Object(tool.parameters);
        if parameters["type"] != "object"
            || !local_schema(&parameters, 0)
            || serde_json::to_vec(&parameters)
                .map_err(|_| Invalid::Arguments)?
                .len()
                > 256 * 1024
        {
            return Err(Invalid::Arguments);
        }
        let validator = jsonschema::options()
            .with_draft(jsonschema::Draft::Draft202012)
            .build(&parameters)
            .map_err(|_| Invalid::Arguments)?;
        self.0.insert(
            name.clone(),
            Arc::new(Entry {
                name,
                description: tool.description,
                parameters,
                validator,
            }),
        );
        Ok(())
    }
}

#[derive(Clone)]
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
        CATALOG.contains_key(name)
            || CATALOG.keys().any(|canonical| alias(canonical) == name)
            || matches!(
                name,
                "delegate"
                    | "spawn_agent"
                    | "wait_agent"
                    | "run_browser"
                    | "report_to_coordinator"
                    | "submit_verification"
                    | "run_command"
                    | "run_workflow"
                    | "model_request"
            )
    }
    pub fn with_extensions(mut self, extensions: &Extensions, loaded: &BTreeSet<String>) -> Self {
        self.available.extend(extensions.0.keys().cloned());
        self.selected.extend(
            extensions
                .0
                .keys()
                .filter(|name| loaded.contains(*name))
                .cloned(),
        );
        self.extensions = extensions.clone();
        self
    }
    pub fn with_automatic_binding(mut self, enabled: bool) -> Self {
        self.abbreviate = enabled;
        self
    }

    /// Project the run's frozen deadline. The executor still validates every request.
    pub fn with_tool_timeout(mut self, seconds: Option<u64>) -> Self {
        self.tool_timeout_seconds = seconds;
        self
    }

    pub fn with_container(mut self, enabled: bool) -> Self {
        self.container = enabled;
        if enabled {
            for name in ["run_validation", "run_browser"] {
                self.available.remove(name);
                self.selected.remove(name);
            }
        }
        self
    }

    pub fn with_local_programs(mut self, local: Option<&LocalPrograms>) -> Self {
        self.local = local.cloned();
        self
    }

    fn supports_pwsh(&self) -> bool {
        self.mode == Mode::Standard
            && !self.container
            && self.local.as_ref().is_some_and(|local| local.pwsh)
    }

    fn description(&self, name: &str) -> &str {
        if self.mode == Mode::Single && name == "run_shell" {
            if self.container {
                return "Use target workspace and direct argv for a program installed in the selected Linux image. Runs in a disposable workspace snapshot. Network destinations require approval.";
            }
            return "Use target workspace with a registered program and direct argv. No literal shell or PATH lookup.";
        }
        &self.entry(name).description
    }

    fn entry(&self, name: &str) -> &Entry {
        if name == "write_file"
            && (self.external_reads_only || !self.available.contains("read_file"))
        {
            return &CONTENT_WRITE;
        }
        if self.external_reads_only
            && let Some(entry) = EXTERNAL_READS.get(name)
        {
            return entry;
        }
        if name == "run_shell" && self.container {
            return &ISOLATED_COMMAND;
        }
        if name == "submit_verification" && !self.abbreviate {
            return &EXPLICIT_VERIFICATION;
        }
        CATALOG
            .get(name)
            .unwrap_or_else(|| &self.extensions.0[name])
    }

    /// Only a registered executor may supply a capability. A checkpoint
    /// can request a prior selection but cannot restore a revoked permission.
    pub fn new(mode: Mode, available: BTreeSet<String>, selected: BTreeSet<String>) -> Self {
        let mut available = available;
        available.retain(|name| {
            CATALOG.contains_key(name)
                && !(mode == Mode::Single
                    && (matches!(
                        name.as_str(),
                        "delegate" | "spawn_agent" | "wait_agent" | "report_agent_blocked"
                    ) || COORDINATION.contains(&name.as_str())
                        || MODULE_TOOLS.contains(&name.as_str())))
        });
        let selected = available.intersection(&selected).cloned().collect();
        Self {
            mode,
            external_reads_only: false,
            abbreviate: true,
            python: false,
            container: false,
            local: None,
            tool_timeout_seconds: None,
            available,
            selected,
            extensions: Default::default(),
        }
    }
    fn public<'a>(&self, name: &'a str) -> &'a str {
        if self.mode == Mode::Single {
            alias(name)
        } else {
            name
        }
    }

    /// Reveal the already intersected catalog when this actor cannot use discovery.
    pub fn all_authorized(mut self) -> Self {
        self.available.remove("search_tools");
        self.selected.clone_from(&self.available);
        self
    }

    /// A registered absolute-path reader is not a default workspace tool.
    /// Retain only explicit discoveries or the compact harness's read selectors.
    pub fn external_reads_only(mut self, loaded: &BTreeSet<String>) -> Self {
        self.external_reads_only = true;
        self.selected.retain(|name| {
            !FILE_READS.contains(&name.as_str())
                || loaded.contains(name)
                || self.mode == Mode::Single && alias(name) == "read"
        });
        self
    }

    pub fn with_python(mut self, installed: bool) -> Self {
        self.python = installed;
        self
    }

    pub fn test_selections(&self) -> bool {
        self.python && self.local_selections() && self.selected.contains("run_validation")
    }

    pub fn local_selections(&self) -> bool {
        self.mode == Mode::Single
            && (self.selected.contains("write_file") || self.selected.contains("edit_file"))
    }

    pub fn offered(&self) -> Vec<ToolDefinition> {
        let mut tools = BTreeMap::<&str, ToolDefinition>::new();
        for name in &self.selected {
            let public = self.public(name);
            let mut tool = self.entry(name).to_model(public);
            if !self.container && matches!(name.as_str(), "run_validation" | "run_shell") {
                let properties = &mut tool.parameters["properties"];
                if let Some(native) = &self.local {
                    properties["program"]["enum"] = json!(native.programs);
                }
                if name == "run_shell" {
                    if self.supports_pwsh() {
                        properties["shell"]["description"] = json!(
                            "Choose pwsh explicitly for PowerShell 7 in workspace isolation only."
                        );
                    } else {
                        properties["shell"]["enum"] = json!(["default", "powershell", "cmd"]);
                    }
                }
            }
            if matches!(
                name.as_str(),
                "run_validation" | "run_shell" | "run_browser"
            ) && let Some(limit) = self.tool_timeout_seconds
            {
                let maximum = &mut tool.parameters["properties"]["timeout_seconds"]["maximum"];
                if maximum.as_u64().is_some_and(|ceiling| limit < ceiling) {
                    *maximum = json!(limit);
                }
            }
            if self.local_selections() && matches!(public, "edit" | "write") {
                tool.parameters["properties"]["expected_digest"] = json!({
                    "type":"string", "pattern":"^(?:sha256:[a-f0-9]{64}|rev:[a-f0-9]{16})$",
                    "description":"Only for existing files. Use the latest revision_ref or full SHA-256 for this path."
                });
            }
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
                tool.description = if self.selected.contains("run_validation") {
                    format!(
                        "{} Workspace commands require explicit target workspace.",
                        definitions::VALIDATION
                    )
                } else {
                    self.description("run_shell").into()
                };
                // The compact alias uses direct argv throughout. Literal shell
                // syntax belongs to the standard tool, not to validation.
                if name == "run_shell" {
                    for keyword in ["oneOf", "if", "then"] {
                        tool.parameters.remove(keyword);
                    }
                    let props = tool.parameters["properties"].as_object_mut().unwrap();
                    props.remove("command");
                    props.remove("shell");
                }
                tool.parameters["properties"]["target"] = json!({"type":"string","enum":modes});
                let required = match modes.as_slice() {
                    ["workspace"] => json!(["program", "argv", "target"]),
                    ["validation"] if !self.python => json!(["program", "argv", "input_paths"]),
                    _ => json!(["program", "argv"]),
                };
                tool.parameters.insert("required".into(), required);
                // Omitting target means validation. Do not advertise an input-free
                // validation merely because the same alias also offers commands.
                if modes.contains(&"validation") && (self.python || modes.len() > 1) {
                    let mut inputs = vec![json!({"required":["input_paths"]})];
                    if modes.contains(&"workspace") {
                        inputs.push(json!({"required":["target"],"properties":{"target":{"const":"workspace"}}}));
                    }
                    if self.python {
                        inputs.push(json!({"required":["cwd"],"properties":{"program":{"enum":["python","python3"]}}}));
                    }
                    tool.parameters.insert("anyOf".into(), json!(inputs));
                }
                if self.python && self.selected.contains("run_validation") {
                    tool.description.push_str(" Verbose Python unittest can use an explicit relative cwd as its only input tree when input_paths is omitted.");
                }
                if self.test_selections() {
                    let required = tool.parameters.remove("required").unwrap();
                    let inputs = tool.parameters.remove("anyOf").unwrap();
                    tool.parameters.insert("anyOf".into(),json!([
                        {"required":required,"anyOf":inputs,"not":{"required":["test_set"]}},
                        {"required":["test_set"],"properties":{"target":{"const":"validation"},"program":{"const":"python"}},
                         "not":{"anyOf":[{"required":["argv"]},{"required":["write_paths"]}]}}
                    ]));
                    tool.parameters["properties"]["test_set"] = json!({
                        "type":"string","pattern":"^(quick|benchmark):[a-f0-9]{16}$",
                        "description":concat!("Use an offered test_sets key instead of program and argv. ",
                            "Quick omits measurements. Benchmark runs only those named cases. ",
                            "Validation defaults to the test directory. Declare all other inputs.")
                    });
                }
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
                        if self.python {
                            validation::normalize(&mut args);
                        }
                        if args["write_paths"] == json!([])
                            && args["input_paths"]
                                .as_array()
                                .is_some_and(|a| !a.is_empty())
                        {
                            args.as_object_mut().unwrap().remove("write_paths");
                        }
                        "run_validation"
                    } else if target == "workspace" {
                        if args.get("command").is_some()
                            || args.get("shell").is_some()
                            || !args["argv"].is_array()
                        {
                            return Err(Invalid::Arguments);
                        }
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
        if name == "run_validation"
            && args["program"].is_string()
            && args["argv"].is_array()
            && args.get("test_set").is_none()
            && args["input_paths"].as_array().is_none_or(Vec::is_empty)
        {
            // Never turn a missing declaration into a capture of the whole tree.
            return Err(Invalid::MissingValidationInputs);
        }
        let validator = &self.entry(name).validator;
        if !validator.is_valid(&args) {
            if matches!(name, "write_file" | "edit_file")
                && args.get("expected_digest").is_some()
                && validator
                    .iter_errors(&args)
                    .any(|e| e.instance_path().as_str() == "/expected_digest")
            {
                return Err(Invalid::FileRevision);
            }
            if name == "edit_file"
                && (args.get("edits").is_none()
                    || validator.iter_errors(&args).any(|error| {
                        let path = error.instance_path();
                        path.as_str() == "/edits" || path.as_str().starts_with("/edits/")
                    }))
            {
                return Err(Invalid::EditFields);
            }
            return Err(Invalid::Arguments);
        }
        if !self.container && matches!(name, "run_shell" | "run_validation") {
            if args["shell"] == "pwsh" && !self.supports_pwsh() {
                return Err(Invalid::Unavailable);
            }
            if let (Some(local), Some(program)) = (&self.local, args["program"].as_str())
                && !local.programs.iter().any(|name| name == program)
            {
                return Err(Invalid::Unavailable);
            }
        }
        if name == "write_file"
            && let Some(source) = args["source_path"].as_str()
        {
            let path = args["path"].as_str().ok_or(Invalid::Arguments)?;
            if source.eq_ignore_ascii_case(path)
                || [source, path]
                    .into_iter()
                    .any(|key| zeekagent_security::PathTarget::file(key).is_err())
            {
                return Err(Invalid::Arguments);
            }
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
                let haystack = format!(
                    "{} {} {}",
                    name,
                    self.public(name),
                    self.description(name).to_ascii_lowercase()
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
            let mut item = json!({"name":name,"call_as":self.public(name),"description":self.description(name)});
            if args["include_schema"] == true && Some(name) == exact {
                let mut discovery = self.clone();
                discovery.selected.insert(name.clone());
                let offered = discovery.offered();
                let schema = offered
                    .into_iter()
                    .find(|x| x.name == self.public(name))
                    .ok_or(Invalid::Unavailable)?;
                item["description"] = json!(schema.description);
                item["parameters"] = Value::Object(schema.parameters);
            }
            items.push(item);
        }
        Ok((json!({"items":items,"loaded_next_turn":loaded}), loaded))
    }
}
