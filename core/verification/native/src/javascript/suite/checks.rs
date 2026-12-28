//! Resolve only direct, statically bound helpers and project locations.
//! Source reachability cannot establish that any child actually ran.
use super::{Imports, Method, Source, children, field, only, unwrap};
use std::collections::{BTreeMap, BTreeSet};
use tree_sitter::Node;
mod control;
mod helpers;
use control::Edge;

pub(super) struct Context<'a, 'b> {
    s: &'b Source<'a>,
    imports: &'b Imports<'a>,
    file: &'b str,
    cwd: &'b str,
    entry: Option<&'b str>,
    values: BTreeMap<&'a str, Node<'a>>,
    helpers: BTreeMap<&'a str, Node<'a>>,
    locals: BTreeMap<(usize, &'a str), Node<'a>>,
    uses: BTreeMap<&'a str, u8>,
    fuel: usize,
}

#[derive(Default)]
struct Flow {
    edge: Edge,
    checks: Method,
    launches: u8,
    rejected: bool,
    status_required: bool,
    outputs: BTreeSet<String>,
}

impl Flow {
    fn confirm(&mut self) {
        self.checks.checked = true;
        self.checks.launches = self.launches;
    }
    fn assertion(&mut self, negative: bool) {
        self.confirm();
        self.checks.transition |= self.rejected && !negative;
        self.rejected |= negative;
    }
}

fn relative(base: &str, suffix: &str) -> Option<String> {
    let mut parts = base
        .split('/')
        .filter(|p| !p.is_empty())
        .collect::<Vec<_>>();
    for item in suffix.split('/') {
        match item {
            "." => (),
            ".." => {
                parts.pop()?;
            }
            "" => return None,
            part if !part.contains(['\\', ':', '?', '#', '%']) => parts.push(part),
            _ => return None,
        }
    }
    let output = parts.join("/");
    (output.is_empty() || crate::path(&output)).then_some(output)
}

fn directory(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(prefix, _)| prefix)
}

impl<'a, 'b> Context<'a, 'b> {
    pub fn new(
        s: &'b Source<'a>,
        imports: &'b Imports<'a>,
        file: &'b str,
        cwd: &'b str,
        entry: Option<&'b str>,
    ) -> Self {
        let mut checks = Self {
            s,
            imports,
            file,
            cwd,
            entry,
            values: BTreeMap::new(),
            helpers: BTreeMap::new(),
            locals: BTreeMap::new(),
            uses: BTreeMap::new(),
            fuel: 32768,
        };
        for &node in &s.nodes {
            if matches!(node.kind(), "identifier" | "shorthand_property_identifier") {
                let count = checks.uses.entry(s.value(node)).or_default();
                *count = count.saturating_add(1);
            }
        }
        for node in children(s.nodes[0]) {
            if node.kind() == "function_declaration"
                && let Some(name) = field(node, "name")
            {
                checks.helpers.insert(s.value(name), node);
            } else if node.kind() == "lexical_declaration"
                && field(node, "kind").is_some_and(|k| k.kind() == "const")
            {
                for assignment in children(node) {
                    let (Some(name), Some(value)) =
                        (field(assignment, "name"), field(assignment, "value"))
                    else {
                        continue;
                    };
                    if name.kind() != "identifier" {
                        continue;
                    }
                    if matches!(value.kind(), "arrow_function" | "function_expression") {
                        checks.helpers.insert(s.value(name), value);
                    } else {
                        checks.values.insert(s.value(name), value);
                    }
                }
            }
        }
        checks.bind_helpers();
        checks
    }

    pub fn inspect(&mut self, callback: Node<'a>) -> Method {
        let mut flow = Flow::default();
        if let Some(body) = field(callback, "body") {
            self.scan(body, &mut flow, 0);
        }
        if self.fuel == 0 {
            return Method::default();
        }
        if !flow.checks.checked || self.imports.blocked.contains("process") {
            flow.checks.launches = 0;
        }
        flow.checks
    }

    fn path(&self, node: Node<'a>, depth: u8) -> Option<String> {
        if depth > 12 {
            return None;
        }
        let node = unwrap(node)?;
        let value = self.s.value(node);
        if self.imports.hidden(value, node) {
            return None;
        }
        if matches!(value, "import.meta.dirname" | "__dirname") {
            return Some(directory(self.file).to_owned());
        }
        if matches!(value, "import.meta.filename" | "__filename") {
            return Some(self.file.to_owned());
        }
        if node.kind() == "identifier" {
            return self.path(*self.values.get(value)?, depth + 1);
        }
        let name = self.s.callee(node)?;
        if name == "process.cwd" {
            return Some(self.cwd.trim_end_matches('/').to_owned());
        }
        let args = field(node, "arguments")?;
        let (module, member) = self.imports.resolve(name, node)?;
        match (module.trim_start_matches("node:"), member) {
            ("url", "fileURLToPath") => {
                let arg = only(args)?;
                if self.s.value(arg) == "import.meta.url" {
                    return Some(self.file.to_owned());
                }
                if arg.kind() != "new_expression"
                    || self.s.value(field(arg, "constructor")?) != "URL"
                    || self.imports.blocked.contains("URL")
                {
                    return None;
                }
                let argv = children(field(arg, "arguments")?).collect::<Vec<_>>();
                if let [path, base] = argv.as_slice()
                    && self.s.value(*base) == "import.meta.url"
                {
                    return relative(directory(self.file), self.s.string(*path)?);
                }
                None
            }
            ("path", "dirname") => Some(directory(&self.path(only(args)?, depth + 1)?).to_owned()),
            ("path", "resolve" | "join") => {
                let mut iter = children(args);
                let first = iter.next()?;
                let mut path = if let Some(raw) = self.s.string(first) {
                    if member != "resolve" {
                        return None;
                    }
                    relative(self.cwd, raw)?
                } else {
                    self.path(first, depth + 1)?
                };
                for next in iter {
                    path = relative(&path, self.s.string(next)?)?;
                }
                Some(path)
            }
            _ => None,
        }
    }

    // Recognize the Node adapter, not arbitrary functions that happen to return
    // promises. Resolve both imports where the wrapper was created and check
    // the binding at the call site before following a module-level constant.
    fn async_exec_file(&self, call: Node<'a>) -> bool {
        let Some(mut wrapper) = field(call, "function").and_then(unwrap) else {
            return false;
        };
        if wrapper.kind() == "identifier" {
            let name = self.s.value(wrapper);
            if self.imports.hidden(name, call) {
                return false;
            }
            let Some(value) = self.values.get(name).copied().and_then(unwrap) else {
                return false;
            };
            wrapper = value;
        }
        let Some(adapter) = self.s.callee(wrapper) else {
            return false;
        };
        let Some(program) = field(wrapper, "arguments").and_then(only).and_then(unwrap) else {
            return false;
        };
        matches!(
            self.imports.resolve(adapter, wrapper),
            Some(("node:util" | "util", "promisify"))
        ) && matches!(
            self.imports.resolve(self.s.value(program), program),
            Some(("node:child_process" | "child_process", "execFile"))
        )
    }

    fn launch(&self, call: Node<'a>, name: &str, args: Node<'a>) -> bool {
        let Some(entry) = self.entry else {
            return false;
        };
        if !matches!(
            self.imports.resolve(name, args),
            Some((
                "child_process" | "node:child_process",
                "spawn" | "spawnSync" | "execFile" | "execFileSync"
            ))
        ) && !self.async_exec_file(call)
        {
            return false;
        }
        let mut iter = children(args);
        let (Some(program), Some(argv)) = (iter.next(), iter.next()) else {
            return false;
        };
        if self.s.value(program) != "process.execPath"
            || self.imports.hidden("process", args)
            || argv.kind() != "array"
        {
            return false;
        }
        let Some(target) = children(argv).next() else {
            return false;
        };
        self.path(target, 0).as_deref() == Some(entry)
            && !iter.any(|opt| {
                opt.kind() == "object"
                    && children(opt).any(|p| {
                        p.kind() == "spread_element"
                            || field(p, "key").is_none_or(|k| {
                                let key = self.s.string(k).unwrap_or(self.s.value(k));
                                k.kind() == "computed_property_name"
                                    || matches!(key, "shell" | "argv0")
                            })
                    })
            })
    }

    fn assertion(&self, method: &str, args: Node<'a>, flow: &mut Flow) {
        let args = children(args).take(2).collect::<Vec<_>>();
        if args.is_empty() {
            return;
        }
        let equal = matches!(
            method,
            "equal" | "strictEqual" | "deepEqual" | "deepStrictEqual"
        );
        let unequal = matches!(method, "notEqual" | "notStrictEqual");
        if (equal || unequal)
            && let [a, b] = args.as_slice()
        {
            for (property, code) in [(*a, *b), (*b, *a)] {
                if let Some(name) = self.s.value(property).strip_suffix(".status")
                    && code.kind() == "number"
                    && let Ok(exit) = self.s.value(code).parse::<u32>()
                    && (equal || exit == 0)
                {
                    flow.confirm();
                    if flow.outputs.contains(name) {
                        if equal && exit == 0 {
                            flow.checks.transition |= flow.status_required || flow.rejected;
                        } else {
                            flow.status_required = true;
                            flow.outputs.clear();
                        }
                    }
                    return;
                }
            }
        }
        if !matches!(
            method,
            "" | "ok"
                | "throws"
                | "rejects"
                | "doesNotThrow"
                | "doesNotReject"
                | "match"
                | "doesNotMatch"
                | "notDeepStrictEqual"
                | "notDeepEqual"
        ) && !equal
            && !unequal
        {
            return;
        }
        let negative = matches!(method, "throws" | "rejects")
            || equal && args.iter().any(|v| v.kind() == "false")
            || matches!(method, "" | "ok") && self.s.value(args[0]).starts_with('!');
        flow.assertion(negative);
    }

    fn scan(&mut self, node: Node<'a>, flow: &mut Flow, depth: u8) {
        if flow.edge != Edge::Next {
            return;
        }
        if depth > 64 || self.fuel == 0 {
            self.fuel = 0;
            return;
        }
        self.fuel -= 1;
        match node.kind() {
            "statement_block" => {
                for child in children(node) {
                    self.scan(child, flow, depth + 1);
                    if flow.edge != Edge::Next {
                        break;
                    }
                }
            }
            "return_statement" => {
                if let Some(value) = only(node) {
                    self.scan(value, flow, depth + 1);
                }
                flow.edge = Edge::Return;
            }
            "throw_statement" => flow.edge = Edge::Throw,
            "break_statement" | "continue_statement" => flow.edge = Edge::LoopExit,
            "arrow_function"
            | "function_expression"
            | "function_declaration"
            | "class_declaration"
            | "method_definition" => (),
            "if_statement" => self.conditional(node, flow, depth + 1),
            "for_statement" | "for_in_statement" | "while_statement" | "do_statement" => {
                self.loop_body(node, flow, depth + 1)
            }
            "try_statement" => self.protected(node, flow, depth + 1),
            "switch_statement" => self.switch_exit(node, flow),
            "ternary_expression" | "catch_clause" | "else_clause" => (),
            "binary_expression"
                if field(node, "operator")
                    .is_some_and(|op| matches!(op.kind(), "&&" | "||" | "??")) => {}
            "variable_declarator" | "assignment_expression" => {
                if let (Some(name), Some(value)) = (
                    field(node, "name").or_else(|| field(node, "left")),
                    field(node, "value").or_else(|| field(node, "right")),
                ) {
                    self.scan(value, flow, depth + 1);
                    let name = self.s.value(name);
                    flow.outputs.remove(name);
                    if value.kind() == "call_expression" {
                        flow.outputs.insert(name.into());
                    }
                }
            }
            "call_expression" => {
                let (Some(name), Some(args)) = (self.s.callee(node), field(node, "arguments"))
                else {
                    return;
                };
                // Calling a method first evaluates its receiver. Calls such as
                // read().stdout.toString() run read() exactly once.
                if let Some(receiver) =
                    field(node, "function").and_then(|callee| field(callee, "object"))
                {
                    self.scan(receiver, flow, depth + 1);
                }
                self.scan(args, flow, depth + 1);
                if matches!(name, "performance.now" | "process.hrtime.bigint")
                    && !self
                        .imports
                        .hidden(name.split('.').next().unwrap_or(name), node)
                    && children(args).next().is_none()
                {
                    flow.checks.clocks = flow.checks.clocks.saturating_add(1);
                }
                if let Some((
                    "node:assert" | "node:assert/strict" | "assert" | "assert/strict",
                    method,
                )) = self.imports.resolve(name, node)
                {
                    self.assertion(method, args, flow);
                } else if self.launch(node, name, args) {
                    flow.launches = (flow.launches + 1).min(2);
                } else if let Some(function) = self.helper(name, node)
                    && let Some(body) = field(function, "body")
                {
                    self.scan(body, flow, depth + 1);
                    if flow.edge == Edge::Return {
                        flow.edge = Edge::Next;
                    }
                }
            }
            _ => {
                for child in children(node) {
                    self.scan(child, flow, depth + 1);
                }
            }
        }
    }
}
